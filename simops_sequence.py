"""Stage 4 - sequence: decide who keeps the slot in each clash and how the other moves.

Rules (Weights sheet):
  1. A fixed-window activity keeps its slot; two fixed windows -> decisions needed.
     Otherwise the higher score keeps the slot (ties: lower float, then more successors).
  2. Move the other activity, all its days, to the other shift - if its team has crew
     capacity, its equipment is free and no new 'No' interaction appears.
  3. Otherwise delay it by the overlap days, if its total float covers the delay and no
     new clash, equipment or crew conflict appears.
  4. Otherwise the clash goes on the decisions-needed list for the coordination meeting.
Each clash is resolved on its own against the original plan, so results do not depend
on processing order. apply_resolutions() then builds the combined recommended plan.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from simops_model import SiteModel
from simops_safety import Interaction, crew_capacity, crew_loads, equipment_bookings, pair_interactions
from simops_schedule import PlanItem, Schedule, build_plan, compute_schedule


@dataclass
class Resolution:
    clash: Interaction
    keeps: str | None
    moves: str | None
    action: str              # "Move shift", "Delay", "Decision needed"
    text: str
    score_a: float
    score_b: float
    new_shift: str | None = None
    delay_days: int = 0

    @property
    def is_decision(self) -> bool:
        return self.action == "Decision needed"


def _try(model: SiteModel, plan: dict, ready: list, loser: str, item: PlanItem):
    """Check a moved or delayed activity against everyone else's original plan."""
    others = [x for x in ready if x != loser]
    loads = crew_loads(model, plan, others)
    team, crew = model.activities.at[loser, "Team_ID"], int(model.activities.at[loser, "Crew_Size"])
    for d, s in sorted(item.slots()):
        if loads.get((team, d, s), 0) + crew > crew_capacity(model, team, s):
            return False, (f"no {team} crew capacity on {'night' if s == 'N' else 'day'} shift "
                           f"{model.date(d):%d %b}")
    book = equipment_bookings(model, plan, others)
    for d, s in sorted(item.slots()):
        for e in model.equipment_of(loser):
            if len(book.get((e, d, s), [])) + 1 > int(model.equipment.at[e, "Units"]):
                return False, f"{e} already booked"
    for o in others:
        if any(i.is_clash for i in pair_interactions(model, loser, o, item, plan[o])):
            return False, f"would clash with {o}"
    return True, ""


def resolve_clash(model: SiteModel, clash: Interaction, plan: dict, ready: list, scores: pd.DataFrame,
                  schedule: Schedule) -> Resolution:
    acts = model.activities
    a, b = clash.a, clash.b
    sa, sb = scores.loc[a], scores.loc[b]
    fa, fb = bool(acts.at[a, "Fixed"]), bool(acts.at[b, "Fixed"])
    overlap = len(clash.days)
    if fa and fb:
        return Resolution(clash, None, None, "Decision needed",
                          "Decisions needed: both activities are fixed windows", sa.Score, sb.Score)
    if fa or fb:
        win, lose = (a, b) if fa else (b, a)
    else:
        key = lambda s: (s.Score, -s.Total_Float, s.Successors)
        win, lose = (a, b) if key(sa) >= key(sb) else (b, a)
    tf = schedule.tf[lose]
    shift = acts.at[lose, "Shift"]
    reasons = []
    if shift in ("Day", "Night"):
        other = "Night" if shift == "Day" else "Day"
        ok, why = _try(model, plan, ready, lose, plan[lose].moved(shift=other))
        if ok:
            return Resolution(clash, win, lose, "Move shift", f"Move {lose} to the {other.lower()} shift (same dates)",
                              sa.Score, sb.Score, new_shift=other)
        reasons.append(f"{other.lower()} shift not possible: {why}")
    else:
        reasons.append("already working both shifts")
    if tf >= overlap:
        ok, why = _try(model, plan, ready, lose, plan[lose].moved(delay=overlap))
        if ok:
            text = f"Delay {lose} by {overlap} day{'s' if overlap > 1 else ''} (total float {tf} days)"
            if reasons:
                text += f"; {reasons[0]}"
            return Resolution(clash, win, lose, "Delay", text, sa.Score, sb.Score, delay_days=overlap)
        reasons.append(f"delay not possible: {why}")
    else:
        reasons.append(f"total float {tf} day{'' if tf == 1 else 's'} is less than the {overlap}-day overlap")
    return Resolution(clash, win, lose, "Decision needed",
                      f"Decisions needed: {lose} cannot move ({'; '.join(reasons)})", sa.Score, sb.Score)


def apply_resolutions(model: SiteModel, resolutions: list) -> tuple:
    """Combine all moves into one recommended plan (delays become 'start on or after' what-ifs)."""
    base = compute_schedule(model)
    shift_over, start_after = {}, {}
    for r in resolutions:
        if r.is_decision or r.moves in shift_over or r.moves in start_after:
            continue
        if r.action == "Move shift":
            shift_over[r.moves] = r.new_shift
        elif r.action == "Delay":
            start_after[r.moves] = base.es[r.moves] + r.delay_days
    sched = compute_schedule(model, extra_start_after=start_after)
    return sched, build_plan(model, sched, shift_over)
