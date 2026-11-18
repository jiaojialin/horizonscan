"""Setup: paste API keys and email settings, see which sources will work, storage status, test email."""
from __future__ import annotations

from dash import ALL, Input, Output, State, dcc, html

from ...locations import app_home
from ...config import (ALL_SOURCES, KEYS, SMTP_KEYS, SOURCE_KEYS, key_status, missing_required_keys, save_secrets,
                       source_available, store_label)
from ...schemas import Chunk, Item, Run
from ...storage import get_storage

NEED = {"required": "Required. Runs are blocked until it is set.", "source": "Required for that source. Skipped if empty.",
        "optional": "Optional."}


def _key_rows():
    status = {k["name"]: k["status"] for k in key_status()}
    rows = []
    for k in KEYS:
        st = status[k["name"]]
        rows.append(html.Tr([
            html.Td(html.Code(k["name"])), html.Td(k["used_for"]), html.Td(NEED[k["need"]], className="muted"),
            html.Td(st, className="ok" if st.startswith("set") else ("bad" if k["need"] == "required" else "muted")),
            html.Td(dcc.Input(id={"type": "key", "name": k["name"]}, type="password",
                              placeholder="paste to set or change", autoComplete="off")),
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
    missing = missing_required_keys()
    smtp = {k["name"]: k["status"] for k in key_status() if k["name"] in SMTP_KEYS}
    return html.Div([
        html.H1("Setup"),
        html.P("Keys are stored outside the HorizonScan folder, so they survive new versions and re-installs, "
               "and are shown here only by their last 4 characters.", className="lede"),
        html.P(["Stored in: ", html.B(store_label())], className="muted"),
        html.P(["Profiles and run history are kept in: ", html.B(str(app_home())),
                " (outside the HorizonScan folder, so they also survive re-installs)."], className="muted"),
        html.Div(className="notice", children=f"Runs are blocked until these keys are set: {', '.join(missing)}.")
        if missing else None,
        html.Div(className="card", children=[
            html.H2("API keys", style={"marginTop": 0}),
            html.Table(className="t", children=[html.Thead(html.Tr([html.Th(x) for x in
                                                                     ["Key", "Used for", "Needed", "Status", "New value"]])),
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
                html.Button("Save", id="save-keys", className="btn primary"),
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


def register(app):
    @app.callback(Output("save-result", "children"), Output("key-rows", "children"), Output("source-rows", "children"),
                  Input("save-keys", "n_clicks"), State({"type": "key", "name": ALL}, "value"),
                  State({"type": "key", "name": ALL}, "id"), prevent_initial_call=True)
    def save(_n, values, ids):
        pairs = {i["name"]: v for i, v in zip(ids, values) if v}
        try:
            saved = save_secrets(pairs)
        except ValueError as exc:
            return f"Not saved: {exc}", _key_rows(), _sources()
        msg = f"Saved {', '.join(saved)}." if saved else "Nothing to save: paste a value first."
        return msg, _key_rows(), _sources()

    @app.callback(Output("test-result", "children"), Input("send-test", "n_clicks"), State("test-to", "value"),
                  prevent_initial_call=True)
    def test_email(_n, to):
        from ...notify.email import send

        if not to:
            return "Enter an address first."
        result = send(to, "[HorizonScan] Test email", "This is a test email from HorizonScan. Email notices work.")
        return {"sent": f"Sent to {to}."}.get(result, f"Not sent: {result}")
