"""Profiles: one profile at a time through four steps (profile, plan, schedule or run, summary).

The How it works strip shows where the picked profile is; clicking a step opens only that step's panel.
"""
from __future__ import annotations

from datetime import datetime

import yaml
from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...config import ALL_SOURCES, get_config, get_secret, missing_required_keys
from ...profiles import (list_profiles, load_profile, profile_check, profile_path, save_profile, set_schedule,
                         to_yaml)
from ...retrieval.search_plan import (ALLOWED_QUALIFIERS, apply_edits, decide, edit_plan, format_qualifiers,
                                      latest_plan, make_plan, parse_qualifiers, plan_status, split_list)
from ...runner import active_run, start_run
from ...scheduler import next_due
from ...schemas import MAX_CADENCE_DAYS, Digest, Run
from ...storage import get_storage
from ...notify.recipient import check_address, get_default_recipient

STATUS_CLASS = {"approved": "ok", "needs approval": "warn", "changed since approval": "warn", "no plan": "muted",
                "rejected": "bad"}


ORIGIN = {
    "planner": ("Proposed by the Retrieval Planner (AI).", "muted"),
    "default": ("Rule-based default plan: the AI planner was not available (is ANTHROPIC_API_KEY set on the Settings "
                "page?). It uses the topic's include terms everywhere; edit it, or click Replace with a new AI plan later.",
                "warn"),
    "edited": ("Edited by you.", "ok"),
}


CADENCE_OPTIONS = [{"label": "Daily", "value": "daily"}, {"label": "Weekly", "value": "weekly"},
                   {"label": "Custom", "value": "custom"}]
DEFAULT_CUSTOM_DAYS = 3  # what the every-N-days box shows before a custom cadence is saved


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
        rows.append(html.Tr(id={"type": "profile-row", "id": p.id}, n_clicks=0, className="pick-row",
                            title=f"Open {p.name}: its plan, schedule, runs and summary", children=[
            html.Td([html.B(p.name), html.Div(p.id, className="muted")]),
            html.Td(p.cadence_label), html.Td("on" if p.schedule_on else "off"),
            html.Td(ps, className=STATUS_CLASS.get(ps, "")),
            html.Td([_fmt(last.started_at) if last else "never",
                     html.Span(f" · {last.status}", className=f"status-{last.status}") if last else None]),
            html.Td((_fmt(nxt) if nxt else "now") if p.schedule_on and ps == "approved" else "—"),
            html.Td(html.Span("Open ›", className="row-open"), className="row-open-cell"),
        ]))
    table = html.Table(className="t", children=[
        html.Thead(html.Tr([html.Th(x) for x in ["Topic", "Cadence", "Schedule", "Plan", "Last run", "Next run", ""]])),
        html.Tbody(rows or [html.Tr(html.Td("No topics yet. Add one below.", colSpan=7, className="muted"))])])
    errors = [html.Div(className="notice", children=f"{name}: {'; '.join(errs)}") for name, errs in bad.items()]
    return html.Div([table, *errors])


TOPIC_FLOW = [
    ("Describe the topic", "Chat with the topic assistant, or fill in the form: what to watch, terms to include or "
                           "leave out, which sources, how often. You check and save it."),
    ("Make a plan", "The Retrieval Planner (AI) turns the topic into search terms and filters for each source."),
    ("Review and approve", "Edit any term, try a dry run to see what each source would return, then approve the plan. "
                           "Nothing runs without an approved plan."),
    ("Schedule or run", "Daily, weekly or every N days, or Run now. The first run looks back 30 days; later runs pick "
                        "up where the last one ended."),
    ("Read the summary", "Each run groups what it found into themes and writes a summary that cites its sources. "
                         "Rate items, and later runs rank them accordingly."),
]


def add_topic_doc():
    """What a topic is and how it works, with the button that starts the step-by-step flow."""
    return [
        html.Div(className="row", children=[
            html.H2("How to ask HorizonScan to follow a topic", className="grow", style={"margin": 0}),
            html.Button("Add a topic", id="new-profile", className="btn primary")]),
        html.Div(id="add-topic-doc", style={"marginTop": "10px"}, children=[
        html.P("A topic tells HorizonScan what to watch for you, such as \"open-weight coding models\" or \"agent "
               "memory research\". On a schedule, it searches papers, code, models, news and discussions for anything "
               "new on that topic, groups what it finds into themes, and writes you a summary with citations.",
               className="muted"),
        html.Ol(className="topic-flow", children=[
            html.Li(className="topic-flow-step", children=[html.Span(str(i), className="topic-flow-num"),
                                                          html.Div(title, className="topic-flow-title"),
                                                          html.Div(text, className="topic-flow-text")])
            for i, (title, text) in enumerate(TOPIC_FLOW, 1)]),
        html.P("Changing a topic or its plan later makes a new version of its search: you approve it again, and its "
               "next run looks back the full 30 days once with the new search, skipping what earlier runs already "
               "found.", className="muted", style={"marginBottom": 0}),
        ]),
    ]


WELCOME = ("Hi! Tell me in plain words what you want HorizonScan to watch, and I will draft a topic for you. "
           "For example: \"Track cloud-hosted personal agents like Perplexity Computer and Gemini Spark. Compare "
           "tasks and prices. Weekly. Email me@example.com\". Nothing is saved until you click Save below the draft.")


def _bubble(role: str, content):
    who = "You" if role == "user" else "Topic assistant"
    return html.Div(className=f"msg {role}", children=[html.Div(who, className="who"), html.Div(content)])


def _shown(m: dict) -> str:
    """The draft YAML is in the Draft box below, so the chat shows only the assistant's sentence."""
    text = m["content"]
    if m["role"] == "assistant" and "\n\nDraft:\n" in text:
        return text.split("\n\nDraft:\n", 1)[0] + "\n\n(Draft updated in the Draft (YAML) box below.)"
    if m["role"] == "assistant" and text.startswith("Current profile:\n"):
        return "Here is the current topic, in the Draft (YAML) box below. What would you like to change?"
    return text


def chat_view(messages: list[dict]):
    return [_bubble("assistant", WELCOME)] + [_bubble(m["role"], _shown(m)) for m in messages]


def notify_pick_children(default: str | None, choice: str | None = None, other: str = ""):
    """The 'Send summaries to' controls for the default address as it is now in Settings.

    Redrawn whenever a topic opens in the chat (and when Send finds the default gone), so a default saved or
    removed in Settings after this page opened never leaves a hidden or stale choice.
    """
    if choice is None or (choice == "default" and not default):
        choice = "default" if default else "other"
    options = ([{"label": f" The default, {default}", "value": "default"}] if default else []) + \
              [{"label": " Another address" if default else " This address", "value": "other"}]
    hint = (["Change or remove the default in ", dcc.Link("Settings", href="/settings"), "."] if default else
            ["Leave it empty and the assistant asks. Set a default address in ",
             dcc.Link("Settings", href="/settings"), " so you need not type it every time."])
    return [
        html.Label("Send summaries to"),
        html.Div(className="row", children=[
            dcc.RadioItems(id="notify-choice", options=options, value=choice,
                           inline=True, inputStyle={"marginRight": "4px"}, labelStyle={"marginRight": "14px"},
                           style={} if default else {"display": "none"}),
            dcc.Input(id="notify-other", type="email", placeholder="you@example.com", className="grow",
                      debounce=True, value=other, disabled=choice == "default")]),
        html.Div(hint, className="muted")]


def notify_choice_view(default: str | None):
    """'Send summaries to' above the chat: the default address from Settings, or another one."""
    return html.Div(id="notify-pick", className="notify-pick", children=notify_pick_children(default))


def chosen_notify(choice: str | None, other: str | None) -> tuple[str | None, str | None]:
    """(address, problem) for the 'Send summaries to' pick. No address means the assistant asks for one."""
    if choice == "default":
        default = get_default_recipient()
        if default:
            return default, None
        return None, "The default address was removed in Settings. Type an address, or leave it empty to be asked."
    if not (other or "").strip():
        return None, None
    try:
        return check_address(other), None
    except ValueError as exc:
        return None, f"Send summaries to: {exc}. Fix it, or leave it empty to be asked."


def notify_pick_for(notify: str | None) -> tuple[str, str]:
    """(choice, other address) that show an existing topic's own notify address in the pick."""
    default = get_default_recipient()
    if default and notify == default:
        return "default", ""
    return "other", notify or ""


def with_notify(text: str | None, address: str | None):
    """The draft YAML with its notify line set to the picked address; no_update when nothing changes."""
    import re

    if not address or not (text or "").strip():
        return no_update
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return no_update
    if not isinstance(data, dict) or data.get("notify") == address:
        return no_update
    line = yaml.safe_dump({"notify": address}, allow_unicode=True, width=1000).strip()  # quoted when needed
    # The top-level notify key and any indented lines that continue its value.
    pattern = re.compile(r"^notify:.*(?:\n[ \t]+.*)*$", flags=re.M)
    if pattern.search(text):
        return pattern.sub(lambda _m: line, text, count=1)  # a function, so the address is never a regex
    return text.rstrip("\n") + "\n" + line + "\n"


def stale_pick(choice: str | None, other: str | None):
    """After Send: redraw the pick when its default was removed in Settings, so the address box opens."""
    if choice == "default" and not get_default_recipient():
        return notify_pick_children(None, "other", other or "")
    return no_update


def notify_draft_update(choice, other, text):
    """Changing 'Send summaries to': (draft YAML with the new notify line, note under the chat).

    A malformed address is said at once, so it is not mistaken for saved; the draft keeps its address.
    """
    address, problem = chosen_notify(choice, other)
    if problem:
        return no_update, html.Span(problem, className="warn")
    new = with_notify(text, address)
    if new is no_update:
        return no_update, no_update
    return new, html.Span(f"Draft updated: summaries go to {address}. Not saved yet.", className="ok")


def form_fields(default_notify: str | None = None):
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
            html.Div(className="grow", children=[html.Label("first run looks back (days)"), dcc.Input(id="f-window", type="number", value=30)]),
            html.Div(className="grow", children=[html.Label("cadence"), dcc.Dropdown(
                id="f-cadence", options=CADENCE_OPTIONS, value="weekly", clearable=False)]),
            html.Div(className="grow", children=[html.Label("custom: every N days"), dcc.Input(
                id="f-cadence-days", type="number", min=1, max=MAX_CADENCE_DAYS, step=1, placeholder="e.g. 3")]),
            html.Div(className="grow", children=[html.Label("notify (email)"), dcc.Input(id="f-notify", type="email",
                                                                              value=default_notify)])]),
        html.Button("Use form as draft", id="form-to-draft", className="btn", style={"marginTop": "10px"}),
    ])



# ---------------------------------------------------------------- step 2: the plan, editable


def plan_editor(p, plan, ps: str):
    """The plan as an editable table: terms and qualifiers per source, and the feed list."""
    if plan is None or ps in ("no plan", "changed since approval"):
        why = ("The topic changed after its plan was made, so it needs a new plan."
               if ps == "changed since approval" else "This topic has no plan yet.")
        return html.Div([html.P(why), html.P("Click Make a plan: the Retrieval Planner (AI) turns the topic into "
                                             "search terms for each source. You can edit them before approving.",
                                             className="muted")])
    origin, cls = ORIGIN.get(plan.origin, ORIGIN["planner"])
    status = {"approved": html.Span("Approved", className="ok"),
              "needs approval": html.Span("Waiting for your approval", className="warn"),
              "rejected": html.Span("Rejected: make a new plan", className="bad")}.get(ps, html.Span(ps))
    rows = []
    for q in plan.queries:
        allowed = ALLOWED_QUALIFIERS.get(q.source, [])
        rows.append(html.Tr(id=f"plan-row-{q.source}", children=[
            html.Td(html.B(q.source)),
            html.Td(dcc.Textarea(id={"type": "plan-terms", "source": q.source}, value=", ".join(q.terms),
                                 className="plan-terms")),
            html.Td([dcc.Input(id={"type": "plan-quals", "source": q.source}, value=format_qualifiers(q.qualifiers),
                               disabled=not allowed, placeholder="key=value; key=value" if allowed else "none",
                               className="plan-quals"),
                     html.Div("allowed: " + ", ".join(allowed) if allowed else "this source takes no qualifiers",
                              className="hint")]),
        ]))
    feeds = []
    if "rss" in p.sources:
        arxiv_note = ("The arXiv category feeds are left out because the arxiv source already searches arXiv "
                      "over the whole window; add them here (e.g. https://rss.arxiv.org/rss/cs.AI) if you want "
                      "them anyway." if "arxiv" in p.sources and not any("rss.arxiv.org" in f for f in plan.feeds)
                      else None)
        feeds = [html.H3("Feeds (one URL per line)"),
                 html.P(arxiv_note, className="hint") if arxiv_note else None,
                 dcc.Textarea(id={"type": "plan-feeds", "i": 0}, value="\n".join(plan.feeds),
                              style={"height": "110px"})]
    note = plan.metadata_filter.get("rationale", "")
    return html.Div([
        html.P(["Plan status: ", html.B(status), " · made ", _fmt(plan.created_at),
                f" · edited {_fmt(plan.edited_at)}" if plan.edited_at else "",
                f" · approved {_fmt(plan.approved_at)}" if plan.approved_at else "",
                f" · version {plan.version}" if plan.version and plan.status == "approved" else ""]),
        html.P(origin, className=cls),
        html.P(["Planner's note: ", note], className="muted") if note and plan.origin != "edited" else None,
        html.P("To change this plan, edit it here: any search terms (comma-separated) or qualifiers, then click "
               "Approve plan. Replace with a new AI plan starts over instead. Your edits are "
               "checked with the same rules as the AI's plan. The time window and exclude terms come from the "
               f"topic ({p.first_run_window_days} days back on a first run; exclude: "
               f"{', '.join(p.exclude) or 'none'}).", className="muted"),
        html.Table(className="t plan-table", children=[
            html.Thead(html.Tr([html.Th("Source"), html.Th("Search terms"), html.Th("Qualifiers")])),
            html.Tbody(rows)]),
        *feeds,
    ])


def plan_view(profile_id: str | None):
    if not profile_id:
        return html.P("Pick a topic first.", className="muted")
    p = load_profile(profile_id)
    return plan_editor(p, latest_plan(p.id), plan_status(p))


def collect_edits(terms_ids, terms_vals, quals_ids, quals_vals, feeds_vals):
    """The plan table's boxes as edit_plan arguments."""
    quals = {i["source"]: v for i, v in zip(quals_ids, quals_vals)}
    queries = {i["source"]: {"terms": split_list(v), "qualifiers": parse_qualifiers(quals.get(i["source"]))}
               for i, v in zip(terms_ids, terms_vals)}
    feeds = split_list(feeds_vals[0]) if feeds_vals else None
    return queries, feeds


def _unchanged(plan, queries, feeds) -> bool:
    current = {q.source: {"terms": q.terms, "qualifiers": q.qualifiers} for q in plan.queries}
    same_q = all(current.get(s) == e for s, e in queries.items())
    return same_q and (feeds is None or feeds == plan.feeds)


def approve_with_edits(pid: str, queries, feeds):
    """Approve plan: save any edits first (checked), then approve.

    Returns (approved, message, notes): approved is True only when this click approved the plan, so the
    page keeps the user's unsaved boxes when an edit is refused or nothing changed.
    """
    p = load_profile(pid)
    plan = latest_plan(pid)
    if plan is None or plan.fingerprint != p.fingerprint:
        return False, html.Span("Make a plan for the current version of this topic first.", className="warn"), []
    notes = []
    edited = not _unchanged(plan, queries, feeds)
    if edited:
        try:
            plan, notes = edit_plan(plan.plan_id, queries, feeds)
        except ValueError as exc:
            return False, html.Span(f"Not approved: {exc} Your edits are still in the boxes.", className="bad"), []
    elif plan.status == "approved":
        return False, html.Span("Already approved; nothing changed. Edit a box first to change the plan.",
                                className="muted"), []
    decide(plan.plan_id, True)
    msg = "Your edits were saved and the plan is approved." if edited else "Plan approved."
    if notes:
        msg += " Some edits were not kept (below); the plan is shown as approved."
    else:
        msg += " Next: step 3, schedule it or run it now."
    return True, html.Div([html.Span(msg, className="ok"), *[html.Div(n, className="warn") for n in notes]]), notes


# Why a source can find nothing even with good terms.
EMPTY_HINT = {
    "openreview": "OpenReview's guest search ranks by relevance across all years and returns the top 100, so for "
                  "a popular term they are often older than the window. More specific terms (a method or "
                  "benchmark name) help more than broader ones.",
    "anthropic": "No new posts on anthropic.com in the window matched the terms.",
}

DRY_STATUS = {"waiting": ("waiting", "muted"), "running": ("searching…", "warn"), "ok": ("ok", "ok"),
              "empty": ("found nothing", "warn"), "failed": ("failed", "bad"), "skipped": ("skipped", "warn")}


def _links(items: list[dict], with_sim: bool = False):
    return html.Ol(className="dry-list", children=[
        html.Li([html.A(x["title"] or x["url"], href=x["url"], target="_blank"),
                 html.Span(f" ({x['similarity']})", className="muted") if with_sim and "similarity" in x else None])
        for x in items])


def _request_line(r: dict) -> str:
    if r.get("kind") == "page":
        return f"page {r['url']}"
    if r.get("kind") == "dataset":
        return f"dataset {r['url']} ({', '.join(f'{k}={v}' for k, v in (r.get('params') or {}).items())})"
    params = "&".join(f"{k}={v}" for k, v in (r.get("params") or {}).items())
    line = f"{r['url']}" + (f"?{params}" if params else "")
    return line if len(line) <= 300 else line[:297] + "…"


def _sent_cell(c):
    """The plan's terms for this source, a link to edit them, and every request the source sent."""
    if c.status in ("waiting", "running") and not c.terms:
        return ""
    parts = []
    if c.terms:
        parts.append(html.Div(", ".join(c.terms)))
    if c.qualifiers:
        parts.append(html.Div("; ".join(f"{k}={v}" for k, v in c.qualifiers.items()), className="hint"))
    parts.append(html.A("Edit terms", href=f"#plan-row-{c.source}", className="hint"))
    if not c.requests and c.status not in ("waiting", "running", "skipped"):
        parts.append(html.Div("What was sent was not recorded for this earlier result; click Dry run all to "
                              "see it." if c.reused else "No requests were recorded for this source.",
                              className="hint"))
    if c.requests:
        shown = c.requests[:25]
        more = len(c.requests) - len(shown)
        parts.append(html.Details([
            html.Summary(f"What was sent ({len(c.requests)} request{'s' if len(c.requests) != 1 else ''})"),
            html.Ul(className="dry-requests", children=[html.Li(html.Code(_request_line(r))) for r in shown]
                    + ([html.Li(f"and {more} more", className="muted")] if more > 0 else []))]))
    return parts


SEARCHED_HELP = ("This run: the source was searched in this dry run; the time includes polite waits between "
                 "requests, retries and the extra search with expansion terms. Reused: the result is from an "
                 "earlier dry run, because the source's terms have not changed since; nothing was searched.")


def _searched_cell(c, reuse_hours: float):
    """Where the row's result came from: this dry run (and how long it took), or an earlier one."""
    if not c.checked_at:
        return ""
    at = datetime.fromisoformat(c.checked_at).astimezone()
    if c.reused:
        when = at.strftime("%H:%M") if at.date() == datetime.now().astimezone().date() else _fmt(at)
        return html.Span(f"reused from {when}", className="muted",
                         title=f"Not searched this time: same terms as the dry run at {_fmt(at)}, and results are "
                               f"reused for {reuse_hours:g} hours. Click Dry run all to search it again.")
    return html.Span(f"this run · {c.seconds:g} s",
                     title=f"Searched in this dry run, taking {c.seconds:g} seconds, including polite waits "
                           "between requests, retries and any extra search with the expansion terms.")


def _items_cell(c):
    if c.status in ("waiting", "running", "skipped", "failed"):
        return ""
    if not c.items or not c.item_list:
        return str(c.items)
    return html.Details([html.Summary(str(c.items)), _links(c.item_list)])


def _topic_cell(c, gate: float):
    if c.on_topic is None:
        return "—"
    summary = f"{c.on_topic} of {c.items}"
    if not (c.on_topic_items or c.off_topic_items):
        return summary
    return html.Details([
        html.Summary(summary),
        html.Div("On topic", className="hint") if c.on_topic_items else None,
        _links(c.on_topic_items, True) if c.on_topic_items else None,
        html.Div(f"Below {gate:.2f} (likely off topic)", className="hint") if c.off_topic_items else None,
        _links(c.off_topic_items, True) if c.off_topic_items else None,
    ])


SLOW_SOURCES = {"rss": "RSS reads every feed and waits politely between pages on each site (often 2 minutes)",
                "anthropic": "the Anthropic site is read page by page with polite waits (about a minute)",
                "semantic_scholar": "Semantic Scholar is rate-limited (slow without a key)"}


def confirm_text(p, plan, notes, rerun_all: bool):
    """What a dry run is about to do, shown before it starts."""
    from ... import dry_run as dr

    checks = dr.plan_checks(p, plan, rerun_all)
    search = [c.source for c in checks if not c.reused]
    reuse = [c.source for c in checks if c.reused]
    slow = [SLOW_SOURCES[s] for s in search if s in SLOW_SOURCES]
    title = "Dry run all: search every source again?" if rerun_all else "Start the dry run?"
    return html.Div([
        html.B(title),
        html.Ul([
            html.Li(["Will search: ", html.B(", ".join(search) if search else "nothing (all results are reused)")]),
            html.Li(f"Will reuse earlier results for: {', '.join(reuse)}") if reuse else None,
            html.Li("Uses the plan exactly as shown below, including edits you have not approved yet."),
            html.Li("Nothing real changes: a throwaway database, no Claude calls, no digest, no email. It only "
                    "reads the sources" + (" (and uses Gemini for the on-topic estimate, a few cents at most)."
                                           if get_secret("GEMINI_API_KEY") else ".")),
            html.Li("Takes a few seconds to a few minutes: " + "; ".join(slow) + ".") if slow else
            html.Li("Usually takes under a minute.") if search else None,
            *[html.Li(f"Not used: {n}", className="warn") for n in notes],
        ]),
    ])


def dry_view(d):
    """A dry run's report: per source what the plan found, what a real run would need, what it would do next."""
    if d is None:
        return None
    warnings = [html.Div(f"Not used in this dry run: {w}", className="warn") for w in d.warnings]
    reuse_hours = float(get_config().dry_run["reuse_hours"])
    rows = []
    for c in d.sources:
        label, cls = DRY_STATUS.get(c.status, (c.status, ""))
        result = [html.Span(label, className=cls)]
        if c.status == "empty":
            result.append(html.Div(EMPTY_HINT.get(c.source, "No items in the window: try broader or different "
                                                            "terms."), className="hint"))
        elif c.error:
            result.append(html.Div(c.error, className="hint"))
        elif c.status == "running" and getattr(c, "note", ""):
            result.append(html.Div(c.note, className="hint"))
        if c.expanded:
            result.append(html.Div("Few results, so the expansion terms were used too.", className="hint"))
        rows.append(html.Tr([html.Td(html.B(c.source)), html.Td(result), html.Td(_sent_cell(c)),
                             html.Td(_items_cell(c)), html.Td(_topic_cell(c, d.gate)),
                             html.Td(_searched_cell(c, reuse_hours))]))
    window = (f"{d.window_start:%Y-%m-%d} to {d.window_end:%Y-%m-%d}"
              + (" (the first run's window)" if d.first_run else " (since the last run)"))
    if d.status == "running":
        todo = [c.source for c in d.sources if not c.reused]
        head = html.P([html.Span("Dry run in progress… ", className="warn"),
                       f"Searching {', '.join(todo)} with this plan, as shown"
                       + (f"; reusing earlier results for {', '.join(d.reused)}." if d.reused else ".")])
    elif d.status == "failed":
        head = html.P([html.Span("Dry run failed: ", className="bad"), d.error])
    else:
        problems = [c for c in d.sources if c.status in ("failed", "empty")]
        verdict = (html.Span(f"{len(problems)} source(s) need a look: {', '.join(c.source for c in problems)}. "
                             "Edit their terms and dry run again, or approve as is.", className="warn")
                   if problems else html.Span("Every source returned results. If they look right, approve the plan.",
                                              className="ok"))
        searched = len(d.sources) - len(d.reused)
        took = f"{searched} source(s) searched in {d.seconds}s" if searched else "nothing needed searching"
        head = html.P([html.B(f"Dry run done ({took}): {d.total} items. "), verdict])
    has_topic = any(c.on_topic is not None for c in d.sources)
    gate = f" (topic similarity at least {d.gate:.2f}; a rough guide)" if has_topic else ""
    return html.Div(className="dry", children=[
        html.H3("Dry run", style={"marginTop": 0}), *warnings, head,
        html.P(f"Window: {window}. Nothing real changes: a throwaway database is used, so the index, run history "
               "and what counts as new next time are untouched. No Claude calls, no digest, no email. Only these "
               "results are kept, so the next dry run can skip sources that were fine.", className="muted"),
        html.Table(className="t", children=[
            html.Thead(html.Tr([html.Th(x) for x in ["Source", "Result", "Searched with", "Items",
                                                     f"On topic{gate}"]] + [html.Th("Searched", title=SEARCHED_HELP)])),
            html.Tbody(rows)]),
        html.P(f"Reused from an earlier dry run (same terms, within {reuse_hours:g} hours): "
               f"{', '.join(d.reused)}. Click Dry run all to search them again.", className="muted")
        if d.reused else None,
        html.H3("What a real run would need") if d.checks else None,
        html.Ul([html.Li(t, className=c) for c, t in d.checks]) if d.checks else None,
        html.H3("What a real run would do next (not run in a dry run)"),
        html.Ol([html.Li(t) for t in d.later]),
    ]) if d.status != "running" else html.Div(className="dry", children=[
        html.H3("Dry run", style={"marginTop": 0}), *warnings, head,
        html.Table(className="t", children=[html.Thead(html.Tr([html.Th(x) for x in
                                                                ["Source", "Result", "Searched with", "Items",
                                                                 "On topic"]] + [html.Th("Searched",
                                                                                         title=SEARCHED_HELP)])),
                                            html.Tbody(rows)])])


# ---------------------------------------------------------------- step 3 and 4


def schedule_view(p, ps: str):
    st = get_storage()
    if ps != "approved":
        return html.P("Approve the plan first (step 2). Runs need an approved plan for the current topic.",
                      className="warn")
    runs = sorted([r for r in st.find(Run, profile_id=p.id) if r.mode == "full"], key=lambda r: r.started_at)
    nxt = next_due(p, st) if p.schedule_on else None
    busy = active_run(p.id, st)
    return html.Div([
        html.Div(className="row", children=[
            html.Span("Runs", className="muted"),
            dcc.RadioItems(id="cadence-pick", className="seg-radio", inline=True, value=p.cadence.value,
                           options=CADENCE_OPTIONS),
            html.Span(className="cadence-days", style={} if p.cadence.value == "custom" else {"display": "none"},
                      children=["every", dcc.Input(id="cadence-days", type="number", min=1, max=MAX_CADENCE_DAYS,
                                                   step=1, debounce=True, value=p.cadence_days or DEFAULT_CUSTOM_DAYS,
                                                   className="days"), "days"])]),
        html.P(["Schedule: ", html.B("on" if p.schedule_on else "off", className="ok" if p.schedule_on else "muted"),
                f" · {p.cadence_label}" + (f" · next run {_fmt(nxt) if nxt else 'now'}" if p.schedule_on else ""),
                html.Span(" (a retry, because the last run failed)", className="warn")
                if p.schedule_on and runs and runs[-1].status == "failed" else None]),
        html.P(["Last run: ", _fmt(runs[-1].started_at) + f" ({runs[-1].status})" if runs else "never",
                " · ", dcc.Link("all runs", href="/runs")]),
        window_note(p, st),
        html.P(f"A run is {busy.status} now." if busy else "", className="warn") if busy else None,
        resume_offer(runs[-1] if runs else None, busy, st),
        html.P("With the schedule on, HorizonScan runs this topic daily, weekly or every N days (Custom), as "
               "picked above, while the app is open; changing it keeps the approved plan. Run now starts one run straight away; it waits if a "
               "run is already going.", className="muted"),
    ])


def _days(value) -> int | None:
    """The every-N-days box as a whole number, or None if it is empty or not one."""
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return int(n) if n == int(n) else None


def window_note(p, st=None):
    """Which days the next run searches, and why: the first run of a plan version looks back, later ones continue."""
    from ... import versions
    from ...retrieval.search_plan import approved_plan

    st = st or get_storage()
    start, _, first, version = versions.window(p, approved_plan(p, st), st)
    name = f"plan version {version}" if version else "this plan version"
    if first:
        text = (f"Next run searches the last {p.first_run_window_days} days (from {_fmt(start)}): it is the first run "
                f"of {name}.")
    else:
        text = f"Next run searches from {_fmt(start)}, where the last run of {name} ended, to the time it starts."
    return html.P([text, html.Span(" Changing the topic or its plan makes a new version, whose first run "
                                   f"looks back {p.first_run_window_days} days again; items earlier runs already "
                                   "used are skipped.", className="muted")])


def cadence_picked(pid, cadence, days, tick):
    """Save a new cadence (Custom uses the every-N-days box). The controls are redrawn with the saved values, which
    also fires this: then nothing changes."""
    from ...profiles import set_cadence

    if not pid or cadence not in {o["value"] for o in CADENCE_OPTIONS}:
        return no_update, no_update
    n = _days(days) if cadence == "custom" else None
    if cadence == "custom" and (n is None or not 1 <= n <= MAX_CADENCE_DAYS):
        return html.Span(f"Enter a whole number of days between runs, 1 to {MAX_CADENCE_DAYS}.", className="warn"), \
            no_update
    try:
        p = load_profile(pid)
        if p.cadence.value == cadence and p.cadence_days == n:
            return no_update, no_update
        p = set_cadence(pid, cadence, n)
    except (FileNotFoundError, ValueError) as exc:
        return html.Span(str(exc), className="bad"), no_update
    return html.Span(f"Cadence set to {p.cadence_label}.", className="ok"), (tick or 0) + 1


DELETE_PHRASE = "I confirm to delete"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def delete_question(p, st=None):
    """What Delete will remove, shown before it does."""
    st = st or get_storage()
    runs = st.count(Run, profile_id=p.id)
    digests = sum(d.is_summary for d in st.find(Digest, profile_id=p.id))  # a failed run made no summary
    busy = active_run(p.id, st)
    return html.Div([
        html.B(f"Delete the topic {p.name} ({p.id})?"),
        html.P(f"A run is {busy.status} now: wait for it to finish before deleting.", className="warn",
               style={"margin": "6px 0 0"}) if busy else None,
        html.P(f"This removes its file, its plan, {_count(runs, 'run', 'runs')} with {'its' if runs == 1 else 'their'} history, "
               f"{_count(digests, 'summary', 'summaries')} and your ratings for it. Items already fetched stay cached for other topics. This cannot be "
               "undone.", style={"margin": "6px 0 0"}),
        html.P("To only stop it running, turn its schedule off in step 3 instead.", className="muted",
               style={"margin": "6px 0 0"}),
        html.P(["To delete it, type ", html.B(DELETE_PHRASE), " in the box below."], style={"margin": "8px 0 0"})])


def delete_phrase_ok(typed) -> bool:
    """The typed confirmation matches DELETE_PHRASE (spaces around it and letter case do not matter)."""
    return " ".join(str(typed or "").split()).lower() == DELETE_PHRASE.lower()


def clone_clicked(n, pid, tick):
    """(message, table, picked, tick) after Clone: the copy is opened, ready to change."""
    from ...profiles import clone_profile

    if not n or not pid:
        return no_update, no_update, no_update, no_update
    try:
        copy, plan = clone_profile(pid)
    except (FileNotFoundError, ValueError) as exc:
        return html.Span(str(exc), className="bad"), no_update, no_update, no_update
    plan_note = ("Its plan was copied and waits for your approval in step 2." if plan else
                 "The original has no current plan, so the copy needs one: step 2, Make a plan.")
    msg = html.Span([f"Cloned {pid} as ", html.B(copy.name), f" ({copy.id}). {plan_note} Runs and summaries "
                     "were not copied, and its schedule is off. Change its name, scope or terms in step 1."],
                    className="ok")
    return msg, profile_table(), copy.id, (tick or 0) + 1


def delete_confirmed(n, pid, tick, typed=None):
    """(confirm style, message, table, picked, tick) after Delete in the confirmation. Nothing is deleted unless the
    confirmation phrase was typed (the button is also disabled until then)."""
    from ...profiles import delete_profile

    if not n or not pid:
        return no_update, no_update, no_update, no_update, no_update
    if not delete_phrase_ok(typed):
        return no_update, html.Span(f"Not deleted: type {DELETE_PHRASE} to confirm.", className="warn"), \
            no_update, no_update, no_update
    if not profile_path(pid).exists():  # e.g. deleted in another tab
        return {"display": "none"}, html.Span(f"The topic {pid} is already deleted.", className="warn"), \
            profile_table(), None, no_update
    try:
        p = load_profile(pid)
        gone = delete_profile(pid)
    except (FileNotFoundError, ValueError) as exc:
        return {"display": "none"}, html.Span(str(exc), className="bad"), no_update, no_update, no_update
    msg = html.Span(f"Deleted the topic {p.name} ({p.id}), with {_count(gone['runs'], 'run', 'runs')} and "
                    f"{_count(gone['summaries'], 'summary', 'summaries')}.", className="ok")
    return {"display": "none"}, msg, profile_table(), None, (tick or 0) + 1


def resume_offer(last, busy, st):
    """When the last run failed: a button to resume it instead of starting over."""
    from ... import checkpoint as checkpoints
    from .runs import RESUME_HELP

    if last is None or busy or not checkpoints.can_resume(last, st):
        return None
    why = (last.error or "").split("\n")[0][:160]
    return html.Div(className="card warn-card", style={"marginTop": "8px"}, children=[
        html.P(["The last run failed", f": {why}" if why else ".",
                " After fixing the problem, resume it to skip the sources it already searched, or press Run now "
                "to start over."]),
        html.Button("Resume the failed run", id={"type": "resume-last", "run": last.run_id}, className="btn primary",
                    title=RESUME_HELP)])


# Each summary's outcome: label, and ok (green), warn (amber) or bad (red).
DIGEST_STATUS = {
    "delivered": ("Delivered", "ok"),
    "no_new_findings": ("No new findings", "ok"),
    "held_for_review": ("Held for review", "warn"),
    "fallback": ("Fallback: unverified", "warn"),
    "failed": ("Failed", "bad"),
    "rejected": ("Rejected", "bad"),
}
DIGEST_MARK = {"ok": "✓", "warn": "!", "bad": "✕"}


def digest_view(p):
    """The topic's summaries, newest first, each marked green (ok), amber (needs a look) or red (rejected).

    A failed run made no summary, so it is not listed; a line says how many runs failed and links to Runs."""
    st = get_storage()
    digests = sorted((d for d in st.find(Digest, profile_id=p.id) if d.is_summary), key=lambda d: d.created_at,
                     reverse=True)
    failed = sum(1 for r in st.find(Run, profile_id=p.id) if r.mode == "full" and r.status == "failed")
    failed_note = html.P([f"{_count(failed, 'run', 'runs')} failed and made no summary. ",
                          dcc.Link("See the Runs page", href="/runs"), "."], className="warn") if failed else None
    if not digests:
        return html.Div([html.P("No summary yet. It appears here after a run finishes.", className="muted"),
                         failed_note])
    rows = []
    for d in digests[:8]:
        label, kind = DIGEST_STATUS.get(d.status, (d.status.replace("_", " ").capitalize(), "warn"))
        rows.append(html.Li(className=f"digest-row {kind}", children=[
            html.Span([html.Span(DIGEST_MARK[kind], className="digest-mark"), label],
                      className=f"digest-badge {kind}"),
            dcc.Link(_fmt(d.created_at), href=f"/?digest={d.digest_id}"),
            html.Div(d.summary[:160] + ("…" if len(d.summary) > 160 else ""), className="muted")]))
    return html.Div([html.Ul(rows, className="digest-list"), failed_note])


# ---------------------------------------------------------------- the workflow strip


STEPS = [
    ("Topic", "What to watch: describe it with the assistant or the form, or change an open topic."),
    ("Plan", "The AI proposes search terms per source. Edit them if you like, then approve."),
    ("Schedule or run", "Pick how often it runs (daily, weekly or every N days) and turn the schedule on, or run it once now."),
    ("Summary", "Each run makes a summary (and an email, if set up)."),
]


def workflow_state(profile_id: str | None) -> tuple[list[str], list[str]]:
    """Per step: done, current, todo or blocked, plus a short status line for the picked profile."""
    profiles, _ = list_profiles()
    if not profiles:
        return ["current", "todo", "todo", "todo"], ["No topics yet", "", "", ""]
    if not profile_id or profile_id not in {p.id for p in profiles}:
        return ["current", "todo", "todo", "todo"], ["Describe it, then save", "", "", ""]
    p = load_profile(profile_id)
    st = get_storage()
    ps = plan_status(p, st)
    plan = latest_plan(p.id, st)
    runs = [r for r in st.find(Run, profile_id=p.id) if r.mode == "full"]
    digests = [d for d in st.find(Digest, profile_id=p.id) if d.is_summary]  # a failed run made no summary
    failed_runs = sum(1 for r in runs if r.status == "failed")
    states, notes = ["done"], [p.name]
    if ps == "approved":
        states.append("done")
        notes.append("Approved" + (" (with your edits)" if plan and plan.origin == "edited" else ""))
    elif ps == "needs approval":
        states.append("current")
        notes.append("Review and approve")
    elif ps == "rejected":
        states.append("blocked")
        notes.append("Rejected: make a new plan")
    else:
        states.append("current")
        notes.append("Topic changed: make a new plan" if ps == "changed since approval" else "No plan yet")
    if ps != "approved":
        states += ["todo", "todo"]
        notes += ["", ""]
        return states, notes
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
        notes.append("Turn the schedule on or run now")
    failed_part = f"{_count(failed_runs, 'failed run', 'failed runs')}" if failed_runs else ""
    if digests:
        good = sum(1 for d in digests if DIGEST_STATUS.get(d.status, ("", "warn"))[1] == "ok")
        bad = sum(1 for d in digests if DIGEST_STATUS.get(d.status, ("", "warn"))[1] == "bad")
        states.append("blocked" if bad == len(digests) else "done")
        parts = [f"{good} ok"] + ([f"{bad} rejected"] if bad else []) + \
                ([f"{len(digests) - good - bad} to check"] if len(digests) - good - bad else [])
        notes.append(f"{_count(len(digests), 'summary', 'summaries')}: {', '.join(parts)}"
                     + (f"; {failed_part}" if failed_part else ""))
    elif failed_runs:
        states.append("blocked")
        notes.append(f"No summary yet: {failed_part}")
    else:
        states.append("todo")
        notes.append("Waiting for the first run" if states[2] == "done" or busy else "")
    return states, notes


def current_step(states: list[str]) -> int:
    """The step to open by default: the first that is not done (or the last)."""
    return next((i for i, s in enumerate(states) if s != "done"), len(states) - 1)


def step_button(i: int, state: str, note: str, open_: bool):
    title, how = STEPS[i]
    mark = {"done": "✓", "blocked": "!"}.get(state, str(i + 1))
    return [html.Div(className="wf-head", children=[html.Span(mark, className="wf-num"),
                                                   html.Span(title, className="wf-title")]),
            html.Div(how, className="wf-how"),
            html.Div(note, className="wf-note") if note else None]


def workflow_view(profile_id: str | None = None, open_step: int | None = None):
    """The four steps as a row of boxes joined by arrows (used for tests and the first render)."""
    states, notes = workflow_state(profile_id)
    open_step = current_step(states) if open_step is None else open_step
    items = []
    for i in range(len(STEPS)):
        if i:
            items.append(html.Div("→", className="wf-arrow", **{"aria-hidden": "true"}))
        items.append(html.Button(id=f"wf-{i}", n_clicks=0, className=_step_class(states[i], i == open_step),
                                 children=step_button(i, states[i], notes[i], i == open_step)))
    return html.Div(className="wf", children=items)


def _step_class(state: str, open_: bool) -> str:
    return f"wf-step {state}" + (" open" if open_ else "")


def layout(_search: str = ""):
    panel = lambda i, kids: html.Div(id=f"panel-{i}", className="step-panel", children=kids)  # noqa: E731
    default_notify = get_default_recipient()
    return html.Div([
        dcc.Store(id="chat-store", data={"messages": [], "calls": 0, "draft": ""}),
        dcc.Store(id="step", data=None),
        dcc.Store(id="tick", data=0),
        dcc.Store(id="run-started", data=None),  # set when Run now or Resume starts a run; tells open Runs tabs
        dcc.Store(id="run-started-sink"),
        dcc.Store(id="pick-profile", data=None),  # the open topic: set by a row click, Save, Clone and Delete
        dcc.Store(id="adding", data=False),  # the Add a topic flow is open
        html.H1("Topics"),
        html.P("A topic says what to watch. HorizonScan's planner turns it into a search plan; you check, edit and "
               "approve the plan once, then schedule it or run it.", className="lede"),
        html.Div(className="card", children=[
            html.H2("Your topics", style={"marginTop": 0}),
            html.P("Click a topic to open it: its plan, schedule, runs and summary.", className="muted table-hint"),
            html.Div(id="profile-table", children=profile_table()),
            html.Div(id="topics-flash", className="flash")]),
        html.Div(id="topic-workspace", className="card", style={"display": "none"}, children=[
            html.Div(className="row workspace-head", children=[
                html.H2(id="workspace-title", className="grow", style={"margin": 0}),
                html.Button("Clone", id="clone-profile", className="btn", disabled=True,
                            title="Copy the picked topic and its plan to a new one (not its runs or "
                                  "summaries); the copy's schedule starts off"),
                html.Button("Delete", id="delete-profile", className="btn danger", disabled=True,
                            title="Delete the picked topic (asks first)"),
                html.Button("Close", id="close-topic", className="btn",
                            title="Close this topic (nothing is lost)")]),
            html.Div(id="delete-confirm", className="confirm danger", style={"display": "none"}, children=[
                html.Div(id="delete-confirm-text"),
                html.Div(className="row", style={"marginTop": "10px"}, children=[
                    dcc.Input(id="delete-confirm-phrase", type="text", placeholder=DELETE_PHRASE, autoComplete="off",
                              className="grow", debounce=False),
                    html.Button("Delete", id="delete-confirm-go", className="btn danger", disabled=True),
                    html.Button("Cancel", id="delete-confirm-cancel", className="btn")])]),
            html.Div(style={"marginTop": "12px"}, children=workflow_view(None)),
            # Plan messages sit above the panels, so they stay visible when approval opens step 3.
            dcc.Loading(html.Div(id="plan-result", className="flash")),
            panel(0, [
                html.H2("Step 1 · Topic", className="panel-title"),
                html.Div(id="profile-panel-head", className="row"),
                html.Div(id="new-profile-tools", children=[
                dcc.Tabs(id="make-tabs", value="chat", parent_className="seg", children=[
                    dcc.Tab(label="Topic assistant", value="chat", children=[
                        html.P("Chat with the assistant to draft a topic (for an open topic, click Change with the "
                               "assistant). It drafts the YAML below; you save it.", className="muted",
                               style={"margin": "10px 0 6px"}),
                        notify_choice_view(default_notify),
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
                    dcc.Tab(label="Form", value="form", children=[form_fields(default_notify)]),
                ])]),
                dcc.Store(id="draft-saved", data=""),  # the picked profile's YAML as saved, to spot unsaved edits
                dcc.Store(id="just-saved", data=None),  # the id Save just picked, so picking it keeps the message
                dcc.Store(id="assist-open", data=False),  # the assistant chat is open for the picked profile
                html.H3("Draft (YAML)", id="draft-title"),
                html.P(id="draft-hint", className="muted", style={"margin": "0 0 6px"}),
                dcc.Textarea(id="draft-yaml", style={"height": "260px"}, spellCheck=False),
                html.Div(id="draft-check", style={"margin": "6px 0"}),
                html.Div(className="row", children=[
                    html.Div(id="overwrite-wrap", children=[dcc.Checklist(
                        id="overwrite", options=[{"label": " overwrite the existing file", "value": "yes"}], value=[])]),
                    html.Button("Check", id="check-draft", className="btn"),
                    html.Button("Save topic", id="save-draft", className="btn primary")]),
                html.Div(id="save-draft-result", style={"marginTop": "6px"}),
            ]),
            panel(1, [
                html.H2("Step 2 · Plan", className="panel-title"),
                html.Div(className="row", children=[
                    html.Button("Make a plan", id="make-plan", className="btn",
                                title="Ask the Retrieval Planner (AI) for a plan. If this topic already has "
                                      "one, it is replaced; to adjust it, edit the table below and Approve plan."),
                    html.Button("Dry run", id="dry-run", className="btn",
                                title="Search the sources that failed, changed or were not checked yet, with this "
                                      "plan as shown; earlier ok results are reused. Nothing real changes."),
                    html.Button("Dry run all", id="dry-run-all", className="btn",
                                title="Search every source again, ignoring earlier dry run results")]),
                dcc.Interval(id="dry-tick", interval=1000, disabled=True),
                dcc.Store(id="dry-pending", data=None),  # {"all": bool} while the confirmation is shown
                html.Div(id="dry-confirm", className="confirm", style={"display": "none"}, children=[
                    html.Div(id="dry-confirm-text"),
                    html.Div(className="row", style={"marginTop": "10px"}, children=[
                        html.Button("Start dry run", id="dry-confirm-go", className="btn primary"),
                        html.Button("Cancel", id="dry-confirm-cancel", className="btn")])]),
                html.Div(className="row", style={"marginTop": "8px"}, children=[
                    html.Button("Refresh", id="dry-refresh", className="btn small", style={"display": "none"},
                                title="Show the latest progress now (it also updates by itself every second)")]),
                html.Div(id="dry-view"),
                html.Div(id="plan-view", style={"marginTop": "10px"}),
                # At the bottom, after the plan has been read (and maybe dry run); neither is the default action.
                html.Div(className="row step-actions", children=[
                    html.Button("Approve plan", id="approve-plan", className="btn"),
                    html.Button("Discard edits", id="discard-edits", className="btn")]),
            ]),
            panel(2, [
                html.H2("Step 3 · Schedule or run", className="panel-title"),
                html.Div(id="schedule-view"),
                html.Div(className="row", children=[
                    html.Button("Turn schedule on", id="toggle-schedule", className="btn"),
                    html.Button("Run now", id="run-now", className="btn")]),
                html.Div(id="action-result", style={"marginTop": "8px"}),
            ]),
            panel(3, [
                html.H2("Step 4 · Summary", className="panel-title"),
                html.Div(id="digest-view"),
            ]),
        ]),
        html.Div(id="add-topic-card", className="card", children=add_topic_doc()),
    ])


def workspace_view(pid, adding):
    """(workspace, Add a topic card, title, Clone/Delete, Add a topic explanation) for the open topic or Add a topic.

    With a topic open, the Add a topic card shrinks to its button; with nothing open it explains the flow."""
    valid = bool(pid) and pid in {p.id for p in list_profiles()[0]}
    hidden, shown = {"display": "none"}, {}
    if valid:
        p = load_profile(pid)
        return shown, shown, ["Topic: ", p.name, html.Span(f" ({p.id})", className="muted")], shown, hidden
    if adding:
        return shown, hidden, "Add a topic", hidden, hidden
    return hidden, shown, "", hidden, shown


def _check_view(text: str, saved: str = ""):
    """The check result for the YAML box; for a picked profile, also whether there are unsaved edits."""
    if not text or not text.strip():
        return ""
    res = profile_check(text)
    unsaved = bool(saved) and text.strip() != saved.strip()
    note = [html.Span(" · Unsaved changes: click Save changes to keep them.", className="warn")] if unsaved else []
    if res.ok:
        return html.Div([html.Span(f"Topic check passed: {res.profile.id}", className="ok"), *note])
    return html.Div([html.Span("Topic check failed. This YAML cannot be saved until it is fixed:",
                               className="bad"), *note,
                     html.Ul([html.Li(e) for e in res.errors])])


def save_outcome(text: str | None, overwrite, picked: str | None):
    """Check and save the YAML box: (message, check result when saved, else None)."""
    res = profile_check(text or "")
    if not res.ok:
        return html.Span("Not saved: the YAML fails topic check (see above).", className="bad"), None
    new_id, path = res.profile.id, profile_path(res.profile.id)
    if picked:  # editing the picked profile: it stays this profile
        if new_id != picked:
            return html.Span(f"Not saved: the id can't change here (it is {picked}'s file name, and its plan, runs "
                             f"and summaries are filed under it). Set it back to {picked}. To make a new topic "
                             "profile from this one, use Clone at the top.", className="warn"), None
        save_profile(res.profile, overwrite=True)
        return html.Span(f"Saved {path.name}. If the profile changed, step 2 shows whether the plan needs approving "
                         "again.", className="ok"), res
    if path.exists() and "yes" not in (overwrite or []):
        return html.Span(f"{path.name} already exists. Tick 'overwrite the existing file' to replace it.",
                         className="warn"), None
    save_profile(res.profile, overwrite=True)
    return html.Span(f"Saved {path.name}. Next: step 2, the plan.", className="ok"), res


def picked_editor(pid: str | None, just_saved: str | None):
    """(YAML box, saved YAML, overwrite tick, assistant open, save message, just-saved) after a profile is picked."""
    msg = no_update if pid and pid == just_saved else ""
    if pid and pid in {p.id for p in list_profiles()[0]}:
        text = to_yaml(load_profile(pid))
        return text, text, ["yes"], False, msg, None
    return "", "", [], False, msg, None


def editor_mode(pid: str | None, assist: bool):
    """Step 1 for a new profile (assistant and form, a Draft) or a picked one (its YAML, editable in place).

    Returns: tools style, box title, hint, overwrite style, save button label.
    """
    if not pid:
        return ({}, "Draft (YAML)", "The assistant or the form fills this in; you can also type or paste YAML. "
                "Nothing is saved until you click Save.", {}, "Save topic")
    hint = ("Edit the YAML here and click Save changes. The check below runs as you type. "
            "Or click Change with the assistant to describe the change in plain words. "
            "To start a new topic from this one, use Clone at the top.")
    if assist:
        hint = "The assistant updates the YAML below as you chat. Nothing is saved until you click Save changes."
    return ({} if assist else {"display": "none"}, "Topic (YAML)", hint, {"display": "none"}, "Save changes")


def chat_status(state, sent: bool):
    """One clear line under the chat after each Send: what happened and what to do next."""
    if not sent:  # nothing reached the assistant (missing key, reply limit, budget)
        note = " ".join(state.notes)
        extra = [" ", dcc.Link("Open Settings", href="/settings")] if "ANTHROPIC_API_KEY" in note else []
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
                             "It passed topic check but is not saved yet. Review the YAML below, then click ",
                             html.B("Save"), ". Or ask for a change here.", *notes])
        return html.Div([html.Span("Draft made, but it fails topic check, so it cannot be saved yet. ",
                                   className="warn"), "See the errors below the YAML; ask for a fix or edit it.",
                         *notes])
    return html.Div([html.Span("The assistant has a question. ", className="warn"),
                     "Answer it in the box above and click Send.", *notes])


def chat_turn(trigger, text, data, choice=None, other=None):
    """The Send / New chat callback body: (store, chat log, status, draft YAML, input value, Send disabled).

    choice and other are the 'Send summaries to' pick; the address goes to the assistant and into the draft.
    """
    from ... import profile_assistant as pa

    if trigger == "chat-reset":
        return {"messages": [], "calls": 0, "draft": ""}, chat_view([]), "", no_update, "", False
    if not text or not text.strip():
        return (no_update, chat_view(data["messages"]), html.Span("Type a message first.", className="warn"),
                no_update, no_update, False)
    notify, problem = chosen_notify(choice, other)
    if problem:
        return (no_update, chat_view(data["messages"]), html.Span(problem, className="warn"), no_update, no_update,
                False)
    state = pa.ChatState(messages=list(data["messages"]), calls=data["calls"], draft_yaml=data["draft"],
                         notify=notify)
    before = len(state.messages)
    state = pa.reply(state, text.strip())
    sent = len(state.messages) > before and state.messages[-1]["role"] == "assistant"
    if not sent:  # keep the chat as it was and the text in the box, so Send can simply be pressed again
        return no_update, chat_view(data["messages"]), chat_status(state, False), no_update, no_update, False
    new = {"messages": state.messages, "calls": state.calls, "draft": state.draft_yaml}
    return (new, chat_view(state.messages), chat_status(state, True),
            state.draft_yaml or no_update, "", False)


def register(app):
    step_outputs = [Output(f"wf-{i}", "children") for i in range(len(STEPS))] + \
                   [Output(f"wf-{i}", "className") for i in range(len(STEPS))] + \
                   [Output(f"panel-{i}", "style") for i in range(len(STEPS))]

    @app.callback(*step_outputs, Output("profile-panel-head", "children"), Output("plan-view", "children"),
                  Output("approve-plan", "disabled"), Output("discard-edits", "disabled"), Output("dry-run", "disabled"),
                  Output("dry-run-all", "disabled"), Output("make-plan", "children"),
                  Output("schedule-view", "children"), Output("toggle-schedule", "children"),
                  Output("toggle-schedule", "disabled"), Output("run-now", "disabled"), Output("digest-view", "children"),
                  Output("delete-profile", "disabled"), Output("clone-profile", "disabled"),
                  Input("step", "data"), Input("pick-profile", "data"), Input("tick", "data"))
    def render(step, pid, _tick):
        """Draw the strip and open one panel: the clicked step, or the picked profile's next step."""
        valid = pid in {p.id for p in list_profiles()[0]}
        pid = pid if valid else None
        states, notes = workflow_state(pid)
        open_step = current_step(states) if step is None else step
        if pid is None:
            open_step = 0
        kids = [step_button(i, states[i], notes[i], i == open_step) for i in range(len(STEPS))]
        classes = [_step_class(states[i], i == open_step) for i in range(len(STEPS))]
        styles = [{} if i == open_step else {"display": "none"} for i in range(len(STEPS))]
        if pid is None:
            head = html.P("Describe the topic with the assistant or the form below, check the draft and save it. Then "
                          "step 2 makes its plan.", className="muted")
            return (*kids, *classes, *styles, head, plan_view(None), True, True, True, True, "Make a plan",
                    html.P("Pick a topic first.", className="muted"), "Turn schedule on", True, True,
                    html.P("Pick a topic first.", className="muted"), True, True)
        p = load_profile(pid)
        ps = plan_status(p)
        plan = latest_plan(pid)
        has_plan = plan is not None and plan.fingerprint == p.fingerprint and ps != "rejected"
        head = [html.Button("Change with the assistant", id="edit-profile", className="btn",
                            title="Open the topic assistant to change this profile in plain words")]
        return (*kids, *classes, *styles, head, plan_editor(p, plan, ps), not has_plan, not has_plan, not has_plan,
                not has_plan, "Replace with a new AI plan" if has_plan else "Make a plan", schedule_view(p, ps),
                "Turn schedule off" if p.schedule_on else "Turn schedule on", ps != "approved", ps != "approved",
                digest_view(p), False, False)

    @app.callback(Output("pick-profile", "data", allow_duplicate=True), Output("adding", "data", allow_duplicate=True),
                  Input({"type": "profile-row", "id": ALL}, "n_clicks"), prevent_initial_call=True)
    def pick_from_table(_clicks):
        """A click on a row of Your topics opens that topic below."""
        trig = ctx.triggered_id
        # Redrawing the table adds rows with n_clicks=0, which also fires this; only a real click counts.
        if not isinstance(trig, dict) or not ctx.triggered[0]["value"]:
            return no_update, no_update
        return trig["id"], False

    @app.callback(Output("topic-workspace", "style"), Output("add-topic-card", "style"),
                  Output("workspace-title", "children"), Output("clone-profile", "style"),
                  Output("delete-profile", "style"), Output("add-topic-doc", "style"),
                  Input("pick-profile", "data"), Input("adding", "data"), Input("tick", "data"))
    def show_workspace(pid, adding, _tick):
        """The step-by-step flow shows only for an open topic or while adding one; otherwise Add a topic."""
        work, add, title, tools, doc = workspace_view(pid, adding)
        return work, add, title, tools, tools, doc

    @app.callback(Output("pick-profile", "data", allow_duplicate=True), Output("adding", "data", allow_duplicate=True),
                  Output("step", "data", allow_duplicate=True),
                  Input("close-topic", "n_clicks"), prevent_initial_call=True)
    def close_topic(n):
        return (None, False, None) if n else (no_update, no_update, no_update)

    @app.callback(Output({"type": "profile-row", "id": ALL}, "className"),
                  Input("pick-profile", "data"), Input("profile-table", "children"),
                  State({"type": "profile-row", "id": ALL}, "id"))
    def mark_picked_row(pid, _table, row_ids):
        return ["pick-row selected" if r["id"] == pid else "pick-row" for r in row_ids]

    @app.callback(Output("step", "data"), [Input(f"wf-{i}", "n_clicks") for i in range(len(STEPS))],
                  Input("pick-profile", "data"), prevent_initial_call=True)
    def choose_step(*args):
        trig = ctx.triggered_id
        if isinstance(trig, str) and trig.startswith("wf-"):
            if not ctx.triggered[0]["value"]:
                return no_update
            return int(trig.split("-")[1])
        return None  # a new profile picked: open its next step

    plan_edits = [State({"type": "plan-terms", "source": ALL}, "id"), State({"type": "plan-terms", "source": ALL}, "value"),
                  State({"type": "plan-quals", "source": ALL}, "id"), State({"type": "plan-quals", "source": ALL}, "value"),
                  State({"type": "plan-feeds", "i": ALL}, "value")]

    @app.callback(Output("plan-result", "children"), Output("tick", "data"), Output("step", "data", allow_duplicate=True),
                  Output("profile-table", "children"),
                  Input("make-plan", "n_clicks"), Input("approve-plan", "n_clicks"), Input("discard-edits", "n_clicks"),
                  State("pick-profile", "data"), State("tick", "data"), *plan_edits, prevent_initial_call=True)
    def plan_actions(_m, _a, _d, pid, tick, t_ids, t_vals, q_ids, q_vals, f_vals):
        trig = ctx.triggered_id
        if not pid:
            return html.Span("Pick a topic first.", className="warn"), no_update, no_update, no_update
        try:
            if trig == "make-plan":
                plan = make_plan(load_profile(pid))
                msg = html.Span(f"Plan made with {len(plan.queries)} source queries. Check the terms below, edit any "
                                "you like, then click Approve plan.", className="ok")
                return msg, tick + 1, 1, profile_table()
            if trig == "discard-edits":
                return html.Span("Edits discarded.", className="muted"), tick + 1, 1, no_update
            queries, feeds = collect_edits(t_ids, t_vals, q_ids, q_vals, f_vals)
            ok, msg, notes = approve_with_edits(pid, queries, feeds)
            if not ok:  # refused or nothing to do: keep the boxes as they are and stay on the plan
                return msg, no_update, no_update, no_update
            # Approved: open step 3 to confirm the schedule, unless some edits were not kept (show the plan).
            return msg, tick + 1, 1 if notes else 2, profile_table()
        except (FileNotFoundError, ValueError, KeyError) as exc:
            return html.Span(str(exc), className="bad"), no_update, no_update, no_update

    def _trial_plan(pid, t_ids, t_vals, q_ids, q_vals, f_vals):
        """The plan as shown in the boxes, edits included, not saved. Returns (profile, plan, notes) or an error."""
        p = load_profile(pid)
        plan = latest_plan(pid)
        if plan is None or plan.fingerprint != p.fingerprint:
            return None, None, None, "Make a plan first."
        trial = plan.model_copy(deep=True)
        queries, feeds = collect_edits(t_ids, t_vals, q_ids, q_vals, f_vals)
        try:
            notes = apply_edits(trial, p, queries, feeds)
        except ValueError as exc:
            return None, None, None, f"Cannot dry run: {exc}"
        return p, trial, notes, None

    @app.callback(Output("dry-confirm", "style"), Output("dry-confirm-text", "children"),
                  Output("dry-pending", "data"),
                  Input("dry-run", "n_clicks"), Input("dry-run-all", "n_clicks"), Input("dry-confirm-cancel", "n_clicks"),
                  State("pick-profile", "data"), *plan_edits, prevent_initial_call=True)
    def ask_dry_run(n, n_all, _cancel, pid, *edits):
        """Dry run and Dry run all first show what will happen and ask to confirm."""
        hidden = {"display": "none"}
        trig = ctx.triggered_id
        if trig == "dry-confirm-cancel" or not pid or not ctx.triggered[0]["value"]:
            return hidden, None, None
        p, trial, notes, error = _trial_plan(pid, *edits)
        if error:
            return {}, html.Span(error, className="warn"), None
        rerun_all = trig == "dry-run-all"
        return {}, confirm_text(p, trial, notes, rerun_all), {"all": rerun_all}

    @app.callback(Output("dry-view", "children"), Output("dry-tick", "disabled"),
                  Output("dry-confirm", "style", allow_duplicate=True), Output("dry-pending", "data", allow_duplicate=True),
                  Output("dry-refresh", "style"),
                  Input("dry-confirm-go", "n_clicks"), State("dry-pending", "data"), State("pick-profile", "data"),
                  *plan_edits, prevent_initial_call=True)
    def start_dry_run(n, pending, pid, *edits):
        """Start the confirmed dry run, with the plan as shown in the boxes (edits included, not saved)."""
        from ... import dry_run as dr

        hidden = {"display": "none"}
        if not n or not pid or pending is None:
            return no_update, no_update, hidden, None, no_update
        p, trial, notes, error = _trial_plan(pid, *edits)
        if error:
            return html.Span(error, className="warn"), True, hidden, None, hidden
        progress = dr.start(p, trial, warnings=notes, rerun_all=bool(pending.get("all")))
        running = progress.status == "running"
        return dry_view(progress), not running, hidden, None, ({} if running else hidden)

    @app.callback(Output("dry-view", "children", allow_duplicate=True),
                  Output("dry-tick", "disabled", allow_duplicate=True),
                  Output("dry-refresh", "style", allow_duplicate=True),
                  Input("dry-tick", "n_intervals"), Input("dry-refresh", "n_clicks"), State("pick-profile", "data"),
                  prevent_initial_call=True)
    def poll_dry_run(_n, _refresh, pid):
        """Every second while a dry run is going, or on Refresh: show its latest progress."""
        from ... import dry_run as dr

        d = dr.latest(pid) if pid else None
        if d is None:
            return no_update, True, {"display": "none"}
        running = d.status == "running"
        return dry_view(d), not running, ({} if running else {"display": "none"})

    @app.callback(Output("dry-view", "children", allow_duplicate=True),
                  Output("plan-result", "children", allow_duplicate=True),
                  Output("dry-tick", "disabled", allow_duplicate=True),
                  Output("dry-refresh", "style", allow_duplicate=True),
                  Output("dry-confirm", "style", allow_duplicate=True), Output("dry-pending", "data", allow_duplicate=True),
                  Input("pick-profile", "data"), prevent_initial_call=True)
    def clear_dry_run(pid):
        """Show the picked profile's dry run; keep polling if it is still going (e.g. after switching back)."""
        from ... import dry_run as dr

        d = dr.latest(pid) if pid else None
        running = d is not None and d.status == "running"
        return dry_view(d), None, not running, ({} if running else {"display": "none"}), {"display": "none"}, None

    @app.callback(Output("action-result", "children"), Output("tick", "data", allow_duplicate=True),
                  Output("profile-table", "children", allow_duplicate=True),
                  Output("run-started", "data", allow_duplicate=True),
                  Input("toggle-schedule", "n_clicks"), Input("run-now", "n_clicks"),
                  State("pick-profile", "data"), State("tick", "data"), prevent_initial_call=True)
    def run_actions(_t, _r, pid, tick):
        trig = ctx.triggered_id
        if not pid:
            return html.Span("Pick a topic first.", className="warn"), no_update, no_update, no_update
        try:
            p = load_profile(pid)
            if plan_status(p) != "approved":
                return html.Span("Approve the plan first (step 2).", className="warn"), no_update, no_update, no_update
            started = no_update
            if trig == "toggle-schedule":
                p = set_schedule(pid, not p.schedule_on)
                msg = html.Span(f"Schedule turned {'on' if p.schedule_on else 'off'}.", className="ok")
            else:
                if missing_required_keys():
                    return (html.Span(f"Set these keys on the Settings page first: {', '.join(missing_required_keys())}.",
                                      className="warn"), no_update, no_update, no_update)
                busy = active_run(pid)
                started = start_run(pid).run_id
                msg = html.Span(["Run started. ", dcc.Link("Watch it on the Runs page", href="/runs"),
                                 " (it waits for the current run to finish)." if busy else "."], className="ok")
            return msg, tick + 1, profile_table(), started
        except (FileNotFoundError, ValueError) as exc:
            return html.Span(str(exc), className="bad"), no_update, no_update, no_update

    @app.callback(Output("action-result", "children", allow_duplicate=True), Output("tick", "data", allow_duplicate=True),
                  Input("cadence-pick", "value"), Input("cadence-days", "value"), State("pick-profile", "data"),
                  State("tick", "data"), prevent_initial_call=True)
    def pick_cadence(cadence, days, pid, tick):
        return cadence_picked(pid, cadence, days, tick)

    @app.callback(Output("delete-confirm", "style"), Output("delete-confirm-text", "children"),
                  Output("delete-confirm-phrase", "value"),
                  Input("delete-profile", "n_clicks"), Input("delete-confirm-cancel", "n_clicks"),
                  Input("pick-profile", "data"), prevent_initial_call=True)
    def ask_delete(_d, _c, pid):
        """Delete first says what it will remove and asks for the typed phrase; Cancel or opening another topic hides
        it. The box starts empty each time."""
        hide = ({"display": "none"}, no_update, "")
        if ctx.triggered_id != "delete-profile" or not ctx.triggered[0]["value"] or not pid:
            return hide
        try:
            return {}, delete_question(load_profile(pid)), ""
        except (FileNotFoundError, ValueError) as exc:
            return {}, html.Span(str(exc), className="bad"), ""

    @app.callback(Output("delete-confirm-go", "disabled"), Input("delete-confirm-phrase", "value"))
    def phrase_typed(typed):
        return not delete_phrase_ok(typed)

    @app.callback(Output("delete-confirm", "style", allow_duplicate=True),
                  Output("topics-flash", "children", allow_duplicate=True),
                  Output("profile-table", "children", allow_duplicate=True),
                  Output("pick-profile", "data", allow_duplicate=True), Output("tick", "data", allow_duplicate=True),
                  Output("adding", "data", allow_duplicate=True),
                  Input("delete-confirm-go", "n_clicks"), State("pick-profile", "data"), State("tick", "data"),
                  State("delete-confirm-phrase", "value"), prevent_initial_call=True)
    def do_delete(n, pid, tick, typed):
        out = delete_confirmed(n, pid, tick, typed)
        return *out, (False if out[3] is None else no_update)  # closed: not adding either

    @app.callback(Output("plan-result", "children", allow_duplicate=True),
                  Output("profile-table", "children", allow_duplicate=True),
                  Output("pick-profile", "data", allow_duplicate=True), Output("tick", "data", allow_duplicate=True),
                  Input("clone-profile", "n_clicks"), State("pick-profile", "data"), State("tick", "data"),
                  prevent_initial_call=True)
    def do_clone(n, pid, tick):
        return clone_clicked(n, pid, tick)

    @app.callback(Output("action-result", "children", allow_duplicate=True),
                  Output("tick", "data", allow_duplicate=True), Output("run-started", "data", allow_duplicate=True),
                  Input({"type": "resume-last", "run": ALL}, "n_clicks"), State("tick", "data"),
                  prevent_initial_call=True)
    def resume_last(_clicks, tick):
        from ...runner import CannotResume, resume_run

        trig, clicks = ctx.triggered_id, ctx.triggered[0]["value"] if ctx.triggered else None
        if not clicks or not isinstance(trig, dict):
            return no_update, no_update, no_update
        try:
            run = resume_run(trig["run"])
        except CannotResume as exc:
            return html.Span(str(exc), className="warn"), no_update, no_update
        return (html.Span([f"Resuming as run {run.run_id}; sources the failed run already searched are skipped. ",
                           dcc.Link("Watch it on the Runs page", href="/runs"), "."], className="ok"),
                (tick or 0) + 1, run.run_id)

    # Tell Runs tabs open in other windows that a run started, so they refresh at once and fast (runs.RUN_STARTED_JS).
    app.clientside_callback(
        """
        function(runId) {
            if (runId) { try { localStorage.setItem('horizonscan-run-started', runId + '@' + Date.now()); } catch (e) {} }
            return window.dash_clientside.no_update;
        }
        """,
        Output("run-started-sink", "data"), Input("run-started", "data"), prevent_initial_call=True)

    @app.callback(Output("pick-profile", "data", allow_duplicate=True), Output("chat-store", "data", allow_duplicate=True),
                  Output("chat-log", "children", allow_duplicate=True), Output("draft-yaml", "value", allow_duplicate=True),
                  Output("step", "data", allow_duplicate=True), Output("overwrite", "value", allow_duplicate=True),
                  Output("adding", "data", allow_duplicate=True),
                  Output("notify-pick", "children", allow_duplicate=True),
                  Input("new-profile", "n_clicks"), prevent_initial_call=True)
    def new_profile(n):
        """Add a topic: open the step-by-step flow at step 1 with an empty draft (load_picked clears the rest)."""
        if not n:
            return (no_update,) * 8
        return (None, {"messages": [], "calls": 0, "draft": ""}, chat_view([]), "", 0, [], True,
                notify_pick_children(get_default_recipient()))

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
            log.push(div('msg assistant thinking', [div('who', 'Topic assistant'),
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
                  Output("chat-send", "disabled"), Output("notify-pick", "children", allow_duplicate=True),
                  Input("chat-send", "n_clicks"), Input("chat-reset", "n_clicks"),
                  State("chat-input", "value"), State("chat-store", "data"),
                  State("notify-choice", "value"), State("notify-other", "value"), prevent_initial_call=True)
    def chat(_s, _r, text, data, choice, other):
        return (*chat_turn(ctx.triggered_id, text, data, choice, other), stale_pick(choice, other))

    @app.callback(Output("notify-other", "disabled"), Input("notify-choice", "value"))
    def notify_other_box(choice):
        return choice == "default"

    @app.callback(Output("draft-yaml", "value", allow_duplicate=True),
                  Output("chat-notes", "children", allow_duplicate=True), Input("notify-choice", "value"),
                  Input("notify-other", "value"), State("draft-yaml", "value"), prevent_initial_call=True)
    def notify_into_draft(choice, other, text):
        return notify_draft_update(choice, other, text)

    @app.callback(Output("draft-yaml", "value", allow_duplicate=True), Output("chat-store", "data", allow_duplicate=True),
                  Output("chat-log", "children", allow_duplicate=True), Output("make-tabs", "value"),
                  Output("overwrite", "value", allow_duplicate=True), Output("assist-open", "data", allow_duplicate=True),
                  Output("notify-pick", "children", allow_duplicate=True),
                  Input("edit-profile", "n_clicks"), State("pick-profile", "data"), State("draft-yaml", "value"),
                  prevent_initial_call=True)
    def edit(n, pid, current):
        """Open the assistant on the picked profile (the button is redrawn, so check it was pressed).

        It starts from the YAML in the box, so edits made by hand are kept when they still pass the check.
        """
        from ... import profile_assistant as pa

        if not n or not pid:
            return (no_update,) * 7
        res = profile_check(current or "")
        base = res.profile if res.ok and res.profile.id == pid else load_profile(pid)
        state = pa.start_from(base)
        choice, other = notify_pick_for(base.notify)  # the topic's own address, not the default
        return state.draft_yaml, {"messages": state.messages, "calls": 0, "draft": state.draft_yaml}, \
            chat_view(state.messages), "chat", ["yes"], True, notify_pick_children(get_default_recipient(), choice, other)

    @app.callback(Output("draft-yaml", "value", allow_duplicate=True), Output("draft-saved", "data"),
                  Output("overwrite", "value", allow_duplicate=True), Output("assist-open", "data"),
                  Output("save-draft-result", "children", allow_duplicate=True),
                  Output("just-saved", "data", allow_duplicate=True),
                  Input("pick-profile", "data"), State("just-saved", "data"), prevent_initial_call=True)
    def load_picked(pid, just_saved):
        """Picking a profile puts its YAML in the box, ready to edit; no profile clears the box for a new one.

        The last save message is cleared, except when Save itself picked the profile it just saved (once).
        """
        return picked_editor(pid, just_saved)

    @app.callback(Output("new-profile-tools", "style"), Output("draft-title", "children"),
                  Output("draft-hint", "children"), Output("overwrite-wrap", "style"),
                  Output("save-draft", "children"), Input("pick-profile", "data"), Input("assist-open", "data"))
    def mode(pid, assist):
        valid = bool(pid) and pid in {p.id for p in list_profiles()[0]}
        return editor_mode(pid if valid else None, bool(assist))

    @app.callback(Output("draft-yaml", "value", allow_duplicate=True), Input("form-to-draft", "n_clicks"),
                  State("f-id", "value"), State("f-name", "value"), State("f-scope", "value"),
                  State("f-include", "value"), State("f-exclude", "value"), State("f-sources", "value"),
                  State("f-feeds", "value"), State("f-window", "value"), State("f-cadence", "value"),
                  State("f-notify", "value"), State("f-cadence-days", "value"), prevent_initial_call=True)
    def form_draft(_n, pid, name, scope, inc, exc, sources, feeds, window, cadence, notify, days):
        split = lambda s: [x.strip() for x in (s or "").split(",") if x.strip()]  # noqa: E731
        data = {"id": (pid or "").strip(), "name": (name or "").strip(), "scope": (scope or "").strip(),
                "include": split(inc), "exclude": split(exc), "sources": sources or [],
                "feeds": [f.strip() for f in (feeds or "").splitlines() if f.strip()],
                "first_run_window_days": window, "cadence": cadence,
                **({"cadence_days": _days(days)} if cadence == "custom" else {}),
                "notify": (notify or "").strip() or None, "schedule_on": True}
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)

    @app.callback(Output("draft-check", "children"), Input("check-draft", "n_clicks"), Input("draft-yaml", "value"),
                  Input("draft-saved", "data"), prevent_initial_call=True)
    def check(_n, text, saved):
        return _check_view(text, saved)

    @app.callback(Output("save-draft-result", "children"), Output("profile-table", "children", allow_duplicate=True),
                  Output("pick-profile", "data"),
                  Output("draft-yaml", "value", allow_duplicate=True), Output("draft-saved", "data", allow_duplicate=True),
                  Output("tick", "data", allow_duplicate=True), Output("just-saved", "data"),
                  Output("adding", "data", allow_duplicate=True),
                  Input("save-draft", "n_clicks"), State("draft-yaml", "value"), State("overwrite", "value"),
                  State("pick-profile", "data"), State("tick", "data"), prevent_initial_call=True)
    def save(_n, text, overwrite, picked, tick):
        msg, res = save_outcome(text, overwrite, picked)
        if res is None:
            return msg, no_update, no_update, no_update, no_update, no_update, no_update, no_update
        saved = to_yaml(res.profile)
        # The new topic is open now, so the page is no longer adding one (Delete or Close later closes the card).
        return msg, profile_table(), res.profile.id, saved, saved, (tick or 0) + 1, res.profile.id, False
