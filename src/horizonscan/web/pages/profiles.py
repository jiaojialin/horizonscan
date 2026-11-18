"""Profiles: the profile list, plan approval, schedule, Run now, the profile assistant and the form."""
from __future__ import annotations

from datetime import datetime

import yaml
from dash import Input, Output, State, ctx, dcc, html, no_update

from ...config import ALL_SOURCES, missing_required_keys
from ...profiles import list_profiles, load_profile, profile_check, profile_path, save_profile, set_schedule
from ...retrieval.search_plan import decide, latest_plan, make_plan, plan_status
from ...runner import active_run, start_run
from ...scheduler import next_due
from ...schemas import Digest, Run
from ...storage import get_storage

STATUS_CLASS = {"approved": "ok", "needs approval": "warn", "changed since approval": "warn", "no plan": "muted",
                "rejected": "bad"}


def _fmt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "never"


def profile_table():
    profiles, bad = list_profiles()
    st = get_storage()
    rows = []
    for p in profiles:
        runs = [r for r in st.find(Run, profile_id=p.id) if r.mode == "full"]
        last = max(runs, key=lambda r: r.started_at) if runs else None
        ps = plan_status(p, st)
        nxt = next_due(p, st) if p.schedule_on else None
        rows.append(html.Tr([
            html.Td([html.B(p.name), html.Div(p.id, className="muted")]),
            html.Td(p.cadence.value), html.Td("on" if p.schedule_on else "off"),
            html.Td(ps, className=STATUS_CLASS.get(ps, "")),
            html.Td([_fmt(last.started_at) if last else "never",
                     html.Span(f" · {last.status}", className=f"status-{last.status}") if last else None]),
            html.Td((_fmt(nxt) if nxt else "now") if p.schedule_on and ps == "approved" else "—"),
        ]))
    table = html.Table(className="t", children=[
        html.Thead(html.Tr([html.Th(x) for x in ["Profile", "Cadence", "Schedule", "Plan", "Last run", "Next run"]])),
        html.Tbody(rows or [html.Tr(html.Td("No profiles yet. Make one below.", colSpan=6, className="muted"))])])
    errors = [html.Div(className="notice", children=f"{name}: {'; '.join(errs)}") for name, errs in bad.items()]
    return html.Div([table, *errors])


def plan_view(profile_id: str | None):
    if not profile_id:
        return html.P("Pick a profile.", className="muted")
    try:
        p = load_profile(profile_id)
    except (FileNotFoundError, ValueError) as exc:
        return html.Div(str(exc), className="bad")
    plan = latest_plan(p.id)
    ps = plan_status(p)
    head = html.P(["Plan status: ", html.B(ps, className=STATUS_CLASS.get(ps, ""))])
    if plan is None:
        return html.Div([head, html.P("Click Make plan. The Retrieval Planner proposes search terms per source; "
                                      "you approve the plan once.", className="muted")])
    rows = [html.Tr([html.Td(q.source), html.Td(", ".join(q.terms)),
                     html.Td(", ".join(f"{k}={v}" for k, v in q.qualifiers.items()) or "—")]) for q in plan.queries]
    return html.Div([
        head,
        html.P(f"Plan made {_fmt(plan.created_at)} · {plan.status}"
               + (f" · approved {_fmt(plan.approved_at)}" if plan.approved_at else ""), className="muted"),
        html.P(plan.metadata_filter.get("rationale", ""), className="muted"),
        html.Table(className="t", children=[html.Thead(html.Tr([html.Th("Source"), html.Th("Terms"), html.Th("Qualifiers")])),
                                            html.Tbody(rows)]),
        html.H3("Metadata filter"),
        html.Pre(yaml.safe_dump({k: v for k, v in plan.metadata_filter.items() if k != "rationale"}, sort_keys=False)),
        html.H3(f"Feeds ({len(plan.feeds)})"),
        html.Ul([html.Li(f) for f in plan.feeds]) if plan.feeds else html.P("RSS is not used.", className="muted"),
    ])


def _profile_options():
    profiles, _ = list_profiles()
    return [{"label": f"{p.name} ({p.id})", "value": p.id} for p in profiles]


WELCOME = ("Hi! Tell me in plain words what you want HorizonScan to watch, and I will draft a profile for you. "
           "For example: \"Track cloud-hosted personal agents like Perplexity Computer and Gemini Spark. Compare "
           "tasks and prices. Weekly. Email me@example.com\". Nothing is saved until you click Save below the draft.")


def _bubble(role: str, content):
    who = "You" if role == "user" else "Profile assistant"
    return html.Div(className=f"msg {role}", children=[html.Div(who, className="who"), html.Div(content)])


def _shown(m: dict) -> str:
    """The draft YAML is in the Draft box below, so the chat shows only the assistant's sentence."""
    text = m["content"]
    if m["role"] == "assistant" and "\n\nDraft:\n" in text:
        return text.split("\n\nDraft:\n", 1)[0] + "\n\n(Draft updated in the Draft (YAML) box below.)"
    if m["role"] == "assistant" and text.startswith("Current profile:\n"):
        return "Here is the current profile, in the Draft (YAML) box below. What would you like to change?"
    return text


def chat_view(messages: list[dict]):
    return [_bubble("assistant", WELCOME)] + [_bubble(m["role"], _shown(m)) for m in messages]


def form_fields():
    return html.Div([
        html.Div(className="row", children=[
            html.Div(className="grow", children=[html.Label("id (file name)"), dcc.Input(id="f-id", type="text")]),
            html.Div(className="grow", children=[html.Label("name"), dcc.Input(id="f-name", type="text")])]),
        html.Label("scope"), dcc.Textarea(id="f-scope", style={"height": "60px"}),
        html.Div(className="row", children=[
            html.Div(className="grow", children=[html.Label("include terms (comma-separated)"), dcc.Input(id="f-include", type="text")]),
            html.Div(className="grow", children=[html.Label("exclude terms (comma-separated)"), dcc.Input(id="f-exclude", type="text")])]),
        html.Label("sources"),
        dcc.Checklist(id="f-sources", options=[{"label": f" {s}", "value": s} for s in ALL_SOURCES], value=list(ALL_SOURCES),
                      inline=True, inputStyle={"marginLeft": "10px"}),
        html.Label("extra feed URLs (one per line)"), dcc.Textarea(id="f-feeds", style={"height": "50px"}),
        html.Div(className="row", children=[
            html.Div(className="grow", children=[html.Label("first-run window (days)"), dcc.Input(id="f-window", type="number", value=30)]),
            html.Div(className="grow", children=[html.Label("cadence"), dcc.Dropdown(id="f-cadence", options=["daily", "weekly"],
                                                                                     value="weekly", clearable=False)]),
            html.Div(className="grow", children=[html.Label("notify (email)"), dcc.Input(id="f-notify", type="email")])]),
        html.Button("Use form as draft", id="form-to-draft", className="btn", style={"marginTop": "10px"}),
    ])


def layout(_search: str = ""):
    return html.Div([
        dcc.Store(id="chat-store", data={"messages": [], "calls": 0, "draft": ""}),
        html.H1("Profiles"),
        html.P("A profile says what to watch. A new or changed profile needs its search plan approved before it runs.",
               className="lede"),
        html.Div(className="card", children=[
            html.H2("How it works", style={"marginTop": 0}),
            html.Div(id="workflow", children=workflow_view(None)),
        ]),
        html.Div(className="card", children=[html.Div(id="profile-table", children=profile_table())]),
        html.Div(className="card", id="plan-card", children=[
            html.H2("Plan, schedule and runs", style={"marginTop": 0}),
            html.Div(className="row", children=[
                dcc.Dropdown(id="pick-profile", options=_profile_options(), placeholder="Pick a profile",
                             className="grow"),
                html.Button("Make plan", id="make-plan", className="btn"),
                html.Button("Approve", id="approve-plan", className="btn primary"),
                html.Button("Reject", id="reject-plan", className="btn danger"),
                html.Button("Schedule on/off", id="toggle-schedule", className="btn"),
                html.Button("Run now", id="run-now", className="btn primary"),
                html.Button("Edit", id="edit-profile", className="btn")]),
            dcc.Loading(html.Div(id="action-result", className="muted", style={"marginTop": "8px"})),
            html.Div(id="plan-view", style={"marginTop": "10px"}),
        ]),
        html.Div(className="card", id="make-card", children=[
            html.H2("Make or change a profile", style={"marginTop": 0}),
            dcc.Tabs(id="make-tabs", value="chat", children=[
                dcc.Tab(label="Profile assistant", value="chat", children=[
                    html.P("Chat with the assistant to draft a profile, or to change one (pick it above and "
                           "click Edit). It drafts the YAML below; you save it.", className="muted",
                           style={"margin": "10px 0 6px"}),
                    html.Div(id="chat-log", className="chat", children=chat_view([])),
                    html.Div(className="chat-compose", children=[
                        dcc.Textarea(id="chat-input", className="grow",
                                     placeholder="Type your message to the assistant, e.g. \"Track open-weight "
                                                 "coding models. Weekly.\" or \"drop YouTube\""),
                        html.Div(className="chat-buttons", children=[
                            html.Button("Send", id="chat-send", className="btn primary"),
                            html.Button("New chat", id="chat-reset", className="btn")])]),
                    html.Div(id="chat-notes", className="chat-status"),
                ]),
                dcc.Tab(label="Form", value="form", children=[form_fields()]),
            ]),
            html.H3("Draft (YAML)"),
            dcc.Textarea(id="draft-yaml", style={"height": "260px"}),
            html.Div(id="draft-check", style={"margin": "6px 0"}),
            html.Div(className="row", children=[
                dcc.Checklist(id="overwrite", options=[{"label": " overwrite the existing file", "value": "yes"}], value=[]),
                html.Button("Check", id="check-draft", className="btn"),
                html.Button("Save", id="save-draft", className="btn primary")]),
            html.Div(id="save-draft-result", style={"marginTop": "6px"}),
        ]),
    ])


STEPS = [
    ("Make a profile", "Chat with the assistant or fill in the form, then Save.", "#make-card"),
    ("Make a plan", "Pick the profile and click Make plan: the planner proposes search terms per source.", "#plan-card"),
    ("Approve the plan", "Review the terms and feeds, then click Approve. A changed profile needs a new plan.",
     "#plan-card"),
    ("Schedule or run", "Turn the schedule on for daily or weekly runs, or click Run now for one run.", "#plan-card"),
    ("Read the digest", "Each run makes a digest on the Digests page (and an email, if set up).", "/digests"),
]


def workflow_state(profile_id: str | None) -> tuple[list[str], list[str]]:
    """Per step: done, current, todo or blocked, plus a short status line for the selected profile."""
    profiles, _ = list_profiles()
    if not profiles:
        return ["current", "todo", "todo", "todo", "todo"], ["No profiles yet", "", "", "", ""]
    if not profile_id or profile_id not in {p.id for p in profiles}:
        return (["done", "current", "todo", "todo", "todo"],
                [f"{len(profiles)} saved", "Pick a profile above to continue", "", "", ""])
    p = load_profile(profile_id)
    st = get_storage()
    ps = plan_status(p, st)
    runs = [r for r in st.find(Run, profile_id=p.id) if r.mode == "full"]
    digests = st.find(Digest, profile_id=p.id)
    states, notes = ["done"], [f"{p.name}"]
    if ps in ("no plan", "changed since approval"):
        states += ["current", "todo", "todo"]
        notes += ["Profile changed since the last plan: make a new one" if ps == "changed since approval"
                  else "No plan yet", "", ""]
    elif ps in ("needs approval", "rejected"):
        states += ["done", "blocked" if ps == "rejected" else "current", "todo"]
        notes += ["Plan made", "Rejected: change the profile or make a new plan" if ps == "rejected"
                  else "Waiting for your approval", ""]
    else:  # approved
        states += ["done", "done"]
        notes += ["Plan made", "Approved"]
        busy = active_run(p.id, st)
        if busy:
            states.append("current")
            notes.append(f"Run {busy.status}")
        elif p.schedule_on or runs:
            states.append("done")
            nxt = next_due(p, st) if p.schedule_on else None
            notes.append(f"Schedule on, next {_fmt(nxt) if nxt else 'now'}" if p.schedule_on
                         else f"{len(runs)} run(s), schedule off")
        else:
            states.append("current")
            notes.append("Turn the schedule on or click Run now")
    if digests:
        states.append("done")
        notes.append(f"{len(digests)} digest(s)")
    else:
        states.append("current" if states[3] == "done" and runs else "todo")
        notes.append("Waiting for the first run" if states[3] != "todo" else "")
    return states, notes


def workflow_view(profile_id: str | None = None):
    """The profile workflow as a row of numbered steps joined by arrows, with each step's state."""
    states, notes = workflow_state(profile_id)
    mark = {"done": "✓", "current": "", "todo": "", "blocked": "!"}
    items = []
    for i, ((title, how, href), state, note) in enumerate(zip(STEPS, states, notes), start=1):
        if i > 1:
            items.append(html.Div("→", className="wf-arrow", **{"aria-hidden": "true"}))
        link = dcc.Link if href.startswith("/") else html.A
        items.append(link(href=href, className=f"wf-step {state}", children=[
            html.Div(className="wf-head", children=[html.Span(mark[state] or str(i), className="wf-num"),
                                                   html.Span(title, className="wf-title")]),
            html.Div(how, className="wf-how"),
            html.Div(note, className="wf-note") if note else None,
        ]))
    return html.Div(className="wf", role="list", children=items)


def _check_view(text: str):
    if not text or not text.strip():
        return ""
    res = profile_check(text)
    if res.ok:
        return html.Span(f"Profile check passed: {res.profile.id}", className="ok")
    return html.Div([html.Span("Profile check failed. This draft cannot be saved:", className="bad"),
                     html.Ul([html.Li(e) for e in res.errors])])


def chat_status(state, sent: bool):
    """One clear line under the chat after each Send: what happened and what to do next."""
    if not sent:  # nothing reached the assistant (missing key, reply limit, budget)
        note = " ".join(state.notes)
        extra = [" ", dcc.Link("Open Setup", href="/")] if "ANTHROPIC_API_KEY" in note else []
        return html.Div(className="notice", children=[html.B("Not sent. "), note, *extra,
                                                      " Your message is still in the box."])
    last = state.messages[-1]["content"] if state.messages else ""
    notes = [html.Div(n, className="muted") for n in state.notes]
    if last.startswith("(The assistant could not reply"):
        return html.Div([html.Span("The assistant could not reply. ", className="bad"),
                         "Try Send again, or use the Form tab.", *notes])
    if state.check is not None and state.draft_yaml and "\n\nDraft:\n" in last:
        if state.check.ok:
            pid = state.check.profile.id
            return html.Div([html.Span(f"Draft ready: {pid}. ", className="ok"),
                             "It passed profile check but is not saved yet. Review the YAML below, then click ",
                             html.B("Save"), ". Or ask for a change here.", *notes])
        return html.Div([html.Span("Draft made, but it fails profile check, so it cannot be saved yet. ",
                                   className="warn"), "See the errors below the YAML; ask for a fix or edit it.",
                         *notes])
    return html.Div([html.Span("The assistant has a question. ", className="warn"),
                     "Answer it in the box above and click Send.", *notes])


def chat_turn(trigger, text, data):
    """The Send / New chat callback body: (store, chat log, status, draft YAML, input value, Send disabled)."""
    from ... import profile_assistant as pa

    if trigger == "chat-reset":
        return {"messages": [], "calls": 0, "draft": ""}, chat_view([]), "", no_update, "", False
    if not text or not text.strip():
        return (no_update, chat_view(data["messages"]), html.Span("Type a message first.", className="warn"),
                no_update, no_update, False)
    state = pa.ChatState(messages=list(data["messages"]), calls=data["calls"], draft_yaml=data["draft"])
    before = len(state.messages)
    state = pa.reply(state, text.strip())
    sent = len(state.messages) > before and state.messages[-1]["role"] == "assistant"
    if not sent:  # keep the chat as it was and the text in the box, so Send can simply be pressed again
        return no_update, chat_view(data["messages"]), chat_status(state, False), no_update, no_update, False
    new = {"messages": state.messages, "calls": state.calls, "draft": state.draft_yaml}
    return (new, chat_view(state.messages), chat_status(state, True),
            state.draft_yaml or no_update, "", False)


def register(app):
    @app.callback(Output("action-result", "children"), Output("plan-view", "children"),
                  Output("profile-table", "children"), Output("workflow", "children"),
                  Input("pick-profile", "value"), Input("make-plan", "n_clicks"), Input("approve-plan", "n_clicks"),
                  Input("reject-plan", "n_clicks"), Input("toggle-schedule", "n_clicks"), Input("run-now", "n_clicks"),
                  prevent_initial_call=True)
    def actions(pid, *_):
        trig = ctx.triggered_id
        if not pid:
            return "Pick a profile first.", plan_view(None), profile_table(), workflow_view(None)
        msg = ""
        try:
            p = load_profile(pid)
            if trig == "make-plan":
                plan = make_plan(p)
                msg = f"Plan made with {len(plan.queries)} source queries. Review it below, then Approve."
            elif trig in ("approve-plan", "reject-plan"):
                plan = latest_plan(pid)
                if plan is None or plan.fingerprint != p.fingerprint:
                    msg = "Make a plan for the current version of this profile first."
                else:
                    decide(plan.plan_id, trig == "approve-plan")
                    msg = "Plan approved. Scheduled runs can now start." if trig == "approve-plan" else "Plan rejected."
            elif trig == "toggle-schedule":
                p = set_schedule(pid, not p.schedule_on)
                msg = f"Schedule turned {'on' if p.schedule_on else 'off'}."
            elif trig == "run-now":
                if missing_required_keys():
                    msg = f"Set these keys on the Setup page first: {', '.join(missing_required_keys())}."
                elif plan_status(p) != "approved":
                    msg = "Approve the search plan first."
                else:
                    busy = active_run(pid)
                    start_run(pid)
                    msg = html.Span(["Run started. ", dcc.Link("Watch it on the Runs page", href="/runs"),
                                     " (it waits for the current run to finish)." if busy else "."])
        except (FileNotFoundError, ValueError) as exc:
            msg = html.Span(str(exc), className="bad")
        return msg, plan_view(pid), profile_table(), workflow_view(pid)

    # Show the user's message and a "Thinking" line at once, in the browser; the reply replaces them.
    app.clientside_callback(
        """
        function(n, text, data) {
            const nu = window.dash_clientside.no_update;
            if (!n || !text || !text.trim()) { return [nu, nu]; }
            const div = (cls, children) => ({type: 'Div', namespace: 'dash_html_components',
                props: {className: cls, children: children}});
            // Keep what is already shown and add the new message plus a Thinking line.
            const log = Array.from(document.querySelectorAll('#chat-log > .msg')).map(el => div(el.className,
                [div('who', el.querySelector('.who').innerText), div('', el.lastChild.innerText)]));
            log.push(div('msg user', [div('who', 'You'), div('', text.trim())]));
            log.push(div('msg assistant thinking', [div('who', 'Profile assistant'),
                div('', 'Thinking… (usually 10 to 30 seconds)')]));
            return [log, true];
        }
        """,
        Output("chat-log", "children", allow_duplicate=True), Output("chat-send", "disabled", allow_duplicate=True),
        Input("chat-send", "n_clicks"), State("chat-input", "value"), State("chat-store", "data"),
        prevent_initial_call=True)

    # Keep the newest message in view.
    app.clientside_callback(
        """
        function(children) {
            setTimeout(() => { const el = document.getElementById('chat-log'); if (el) el.scrollTop = el.scrollHeight; }, 50);
            return window.dash_clientside.no_update;
        }
        """,
        Output("chat-log", "className"), Input("chat-log", "children"), prevent_initial_call=True)

    @app.callback(Output("chat-store", "data"), Output("chat-log", "children"), Output("chat-notes", "children"),
                  Output("draft-yaml", "value", allow_duplicate=True), Output("chat-input", "value"),
                  Output("chat-send", "disabled"),
                  Input("chat-send", "n_clicks"), Input("chat-reset", "n_clicks"),
                  State("chat-input", "value"), State("chat-store", "data"), prevent_initial_call=True)
    def chat(_s, _r, text, data):
        return chat_turn(ctx.triggered_id, text, data)

    @app.callback(Output("draft-yaml", "value", allow_duplicate=True), Output("chat-store", "data", allow_duplicate=True),
                  Output("chat-log", "children", allow_duplicate=True), Output("make-tabs", "value"),
                  Input("edit-profile", "n_clicks"), State("pick-profile", "value"), prevent_initial_call=True)
    def edit(_n, pid):
        from ... import profile_assistant as pa

        if not pid:
            return no_update, no_update, no_update, no_update
        state = pa.start_from(load_profile(pid))
        return state.draft_yaml, {"messages": state.messages, "calls": 0, "draft": state.draft_yaml}, \
            chat_view(state.messages), "chat"

    @app.callback(Output("draft-yaml", "value", allow_duplicate=True), Input("form-to-draft", "n_clicks"),
                  State("f-id", "value"), State("f-name", "value"), State("f-scope", "value"),
                  State("f-include", "value"), State("f-exclude", "value"), State("f-sources", "value"),
                  State("f-feeds", "value"), State("f-window", "value"), State("f-cadence", "value"),
                  State("f-notify", "value"), prevent_initial_call=True)
    def form_draft(_n, pid, name, scope, inc, exc, sources, feeds, window, cadence, notify):
        split = lambda s: [x.strip() for x in (s or "").split(",") if x.strip()]  # noqa: E731
        data = {"id": (pid or "").strip(), "name": (name or "").strip(), "scope": (scope or "").strip(),
                "include": split(inc), "exclude": split(exc), "sources": sources or [],
                "feeds": [f.strip() for f in (feeds or "").splitlines() if f.strip()],
                "window_days": window, "cadence": cadence, "notify": (notify or "").strip() or None,
                "schedule_on": True}
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)

    @app.callback(Output("draft-check", "children"), Input("check-draft", "n_clicks"), Input("draft-yaml", "value"),
                  prevent_initial_call=True)
    def check(_n, text):
        return _check_view(text)

    @app.callback(Output("save-draft-result", "children"), Output("profile-table", "children", allow_duplicate=True),
                  Output("pick-profile", "options"), Output("pick-profile", "value"),
                  Input("save-draft", "n_clicks"), State("draft-yaml", "value"), State("overwrite", "value"),
                  prevent_initial_call=True)
    def save(_n, text, overwrite):
        res = profile_check(text or "")
        if not res.ok:
            return html.Span("Not saved: the draft fails profile check.", className="bad"), no_update, no_update, \
                no_update
        path = profile_path(res.profile.id)
        if path.exists() and "yes" not in (overwrite or []):
            return html.Span(f"{path.name} already exists. Tick 'overwrite the existing file' to replace it.",
                             className="warn"), no_update, no_update, no_update
        save_profile(res.profile, overwrite=True)
        return html.Span([f"Saved {path.name}. Next: step 2, ", html.A("Make a plan", href="#plan-card"),
                          " (it is now picked above)."], className="ok"), \
            profile_table(), _profile_options(), res.profile.id

