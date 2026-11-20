"""One client per source, each through its official API, feed or sitemap. No scraping.

Every client turns a SourceQuery from the confirmed search plan into Items published
inside the time window. A client that fails raises SourceError; the worker names the
failed source in the digest and raises an alert.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from urllib.parse import quote, urlparse

import feedparser
from bs4 import BeautifulSoup

from ..config import get_config, get_secret
from ..schemas import Item, Profile, SearchPlan, SourceQuery
from ..storage import Storage, get_storage
from .http import CircuitBreaker, PoliteFetcher, RateLimiter, SourceError, get, get_json, log_request, report

log = logging.getLogger("horizonscan.sources")

ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5})(v\d+)?")


@dataclass
class HarvestContext:
    profile: Profile
    plan: SearchPlan
    window_start: datetime
    window_end: datetime
    run_id: str
    storage: Storage = field(default_factory=get_storage)
    fetcher: PoliteFetcher | None = None
    max_items: int = 40

    def query(self, source: str) -> SourceQuery:
        q = self.plan.query_for(source)
        if q is None or not q.terms:
            return SourceQuery(source=source, terms=list(self.profile.include) or [self.profile.name])
        return q

    def in_window(self, dt: datetime | None) -> bool:
        if dt is None:
            return False
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return self.window_start <= dt <= self.window_end + timedelta(days=1)

    def excluded(self, text: str) -> bool:
        low = text.lower()
        return any(x.lower() in low for x in self.profile.exclude)

    def matches(self, text: str, terms: Iterable[str] | None = None) -> bool:
        """Loose keyword match, used to filter broad feeds to the topic."""
        terms = list(terms or []) or self.profile.include
        low = text.lower()
        if self.excluded(text):
            return False
        return any(t.lower() in low for t in terms)


def parse_dt(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        if value > 1e11:  # milliseconds
            value = value / 1000
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, time.struct_time):
        return datetime(*value[:6], tzinfo=timezone.utc)
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None


def html_text(html: str, max_chars: int = 60000) -> str:
    """Main text of a fetched page. Drops scripts, styles, navigation and hidden elements."""
    from bs4 import Comment

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "form", "svg", "iframe"]):
        tag.decompose()
    # Hidden text is kept, marked, so the hold-back check can flag the chunk it lands in.
    hidden = []
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        if len(c.strip()) >= 20:
            hidden.append(f"<!-- {c.strip()[:500]} -->")
        c.extract()
    hidden_tags = []
    for tag in soup.select('[hidden], [style*="display:none"], [style*="display: none"], [style*="visibility:hidden"]'):
        hidden_tags.append(tag.get_text(" ", strip=True))
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    visible = " ".join(root.get_text(" ", strip=True).split())
    # Sites hide duplicate UI text for responsive layouts. Only text that is hidden and
    # nowhere visible is kept (marked) for the hold-back check.
    for txt in hidden_tags:
        norm = " ".join(txt.split())
        if len(norm) >= 40 and norm[:80] not in visible:
            hidden.append(f"<span hidden>{norm[:500]}</span>")
    parts = hidden
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "td"]):
        txt = el.get_text(" ", strip=True)
        if len(txt) > 1:
            parts.append(txt)
    text = "\n".join(dict.fromkeys(parts))
    return text[:max_chars]


def page_published(html: str) -> datetime | None:
    soup = BeautifulSoup(html, "lxml")
    for attr, name in (("property", "article:published_time"), ("name", "date"),
                       ("itemprop", "datePublished"), ("name", "publish_date")):
        tag = soup.find("meta", attrs={attr: name})
        if tag and tag.get("content"):
            dt = parse_dt(tag["content"])
            if dt:
                return dt
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict) and obj.get("datePublished"):
                dt = parse_dt(obj["datePublished"])
                if dt:
                    return dt
    time_tag = soup.find("time")
    if time_tag and time_tag.get("datetime"):
        return parse_dt(time_tag["datetime"])
    # Fallback: the first written date near the top of the page ("Nov 10, 2026").
    head = " ".join((soup.find("main") or soup.body or soup).get_text(" ", strip=True).split())[:3000]
    m = TEXT_DATE.search(head)
    if m:
        for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(m.group(0).replace("Sept", "Sep"), fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


TEXT_DATE = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2}, \d{4}\b"
    r"|\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}\b")


def is_index_page(html: str, prefix: str) -> bool:
    """A category or listing page: many links to posts under the same prefix."""
    soup = BeautifulSoup(html, "lxml")
    links = {a["href"] for a in soup.find_all("a", href=True) if prefix in a["href"]}
    return len(links) > 15


class SourceClient:
    name = ""

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        raise NotImplementedError


# ---------------------------------------------------------------- arXiv


class ArxivClient(SourceClient):
    name = "arxiv"
    API = "https://export.arxiv.org/api/query"
    _limiter: RateLimiter | None = None
    _breaker: CircuitBreaker | None = None

    @property
    def limiter(self) -> RateLimiter:
        """arXiv asks for at most one API request every 3 seconds. Searches and follow-up title lookups, in every
        run and dry run (separate processes), share this spacing."""
        if self._limiter is None:
            self._limiter = RateLimiter("arxiv", float(_arxiv_cfg().get("interval_seconds", 3.0)))
        return self._limiter

    def build_query(self, q: SourceQuery, profile: Profile, start: datetime | None = None,
                    end: datetime | None = None) -> str:
        """The search_query. With a window, arXiv itself keeps to papers submitted in it (submittedDate, GMT), so the
        results are the window's papers, not just the newest ones whatever their date."""
        terms = " OR ".join(f'all:"{t}"' if " " in t else f"all:{t}" for t in q.terms[:8])
        query = f"({terms})"
        cats = [c.strip() for c in q.qualifiers.get("categories", "").split(",") if c.strip()]
        if cats:
            query += " AND (" + " OR ".join(f"cat:{c}" for c in cats) + ")"
        if start is not None and end is not None:
            query += f" AND submittedDate:[{_arxiv_stamp(start)} TO {_arxiv_stamp(end, round_up=True)}]"
        for x in profile.exclude[:5]:
            query += f' ANDNOT all:"{x}"'
        return query

    @property
    def breaker(self) -> CircuitBreaker:
        """After breaker_failures failed searches in a row (429s or no answer, after retries), arXiv is left alone
        for breaker_cooldown_minutes, by every run and dry run, so a block on this IP can expire."""
        if self._breaker is None:
            cfg = _arxiv_cfg()
            self._breaker = CircuitBreaker("arxiv", int(cfg.get("breaker_failures", 2)),
                                           float(cfg.get("breaker_cooldown_minutes", 30)) * 60)
        return self._breaker

    def search(self, query: str, max_results: int) -> list[dict]:
        cfg = _arxiv_cfg()
        self.breaker.check()
        try:
            resp = get(self.API, params={
                "search_query": query, "sortBy": "submittedDate", "sortOrder": "descending",
                "start": 0, "max_results": max_results,
            }, limiter=self.limiter, backoff=float(cfg.get("backoff_base_seconds", 5.0)),
                retries=int(cfg.get("max_retries", 2)), timeout=float(cfg.get("timeout_seconds", 90)),
                wait_after_timeout=float(cfg.get("wait_after_timeout_seconds", 60)))
        except SourceError as exc:
            self.breaker.failure(exc)
            raise
        self.breaker.success()
        feed = feedparser.parse(resp.content)
        return list(feed.entries)

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        q = ctx.query(self.name)
        entries = self.search(self.build_query(q, ctx.profile, ctx.window_start, ctx.window_end), ctx.max_items * 2)
        items = [self.to_item(e, ctx.run_id) for e in entries]
        return [i for i in items if i and ctx.in_window(i.published_at) and not ctx.excluded(i.title + i.summary)][: ctx.max_items]

    @staticmethod
    def to_item(entry: Any, run_id: str | None) -> Item | None:
        m = ARXIV_ID.search(entry.get("id", ""))
        if not m:
            return None
        aid = m.group(1)
        return Item(
            item_id=f"arxiv:{aid}", source="arxiv", source_type="paper",
            url=f"https://arxiv.org/abs/{aid}", title=" ".join(entry.get("title", "").split()),
            authors=[a.get("name", "") for a in entry.get("authors", [])][:20],
            published_at=parse_dt(entry.get("published")),
            summary=" ".join(entry.get("summary", "").split()), run_id=run_id, feed="arxiv-api",
            extra={"categories": [t.get("term") for t in entry.get("tags", [])]},
        )

    def search_title(self, title: str) -> Item | None:
        """Follow-up tool: find a paper on arXiv by its title."""
        entries = self.search(f'ti:"{title[:200]}"', 3)
        for e in entries:
            item = self.to_item(e, None)
            if item and _similar_title(item.title, title):
                return item
        return None


def _arxiv_stamp(dt: datetime, round_up: bool = False) -> str:
    """arXiv's date form, YYYYMMDDHHMM in GMT. The window's end rounds up to the next minute, so papers submitted
    in its last seconds are not left out (harvest still keeps only those inside the window)."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    if round_up and (dt.second or dt.microsecond):
        dt = dt.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return dt.strftime("%Y%m%d%H%M")


def _arxiv_cfg() -> dict:
    return get_config().get("arxiv") or {}


def _similar_title(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()  # noqa: E731
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    sa, sb = set(a.split()), set(b.split())
    return a == b or len(sa & sb) / max(len(sa | sb), 1) > 0.8


# ---------------------------------------------------------------- Semantic Scholar


class SemanticScholarClient(SourceClient):
    name = "semantic_scholar"
    API = "https://api.semanticscholar.org/graph/v1"
    FIELDS = "title,abstract,externalIds,publicationDate,authors,url,venue,citationCount"

    def __init__(self) -> None:
        self.requests = 0  # this run's requests, against max_requests_per_run
        self._limiter: RateLimiter | None = None
        self._breaker: CircuitBreaker | None = None

    def _headers(self) -> dict:
        key = get_secret("SEMANTIC_SCHOLAR_API_KEY")
        return {"x-api-key": key} if key else {}

    @property
    def limiter(self) -> RateLimiter:
        if self._limiter is None:
            cfg = get_config().semantic_scholar
            interval = cfg["interval_with_key_seconds"] if get_secret("SEMANTIC_SCHOLAR_API_KEY") \
                else cfg["interval_without_key_seconds"]
            self._limiter = RateLimiter("semantic_scholar", float(interval))
        return self._limiter

    @property
    def breaker(self) -> CircuitBreaker:
        if self._breaker is None:
            cfg = get_config().semantic_scholar
            self._breaker = CircuitBreaker("semantic_scholar", int(cfg["breaker_failures"]),
                                           float(cfg["breaker_cooldown_minutes"]) * 60)
        return self._breaker

    def _get(self, path: str, params: dict) -> Any:
        """One API request: circuit breaker, per-run cap, shared rate limit, then retries with backoff."""
        self.breaker.check()
        cap = int(get_config().semantic_scholar["max_requests_per_run"])
        if self.requests >= cap:
            raise SourceError(f"semantic_scholar: request cap reached ({cap} per run)")
        self.requests += 1
        self.limiter.acquire()
        try:
            data = get_json(f"{self.API}{path}", params=params, headers=self._headers())
        except SourceError as exc:
            self.breaker.failure(exc)
            raise
        self.breaker.success()
        return data

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        q = ctx.query(self.name)
        dates = f"{ctx.window_start:%Y-%m-%d}:{ctx.window_end:%Y-%m-%d}"
        items: dict[str, Item] = {}
        for term in q.terms[:4]:
            params = {"query": term, "fields": self.FIELDS, "limit": min(ctx.max_items, 50),
                      "publicationDateOrYear": dates}
            if q.qualifiers.get("fieldsOfStudy"):
                params["fieldsOfStudy"] = q.qualifiers["fieldsOfStudy"]
            try:
                data = self._get("/paper/search", params)
            except SourceError as exc:
                if items:  # keep what earlier terms found; stop adding load
                    log.info("semantic_scholar: stopping early, keeping %d items: %s", len(items), exc)
                    break
                raise
            for p in data.get("data") or []:
                item = self.to_item(p, ctx.run_id)
                if item and ctx.in_window(item.published_at) and not ctx.excluded(item.title + item.summary):
                    items.setdefault(item.item_id, item)
            if len(items) >= ctx.max_items:
                break
        return list(items.values())[: ctx.max_items]

    @staticmethod
    def to_item(p: dict, run_id: str | None) -> Item | None:
        if not p.get("title"):
            return None
        ext = p.get("externalIds") or {}
        aid = ext.get("ArXiv")
        item_id = f"arxiv:{aid}" if aid else f"s2:{p['paperId']}"
        return Item(
            item_id=item_id, source="semantic_scholar", source_type="paper",
            url=f"https://arxiv.org/abs/{aid}" if aid else (p.get("url") or ""),
            title=p["title"], authors=[a.get("name", "") for a in p.get("authors") or []][:20],
            published_at=parse_dt(p.get("publicationDate")), summary=p.get("abstract") or "",
            run_id=run_id, feed="semantic-scholar",
            extra={"s2_id": p.get("paperId"), "venue": p.get("venue"), "citations": p.get("citationCount")},
        )

    def citing_papers(self, s2_id: str, limit: int = 20) -> list[dict]:
        data = self._get(f"/paper/{s2_id}/citations", {"fields": self.FIELDS, "limit": limit})
        return [row.get("citingPaper") or {} for row in data.get("data") or []]

    def paper(self, paper_id: str) -> dict:
        return self._get(f"/paper/{paper_id}", {"fields": self.FIELDS})


# ---------------------------------------------------------------- GitHub


class GitHubClient(SourceClient):
    name = "github"
    API = "https://api.github.com"

    def _headers(self, accept: str = "application/vnd.github+json") -> dict:
        h = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
        token = get_secret("GITHUB_TOKEN")
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        q = ctx.query(self.name)
        since = f"{ctx.window_start:%Y-%m-%d}"
        repos: dict[str, dict] = {}
        for term in q.terms[:4]:
            query = f'"{term}" in:name,description,readme pushed:>={since}'
            if q.qualifiers.get("language"):
                query += f" language:{q.qualifiers['language']}"
            stars = q.qualifiers.get("min_stars", "5")
            query += f" stars:>={stars}"
            data = get_json(f"{self.API}/search/repositories", headers=self._headers(),
                            params={"q": query, "sort": "stars", "order": "desc", "per_page": 15})
            for r in data.get("items", []):
                repos.setdefault(r["full_name"], r)
        items = []
        for r in list(repos.values())[: min(ctx.max_items, 20)]:
            created = parse_dt(r.get("created_at"))
            pushed = parse_dt(r.get("pushed_at"))
            if not (ctx.in_window(created) or ctx.in_window(pushed)):
                continue
            text = f"{r['full_name']}: {r.get('description') or ''}"
            if ctx.excluded(text):
                continue
            items.append(self.repo_item(r, ctx.run_id))
        return items

    def repo_item(self, r: dict, run_id: str | None) -> Item:
        full = r["full_name"]
        readme = self.readme(full)
        release = self.latest_release(full)
        sections = []
        if r.get("description"):
            sections.append(("abstract", r["description"]))
        if readme:
            sections.append(("readme", readme))
        if release:
            sections.append(("release_notes", release))
        return Item(
            item_id=f"github:{full.lower()}", source="github", source_type="repo",
            url=r.get("html_url") or f"https://github.com/{full}", title=full,
            authors=[(r.get("owner") or {}).get("login", "")],
            # An older repo with new pushes is new activity: date it by its last push.
            published_at=parse_dt(r.get("pushed_at")) or parse_dt(r.get("created_at")),
            summary=r.get("description") or "",
            sections=sections, run_id=run_id, feed="github", parse_method="api",
            extra={"stars": r.get("stargazers_count"), "created_at": r.get("created_at"),
                   "topics": r.get("topics", [])},
        )

    def readme(self, full: str) -> str:
        try:
            resp = get(f"{self.API}/repos/{full}/readme", headers=self._headers("application/vnd.github.raw"),
                       retries=1)
            return resp.text[:30000]
        except SourceError:
            return ""

    def latest_release(self, full: str) -> str:
        try:
            data = get_json(f"{self.API}/repos/{full}/releases", params={"per_page": 1},
                            headers=self._headers(), retries=1)
        except SourceError:
            return ""
        if not data:
            return ""
        rel = data[0]
        return f"Release {rel.get('tag_name')} ({rel.get('published_at', '')[:10]}): {rel.get('body') or ''}"[:8000]

    def repo(self, full: str, run_id: str | None = None) -> Item | None:
        """Follow-up tool: fetch a linked repo."""
        try:
            r = get_json(f"{self.API}/repos/{full}", headers=self._headers(), retries=1)
        except SourceError:
            return None
        return self.repo_item(r, run_id)


# ---------------------------------------------------------------- OpenReview


def _openreview_authors(raw) -> list[str]:
    """Author names from a note: usually strings, but some venues store {"fullname": ..., "username": ...} dicts."""
    if isinstance(raw, (str, dict)):
        raw = [raw]
    names = []
    for a in raw or []:
        if isinstance(a, dict):
            a = a.get("fullname") or a.get("name") or a.get("username") or ""
        name = str(a).strip() if a is not None else ""
        if name:
            names.append(name)
    return names[:20]


class OpenReviewClient(SourceClient):
    name = "openreview"
    BASE = "https://api2.openreview.net"

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        import openreview

        q = ctx.query(self.name)
        try:
            client = openreview.api.OpenReviewClient(baseurl=self.BASE)
        except Exception as exc:  # noqa: BLE001
            raise SourceError(f"openreview: {exc}") from exc
        items: dict[str, Item] = {}
        terms = q.terms[:3]
        for n_term, term in enumerate(terms, 1):
            report(f"searching OpenReview for term {n_term} of {len(terms)}, waiting for the reply")
            try:
                # Search is ranked by relevance, not date, so ask for many and filter to the window.
                # The openreview-py client makes this request itself, so it is logged here for dry runs.
                log_request(f"{self.BASE}/notes/search", {"term": term, "content": "all", "group": "all",
                                                          "source": "forum", "limit": 100})
                notes = client.search_notes(term=term, content="all", group="all", source="forum", limit=100)
            except Exception as exc:  # noqa: BLE001 - the client raises its own error types
                raise SourceError(f"openreview: {exc}") from exc
            for n in notes:
                content = n.content or {}
                val = lambda k: (content.get(k) or {}).get("value") if isinstance(content.get(k), dict) else content.get(k)  # noqa: E731
                title = val("title")
                if not isinstance(title, str) or not title.strip():
                    continue
                submitted = parse_dt(getattr(n, "cdate", None))
                decided = parse_dt(getattr(n, "pdate", None))
                if not (ctx.in_window(submitted) or ctx.in_window(decided)):
                    continue
                published = submitted if ctx.in_window(submitted) else decided
                abstract = val("abstract")
                abstract = abstract if isinstance(abstract, str) else ""
                if ctx.excluded(title + abstract):
                    continue
                forum = getattr(n, "forum", None) or n.id
                if forum in items:
                    continue
                try:
                    items[forum] = Item(
                        item_id=f"openreview:{forum}", source="openreview", source_type="paper",
                        url=f"https://openreview.net/forum?id={forum}", title=title,
                        authors=_openreview_authors(val("authors")), published_at=published, summary=abstract,
                        run_id=ctx.run_id, feed="openreview", parse_method="api",
                        extra={"venue": val("venue"), "venueid": val("venueid")},
                    )
                except ValueError as exc:  # one odd note (pydantic ValidationError) must not fail the source
                    log.warning("openreview: skipping note %s: %s", forum, str(exc).splitlines()[0])
        return list(items.values())[: ctx.max_items]


# ---------------------------------------------------------------- Hugging Face


class HuggingFaceClient(SourceClient):
    name = "huggingface"
    API = "https://huggingface.co/api"

    def _headers(self) -> dict:
        token = get_secret("HF_TOKEN")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        q = ctx.query(self.name)
        items: dict[str, Item] = {}
        for term in q.terms[:4]:
            data = get_json(f"{self.API}/models", headers=self._headers(), params={
                "search": term, "sort": "createdAt", "direction": -1, "limit": 20,
            })
            for m in data:
                created = parse_dt(m.get("createdAt"))
                if not ctx.in_window(created) or ctx.excluded(m.get("id", "")):
                    continue
                if (m.get("likes") or 0) < int(get_config().ingestion["hf_min_likes"]):
                    continue
                items.setdefault(m["id"], self.model_item(m, ctx.run_id, fetch_card=len(items) < 10))
        for paper in self.daily_papers(ctx):
            items.setdefault(paper.item_id, paper)
        return list(items.values())[: ctx.max_items]

    def model_item(self, m: dict, run_id: str | None, fetch_card: bool = True) -> Item:
        mid = m.get("id") or m.get("modelId")
        card = self.model_card(mid) if fetch_card else ""
        sections = [("model_card", card)] if card else []
        return Item(
            item_id=f"hf:{mid.lower()}", source="huggingface", source_type="model",
            url=f"https://huggingface.co/{mid}", title=mid, authors=[mid.split("/")[0]],
            published_at=parse_dt(m.get("createdAt")),
            summary=f"Hugging Face model {mid}. Pipeline: {m.get('pipeline_tag') or 'n/a'}. "
                    f"Downloads: {m.get('downloads', 0)}. Likes: {m.get('likes', 0)}.",
            sections=sections, run_id=run_id, feed="huggingface-models", parse_method="api",
            extra={"tags": m.get("tags", [])[:30], "likes": m.get("likes"), "downloads": m.get("downloads")},
        )

    def model_card(self, mid: str) -> str:
        try:
            return get(f"https://huggingface.co/{mid}/raw/main/README.md", headers=self._headers(), retries=1).text[:30000]
        except SourceError:
            return ""

    def find_model(self, name: str, run_id: str | None = None) -> Item | None:
        """Follow-up tool: find a model on Hugging Face."""
        try:
            data = get_json(f"{self.API}/models", headers=self._headers(),
                            params={"search": name, "sort": "downloads", "direction": -1, "limit": 3})
        except SourceError:
            return None
        return self.model_item(data[0], run_id) if data else None

    def daily_papers(self, ctx: HarvestContext) -> list[Item]:
        """Daily papers linked to code. Each day in the window is one request."""
        out = []
        day = ctx.window_start.date()
        end = min(ctx.window_end.date(), datetime.now(timezone.utc).date())
        days = 0
        while day <= end and days < 31:
            try:
                data = get_json(f"{self.API}/daily_papers", params={"date": day.isoformat()},
                                headers=self._headers(), retries=1)
            except SourceError:
                data = []
            for row in data or []:
                p = row.get("paper") or {}
                title, summary = p.get("title") or row.get("title", ""), p.get("summary") or ""
                if not p.get("id") or not ctx.matches(f"{title} {summary}", ctx.query(self.name).terms):
                    continue
                links = []
                repo = p.get("githubRepo") or row.get("githubRepo")
                if repo and "github.com/" in repo:
                    links.append("github:" + repo.split("github.com/")[1].strip("/").lower())
                out.append(Item(
                    item_id=f"arxiv:{p['id']}", source="huggingface", source_type="paper",
                    url=f"https://arxiv.org/abs/{p['id']}", title=title,
                    authors=[a.get("name", "") for a in p.get("authors", [])][:20],
                    published_at=parse_dt(p.get("publishedAt")), summary=summary,
                    linked_item_ids=links, run_id=ctx.run_id, feed="huggingface-daily-papers",
                    extra={"upvotes": p.get("upvotes"), "github_repo": repo},
                ))
            day += timedelta(days=1)
            days += 1
        return out


# ---------------------------------------------------------------- Hacker News


class HackerNewsClient(SourceClient):
    """Discussion threads: linked to items as an attention signal, never grounding."""

    name = "hackernews"
    ALGOLIA = "https://hn.algolia.com/api/v1"
    FIREBASE = "https://hacker-news.firebaseio.com/v0"

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        q = ctx.query(self.name)
        since = int(ctx.window_start.timestamp())
        items: dict[str, Item] = {}
        for term in q.terms[:4]:
            data = get_json(f"{self.ALGOLIA}/search", params={
                "query": term, "tags": "story", "numericFilters": f"created_at_i>{since},points>10",
                "hitsPerPage": 15,
            })
            for h in data.get("hits", []):
                title = h.get("title") or ""
                if not title or ctx.excluded(title):
                    continue
                items.setdefault(h["objectID"], self.hit_item(h, ctx.run_id))
        return list(items.values())[: ctx.max_items]

    def hit_item(self, h: dict, run_id: str | None) -> Item:
        return Item(
            item_id=f"hn:{h['objectID']}", source="hackernews", source_type="discussion",
            url=f"https://news.ycombinator.com/item?id={h['objectID']}", title=h.get("title") or "",
            authors=[h.get("author") or ""], published_at=parse_dt(h.get("created_at_i") or h.get("created_at")),
            summary=f"Hacker News thread with {h.get('points', 0)} points and {h.get('num_comments', 0)} comments.",
            run_id=run_id, feed="hackernews", parse_method="api",
            extra={"points": h.get("points"), "comments": h.get("num_comments"), "story_url": h.get("url")},
        )

    def thread_for(self, url_or_title: str) -> dict | None:
        """Find the thread for a paper or repo, then fetch it by ID from the Firebase API."""
        data = get_json(f"{self.ALGOLIA}/search", params={"query": url_or_title, "tags": "story", "hitsPerPage": 1},
                        retries=1)
        hits = data.get("hits") or []
        if not hits:
            return None
        item = get_json(f"{self.FIREBASE}/item/{hits[0]['objectID']}.json", retries=1) or {}
        return {**hits[0], "score": item.get("score"), "descendants": item.get("descendants")}


# ---------------------------------------------------------------- YouTube


class YouTubeClient(SourceClient):
    """Talks and walkthroughs: linked to papers as an attention signal, never grounding.

    One search costs 100 of the 10,000 daily quota units, so results are cached.
    """

    name = "youtube"
    API = "https://www.googleapis.com/youtube/v3/search"

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        key = get_secret("YOUTUBE_API_KEY")
        if not key:
            raise SourceError("youtube: YOUTUBE_API_KEY is not set")
        cfg = get_config().ingestion
        q = ctx.query(self.name)
        items: dict[str, Item] = {}
        for term in q.terms[: int(cfg["youtube_searches_per_topic"])]:
            cache_key = f"yt:{term}:{ctx.window_start:%Y-%m-%d}"
            cached = ctx.storage.kv_get(cache_key)
            if cached and time.time() - cached["at"] < float(cfg["youtube_cache_hours"]) * 3600:
                rows = cached["rows"]
            else:
                data = get_json(self.API, params={
                    "part": "snippet", "q": term, "type": "video", "maxResults": 10, "order": "relevance",
                    "publishedAfter": ctx.window_start.strftime("%Y-%m-%dT%H:%M:%SZ"), "key": key,
                }, retries=1)
                rows = data.get("items", [])
                ctx.storage.kv_set(cache_key, {"at": time.time(), "rows": rows})
            for r in rows:
                vid = (r.get("id") or {}).get("videoId")
                sn = r.get("snippet") or {}
                if not vid or ctx.excluded(sn.get("title", "")):
                    continue
                items.setdefault(vid, Item(
                    item_id=f"youtube:{vid}", source="youtube", source_type="video",
                    url=f"https://www.youtube.com/watch?v={vid}", title=sn.get("title", ""),
                    authors=[sn.get("channelTitle", "")], published_at=parse_dt(sn.get("publishedAt")),
                    summary=sn.get("description", ""), run_id=ctx.run_id, feed="youtube", parse_method="api",
                ))
        return list(items.values())[: ctx.max_items]


# ---------------------------------------------------------------- RSS feeds


def default_feeds(categories: list[str] | None = None) -> list[tuple[str, str]]:
    """(url, kind) pairs. kind is paper, announcement or news."""
    cfg = get_config().default_feeds
    cats = categories if categories is not None else cfg["arxiv_categories"]
    feeds = [(cfg["arxiv_feed_template"].format(category=c), "paper") for c in cats]
    feeds += [(u, "announcement") for u in cfg["labs"]]
    feeds += [(u, "news") for u in cfg["news"]]
    return feeds


def feed_kind(url: str) -> str:
    for u, kind in default_feeds():
        if u == url:
            return kind
    return "paper" if "arxiv.org" in url else "announcement"


def fetch_feeds(feeds: list[str]) -> list[tuple[str, Any]]:
    """Download every feed at once (each is a different site, and some answer slowly). Returns (url, response
    or SourceError) in the feeds' order, so parsing the results is the same as one after another."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    def one(url: str):
        try:
            return get(url, retries=1)
        except SourceError as exc:
            return exc
    workers = max(1, int(get_config().ingestion.get("parallel_feeds", 1)))
    if workers == 1 or len(feeds) <= 1:
        return [(u, one(u)) for u in feeds]
    with ThreadPoolExecutor(max_workers=min(workers, len(feeds)), thread_name_prefix="feeds") as pool:
        futures = [pool.submit(contextvars.copy_context().run, one, u) for u in feeds]  # keeps the dry run's log
        return [(u, f.result()) for u, f in zip(feeds, futures)]


class RSSClient(SourceClient):
    name = "rss"

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        if ctx.plan.feeds:
            feeds = ctx.plan.feeds
        else:  # an old plan with no feed list: the same defaults a new plan gets
            from ..retrieval.search_plan import plan_feeds

            feeds = plan_feeds(ctx.profile)
        terms = ctx.query(self.name).terms
        fetcher = ctx.fetcher or PoliteFetcher(ctx.storage, ctx.run_id)
        items: dict[str, Item] = {}
        failures = []
        for url, resp in fetch_feeds(feeds):
            if isinstance(resp, SourceError):
                failures.append(str(resp))
                continue
            feed = feedparser.parse(resp.content)
            kind = feed_kind(url)
            for e in feed.entries:
                link = e.get("link") or ""
                title = " ".join((e.get("title") or "").split())
                summary = BeautifulSoup(e.get("summary") or "", "lxml").get_text(" ", strip=True)
                published = parse_dt(e.get("published_parsed") or e.get("updated_parsed") or e.get("published"))
                if not link or not ctx.in_window(published) or not ctx.matches(f"{title} {summary}", terms):
                    continue
                m = ARXIV_ID.search(link) if "arxiv.org" in link else None
                if m:
                    item = Item(item_id=f"arxiv:{m.group(1)}", source="rss", source_type="paper",
                                url=f"https://arxiv.org/abs/{m.group(1)}", title=title, published_at=published,
                                summary=summary, run_id=ctx.run_id, feed=url)
                else:
                    host = urlparse(link).netloc.removeprefix("www.")
                    item = Item(item_id=f"web:{host}{urlparse(link).path.rstrip('/')}", source="rss",
                                source_type="news" if kind == "news" else "announcement", url=link,
                                title=title, authors=[feed.feed.get("title", host)], published_at=published,
                                summary=summary, run_id=ctx.run_id, feed=url, parse_method="feed")
                    if not ctx.storage.exists(Item, item.item_id):
                        html = fetcher.fetch(link)
                        if html:
                            item.text = html_text(html)
                            item.parse_method = "full_page"
                items.setdefault(item.item_id, item)
                if len(items) >= ctx.max_items:
                    break
        if failures and not items and len(failures) == len(feeds):
            raise SourceError("rss: every feed failed: " + "; ".join(failures[:3]))
        ctx.storage.kv_set(f"rss_failures:{ctx.run_id}", failures)
        return list(items.values())


def check_feeds(feeds: list[str] | None = None) -> dict[str, str]:
    """Build step 2: check that each feed URL returns a valid feed. Returns url -> ok/error."""
    out = {}
    for url in feeds or [u for u, _ in default_feeds()]:
        try:
            resp = get(url, retries=1)
            feed = feedparser.parse(resp.content)
            out[url] = "ok" if feed.entries else f"no entries (bozo={feed.bozo})"
        except SourceError as exc:
            out[url] = str(exc)
    return out


# ---------------------------------------------------------------- Anthropic


class AnthropicSiteClient(SourceClient):
    """News and research posts found by diffing the sitemap; engineering posts from its index page."""

    name = "anthropic"
    SITEMAP = "https://www.anthropic.com/sitemap.xml"
    ENGINEERING = "https://www.anthropic.com/engineering"
    NEWS = "https://www.anthropic.com/news"
    RESEARCH = "https://www.anthropic.com/research"
    PATHS = ("/news/", "/research/", "/engineering/")

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        fetcher = ctx.fetcher or PoliteFetcher(ctx.storage, ctx.run_id)
        xml = fetcher.fetch_index(self.SITEMAP)
        if not xml:
            raise SourceError("anthropic: sitemap unavailable")
        soup = BeautifulSoup(xml, "xml")
        urls: dict[str, datetime | None] = {}
        for node in soup.find_all("url"):
            loc = node.find("loc")
            if loc and any(p in loc.text for p in self.PATHS[:2]):
                last = node.find("lastmod")
                urls[loc.text.strip()] = parse_dt(last.text) if last else None
        # Index pages list the newest posts first. Engineering posts are only on their index page.
        newest: list[str] = []
        for index, prefix in ((self.NEWS, "/news/"), (self.RESEARCH, "/research/"), (self.ENGINEERING, "/engineering/")):
            html = fetcher.fetch_index(index)
            if not html:
                continue
            for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
                href = a["href"].split("?")[0].split("#")[0]
                if href.startswith("https://www.anthropic.com"):
                    href = href.removeprefix("https://www.anthropic.com")
                if href.startswith(prefix) and len(href) > len(prefix):
                    url = "https://www.anthropic.com" + href.rstrip("/")
                    if url not in newest:
                        newest.append(url)
                    urls.setdefault(url, None)
        # The sitemap baseline is per profile, so a second profile still sees posts the first one skipped.
        baseline_key = f"anthropic_sitemap:{ctx.profile.id}"
        previous = set(ctx.storage.kv_get(baseline_key, []) or [])
        if previous:
            candidates = [u for u in newest if u not in previous] + [u for u in urls if u not in previous and u not in newest]
            limit = int(get_config().polite_fetch["max_pages_per_site"])
        else:
            # First run: no previous sitemap. Lastmod is an edit date, so start from the index pages'
            # newest posts, then sitemap entries edited inside the window, newest first.
            edited = sorted((u for u, dt in urls.items() if dt and ctx.in_window(dt) and u not in newest),
                            key=lambda u: urls[u], reverse=True)
            candidates = newest + edited
            limit = int(get_config().ingestion["anthropic_first_run_pages"])
        ctx.storage.kv_set(baseline_key, sorted(previous | set(urls)))
        items = []
        for url in candidates[:limit]:
            item_id = "web:anthropic.com" + urlparse(url).path.rstrip("/")
            stored = ctx.storage.get(Item, item_id)
            if stored is not None:
                # Stored by another profile: return it so the worker tags it for this profile.
                if ctx.in_window(stored.published_at) and ctx.matches(f"{stored.title} {stored.text[:5000]}",
                                                                      ctx.query(self.name).terms):
                    items.append(stored.model_copy(update={"profile_runs": {}}))
                continue
            page = fetcher.fetch(url)
            if not page:
                continue
            prefix = next((p for p in self.PATHS if p in url), "/news/")
            if is_index_page(page, prefix):
                continue
            published = page_published(page)
            if published is not None and not ctx.in_window(published):
                continue
            soup = BeautifulSoup(page, "lxml")
            title = (soup.find("h1") or soup.find("title"))
            title = title.get_text(" ", strip=True) if title else url
            text = html_text(page)
            if not ctx.matches(f"{title} {text[:5000]}", ctx.query(self.name).terms):
                continue
            items.append(Item(
                item_id=item_id, source="anthropic", source_type="announcement", url=url, title=title,
                authors=["Anthropic"], published_at=published or ctx.window_end, summary=text[:600],
                text=text, run_id=ctx.run_id, feed="anthropic-sitemap", parse_method="full_page",
            ))
        return items[: ctx.max_items]


# ---------------------------------------------------------------- registry


def make_clients() -> dict[str, SourceClient]:
    from .leaderboards import ArenaClient, ArtificialAnalysisClient

    clients: list[SourceClient] = [
        ArxivClient(), SemanticScholarClient(), GitHubClient(), OpenReviewClient(), HuggingFaceClient(),
        ArenaClient(), ArtificialAnalysisClient(), HackerNewsClient(), YouTubeClient(), RSSClient(),
        AnthropicSiteClient(),
    ]
    return {c.name: c for c in clients}


def url_quote(s: str) -> str:
    return quote(s, safe="")
