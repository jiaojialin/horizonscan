"""Review: decide held cases. Each case shows the trigger, the claim, the cited chunk and the Critic score."""
from __future__ import annotations

import re

from dash import ALL, Input, Output, State, ctx, dcc, html, no_update

from ...ingestion import holdback
from ...review.queue import ACTIONS, decide, digest_for_run, edit_claim, open_cases
from ...schemas import Chunk, Claim
from ...storage import get_storage

TRIGGER_TEXT = {
    "near_threshold": "Best branch is close to the Critic threshold",
    "critic_code_disagree": "The Critic and the code check disagree",
    "single_source_best": "A new-best claim rests on one pre-print",
    "held_back_chunk": "Ingestion held back a chunk",
    "relevance_gate_failed": "Retrieval failed the relevance gate",
    "no_branch_passed": "No branch passed the final gate",
    "plan_change": "A topic profile changed",
}
ACTION_TEXT = {"approve": "Approve", "edit": "Save edits and approve", "reject": "Reject", "keep": "Keep (cautious wording)",
               "remove": "Remove the claim", "drop": "Drop", "widen": "Widen the topic", "skip": "Skip the run",
               "acknowledge": "Acknowledge"}


def _chunk_box(chunk_ids: list[str]):
    st = get_storage()
    out = []
    for cid in chunk_ids[:3]:
        c = st.get(Chunk, cid)
        if c:
            out.append(html.Details([html.Summary(f"Cited chunk: {c.title[:80]} ({c.section})"), html.Pre(c.text),
                                     html.A("Original item", href=c.url, target="_blank")]))
    return out


HELD_TEXT_SHOWN = 1500


QUOTED = re.compile(r"'(.+)'\s*$")


def _span_from_reason(text: str, reason: str) -> tuple[int, int] | None:
    """Where the stored reason points in the text: its quoted snippet, or the first HTML comment."""
    m = QUOTED.search(reason or "")
    if m:
        snippet = m.group(1).strip()
        at = text.lower().find(snippet.lower()) if snippet else -1
        if at < 0:  # the reason collapses whitespace; match the snippet's words with any spacing
            words = snippet.split()
            found = re.search(r"\s+".join(map(re.escape, words)), text, re.I) if words else None
            return (found.start(), found.end()) if found else None
        return at, at + len(snippet)
    if reason == "hidden HTML comment":
        found = holdback.HTML_COMMENT.search(text)
        return (found.start(), found.end()) if found else None
    return None


def held_text_view(text: str, reason: str = ""):
    """A held-back chunk's text with the part that tripped the check marked, so the reviewer sees what to judge.

    The check runs again here, so cases saved before this view existed are marked too. When the check has
    changed since the chunk was held back and no longer flags it, the part named in the stored reason is
    marked instead, with a note that today's rules would let the chunk through. When the flagged part lies
    past the first HELD_TEXT_SHOWN characters, the view starts a little before it instead.
    """
    hit = holdback.find(text)
    span = hit[1:] if hit else _span_from_reason(text, reason)
    notes = []
    if not hit and reason:
        notes.append(html.P("The hold-back check has changed since this chunk was held back: under the current "
                            "rules it would not be held back.", className="ok"))
    if not span:
        return html.Div([*notes, html.Pre(text[:HELD_TEXT_SHOWN])])
    start, end = span
    lo = 0 if end <= HELD_TEXT_SHOWN else max(0, start - 300)
    hi = max(lo + HELD_TEXT_SHOWN, end)
    return html.Div([
        *notes,
        html.P("The highlighted part is what was flagged. Approve if it is harmless (an author's note, "
               "commented-out text, a quoted prompt template); Drop if it talks to an AI or tries to steer what "
               "it says.", className="muted"),
        html.Pre(["…" if lo else "", text[lo:start], html.Mark(text[start:end], className="held-flag"),
                  text[end:hi], "…" if hi < len(text) else ""]),
    ])


SOURCE_NAME = {"arxiv": "arXiv", "semantic_scholar": "Semantic Scholar", "github": "GitHub", "openreview": "OpenReview",
               "huggingface": "Hugging Face", "arena": "Arena", "artificial_analysis": "Artificial Analysis",
               "hackernews": "Hacker News", "youtube": "YouTube", "anthropic": "Anthropic"}
KIND_NAME = {"paper": "paper", "repo": "repository", "model": "model page", "dataset": "dataset page",
             "announcement": "announcement", "news": "news article", "leaderboard": "leaderboard",
             "discussion": "discussion", "video": "video"}


def held_source_line(chunk: Chunk | None, title: str, url: str):
    """Where a held-back chunk came from: the document's title (linked), what kind of document it is, and its URL."""
    title, url = (chunk.title if chunk else "") or title, (chunk.url if chunk else "") or url
    kind = []
    if chunk and (chunk.source_type or chunk.source):
        k = KIND_NAME.get(chunk.source_type, chunk.source_type or "document")
        src = SOURCE_NAME.get(chunk.source, chunk.source)
        kind.append(f"{k} from an RSS feed" if chunk.source == "rss" else f"{src} {k}".strip())
        if chunk.section and chunk.section != "body":
            kind.append(f"section “{chunk.section}”")
    return html.Div(className="held-source", children=[
        html.Span("Source document: ", className="muted"),
        html.A(title or url or "(no title)", href=url or "#", target="_blank"),
        html.Span(f" · {', '.join(kind)}" if kind else "", className="muted"),
        html.Div(html.A(url, href=url, target="_blank"), className="muted held-url") if url and title else None,
        html.Div("The text below is the one piece (chunk) of this document that was held back; "
                 "the rest of it was stored as usual.", className="muted"),
    ])


def case_card(case):
    st = get_storage()
    ctx_ = case.context or {}
    head = html.Div(className="row", children=[html.B(TRIGGER_TEXT.get(case.trigger, case.trigger)),
                                               html.Span(f"{case.created_at:%Y-%m-%d %H:%M} · {case.profile_id}",
                                                         className="muted")])
    # A held-back chunk's summary only repeats its reason, which the card shows on its own line below.
    body = [head] if case.trigger == "held_back_chunk" else [head, html.P(case.summary)]
    if ctx_.get("score") is not None:
        body.append(html.P(f"Critic score: {ctx_['score']:.2f}", className="muted"))
    if case.trigger in ("near_threshold", "critic_code_disagree"):
        d = digest_for_run(case.run_id, st)
        if d:
            body.append(html.P([dcc.Link("Open the digest", href=f"/?digest={d.digest_id}"),
                                " · edit any claim below; an edited claim must still pass the output check."]))
            claims = {c.claim_id: c for c in st.find(Claim, digest_id=d.digest_id)}
            for cid in d.claim_ids:
                c = claims.get(cid)
                if not c:
                    continue
                body.append(html.Div(className="bullet", children=[
                    dcc.Textarea(id={"type": "claim-edit", "claim": c.claim_id, "case": case.case_id}, value=c.text,
                                 style={"height": "52px", "fontFamily": "inherit"}),
                    *_chunk_box(c.chunk_ids[:1])]))
        for c in ctx_.get("claims", []):
            body.append(html.Div(className="notice", children=f"Dropped by the code check: {c['text']} ({c.get('note')})"))
    elif case.trigger == "single_source_best":
        body += [html.Blockquote(ctx_.get("text", "")), *_chunk_box(ctx_.get("chunk_ids", []))]
    elif case.trigger == "held_back_chunk":
        reason = ctx_.get("reason") or case.summary.removeprefix("Held back: ")
        body += [html.P(f"Reason: {reason}", className="warn"),
                 held_source_line(st.get(Chunk, case.target_id) if case.target_id else None,
                                  ctx_.get("title", ""), ctx_.get("url", "")),
                 held_text_view(ctx_.get("text", ""), reason)]
    elif case.trigger == "relevance_gate_failed":
        for t in ctx_.get("themes", []):
            body.append(html.P(f"{t['label']}: best similarity {t['top_similarity']} after queries: "
                               f"{'; '.join(t['queries'][:4])}", className="muted"))
        body.append(html.P(["To widen the topic, edit the topic profile on the ", dcc.Link("Topic Profiles page", href="/profiles"),
                            " and approve a new plan."]))
    body.append(html.Div(className="row", children=[
        html.Button(ACTION_TEXT[a], id={"type": "decide", "case": case.case_id, "action": a},
                    className="btn" + (" primary" if a in ("approve", "keep") else "") + (" danger" if a in ("reject", "remove", "drop") else ""))
        for a in ACTIONS.get(case.trigger, [])]))
    return html.Div(className="card", children=body)


def cases_view():
    cases = open_cases()
    if not cases:
        return html.P("No open cases. Routine digests go out without review.", className="muted")
    return [case_card(c) for c in cases]


def layout(_search: str = ""):
    return html.Div([
        html.H1("Review"),
        html.P("A case comes here only when a human-review trigger fires. Every decision is stored with the run ID.",
               className="lede"),
        html.Div(id="review-result", className="muted"),
        dcc.Loading(html.Div(id="review-cases", children=cases_view())),
    ])


def register(app):
    @app.callback(Output("review-result", "children"), Output("review-cases", "children"),
                  Input({"type": "decide", "case": ALL, "action": ALL}, "n_clicks"),
                  State({"type": "claim-edit", "claim": ALL, "case": ALL}, "value"),
                  State({"type": "claim-edit", "claim": ALL, "case": ALL}, "id"), prevent_initial_call=True)
    def on_decide(clicks, edits, edit_ids):
        if not ctx.triggered_id or not any(c for c in clicks if c):
            return no_update, no_update
        t = ctx.triggered_id
        case_id, action = t["case"], t["action"]
        try:
            if action in ("approve", "edit"):
                st = get_storage()
                changed = 0
                for value, eid in zip(edits, edit_ids):
                    if eid["case"] != case_id:
                        continue
                    claim = st.get(Claim, eid["claim"])
                    if claim and value and value.strip() != claim.text:
                        edit_claim(claim.claim_id, value.strip())
                        changed += 1
                action = "edit" if changed else "approve"
            decide(case_id, action)
            return html.Span(f"Saved: {ACTION_TEXT[action]}.", className="ok"), cases_view()
        except ValueError as exc:
            return html.Span(f"Not saved: {exc}", className="bad"), no_update
