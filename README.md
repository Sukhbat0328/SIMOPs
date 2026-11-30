# SIMOPS coordination agent

Prioritizes work between teams on a construction site by **safety compatibility (SIMOPS), critical path, earned value and dependencies**, then writes the one-page coordination brief.

> It started from a field practice: walking through SIMOPS on the project AutoCAD sketch cut our coordination meeting by 15 minutes. This prototype does that cross-check *before* the meeting, so the meeting only handles the decisions.

**Live demo:** https://simops-yxxn9v8xkopevatcrtvfww.streamlit.app/

![Zone map](1_zone_map.png)

On the sample site: **56 activities → 8 clashes → 7 settled by the rules → 1 decision for the meeting.**

## What you can do in the app

| Screen | What it shows |
|---|---|
| **Zone map** | Who works where on each day and shift, drawn on the site sketch. Clashes are outlined in red; clashes between neighboring zones, on a shared system or over shared equipment are linked with a dotted line. Jump straight to any clash. |
| **Priority board** | Every ready activity ranked 0-100, with the reason in plain words. |
| **Clashes & decisions** | For each clash: who keeps the slot, who moves and how. Clashes the rules cannot settle become decisions for the meeting. |
| **3-week lookahead** | Gantt by zone or team. Switch between the original lookahead and the recommended plan. |
| **Readiness** | What is blocked and why (open RFI, materials, hold point, ...), critical items first. |
| **Meeting brief** | Decisions first, then moves to confirm, conditions to brief and constraints to remove. Download as Markdown or HTML (print to PDF). |
| **What-if** | Change the priority weights in the sidebar and watch the ranking and the resolutions change, or upload your own workbook. |

![Recommended plan](2_zone_map_recommended.png)

<p>
<img src="3_priority_board.png" width="49%" alt="Priority board">
<img src="4_clashes_and_decisions.png" width="49%" alt="Clashes and decisions">
<img src="5_lookahead.png" width="49%" alt="3-week lookahead">
<img src="6_meeting_brief.png" width="49%" alt="Meeting brief">
</p>

## How the engine works

The engine is a four-stage pipeline in the `simops_*.py` modules. Each stage is one module, so each one can be explained and tested on its own.

| Stage | Module | Question it answers |
|---|---|---|
| Load | `simops_model.py` | Is the workbook complete and consistent? (IDs, matrices, dates) |
| Schedule | `simops_schedule.py` | Forward and backward pass: total float and downstream successors for every activity |
| 1 Readiness | `simops_readiness.py` | Can it start? Work pack, RFIs, materials, QA, hold point, equipment, transport slot, crew |
| 2 Safety gate | `simops_safety.py` | Do two overlapping activities conflict? Same zone, neighboring zone, same system (isolation boundary) or same equipment, using the SIMOPS matrix |
| 3 Priority | `simops_priority.py` | Score 0-100 = 40% critical path + 25% downstream impact + 20% recovery need (SPI) + 15% milestone pressure |
| 4 Sequence | `simops_sequence.py` | Who keeps the slot (fixed windows first, then score) and how the other moves: other shift, then delay within float, else a decision |
| Output | `simops_brief.py`, `simops_viz.py` | Meeting brief, zone map and Gantt |

Design choices worth knowing:
- **Safety is a gate, not a weight.** A SIMOPS "No" is always a clash; the score only decides which activity moves.
- **Fixed windows win.** Blasts, energization and owner slots keep their slot even when the other activity scores higher (see clash C4).
- **Each clash is resolved on its own** against the original plan, then the moves are combined and re-checked, so any leftover clash is visible.
- **Fail conservatively.** An activity with no readiness record counts as not ready.

## Run it locally

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Use the engine without the app:

```python
from simops import load_model, run, build_brief
results = run(load_model("SIMOPS_Agent_Data_Model_UMW-01.xlsx"))
print(results.kpis)
markdown, html = build_brief(results)
```

## Test it

```bash
pip install -r requirements-dev.txt
pytest -q
```

The workbook's **Answer_Key** sheet is the test oracle: 8 planted clashes, 1 decoy that only appears if the readiness filter is skipped, 3 other not-ready activities, 2 "with controls" conditions, and the expected resolution for every clash. The app runs the same self-test live on the *How it works* tab.

## Deploy on Streamlit Community Cloud

1. Push this folder to a public GitHub repository.
2. In Streamlit Community Cloud, create a new app from that repository, with `app.py` as the main file.
3. Under *Advanced settings*, choose Python 3.12 or newer (pandas 3 needs 3.11+), then deploy.
4. Put the link at the top of this README, on your resume and on LinkedIn.

## Project structure

All files sit at the top level (no folders), so the repo can be uploaded straight from the browser.

```
app.py                          Streamlit screens (step 5)
simops.py                       engine entry point: load_model, run, build_brief
simops_model.py                 load + validate the workbook
simops_schedule.py              CPM forward/backward pass, shift-level plan
simops_readiness.py             stage 1
simops_safety.py                stage 2 - SIMOPS clash detection
simops_priority.py              stage 3 - scoring and the "why" text
simops_sequence.py              stage 4 - resolutions and the recommended plan
simops_pipeline.py              run() and the Answer_Key self-check
simops_brief.py                 meeting brief (Markdown / HTML)
simops_viz.py                   zone map and Gantt (Plotly)
test_engine.py                  14 tests against the Answer_Key
SIMOPS_Agent_Data_Model_UMW-01.xlsx   Excel data model (17 sheets, see its README tab)
UMW-01_Zone_Sketch.dxf          AutoCAD zone sketch (meters, layer ZONES)
UMW-01_Zone_Map.png             base map for the zone screen
read_zones_from_dxf.py          rebuilds the zone table from the DXF
1_zone_map.png ... 7_how_it_works.png   screenshots
```

## Data

The sample site **UMW-01** is fictional: an underground maintenance workshop with 12 zones, 6 teams (Civil, M&P, E&I, ground support, ventilation, owner operations) and 56 activities in a 3-week lookahead on day and night shifts. The data structure mirrors real project controls inputs (P6 lookahead, FLA earned hours, readiness checklist, SIMOPS matrix), but no names, drawings, schedules or numbers come from a real project.

## Roadmap

- **Agent layer:** an LLM that explains the ranking, answers what-ifs by calling the engine ("what if the crane is down Tuesday?") and drafts the shift notice for crews in English and Mongolian.
- Route blocking (a drift pour cuts off every zone behind it), zone states (live fuel after first fill, energized after energization) and partial-shift moves.

## Disclaimer

Decision support only. Permits, the site SIMOPS matrix and the people who sign them remain the authority.

---
Built by Sukhbat Davaatseren
