"""Runs: the running run stage by stage, past runs with status and alerts, telemetry charts, run reports."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

import plotly.graph_objects as go
from dash import Input, Output, dcc, html

from ...config import get_config
from ...schemas import Alert, ReviewCase, Run, TraceRecord
from ...storage import get_storage

STAGES = ["queued", "check", "learn", "harvest", "cluster", "retrieve", "synthesize", "check_output", "route", "done"]
SERIES = ["#2f5d8a", "#c26b2c", "#3d8b5a", "#8a4f9e", "#b3485f"]


def _runs(limit: int = 60) -> list[Run]:
    runs = get_storage().all(Run)
    return sorted(runs, key=lambda r: r.started_at, reverse=True)[:limit]


# What each stage is: who runs it (an agent, code, or code with one LLM call per item), and what it does.
NODES = {
    "check": ("Code", "Input checks",
              "Checks the run may start: the profile is valid, the required keys are set, and there is an approved "
              "plan for the profile as it is now. Otherwise the run stops here."),
    "learn": ("Code", "Preference learner",
              "Applies your feedback on earlier digests (relevant, not relevant, noise) to the source and feed "
              "weights, so this run ranks results accordingly."),
    "harvest": ("Code", "Ingestion worker · Gemini embeddings",
                "Searches every source with the approved plan and keeps the results: parses papers, splits them into "
                "chunks, removes duplicates, holds back suspicious text for review, and indexes the chunks. Usually "
                "the longest stage."),
    "cluster": ("Code + LLM", "Theme clustering · {cluster_labeler} names",
                "Groups the new chunks into themes (topics several items talk about); a small model names each "
                "theme. With nothing new, the run ends here as no new findings."),
    "retrieve": ("Agent", "Retrieval Planner (ReAct) · {retrieval_planner}",
                 "For each top theme, finds the best evidence in the index and checks it against the relevance gate; "
                 "it can run follow-up searches when the evidence is thin."),
    "synthesize": ("Agents", "Thought Generator + Critic (Tree-of-Thought) · {thought_generator}",
                   "Writes the digest: the Thought Generator drafts several outlines, the Critic scores them, and the "
                   "best are developed further, within the Claude call budget. Most of the cost is here."),
    "check_output": ("Code", "Output guardrails",
                     "Checks the draft: every claim must cite a chunk, numbers must match their sources, and claims "
                     "no source supports are flagged."),
    "route": ("Code", "Review triggers and delivery",
              "Delivers the digest (and the email), or holds it for review on the Review page, for example when the "
              "Critic's score is low or a claim rests on one source."),
}
FLOW = list(NODES)
MODEL_NAMES = {"claude-opus-5-5": "Claude Opus 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5",
               "claude-haiku-5-5": "Claude Haiku 5.5"}
ENDED_EARLY = {"no_new_findings": "ended the run: no new findings", "fallback": "ended the run: fallback summary"}


def _who(stage: str) -> str:
    models = {k: MODEL_NAMES.get(v, v) for k, v in get_config().models.items()}
    return NODES[stage][1].format(**models)


def stage_timeline(run: Run, storage=None) -> list[dict]:
    """Per stage of a run: state (done, current, failed, stopped, skipped, waiting), time, LLM calls, tokens.

    Built from the run's traces: the orchestrator writes a "stage" trace when each stage starts, and every LLM
    call writes a trace with its model and tokens.
    """
    st = storage or get_storage()
    traces = sorted(st.find(TraceRecord, run_id=run.run_id), key=lambda t: t.created_at)
    starts: dict[str, datetime] = {}
    for t in traces:
        if t.step == "stage" and t.detail in NODES and t.detail not in starts:
            starts[t.detail] = t.created_at
    running = run.status in ("queued", "running")
    end_of_run = run.ended_at or datetime.now(timezone.utc)
    reached = [s for s in FLOW if s in starts]
    last = reached[-1] if reached else None
    out = []
    for i, stage in enumerate(FLOW):
        node = {"stage": stage, "kind": NODES[stage][0], "who": _who(stage), "help": NODES[stage][2],
                "seconds": None, "llm_calls": 0, "tokens": 0, "note": ""}
        if stage not in starts:
            node["state"] = "waiting" if running else "skipped"
            out.append(node)
            continue
        begin = starts[stage]
        nxt = [starts[s] for s in FLOW[i + 1:] if s in starts]
        finish = nxt[0] if nxt else end_of_run
        node["seconds"] = max(0, int((finish - begin).total_seconds()))
        calls = [t for t in traces if t.model and begin <= t.created_at < finish]
        node["llm_calls"] = len(calls)
        node["tokens"] = sum(t.tokens_in + t.tokens_out for t in calls)
        if stage != last:
            node["state"] = "done"
        elif running:
            node["state"] = "current"
        elif run.status == "failed":
            node["state"], node["note"] = "failed", (run.error or "")[:200]
        elif run.status in ENDED_EARLY and stage != "route":
            node["state"], node["note"] = "stopped", ENDED_EARLY[run.status]
        else:
            node["state"] = "done"
        out.append(node)
    return out


STATE_MARK = {"done": "✓", "current": "●", "failed": "✗", "stopped": "■", "skipped": "–", "waiting": ""}
STATE_TEXT = {"done": "done", "current": "running now", "failed": "failed", "stopped": "ended the run",
              "skipped": "not run", "waiting": "waiting"}


def _dur(seconds: int | None) -> str:
    if seconds is None:
        return ""
    return f"{seconds // 60}m {seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def flow_view(run: Run, storage=None):
    """The run as a diagram: one box per stage, marked by who runs it and how far it got."""
    nodes = stage_timeline(run, storage)
    items = []
    for i, n in enumerate(nodes):
        stats = [x for x in [_dur(n["seconds"]) + (" so far" if n["state"] == "current" else ""),
                             f"{n['llm_calls']} LLM call{'s' if n['llm_calls'] != 1 else ''}" if n["llm_calls"] else "",
                             f"{n['tokens']:,} tokens" if n["tokens"] else ""] if x]
        items.append(html.Div(className=f"flow-node {n['state']} kind-{n['kind'].split()[0].lower()}",
                              title=f"{n['stage']}: {n['help']}", children=[
            html.Div(className="flow-head", children=[
                html.Span(STATE_MARK[n["state"]] or str(i + 1), className="flow-mark"),
                html.Span(n["stage"], className="flow-name"),
                html.Span(n["kind"], className="flow-kind")]),
            html.Div(n["who"], className="flow-who"),
            html.Div(STATE_TEXT[n["state"]] + (f" · {' · '.join(stats)}" if stats else ""), className="flow-state"),
            html.Div(n["note"], className="flow-note") if n["note"] else None,
        ]))
    return html.Div([
        html.Div(className="flow", children=items),
        html.Div(className="flow-legend", children=[
            html.Span("Agent", className="flow-kind kind-agent"), " LLM agents choose their own steps  ",
            html.Span("Code + LLM", className="flow-kind kind-code"), " code with one LLM call per item  ",
            html.Span("Code", className="flow-kind kind-code"), " deterministic. Hover a box for what it does."]),
    ])


def _run_card(r: Run, title: str | None = None):
    st = get_storage()
    head = [html.B(r.profile_id), html.Span(r.run_id, className="muted"),
            html.Span(r.status.replace("_", " "), className=f"status-{r.status}"),
            html.Span(f"{r.llm_calls} LLM calls · {r.tokens:,} tokens", className="muted")]
    if r.status not in ("queued", "running"):
        head.append(html.A("report", href=f"/report/{r.run_id}", target="_blank"))
    return html.Div(className="card", children=[
        html.Div(title, className="muted", style={"marginBottom": "4px"}) if title else None,
        html.Div(className="row", children=head),
        html.Div(style={"marginTop": "10px"}, children=flow_view(r, st)),
    ])


def live_view():
    runs = _runs()
    active = [r for r in runs if r.status in ("queued", "running")]
    if active:
        return [_run_card(r) for r in active]
    done = [r for r in runs if r.mode == "full"]
    if not done:
        return html.P("No run is running. Start one with Run now on the Profiles page.", className="muted")
    return [html.P("No run is running now. The last run:", className="muted"),
            _run_card(done[0], f"Finished {done[0].ended_at or done[0].started_at:%Y-%m-%d %H:%M}")]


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
