"""Evaluation: Run evaluation, Replay (no keys, no network, no cost), label claims and branches, see results."""
from __future__ import annotations

import itertools
import json

import os
import subprocess
import sys

from dash import ALL, MATCH, Input, Output, State, ctx, dcc, html, no_update

from ...config import ROOT, data_dir, missing_required_keys

LOG = "eval.log"
PRELABEL_LOG = "prelabel.log"  # the AI pre-label job's own log, shown under its button
_proc: subprocess.Popen | None = None  # the evaluation process this web app started
_prelabel_proc: subprocess.Popen | None = None  # the AI pre-label process


def _paths():
    from ...evaluation import paths

    return paths()


def _running() -> bool:
    """An evaluation is running (its results are being rewritten)."""
    return _proc is not None and _proc.poll() is None


def _prelabel_running() -> bool:
    return _prelabel_proc is not None and _prelabel_proc.poll() is None


def _busy() -> bool:
    """One job at a time: an evaluation rebuilds the label files the pre-label job writes."""
    return _running() or _prelabel_running()


def _poll_ms() -> int:
    from .runs import poll_ms

    return max(4000, poll_ms(True)) if _busy() else poll_ms(False)


def _spawn(args: list[str], log_name: str = LOG) -> subprocess.Popen:
    log = open(data_dir() / log_name, "w")
    proc = subprocess.Popen([sys.executable, "-m", "horizonscan.cli", *args], cwd=str(ROOT), stdout=log,
                            stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUNBUFFERED": "1"})
    log.close()  # the child keeps its own handle
    return proc


def _start_prelabel() -> str:
    from ...config import get_secret

    global _prelabel_proc
    if _prelabel_running():
        return "AI pre-label is already running."
    if _running():
        return "An evaluation is running; start AI pre-label when it finishes."
    if not get_secret("GEMINI_API_KEY"):
        return "AI pre-label needs the Gemini API key: add it with Set up keys (bottom of the sidebar)."
    if not (_paths()["results"] / "claims_to_label.csv").exists():
        return "There are no claims to label yet. Run the evaluation first."
    _prelabel_proc = _spawn(["eval", "--prelabel"], PRELABEL_LOG)
    return ("AI pre-label started (Gemini). Suggestions appear on each claim as you move through the cards; "
            "claims you have already labelled are left alone.")


def _start(replay: bool) -> str:
    global _proc
    if _running():
        return "An evaluation is already running."
    if _prelabel_running():
        return "AI pre-label is running; start the evaluation when it finishes."
    if not replay and missing_required_keys():
        # Without the required keys this page is open only in review mode, where Settings is not in the sidebar.
        return (f"Run evaluation needs these keys: {', '.join(missing_required_keys())}. Add them with Set up keys "
                "(bottom of the sidebar). Replay needs none.")
    if replay and not (_paths()["snapshot"] / "manifest.json").exists():
        return "There is no recorded evaluation to replay yet. Run the evaluation once with keys."
    _proc = _spawn(["eval", "--faults"] + (["--replay"] if replay else []))
    return ("Replay started: it reruns the recorded evaluation from the snapshot." if replay else
            "Evaluation started. It harvests the four topics once, then runs A, B and C and the fault tests. "
            "This takes a while.")


def _log_tail(name: str = LOG, n: int = 25) -> str:
    path = data_dir() / name
    if not path.exists():
        return ""
    lines = [l for l in path.read_text(errors="replace").splitlines() if " horizonscan" in l or "Error" in l
             or "Traceback" in l]
    return "\n".join(lines[-n:])


def _prelabel_log() -> tuple[str, dict]:
    """The pre-label job's status lines, and the box's style (hidden until the job has written something)."""
    text = _log_tail(PRELABEL_LOG, 8)
    return text, {"maxHeight": "160px", "overflowY": "auto", "marginTop": "6px", "display": "block" if text else "none"}


def _summary():
    path = _paths()["results"] / "summary.md"
    if not path.exists():
        return html.P("No results yet.", className="muted")
    return dcc.Markdown(path.read_text(encoding="utf-8"), className="md")


def _rows(name: str, key: str) -> list[dict]:
    from ...evaluation import read_label_rows

    return read_label_rows(_paths()["results"] / name)


def _cited_title(r: dict) -> str:
    n = len([c for c in r["cited"].split(";") if c.strip()])
    kind = "item" if r["config"] == "A" else "chunk"
    return f"Cited {kind}" if n == 1 else f"Cited {kind}s ({n})"


def _cited_sources(text: str) -> list:
    """One block per cited source: its ID (or item title) in bold, then its text."""
    from ...evaluation import CITED_SEP

    if not (text or "").strip():
        return [html.Pre("(the cited text is not in the snapshot)")]
    out = []
    for piece in text.split(CITED_SEP):
        head, _, body = piece.partition("\n")
        out.append(html.Div(className="cited-source", children=[
            html.B(head), html.Pre(body.strip()) if body.strip() else None]))
    return out


KINDS = {  # what each labelling card shows: its file, row key, choices and noun
    "claims": ("claims_to_label.csv", "claim_id", [("Supported", "supported"), ("Not supported", "not_supported")],
               "Claim"),
    "branches": ("branches_to_label.csv", "node_id", [("Good branch", "good"), ("Bad branch", "bad")], "Branch"),
}


def _index(rows: list[dict], key: str, current: str | None) -> int:
    """Where the card is: the row it showed last, else the first one still unlabelled, else the first."""
    ids = [r[key] for r in rows]
    if current in ids:
        return ids.index(current)
    return next((i for i, r in enumerate(rows) if not r.get("label")), 0)


def _next_unlabelled(rows: list[dict], i: int) -> int | None:
    """The next unlabelled row after i, wrapping round; None when every other row is labelled."""
    n = len(rows)
    return next(((i + k) % n for k in range(1, n) if not rows[(i + k) % n].get("label")), None)


def _step(kind: str, current: str | None, action: str, choice: str | None = None, note: str | None = None) -> str | None:
    """Apply a card action and return the row ID to show next.

    prev / next: one row back or on, through every row, labelled or not. skip: the next unlabelled row,
    saving nothing. confirm: save the label and note, then the next unlabelled row (or stay, if none is left).
    """
    name, key, _, _ = KINDS[kind]
    rows = _rows(name, key)
    if not rows:
        return None
    i = _index(rows, key, current)
    if action == "confirm" and choice:
        _set_label(kind, rows[i][key], choice, note or "")
        rows = _rows(name, key)
        j = _next_unlabelled(rows, i)
        i = i if j is None else j
    elif action == "skip":
        j = _next_unlabelled(rows, i)
        i = min(i + 1, len(rows) - 1) if j is None else j
    elif action == "prev":
        i = max(i - 1, 0)
    elif action == "next":
        i = min(i + 1, len(rows) - 1)
    return rows[i][key]


def _branch_row(node_id: str | None) -> dict:
    """The branch's row in results.json, with its full content and parent (older results may lack them until
    Recompute fills them in)."""
    if not node_id:
        return {}
    path = _paths()["results"] / "results.json"
    try:
        runs = json.loads(path.read_text(encoding="utf-8"))["runs"]
    except (OSError, ValueError, KeyError):
        return {}
    return next((b for r in runs for b in r.get("branch_rows", []) if b.get("node_id") == node_id), {})


def _branch_content(node_id: str | None) -> dict | None:
    return _branch_row(node_id).get("content")


_cite_seq = itertools.count()  # makes each link's ID unique: one chunk can be cited by several points


def _cites(ids, topic: str = "") -> list:
    """The point's chunk IDs, each a link that opens the chunk's full text and metadata."""
    ids = [i for i in (ids or []) if i]
    if not ids:
        return [" ", html.Span("[no citation]", className="muted")]
    links = []
    for n, cid in enumerate(ids):
        links += ["; "] if n else []
        links.append(html.Button(cid, id={"type": "cite", "cid": cid, "topic": topic or "", "k": next(_cite_seq)},
                                 className="cite-link", title="Show this chunk's full text"))
    return [" ", html.Span(["[", *links, "]"], className="muted")]


def _chunk_panel(cid: str, topic: str) -> list:
    """The pop-up's contents: the chunk's metadata, then its full text."""
    from ...evaluation import chunk_details

    return chunk_view(cid, chunk_details(cid, topic or None),
                      "This chunk is in neither the topic's run workspace nor the snapshot.")


def chunk_view(cid: str, d: dict | None, missing: str, text_id: str = "ev-chunk-text") -> list:
    """A chunk's copy buttons, metadata and full text (the pop-up here, and the Tools page's chunk lookup)."""
    if d is None:
        return [html.H3(cid), html.P(missing, className="muted")]
    url = d["url"] if (d["url"] or "").startswith(("http://", "https://")) else ""
    fields = [("Title", d["title"]), ("Publisher", d["publisher"] or "(none listed)"), ("Source", d["source"]),
              ("Type", d["source_type"]), ("Section", d["section"]), ("Published", d["published"]),
              ("Item", d["item_id"]), ("URL", d["url"]), ("Found in", d["found_in"])]
    meta = [(k, html.A(url, href=url, target="_blank", rel="noopener noreferrer") if k == "URL" and url else v)
            for k, v in fields]
    everything = "\n".join([cid, *(f"{k}: {v}" for k, v in fields if v), "", "Full text:", d["text"]])
    return [html.Div(className="row", children=[
                html.Span(style={"flex": 1}),
                dcc.Clipboard(content=everything, children="Copy metadata and full text", copied_children="Copied",
                              title="Copy the chunk ID, its metadata and its full text", className="btn small")]),
            html.H3(cid),
            html.Table(className="chunk-meta", children=[html.Tr([html.Th(k), html.Td(v)]) for k, v in meta if v]),
            html.Div(className="row", children=[
                html.B("Full text"), html.Span(style={"flex": 1}),
                dcc.Clipboard(target_id=text_id, children="Copy full text", copied_children="Copied",
                              title="Copy the chunk's full text to the clipboard", className="btn small")]),
            html.Pre(d["text"], id=text_id, className="chunk-text")]


def _branch_body(r: dict) -> list:
    """The branch in full, then (for a mapping or a draft) its parent's content, folded away."""
    row = _branch_row(r["node_id"])
    c = row.get("content")
    if not c:
        return [html.P(r["summary"]),
                html.P("Cited IDs are not in these results yet: click Recompute to load the full branch.",
                       className="muted")]
    topic = r.get("topic", "")
    return _content_view(c, topic) + _parent_view(row, topic)


def _parent_view(row: dict, topic: str = "") -> list:
    """The parent outline or mapping, content only: never its label or note, so it informs the structure checks
    without anchoring the judgment. Folded until asked for."""
    depth = int(row.get("depth") or 0)
    if depth < 2:
        return []
    title = f"Parent {_node_kind(depth - 1)} (show)"
    if "parent_id" not in row:
        return [html.P(f"{title[:-7]} not in these results yet: click Recompute.", className="muted")]
    parent = _branch_content(row.get("parent_id"))
    body = _content_view(parent, topic) if parent else [html.P("The parent is not among the scored branches.",
                                                        className="muted")]
    return [html.Details(className="parent-branch", key=f"parent-{row['node_id']}", open=False,
                         children=[html.Summary(title), html.Div(body, className="parent-body")])]


def _content_view(c: dict, topic: str = "") -> list:
    """Every section and point with the chunk IDs each one cites; the draft's summary and bullets."""
    out = [html.P(html.B("No supported finding: the draft says no chunk supports any finding."))] \
        if c.get("no_supported_finding") else []
    if c.get("angle"):
        out.append(html.P([html.B("Angle: "), c["angle"]]))
    for sec in c.get("sections", []):
        out += [html.B(sec.get("heading", "")),
                html.Ul([html.Li([p.get("text", ""), *_cites(p.get("chunk_ids"), topic)]) for p in sec.get("points", [])])]
    if c.get("executive_summary"):
        out += [html.B("Executive summary"),
                html.Ul([html.Li([x.get("text", ""), *_cites(x.get("chunk_ids"), topic)]) for x in c["executive_summary"]])]
    if c.get("themes"):
        out += [html.B("Theme summaries"),
                html.Ul([html.Li(f"{t.get('theme_id', '')}: {t.get('summary', '')}") for t in c["themes"]])]
    if c.get("bullets"):
        out += [html.B("Bullets"),
                html.Ul([html.Li([b.get("text", ""), *_cites(b.get("chunk_ids"), topic)]) for b in c["bullets"]])]
    if c.get("technology_map"):
        out += [html.B("Technology map"),
                html.Ul([html.Li([f"{t.get('name', '')} ({t.get('kind', '')})", *_cites(t.get("chunk_ids"), topic)])
                         for t in c["technology_map"]])]
    if c.get("not_covered"):
        out += [html.B("Not covered"), html.Ul([html.Li(x) for x in c["not_covered"]])]
    return out or [html.P("(empty branch)", className="muted")]


NODE_KINDS = {1: "outline", 2: "evidence mapping", 3: "draft"}


def _node_kind(depth) -> str:
    """What a ToT node is at its depth, as the Critic was told when it scored it."""
    try:
        return NODE_KINDS.get(int(depth), "branch")
    except (TypeError, ValueError):
        return "branch"


def _card(kind: str, current: str | None = None) -> list:
    """One item to label, with its position, the label choice, a note, Confirm and « Previous / Skip / Next »."""
    name, key, options, noun = KINDS[kind]
    rows = _rows(name, key)
    if not rows:
        return [html.P(f"No {noun.lower()}s to label yet. Run an evaluation first.", className="muted")]
    i = _index(rows, key, current)
    r = rows[i]
    done = sum(1 for x in rows if x.get("label"))
    suggested = sum(1 for x in rows if x.get("ai_label") and not x.get("label"))
    head = [html.Span(f"{noun} {i + 1} of {len(rows)}", className="chip"),
            html.Span(f"{done} labelled, {len(rows) - done} to go"
                      + (f" ({suggested} with an AI suggestion to review)" if suggested else ""), className="muted")]
    if r.get("label"):
        head.append(html.Span(f"Your label: {r['label'].replace('_', ' ')}", className="chip"))
    elif r.get("ai_label"):
        head.append(html.Span("AI suggestion, not confirmed yet", className="chip"))
    if kind == "claims":
        body = [html.Div([html.Span(f"{r['config']} · {r['topic']}", className="chip"), html.B(r["claim"])]),
                html.Details([html.Summary(_cited_title(r)),
                              html.Div(f"Cites: {r['cited']}", className="muted"),
                              *_cited_sources(r["cited_text"])])]
    else:
        body = [html.Div([html.Span(f"{r['topic']} · depth {r['depth']}: {_node_kind(r['depth'])}", className="chip")]),
                *_branch_body(r),
                # Hidden until asked for, so the person judges the branch before seeing what the Critic thought.
                html.Details(className="critic-score", key=f"critic-{r[key]}", open=False, children=[
                    html.Summary("Critic score (show)"),
                    html.Span(f"{float(r['critic_total']):.2f} (the Critic keeps branches scoring {_critic_threshold():.2f} or more)")])]
    if r.get("ai_label"):
        body.append(_ai_block(r))
    pick = r.get("label") or r.get("ai_label") or None  # the AI's pick is pre-filled until you confirm your own
    note = r.get("note") if r.get("label") else (r.get("note") or r.get("ai_note"))
    ids = {"file": kind, "id": r[key]}
    nav = lambda d, text: html.Button(text, id={"type": "nav", "file": kind, "dir": d},  # noqa: E731
                                      className="btn small")
    return [html.Div(className="row", children=head), *body,
            html.Div(className="row", children=[
                dcc.RadioItems(id={"type": "choice", **ids}, options=[{"label": a, "value": b} for a, b in options],
                               value=pick, inline=True, className="label-choice",
                               inputStyle={"marginRight": "6px"}, labelStyle={"marginRight": "18px"})]),
            _note_box(kind, r[key], note),
            html.Div(className="row", children=[
                html.Button("Update label" if r.get("label") else "Confirm", id={"type": "confirm", **ids},
                            className="btn small primary", disabled=not pick),
                html.Span(style={"flex": 1}),
                nav("prev", "« Previous"), nav("skip", "Skip"), nav("next", "Next »")])]


def _critic_threshold() -> float:
    from ...config import get_config

    return float(get_config().tot["critic_threshold"])


def _ai_block(r: dict):
    """The judge's suggestion and its part-by-part reasoning, for the person to check against the sources."""
    return html.Div(className="ai-suggest", children=[
        html.Div([html.B(f"AI suggestion: {r['ai_label'].replace('_', ' ')}"),
                  html.Span(f"  ·  {r.get('ai_model') or 'judge'}", className="muted")]),
        html.Details(open=True, children=[html.Summary("AI reasoning, part by part (✓ backed, ✗ not backed)"),
                                          html.Pre(r.get("ai_reason") or "")]),
        html.Div(f"AI note: {r['ai_note']}", className="muted") if r.get("ai_note") else None])


def _note_box(file: str, row_id: str, note: str | None = None):
    return html.Div(className="row note-row", children=[
        html.Label("Note (optional):", className="muted"),
        dcc.Input(id={"type": "note", "file": file, "id": row_id}, type="text", value=note or "", debounce=False,
                  maxLength=500, placeholder="Why this label? Saved with it, listed under the results.",
                  className="note-input")])


def _set_label(file: str, row_id: str, value: str, note: str | None = None) -> None:
    from ...evaluation import clean_note, update_label_row

    name, key = ("claims_to_label.csv", "claim_id") if file == "claims" else ("branches_to_label.csv", "node_id")
    fields = {"label": value} if note is None else {"label": value, "note": clean_note(note)}
    update_label_row(_paths()["results"] / name, key, row_id, fields)


def _recompute(positions) -> tuple:
    """Recompute, then redraw the summary and both label cards at the item each was on, so new content
    (such as a branch's cited IDs) shows without a page reload."""
    from ...evaluation import recompute_summary

    recompute_summary()
    return (_recompute_msg(), _summary(), no_update,
            *[_card(k, pos) for k, pos in zip(KINDS, positions)])


def _summary_after_label():
    """The results with the new label counted (local files only, no API calls). Not while an evaluation runs."""
    from ...evaluation import refresh_summary

    if _running():
        return no_update
    try:
        return _summary() if refresh_summary() is not None else no_update
    except (OSError, ValueError, KeyError):  # a half-written or older results.json: the button still works
        return no_update


def layout(_search: str = ""):
    return html.Div([
        dcc.Interval(id="ev-poll", interval=_poll_ms()),
        html.H1("Evaluation"),
        html.P("Run evaluation harvests the four topics once into a frozen snapshot, then compares A (prompt only), "
               "B (RAG, single pass) and C (full HorizonScan), and runs five fault tests. It records every LLM and "
               "embedding call, so Replay reruns it with no API keys, no network and no cost.", className="lede"),
        html.Div(className="row", children=[
            html.Button("Run evaluation", id="ev-run", className="btn primary"),
            html.Button("Replay", id="ev-replay", className="btn"),
            html.Button("Recompute results", id="ev-recompute", className="btn"),
            html.Span(id="ev-msg", className="muted")]),
        html.Pre(id="ev-log", children=_log_tail(), style={"maxHeight": "220px", "overflowY": "auto", "marginTop": "10px"}),
        dcc.Store(id="ev-pos-claims"), dcc.Store(id="ev-pos-branches"),
        html.Div(className="card", children=[
            html.H2("Label claims", style={"marginTop": 0}),
            html.P("Groundedness comes from these labels. Supported only if every part of the claim is backed by "
                   "the chunk(s) it cites. Pick a label, add a note if you like, then Confirm.", className="muted"),
            html.Div(className="row", children=[
                html.Button("Pre-label with AI (Gemini)", id="ev-prelabel", className="btn small"),
                html.Span(id="ev-prelabel-msg", className="muted")]),
            html.Pre(id="ev-prelabel-log", children=_prelabel_log()[0], style=_prelabel_log()[1]),
            html.Div(id="ev-card-claims", children=_card("claims"))]),
        html.Div(className="card", children=[
            html.H2("Label branches", style={"marginTop": 0}),
            html.P("Critic calibration comes from these labels. A branch is one candidate outline (depth 1), evidence "
                   "mapping (depth 2) or draft (depth 3) from C's Tree-of-Thought. Judge it before looking at its Critic score.",
                   className="muted"),
            html.Div(id="ev-card-branches", children=_card("branches"))]),
        # The chunk a citation link opens, over the page; hidden until a link is clicked. Escape closes it too
        # (assets/chunk_escape.js).
        html.Div(id="ev-chunk", className="chunk-modal", style={"display": "none"}, children=[
            html.Div(className="chunk-dialog", role="dialog", children=[
                html.Div(className="row", children=[html.B("Cited chunk"), html.Span(style={"flex": 1}),
                                                    html.Button("Close", id="ev-chunk-close", className="btn small")]),
                html.Div(id="ev-chunk-body")])]),
        html.Div(className="card", id="ev-summary", children=_summary()),
    ])


def _recompute_msg() -> str:
    msg = "Results recomputed with the current labels."
    if not (_paths()["snapshot"] / "horizonscan.sqlite").exists():
        msg += " The snapshot (eval/snapshot/horizonscan.sqlite) is missing, so the cited texts were not refreshed."
    return msg


def register(app):
    @app.callback(Output("ev-msg", "children"), Output("ev-summary", "children"),
                  Output("ev-poll", "interval", allow_duplicate=True),
                  *[Output(f"ev-card-{k}", "children", allow_duplicate=True) for k in KINDS],
                  Input("ev-run", "n_clicks"), Input("ev-replay", "n_clicks"), Input("ev-recompute", "n_clicks"),
                  *[State(f"ev-pos-{k}", "data") for k in KINDS], prevent_initial_call=True)
    def start(_run, _replay, _recompute_clicks, *positions):
        keep = [no_update] * len(KINDS)
        if ctx.triggered_id == "ev-recompute":
            try:
                return _recompute(positions)
            except FileNotFoundError:
                return "No results to recompute yet.", no_update, no_update, *keep
        return _start(replay=ctx.triggered_id == "ev-replay"), no_update, _poll_ms(), *keep  # started: refresh fast

    @app.callback(Output("ev-log", "children"), Output("ev-summary", "children", allow_duplicate=True),
                  Output("ev-poll", "interval"), Output("ev-prelabel-log", "children"),
                  Output("ev-prelabel-log", "style"), Input("ev-poll", "n_intervals"), prevent_initial_call=True)
    def poll(_n):
        return (_log_tail(), (_summary() if not _running() else no_update), _poll_ms(), *_prelabel_log())

    for kind in KINDS:
        _register_card(app, kind)

    @app.callback(Output("ev-prelabel-msg", "children"), Output("ev-poll", "interval", allow_duplicate=True),
                  Input("ev-prelabel", "n_clicks"), prevent_initial_call=True)
    def prelabel(_n):
        msg = _start_prelabel()
        return msg, _poll_ms()

    @app.callback(Output("ev-chunk", "style"), Output("ev-chunk-body", "children"),
                  Input({"type": "cite", "cid": ALL, "topic": ALL, "k": ALL}, "n_clicks"),
                  Input("ev-chunk-close", "n_clicks"), prevent_initial_call=True)
    def show_chunk(_cites_clicked, _close):
        t = ctx.triggered_id
        if t == "ev-chunk-close":
            return {"display": "none"}, no_update
        if not isinstance(t, dict) or not (ctx.triggered and ctx.triggered[0]["value"]):
            return no_update, no_update  # links drawn by a card redraw, not a click
        cid, topic = t.get("cid"), t.get("topic")
        if not isinstance(cid, str) or not isinstance(topic, str):
            return no_update, no_update  # not an ID this page drew
        return {}, _chunk_panel(cid, topic)

    @app.callback(Output({"type": "confirm", "file": MATCH, "id": MATCH}, "disabled"),
                  Input({"type": "choice", "file": MATCH, "id": MATCH}, "value"))
    def enable_confirm(choice):
        return not choice


def _register_card(app, kind: str) -> None:
    @app.callback(Output(f"ev-card-{kind}", "children"), Output(f"ev-pos-{kind}", "data"),
                  Output("ev-summary", "children", allow_duplicate=True),
                  Input({"type": "nav", "file": kind, "dir": ALL}, "n_clicks"),
                  Input({"type": "confirm", "file": kind, "id": ALL}, "n_clicks"),
                  State({"type": "choice", "file": kind, "id": ALL}, "value"),
                  State({"type": "note", "file": kind, "id": ALL}, "value"),
                  State(f"ev-pos-{kind}", "data"), prevent_initial_call=True)
    def act(_navs, _confirms, choices, notes, pos):
        t = ctx.triggered_id
        if not t or not (ctx.triggered and ctx.triggered[0]["value"]):
            return no_update, no_update, no_update  # a redraw, not a click
        action = t.get("dir") or "confirm"
        choice = (choices or [None])[0] if action == "confirm" else None
        if action == "confirm" and not choice:
            return no_update, no_update, no_update  # Confirm is disabled until a label is picked
        new = _step(kind, pos, action, choice, (notes or [""])[0])
        return _card(kind, new), new, (_summary_after_label() if action == "confirm" else no_update)
