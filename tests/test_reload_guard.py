"""A page loaded from an older version of the app reloads itself instead of failing on every refresh."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1] / "src/horizonscan/web/assets/reload_guard.js"


def test_every_response_carries_the_build_even_a_failed_stale_update():
    from horizonscan.web.app import build_id, create_app

    app = create_app(start_scheduler=False)
    c = app.server.test_client()
    build = build_id(app)
    assert len(build) == 12
    assert c.get("/_dash-layout").headers["X-HorizonScan-Build"] == build
    # What an old Runs tab sent after PR #10: an update for a callback that no longer exists.
    stale = {"output": "..runs-live.children...runs-history.children..",
             "outputs": [{"id": "runs-live", "property": "children"}, {"id": "runs-history", "property": "children"}],
             "inputs": [{"id": "runs-poll", "property": "n_intervals", "value": 3}], "changedPropIds": []}
    r = c.post("/_dash-update-component", json=stale)
    assert r.status_code >= 400 and r.headers["X-HorizonScan-Build"] == build


def test_build_changes_when_the_callbacks_change():
    from dash import Input, Output

    from horizonscan.web.app import build_id, create_app

    a, b = create_app(start_scheduler=False), create_app(start_scheduler=False)
    assert build_id(a) == build_id(b)  # same code, same build: no reload after a plain restart
    c = create_app(start_scheduler=False)
    c.callback(Output("x-new", "children"), Input("x-in", "value"))(lambda v: v)
    assert build_id(c) != build_id(a)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the page's JavaScript")
def test_page_reloads_once_when_the_server_build_changes():
    js = f"""
    let reloads = 0, builds = ['A', 'A', 'B', 'B', 'B'], store = {{}};
    global.sessionStorage = {{getItem: k => (k in store ? store[k] : null), setItem: (k, v) => {{ store[k] = v; }}}};
    global.window = {{location: {{reload: () => {{ reloads += 1; }}}}}};
    window.fetch = () => Promise.resolve({{headers: {{get: () => builds.shift()}}}});
    window.sessionStorage = global.sessionStorage;
    {GUARD.read_text()}
    (async () => {{
      const seen = [];
      for (let i = 0; i < 5; i++) {{ await window.fetch('/x'); seen.push(reloads); }}
      console.log(JSON.stringify(seen));
    }})();
    """
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [0, 0, 1, 1, 1]  # first response is the page's own build; one reload for B, not more
