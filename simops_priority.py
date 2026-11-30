"""Stage 3 - priority score (0-100) with a plain-language reason.

Score = W_Criticality x Criticality + W_Downstream x Downstream
      + W_Recovery x Recovery + W_Milestone x Milestone
Each sub-score runs 0-100. Defaults (40/25/20/15) come from the Weights sheet.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from simops_model import SiteModel
from simops_schedule import Schedule


@dataclass(frozen=True)
class Weights:
    w_crit: float = 0.40
    w_down: float = 0.25
    w_rec: float = 0.20
    w_ms: float = 0.15
    float_full: float = 0
    float_zero: float = 10
    down_cap: int = 5
    spi_zero: float = 1.00
    spi_full: float = 0.80
    ms_full: float = 0
    ms_zero: float = 21

    @classmethod
    def from_model(cls, model: SiteModel) -> "Weights":
        w = model.weights
        keys = dict(w_crit="W_Criticality", w_down="W_Downstream", w_rec="W_Recovery", w_ms="W_Milestone",
                    float_full="Float_Full_Score_Days", float_zero="Float_Zero_Score_Days", down_cap="Downstream_Cap",
                    spi_zero="SPI_Zero_Score", spi_full="SPI_Full_Score", ms_full="Milestone_Full_Score_Days",
                    ms_zero="Milestone_Zero_Score_Days")
        vals = {}
        for field_name, param in keys.items():
            if param in w:
                try:
                    vals[field_name] = float(w[param])
                except (TypeError, ValueError):
                    pass
        if "down_cap" in vals:
            vals["down_cap"] = int(vals["down_cap"])
        return replace(cls(), **vals).normalized()

    def normalized(self) -> "Weights":
        total = self.w_crit + self.w_down + self.w_rec + self.w_ms
        if total <= 0:
            return replace(self, w_crit=0.25, w_down=0.25, w_rec=0.25, w_ms=0.25)
        if abs(total - 1) < 1e-9:
            return self
        return replace(self, w_crit=self.w_crit / total, w_down=self.w_down / total,
                       w_rec=self.w_rec / total, w_ms=self.w_ms / total)

    def as_tuple(self) -> tuple:
        return (self.w_crit, self.w_down, self.w_rec, self.w_ms)


def _linear(value, full_at, zero_at):
    """100 at or beyond full_at, 0 at or beyond zero_at, linear between."""
    if full_at < zero_at:          # e.g. float: 0 days -> 100, 10 days -> 0
        if value <= full_at:
            return 100.0
        if value >= zero_at:
            return 0.0
        return 100.0 * (zero_at - value) / (zero_at - full_at)
    if value >= full_at:            # not used, kept for symmetry
        return 100.0
    if value <= zero_at:
        return 0.0
    return 100.0 * (value - zero_at) / (full_at - zero_at)


def spi_of(model: SiteModel, wp: str):
    if wp not in model.progress.index:
        return None
    pv = pd.to_numeric(model.progress.at[wp, "Planned_Hours_To_Date"], errors="coerce")
    ev = pd.to_numeric(model.progress.at[wp, "Earned_Hours_To_Date"], errors="coerce")
    if pd.isna(pv) or pd.isna(ev) or pv == 0:
        return None
    return float(ev) / float(pv)


def score_activities(model: SiteModel, schedule: Schedule, ids, weights: Weights) -> pd.DataFrame:
    w = weights
    rows = []
    for aid in ids:
        a = model.activities.loc[aid]
        tf = schedule.tf[aid]
        crit = _linear(tf, w.float_full, w.float_zero)
        n = len(schedule.downstream(aid))
        down = 100.0 * min(n, w.down_cap) / w.down_cap if w.down_cap else 0.0
        spi = spi_of(model, a["WP_ID"])
        if spi is None or spi >= w.spi_zero:
            rec = 0.0
        elif spi <= w.spi_full:
            rec = 100.0
        else:
            rec = 100.0 * (w.spi_zero - spi) / (w.spi_zero - w.spi_full)
        ms = a["Milestone_ID"]
        days_to_ms = model.day(model.milestones.at[ms, "Deadline"]) if ms else None
        msc = _linear(days_to_ms, w.ms_full, w.ms_zero) if ms else 0.0
        parts = {"crit": w.w_crit * crit, "down": w.w_down * down, "rec": w.w_rec * rec, "ms": w.w_ms * msc}
        total = round(sum(parts.values()), 1)
        rows.append(dict(Activity_ID=aid, Score=total, Total_Float=tf, Criticality=round(crit, 1),
                         Successors=n, Downstream=round(down, 1), SPI=spi, Recovery=round(rec, 1),
                         Milestone_ID=ms, Days_To_Milestone=days_to_ms, Milestone_Pressure=round(msc, 1),
                         Why=_why(model, a, tf, n, spi, ms, days_to_ms, parts)))
    df = pd.DataFrame(rows).set_index("Activity_ID", drop=False)
    df = df.sort_values(["Score", "Total_Float", "Successors"], ascending=[False, True, False])
    df["Rank"] = range(1, len(df) + 1)
    return df


def _why(model, a, tf, n, spi, ms, days_to_ms, parts) -> str:
    texts = {}
    if tf < 0:
        texts["crit"] = f"behind the critical path ({tf} days float)"
    elif tf == 0:
        texts["crit"] = "on the critical path (0 days float)"
    else:
        texts["crit"] = f"{tf} day{'s' if tf != 1 else ''} of float"
    texts["down"] = (f"releases {n} downstream activit{'y' if n == 1 else 'ies'}" if n
                     else "nothing downstream in the lookahead")
    if spi is None:
        texts["rec"] = "owner activity (no earned value)"
    else:
        wp_name = str(model.progress.at[a["WP_ID"], "WP_Name"]) if "WP_Name" in model.progress.columns else a["WP_ID"]
        wp_short = wp_name.split(" - ")[-1] if " - " in wp_name else wp_name
        texts["rec"] = f"{wp_short} {'behind plan' if spi < 1 else 'on plan'} (SPI {spi:.2f})"
    if ms:
        texts["ms"] = f"{ms} due in {days_to_ms} days"
    order = sorted(texts, key=lambda k: -parts[k])
    s = "; ".join(texts[k] for k in order)
    return s[:1].upper() + s[1:]
