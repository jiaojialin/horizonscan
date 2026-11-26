"""Tools: small utilities. Chunk lookup shows a chunk's full text and metadata from its ID."""
from __future__ import annotations

from dash import Input, Output, State, dcc, html

from .evaluation import chunk_view

ANY = ""  # the topic choice that searches every evaluation topic


def layout(_search: str = ""):
    from ...evaluation import eval_topic_ids

    topics = [{"label": "Any topic", "value": ANY}] + [{"label": t, "value": t} for t in eval_topic_ids()]
    return html.Div([
        html.H1("Tools"),
        html.P("Small utilities for checking evaluation results.", className="lede"),
        html.Div(className="card", children=[
            html.H2("Look up a chunk", style={"marginTop": 0}),
            html.P("Enter a chunk ID, such as arena:text@2026-11-19#5, to see its full text and metadata. It looks in "
                   "the evaluation's run workspaces (they also hold chunks from follow-up searches), then in the "
                   "frozen snapshot.", className="muted"),
            html.Div(className="row", children=[
                dcc.Input(id="tools-chunk-id", type="text", placeholder="Chunk ID", className="grow",
                          debounce=False, maxLength=300),
                dcc.Dropdown(id="tools-chunk-topic", options=topics, value=ANY, clearable=False,
                             style={"minWidth": "220px"}),
                html.Button("Look up", id="tools-chunk-go", className="btn primary")]),
            html.Div(id="tools-chunk-result", style={"marginTop": "12px"})]),
    ])


def lookup(cid: str | None, topic: str | None) -> list:
    from ...evaluation import find_chunk

    cid = (cid or "").strip()
    if not cid:
        return [html.P("Enter a chunk ID.", className="muted")]
    topic = topic if isinstance(topic, str) else ANY
    where = f"topic {topic}'s run workspace" if topic else "any evaluation run workspace"
    return chunk_view(cid, find_chunk(cid, topic or None), f"This chunk is in neither {where} nor the snapshot.",
                      text_id="tools-chunk-text")


def register(app):
    @app.callback(Output("tools-chunk-result", "children"), Input("tools-chunk-go", "n_clicks"),
                  Input("tools-chunk-id", "n_submit"), State("tools-chunk-id", "value"),
                  State("tools-chunk-topic", "value"), prevent_initial_call=True)
    def look_up(_clicks, _submit, cid, topic):
        return lookup(cid, topic)
