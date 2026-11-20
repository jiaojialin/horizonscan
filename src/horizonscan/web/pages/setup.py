"""Settings: paste API keys and email settings, see which sources will work, storage status, test email."""
from __future__ import annotations

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...locations import app_home
from ...config import (ALL_SOURCES, KEYS, SMTP_KEYS, SOURCE_KEYS, key_status, missing_required_keys, save_secrets,
                       smtp_configured, source_available, store_label)
from ...notify.recipient import clear_default_recipient, get_default_recipient, set_default_recipient
from ...schemas import Chunk, Item, Run
from ...storage import get_storage

NEED = {"required": "Required. Runs are blocked until it is set.", "source": "Required for that source. Skipped if empty.",
        "optional": "Optional."}


def _status_cell(name: str, need: str, status: str):
    cls = "ok" if status.startswith("set") else ("bad" if need == "required" else "muted")
    return html.Span(status, className=cls)


SMTP_HINTS = {"SMTP_HOST": "e.g. smtp.gmail.com", "SMTP_PORT": "587 (default) or 465",
              "SMTP_USER": "e.g. you@gmail.com", "SMTP_PASSWORD": "app password", "SMTP_FROM": "e.g. you@gmail.com"}


def _smtp_label(name: str, status: str):
    return [f"{name} ", html.Span(f"({status})", className="ok" if status.startswith("set") else "muted")]


def _test_hint():
    if smtp_configured():
        return None
    return "Set up SMTP above (at least SMTP_HOST and SMTP_FROM) and save to send a test email."


def test_email_message(to: str | None, result: str):
    """The send() result in plain words."""
    if result == "sent":
        return html.Span(f"Sent to {to}. Check that inbox (and its spam folder).", className="ok")
    if result == "skipped: no address":
        return html.Span("Enter an address to send the test to.", className="warn")
    if result == "skipped: SMTP not set up":
        return html.Span("Not sent: email is not set up yet. Fill in at least SMTP_HOST and SMTP_FROM above and save.",
                         className="warn")
    detail = result.removeprefix("error: ")
    return html.Span(["Not sent: the mail server refused or could not be reached. Check the host, port, user and "
                      "password. Server said: ", html.Code(detail)], className="bad")


def default_recipient_status():
    default = get_default_recipient()
    if default:
        return ["Default: ", html.B(default)]
    return html.Span("No default address. The topic assistant asks for an address for each new topic.",
                     className="muted")


def recipient_action(trigger, address):
    """Save or Remove the default recipient: (message, status line, input value, Remove disabled)."""
    if trigger == "remove-default-recipient":
        clear_default_recipient()
        return (html.Span("Removed. Topics already saved keep their own address.", className="ok"),
                default_recipient_status(), "", True)
    try:
        saved = set_default_recipient(address)
    except ValueError as exc:
        return html.Span(f"Not saved: {exc}.", className="warn"), no_update, no_update, no_update
    return (html.Span(f"Saved. New topics send summaries to {saved} unless you pick another address. "
                      "Topics already saved keep their own address.", className="ok"),
            default_recipient_status(), saved, False)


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
        html.H1("Settings"),
        html.P("Keys are stored outside the HorizonScan folder, so they survive new versions and re-installs, "
               "and are shown here only by their last 4 characters.", className="lede"),
        html.P(["Stored in: ", html.B(store_label())], className="muted"),
        html.P(["Topics and run history are kept in: ", html.B(str(app_home())),
                " (outside the HorizonScan folder, so they also survive re-installs)."], className="muted"),
        html.Div(id="missing-notice", children=_missing_notice()),
        html.Div(className="card", children=[
            html.H2("API keys", style={"marginTop": 0}),
            html.Table(className="t", children=[html.Thead(html.Tr([html.Th(x) for x in
                                                                     ["Key", "Used for", "Needed", "Status", "New value", ""]])),
                                                 html.Tbody(_key_rows(), id="key-rows")]),
        ]),
        html.Div(className="card", children=[
            html.H2("Email (optional)", style={"marginTop": 0}),
            html.P("HorizonScan has no mail server of its own: it sends the \"digest ready\" email through an SMTP "
                   "account you already have. Without one, runs still work and every digest is on the Summary and "
                   "Runs pages; you just get no email. HOST and FROM are needed; most providers also need USER and "
                   "PASSWORD. Port 587 uses STARTTLS (the default), 465 uses SSL.", className="muted"),
            html.P(["Gmail: host ", html.Code("smtp.gmail.com"), ", port ", html.Code("587"),
                    ", user and from are your Gmail address, and the password is a Google ",
                    html.A("app password", href="https://myaccount.google.com/apppasswords", target="_blank"),
                    " (needs 2-Step Verification; your normal password will not work)."], className="muted"),
            html.Div(className="row", children=[
                html.Div(className="grow", children=[
                    html.Label(id={"type": "smtp-label", "name": n}, children=_smtp_label(n, smtp[n])),
                    dcc.Input(id={"type": "key", "name": n}, type="password" if n == "SMTP_PASSWORD" else "text",
                              placeholder=SMTP_HINTS[n], autoComplete="off")])
                for n in SMTP_KEYS]),
            html.Div(className="row", style={"marginTop": "12px"}, children=[
                html.Button("Save email settings", id="save-keys", className="btn primary"),
                html.Span(id="save-result", className="muted")]),
            html.H3("Test email"),
            html.P("Sends one short email through the settings above, so you know they work before a run needs them.",
                   className="muted"),
            html.Div(className="row", children=[
                dcc.Input(id="test-to", type="email", placeholder="you@example.com", className="grow",
                          value=get_default_recipient()),
                html.Button("Send test email", id="send-test", className="btn", disabled=not smtp_configured())]),
            html.Div(id="test-hint", className="muted", style={"marginTop": "6px"}, children=_test_hint()),
            html.Div(id="test-result", style={"marginTop": "6px"}),
            html.H3("Default summary recipient"),
            html.P("The address the topic assistant and the form offer for each new topic, so you need not type it "
                   "every time; you can still pick another address for a topic. Each topic keeps the address it "
                   "was saved with: changing or removing the default does not change saved topics.",
                   className="muted"),
            html.Div(id="default-recipient-status", children=default_recipient_status()),
            html.Div(className="row", style={"marginTop": "6px"}, children=[
                dcc.Input(id="default-recipient", type="email", placeholder="you@example.com", className="grow",
                          value=get_default_recipient() or ""),
                html.Button("Save default", id="save-default-recipient", className="btn primary"),
                html.Button("Remove default", id="remove-default-recipient", className="btn",
                            disabled=not get_default_recipient())]),
            html.Div(id="default-recipient-result", style={"marginTop": "6px"}),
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


def save_email_settings(values, ids):
    """Save the SMTP fields that were filled in; returns the message, sources, labels, cleared boxes, test state."""
    pairs = {i["name"]: v for i, v in zip(ids, values) if v}
    keep = [no_update] * len(ids)
    try:
        saved = save_secrets(pairs)
    except ValueError as exc:
        return f"Not saved: {exc}", no_update, keep, keep, no_update, no_update
    status = {k["name"]: k["status"] for k in key_status()}
    labels = [_smtp_label(i["name"], status[i["name"]]) for i in ids]
    boxes = ["" if i["name"] in saved else no_update for i in ids]
    msg = f"Saved {', '.join(saved)}." if saved else "Nothing to save: fill in a field first."
    return msg, _sources(), labels, boxes, not smtp_configured(), _test_hint()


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
                  Output({"type": "smtp-label", "name": ALL}, "children"),
                  Output({"type": "key", "name": ALL}, "value"),
                  Output("send-test", "disabled"), Output("test-hint", "children"),
                  Input("save-keys", "n_clicks"), State({"type": "key", "name": ALL}, "value"),
                  State({"type": "key", "name": ALL}, "id"), prevent_initial_call=True)
    def save_email(_n, values, ids):
        return save_email_settings(values, ids)

    @app.callback(Output("default-recipient-result", "children"), Output("default-recipient-status", "children"),
                  Output("default-recipient", "value"), Output("remove-default-recipient", "disabled"),
                  Input("save-default-recipient", "n_clicks"), Input("remove-default-recipient", "n_clicks"),
                  Input("default-recipient", "n_submit"), State("default-recipient", "value"),
                  prevent_initial_call=True)
    def default_recipient(_s, _r, _enter, address):
        return recipient_action(ctx.triggered_id, address)

    @app.callback(Output("test-result", "children"), Input("send-test", "n_clicks"), State("test-to", "value"),
                  prevent_initial_call=True)
    def test_email(_n, to):
        from ...notify.email import send

        result = send(to, "[HorizonScan] Test email", "This is a test email from HorizonScan. Email notices work.")
        return test_email_message(to, result)
