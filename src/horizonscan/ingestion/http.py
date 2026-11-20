"""HTTP helpers: API calls with retries, and the polite-fetch policy for web pages.

Polite fetch (plan section 6, "Rules for the build"): follow robots.txt, send a
clear user agent, wait at least 2 seconds between requests to the same site, fetch
at most 50 pages per site per run, and never fetch the same URL twice.
"""
from __future__ import annotations

import base64
import contextvars
import hashlib
import json
import logging
import os
import random
import threading
import time
import zlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from filelock import FileLock

from ..config import get_config, redact
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan.http")


class SourceError(RuntimeError):
    """A source call failed. The worker records the source as failed and moves on.

    `overload` is True for failures that mean the service is overloaded or unreachable (429, 5xx,
    timeouts, connection errors); those count toward a circuit breaker, while a 404 does not.
    """

    def __init__(self, message: str, status: int | None = None, overload: bool = False):
        super().__init__(message)
        self.status = status
        self.overload = overload


RETRY_STATUS = (429, 500, 502, 503, 504)


def user_agent() -> str:
    return get_config().polite_fetch["user_agent"]


_client: httpx.Client | None = None
_client_lock = threading.Lock()


def client() -> httpx.Client:
    """One shared HTTP client (httpx clients are thread-safe; sources are searched in parallel)."""
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(
                timeout=float(get_config().polite_fetch["timeout_seconds"]),
                headers={"User-Agent": user_agent()},
                follow_redirects=True,
            )
    return _client


def retry_after_seconds(value: str | None) -> float | None:
    """Retry-After as seconds, from either form: delta-seconds or an HTTP date."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def backoff_delay(attempt: int, base: float | None = None, cap: float | None = None) -> float:
    """Exponential backoff with equal jitter: half of min(cap, base * 2**attempt) is a fixed wait,
    the other half is random.

    The fixed half makes the minimum wait grow with each retry, so an overloaded service is never
    retried within a fraction of a second; the random half keeps clients that failed together from
    retrying together.
    """
    cfg = get_config().http
    base = float(cfg["backoff_base_seconds"] if base is None else base)
    cap = float(cfg["backoff_max_seconds"] if cap is None else cap)
    step = min(cap, base * (2 ** attempt))
    return step / 2 + random.uniform(0, step / 2)


# A dry run sets this to a list to see what each source sends. Query parameters that look like secrets
# are masked; headers (where most keys go) are never recorded.
REQUEST_LOG: contextvars.ContextVar[list | None] = contextvars.ContextVar("request_log", default=None)
SECRET_PARAM = ("key", "token", "secret", "password", "auth")


# A run or dry run sets this, per source thread, to a function that shows a short live note on that source's row:
# waiting for the service's turn, waiting for the reply, a retry and how long it waits. Notes never hold
# parameters or headers, so no key can reach them.
PROGRESS: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar("progress", default=None)


def report(note: str) -> None:
    """Show a live note for the current source, if a run or dry run is watching. Never raises."""
    show = PROGRESS.get()
    if show is None:
        return
    try:
        show(note)
    except Exception:  # noqa: BLE001 - a progress note must never break a request
        log.debug("progress note failed", exc_info=True)


def log_request(url: str, params: dict | None = None, kind: str = "api") -> None:
    sink = REQUEST_LOG.get()
    if sink is None or len(sink) >= 200:
        return
    shown = {k: ("•••" if any(x in k.lower() for x in SECRET_PARAM) else redact(str(v)))
             for k, v in (params or {}).items()}
    sink.append({"url": redact(url.split("?")[0]), "params": shown, "kind": kind})


def get(url: str, *, params: dict | None = None, headers: dict | None = None, retries: int | None = None,
        backoff: float | None = None, limiter: "RateLimiter | None" = None, timeout: float | None = None,
        wait_after_timeout: float = 0.0) -> httpx.Response:
    """GET an API endpoint, retrying 429, 5xx, timeouts and connection errors.

    Waits follow the server's Retry-After when it sends one (capped), else exponential backoff with
    full jitter. With a limiter, every attempt (retries too) first waits for the service's spacing.
    `timeout` replaces the shared client's read timeout for this request. After a timeout the server may still
    be working on the abandoned request, so the retry waits at least `wait_after_timeout` seconds: sent sooner, it
    would overlap that request, and services that allow one request at a time answer it with 429.
    Raises SourceError on failure.
    """
    cfg = get_config().http
    retries = int(cfg["max_retries"] if retries is None else retries)
    max_after = float(cfg["retry_after_max_seconds"])
    last, status, overload = "", None, False
    log_request(url, params)
    host = httpx.URL(url).host
    for attempt in range(retries + 1):
        wait = None
        tries = f" (attempt {attempt + 1} of {retries + 1})" if attempt else ""
        if limiter is not None:
            report(f"waiting its turn at {host}: one request every {limiter.interval:g} s{tries}")
            limiter.acquire()
        report(f"request sent to {host}, waiting for the reply{tries}")
        try:
            extra = {"timeout": timeout} if timeout is not None else {}
            resp = client().get(url, params=params, headers=headers, **extra)
        except httpx.HTTPError as exc:
            last, status, overload = f"{type(exc).__name__}: {exc}", None, True
            kind = type(exc).__name__  # the note names only the error type, never its text
            if isinstance(exc, httpx.TimeoutException) and wait_after_timeout:
                wait = float(wait_after_timeout)
                if limiter is not None:
                    # Every later request to this service (this run's next search, other processes) waits too,
                    # also after the last attempt, when this call raises instead of sleeping.
                    limiter.hold(wait)
        else:
            if resp.status_code < 400:
                return resp
            last, status = f"HTTP {resp.status_code}", resp.status_code
            if resp.status_code == 410:
                last += " (Gone: the service retired this API address; HorizonScan needs an update for it)"
            overload = resp.status_code in RETRY_STATUS
            if not overload:
                break
            after = retry_after_seconds(resp.headers.get("retry-after"))
            if after is not None:
                wait = min(after, max_after)
        if attempt < retries:
            delay = backoff_delay(attempt, base=backoff)
            if wait is not None:  # Retry-After, or the minimum wait after a timeout (whichever applies)
                delay = wait if status is not None else max(wait, delay)
            log.info("retry %s in %.1fs after %s", url.split("?")[0], delay, last)
            what = f"{host} answered HTTP {status}" if status is not None else f"no answer from {host} ({kind})"
            report(f"{what}; trying again in {delay:.0f} s (attempt {attempt + 2} of {retries + 1})")
            time.sleep(delay)
    raise SourceError(redact(f"{url.split('?')[0]}: {last}"), status=status, overload=overload)


class RateLimiter:
    """At most one request per `interval` seconds for a service, across every HorizonScan process.

    Runs for different profiles are separate processes, so the spacing is kept in a file guarded by
    a file lock instead of in memory.
    """

    def __init__(self, name: str, interval: float):
        from ..config import data_dir

        d = data_dir() / "ratelimit"
        d.mkdir(parents=True, exist_ok=True)
        self.interval = float(interval)
        self.stamp = d / f"{name}.last"
        self.lock = FileLock(str(d / f"{name}.lock"))

    def acquire(self) -> float:
        """Block until the next request may go. Returns the seconds waited."""
        with self.lock:
            try:
                last = float(self.stamp.read_text())
            except (OSError, ValueError):
                last = 0.0
            wait = max(0.0, last + self.interval - time.time())
            if wait:
                time.sleep(wait)
            self.stamp.write_text(repr(time.time()))
            return wait

    def hold(self, seconds: float) -> None:
        """No request for `seconds` from now, in any process (never shortens a hold already in place)."""
        with self.lock:
            try:
                last = float(self.stamp.read_text())
            except (OSError, ValueError):
                last = 0.0
            # acquire() lets the next request go at last + interval.
            self.stamp.write_text(repr(max(last, time.time() + float(seconds) - self.interval)))


class CircuitBreaker:
    """Stops calling a service after repeated overload failures, for a cooldown, across runs.

    The state is a small file in the data folder (beside the rate-limit stamps), guarded by a file lock, so every
    run, dry run and app process sees it. Dry runs work in a throwaway database, and their failures must count too.
    A run or dry run that starts during the cooldown skips the service at once and names it as a failed source
    instead of adding load.
    """

    def __init__(self, name: str, threshold: int, cooldown_seconds: float):
        from ..config import data_dir

        d = data_dir() / "ratelimit"
        d.mkdir(parents=True, exist_ok=True)
        self.name = name
        self.threshold = int(threshold)
        self.cooldown = float(cooldown_seconds)
        self.path = d / f"{name}.breaker.json"
        self.lock = FileLock(str(d / f"{name}.breaker.lock"))

    def _state(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, state: dict) -> None:
        """Atomic: written to a temporary file, then renamed over the old one, so no reader sees a partial file."""
        if not state:
            self.path.unlink(missing_ok=True)
            return
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(state))
        os.replace(tmp, self.path)

    def check(self) -> None:
        with self.lock:
            open_until = float(self._state().get("open_until") or 0)
        if open_until > time.time():
            until = datetime.fromtimestamp(open_until, tz=timezone.utc).astimezone().strftime("%H:%M")
            raise SourceError(f"{self.name}: paused after repeated overload errors (429, 5xx or no answer), "
                              f"until {until}, to let it recover", overload=False)

    def success(self) -> None:
        with self.lock:
            if self._state():
                self._save({})

    def failure(self, exc: SourceError) -> None:
        if not exc.overload:
            return
        with self.lock:
            failures = int(self._state().get("failures") or 0) + 1
            st: dict = {"failures": failures}
            if failures >= self.threshold:
                st["open_until"] = time.time() + self.cooldown
                log.warning("%s: circuit open for %.0f s after %d overload failures", self.name, self.cooldown,
                            failures)
            self._save(st)


def get_json(url: str, **kw: Any) -> Any:
    return get(url, **kw).json()


class PoliteFetcher:
    """Fetches web pages (not APIs) under the polite-fetch policy."""

    def __init__(self, storage: Storage | None = None, run_id: str | None = None):
        cfg = get_config().polite_fetch
        self.delay = float(cfg["min_delay_seconds"])
        self.max_pages = int(cfg["max_pages_per_site"])
        self.storage = storage or get_storage()
        self.run_id = run_id
        self._last: dict[str, float] = {}
        self._count: dict[str, int] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self._lock = threading.Lock()  # guards the per-site lock table
        self._host_locks: dict[str, threading.Lock] = {}

    def _host_lock(self, host: str) -> threading.Lock:
        """One lock per site: the delay between two fetches of one site holds, while sources searched in
        parallel fetch from different sites without waiting on each other."""
        with self._lock:
            return self._host_locks.setdefault(host, threading.Lock())

    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlparse(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = RobotFileParser()
            try:
                resp = client().get(base + "/robots.txt")
                if resp.status_code >= 400:
                    rp = None  # no robots.txt: allowed
                else:
                    rp.parse(resp.text.splitlines())
            except httpx.HTTPError:
                rp = None
            self._robots[base] = rp
        return self._robots[base]

    def allowed(self, url: str) -> bool:
        rp = self._robots_for(url)
        return True if rp is None else rp.can_fetch(user_agent(), url)

    def delay_for(self, url: str) -> float:
        """The policy minimum, or the site's robots.txt Crawl-delay when that is longer."""
        rp = self._robots_for(url)
        crawl = rp.crawl_delay(user_agent()) if rp is not None else None
        return max(self.delay, float(crawl or 0))

    @staticmethod
    def _seen_key(url: str) -> str:
        return "fetched:" + hashlib.sha256(url.encode()).hexdigest()[:24]

    def already_fetched(self, url: str) -> bool:
        return self.storage.kv_get(self._seen_key(url)) is not None

    def cached(self, url: str) -> str | None:
        """The page HTML from its one fetch, so another profile can read it without fetching again."""
        rec = self.storage.kv_get(self._seen_key(url)) or {}
        blob = rec.get("html_z")
        return zlib.decompress(base64.b64decode(blob)).decode("utf-8", "replace") if blob else None

    def fetch(self, url: str, *, allow_refetch: bool = False, binary: bool = False) -> str | bytes | None:
        """Return the page HTML (or bytes), or None when policy forbids it or it fails."""
        host = urlparse(url).netloc
        with self._host_lock(host):
            if not allow_refetch and self.already_fetched(url):
                page = None if binary else self.cached(url)
                log.info("%s %s: fetched before", "cached" if page else "skip", url)
                return page
            if self._count.get(host, 0) >= self.max_pages:
                log.info("skip %s: page cap for %s", url, host)
                return None
            if not self.allowed(url):
                log.info("skip %s: robots.txt disallows", url)
                return None
            wait = self._last.get(host, 0) + self.delay_for(url) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()
            self._count[host] = self._count.get(host, 0) + 1
        log_request(url, kind="page")
        try:
            resp = client().get(url)
        except httpx.HTTPError as exc:
            log.info("fetch failed %s: %s", url, exc)
            return None
        if not allow_refetch:
            rec = {"url": url, "status": resp.status_code, "run_id": self.run_id}
            if not binary and resp.status_code < 400:
                rec["html_z"] = base64.b64encode(zlib.compress(resp.text.encode("utf-8"), 6)).decode("ascii")
            self.storage.kv_set(self._seen_key(url), rec)
        if resp.status_code >= 400:
            return None
        return resp.content if binary else resp.text

    def fetch_index(self, url: str) -> str | None:
        """Index pages and sitemaps are read once per run, so they may be refetched across runs."""
        return self.fetch(url, allow_refetch=True)
