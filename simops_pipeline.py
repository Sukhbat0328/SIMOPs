"""Run the whole engine: readiness -> safety gate -> priority -> sequence -> recommended plan."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from simops_model import SiteModel, _text
from simops_priority import Weights, score_activities
from simops_readiness import assess_readiness
from simops_safety import Interaction, crew_overloads, find_interactions
from simops_schedule import Schedule, build_plan, compute_schedule, float_check
from simops_sequence import Resolution, apply_resolutions, resolve_clash


@dataclass
class Results:
    model: SiteModel
    weights: Weights
    schedule: Schedule
    plan: dict
    readiness: pd.DataFrame
    ready: list
    not_ready: list
    clashes: list
    flags: list
    scores: pd.DataFrame
    resolutions: list
    rec_schedule: Schedule
    rec_plan: dict
    residual: list
    float_mismatches: list
    crew_overloads: list
    labels: dict = field(default_factory=dict)
    rec_flags: list = field(default_factory=list)

    def label(self, inter: Interaction) -> str:
        return self.labels.get((inter.pair, inter.scope, inter.outcome), "?")

    def resolution(self, clash: Interaction) -> Resolution | None:
        """The resolution for a clash (matched on pair and rule). None for a clash that only
        appears after moves are combined in the recommended plan."""
        return next((r for r in self.resolutions if r.clash.pair == clash.pair and r.clash.scope == clash.scope), None)

    @property
    def decisions(self) -> list:
        return [r for r in self.resolutions if r.is_decision]

    @property
    def kpis(self) -> dict:
        acts = self.model.activities.index
        return dict(activities=len(acts), ready=len(self.ready), not_ready=len(self.not_ready),
                    clashes=len(self.clashes), flags=len(self.flags), decisions=len(self.decisions),
                    resolved=len(self.resolutions) - len(self.decisions),
                    critical=sum(1 for a in acts if self.schedule.tf[a] <= 0), residual=len(self.residual))


def run(model: SiteModel, weights: Weights | None = None, use_readiness: bool = True) -> Results:
    weights = (weights or Weights.from_model(model)).normalized()
    schedule = compute_schedule(model)
    plan = build_plan(model, schedule)
    readiness = assess_readiness(model)
    ids = list(model.activities.index)
    ready = [a for a in ids if readiness.at[a, "Ready"]] if use_readiness else ids
    not_ready = [a for a in ids if a not in ready]
    found = find_interactions(model, plan, ready)
    clashes = [i for i in found if i.is_clash]
    flags = [i for i in found if i.outcome == "With controls"]
    scores = score_activities(model, schedule, ready, weights)
    resolutions = [resolve_clash(model, c, plan, ready, scores, schedule) for c in clashes]
    rec_schedule, rec_plan = apply_resolutions(model, resolutions)
    rec_found = find_interactions(model, rec_plan, ready)
    residual = [i for i in rec_found if i.is_clash]
    res = Results(model=model, weights=weights, schedule=schedule, plan=plan, readiness=readiness, ready=ready,
                  not_ready=not_ready, clashes=clashes, flags=flags, scores=scores, resolutions=resolutions,
                  rec_schedule=rec_schedule, rec_plan=rec_plan, residual=residual,
                  float_mismatches=float_check(model, schedule),
                  crew_overloads=crew_overloads(model, plan, ids))
    res.rec_flags = [i for i in rec_found if i.outcome == "With controls"]
    res.labels = _labels(model, clashes, flags + res.rec_flags, residual)
    return res


def _labels(model: SiteModel, clashes: list, flags: list, residual: list) -> dict:
    """Use the Answer_Key IDs (C1.., F1..) when the workbook has them; otherwise number by date."""
    key = model.answer_key
    known = {}
    if key is not None and {"Check_ID", "Check_Type", "Activity_A", "Activity_B"} <= set(key.columns):
        for r in key.itertuples():
            ctype = _text(r.Check_Type)
            pair = frozenset((_text(r.Activity_A), _text(r.Activity_B)))
            if ctype.startswith("Clash - "):
                known[(pair, ctype.replace("Clash - ", "").capitalize(), "No")] = _text(r.Check_ID)
            elif ctype.startswith("Flag"):
                known[(pair, "Same zone", "With controls")] = _text(r.Check_ID)
                known[(pair, "Adjacent zone", "With controls")] = _text(r.Check_ID)
    labels, n_c, n_f = {}, 0, 0
    for inter in sorted(clashes + flags + residual, key=lambda i: (min(i.slots), i.a, i.b)):
        k = (inter.pair, inter.scope, inter.outcome)
        if k in labels:
            continue
        if k in known:
            labels[k] = known[k]
        elif inter.is_clash:
            n_c += 1
            labels[k] = f"K{n_c}"
        else:
            n_f += 1
            labels[k] = f"W{n_f}"
    return labels


def check_answer_key(results: Results) -> dict:
    """Compare engine output with the workbook's Answer_Key (the test oracle)."""
    key = results.model.answer_key
    if key is None or "Check_Type" not in key.columns:
        return {"available": False}
    t = key["Check_Type"].map(_text)
    exp_clash = {(frozenset((_text(r.Activity_A), _text(r.Activity_B))), _text(r.Check_Type).replace("Clash - ", "").capitalize())
                 for r in key[t.str.startswith("Clash")].itertuples()}
    got_clash = {(c.pair, c.scope) for c in results.clashes}
    exp_flag = {frozenset((_text(r.Activity_A), _text(r.Activity_B))) for r in key[t.str.startswith("Flag")].itertuples()}
    got_flag = {f.pair for f in results.flags}
    exp_nr = {_text(a) for a in key[t.str.startswith("Not ready")]["Activity_A"]}
    got_nr = set(results.not_ready)
    res_ok, res_detail = 0, []
    for r in key[t.str.startswith("Clash")].itertuples():
        pair = frozenset((_text(r.Activity_A), _text(r.Activity_B)))
        c = next((c for c in results.clashes if c.pair == pair), None)
        if c is None:
            res_detail.append((_text(r.Check_ID), "clash not found"))
            continue
        rr = results.resolution(c)
        same = rr.text == _text(r.Expected_Resolution) and (rr.keeps or "-") == (_text(r.Keeps_Slot) or "-")
        res_ok += same
        if not same:
            res_detail.append((_text(r.Check_ID), f"expected '{_text(r.Expected_Resolution)}', got '{rr.text}'"))
    return dict(available=True,
                clashes=(len(exp_clash & got_clash), len(exp_clash), sorted(map(str, got_clash - exp_clash))),
                flags=(len(exp_flag & got_flag), len(exp_flag)),
                not_ready=(len(exp_nr & got_nr), len(exp_nr)),
                resolutions=(res_ok, len(exp_clash)), details=res_detail,
                passed=(got_clash == exp_clash and got_flag == exp_flag and got_nr == exp_nr
                        and res_ok == len(exp_clash)))
