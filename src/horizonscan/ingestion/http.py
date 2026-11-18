"""HTTP helpers: API calls with retries, and the polite-fetch policy for web pages.

Polite fetch (plan section 6, "Rules for the build"): follow robots.txt, send a
clear user agent, wait at least 2 seconds between requests to the same site, fetch
at most 50 pages per site per run, and never fetch the same URL twice.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import threading
import time
import zlib
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from ..config import get_config, redact
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan.http")


class SourceError(RuntimeError):
    """A source call failed. The worker records the source as failed and moves on."""


def user_agent() -> str:
    return get_config().polite_fetch["user_agent"]


_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            timeout=float(get_config().polite_fetch["timeout_seconds"]),
            headers={"User-Agent": user_agent()},
            follow_redirects=True,
        )
    return _client


def get(url: str, *, params: dict | None = None, headers: dict | None = None, retries: int = 3,
        backoff: float = 2.0) -> httpx.Response:
    """GET an API endpoint, retrying 429 and 5xx. Raises SourceError on failure."""
    last: str = ""
    for attempt in range(retries + 1):
        try:
            resp = client().get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            last = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code < 400:
                return resp
            last = f"HTTP {resp.status_code}"
            if resp.status_code not in (429, 500, 502, 503, 504):
                break
            retry_after = resp.headers.get("retry-after")
            if retry_after and retry_after.isdigit():
                time.sleep(min(int(retry_after), 60))
                continue
        if attempt < retries:
            time.sleep(backoff * (2 ** attempt))
    raise SourceError(redact(f"{url.split('?')[0]}: {last}"))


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
        self._lock = threading.Lock()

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
        with self._lock:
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
