"""Notifier: one email per run to the address in the profile, over any SMTP account.

The subject names the profile and the outcome. Without SMTP settings the notice is
logged instead and the web app still lists the run. This module is the only place
that sends email, so a hosted version can swap SMTP for a mail API.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from ..config import get_config, get_secret, redact, smtp_configured
from ..observability.alerts import alerts_for
from ..schemas import Digest, Run
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan.email")

OUTCOME = {
    "delivered": "Digest ready",
    "held_for_review": "Needs review",
    "fallback": "Unverified fallback",
    "no_new_findings": "No new findings",
    "failed": "Run failed",
}


def app_link(path: str) -> str:
    w = get_config().web
    return f"http://{w['host']}:{w['port']}{path}"


def compose(profile_name: str, run: Run, digest: Digest | None, storage: Storage) -> tuple[str, str]:
    status = digest.status if digest and digest.status != "rejected" else run.status
    outcome = OUTCOME.get(status, status)
    subject = f"[HorizonScan] {profile_name}: {outcome}"
    lines = [f"Profile: {profile_name}", f"Run: {run.run_id}", f"Outcome: {outcome}", ""]
    alerts = alerts_for(run.run_id, storage)
    if status == "delivered" and digest:
        lines += ["Executive summary:", digest.summary or "(none)", "", "Themes:"]
        lines += [f"- {t.label} ({t.size} items, {'new' if t.is_new else f'{t.growth:+d}'})" for t in digest.themes]
    elif status == "held_for_review":
        from ..schemas import ReviewCase

        cases = storage.find(ReviewCase, run_id=run.run_id)
        lines += ["The digest is held until you decide on the Review page.", "Triggers:"]
        lines += [f"- {c.trigger}: {c.summary}" for c in cases if c.decision is None]
    elif status == "fallback" and digest:
        lines += ["No draft passed the checks. Unverified summary of the top items:", ""]
        why = [a.message for a in alerts if a.kind in ("fallback", "budget_hit", "schema_failure")]
        if why:
            lines += ["Why: " + "; ".join(why[:3]), ""]
        lines += [f"- {i['title']} ({i['url']})" for i in digest.fallback_items]
    elif status == "no_new_findings":
        counts = ", ".join(f"{k}: {v}" for k, v in run.item_counts.items()) or "none"
        lines += [f"Sources that ran and items returned: {counts}"]
    elif status == "failed":
        lines += [f"Failed at stage '{run.stage}': {run.error or ''}"]
    if run.failed_sources:
        lines += ["", f"Sources that failed or were skipped: {', '.join(run.failed_sources)}"]
    other = [a for a in alerts if a.kind in ("source_failure", "budget_hit", "schema_failure", "unconfirmed_plan")]
    if other:
        lines += ["", "Alerts:"] + [f"- {a.kind}: {a.message}" for a in other[:10]]
    if digest:
        lines += ["", f"Open in the web app (this computer only): {app_link('/digests?digest=' + digest.digest_id)}"]
        if digest.markdown_path:
            lines.append(f"File: {digest.markdown_path}")
    return subject, redact("\n".join(lines))


def send(to: str | None, subject: str, body: str) -> str:
    """Send one email. Returns 'sent', 'skipped' or an error message (never raises)."""
    if not to:
        log.info("no notify address; email skipped: %s", subject)
        return "skipped: no address"
    if not smtp_configured():
        log.info("SMTP not set up; email skipped: %s", subject)
        return "skipped: SMTP not set up"
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, get_secret("SMTP_FROM"), to
    msg.set_content(body)
    host, port = get_secret("SMTP_HOST"), int(get_secret("SMTP_PORT") or 587)
    user, password = get_secret("SMTP_USER"), get_secret("SMTP_PASSWORD")
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30)
        else:
            server = smtplib.SMTP(host, port, timeout=30)
            server.starttls(context=ssl.create_default_context())
        with server:
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return "sent"
    except (smtplib.SMTPException, OSError) as exc:
        return "error: " + redact(str(exc))[:200]


def send_for_run(run_id: str, storage: Storage | None = None) -> str:
    from ..observability.alerts import alert
    from ..profiles import load_profile

    storage = storage or get_storage()
    run = storage.get(Run, run_id)
    if run is None:
        return "skipped: no run"
    digests = storage.find(Digest, run_id=run_id)
    digest = digests[0] if digests else None
    try:
        profile = load_profile(run.profile_id)
        name, to = profile.name, profile.notify
    except (FileNotFoundError, ValueError):
        name, to = run.profile_id, None
    subject, body = compose(name, run, digest, storage)
    result = send(to, subject, body)
    if result.startswith("error"):
        alert(run_id, "email", f"email failed: {result}", storage)
    log.info("email %s: %s", subject, result)
    return result
