"""Evaluation: Run evaluation, Replay (no keys, no network, no cost), label claims and branches, see results."""
from __future__ import annotations

import csv
import os
import subprocess
import sys

from dash import ALL, MATCH, Input, Output, State, ctx, dcc, html, no_update

from ...config import ROOT, data_dir, missing_required_keys

LOG = "eval.log"
_proc: subprocess.Popen | None = None  # the evaluation process this web app started


def _paths():
    from ...evaluation import paths

    return paths()


def _running() -> bool:
    return _proc is not None and _proc.poll() is None


def _poll_ms() -> int:
    from .runs import poll_ms

    return max(4000, poll_ms(True)) if _running() else poll_ms(False)


def _start(replay: bool) -> str:
    if _running():
        return "An evaluation is already running."
    if not replay and missing_required_keys():
        return f"Set these keys on the Settings page first: {', '.join(missing_required_keys())}."
    if replay and not (_paths()["snapshot"] / "manifest.json").exists():
        return "There is no recorded evaluation to replay yet. Run the evaluation once with keys."
    global _proc
    log = open(data_dir() / LOG, "w")
    args = [sys.executable, "-m", "horizonscan.cli", "eval", "--faults"] + (["--replay"] if replay else [])
    _proc = subprocess.Popen(args, cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT,
                             env={**os.environ, "PYTHONUNBUFFERED": "1"})
    log.close()  # the child keeps its own handle
    return ("Replay started: it reruns the recorded evaluation from the snapshot." if replay else
            "Evaluation started. It harvests the four topics once, then runs A, B and C and the fault tests. "
            "This takes a while.")


def _log_tail() -> str:
    path = data_dir() / LOG
    if not path.exists():
        return ""
    lines = [l for l in path.read_text(errors="replace").splitlines() if " horizonscan" in l or "Error" in l
             or "Traceback" in l]
    return "\n".join(lines[-25:])


def _summary():
    path = _paths()["results"] / "summary.md"
    if not path.exists():
        return html.P("No results yet.", className="muted")
    return dcc.Markdown(path.read_text(encoding="utf-8"), className="md")


def _rows(name: str, key: str) -> list[dict]:
    path = _paths()["results"] / name
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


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


def _label_view():
    all_claims, all_branches = _rows("claims_to_label.csv", "claim_id"), _rows("branches_to_label.csv", "node_id")
    claims = [r for r in all_claims if not r.get("label")]
    branches = [r for r in all_branches if not r.get("label")]
    shown = [x for x in ([f"{min(5, len(claims))} of {len(claims)} claims"] if claims else [])
             + ([f"{min(3, len(branches))} of {len(branches)} branches"] if branches else [])]
    out = [html.P(f"{len(claims)} claims and {len(branches)} branches still need a label."
                  + (f" Showing the next {' and '.join(shown)}; pick a label, add a note if you like, then Confirm; the card is replaced by the next. The "
                     "results below update as you go." if shown else ""), className="muted")]
    for r in claims[:5]:
        out.append(html.Div(className="bullet", children=[
            html.Div([html.Span(f"{r['config']} · {r['topic']}", className="chip"), html.B(r["claim"])]),
            html.Details([html.Summary(_cited_title(r)),
                          html.Div(f"Cites: {r['cited']}", className="muted"),
                          *_cited_sources(r["cited_text"])]),
            *_decide("claims", r["claim_id"], r.get("note"),
                     [("Supported", "supported"), ("Not supported", "not_supported")])]))
    for r in branches[:3]:
        out.append(html.Div(className="bullet", children=[
            html.Div([html.Span(f"branch · depth {r['depth']} · Critic {float(r['critic_total']):.2f}", className="chip")]),
            html.P(r["summary"]),
            *_decide("branches", r["node_id"], r.get("note"), [("Good branch", "good"), ("Bad branch", "bad")])]))
    out.append(_labelled_list([r for r in all_claims if r.get("label")],
                              [r for r in all_branches if r.get("label")]))
    return out


def _decide(file: str, row_id: str, note: str | None, options: list[tuple[str, str]]) -> list:
    """Pick a label, optionally type a note, then Confirm (enabled once a label is picked) saves both."""
    key = {"file": file, "id": row_id}
    return [html.Div(className="row", children=[
                dcc.RadioItems(id={"type": "choice", **key}, options=[{"label": a, "value": b} for a, b in options],
                               value=None, inline=True, className="label-choice",
                               inputStyle={"marginRight": "6px"}, labelStyle={"marginRight": "18px"})]),
            _note_box(file, row_id, note),
            html.Div(className="row", children=[
                html.Button("Confirm", id={"type": "confirm", **key}, className="btn small primary", disabled=True)])]


def _note_box(file: str, row_id: str, note: str | None = None):
    return html.Div(className="row note-row", children=[
        html.Label("Note (optional):", className="muted"),
        dcc.Input(id={"type": "note", "file": file, "id": row_id}, type="text", value=note or "", debounce=False,
                  maxLength=500, placeholder="Why this label? Saved with it, listed under the results.",
                  className="note-input")])


def _labelled_list(claims: list[dict], branches: list[dict]):
    """What you have labelled so far, each with its note and an Undo that puts the card back at the top."""
    if not claims and not branches:
        return None
    items = []
    for file, rows, key in (("claims", claims, "claim_id"), ("branches", branches, "node_id")):
        for r in rows:
            what = (f"{r['config']} · {r['topic']}", r["claim"]) if file == "claims" else \
                (f"branch · {r['topic']} · depth {r['depth']}", r["summary"])
            items.append(html.Div(className="labelled-row", children=[
                html.Span(what[0], className="chip"),
                html.B(r["label"].replace("_", " ")),
                html.Span(what[1][:140] + ("…" if len(what[1]) > 140 else ""), className="labelled-text"),
                html.Span(f"Note: {r['note']}", className="muted") if r.get("note") else None,
                html.Button("Undo", id={"type": "undo", "file": file, "id": r[key]}, className="linkbtn")]))
    return html.Details(className="labelled", children=[
        html.Summary(f"Labelled so far ({len(claims)} claims, {len(branches)} branches)"), *items])


def _unset_label(file: str, row_id: str) -> None:
    """Clear a label (the note stays) and move the row to the top, so its card is shown next."""
    name, key = ("claims_to_label.csv", "claim_id") if file == "claims" else ("branches_to_label.csv", "node_id")
    rows = _rows(name, key)
    hit = [r for r in rows if r[key] == row_id]
    if not hit:
        return
    hit[0]["label"] = ""
    rows = hit + [r for r in rows if r[key] != row_id]
    _write_rows(_paths()["results"] / name, rows)


def _write_rows(path, rows: list[dict]) -> None:
    fields = list(rows[0].keys()) + ([] if "note" in rows[0] else ["note"])  # older files had no note column
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, restval="")
        w.writeheader()
        w.writerows(rows)


def _set_label(file: str, row_id: str, value: str, note: str | None = None) -> None:
    from ...evaluation import clean_note

    name, key = ("claims_to_label.csv", "claim_id") if file == "claims" else ("branches_to_label.csv", "node_id")
    path = _paths()["results"] / name
    rows = _rows(name, key)
    for r in rows:
        if r[key] == row_id:
            r["label"] = value
            if note is not None:
                r["note"] = clean_note(note)
    if rows:
        _write_rows(path, rows)


def _value_for(t: dict, states: list[dict], values: list) -> str:
    """The value (label picked or note typed) on the card whose Confirm was clicked."""
    for st, val in zip(states, values):
        if st["id"]["file"] == t["file"] and st["id"]["id"] == t["id"]:
            return val or ""
    return ""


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
        html.Div(className="card", children=[html.H2("Label claims and branches", style={"marginTop": 0}),
                                             html.P("Groundedness and Critic calibration come from your labels.",
                                                    className="muted"),
                                             html.Div(id="ev-labels", children=_label_view())]),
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
                  Input("ev-run", "n_clicks"), Input("ev-replay", "n_clicks"), Input("ev-recompute", "n_clicks"),
                  prevent_initial_call=True)
    def start(*_):
        if ctx.triggered_id == "ev-recompute":
            from ...evaluation import recompute_summary

            try:
                recompute_summary()
                return _recompute_msg(), _summary(), no_update
            except FileNotFoundError:
                return "No results to recompute yet.", no_update, no_update
        return _start(replay=ctx.triggered_id == "ev-replay"), no_update, _poll_ms()  # started: refresh fast

    @app.callback(Output("ev-log", "children"), Output("ev-summary", "children", allow_duplicate=True),
                  Output("ev-poll", "interval"), Input("ev-poll", "n_intervals"), prevent_initial_call=True)
    def poll(_n):
        return _log_tail(), (_summary() if not _running() else no_update), _poll_ms()

    @app.callback(Output("ev-labels", "children"), Output("ev-summary", "children", allow_duplicate=True),
                  Input({"type": "confirm", "file": ALL, "id": ALL}, "n_clicks"),
                  Input({"type": "undo", "file": ALL, "id": ALL}, "n_clicks"),
                  State({"type": "choice", "file": ALL, "id": ALL}, "value"),
                  State({"type": "note", "file": ALL, "id": ALL}, "value"), prevent_initial_call=True)
    def label(clicks, undos, choices, notes):
        t = ctx.triggered_id
        if not t or not any(c for c in (undos if t.get("type") == "undo" else clicks) if c):
            return no_update, no_update  # a redraw, not a click
        if t["type"] == "undo":
            _unset_label(t["file"], t["id"])
        else:
            choice = _value_for(t, ctx.states_list[0], choices)
            if not choice:
                return no_update, no_update  # Confirm is disabled until a label is picked
            _set_label(t["file"], t["id"], choice, _value_for(t, ctx.states_list[1], notes))
        return _label_view(), _summary_after_label()

    @app.callback(Output({"type": "confirm", "file": MATCH, "id": MATCH}, "disabled"),
                  Input({"type": "choice", "file": MATCH, "id": MATCH}, "value"))
    def enable_confirm(choice):
        return not choice

