"""First-run setup: shown instead of every page until the two required keys are set.

Runs cannot work without ANTHROPIC_API_KEY (every LLM role) and GEMINI_API_KEY (embeddings), so the app asks for
them first, one at a time. Each key is checked with a free call that lists models before it is saved: a key the
provider rejects is not saved; if the check cannot reach the provider (offline, a proxy), the key is saved with a
note. When both are set the normal app opens, and this page is not shown again unless a key is removed.
"Just review the evaluation" opens the Evaluation and Tools pages without keys (see REVIEW_PAGES in web/app.py).
"""
from __future__ import annotations

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...config import key_status, missing_required_keys, save_secrets, store_label

STEPS = [
    {"name": "ANTHROPIC_API_KEY", "title": "Anthropic API key", "what": "Claude runs every agent: the planner, the "
     "Thought Generator, the Critic and the topic assistant.", "where": "https://console.anthropic.com/settings/keys",
     "where_label": "console.anthropic.com → API keys", "hint": "starts with sk-ant-"},
    {"name": "GEMINI_API_KEY", "title": "Gemini API key", "what": "Gemini embeds what HorizonScan reads, so it can find "
     "and group related items.", "where": "https://aistudio.google.com/apikey",
     "where_label": "aistudio.google.com → Get API key", "hint": "starts with AIza"},
]
CHECK_TIMEOUT = 15.0  # seconds
REVIEW_NOTE = ("Review only: no API keys are set. Replay reruns the recorded evaluation with no keys, no network and "
               "no cost, and the labels and results can be read and checked. Running anything new needs the keys.")


def needed() -> bool:
    return bool(missing_required_keys())


def verify_key(name: str, value: str) -> tuple[bool | None, str]:
    """(True, "") if the provider accepts the key, (False, why) if it rejects it, (None, why) if it could not check."""
    try:
        if name == "ANTHROPIC_API_KEY":
            import anthropic

            try:
                anthropic.Anthropic(api_key=value, timeout=CHECK_TIMEOUT, max_retries=0).models.list(limit=1)
            except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
                return False, "Anthropic did not accept this key. Check that it was copied whole and is still active."
            except anthropic.APIConnectionError:
                return None, "Could not reach Anthropic to check the key"
            return True, ""
        if name == "GEMINI_API_KEY":
            from google import genai
            from google.genai import errors, types

            client = genai.Client(api_key=value, http_options=types.HttpOptions(timeout=int(CHECK_TIMEOUT * 1000)))
            try:
                next(iter(client.models.list(config={"page_size": 1})), None)
            except errors.ClientError as exc:
                if exc.code in (400, 401, 403):
                    return False, "Google did not accept this key. Check that it was copied whole and is still active."
                return None, f"Google answered {exc.code} while checking the key"
            return True, ""
    except Exception as exc:  # noqa: BLE001 - offline, proxy, timeout: save it anyway and say so
        return None, f"Could not check the key ({type(exc).__name__})"
    return None, ""


def _status() -> dict[str, str]:
    return {k["name"]: k["status"] for k in key_status()}


def _step(i: int, step: dict, status: dict[str, str], current: str | None):
    done = status.get(step["name"], "missing").startswith("set")
    is_current = step["name"] == current
    head = html.Div(className="wz-head", children=[
        html.Span("✓" if done else str(i + 1), className="wz-num"),
        html.Div([html.Div(step["title"], className="wz-title"),
                  html.Div(status[step["name"]].replace("set", "Saved", 1) if done else step["what"],
                           className="wz-sub")])])
    body = []
    if is_current:
        body = [html.Div(className="wz-body", children=[
            html.P(["Get one at ", html.A(step["where_label"], href=step["where"], target="_blank", rel="noopener"),
                    f" ({step['hint']}). It is kept in {store_label()}, never in the project folder."],
                   className="muted"),
            html.Div(className="row", children=[
                dcc.Input(id={"type": "wz-key", "name": step["name"]}, type="password", className="grow",
                          placeholder=f"Paste your {step['title']}", autoComplete="off", debounce=False),
                html.Button("Check and save", id={"type": "wz-save", "name": step["name"]}, className="btn primary")]),
            dcc.Loading(html.Div(id={"type": "wz-msg", "name": step["name"]}, className="wz-msg"), type="dot")])]
    cls = "wz-step" + (" done" if done else "") + (" current" if is_current else "")
    return html.Div(className=cls, children=[head, *body])


def wizard(note=None):
    status = _status()
    missing = [s["name"] for s in STEPS if not status.get(s["name"], "missing").startswith("set")]
    current = missing[0] if missing else None
    steps = [_step(i, s, status, current) for i, s in enumerate(STEPS)]
    if note is not None:
        steps.insert(0, html.Div(className="notice", children=note))
    if current is None:
        steps.append(html.Div(className="wz-done", children=[
            html.P("You're all set. Next, make your first topic: tell HorizonScan what to watch.", className="muted"),
            html.Button("Continue to Profiles", id="wz-continue", className="btn primary")]))
    return steps


def layout(_search: str = ""):
    return html.Div(className="wz", children=[
        html.H1("Welcome to HorizonScan"),
        html.P("HorizonScan needs two API keys before it can run. It takes about two minutes; you can add optional "
               "keys and email later in Settings.", className="lede"),
        html.Div(id="wz-steps", className="wz-steps", children=wizard()),
        html.Div(className="wz-review", children=[
            html.P("Only here to review the evaluation? Replay and the results need no keys.", className="muted"),
            dcc.Link("Just review the evaluation", href="/evaluation", id="wz-review", className="btn")]),
    ])


def save_clicked(trigger, clicks, values, ids):
    """(steps, per-step messages) after a Check and save press."""
    names = [i["name"] for i in ids]
    keep = [no_update] * len(names)
    if not isinstance(trigger, dict) or trigger.get("name") not in names:
        return no_update, keep
    idx = names.index(trigger["name"])
    if not clicks[idx]:
        return no_update, keep
    value = (values[idx] or "").strip()
    msgs = list(keep)
    if not value:
        msgs[idx] = html.Span("Paste the key first.", className="warn")
        return no_update, msgs
    ok, why = verify_key(names[idx], value)
    if ok is False:
        msgs[idx] = html.Span(why, className="bad")
        return no_update, msgs
    try:
        save_secrets({names[idx]: value})
    except ValueError as exc:
        msgs[idx] = html.Span(f"Not saved: {exc}", className="bad")
        return no_update, msgs
    if ok is None:  # saved, but not checked: say so above the next step
        return wizard(note=f"{STEPS[idx]['title']} saved. {why}; if runs fail with an authentication error, "
                           "replace it in Settings."), keep
    return wizard(), keep


def register(app):
    @app.callback(Output("wz-steps", "children"), Output({"type": "wz-msg", "name": ALL}, "children"),
                  Input({"type": "wz-save", "name": ALL}, "n_clicks"), Input({"type": "wz-key", "name": ALL}, "n_submit"),
                  State({"type": "wz-key", "name": ALL}, "value"), State({"type": "wz-key", "name": ALL}, "id"),
                  prevent_initial_call=True)
    def save(clicks, submits, values, ids):
        presses = [(c or 0) + (s or 0) for c, s in zip(clicks, submits)]
        return save_clicked(ctx.triggered_id, presses, values, ids)

    @app.callback(Output("url", "pathname"), Input("wz-continue", "n_clicks"),
                  prevent_initial_call=True)
    def go(n):
        return "/profiles" if n and not needed() else no_update
