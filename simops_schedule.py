"""Critical path method (CPM) and the shift-level plan.

Days are calendar-day indexes from the data date (day 0). Early finish (EF) and
late finish (LF) are exclusive, so an activity occupies days ES .. EF-1.
Constraints follow P6: "Start On or After" pushes the early start only;
"Mandatory Start" fixes both early and late start (total float 0).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from simops_model import SHIFTS, ModelError, SiteModel


@dataclass
class Schedule:
    es: dict
    ef: dict
    ls: dict
    lf: dict
    tf: dict
    preds: dict                     # activity -> [(predecessor, lag)]
    succs: dict                     # activity -> [(successor, lag)]
    milestone_links: dict           # activity -> [milestone IDs it drives]
    order: list                     # topological order
    _downstream: dict = field(default_factory=dict, repr=False)

    def downstream(self, aid: str) -> set:
        """All activities that depend on aid, directly or indirectly (milestones excluded)."""
        if aid not in self._downstream:
            found, stack = set(), [s for s, _ in self.succs[aid]]
            while stack:
                x = stack.pop()
                if x not in found:
                    found.add(x)
                    stack.extend(s for s, _ in self.succs[x])
            self._downstream[aid] = found
        return self._downstream[aid]

    def critical(self, aid: str) -> bool:
        return self.tf[aid] <= 0


@dataclass(frozen=True)
class PlanItem:
    """Where and when an activity runs: days start..end-1 on the given shift(s)."""
    activity_id: str
    start: int
    end: int
    shift: str

    def slots(self) -> frozenset:
        return frozenset((d, s) for d in range(self.start, self.end) for s in SHIFTS[self.shift])

    def moved(self, shift: str | None = None, delay: int = 0) -> "PlanItem":
        return PlanItem(self.activity_id, self.start + delay, self.end + delay, shift or self.shift)


def compute_schedule(model: SiteModel, extra_start_after: dict | None = None) -> Schedule:
    """Forward and backward pass. extra_start_after = {activity: day} adds what-if constraints."""
    acts = model.activities
    extra = extra_start_after or {}
    ids = list(acts.index)
    preds = {a: [] for a in ids}
    succs = {a: [] for a in ids}
    ms_links = {a: [] for a in ids}
    for r in model.logic.itertuples():
        if r.Rel_Type and r.Rel_Type != "FS":
            raise ModelError([f"Only finish-to-start links are supported in v1 ({r.Pred_ID} -> {r.Succ_ID} is {r.Rel_Type})"])
        if r.Succ_ID in model.milestones.index:
            ms_links[r.Pred_ID].append(r.Succ_ID)
        else:
            preds[r.Succ_ID].append((r.Pred_ID, int(r.Lag_days)))
            succs[r.Pred_ID].append((r.Succ_ID, int(r.Lag_days)))

    # Topological order (depth-first) with loop detection
    order, state = [], {}

    def visit(n, path):
        if state.get(n) == "done":
            return
        if state.get(n) == "active":
            raise ModelError(["Logic loop: " + " -> ".join(path + [n])])
        state[n] = "active"
        for p, _ in preds[n]:
            visit(p, path + [n])
        state[n] = "done"
        order.append(n)

    for n in ids:
        visit(n, [])

    es, ef, ls, lf = {}, {}, {}, {}
    for n in order:
        a = acts.loc[n]
        dur = int(a["Duration_days"])
        start = 0 if a["Status"] == "In progress" else max([ef[p] + lag for p, lag in preds[n]] + [0])
        if a["Constraint_Type"] == "Start On or After":
            start = max(start, model.day(a["Constraint_Date"]))
        if n in extra:
            start = max(start, int(extra[n]))
        if a["Constraint_Type"] == "Mandatory Start":
            start = model.day(a["Constraint_Date"])
        es[n], ef[n] = start, start + dur
    for n in reversed(order):
        a = acts.loc[n]
        dur = int(a["Duration_days"])
        cands = [ls[s] - lag for s, lag in succs[n]]
        cands += [model.day(model.milestones.at[m, "Deadline"]) + 1 for m in ms_links[n]]
        lf[n] = min(cands) if cands else ef[n]
        ls[n] = lf[n] - dur
        if a["Constraint_Type"] == "Mandatory Start":
            ls[n], lf[n] = es[n], ef[n]
    tf = {n: ls[n] - es[n] for n in ids}
    return Schedule(es=es, ef=ef, ls=ls, lf=lf, tf=tf, preds=preds, succs=succs, milestone_links=ms_links, order=order)


def build_plan(model: SiteModel, schedule: Schedule, shift_overrides: dict | None = None) -> dict:
    """One PlanItem per activity from the schedule's early dates."""
    over = shift_overrides or {}
    return {a: PlanItem(a, schedule.es[a], schedule.ef[a], over.get(a, model.activities.at[a, "Shift"]))
            for a in model.activities.index}


def float_check(model: SiteModel, schedule: Schedule) -> list:
    """Activities whose computed total float differs from the P6 export column."""
    return [(a, int(model.activities.at[a, "Total_Float_days"]), schedule.tf[a])
            for a in model.activities.index if int(model.activities.at[a, "Total_Float_days"]) != schedule.tf[a]]
