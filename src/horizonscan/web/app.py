"""The local Dash web app: the only interface the user needs. Bound to 127.0.0.1.

Pages: Summary, Profiles, Review, Runs, Evaluation, Tools, and Settings at the bottom. Until the two required keys
are set, the first-run setup replaces every page except Evaluation and Tools (review only). The scheduler runs inside
this process. The user picks profiles, runs and digests from lists and never types an ID.
"""
from __future__ import annotations

from pathlib import Path

import importlib

import dash
import numpy  # noqa: F401 - see below
from dash import Input, Output, dcc, html
from flask import abort, send_file

from ..config import load_env
from ..schemas import Digest, Run
from ..storage import get_storage
from .pages import digests, evaluation, profiles, review, runs, setup, tools, welcome

# numpy is imported here, once, before the server starts its request threads. Otherwise the first import can
# happen lazily in one thread (a dry run, an embedding) while plotly, drawing a chart in another request, finds the
# half-loaded module in sys.modules (plotly checks sys.modules without importing) and fails with "partially
# initialized module 'numpy' has no attribute 'ndarray'". plotly checks pandas and PIL.Image the same way, and
# pandas is loaded lazily too (by `datasets`, for the Arena source), so both are loaded up front as well when
# installed ("partially initialized module 'pandas' has no attribute 'NaT'").
PLOTLY_CHECKED_MODULES = ("pandas", "PIL.Image")
for _name in PLOTLY_CHECKED_MODULES:
    try:
        importlib.import_module(_name)
    except ImportError:  # optional: plotly simply skips a module that is not installed
        pass

PAGES = [  # in sidebar order; the last one (Settings) sits at the bottom
    ("/", "Summary", digests),
    ("/profiles", "Topics", profiles),
    ("/review", "Review", review),
    ("/runs", "Runs", runs),
    ("/evaluation", "Evaluation", evaluation),
    ("/tools", "Tools", tools),
    ("/settings", "Settings", setup),
]
ALIASES = {"/summary": "/", "/digests": "/", "/setup": "/settings"}  # older links (e.g. in sent emails) still work
# Pages that work without API keys: a reviewer can replay and inspect the committed evaluation from a fresh clone.
REVIEW_PAGES = ("/evaluation", "/tools")


def build_id(app: dash.Dash) -> str:
    """A short hash of every callback's outputs, inputs and states: changes when a page's callback list would."""
    cached = getattr(app, "_hs_build_id", None)
    if cached is None:
        import hashlib
        import json

        shape = sorted(json.dumps([cb.get("output"), cb.get("inputs"), cb.get("state")], sort_keys=True, default=str)
                       for cb in app._callback_list)
        cached = app._hs_build_id = hashlib.sha256("\n".join(shape).encode()).hexdigest()[:12]
    return cached


def create_app(start_scheduler: bool = True) -> dash.Dash:
    load_env()
    app = dash.Dash(__name__, title="HorizonScan", suppress_callback_exceptions=True,
                    assets_folder=str(Path(__file__).parent / "assets"), update_title=None)
    app.layout = html.Div(className="shell", children=[
        dcc.Location(id="url"),
        html.Nav(className="nav", id="nav"),
        html.Main(className="main", id="page"),
    ])

    @app.callback(Output("nav", "children"), Output("page", "children"), Input("url", "pathname"),
                  Input("url", "search"))
    def route(path, search):
        path = ALIASES.get(path or "/", path or "/")
        brand = html.Div(className="brand", children=["HorizonScan", html.Small("research horizon scanning")])
        if welcome.needed():  # first run (or a required key was removed): the setup flow replaces every page
            if path in REVIEW_PAGES:  # except the review-only pages, reached from the setup's "Just review" link
                links = [brand, *[dcc.Link(name, href=href, className="active" if path == href else "")
                                  for href, name, _ in PAGES if href in REVIEW_PAGES],
                         html.Div(className="nav-bottom", children=[dcc.Link("Set up keys", href="/")])]
                mod = next(m for href, _, m in PAGES if href == path)
                return links, [html.Div(className="notice", children=welcome.REVIEW_NOTE), mod.layout(search or "")]
            return [brand], welcome.layout()
        link = lambda href, name: dcc.Link(name, href=href, className="active" if path == href else "")  # noqa: E731
        links = [brand]
        links += [link(href, name) for href, name, _ in PAGES[:-1]]
        links += [html.Div(className="nav-bottom", children=[link(PAGES[-1][0], PAGES[-1][1])])]
        for href, _, mod in PAGES:
            if path == href:
                return links, mod.layout(search or "")
        return links, html.Div([html.H1("Not found"), dcc.Link("Back to Summary", href="/")])

    for _, _, mod in PAGES:
        mod.register(app)
    welcome.register(app)

    server = app.server

    # Pages from an older version reload themselves (assets/reload_guard.js). A page keeps the callback list it
    # loaded with; after a restart on new code its updates name callbacks that no longer exist (KeyError,
    # IndexError on every refresh). Every response carries the version of the callbacks the server has.
    @server.after_request
    def stamp_version(response):
        response.headers["X-HorizonScan-Build"] = build_id(app)
        return response

    @server.route("/report/<run_id>")
    def report(run_id: str):
        digest = next(iter(get_storage().find(Digest, run_id=run_id)), None)
        run = get_storage().get(Run, run_id)
        if run is None:
            abort(404)
        if digest and digest.report_path:
            path = Path(digest.report_path)
        else:  # a run that failed before its digest still writes a report
            from ..digest.render import digest_dir

            path = digest_dir(run.profile_id, run) / "report.html"
        if not path.exists():
            abort(404)
        return send_file(path)

    @server.route("/digest-file/<digest_id>")
    def digest_file(digest_id: str):
        digest = get_storage().get(Digest, digest_id)
        if digest is None or not digest.markdown_path or not Path(digest.markdown_path).exists():
            abort(404)
        return send_file(digest.markdown_path, mimetype="text/markdown", as_attachment=True,
                         download_name=f"{digest.profile_id}-{digest.run_id}.md")

    if start_scheduler:
        from ..scheduler import start_scheduler as _start

        _start()
    return app
