"""Stage 1 - readiness filter.

An activity can only compete for a slot if it can actually start: work pack
approved, no open TQ/RFI, materials and QA released, hold point cleared,
equipment, transport slot and crew confirmed. The check is computed here from
the checklist columns (the Excel 'Ready' formula is only cross-checked), and a
missing record counts as not ready - fail conservatively.
"""
from __future__ import annotations

import pandas as pd

from simops_model import SiteModel, _text

CHECKS = [
    ("Work_Pack_Approved", lambda v: v == "Y", lambda v: "work pack not approved"),
    ("Open_TQ_RFI", lambda v: v == "", lambda v: f"open {v}"),
    ("Materials_On_Site", lambda v: v == "Y", lambda v: "materials not on site"),
    ("QA_Released", lambda v: v == "Y", lambda v: "QA not released"),
    ("Hold_Point_Status", lambda v: v in ("Released", "Not needed"), lambda v: f"hold point {v.lower() or 'not released'}"),
    ("Equipment_Confirmed", lambda v: v in ("Y", "Not needed"), lambda v: "equipment not confirmed"),
    ("Transport_Slot", lambda v: v in ("Y", "Not needed"), lambda v: "no transport slot"),
    ("Crew_Confirmed", lambda v: v == "Y", lambda v: "crew not confirmed"),
]


def assess_readiness(model: SiteModel) -> pd.DataFrame:
    """Return one row per activity: Ready (bool), Failed_Checks, Constraint_Note."""
    rows = []
    rd = model.readiness
    for aid in model.activities.index:
        if aid not in rd.index:
            rows.append(dict(Activity_ID=aid, Ready=False, Failed_Checks="no readiness record", Constraint_Note=""))
            continue
        r = rd.loc[aid]
        failed = [msg(_text(r[col])) for col, ok, msg in CHECKS if not ok(_text(r[col]))]
        note = _text(r["Constraint_Note"]) if "Constraint_Note" in rd.columns else ""
        rows.append(dict(Activity_ID=aid, Ready=not failed, Failed_Checks="; ".join(failed), Constraint_Note=note))
    out = pd.DataFrame(rows).set_index("Activity_ID", drop=False)
    if "Ready" in rd.columns:   # cross-check against the workbook formula
        excel = rd["Ready"].map(_text).eq("Ready")
        common = out.index.intersection(excel.index)
        out["Excel_Agrees"] = out.loc[common, "Ready"].eq(excel.loc[common])
    return out
