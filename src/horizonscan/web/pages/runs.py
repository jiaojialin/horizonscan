"""Runs: the running run stage by stage, past runs with status and alerts, telemetry charts, run reports."""
from __future__ import annotations

from collections import defaultdict

import plotly.graph_objects as go
from dash import Input, Output, dcc, html

from ...config import get_config
from ...schemas import Alert, ReviewCase, Run
from ...storage import get_storage

STAGES = ["queued", "check", "learn", "harvest", "cluster", "retrieve", "synthesize", "check_output", "route", "done"]
SERIES = ["#2f5d8a", "#c26b2c", "#3d8b5a", "#8a4f9e", "#b3485f"]


def _runs(limit: int = 60) -> list[Run]:
    runs = get_storage().all(Run)
    return sorted(runs, key=lambda r: r.started_at, reverse=True)[:limit]


def live_view():
    active = [r for r in _runs() if r.status in ("queued", "running")]
    if not active:
        return html.P("No run is running. Start one with Run now on the Profiles page.", className="muted")
    out = []
    for r in active:
        i = STAGES.index(r.stage) if r.stage in STAGES else 0
        pct = int(100 * i / (len(STAGES) - 1))
        out.append(html.Div(className="card", children=[
            html.Div(className="row", children=[html.B(r.profile_id), html.Span(r.run_id, className="muted"),
                                                html.Span(f"stage: {r.stage}", className="status-running"),
                                                html.Span(f"{r.llm_calls} LLM calls · {r.tokens:,} tokens", className="muted")]),
            html.Div(className="progress", style={"marginTop": "8px"}, children=html.Div(style={"width": f"{pct}%"})),
            html.Div(" → ".join(STAGES[1:-1]), className="muted", style={"fontSize": ".8rem", "marginTop": "4px"}),
        ]))
    return out


def history_view():
    st = get_storage()
    alerts = defaultdict(list)
    for a in st.all(Alert):
        if a.run_id:
            alerts[a.run_id].append(a)
    rows = []
    for r in _runs():
        if r.status in ("queued", "running"):
            continue
        secs = int((r.ended_at - r.started_at).total_seconds()) if r.ended_at else 0
        al = alerts.get(r.run_id, [])
        rows.append(html.Tr([
            html.Td(f"{r.started_at:%Y-%m-%d %H:%M}"), html.Td(r.profile_id), html.Td(r.mode),
            html.Td(r.status.replace("_", " "), className=f"status-{r.status}"),
            html.Td(f"{r.llm_calls}"), html.Td(f"{r.tokens:,}"), html.Td(f"{secs // 60}m {secs % 60}s"),
            html.Td([html.Div(f"{a.kind}: {a.message[:120]}", className="muted") for a in al[:3]]),
            html.Td(html.A("report", href=f"/report/{r.run_id}", target="_blank")),
        ]))
    return html.Table(className="t", children=[
        html.Thead(html.Tr([html.Th(x) for x in ["Started", "Profile", "Mode", "Status", "LLM calls", "Tokens", "Time",
                                                 "Alerts", ""]])),
        html.Tbody(rows or [html.Tr(html.Td("No finished runs yet.", colSpan=9, className="muted"))])])


def _fig(title: str, x, ys: dict[str, list], kind: str = "bar"):
    fig = go.Figure()
    for i, (name, y) in enumerate(ys.items()):
        color = SERIES[i % len(SERIES)]
        if kind == "bar":
            fig.add_bar(x=x, y=y, name=name, marker_color=color)
        else:
            fig.add_scatter(x=x, y=y, name=name, mode="lines+markers", line={"color": color, "width": 2})
    fig.update_layout(title={"text": title, "font": {"size": 14}}, height=260, margin={"l": 40, "r": 10, "t": 40, "b": 40},
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font={"color": "#7a8088"},
                      legend={"orientation": "h", "y": -0.25}, showlegend=len(ys) > 1, barmode="group")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.18)", rangemode="tozero")
    return dcc.Graph(figure=fig, config={"displayModeBar": False})


def charts_view():
    runs = [r for r in reversed(_runs(30)) if r.status not in ("queued", "running") and r.mode == "full"]
    if not runs:
        return html.P("Charts appear after the first finished run.", className="muted")
    x = [f"{r.started_at:%m-%d %H:%M}" for r in runs]
    cases = defaultdict(int)
    for c in get_storage().all(ReviewCase):
        cases[c.run_id] += 1
    escalated, rate = 0, []
    for i, r in enumerate(runs, 1):
        escalated += 1 if (cases.get(r.run_id) or r.status == "held_for_review") else 0
        rate.append(round(100 * escalated / i, 1))
    times = [round((r.ended_at - r.started_at).total_seconds() / 60, 1) if r.ended_at else 0 for r in runs]
    cap = int(get_config().run["max_llm_calls"])
    return html.Div(className="row", style={"alignItems": "stretch"}, children=[
        html.Div(className="grow", children=_fig(f"LLM calls per run (cap {cap})", x, {"LLM calls": [r.llm_calls for r in runs]})),
        html.Div(className="grow", children=_fig("Tokens per run", x, {"tokens": [r.tokens for r in runs]})),
        html.Div(className="grow", children=_fig("Run time (minutes)", x, {"minutes": times})),
        html.Div(className="grow", children=_fig("Escalation rate (%, cumulative)", x, {"escalation": rate}, kind="line")),
        html.Div(className="grow", children=_fig("Source failures per run", x, {"failed sources": [len(r.failed_sources) for r in runs]})),
    ])


def layout(_search: str = ""):
    poll = int(get_config().run["progress_poll_seconds"]) * 1000
    return html.Div([
        dcc.Interval(id="runs-poll", interval=poll),
        html.H1("Runs"),
        html.P("Runs take minutes, because HorizonScan trades speed for accuracy. This page refreshes every few "
               "seconds; you can close it and come back.", className="lede"),
        html.H2("Running now"), html.Div(id="runs-live", children=live_view()),
        html.H2("Telemetry"), html.Div(id="runs-charts", children=charts_view()),
        html.H2("Past runs"), html.Div(className="card", id="runs-history", children=history_view()),
    ])


def register(app):
    @app.callback(Output("runs-live", "children"), Output("runs-history", "children"), Input("runs-poll", "n_intervals"),
                  prevent_initial_call=True)
    def poll(_n):
        return live_view(), history_view()

    @app.callback(Output("runs-charts", "children"), Input("runs-poll", "n_intervals"), prevent_initial_call=True)
    def charts(n):
        from dash import no_update

        return charts_view() if n and n % 5 == 0 else no_update
