"""Stage 2 - SIMOPS safety gate.

Two activities interact when their days AND shifts overlap. The outcome comes
from the rule that applies to where they are:
    same zone        -> SIMOPS_SameZone matrix
    neighboring zone -> SIMOPS_Adjacent matrix
    same system      -> SIMOPS_System rules (e.g. energization stops all work on that system)
    shared equipment -> one unit can only be in one place per shift
"No" is a clash (one activity must move). "With controls" is a condition to brief.
Safety is a gate, not a weight: no score can make a "No" acceptable.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from simops_model import SiteModel
from simops_schedule import PlanItem

SCOPE_ORDER = ("Same zone", "Adjacent zone", "Same system", "Equipment")


@dataclass(frozen=True)
class Interaction:
    a: str
    b: str
    outcome: str          # "No" or "With controls"
    scope: str            # one of SCOPE_ORDER
    rule: str
    slots: frozenset      # {(day, "D"/"N")}

    @property
    def days(self) -> list:
        return sorted({d for d, _ in self.slots})

    @property
    def shifts(self) -> list:
        return sorted({"Day" if s == "D" else "Night" for _, s in self.slots})

    @property
    def pair(self) -> frozenset:
        return frozenset((self.a, self.b))

    @property
    def is_clash(self) -> bool:
        return self.outcome == "No"


def _haz(model, h):
    return f"{h} {model.hazards.at[h, 'Hazard_Name']}"


def pair_interactions(model: SiteModel, a: str, b: str, pa: PlanItem, pb: PlanItem) -> list:
    """All rule hits for one pair of activities (empty list if they don't overlap or are compatible)."""
    common = pa.slots() & pb.slots()
    if not common:
        return []
    acts = model.activities
    A, B = acts.loc[a], acts.loc[b]
    ha, hb = A["Hazard_ID"], B["Hazard_ID"]
    hits = []
    if A["Zone_ID"] == B["Zone_ID"]:
        o = model.same_zone.at[ha, hb]
        if o != "OK":
            hits.append((o, "Same zone", f"Same zone: {_haz(model, ha)} x {_haz(model, hb)} = {o}"))
    elif B["Zone_ID"] in model.neighbors.get(A["Zone_ID"], set()):
        o = model.adjacent.at[ha, hb]
        if o != "OK":
            hits.append((o, "Adjacent zone", f"Adjacent zones: {_haz(model, ha)} x {_haz(model, hb)} = {o}"))
    if A["System_ID"] and A["System_ID"] == B["System_ID"]:
        for h in (ha, hb):
            if h in model.system_rules.index:
                o = model.system_rules.at[h, "Outcome"]
                hits.append((o, "Same system",
                             f"Same system {A['System_ID']}: {_haz(model, h)} stops all other work on the system"))
                break
    shared = set(A["Equipment"]) & set(B["Equipment"])
    single = sorted(e for e in shared if int(model.equipment.at[e, "Units"]) <= 1)
    if single:
        hits.append(("No", "Equipment", f"Equipment double-booked: {', '.join(single)} (one unit per shift)"))
    return [Interaction(a, b, o, scope, rule, frozenset(common)) for o, scope, rule in hits]


def find_interactions(model: SiteModel, plan: dict, ids: list) -> list:
    """Check every pair of the given activities (in sheet order) against the plan."""
    order = [a for a in model.activities.index if a in set(ids)]
    found = []
    for a, b in combinations(order, 2):
        found.extend(pair_interactions(model, a, b, plan[a], plan[b]))
    # Pooled equipment (Units > 1): flag shifts where bookings exceed the pool
    for e, units in model.equipment["Units"].items():
        if units <= 1:
            continue
        book = {}
        for a in order:
            if e in model.equipment_of(a):
                for slot in plan[a].slots():
                    book.setdefault(slot, []).append(a)
        for slot, users in book.items():
            if len(users) > units:
                for a, b in combinations(users, 2):
                    found.append(Interaction(a, b, "No", "Equipment",
                                             f"Equipment over-booked: {e} ({units} units per shift)", frozenset([slot])))
    return found


def crew_loads(model: SiteModel, plan: dict, ids) -> dict:
    """People needed per (team, day, shift)."""
    loads = {}
    for a in ids:
        team, crew = model.activities.at[a, "Team_ID"], int(model.activities.at[a, "Crew_Size"])
        for d, s in plan[a].slots():
            loads[(team, d, s)] = loads.get((team, d, s), 0) + crew
    return loads


def crew_capacity(model: SiteModel, team: str, shift_code: str) -> int:
    col = "Day_Crew_Available" if shift_code == "D" else "Night_Crew_Available"
    return int(model.crews.at[team, col])


def crew_overloads(model: SiteModel, plan: dict, ids) -> list:
    return [(k, v, crew_capacity(model, k[0], k[2])) for k, v in sorted(crew_loads(model, plan, ids).items())
            if v > crew_capacity(model, k[0], k[2])]


def equipment_bookings(model: SiteModel, plan: dict, ids) -> dict:
    book = {}
    for a in ids:
        for slot in plan[a].slots():
            for e in model.equipment_of(a):
                book.setdefault((e, *slot), []).append(a)
    return book
