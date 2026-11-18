"""Lead following: the Retrieval Planner's follow-up tools.

They use only the fixed source clients, are capped per run, and go through the
ingestion worker (the only writer to ChromaDB) and its polite-fetch policy. Untrusted
text never chooses a URL: a tool takes a repo name, a model name or a title, and the
client builds the API request itself.
"""
from __future__ import annotations

import logging
import re

from ..config import get_config
from ..ingestion.sources import ArxivClient, GitHubClient, HuggingFaceClient
from ..observability.trace import trace
from ..schemas import Profile, Run

log = logging.getLogger("horizonscan.followups")

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

TOOLS = [
    {
        "name": "fetch_linked_repo",
        "description": "Fetch a GitHub repository by its owner/name (for example 'openai/swarm') and add its README "
                       "and latest release notes to the evidence. Use when a chunk mentions a repo.",
        "input_schema": {"type": "object", "properties": {"repo": {"type": "string"}}, "required": ["repo"],
                         "additionalProperties": False},
    },
    {
        "name": "find_model_on_huggingface",
        "description": "Find a model on Hugging Face by name and add its model card to the evidence.",
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"],
                         "additionalProperties": False},
    },
    {
        "name": "search_arxiv_title",
        "description": "Find a paper on arXiv by its exact title and add its abstract and sections to the evidence.",
        "input_schema": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"],
                         "additionalProperties": False},
    },
]


class FollowUps:
    def __init__(self, worker, profile: Profile, run: Run, clients: dict | None = None):
        self.worker = worker
        self.profile = profile
        self.run = run
        self.clients = clients or {}
        self.used = 0
        self.added_item_ids: list[str] = []
        self.limit = int(get_config().retrieval["max_followups_per_run"])

    def call(self, name: str, args: dict) -> str:
        if self.used >= self.limit:
            return f"Follow-up limit reached ({self.limit} per run). No more follow-ups."
        self.used += 1
        item = None
        try:
            if name == "fetch_linked_repo":
                repo = str(args.get("repo", "")).strip().removeprefix("https://github.com/").strip("/")
                if not REPO_RE.match(repo):
                    return "Not a repo name of the form owner/name."
                item = (self.clients.get("github") or GitHubClient()).repo(repo, self.run.run_id)
            elif name == "find_model_on_huggingface":
                item = (self.clients.get("huggingface") or HuggingFaceClient()).find_model(
                    str(args.get("name", ""))[:100], self.run.run_id)
            elif name == "search_arxiv_title":
                item = (self.clients.get("arxiv") or ArxivClient()).search_title(str(args.get("title", ""))[:300])
            else:
                return f"Unknown tool {name}."
        except Exception as exc:  # noqa: BLE001 - a failed lead is reported back to the agent
            trace(self.run.run_id, "followup", "retrieval_planner", detail=f"{name} failed", error=str(exc))
            return f"The follow-up failed: {str(exc)[:200]}"
        if item is None:
            trace(self.run.run_id, "followup", "retrieval_planner", detail=f"{name}: nothing found")
            return "Nothing found."
        item.run_id = self.run.run_id
        result = self.worker.process([item], self.profile, self.run)
        self.added_item_ids.append(item.item_id)
        trace(self.run.run_id, "followup", "retrieval_planner", output_ids=[item.item_id],
              detail=f"{name}: {item.item_id}, {result.chunks_added} chunks added")
        return f"Added {item.item_id} ({item.title[:100]}) with {result.chunks_added} new chunks. Search again to use it."
