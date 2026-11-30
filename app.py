"""SIMOPS coordination agent - the screens (step 5).

Run locally:   streamlit run app.py
The rules engine lives in the simops_*.py modules; this file only lays out the screens.
"""
from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

from simops import ModelError, Weights, build_brief, check_answer_key, load_model, run
from simops_model import _text
from simops_viz import active_in_slot, gantt, team_colors, zone_map

ROOT = Path(__file__).parent
SAMPLE = ROOT / "SIMOPS_Agent_Data_Model_UMW-01.xlsx"
MAP_PNG = ROOT / "UMW-01_Zone_Map.png"
AUTHOR = {"name": "Sukhbat Davaatseren", "linkedin": "https://www.linkedin.com/in/sukhbat-davaatseren-pmp%C2%AE-asq-cssgb-30534938b/", "github": "https://github.com/Sukhbat0328/simops"}   # add your profile links here

st.set_page_config(page_title="SIMOPS coordination agent", page_icon=":material/engineering:", layout="wide")
st.html("<style>.block-container{padding-top:2.8rem;padding-bottom:2rem}"
        "[data-testid='stMetricValue']{font-size:1.9rem}</style>")


# --------------------------------------------------------------------------- data
@st.cache_data(show_spinner=False)
def read_bytes(path: str) -> bytes:
    return Path(path).read_bytes()


@st.cache_data(show_spinner="Reading the workbook...")
def get_model(data: bytes):
    return load_model(BytesIO(data))


@st.cache_data(show_spinner="Running the rules engine...")
def get_results(data: bytes, w: tuple):
    model = get_model(data)
    weights = replace(Weights.from_model(model), w_crit=w[0], w_down=w[1], w_rec=w[2], w_ms=w[3]).normalized()
    return run(model, weights)


def reset_weights(defaults: dict):
    for k, v in defaults.items():
        st.session_state[k] = v


with st.sidebar:
    st.markdown("### :material/engineering: SIMOPS coordination agent")
    st.caption("Ranks multi-team construction work by safety compatibility, critical path, earned value and "
               "dependencies, then writes the coordination brief.")
    source = st.radio("Data", ["Sample site UMW-01", "Upload a workbook"], key="source")
    data, using_sample = None, True
    if source == "Upload a workbook":
        up = st.file_uploader("Workbook (.xlsx)", type=["xlsx"], help="Same sheets and columns as the sample workbook")
        if up is not None:
            data, using_sample = up.getvalue(), False
        else:
            st.info("No file yet, so the sample site is shown.", icon=":material/info:")
    if data is None:
        data = read_bytes(str(SAMPLE))
    view = st.radio("Plan", ["Original lookahead", "Recommended plan"], key="view",
                    help="Recommended plan = the lookahead after the engine's moves. Only decisions remain.")

try:
    model = get_model(data)
except ModelError as err:
    st.error("The workbook could not be used:", icon=":material/error:")
    st.markdown("\n".join(f"- {p}" for p in err.problems))
    st.stop()

base_w = Weights.from_model(model)
defaults = dict(w_crit=round(base_w.w_crit, 2), w_down=round(base_w.w_down, 2),
                w_rec=round(base_w.w_rec, 2), w_ms=round(base_w.w_ms, 2))
for key, val in defaults.items():
    st.session_state.setdefault(key, val)

with st.sidebar:
    with st.expander("Priority weights (what-if)", icon=":material/tune:"):
        st.slider("Critical path (total float)", 0.0, 1.0, step=0.05, key="w_crit")
        st.slider("Downstream impact (successors)", 0.0, 1.0, step=0.05, key="w_down")
        st.slider("Recovery need (SPI)", 0.0, 1.0, step=0.05, key="w_rec")
        st.slider("Milestone pressure", 0.0, 1.0, step=0.05, key="w_ms")
        st.button("Reset to workbook defaults", on_click=reset_weights, args=(defaults,))
        st.caption("Weights are rescaled to add up to 1. Safety is never weighted: a SIMOPS 'No' is always a clash.")
    st.divider()
    st.caption("Fictional site and data, built as a portfolio prototype. Decision support only: permits and the "
               "site SIMOPS matrix remain the authority.")
    links = " · ".join(f"[{k.title()}]({v})" for k, v in AUTHOR.items() if k != "name" and v)
    st.caption(f"Built by {AUTHOR['name']}" + (f" · {links}" if links else ""))

w_now = tuple(st.session_state[k] for k in ("w_crit", "w_down", "w_rec", "w_ms"))
res = get_results(data, w_now)
m = res.model
acts = m.activities
recommended = view == "Recommended plan"
plan = res.rec_plan if recommended else res.plan
view_clashes = res.residual if recommended else res.clashes
view_flags = res.rec_flags if recommended else res.flags
stories = {}
if m.answer_key is not None and "Story" in m.answer_key.columns:
    for r in m.answer_key.itertuples():
        stories[frozenset((_text(r.Activity_A), _text(r.Activity_B)))] = _text(r.Story)


def span(days, shifts) -> str:
    d0, d1 = m.date(days[0]), m.date(days[-1])
    when = f"{d0:%a %d %b}" if days[0] == days[-1] else f"{d0:%a %d} to {d1:%a %d %b}"
    return f"{when}, {' + '.join(s.lower() for s in shifts)}"


def act_line(aid: str) -> str:
    return f"**{aid}** · {m.team_name(acts.at[aid, 'Team_ID'])}"


# --------------------------------------------------------------------------- header
site = _text(m.map_settings.get("Image_File", "")).split("_")[0] if using_sample else "Uploaded site"
st.title("SIMOPS coordination agent")
st.caption(f"{site} · data date {m.data_date:%a %d %b %Y} · 3-week lookahead · "
           f"{'recommended plan' if recommended else 'original lookahead'}")
k = res.kpis
cols = st.columns(6)
cols[0].metric("Activities", k["activities"], border=True)
cols[1].metric("Ready to start", k["ready"], border=True, help="Passed the readiness checks")
if recommended:
    cols[2].metric("Clashes left", k["residual"], delta=k["residual"] - k["clashes"], delta_color="inverse",
                   border=True, help="Clashes left after the engine's moves: only the decisions")
else:
    cols[2].metric("SIMOPS clashes", k["clashes"], border=True, help="Incompatible work in the same place, "
                   "neighboring zones, the same system or on the same equipment")
cols[3].metric("Settled by rules", k["resolved"], border=True)
cols[4].metric("Decisions needed", k["decisions"], border=True, help="Clashes the rules could not settle")
cols[5].metric("Critical activities", k["critical"], border=True, help="Total float of 0 days or less")

tabs = st.tabs([":material/map: Zone map", ":material/leaderboard: Priority board",
                ":material/report: Clashes & decisions", ":material/calendar_month: 3-week lookahead",
                ":material/checklist: Readiness", ":material/description: Meeting brief", ":material/info: How it works"])

# --------------------------------------------------------------------------- zone map
with tabs[0]:
    clash_opts = {}
    for c in sorted(res.clashes, key=lambda c: (min(c.slots), res.label(c))):
        z = acts.at[c.a, "Zone_ID"]
        clash_opts[f"{res.label(c)} · {span(c.days, c.shifts)} · {z}: {c.a} vs {c.b}"] = c
    if "map_day" not in st.session_state:
        busiest = {}
        for c in res.clashes:
            for slot in c.slots:
                busiest[slot] = busiest.get(slot, 0) + 1
        best = max(sorted(busiest), key=lambda s: busiest[s]) if busiest else (0, "D")
        st.session_state["map_day"] = best[0]
        st.session_state["map_shift"] = "Day" if best[1] == "D" else "Night"

    def jump():
        c = clash_opts.get(st.session_state.get("jump"))
        if c is not None:
            st.session_state["map_day"] = c.days[0]
            st.session_state["map_shift"] = c.shifts[0]

    c1, c2, c3 = st.columns([2.3, 3.2, 1.1], vertical_alignment="bottom")
    c1.selectbox("Jump to a clash", list(clash_opts), index=None, placeholder="Pick a clash...", key="jump",
                 on_change=jump)
    c2.select_slider("Day", options=list(range(21)), format_func=lambda d: f"{m.date(d):%a %d %b}", key="map_day")
    c3.segmented_control("Shift", ["Day", "Night"], key="map_shift", required=True)
    day, shift = st.session_state["map_day"], st.session_state["map_shift"]
    code = "D" if shift == "Day" else "N"
    slot = (day, code)
    left, right = st.columns([3.15, 1.3], gap="medium")
    with left:
        fig = zone_map(res, plan, day, code, view_clashes, view_flags, background=MAP_PNG if using_sample else None)
        st.plotly_chart(fig, config={"displayModeBar": False, "scrollZoom": False}, key="zonemap")
    with right:
        st.markdown(f"**{m.date(day):%A %d %B}, {shift.lower()} shift**")
        here = [c for c in view_clashes if slot in c.slots]
        for c in here:
            r = res.resolution(c)
            note = r.text if r else "New clash created by combining the moves: review it before the meeting"
            st.error(f"**{res.label(c)} {c.scope.lower()}:** {c.a} vs {c.b}  \n{note}", icon=":material/block:")
        if not here:
            st.success("No SIMOPS clashes on this shift", icon=":material/check_circle:")
        for f in [f for f in view_flags if slot in f.slots]:
            st.warning(f"**{res.label(f)} with controls:** {f.a} + {f.b}", icon=":material/warning:")
        active = active_in_slot(plan, res.ready, day, code)
        rows = [dict(Zone=acts.at[a, "Zone_ID"], Activity=a, Team=acts.at[a, "Team_ID"], Hazard=acts.at[a, "Hazard_ID"],
                     Crew=int(acts.at[a, "Crew_Size"])) for a in active]
        st.caption(f"{len(active)} activities on this shift (hover the map for details)")
        if rows:
            st.dataframe(pd.DataFrame(rows).sort_values(["Zone", "Activity"]), hide_index=True,
                         height=min(36 * len(rows) + 40, 420))

# --------------------------------------------------------------------------- priority board
with tabs[1]:
    st.markdown("Only ready activities compete for slots. The score explains itself: the reason that adds the most "
                "points comes first.")
    in_clash = {}
    for c in res.clashes:
        for a in (c.a, c.b):
            in_clash.setdefault(a, []).append(res.label(c))
    team_names = {t: m.team_name(t) for t in m.crews.index}
    pick = st.multiselect("Teams", list(team_names.values()), placeholder="All teams")
    sc = res.scores.copy()
    board = pd.DataFrame({
        "Rank": sc["Rank"], "Activity": sc.index,
        "Description": [acts.at[a, "Activity_Name"] for a in sc.index],
        "Score": sc["Score"], "Why this rank": sc["Why"], "Float (d)": sc["Total_Float"],
        "Clash": [", ".join(sorted(set(in_clash.get(a, [])))) or "" for a in sc.index],
        "Team": [acts.at[a, "Team_ID"] for a in sc.index], "Zone": [acts.at[a, "Zone_ID"] for a in sc.index],
        "Releases": sc["Successors"], "SPI": sc["SPI"],
        "Milestone": [f"{r.Milestone_ID} in {int(r.Days_To_Milestone)} d" if r.Milestone_ID else "-"
                      for r in sc.itertuples()]})
    if pick:
        board = board[board["Team"].map(team_names).isin(pick)]
    st.dataframe(board, hide_index=True, height=620, column_config={
        "Rank": st.column_config.NumberColumn(width=50),
        "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.1f", width=120),
        "SPI": st.column_config.NumberColumn("SPI", format="%.2f"),
        "Description": st.column_config.TextColumn(width=260),
        "Why this rank": st.column_config.TextColumn(width=520)})
    w = res.weights
    st.caption(f"Score = {w.w_crit:.0%} critical path + {w.w_down:.0%} downstream impact + {w.w_rec:.0%} recovery "
               f"need (SPI) + {w.w_ms:.0%} milestone pressure. Change the weights in the sidebar to test the ranking.")

# --------------------------------------------------------------------------- clashes & decisions


def clash_card(r):
    c = r.clash
    with st.container(border=True):
        head, badge_col = st.columns([4.2, 1.3], vertical_alignment="center")
        head.markdown(f"#### {res.label(c)} · {c.scope} · {span(c.days, c.shifts)}")
        with badge_col:
            if r.is_decision:
                st.badge("Decision needed", color="red", icon=":material/gavel:")
            elif r.action == "Delay":
                st.badge(f"Delay {r.delay_days} d", color="orange", icon=":material/schedule:")
            else:
                st.badge(f"Move to {r.new_shift.lower()} shift", color="green", icon=":material/swap_horiz:")
        ca, cb = st.columns(2)
        for col, aid, score in ((ca, c.a, r.score_a), (cb, c.b, r.score_b)):
            with col:
                A = acts.loc[aid]
                role = ("Keeps slot" if aid == r.keeps else "Cannot move" if r.is_decision else "Moves")
                color = "green" if role == "Keeps slot" else "red" if role == "Cannot move" else "orange"
                st.badge(role, color=color)
                st.markdown(f"{act_line(aid)}  \n{A['Activity_Name']}")
                shift_txt = "both shifts" if A["Shift"] == "Both" else f"{A['Shift'].lower()} shift"
                st.caption(f"Zone {A['Zone_ID']} · score {score:.1f} · float {res.schedule.tf[aid]} d · "
                           f"{shift_txt}{' · fixed window' if A['Fixed'] else ''}")
        st.markdown(f"**Recommendation:** {r.text}")
        st.caption(f"Rule: {c.rule}")
        if stories.get(c.pair):
            st.caption(f"Context: {stories[c.pair]}")


with tabs[2]:
    if recommended:
        st.info("This analysis is for the original lookahead. The recommended plan applies every move below.",
                icon=":material/info:")
    dec = sorted(res.decisions, key=lambda r: min(r.clash.slots))
    moves = sorted([r for r in res.resolutions if not r.is_decision], key=lambda r: min(r.clash.slots))
    st.subheader(f"Decisions for the meeting ({len(dec)})")
    for r in dec:
        clash_card(r)
    if not dec:
        st.success("Every clash has a rule-based move.")
    st.subheader(f"Settled by the rules ({len(moves)})")
    for r in moves:
        clash_card(r)
    st.subheader(f"Allowed with controls ({len(res.flags)})")
    for f in res.flags:
        st.warning(f"**{res.label(f)}** · {span(f.days, f.shifts)} · {f.a} + {f.b}  \n{f.rule}", icon=":material/warning:")

# --------------------------------------------------------------------------- lookahead
with tabs[3]:
    g1, g2, g3 = st.columns([1.1, 2, 2])
    group = g1.segmented_control("Group by", ["Zone", "Team"], default="Zone", key="g_group", required=True)
    zf = g2.multiselect("Zones", list(m.zones.index), placeholder="All zones", key="g_zones")
    tf_ = g3.multiselect("Teams", [m.team_name(t) for t in m.crews.index], placeholder="All teams", key="g_teams")
    ids = [a for a in acts.index if (not zf or acts.at[a, "Zone_ID"] in zf)
           and (not tf_ or m.team_name(acts.at[a, "Team_ID"]) in tf_)]
    colors = team_colors(m)
    chips = "".join(f"<span style='display:inline-flex;align-items:center;margin:0 16px 4px 0;font-size:0.85rem'>"
                    f"<span style='width:12px;height:12px;border-radius:2px;margin-right:6px;background:{colors[t]}'>"
                    f"</span>{m.team_name(t)}</span>" for t in dict.fromkeys(acts.loc[ids, "Team_ID"]))
    st.html(f"<div style='display:flex;flex-wrap:wrap'>{chips}</div>")
    st.caption("Plain bar = day shift · hatched = night · cross-hatched = both shifts · red outline = in a clash · "
               "faded = not ready · dotted lines = milestone deadlines. Hover a bar for details.")
    if ids:
        st.plotly_chart(gantt(res, plan, ids, view_clashes, group_by=group or "Zone", not_ready=set(res.not_ready)),
                        config={"displayModeBar": False}, key="gantt")
    else:
        st.info("No activities match the filters.")

# --------------------------------------------------------------------------- readiness
with tabs[4]:
    nr = res.readiness.loc[res.not_ready]
    rows = []
    for a, r in nr.iterrows():
        rows.append({"Activity": a, "Description": acts.at[a, "Activity_Name"], "Zone": acts.at[a, "Zone_ID"],
                     "Starts": m.date(res.schedule.es[a]).date(), "Float (d)": res.schedule.tf[a],
                     "Note": r.Constraint_Note, "Blocked by": r.Failed_Checks})
    table = pd.DataFrame(rows).sort_values(["Float (d)", "Starts"]) if rows else pd.DataFrame()
    crit = table[table["Float (d)"] <= 0] if rows else table
    st.markdown(f"**{len(res.not_ready)} activities are not ready** and are kept out of the clash check until "
                "their constraints are removed.")
    for _, r in crit.iterrows():
        st.error(f"**{r['Activity']}** is on the critical path and not ready: {r['Note'] or r['Blocked by']}",
                 icon=":material/priority_high:")
    if rows:
        st.dataframe(table, hide_index=True, column_config={
            "Starts": st.column_config.DateColumn(format="ddd D MMM"),
            "Description": st.column_config.TextColumn(width=300),
            "Note": st.column_config.TextColumn(width=520)})
    with st.expander("All readiness checks"):
        full = m.readiness.drop(columns=[c for c in ("Activity_Name",) if c in m.readiness.columns]).copy()
        full.insert(1, "Engine says", ["Ready" if res.readiness.at[a, "Ready"] else "Not ready" for a in full.index])
        st.dataframe(full, hide_index=True)

# --------------------------------------------------------------------------- meeting brief
with tabs[5]:
    md, html_doc = build_brief(res)
    st.markdown(f"#### {k['activities']} activities → {k['clashes']} clashes → {k['resolved']} settled by the rules → "
                f"{k['decisions']} decision{'s' if k['decisions'] != 1 else ''} for the meeting")
    st.caption("This is where meeting time is saved: the planner confirms the rule-based moves before the meeting, "
               "so the coordination meeting only discusses the decisions.")
    with st.container(horizontal=True):
        st.download_button("Download Markdown", md, file_name="SIMOPS_brief.md", mime="text/markdown",
                           icon=":material/download:")
        st.download_button("Download HTML (print to PDF)", html_doc, file_name="SIMOPS_brief.html",
                           mime="text/html", icon=":material/print:")
    preview = "\n".join(("##### " + ln[4:]) if ln.startswith("### ") else ("#### " + ln[3:]) if ln.startswith("## ")
                        else ("### " + ln[2:]) if ln.startswith("# ") else ln for ln in md.splitlines())
    with st.container(border=True):
        st.markdown(preview)

# --------------------------------------------------------------------------- how it works
with tabs[6]:
    left, right = st.columns([1.25, 1], gap="large")
    with left:
        st.markdown("#### The pipeline")
        st.graphviz_chart("""digraph {
            rankdir=TB; bgcolor="transparent"; nodesep=0.3; ranksep=0.25;
            node [shape=box, style="rounded,filled", fillcolor="#EEF3F8", color="#1F3B57", fontname="Helvetica",
                  fontsize=12, width=3.2];
            edge [color="#1F3B57"];
            data [label="Excel data model: P6 lookahead, FLA progress,\\nAutoCAD zones, SIMOPS matrix"];
            r [label="1 Readiness\\ncan it start?"];
            s [label="2 Safety gate\\nclash = must move", fillcolor="#FBE3E6", color="#D7263D"];
            p [label="3 Priority\\nfloat + EV + logic"];
            q [label="4 Sequence\\nwho goes first"];
            o [label="Zone map, ranked board, recommended plan,\\nmeeting brief", fillcolor="#E3F1EA", color="#0F5132"];
            data -> r -> s -> p -> q -> o;
        }""")
        st.markdown(
            "1. **Readiness**: work pack, RFIs, materials, QA, hold points, equipment, transport slot and crew. "
            "Anything not ready is listed, not scheduled.\n"
            "2. **Safety gate**: two activities that overlap in date and shift are checked against the SIMOPS matrix "
            "for the same zone, neighboring zones, a shared system (isolation boundary) and shared equipment. "
            "A 'No' is a clash. Safety is a gate, never a weight.\n"
            "3. **Priority**: total float from the forward and backward pass, downstream successors, the work "
            "package's SPI and days to the subsystem milestone, each scored 0 to 100.\n"
            "4. **Sequence**: fixed windows (blasts, energization, owner slots) keep their slot; otherwise the higher "
            "score does. The other activity moves to the other shift, or is delayed within its float. If neither "
            "works, the clash becomes a decision for the meeting.")
    with right:
        st.markdown("#### Engine self-test")
        check = check_answer_key(get_results(data, tuple(defaults.values())))
        if not check.get("available"):
            st.info("This workbook has no Answer_Key sheet, so there is nothing to test against.")
        elif check["passed"]:
            st.success(f"Passed against the workbook's Answer_Key (default weights): {check['clashes'][0]}/"
                       f"{check['clashes'][1]} clashes, {check['flags'][0]}/{check['flags'][1]} conditions, "
                       f"{check['not_ready'][0]}/{check['not_ready'][1]} not-ready, {check['resolutions'][0]}/"
                       f"{check['resolutions'][1]} resolutions.", icon=":material/verified:")
        else:
            st.warning(f"Differences from the Answer_Key: {check['details']}")
        st.markdown("#### The data")
        st.markdown("A fictional underground maintenance workshop: 12 zones, 6 teams (Civil, M&P, E&I, ground support, "
                    "ventilation, owner operations), 56 activities, day and night shifts. Zones come from an AutoCAD "
                    "sketch (DXF); the schedule mirrors a P6 three-week lookahead and FLA earned hours.")
        st.download_button("Download the sample workbook", read_bytes(str(SAMPLE)),
                           file_name=SAMPLE.name, icon=":material/table:")
        st.markdown("#### Built with")
        st.markdown("Python · pandas · Streamlit · Plotly · Excel data model · AutoCAD DXF zones (ezdxf)")
        st.caption("Decision support only. Permits, the site SIMOPS matrix and the people who sign them remain the "
                   "authority.")
