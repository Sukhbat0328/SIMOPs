"""Plotly figures for the app: the zone map and the 3-week lookahead (Gantt)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from PIL import Image

from simops_model import SiteModel, _text
from simops_pipeline import Results

CLASH = "#D7263D"
FLAG = "#E39B17"
INK = "#1F3B57"
FALLBACK = ["#2E6DB4", "#D4A017", "#8C6D46", "#2A9D8F", "#7B4EA3", "#6B7280", "#C2410C", "#0E7490"]


def team_colors(model: SiteModel) -> dict:
    colors = {}
    for i, t in enumerate(model.crews.index):
        c = _text(model.crews.at[t, "Map_Color"]) if "Map_Color" in model.crews.columns else ""
        colors[t] = c if c.startswith("#") and len(c) == 7 else FALLBACK[i % len(FALLBACK)]
    return colors


def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def active_in_slot(plan: dict, ids, day: int, shift_code: str) -> list:
    return [a for a in ids if (day, shift_code) in plan[a].slots()]


def world_extent(model: SiteModel):
    ms = model.map_settings
    try:
        return (float(ms["World_X_Min_m"]), float(ms["World_X_Max_m"]), float(ms["World_Y_Min_m"]),
                float(ms["World_Y_Max_m"]))
    except (KeyError, TypeError, ValueError):
        z = model.zones
        pad = 8
        return (z["X_Min_m"].min() - pad, z["X_Max_m"].max() + pad, z["Y_Min_m"].min() - pad, z["Y_Max_m"].max() + pad)


def _rect(x0, y0, x1, y1):
    return [x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0]


def zone_map(res: Results, plan: dict, day: int, shift_code: str, clashes: list, flags: list,
             background: Path | None = None, height: int = 470) -> go.Figure:
    m = res.model
    acts, zones = m.activities, m.zones
    colors = team_colors(m)
    x_min, x_max, y_min, y_max = world_extent(m)
    fig = go.Figure()
    if background is not None and Path(background).exists():
        fig.add_layout_image(source=Image.open(background), xref="x", yref="y", x=x_min, y=y_max,
                             sizex=x_max - x_min, sizey=y_max - y_min, sizing="stretch", layer="below")
    else:
        for z in zones.itertuples():
            xs, ys = _rect(z.X_Min_m, z.Y_Min_m, z.X_Max_m, z.Y_Max_m)
            fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#2F3A45", width=1.5),
                                     hoverinfo="skip", showlegend=False))
            fig.add_annotation(x=(z.X_Min_m + z.X_Max_m) / 2, y=(z.Y_Min_m + z.Y_Max_m) / 2, text=f"<b>{z.Zone_ID}</b>",
                               showarrow=False, font=dict(size=13, color=INK))

    active = active_in_slot(plan, res.ready, day, shift_code)
    scores = res.scores["Score"].to_dict()
    teams_here = []
    for z in zones.itertuples():
        here = sorted([a for a in active if acts.at[a, "Zone_ID"] == z.Zone_ID], key=lambda a: -scores.get(a, 0))
        if not here:
            xs, ys = _rect(z.X_Min_m, z.Y_Min_m, z.X_Max_m, z.Y_Max_m)
            fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor="rgba(0,0,0,0)", line=dict(width=0),
                                     mode="lines", hoverinfo="text", showlegend=False,
                                     text=f"<b>{z.Zone_ID} {z.Zone_Name}</b><br>No work this shift"))
            continue
        width = (z.X_Max_m - z.X_Min_m) / len(here)
        for i, a in enumerate(here):
            A = acts.loc[a]
            team = A["Team_ID"]
            teams_here.append(team)
            x0 = z.X_Min_m + i * width
            xs, ys = _rect(x0, z.Y_Min_m, x0 + width, z.Y_Max_m)
            tip = (f"<b>{a}</b> {A['Activity_Name']}<br>{m.team_name(team)} - {A['Hazard_ID']} "
                   f"{m.hazards.at[A['Hazard_ID'], 'Hazard_Name']}<br>Zone {z.Zone_ID} {z.Zone_Name}"
                   f"<br>Crew {int(A['Crew_Size'])} - float {res.schedule.tf[a]} d - score {scores.get(a, 0):.1f}")
            fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor=rgba(colors[team], 0.42),
                                     line=dict(color="white", width=1), mode="lines", hoverinfo="text", text=tip,
                                     hoverlabel=dict(bgcolor="white"), showlegend=False))

    def zone_box(zid, color, dash, width):
        z = zones.loc[zid]
        fig.add_shape(type="rect", x0=z.X_Min_m, y0=z.Y_Min_m, x1=z.X_Max_m, y1=z.Y_Max_m,
                      line=dict(color=color, width=width, dash=dash), fillcolor="rgba(0,0,0,0)")

    def badge(x, y, text, color):
        fig.add_annotation(x=x, y=y, text=f"<b>{text}</b>", showarrow=False, font=dict(color="white", size=12),
                           bgcolor=color, bordercolor=color, borderpad=3, xanchor="left", yanchor="top")

    def connect(za, zb, text, color):
        a, b = zones.loc[za], zones.loc[zb]
        ax, ay = (a.X_Min_m + a.X_Max_m) / 2, (a.Y_Min_m + a.Y_Max_m) / 2
        bx, by = (b.X_Min_m + b.X_Max_m) / 2, (b.Y_Min_m + b.Y_Max_m) / 2
        fig.add_shape(type="line", x0=ax, y0=ay, x1=bx, y1=by, line=dict(color=color, width=3, dash="dot"))
        fig.add_annotation(x=(ax + bx) / 2, y=(ay + by) / 2, text=f"<b>{text}</b>", showarrow=False,
                           font=dict(color="white", size=12), bgcolor=color, borderpad=3)

    slot = (day, shift_code)
    for f in [f for f in flags if slot in f.slots]:
        za, zb = acts.at[f.a, "Zone_ID"], acts.at[f.b, "Zone_ID"]
        for zid in {za, zb}:
            zone_box(zid, FLAG, "dash", 3)
        z = zones.loc[za]
        badge(z.X_Max_m - 4.2, z.Y_Max_m - 0.6, res.label(f), FLAG)
    for c in [c for c in clashes if slot in c.slots]:
        za, zb = acts.at[c.a, "Zone_ID"], acts.at[c.b, "Zone_ID"]
        for zid in {za, zb}:
            zone_box(zid, CLASH, "solid", 4)
        if za == zb:
            z = zones.loc[za]
            badge(z.X_Min_m + 0.6, z.Y_Max_m - 0.6, res.label(c), CLASH)
        else:
            connect(za, zb, f"{res.label(c)} {c.scope.lower()}", CLASH)

    for team in dict.fromkeys(teams_here):
        fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=m.team_name(team),
                                 marker=dict(size=13, symbol="square", color=rgba(colors[team], 0.75))))
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="lines", name="Clash (must move)", line=dict(color=CLASH, width=4)))
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="lines", name="Allowed with controls",
                             line=dict(color=FLAG, width=3, dash="dash")))
    fig.update_xaxes(range=[x_min, x_max], visible=False, constrain="domain")
    fig.update_yaxes(range=[y_min, y_max], visible=False, scaleanchor="x", scaleratio=1, constrain="domain")
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=0, b=0), plot_bgcolor="white", paper_bgcolor="white",
                      legend=dict(orientation="h", yanchor="top", y=-0.01, xanchor="left", x=0, font=dict(size=12)),
                      hoverlabel=dict(font_size=12), dragmode="pan")
    return fig


def gantt(res: Results, plan: dict, ids: list, clashes: list, group_by: str = "Zone",
          not_ready: set | None = None) -> go.Figure:
    m = res.model
    acts = m.activities
    colors = team_colors(m)
    in_clash = {}
    for c in clashes:
        for a in (c.a, c.b):
            in_clash.setdefault(a, []).append(res.label(c))
    rows = []
    for a in ids:
        A, p = acts.loc[a], plan[a]
        name = A["Activity_Name"]
        short = name if len(name) <= 46 else name[:44] + "..."
        group = A["Zone_ID"] if group_by == "Zone" else m.team_name(A["Team_ID"])
        rows.append(dict(Activity_ID=a, Label=f"{group} | {a}  {short}", Group=group, Team=m.team_name(A["Team_ID"]),
                         TeamID=A["Team_ID"], Start=m.date(p.start), End=m.date(p.end), Shift=p.shift,
                         Float=res.schedule.tf[a], Clash=", ".join(sorted(set(in_clash.get(a, [])))) or "-",
                         Name=name, StartDay=p.start))
    df = pd.DataFrame(rows).sort_values(["Group", "StartDay", "Activity_ID"])
    cmap = {m.team_name(t): c for t, c in colors.items()}
    fig = px.timeline(df, x_start="Start", x_end="End", y="Label", color="Team", color_discrete_map=cmap,
                      custom_data=["Activity_ID", "Name", "Shift", "Float", "Clash"])
    fig.update_traces(hovertemplate="<b>%{customdata[0]}</b> %{customdata[1]}<br>Shift: %{customdata[2]}"
                                    " - float %{customdata[3]} d<br>Clash: %{customdata[4]}<extra></extra>")
    pattern = {"Day": "", "Night": "/", "Both": "x"}
    for tr in fig.data:
        cds = list(tr.customdata)
        tr.marker.line.color = [CLASH if cd[0] in in_clash else "rgba(0,0,0,0.25)" for cd in cds]
        tr.marker.line.width = [3 if cd[0] in in_clash else 0.5 for cd in cds]
        tr.marker.pattern.shape = [pattern.get(cd[2], "") for cd in cds]
        tr.marker.pattern.fillmode = "overlay"
        tr.marker.pattern.fgcolor = "rgba(255,255,255,0.9)"
        tr.marker.pattern.size = 6
        tr.marker.opacity = [0.35 if (not_ready and cd[0] in not_ready) else 1.0 for cd in cds]
        tr.showlegend = False
    order = df["Label"].tolist()
    fig.update_yaxes(categoryorder="array", categoryarray=order, autorange="reversed", title=None,
                     tickfont=dict(size=11))
    start, end = m.data_date, m.data_date + pd.Timedelta(days=21)
    fig.update_xaxes(range=[start - pd.Timedelta(hours=12), end + pd.Timedelta(hours=12)], dtick=86400000,
                     tickformat="%d<br>%a", tickangle=0, side="top", showgrid=True, gridcolor="#EEF1F4",
                     title=dict(text=f"{start:%B %Y}", font=dict(size=12)), tickfont=dict(size=10))
    for ms in m.milestones.itertuples():
        if start <= ms.Deadline < end:
            x = ms.Deadline + pd.Timedelta(days=1)
            fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, yref="paper", line=dict(color="#6B7280", dash="dot", width=1))
            fig.add_annotation(x=x, y=0, yref="paper", text=ms.Milestone_ID, showarrow=False, yanchor="top",
                               font=dict(size=10, color="#6B7280"))
    fig.update_layout(height=max(360, 23 * len(df) + 120), margin=dict(l=10, r=10, t=70, b=30),
                      showlegend=False, plot_bgcolor="white", bargap=0.25)
    return fig
