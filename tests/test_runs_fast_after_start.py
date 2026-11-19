"""An idle Runs tab refreshes at once, and fast, when Run now or Resume starts a run (maybe in another window)."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from helpers import approve, make_profile, new_run

from horizonscan.web.pages import runs


def _call(fn, trigger, *args):
    from dash._callback_context import context_value
    from dash._utils import AttributeDict

    token = context_value.set(AttributeDict(triggered_inputs=[{"prop_id": f"{trigger}.n_clicks", "value": 1}]))
    try:
        return fn(*args)
    finally:
        context_value.reset(token)


def test_run_now_reports_the_started_run(keys, monkeypatch):
    from horizonscan.web import app as webapp
    from horizonscan.web.pages import profiles

    p = make_profile()
    approve(p)
    started = new_run(p)
    monkeypatch.setattr(profiles, "start_run", lambda pid: started)
    app = webapp.create_app(start_scheduler=False)
    cb = next(v for v in app.callback_map.values()
              if any(i["id"] == "run-now" for i in v["inputs"]))["callback"].__wrapped__
    *_, signal = _call(cb, "run-now", None, 1, p.id, 0)
    assert signal == started.run_id
    *_, signal = _call(cb, "toggle-schedule", 1, None, p.id, 0)  # not a run: no signal
    from dash import no_update

    assert signal is no_update
    scripts = " ".join(app._inline_scripts)
    assert "localStorage.setItem('horizonscan-run-started'" in scripts


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to run the page's JavaScript")
def test_idle_runs_tab_switches_to_fast_when_a_run_starts():
    js = f"""
    const nu = 'NO_UPDATE';
    global.window = {{dash_clientside: {{no_update: nu}}}};
    let store = {{'horizonscan-run-started': 'old@1'}};
    global.localStorage = {{getItem: k => (k in store ? store[k] : null)}};
    const el = {{}};
    global.document = {{getElementById: id => (id === 'runs-poll-fast' ? el : null)}};
    const f = {runs.RUN_STARTED_JS.strip()};
    const out = [];
    out.push(f(1, 3000, 4));                       // page opened: remember what is there
    out.push(f(2, 3000, 4));                       // nothing new
    store['horizonscan-run-started'] = 'r1@2';     // Run now, in any window
    out.push(f(3, 3000, 4));                       // refresh now (n_intervals + 1) at the fast rate
    out.push(f(4, 3000, 5));                       // and only once per start
    console.log(JSON.stringify(out));
    """
    res = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
    nu = ["NO_UPDATE", "NO_UPDATE"]
    assert json.loads(res.stdout) == [nu, nu, [3000, 5], nu]
