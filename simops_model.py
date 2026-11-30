"""Load and validate the SIMOPS data model (the Excel workbook).

Every sheet is one table with headers in row 1. This module turns the sheets into
clean pandas objects, checks that IDs line up across sheets, and raises a
ModelError with a readable list of problems if the data cannot be trusted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Union

import pandas as pd

Source = Union[str, Path, bytes, BytesIO]

REQUIRED_COLUMNS = {
    "Activities": ["Activity_ID", "Activity_Name", "Team_ID", "WP_ID", "Zone_ID", "Hazard_ID", "Shift", "Status",
                   "Start", "Duration_days", "Total_Float_days", "Prev_Total_Float_days", "Constraint_Type",
                   "Constraint_Date", "Fixed_Window", "System_ID", "Equipment", "Crew_Size", "Milestone_ID"],
    "Logic": ["Pred_ID", "Succ_ID", "Rel_Type", "Lag_days"],
    "Progress_EV": ["WP_ID", "WP_Name", "Planned_Hours_To_Date", "Earned_Hours_To_Date", "Actual_Hours_To_Date"],
    "Readiness": ["Activity_ID", "Work_Pack_Approved", "Open_TQ_RFI", "Materials_On_Site", "QA_Released",
                  "Hold_Point_Status", "Equipment_Confirmed", "Transport_Slot", "Crew_Confirmed"],
    "Zones": ["Zone_ID", "Zone_Name", "X_Min_m", "Y_Min_m", "X_Max_m", "Y_Max_m", "Adjacent_Zones"],
    "Hazards": ["Hazard_ID", "Hazard_Name"],
    "SIMOPS_SameZone": ["Hazard_ID"],
    "SIMOPS_Adjacent": ["Hazard_ID"],
    "SIMOPS_System": ["Hazard_ID", "Outcome"],
    "Crews": ["Team_ID", "Team_Name", "Day_Crew_Available", "Night_Crew_Available"],
    "Equipment": ["Equipment_ID", "Units"],
    "Milestones": ["Milestone_ID", "Milestone_Name", "Deadline"],
    "Weights": ["Parameter", "Value"],
}
OUTCOMES = ("No", "With controls", "OK")
SHIFTS = {"Day": ("D",), "Night": ("N",), "Both": ("D", "N")}
CONSTRAINTS = ("Start On or After", "Mandatory Start")


class ModelError(Exception):
    """The workbook has problems the engine cannot work around."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("Data model problems:\n- " + "\n- ".join(problems))


@dataclass
class SiteModel:
    activities: pd.DataFrame        # index Activity_ID, sheet order kept
    logic: pd.DataFrame
    progress: pd.DataFrame          # index WP_ID
    readiness: pd.DataFrame         # index Activity_ID
    zones: pd.DataFrame             # index Zone_ID
    hazards: pd.DataFrame           # index Hazard_ID
    same_zone: pd.DataFrame         # hazard x hazard -> No / With controls / OK
    adjacent: pd.DataFrame
    system_rules: pd.DataFrame      # index Hazard_ID
    crews: pd.DataFrame             # index Team_ID
    equipment: pd.DataFrame         # index Equipment_ID
    milestones: pd.DataFrame        # index Milestone_ID
    weights: dict                   # Parameter -> Value
    data_date: pd.Timestamp
    neighbors: dict                 # Zone_ID -> set of Zone_IDs
    map_settings: dict = field(default_factory=dict)
    answer_key: pd.DataFrame | None = None
    warnings: list = field(default_factory=list)

    # Small helpers used across the engine -------------------------------
    def day(self, ts) -> int:
        """Calendar-day index relative to the data date (data date = 0)."""
        return int((pd.Timestamp(ts).normalize() - self.data_date).days)

    def date(self, day: int) -> pd.Timestamp:
        return self.data_date + pd.Timedelta(days=int(day))

    def equipment_of(self, aid: str) -> tuple:
        return self.activities.at[aid, "Equipment"]

    def team_name(self, team_id: str) -> str:
        return str(self.crews.at[team_id, "Team_Name"]) if team_id in self.crews.index else team_id


def _clean_text(df: pd.DataFrame) -> pd.DataFrame:
    """Strip text cells; blank text becomes missing."""
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object or pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
            df[col] = df[col].map(lambda v: pd.NA if isinstance(v, str) and v == "" else v)
    return df


def _text(v) -> str:
    return "" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v).strip()


def read_sheets(source: Source) -> dict[str, pd.DataFrame]:
    if isinstance(source, bytes):
        source = BytesIO(source)
    # Only truly empty cells count as missing: text such as "N/A" or "None" stays text.
    sheets = pd.read_excel(source, sheet_name=None, keep_default_na=False, na_values=[""])
    return {name: _clean_text(df) for name, df in sheets.items()}


def load_model(source: Source) -> SiteModel:
    """Read the workbook, validate it and return a SiteModel (raises ModelError)."""
    sheets = read_sheets(source)
    problems: list[str] = []
    warnings: list[str] = []

    for sheet, cols in REQUIRED_COLUMNS.items():
        if sheet not in sheets:
            problems.append(f"Missing sheet '{sheet}'")
            continue
        missing = [c for c in cols if c not in sheets[sheet].columns]
        if missing:
            problems.append(f"Sheet '{sheet}' is missing columns: {', '.join(missing)}")
    if problems:
        raise ModelError(problems)

    def indexed(sheet, key):
        df = sheets[sheet].dropna(subset=[key]).copy()
        df[key] = df[key].map(_text)
        dup = df[key][df[key].duplicated()].unique().tolist()
        if dup:
            problems.append(f"Duplicate {key} in '{sheet}': {', '.join(dup)}")
        return df.drop_duplicates(subset=[key]).set_index(key, drop=False)

    acts = indexed("Activities", "Activity_ID")
    progress = indexed("Progress_EV", "WP_ID")
    readiness = indexed("Readiness", "Activity_ID")
    zones = indexed("Zones", "Zone_ID")
    hazards = indexed("Hazards", "Hazard_ID")
    crews = indexed("Crews", "Team_ID")
    equipment = indexed("Equipment", "Equipment_ID")
    milestones = indexed("Milestones", "Milestone_ID")
    system_rules = indexed("SIMOPS_System", "Hazard_ID")
    logic = sheets["Logic"].dropna(subset=["Pred_ID", "Succ_ID"]).copy()
    for c in ("Pred_ID", "Succ_ID", "Rel_Type"):
        logic[c] = logic[c].map(_text)
    logic["Lag_days"] = pd.to_numeric(logic["Lag_days"], errors="coerce").fillna(0).astype(int)

    # --- Activities: normalize types
    for c in ("Team_ID", "WP_ID", "Zone_ID", "Hazard_ID", "Shift", "Status", "Constraint_Type", "System_ID",
              "Milestone_ID", "Fixed_Window"):
        acts[c] = acts[c].map(_text)
    acts["Fixed"] = acts["Fixed_Window"].str.upper().eq("Y")
    acts["Equipment"] = acts["Equipment"].map(
        lambda v: tuple(e.strip() for e in _text(v).split(",") if e.strip()))
    for c in ("Duration_days", "Total_Float_days", "Prev_Total_Float_days", "Crew_Size"):
        acts[c] = pd.to_numeric(acts[c], errors="coerce")
        bad = acts.index[acts[c].isna()].tolist()
        if bad:
            problems.append(f"Activities.{c} must be a number: {', '.join(bad)}")
    for c in ("Start", "Constraint_Date"):
        acts[c] = pd.to_datetime(acts[c], errors="coerce")
    if acts["Start"].isna().any():
        problems.append("Activities.Start is missing for: " + ", ".join(acts.index[acts["Start"].isna()]))

    # --- Weights and data date
    weights = {}
    for _, r in sheets["Weights"].iterrows():
        if _text(r["Parameter"]):
            weights[_text(r["Parameter"])] = r["Value"]
    try:
        data_date = pd.Timestamp(weights["Data_Date"]).normalize()
    except Exception:
        problems.append("Weights sheet needs a Data_Date row with a date")
        data_date = pd.Timestamp("1970-01-01")

    # --- SIMOPS matrices: square, symmetric, valid outcomes
    def matrix(sheet):
        m = sheets[sheet].copy()
        m["Hazard_ID"] = m["Hazard_ID"].map(_text)
        m = m.set_index("Hazard_ID").drop(columns=[c for c in ("Hazard_Name",) if c in m.columns])
        m = m.map(_text)
        haz = list(hazards.index)
        if sorted(m.index) != sorted(haz) or sorted(m.columns) != sorted(haz):
            problems.append(f"'{sheet}' must list every Hazard_ID as both a row and a column")
            return m
        m = m.loc[haz, haz]
        bad = sorted({v for v in m.values.ravel() if v not in OUTCOMES})
        if bad:
            problems.append(f"'{sheet}' has values other than No / With controls / OK: {bad}")
        if not (m.values == m.values.T).all():
            problems.append(f"'{sheet}' is not symmetric (row A x column B must equal row B x column A)")
        return m

    same_zone = matrix("SIMOPS_SameZone")
    adjacent = matrix("SIMOPS_Adjacent")

    # --- Zones: numbers and neighbors
    for c in ("X_Min_m", "Y_Min_m", "X_Max_m", "Y_Max_m"):
        zones[c] = pd.to_numeric(zones[c], errors="coerce")
    neighbors = {z: {n.strip() for n in _text(zones.at[z, "Adjacent_Zones"]).split(",") if n.strip()}
                 for z in zones.index}
    for z, ns in neighbors.items():
        unknown = ns - set(zones.index)
        if unknown:
            problems.append(f"Zone {z} lists unknown neighbors: {', '.join(sorted(unknown))}")
        for n in ns & set(zones.index):
            if z not in neighbors[n]:
                warnings.append(f"Adjacency {z}-{n} was listed one way only; treated as two-way")
    for z in list(neighbors):
        for n in list(neighbors[z]):
            if n in neighbors:
                neighbors[n].add(z)

    # --- Cross-sheet references
    def refs(values, valid, label, allow_blank=False):
        bad = sorted({v for v in values if (v or not allow_blank) and v not in valid})
        if bad:
            problems.append(f"Unknown {label}: {', '.join(bad)}")

    refs(acts["Zone_ID"], zones.index, "Zone_ID in Activities")
    refs(acts["Hazard_ID"], hazards.index, "Hazard_ID in Activities")
    refs(acts["Team_ID"], crews.index, "Team_ID in Activities")
    refs(acts["WP_ID"], progress.index, "WP_ID in Activities")
    refs(acts["Milestone_ID"], milestones.index, "Milestone_ID in Activities", allow_blank=True)
    refs([e for eq in acts["Equipment"] for e in eq], equipment.index, "equipment in Activities")
    refs(acts["Shift"], SHIFTS, "Shift values (use Day, Night or Both)")
    refs(acts["Constraint_Type"], CONSTRAINTS, "Constraint_Type values", allow_blank=True)
    missing_cons = acts.index[(acts["Constraint_Type"] != "") & acts["Constraint_Date"].isna()].tolist()
    if missing_cons:
        problems.append("Constraint_Date missing for: " + ", ".join(missing_cons))
    refs(logic["Pred_ID"], acts.index, "Pred_ID in Logic")
    refs(logic["Succ_ID"], set(acts.index) | set(milestones.index), "Succ_ID in Logic")
    no_ready = [a for a in acts.index if a not in readiness.index]
    if no_ready:
        warnings.append("No readiness record (treated as not ready): " + ", ".join(no_ready))
    milestones["Deadline"] = pd.to_datetime(milestones["Deadline"], errors="coerce")
    if milestones["Deadline"].isna().any():
        problems.append("Milestones.Deadline must be a date")
    equipment["Units"] = pd.to_numeric(equipment["Units"], errors="coerce").fillna(1).astype(int)
    for c in ("Day_Crew_Available", "Night_Crew_Available"):
        crews[c] = pd.to_numeric(crews[c], errors="coerce").fillna(0).astype(int)

    if problems:
        raise ModelError(problems)

    map_settings = {}
    if "Map_Settings" in sheets:
        for _, r in sheets["Map_Settings"].iterrows():
            if _text(r.get("Setting")):
                map_settings[_text(r["Setting"])] = r["Value"]
    answer_key = sheets.get("Answer_Key")

    return SiteModel(activities=acts, logic=logic, progress=progress, readiness=readiness, zones=zones,
                     hazards=hazards, same_zone=same_zone, adjacent=adjacent, system_rules=system_rules,
                     crews=crews, equipment=equipment, milestones=milestones, weights=weights,
                     data_date=data_date, neighbors=neighbors, map_settings=map_settings,
                     answer_key=answer_key, warnings=warnings)
