"""Runs: the running run stage by stage, past runs with status and alerts, metrics charts, run reports."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

import plotly.graph_objects as go
from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ... import checkpoint as checkpoints
from ...observability import activity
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
              "Checks the run may start: the topic is valid, the required keys are set, and there is an approved "
              "plan for the topic as it is now. Otherwise the run stops here."),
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
# The LLM roles that work in each stage. The three agents of a run are the Retrieval Planner, the Thought
# Generator and the Critic; the cluster labeler is a single fixed call per theme, not an agent.
STAGE_ROLES = {"cluster": ["cluster_labeler"], "retrieve": ["retrieval_planner"],
               "synthesize": ["thought_generator", "critic"]}
ROLE_NAMES = {"cluster_labeler": "Theme labeler", "retrieval_planner": "Retrieval Planner",
              "thought_generator": "Thought Generator", "critic": "Critic"}
AGENT_ROLES = {"retrieval_planner", "thought_generator", "critic"}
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
                "seconds": None, "llm_calls": 0, "tokens": 0, "note": "", "agents": {}}
        if stage not in starts:
            node["state"] = "waiting" if running else "skipped"
            out.append(node)
            continue
        begin = starts[stage]
        nxt = [starts[s] for s in FLOW[i + 1:] if s in starts]
        finish = nxt[0] if nxt else end_of_run
        node["seconds"] = max(0.0, (finish - begin).total_seconds())
        calls = [t for t in traces if t.model and begin <= t.created_at < finish]
        node["llm_calls"] = len(calls)
        for t in calls:
            node["agents"][t.agent] = node["agents"].get(t.agent, 0) + 1
        node["tokens"] = sum(t.tokens_in + t.tokens_out for t in calls)
        if stage != last:
            node["state"] = "done"
        elif running:
            node["state"] = "current"
        elif run.status == "failed":
            node["state"], node["note"] = "failed", (run.error or "")[:700]
        elif run.status in ENDED_EARLY and stage != "route":
            node["state"], node["note"] = "stopped", ENDED_EARLY[run.status]
        else:
            node["state"] = "done"
        out.append(node)
    return out


STATE_MARK = {"done": "✓", "current": "●", "failed": "✗", "stopped": "■", "skipped": "–", "waiting": ""}
STATE_TEXT = {"done": "done", "current": "running now", "failed": "failed", "stopped": "ended the run",
              "skipped": "not run", "waiting": "waiting"}


def _dur(seconds: float | None) -> str:
    """Under a second with two decimals (0.02s), then whole seconds (12s), then minutes (3m 05s)."""
    if seconds is None:
        return ""
    if seconds < 1:
        return "<0.01s" if seconds < 0.005 else f"{seconds:.2f}s"
    s = int(seconds)
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


def live_secs(seconds: float, suffix: str = ""):
    """A duration the browser keeps counting up every second between the page's refreshes (see TICK_JS)."""
    # The exact seconds go to the browser, so its count lines up with the next refresh; it shows whole seconds.
    return html.Span(_dur(seconds) + suffix, className="live-secs",
                     **{"data-secs": f"{seconds:.2f}", "data-suffix": suffix})


# Four times a second (so no second is skipped): each .live-secs span shows its server-side seconds plus the time since the browser drew it.
# Counting from when the span appeared (not from a timestamp) keeps it right when the laptop's clock differs
# from the server's. A refresh replaces the spans with fresh server values.
TICK_JS = """
function(n) {
    const now = Date.now();
    document.querySelectorAll('.live-secs[data-secs]').forEach(function(el) {
        if (el._t0 === undefined || el._base !== el.dataset.secs) { el._t0 = now; el._base = el.dataset.secs; }
        const s = Math.floor(parseFloat(el.dataset.secs) + (now - el._t0) / 1000);
        const t = s >= 60 ? Math.floor(s / 60) + 'm ' + String(s % 60).padStart(2, '0') + 's' : s + 's';
        el.textContent = t + (el.dataset.suffix || '');
    });
    return window.dash_clientside.no_update;
}
"""


# A run started from Run now or Resume on the Profiles page, maybe in another window, writes localStorage
# 'horizonscan-run-started'. An idle Runs tab checks it on every 250 ms tick (in the browser, no request) and, when it
# changes, refreshes at once and switches to the fast rate; the next server refresh keeps it fast while the run lasts.
RUN_STARTED_JS = """
function(n, fast, polls) {
    const nu = window.dash_clientside.no_update;
    let v = null;
    try { v = localStorage.getItem('horizonscan-run-started'); } catch (e) { return [nu, nu]; }
    const el = document.getElementById('runs-poll-fast');
    if (!el) { return [nu, nu]; }
    if (el._seen === undefined) { el._seen = v; return [nu, nu]; }  // what was there when this page opened
    if (v === el._seen) { return [nu, nu]; }
    el._seen = v;
    return [fast, (polls || 0) + 1];
}
"""


ITEM_MARK = {"waiting": "·", "running": "●", "done": "✓", "failed": "✗", "skipped": "–", "reused": "↺",
             "stopped": "■"}
ITEM_HELP = {"waiting": "not searched yet", "running": "being searched now", "done": "searched",
             "failed": "the search failed", "skipped": "skipped: its key is not set",
             "reused": "read from the failed run's saved results, not searched again",
             "stopped": "was being searched when the run stopped"}


def harvest_items(run: Run, act: dict | None) -> dict[str, dict]:
    """Per source: state and note. Live from the run's activity; for a finished run, from the run record."""
    if act and act.get("stage") == "harvest" and act.get("items"):
        return act["items"]
    out: dict[str, dict] = {}
    for s, n in run.item_counts.items():
        out[s.replace("_", " ")] = {"state": "reused" if s in run.reused_sources else "done", "note": f"{n} items"}
    for s in run.failed_sources:
        out.setdefault(s, {"state": "failed", "note": ""})
    return out


def _items_view(entries: dict[str, dict], live: bool = True):
    """One short line per source: mark, name, and the item count or a live timer; the full note on hover."""
    rows = []
    for name, e in entries.items():
        state, note = e.get("state", "waiting"), e.get("note") or ""
        if state == "running" and not live:  # the run stopped while this source was being searched
            state, tail = "stopped", [html.Span(" stopped", className="flow-item-count")]
        elif state == "running":
            tail = [" ", live_secs(activity.seconds_since(e.get("since")))]
        elif state in ("done", "reused") and note.split(" ")[0].isdigit():
            tail = [html.Span(f" {note.split(' ')[0]}", className="flow-item-count")]
        else:
            tail = []
        hover = f"{name}: {ITEM_HELP.get(state, state)}" + (f" ({note})" if note else "")
        rows.append(html.Li(className=f"flow-item {state}", title=hover,
                            children=[html.Span(ITEM_MARK.get(state, "·"), className="flow-item-mark"),
                                      html.Span(name.replace("_", " "), className="flow-item-name"), *tail]))
    return html.Ul(rows, className="flow-items") if rows else None


def _live_line(act: dict | None, stage: str, state: str):
    """What the stage is doing now (or, for a failed run, what it was doing when it stopped)."""
    if not act or act.get("stage") != stage or not act.get("line") or state not in ("current", "failed"):
        return None
    timer = [" · ", live_secs(activity.seconds_since(act.get("since")))] if state == "current" else []
    return html.Div([("Stopped while: " if state == "failed" else "Now: "), act["line"], *timer],
                    className="flow-live")


def flow_view(run: Run, storage=None):
    """The run as a diagram: one box per stage, marked by who runs it and how far it got."""
    nodes = stage_timeline(run, storage)
    act = activity.current(run.run_id, storage) if run.status in ("queued", "running", "failed") else None
    items = []
    for i, n in enumerate(nodes):
        stats = [x for x in [f"{n['llm_calls']} LLM call{'s' if n['llm_calls'] != 1 else ''}" if n["llm_calls"] else "",
                             f"{n['tokens']:,} tokens" if n["tokens"] else ""] if x]
        if n["seconds"] is None:
            timing = []
        elif n["state"] == "current":
            timing = [" · ", live_secs(n["seconds"], " so far")]
        else:
            timing = [f" · {_dur(n['seconds'])}"]
        items.append(html.Div(className=f"flow-node {n['state']} kind-{n['kind'].split()[0].lower()}",
                              title=f"{n['stage']}: {n['help']}", children=[
            html.Div(className="flow-head", children=[
                html.Span(STATE_MARK[n["state"]] or str(i + 1), className="flow-mark"),
                html.Span(n["stage"], className="flow-name"),
                html.Span(n["kind"], className="flow-kind")]),
            html.Div(n["who"], className="flow-who"),
            html.Div(className="flow-agents", children=[
                html.Span(f"{ROLE_NAMES.get(r, r)}" + (f" · {n['agents'][r]}" if n["agents"].get(r) else ""),
                          className="flow-agent" + (" is-agent" if r in AGENT_ROLES else ""),
                          title=("An agent: it decides its own next step." if r in AGENT_ROLES else
                                 "One fixed LLM call per theme; not an agent.") + " Number: its LLM calls so far.")
                for r in STAGE_ROLES.get(n["stage"], [])]) if n["stage"] in STAGE_ROLES else None,
            html.Div([STATE_TEXT[n["state"]], *timing, f" · {' · '.join(stats)}" if stats else ""],
                     className="flow-state"),
            _live_line(act, n["stage"], n["state"]),
            _items_view(harvest_items(run, act), live=n["state"] == "current")
            if n["stage"] == "harvest" and n["state"] != "waiting" else None,
            html.Div(n["note"], className="flow-note") if n["note"] else None,
        ]))
    return html.Div([
        html.Div(className="flow", children=items),
        html.Div(className="flow-legend", children=[
            html.Span("Agent", className="flow-kind kind-agent"),
            " an LLM that decides its own next step (tools, retries, branches); a run has three: Retrieval "
            "Planner, Thought Generator, Critic.  ",
            html.Span("Code + LLM", className="flow-kind kind-code"),
            " code that makes one fixed LLM call per item and decides nothing.  ",
            html.Span("Code", className="flow-kind kind-code"), " deterministic, no LLM. Hover a box for what it does."]),
    ])


TOT_STATUS = {"selected": "selected", "kept": "kept", "passed": "passed, not chosen", "pruned": "pruned",
              "scoring": "being scored"}


def _tot_node(n):
    from ...observability.tot import _score_line

    chips = [html.Span(n.level, className="tot-level"),
             html.Span(TOT_STATUS[n.status], className=f"tot-status {n.status}")]
    if n.revived:
        chips.append(html.Span("revived by backtrack", className="tot-status revived",
                               title="Every branch at the next depth was pruned, so the search went back to "
                                     "this one, the best pruned branch, and tried again from it."))
    score = _score_line(n)
    card = html.Div(className=f"tot-node {n.status}" + (" path" if n.on_path else ""), children=[
        html.Div(chips),
        html.Div(n.label or "(no text)", className="tot-label"),
        html.Div(score, className="tot-score", title="Critic scores: F factuality (weight 0.5), C completeness "
                                                      "(0.3), L logical flow (0.2), and the weighted total")
        if score else None,
        html.Div(n.reason, className="tot-reason") if n.reason else None,
    ])
    kids = [html.Li(_tot_node(c)) for c in n.children]
    return [card, html.Ul(kids, className="tot-tree")] if kids else [card]


def tot_view(run: Run, storage=None):
    """The Tree-of-Thought search of a run: every outline, mapping and draft, scored, kept or pruned."""
    from ...observability.tot import tot_tree

    tree = tot_tree(run.run_id, storage)
    if tree.empty:
        return None
    return html.Div(className="tot", children=[
        html.H3("Tree-of-Thought search (inside synthesize)", style={"margin": "14px 0 4px"}),
        html.P([tree.summary(), ". The Thought Generator proposes outlines, then evidence mappings, then drafts; "
                "the Critic scores each one (F factuality, C completeness, L logical flow → total). Below ",
                html.B(f"{tree.threshold:.2f}"), " is pruned, and the beam keeps the best ", html.B(str(tree.beam)),
                " at each depth. The green path leads to the selected draft."], className="muted"),
        html.Ul([html.Li(_tot_node(r)) for r in tree.roots], className="tot-tree root"),
    ])


RESUME_HELP = ("Start a new run over the same dates that reuses what this run already found: sources it searched "
               "with the same terms are not searched again, and items it stored are not embedded again. Only the "
               "sources that failed, were skipped, never ran or whose search you changed are searched. Fix the "
               "problem first (for example a key or a quota on the Settings page).")


def resume_control(r: Run, storage=None, at: str = "table"):
    """A Resume button for a failed run, or a note naming the run that resumed it."""
    if r.status != "failed":
        return None
    later = checkpoints.resumed_by(r.run_id, storage)
    if later is not None:
        return html.Span(f"resumed by {later.run_id}", className="muted")
    if checkpoints.superseded(r, storage):
        return None  # a newer run finished, so these dates are covered
    # "at" keeps the ids distinct: the last run's card and the table can both show the same failed run.
    return html.Button("Resume", id={"type": "resume-run", "run": r.run_id, "at": at}, className="btn small",
                       title=RESUME_HELP)


def resume_note(r: Run):
    if not r.resumed_from:
        return None
    reused = f" · {len(r.reused_sources)} source result(s) reused" if r.reused_sources else ""
    return html.Span(f"resumes {r.resumed_from}{reused}", className="muted",
                     title=", ".join(r.reused_sources) or None)


def _run_card(r: Run, title: str | None = None):
    st = get_storage()
    head = [html.B(r.profile_id), html.Span(r.run_id, className="muted"),
            html.Span(r.status.replace("_", " "), className=f"status-{r.status}"),
            html.Span(f"{r.llm_calls} LLM calls · {r.tokens:,} tokens", className="muted"), resume_note(r)]
    if r.status in ("queued", "running"):
        elapsed = max(0.0, (datetime.now(timezone.utc) - r.started_at).total_seconds())
        head.append(html.Span(["running for ", live_secs(elapsed)], className="muted"))
    if r.status not in ("queued", "running"):
        head.append(html.A("report", href=f"/report/{r.run_id}", target="_blank"))
    head.append(resume_control(r, st, at="card"))
    return html.Div(className="card", children=[
        html.Div(title, className="muted", style={"marginBottom": "4px"}) if title else None,
        html.Div(className="row", children=head),
        html.Div(style={"marginTop": "10px"}, children=flow_view(r, st)),
        tot_view(r, st),
    ])


def live_view():
    """Only runs in progress. A finished run's diagram opens from its row in Past runs (visualize)."""
    active = [r for r in _runs() if r.status in ("queued", "running")]
    if active:
        return [_run_card(r) for r in active]
    return html.P("No run is running. Start one with Run now on the Topics page; to see how a finished run went, "
                  "click visualize on its row in Past runs.", className="muted")


PANEL_TITLE = {"report": "Report", "viz": "Visualization"}


def _row_panel(r: Run, what: str, st):
    """What opens under a past run's row: its report, or the same stage diagram and Tree-of-Thought as a live run."""
    if what == "report":
        body = html.Iframe(src=f"/report/{r.run_id}", className="run-report-frame", title=f"Report of {r.run_id}")
    else:
        body = html.Div([flow_view(r, st), tot_view(r, st)])
    return html.Div(className="run-panel", children=[
        html.Div(className="run-panel-head", children=[
            html.B(f"{PANEL_TITLE[what]} · {r.profile_id}"), html.Span(r.run_id, className="muted"),
            html.Span(className="grow"),
            html.Button("✕", id={"type": "run-close", "run": r.run_id}, className="icon-close",
                        title="Close", **{"aria-label": "Close"})]),
        body])


def _open_link(r: Run, what: str, label: str, open_: dict):
    shown = open_.get(r.run_id) == what
    return html.Button(label, id={"type": "run-open", "run": r.run_id, "what": what},
                       className="linkbtn" + (" active" if shown else ""),
                       title=f"{'Hide' if shown else 'Show'} the {PANEL_TITLE[what].lower()} below this row")


HISTORY_COLS = ["Started", "Topic", "Mode", "Status", "LLM calls", "Tokens", "Time", "Alerts", "", "Visualize"]


def history_view(open_: dict | None = None):
    """Finished runs. open_ maps a run ID to the panel open under its row: "report" or "viz"."""
    open_ = open_ or {}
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
        # Keys keep each row's identity when a panel opens above it, so an open report there is not reloaded.
        rows.append(html.Tr(key=r.run_id, className="run-open" if r.run_id in open_ else None, children=[
            html.Td(f"{r.started_at:%Y-%m-%d %H:%M}"), html.Td(r.profile_id), html.Td(r.mode),
            html.Td(r.status.replace("_", " "), className=f"status-{r.status}"),
            html.Td(f"{r.llm_calls}"), html.Td(f"{r.tokens:,}"), html.Td(f"{secs // 60}m {secs % 60}s"),
            html.Td([html.Div(f"{a.kind}: {a.message[:120]}", className="muted") for a in al[:3]]
                    + ([html.Div(resume_note(r))] if r.resumed_from else [])),
            html.Td(html.Div(className="row", children=[_open_link(r, "report", "report", open_),
                                                        resume_control(r, st)])),
            html.Td(_open_link(r, "viz", "visualize", open_)),
        ]))
        if open_.get(r.run_id) in PANEL_TITLE:
            rows.append(html.Tr(key=f"{r.run_id}-panel", className="run-panel-row", children=html.Td(
                _row_panel(r, open_[r.run_id], st), colSpan=len(HISTORY_COLS))))
    return html.Table(className="t", children=[
        html.Thead(html.Tr([html.Th(x) for x in HISTORY_COLS])),
        html.Tbody(rows or [html.Tr(html.Td("No finished runs yet.", colSpan=len(HISTORY_COLS), className="muted"))])])


def history_key() -> str:
    """Changes whenever the Past runs table would: a run added, ended, resumed, or a new alert."""
    runs = [(r.run_id, r.status, r.resumed_from) for r in _runs()]
    return repr((runs, len(get_storage().all(Alert))))


def toggle_open(open_: dict | None, trig, clicks) -> dict | None:
    """A report or visualize link opens its panel under the row, or closes it when that panel is open; ✕ closes.

    Links re-drawn by a refresh fire with no clicks; those return None (nothing changes).
    """
    if not clicks or not isinstance(trig, dict):
        return None
    out = dict(open_ or {})
    run = trig.get("run")
    if trig.get("type") == "run-close" or out.get(run) == trig.get("what"):
        out.pop(run, None)
    else:
        out[run] = trig.get("what")
    return out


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


def poll_ms(busy: bool) -> int:
    """How often a page refreshes: run.progress_poll_seconds while something runs, run.idle_poll_seconds when not."""
    cfg = get_config().run
    return int(float(cfg["progress_poll_seconds"] if busy else cfg.get("idle_poll_seconds", 30)) * 1000)


def _busy() -> bool:
    return any(r.status in ("queued", "running") for r in _runs())


def layout(_search: str = ""):
    return html.Div([
        dcc.Interval(id="runs-poll", interval=poll_ms(_busy())),
        dcc.Interval(id="runs-tick", interval=250), dcc.Store(id="runs-tick-sink"),
        html.Div(id="runs-poll-fast", style={"display": "none"}),  # remembers the signal seen when the page opened
        dcc.Store(id="runs-fast-ms", data=poll_ms(True)),
        html.H1("Runs"),
        html.P("Runs take minutes, because HorizonScan trades speed for accuracy. This page refreshes every few "
               "seconds; you can close it and come back.", className="lede"),
        html.H2("Running now"), html.Div(id="runs-msg"), html.Div(id="runs-live", children=live_view()),
        html.H2("Metrics"), html.Div(id="runs-charts", children=charts_view()),
        html.H2("Past runs"), dcc.Store(id="runs-open", data={}), dcc.Store(id="runs-history-key", data=history_key()),
        html.Div(className="card", id="runs-history", children=history_view()),
    ])


def register(app):
    app.clientside_callback(TICK_JS, Output("runs-tick-sink", "data"), Input("runs-tick", "n_intervals"))
    app.clientside_callback(RUN_STARTED_JS, Output("runs-poll", "interval", allow_duplicate=True),
                            Output("runs-poll", "n_intervals", allow_duplicate=True),
                            Input("runs-tick", "n_intervals"), State("runs-fast-ms", "data"),
                            State("runs-poll", "n_intervals"), prevent_initial_call=True)

    @app.callback(Output("runs-live", "children"), Output("runs-history", "children"),
                  Output("runs-history-key", "data"), Output("runs-poll", "interval"),
                  Input("runs-poll", "n_intervals"), State("runs-history-key", "data"), State("runs-open", "data"),
                  prevent_initial_call=True)
    def poll(_n, seen, open_):
        # The table is redrawn only when it changed, so an open report is not reloaded on every refresh.
        key = history_key()
        history = history_view(open_) if key != seen else no_update
        return live_view(), history, key, poll_ms(_busy())

    @app.callback(Output("runs-open", "data"), Output("runs-history", "children", allow_duplicate=True),
                  Output("runs-history-key", "data", allow_duplicate=True),
                  Input({"type": "run-open", "run": ALL, "what": ALL}, "n_clicks"),
                  Input({"type": "run-close", "run": ALL}, "n_clicks"), State("runs-open", "data"),
                  prevent_initial_call=True)
    def open_panel(_opens, _closes, open_):
        out = toggle_open(open_, ctx.triggered_id, ctx.triggered[0]["value"] if ctx.triggered else None)
        if out is None:
            return no_update, no_update, no_update
        # The key is read before the table: if a run changes in between, the next poll redraws once more
        # rather than leaving a stale table that matches a newer key.
        key = history_key()
        return out, history_view(out), key

    @app.callback(Output("runs-msg", "children"), Output("runs-live", "children", allow_duplicate=True),
                  Output("runs-history", "children", allow_duplicate=True),
                  Output("runs-poll", "interval", allow_duplicate=True),
                  Output("runs-history-key", "data", allow_duplicate=True),
                  Input({"type": "resume-run", "run": ALL, "at": ALL}, "n_clicks"), State("runs-open", "data"),
                  prevent_initial_call=True)
    def resume(_clicks, open_):
        msg, live, history, key = resume_clicked(ctx.triggered_id, ctx.triggered[0]["value"] if ctx.triggered else None,
                                                 open_)
        if msg is no_update:
            return no_update, no_update, no_update, no_update, no_update
        # A resumed run: refresh fast again, and record the table just drawn so the next poll does not redraw it.
        return msg, live, history, poll_ms(_busy()), key

    @app.callback(Output("runs-charts", "children"), Input("runs-poll", "n_intervals"), State("runs-poll", "interval"),
                  prevent_initial_call=True)
    def charts(n, interval):
        # Charts change only when a run ends: redraw every 5th refresh while busy, and on every (slow) idle one.
        idle = (interval or 0) >= poll_ms(False)
        return charts_view() if n and (idle or n % 5 == 0) else no_update


def resume_clicked(trig, clicks, open_: dict | None = None):
    """Resume the clicked failed run. Buttons re-drawn by the poll fire with no clicks; those are ignored.

    Returns (message, live view, Past runs table, its history key). The key is read before the table, so a run
    that changes in between makes the next poll redraw once more instead of leaving the table stale.
    """
    from ...runner import CannotResume, resume_run

    if not clicks or not isinstance(trig, dict):
        return no_update, no_update, no_update, no_update
    try:
        run = resume_run(trig["run"])
    except CannotResume as exc:
        return html.P(str(exc), className="warn"), no_update, no_update, no_update
    key = history_key()
    return (html.P(f"Resuming {trig['run']} as run {run.run_id}. Sources it already searched are not searched "
                   "again.", className="ok"), live_view(), history_view(open_), key)
