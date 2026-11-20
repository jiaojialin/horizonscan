"""Summary (digests): pick a profile and a digest; open citations; rate bullets and items."""
from __future__ import annotations

from urllib.parse import parse_qs

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...feedback.preferences import feed_removal_suggestions, record
from ...profiles import list_profiles
from ...schemas import Chunk, Claim, Digest, Feedback, Item
from ...storage import get_storage

RATINGS = [("relevant", "Relevant"), ("not_relevant", "Not relevant"), ("noise", "Noise")]


def _digest_options(profile_id: str | None):
    if not profile_id:
        return []
    ds = sorted((d for d in get_storage().find(Digest, profile_id=profile_id) if d.is_summary),
                key=lambda d: d.created_at, reverse=True)
    return [{"label": f"{d.created_at:%Y-%m-%d %H:%M} · {d.status}", "value": d.digest_id} for d in ds]


def _profiles_with_digests():
    """Topics that have at least one summary, newest summary first. Others have nothing to show here."""
    profiles, _ = list_profiles()
    newest: dict[str, object] = {}
    for d in get_storage().all(Digest):
        if not d.is_summary:
            continue  # a failed run made no summary
        if d.profile_id not in newest or d.created_at > newest[d.profile_id]:
            newest[d.profile_id] = d.created_at
    return sorted((p for p in profiles if p.id in newest), key=lambda p: newest[p.id], reverse=True)


def _fb_buttons(target_id: str, kind: str, rated: str | None):
    return html.Div(className="fb", children=[
        html.Button(label, id={"type": "fb", "target": target_id, "kind": kind, "rating": r},
                    className="btn small" + (" primary" if rated == r else ""))
        for r, label in RATINGS])


def render(digest_id: str | None):
    if not digest_id:
        return html.P("Pick a topic and a digest.", className="muted")
    st = get_storage()
    d = st.get(Digest, digest_id)
    if d is None:
        return html.P("Digest not found.", className="bad")
    claims = {c.claim_id: c for c in st.find(Claim, digest_id=d.digest_id)}
    claims = [claims[c] for c in d.claim_ids if c in claims]
    ratings = {f.target_id: f.rating for f in sorted(st.find(Feedback, run_id=d.run_id), key=lambda f: f.created_at)}
    order: list[str] = []

    def cites(chunk_ids):
        out = []
        for cid in chunk_ids:
            if cid not in order:
                order.append(cid)
            out.append(html.Button(f"{order.index(cid) + 1}", id={"type": "cite", "chunk": cid}, className="cite",
                                   title=cid))
        return out

    body = [html.Div(className="row", children=[
        html.H2(f"{d.created_at:%Y-%m-%d} · ", style={"margin": 0}),
        html.Span(d.status.replace("_", " "), className=f"status-{d.status}"),
        html.A("Run report", href=f"/report/{d.run_id}", target="_blank", className="btn small"),
        html.A("Download Markdown", href=f"/digest-file/{d.digest_id}", className="btn small")])]
    if d.failed_sources:
        body.append(html.Div(className="notice", children=f"Sources that failed or were skipped: {', '.join(d.failed_sources)}"))
    if d.status == "held_for_review":
        body.append(html.Div(className="notice", children=["Held for review. ", dcc.Link("Decide on the Review page", href="/review"), "."]))
    if d.unverified:
        body.append(html.Div(className="notice", children="Unverified fallback summary: no draft passed the checks."))
        body += [html.Div(className="bullet", children=[
            html.A(it["title"], href=it["url"], target="_blank"), html.Span(f" · {it['source']} · {it['published']}", className="muted"),
            html.P(it["abstract"][:500], className="muted")]) for it in d.fallback_items]
    summary = [c for c in claims if c.theme_id is None]
    if summary:
        body += [html.H3("Executive summary"), html.P([x for c in summary for x in [c.text + " ", *cites(c.chunk_ids), " "]])]
    if d.themes:
        body.append(html.H3("Themes"))
        body.append(html.Ul([html.Li([html.B(t.label), f": {t.size} items, ",
                                      "new theme" if t.is_new else f"{t.growth:+d} since the previous run",
                                      f". {d.theme_summaries.get(t.theme_id, '')}"]) for t in d.themes]))
    known = {t.theme_id for t in d.themes}
    groups = [(t.label, [c for c in claims if c.theme_id == t.theme_id]) for t in d.themes]
    groups.append(("Other updates", [c for c in claims if c.theme_id is not None and c.theme_id not in known]))
    for label, bullets in groups:
        if not bullets:
            continue
        body.append(html.H3(label))
        for c in bullets:
            flag = html.Span(" single source: verify", className="chip warn") if c.new_best_claim else None
            body.append(html.Div(className="bullet", children=[html.Span(c.text + " "), *cites(c.chunk_ids), flag,
                                                               _fb_buttons(c.claim_id, "claim", ratings.get(c.claim_id))]))
    if d.technology_map:
        items = {i.item_id: i for i in st.find(Item, item_id=[x for t in d.technology_map for x in t.item_ids])}
        body += [html.H3("Technology map"), html.Table(className="t", children=[
            html.Thead(html.Tr([html.Th("Name"), html.Th("Kind"), html.Th("Mentioned in")])),
            html.Tbody([html.Tr([html.Td(t.name), html.Td(t.kind), html.Td([
                html.Span([html.A(items[i].title[:60], href=items[i].url, target="_blank"), " "]) for i in t.item_ids if i in items])])
                for t in d.technology_map])])]
    if order:
        chunks = {c.chunk_id: c for c in st.find(Chunk, item_id=list({x.split("#")[0] for x in order}))}
        item_ids = list({chunks[c].item_id for c in order if c in chunks})
        items = {i.item_id: i for i in st.find(Item, item_id=item_ids)}
        body.append(html.H3("Linked items"))
        for iid in item_ids:
            it = items.get(iid)
            if not it:
                continue
            links = [l for l in it.linked_item_ids][:5]
            body.append(html.Div(className="bullet", children=[
                html.A(it.title, href=it.url, target="_blank"), html.Span(f" · {it.source}", className="muted"),
                html.Div([html.Span(l, className="chip") for l in links]) if links else None,
                _fb_buttons(it.item_id, "item", ratings.get(it.item_id))]))
    if d.dropped_themes:
        body.append(html.Div(className="notice", children=f"Dropped themes (no evidence passed the relevance gate): {', '.join(d.dropped_themes)}"))
    for n in d.notes:
        body.append(html.Div(n, className="muted"))
    suggestions = feed_removal_suggestions(d.profile_id)
    if suggestions:
        body.append(html.Div(className="notice", children=[
            "Several items from these feeds were flagged as noise. Consider removing them from the topic (a topic "
            "change needs a new plan approval): ", html.Ul([html.Li(f) for f in suggestions])]))
    return html.Div(body)


def _getting_started() -> list:
    """Summary is the first page: point a new user to Settings for keys, then to Profiles."""
    from ...config import missing_required_keys

    missing = missing_required_keys()
    if missing:
        return [html.Div(className="notice", children=[
            f"To get started, add your API keys ({', '.join(missing)}) on the ", dcc.Link("Settings", href="/settings"),
            " page, then make a topic on the ", dcc.Link("Topics", href="/profiles"), " page."])]
    return []


def layout(search: str = ""):
    q = parse_qs((search or "").lstrip("?"))
    digest_id = (q.get("digest") or [None])[0]
    profile_id = None
    if digest_id:
        d = get_storage().get(Digest, digest_id)
        profile_id = d.profile_id if d else None
    profiles = _profiles_with_digests()
    if profile_id is None and profiles:
        profile_id = profiles[0].id  # the one with the newest summary
    opts = _digest_options(profile_id)
    if digest_id is None and opts:
        digest_id = opts[0]["value"]
    return html.Div([
        dcc.Store(id="dg-current", data=digest_id),
        html.H1("Summary"),
        html.P("Each claim cites a chunk: click a number to see the cited text. Rate bullets and items; ratings "
               "change how the next run ranks results.", className="lede"),
        *_getting_started(),
        html.Div(className="row", children=[
            dcc.Dropdown(id="dg-profile", options=[{"label": p.name, "value": p.id} for p in profiles], value=profile_id,
                         placeholder="Topic", clearable=False, className="grow"),
            dcc.Dropdown(id="dg-digest", options=opts, value=digest_id, placeholder="Summary", clearable=False,
                         className="grow")]),
        html.Div(className="split", style={"marginTop": "14px"}, children=[
            html.Div(className="card", id="dg-body", children=render(digest_id) if profiles else html.P(
                ["No summaries yet. Run a topic on the ", dcc.Link("Topics", href="/profiles"),
                 " page; its summary shows up here."], className="muted")),
            html.Div(className="card sidepanel", children=[
                html.H3("Cited chunk", style={"marginTop": 0}), html.Div(id="dg-chunk", className="muted",
                                                                       children="Click a citation number."),
                html.Hr(), html.Label("Note for your next rating (optional)"),
                dcc.Input(id="dg-note", type="text"), html.Div(id="dg-fb-result", className="muted")]),
        ]),
    ])


def register(app):
    @app.callback(Output("dg-digest", "options"), Output("dg-digest", "value"), Input("dg-profile", "value"),
                  prevent_initial_call=True)
    def pick_profile(pid):
        opts = _digest_options(pid)
        return opts, (opts[0]["value"] if opts else None)

    @app.callback(Output("dg-body", "children"), Input("dg-digest", "value"), prevent_initial_call=True)
    def pick_digest(did):
        return render(did)

    @app.callback(Output("dg-chunk", "children"), Input({"type": "cite", "chunk": ALL}, "n_clicks"),
                  prevent_initial_call=True)
    def open_chunk(clicks):
        if not ctx.triggered_id or not any(clicks):
            return no_update
        cid = ctx.triggered_id["chunk"]
        c = get_storage().get(Chunk, cid)
        if c is None:
            return html.Span(f"{cid} is not a stored chunk.", className="bad")
        return html.Div([html.B(c.title), html.Div(f"{c.source} · {c.section} · "
                                                    f"{c.published_at:%Y-%m-%d}" if c.published_at else c.source,
                                                    className="muted"),
                         html.Pre(c.text), html.A("Open the original item", href=c.url, target="_blank"),
                         html.Div(html.Code(cid), className="muted")])

    @app.callback(Output("dg-fb-result", "children"), Output("dg-body", "children", allow_duplicate=True),
                  Input({"type": "fb", "target": ALL, "kind": ALL, "rating": ALL}, "n_clicks"),
                  State("dg-digest", "value"), State("dg-note", "value"), prevent_initial_call=True)
    def feedback(clicks, did, note):
        if not ctx.triggered_id or not any(c for c in clicks if c):
            return no_update, no_update
        t = ctx.triggered_id
        st = get_storage()
        d = st.get(Digest, did)
        if d is None:
            return "No digest.", no_update
        feed, theme = None, None
        if t["kind"] == "claim":
            claim = st.get(Claim, t["target"])
            theme = claim.theme_id if claim else None
            if claim and claim.chunk_ids:
                ch = st.get(Chunk, claim.chunk_ids[0])
                feed = (ch.feed or ch.source) if ch else None
        else:
            it = st.get(Item, t["target"])
            feed = (it.feed or it.source) if it else None
            ch = next(iter(st.find(Chunk, item_id=t["target"])), None)
            theme = ch.theme_id if ch else None
        record(d.run_id, d.profile_id, t["target"], t["rating"], source_feed=feed, theme_id=theme, note=note)
        return f"Saved: {t['rating'].replace('_', ' ')}. It applies before the next run of this topic.", render(did)
