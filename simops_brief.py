"""One-page coordination brief: decisions first, then moves to confirm, conditions and constraints.

The brief is the point of the tool: the meeting only discusses what the rules could not settle.
Rendered from one block structure into Markdown (preview, download) and HTML (print to PDF).
"""
from __future__ import annotations

import html

import pandas as pd

from simops_model import _text
from simops_pipeline import Results


def _d(model, day) -> str:
    return f"{model.date(day):%a %d %b}"


def _span(model, days, shifts) -> str:
    first, last = days[0], days[-1]
    when = _d(model, first) if first == last else f"{_d(model, first)} to {_d(model, last)}"
    return f"{when}, {' + '.join(s.lower() for s in shifts)} shift"


def _act(model, aid) -> str:
    a = model.activities.loc[aid]
    return f"{aid} {a['Activity_Name']} ({model.team_name(a['Team_ID'])})"


def _options(res: Results, r) -> list:
    m = res.model
    win, lose = r.keeps, r.moves
    if win is None:
        return ["Ask the owner to re-sequence one of the two fixed windows",
                "Check whether either window can run on the other shift"]
    opts = []
    if bool(m.activities.at[win, "Fixed"]):
        reason = _text(m.activities.at[win, "Fixed_Window_Reason"]) or "fixed window"
        opts.append(f"Ask the owner to move {win} ({reason.lower()})")
    ms = _text(m.activities.at[lose, "Milestone_ID"])
    days = len(r.clash.days)
    if ms:
        deadline = m.milestones.at[ms, "Deadline"]
        opts.append(f"Pause {lose} for the overlap and accept a {days}-day risk to {ms} "
                    f"{m.milestones.at[ms, 'Milestone_Name']} (due {deadline:%a %d %b})")
    opts.append(f"Add crew or re-sequence {lose} so it is clear of the {_d(m, r.clash.days[0])} window")
    return opts


def brief_blocks(res: Results) -> list:
    m, k = res.model, res.kpis
    end = m.data_date + pd.Timedelta(days=20)
    site = _text(m.map_settings.get("Image_File", "")).split("_")[0] or "Site"
    B = [("h1", "SIMOPS coordination brief"),
         ("p", f"{site} · data date {m.data_date:%a %d %b %Y}, lookahead to {end:%a %d %b %Y}. "
               "Decision support only: permits and the site SIMOPS matrix remain the authority."),
         ("lead", f"{k['activities']} activities checked → {k['clashes']} clashes found → {k['resolved']} settled "
                  f"by the rules → {k['decisions']} decision{'s' if k['decisions'] != 1 else ''} for this meeting.")]

    dec = sorted(res.decisions, key=lambda r: min(r.clash.slots))
    B.append(("h2", f"1. Decisions needed ({len(dec)})"))
    if not dec:
        B.append(("p", "None - every clash has a rule-based move."))
    for r in dec:
        c = r.clash
        B.append(("h3", f"{res.label(c)} · {c.scope.lower()} · {_span(m, c.days, c.shifts)}"))
        items = []
        if r.keeps:
            fixed = " - fixed window" if bool(m.activities.at[r.keeps, "Fixed"]) else ""
            items.append(("Keeps slot: ", _act(m, r.keeps) + fixed))
            sh = m.activities.at[r.moves, "Shift"]
            items.append(("Cannot move: ", f"{_act(m, r.moves)} - {res.schedule.tf[r.moves]} days float, "
                                           f"{'both shifts' if sh == 'Both' else sh.lower() + ' shift'}"))
        else:
            items.append(("Both fixed: ", f"{_act(m, c.a)} and {_act(m, c.b)}"))
        items.append(("Rule: ", c.rule))
        items.append(("Why it could not be settled: ", r.text.replace("Decisions needed: ", "")))
        B.append(("ul", items))
        B.append(("p", "Options for the meeting:"))
        B.append(("ol", [("", o) for o in _options(res, r)]))

    moves = sorted([r for r in res.resolutions if not r.is_decision], key=lambda r: min(r.clash.slots))
    B.append(("h2", f"2. Moves to confirm without discussion ({len(moves)})"))
    B.append(("table", ["ID", "When", "Rule", "Keeps slot", "Recommendation"],
              [[res.label(r.clash), _span(m, r.clash.days, r.clash.shifts), r.clash.scope, r.keeps or "-",
                r.text] for r in moves]))

    flags = sorted(res.flags, key=lambda f: min(f.slots))
    B.append(("h2", f"3. Conditions to brief at the pre-start ({len(flags)})"))
    items = []
    for f in flags:
        ha, hb = m.activities.at[f.a, "Hazard_ID"], m.activities.at[f.b, "Hazard_ID"]
        controls = "; ".join(dict.fromkeys(_text(m.hazards.at[h, "Typical_Controls"]) for h in (ha, hb)
                                           if h != "H12" and "Typical_Controls" in m.hazards.columns))
        items.append((f"{res.label(f)} {_span(m, f.days, f.shifts)}: ",
                      f"{f.a} with {f.b} ({m.activities.at[f.a, 'Zone_ID']}). Controls: {controls or 'standard JHA'}"))
    B.append(("ul", items or [("", "None")]))

    nr = res.readiness.loc[res.not_ready]
    nr = nr.assign(TF=[res.schedule.tf[a] for a in nr.index], Start=[res.schedule.es[a] for a in nr.index])
    nr = nr.sort_values(["TF", "Start"])
    B.append(("h2", f"4. Not ready - constraints to remove ({len(nr)})"))
    B.append(("table", ["Activity", "Starts", "Float", "Blocked by"],
              [[f"{a} {m.activities.at[a, 'Activity_Name']}", _d(m, r.Start),
                f"{r.TF} days{' (critical)' if r.TF <= 0 else ''}", r.Constraint_Note or r.Failed_Checks]
               for a, r in nr.iterrows()]))

    B.append(("h2", "5. Watch list"))
    used = [(a, int(m.activities.at[a, "Prev_Total_Float_days"]) - res.schedule.tf[a]) for a in m.activities.index]
    used = sorted([u for u in used if u[1] > 0], key=lambda u: -u[1])
    items = []
    if used:
        items.append(("Float used this week: ", ", ".join(f"{a} -{n}d" for a, n in used[:8])
                      + (f" and {len(used) - 8} more" if len(used) > 8 else "")))
    behind = []
    for wp in m.progress.index:
        pv = pd.to_numeric(m.progress.at[wp, "Planned_Hours_To_Date"], errors="coerce")
        ev = pd.to_numeric(m.progress.at[wp, "Earned_Hours_To_Date"], errors="coerce")
        if pd.notna(pv) and pd.notna(ev) and pv > 0 and ev / pv < 0.9:
            behind.append(f"{wp} (SPI {ev / pv:.2f})")
    if behind:
        items.append(("Packages behind plan: ", ", ".join(behind)))
    B.append(("ul", items or [("", "Nothing to flag")]))
    return B


def to_markdown(blocks: list) -> str:
    out = []
    for b in blocks:
        kind = b[0]
        if kind == "h1":
            out.append(f"# {b[1]}")
        elif kind == "h2":
            out.append(f"## {b[1]}")
        elif kind == "h3":
            out.append(f"### {b[1]}")
        elif kind == "p":
            out.append(b[1])
        elif kind == "lead":
            out.append(f"**{b[1]}**")
        elif kind in ("ul", "ol"):
            out.append("\n".join((f"{i}. " if kind == "ol" else "- ") + (f"**{lab.strip()}** " if lab else "") + txt
                                 for i, (lab, txt) in enumerate(b[1], start=1)))
        elif kind == "table":
            head, rows = b[1], b[2]
            if not rows:
                out.append("None")
                continue
            esc = lambda s: str(s).replace("|", "/")
            out.append("| " + " | ".join(head) + " |\n|" + "---|" * len(head) + "\n" +
                       "\n".join("| " + " | ".join(esc(c) for c in r) + " |" for r in rows))
    return "\n\n".join(out) + "\n"


def to_html(blocks: list, title: str = "SIMOPS coordination brief") -> str:
    e = html.escape
    parts = []
    for b in blocks:
        kind = b[0]
        if kind in ("h1", "h2", "h3"):
            parts.append(f"<{kind}>{e(b[1])}</{kind}>")
        elif kind == "p":
            parts.append(f"<p>{e(b[1])}</p>")
        elif kind == "lead":
            parts.append(f"<p class='lead'>{e(b[1])}</p>")
        elif kind in ("ul", "ol"):
            li = "".join(f"<li>{'<strong>' + e(lab) + '</strong>' if lab else ''}{e(txt)}</li>" for lab, txt in b[1])
            parts.append(f"<{kind}>{li}</{kind}>")
        elif kind == "table":
            if not b[2]:
                parts.append("<p>None</p>")
                continue
            th = "".join(f"<th>{e(h)}</th>" for h in b[1])
            trs = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in b[2])
            parts.append(f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>")
    css = """body{font-family:Arial,Helvetica,sans-serif;color:#1b1f24;max-width:960px;margin:28px auto;padding:0 20px;font-size:13px;line-height:1.45}
h1{color:#1f3b57;font-size:22px;margin-bottom:4px}h2{color:#1f3b57;font-size:16px;border-bottom:1px solid #d5dbe3;padding-bottom:3px;margin-top:22px}
h3{font-size:14px;color:#842029;margin:14px 0 6px}.lead{background:#eef3f8;border-left:4px solid #1f3b57;padding:8px 12px;font-weight:bold}
table{border-collapse:collapse;width:100%;margin:6px 0}th,td{border:1px solid #d5dbe3;padding:5px 7px;text-align:left;vertical-align:top}
th{background:#1f3b57;color:#fff;font-weight:bold}tr:nth-child(even) td{background:#f6f8fa}@media print{body{margin:0}}"""
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{e(title)}</title><style>{css}</style></head>"
            f"<body>{''.join(parts)}</body></html>")


def build_brief(res: Results) -> tuple:
    blocks = brief_blocks(res)
    return to_markdown(blocks), to_html(blocks)
