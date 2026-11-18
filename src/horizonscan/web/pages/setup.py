"""Setup: paste API keys and email settings, see which sources will work, storage status, test email."""
from __future__ import annotations

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...locations import app_home
from ...config import (ALL_SOURCES, KEYS, SMTP_KEYS, SOURCE_KEYS, key_status, missing_required_keys, save_secrets,
                       source_available, store_label)
from ...schemas import Chunk, Item, Run
from ...storage import get_storage

NEED = {"required": "Required. Runs are blocked until it is set.", "source": "Required for that source. Skipped if empty.",
        "optional": "Optional."}


def _status_cell(name: str, need: str, status: str):
    cls = "ok" if status.startswith("set") else ("bad" if need == "required" else "muted")
    return html.Span(status, className=cls)


def _missing_notice():
    missing = missing_required_keys()
    if not missing:
        return None
    return html.Div(className="notice", children=f"Runs are blocked until these keys are set: {', '.join(missing)}.")


def _key_rows():
    """One row per API key, each with its own Save button (Enter in the box also saves)."""
    status = {k["name"]: k["status"] for k in key_status()}
    rows = []
    for k in KEYS:
        n = k["name"]
        rows.append(html.Tr([
            html.Td(html.Code(n)), html.Td(k["used_for"]), html.Td(NEED[k["need"]], className="muted"),
            html.Td(id={"type": "api-key-status", "name": n}, children=_status_cell(n, k["need"], status[n]),
                    className="nowrap"),
            html.Td(html.Div(className="row key-save", children=[
                dcc.Input(id={"type": "api-key", "name": n}, type="password", placeholder="paste to set or change",
                          autoComplete="off", debounce=False, className="grow"),
                html.Button("Save", id={"type": "api-key-save", "name": n}, className="btn small primary")])),
            html.Td(id={"type": "api-key-msg", "name": n}, className="muted"),
        ]))
    return rows


def _sources():
    rows = []
    for s in ALL_SOURCES:
        ok = source_available(s)
        key = SOURCE_KEYS[s]
        rows.append(html.Tr([html.Td(s), html.Td("will run" if ok else f"skipped: {key} is missing",
                                                  className="ok" if ok else "warn")]))
    return rows


def _storage():
    st = get_storage()
    try:
        from ...retrieval.store import get_store

        chunks_vec = get_store().count()
    except Exception as exc:  # noqa: BLE001
        chunks_vec = f"unavailable ({exc})"
    return html.Ul([
        html.Li(f"SQLite: {st.path} · {st.count(Item)} items, {st.count(Chunk)} chunks, {st.count(Run)} runs"),
        html.Li(f"ChromaDB: {chunks_vec} chunk vectors"),
    ])


def layout(_search: str = ""):
    smtp = {k["name"]: k["status"] for k in key_status() if k["name"] in SMTP_KEYS}
    return html.Div([
        html.H1("Setup"),
        html.P("Keys are stored outside the HorizonScan folder, so they survive new versions and re-installs, "
               "and are shown here only by their last 4 characters.", className="lede"),
        html.P(["Stored in: ", html.B(store_label())], className="muted"),
        html.P(["Profiles and run history are kept in: ", html.B(str(app_home())),
                " (outside the HorizonScan folder, so they also survive re-installs)."], className="muted"),
        html.Div(id="missing-notice", children=_missing_notice()),
        html.Div(className="card", children=[
            html.H2("API keys", style={"marginTop": 0}),
            html.Table(className="t", children=[html.Thead(html.Tr([html.Th(x) for x in
                                                                     ["Key", "Used for", "Needed", "Status", "New value", ""]])),
                                                 html.Tbody(_key_rows(), id="key-rows")]),
            html.H2("Email (optional)"),
            html.P("Any SMTP account works. Without these, HorizonScan skips the email and the web app still lists "
                   "every run.", className="muted"),
            html.Div(className="row", children=[
                html.Div(className="grow", children=[html.Label(f"{n} ({smtp[n]})"),
                                                     dcc.Input(id={"type": "key", "name": n},
                                                               type="password" if n == "SMTP_PASSWORD" else "text",
                                                               autoComplete="off")])
                for n in SMTP_KEYS]),
            html.Div(className="row", style={"marginTop": "12px"}, children=[
                html.Button("Save email settings", id="save-keys", className="btn primary"),
                html.Span(id="save-result", className="muted")]),
        ]),
        html.Div(className="card", children=[
            html.H2("Test email", style={"marginTop": 0}),
            html.Div(className="row", children=[
                dcc.Input(id="test-to", type="email", placeholder="you@example.com", className="grow"),
                html.Button("Send test email", id="send-test", className="btn")]),
            html.Div(id="test-result", className="muted", style={"marginTop": "6px"}),
        ]),
        html.Div(className="row", style={"alignItems": "flex-start"}, children=[
            html.Div(className="card grow", children=[html.H2("Sources", style={"marginTop": 0}),
                                                      html.Table(className="t", children=html.Tbody(_sources(), id="source-rows"))]),
            html.Div(className="card grow", children=[html.H2("Storage", style={"marginTop": 0}), _storage()]),
        ]),
    ])


def save_key(trigger, clicks, submits, values, ids):
    """The per-key save: (statuses, messages, input values) for every API key row, then sources and the notice."""
    names = [i["name"] for i in ids]
    n = len(names)
    keep = [no_update] * n
    if not isinstance(trigger, dict) or trigger.get("name") not in names:
        return keep, keep, keep, no_update, no_update
    idx = names.index(trigger["name"])
    if not ((clicks[idx] if trigger.get("type") == "api-key-save" else submits[idx]) or 0):
        return keep, keep, keep, no_update, no_update  # a re-render, not a press
    messages, inputs = list(keep), list(keep)
    value = (values[idx] or "").strip()
    if not value:
        messages[idx] = "Paste a value first."
        return keep, messages, keep, no_update, no_update
    try:
        save_secrets({names[idx]: value})
    except ValueError as exc:
        messages[idx] = f"Not saved: {exc}"
        return keep, messages, keep, no_update, no_update
    status = {k["name"]: k["status"] for k in key_status()}
    need = {k["name"]: k["need"] for k in KEYS}
    statuses = list(keep)
    statuses[idx] = _status_cell(names[idx], need[names[idx]], status[names[idx]])
    messages[idx] = html.Span("Saved.", className="ok")
    inputs[idx] = ""  # clear the box so the key is not left on screen
    return statuses, messages, inputs, _sources(), _missing_notice()


def register(app):
    @app.callback(Output({"type": "api-key-status", "name": ALL}, "children"),
                  Output({"type": "api-key-msg", "name": ALL}, "children"),
                  Output({"type": "api-key", "name": ALL}, "value"),
                  Output("source-rows", "children", allow_duplicate=True),
                  Output("missing-notice", "children"),
                  Input({"type": "api-key-save", "name": ALL}, "n_clicks"),
                  Input({"type": "api-key", "name": ALL}, "n_submit"),
                  State({"type": "api-key", "name": ALL}, "value"),
                  State({"type": "api-key", "name": ALL}, "id"), prevent_initial_call=True)
    def save_one(clicks, submits, values, ids):
        """Save only the key whose Save button was pressed (or whose box got Enter); other boxes keep their text."""
        return save_key(ctx.triggered_id, clicks, submits, values, ids)

    @app.callback(Output("save-result", "children"), Output("source-rows", "children"),
                  Input("save-keys", "n_clicks"), State({"type": "key", "name": ALL}, "value"),
                  State({"type": "key", "name": ALL}, "id"), prevent_initial_call=True)
    def save_email(_n, values, ids):
        pairs = {i["name"]: v for i, v in zip(ids, values) if v}
        try:
            saved = save_secrets(pairs)
        except ValueError as exc:
            return f"Not saved: {exc}", _sources()
        msg = f"Saved {', '.join(saved)}." if saved else "Nothing to save: fill in a field first."
        return msg, _sources()

    @app.callback(Output("test-result", "children"), Input("send-test", "n_clicks"), State("test-to", "value"),
                  prevent_initial_call=True)
    def test_email(_n, to):
        from ...notify.email import send

        if not to:
            return "Enter an address first."
        result = send(to, "[HorizonScan] Test email", "This is a test email from HorizonScan. Email notices work.")
        return {"sent": f"Sent to {to}."}.get(result, f"Not sent: {result}")
