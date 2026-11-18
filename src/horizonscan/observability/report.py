"""Per-run HTML report, saved next to each digest.

Item counts per source, LLM calls and tokens, Critic scores, pruned branches, failures,
alerts, and any preference weights that changed.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from jinja2 import Environment, select_autoescape
from markupsafe import Markup

from ..schemas import Alert, Branch, Digest, Run, TraceRecord
from .tot import REPORT_CSS as TOT_CSS
from .tot import tot_html, tot_tree
from ..storage import Storage

TEMPLATE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Run report {{ run.run_id }}</title>
<style>
:root{--bg:#fbfaf7;--fg:#1f2328;--muted:#6b7280;--line:#e5e2da;--accent:#2f5d8a;--bad:#b42318;--ok:#2e7d32}
@media (prefers-color-scheme: dark){:root{--bg:#16181c;--fg:#e8e6e1;--muted:#9aa0a6;--line:#2c3036;--accent:#8ab4f8;--bad:#f28b82;--ok:#81c995}}
body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;max-width:1000px;margin:0 auto;padding:16px}
h1{font-size:1.4rem}h2{font-size:1.1rem;margin-top:1.6rem;border-bottom:1px solid var(--line)}
table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{border-bottom:1px solid var(--line);padding:4px 6px;text-align:left;vertical-align:top}
.muted{color:var(--muted)}.bad{color:var(--bad)}.ok{color:var(--ok)}code{font-size:.85em}
.tiles{display:flex;flex-wrap:wrap;gap:12px}.tile{border:1px solid var(--line);border-radius:8px;padding:8px 12px;min-width:120px}
.tile b{display:block;font-size:1.3rem}
{{ tot_css }}</style></head><body>
<h1>Run report · {{ profile_name }}</h1>
<p class="muted">Run {{ run.run_id }} · mode {{ run.mode }} · status <b>{{ run.status }}</b> · started {{ run.started_at.strftime('%Y-%m-%d %H:%M') }} UTC
{% if run.window_start %} · window {{ run.window_start.strftime('%Y-%m-%d') }} to {{ run.window_end.strftime('%Y-%m-%d') }}{% endif %}</p>
<div class="tiles">
<div class="tile"><b>{{ run.llm_calls }}</b>LLM calls</div>
<div class="tile"><b>{{ "{:,}".format(run.tokens) }}</b>tokens</div>
<div class="tile"><b>{{ synthesis_calls }}</b>synthesis calls</div>
<div class="tile"><b>{{ runtime }}</b>run time</div>
<div class="tile"><b>{{ nodes|length }}</b>ToT nodes</div>
</div>
<h2>Items per source</h2>
<table><tr><th>Source</th><th>Items</th></tr>
{% for s, n in run.item_counts.items() %}<tr><td>{{ s }}</td><td>{{ n }}</td></tr>{% endfor %}
{% for s in run.failed_sources %}<tr><td>{{ s }}</td><td class="bad">failed or skipped</td></tr>{% endfor %}
</table>
<h2>LLM calls by role</h2>
<table><tr><th>Role</th><th>Calls</th><th>Tokens in</th><th>Tokens out</th><th>Latency (s)</th></tr>
{% for role, r in roles.items() %}<tr><td>{{ role }}</td><td>{{ r.calls }}</td><td>{{ r.tin }}</td><td>{{ r.tout }}</td><td>{{ "%.1f"|format(r.ms/1000) }}</td></tr>{% endfor %}
</table>
<h2>Tree-of-Thought search</h2>
{{ tot_tree }}
<h3>Every branch</h3>
<table><tr><th>Depth</th><th>Node</th><th>Factuality</th><th>Completeness</th><th>Flow</th><th>Total</th><th>Status</th><th>Reason</th></tr>
{% for n in nodes %}<tr><td>{{ n.depth }}</td><td><code>{{ n.node_id }}</code></td>
<td>{{ n.scores.get('factuality','') }}</td><td>{{ n.scores.get('completeness','') }}</td><td>{{ n.scores.get('logical_flow','') }}</td>
<td>{{ n.total_score if n.total_score is not none else '' }}</td>
<td class="{{ 'ok' if n.status=='selected' else ('bad' if n.status=='pruned' else '') }}">{{ n.status }}</td><td>{{ n.prune_reason or '' }}</td></tr>{% endfor %}
</table>
{% if digest %}<h2>Digest</h2><p>Status <b>{{ digest.status }}</b> · {{ digest.claim_ids|length }} claims ·
{{ digest.themes|length }} themes{% if digest.dropped_themes %} · dropped: {{ digest.dropped_themes|join(', ') }}{% endif %}</p>{% endif %}
<h2>Alerts</h2>
{% if alerts %}<table><tr><th>Kind</th><th>Message</th></tr>
{% for a in alerts %}<tr><td>{{ a.kind }}</td><td>{{ a.message }}</td></tr>{% endfor %}</table>{% else %}<p class="muted">None.</p>{% endif %}
<h2>Preference weights that changed</h2>
{% if weight_changes %}<table><tr><th>Kind</th><th>Key</th><th>From</th><th>To</th></tr>
{% for w in weight_changes %}<tr><td>{{ w.kind }}</td><td>{{ w.key }}</td><td>{{ w.from }}</td><td>{{ w.to }}</td></tr>{% endfor %}</table>
{% else %}<p class="muted">None.</p>{% endif %}
<h2>Stage trace</h2>
<table><tr><th>Step</th><th>Agent</th><th>ms</th><th>Detail</th></tr>
{% for t in traces %}<tr><td>{{ t.step }}</td><td>{{ t.agent }}</td><td>{{ t.latency_ms }}</td>
<td>{{ t.detail or '' }}{% if t.error %} <span class="bad">{{ t.error }}</span>{% endif %}</td></tr>{% endfor %}
</table></body></html>"""


def write_report(run: Run, storage: Storage, profile_name: str, path: str | Path,
                 weight_changes: list[dict] | None = None) -> Path:
    traces = sorted(storage.find(TraceRecord, run_id=run.run_id), key=lambda t: t.created_at)
    roles: dict[str, dict] = defaultdict(lambda: {"calls": 0, "tin": 0, "tout": 0, "ms": 0})
    for t in traces:
        if t.model:
            r = roles[t.agent]
            r["calls"] += 1
            r["tin"] += t.tokens_in
            r["tout"] += t.tokens_out
            r["ms"] += t.latency_ms
    synthesis = sum(r["calls"] for k, r in roles.items() if k in ("thought_generator", "critic"))
    nodes = sorted(storage.find(Branch, run_id=run.run_id), key=lambda n: (n.depth, n.created_at))
    digests = storage.find(Digest, run_id=run.run_id)
    runtime = ""
    if run.ended_at:
        secs = int((run.ended_at - run.started_at).total_seconds())
        runtime = f"{secs // 60}m {secs % 60}s"
    env = Environment(autoescape=select_autoescape(["html"]))
    html = env.from_string(TEMPLATE).render(
        run=run, profile_name=profile_name, roles=dict(roles), synthesis_calls=synthesis, nodes=nodes,
        digest=digests[0] if digests else None, alerts=storage.find(Alert, run_id=run.run_id),
        weight_changes=weight_changes or [], traces=[t for t in traces if not t.model], runtime=runtime,
        tot_tree=Markup(tot_html(tot_tree(run.run_id, storage))), tot_css=Markup(TOT_CSS),
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
