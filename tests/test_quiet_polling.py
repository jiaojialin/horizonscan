"""Quiet logs while idle: no access-log line per request, slow refreshes when nothing runs, numpy loaded up front."""
from __future__ import annotations

import logging
import subprocess
import sys

from helpers import make_profile, new_run

from horizonscan.storage import get_storage


def _interval(layout, id_):
    def walk(node):
        if getattr(node, "id", None) == id_:
            return node
        kids = getattr(node, "children", None)
        for k in kids if isinstance(kids, list) else [kids] if kids is not None else []:
            if (found := walk(k)) is not None:
                return found
        return None

    return walk(layout).interval


def test_runs_page_refreshes_slowly_when_nothing_runs(cfg):
    from horizonscan.web.pages import runs

    cfg["run"]["progress_poll_seconds"], cfg["run"]["idle_poll_seconds"] = 3, 30
    assert _interval(runs.layout(), "runs-poll") == 30_000
    get_storage().put(new_run(make_profile()))  # a running run
    assert _interval(runs.layout(), "runs-poll") == 3_000


def test_evaluation_page_refreshes_slowly_when_nothing_runs(cfg):
    from horizonscan.web.pages import evaluation

    cfg["run"]["idle_poll_seconds"] = 30
    assert _interval(evaluation.layout(), "ev-poll") == 30_000


def test_werkzeug_request_lines_are_not_logged():
    from horizonscan import cli

    try:
        cli.main(["--help"])
    except SystemExit:
        pass
    assert logging.getLogger("werkzeug").getEffectiveLevel() >= logging.WARNING


def test_web_app_loads_numpy_before_serving():
    """plotly reads numpy from sys.modules without importing it; a half-loaded numpy there broke the charts."""
    code = ("import sys, horizonscan.web.app; np = sys.modules.get('numpy'); "
            "assert np is not None and hasattr(np, 'ndarray')")
    subprocess.run([sys.executable, "-c", code], check=True, env=None)


def test_web_app_loads_what_plotly_checks_before_serving():
    """plotly also reads pandas and PIL.Image from sys.modules; a half-loaded pandas broke a callback ('NaT')."""
    code = ("import importlib.util as u, sys, horizonscan.web.app\n"
            "for name, attr in (('pandas', 'NaT'), ('PIL.Image', 'Image')):\n"
            "    if u.find_spec(name.split('.')[0]) is None: continue\n"
            "    m = sys.modules.get(name)\n"
            "    assert m is not None and hasattr(m, attr), name")
    subprocess.run([sys.executable, "-c", code], check=True, env=None)
