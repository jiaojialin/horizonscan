"""Profile assistant: a chat that drafts or changes a topic. It saves nothing.

It sees only the user's messages, the profile schema, the list of sources and the
default feeds, never harvested text. It picks sources only from the fixed list and
adds a feed URL only when the user gave it or it is a default feed; code enforces
both after every reply. Each reply is one LLM call, with at most 10 calls per draft.
Every draft is parsed as YAML and validated against the Profile schema before the
user sees it; a draft that fails is shown with the error and cannot be saved.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .config import ALL_SOURCES, get_config, get_secret
from .ingestion.sources import default_feeds
from .llm import LLM, BudgetExceeded, get_llm
from .profiles import CheckResult, profile_check, to_yaml
from .schemas import Profile

URL_RE = re.compile(r"https?://[^\s'\"<>]+")


class AssistantReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["draft", "question"]
    message: str = Field(description="one or two sentences for the user")
    yaml: str = Field(description="the full draft profile as YAML when kind is draft, else empty")


SYSTEM = f"""You are the HorizonScan profile assistant. You turn a plain-language description of a research topic
into a topic profile (YAML) and change it when the user asks. You only draft: the user saves the file.

Profile fields:
- id: lowercase letters, digits and dashes, 2 to 63 characters, derived from the name
- name: short human name
- scope: one to three sentences on what to watch
- include: list of search terms and phrases
- exclude: list of terms to leave out
- sources: a subset of {ALL_SOURCES}
- feeds: extra RSS feed URLs (only URLs the user gave, or default feeds)
- first_run_window_days: how many days back a first run looks (default 30); later runs pick up where the
  previous one ended
- cadence: daily, weekly or custom. For any other interval ("every 3 days", "twice a week" -> every 3 or 4
  days), use cadence: custom plus cadence_days: the number of days between runs (1 to 365)
- notify: the email address for run notices. When the conversation says which address the user chose, use
  exactly that address and do not ask for one.

Rules:
- Pick sources only from the list above. Use all of them unless the user says otherwise.
- Add a feed URL only when the user gave that URL or it is in the default feed list. Never invent URLs.
  If the user names a blog without a URL, ask for the URL.
- If a required field is missing or unclear, such as the email address, ask exactly one question instead of
  guessing (kind = question). Otherwise return the full draft (kind = draft), every time.
- Include terms should use the words that papers, repos and news actually use.
"""


@dataclass
class ChatState:
    messages: list[dict] = field(default_factory=list)  # user and assistant turns
    calls: int = 0
    draft_yaml: str = ""
    check: CheckResult | None = None
    notes: list[str] = field(default_factory=list)
    notify: str | None = None  # the address the user picked above the chat (the default or another); None: ask


def _user_urls(state: ChatState) -> set[str]:
    urls = set()
    for m in state.messages:
        if m["role"] == "user":
            urls |= {u.rstrip(".,)") for u in URL_RE.findall(m["content"])}
    return urls


def enforce_rules(draft_yaml: str, state: ChatState) -> tuple[str, list[str]]:
    """Drop unknown sources and feed URLs the user did not give. Returns the fixed YAML and notes."""
    try:
        data = yaml.safe_load(draft_yaml) or {}
    except yaml.YAMLError:
        return draft_yaml, []
    if not isinstance(data, dict):
        return draft_yaml, []
    notes = []
    if state.notify and data.get("notify") != state.notify:
        data["notify"] = state.notify
        notes.append(f"Summaries go to {state.notify}, the address picked above the chat.")
    sources = data.get("sources") or []
    bad = [s for s in sources if s not in ALL_SOURCES]
    if bad:
        data["sources"] = [s for s in sources if s in ALL_SOURCES]
        notes.append(f"Removed unknown sources: {', '.join(map(str, bad))}.")
    allowed = _user_urls(state) | {u for u, _ in default_feeds()}
    feeds = data.get("feeds") or []
    invented = [f for f in feeds if f not in allowed]
    if invented:
        data["feeds"] = [f for f in feeds if f in allowed]
        notes.append(f"Removed feed URLs you did not give: {', '.join(invented)}.")
    if not notes:
        return draft_yaml, []
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True), notes


def start_from(profile: Profile) -> ChatState:
    """Open an existing profile in the chat to change it."""
    text = to_yaml(profile)
    state = ChatState(draft_yaml=text, check=profile_check(text))
    state.messages.append({"role": "assistant", "content": f"Current profile:\n{text}"})
    return state


def reply(state: ChatState, user_message: str, llm: LLM | None = None) -> ChatState:
    limit = int(get_config().profile_assistant["max_calls_per_draft"])
    if state.calls >= limit:
        state.notes = [f"The assistant has used its {limit} replies for this draft. Edit the YAML directly or "
                       "start a new draft."]
        return state
    if llm is None and get_llm().mode in ("live", "record") and not get_secret("ANTHROPIC_API_KEY"):
        state.notes = ["The topic assistant needs ANTHROPIC_API_KEY. Paste it on the Settings page, or use the Form tab."]
        return state
    state.messages.append({"role": "user", "content": user_message})
    feeds = "\n".join(f"- {u} ({k})" for u, k in default_feeds())
    chosen = (f"\n\nThe user chose to send summaries to {state.notify}: use it as notify, and do not ask for an "
              "email address." if state.notify else "")
    convo = [{"role": "user", "content": f"Default feeds:\n{feeds}{chosen}"},
             {"role": "assistant", "content": "Noted. Describe the topic."}] + state.messages
    state.calls += 1
    try:
        res = (llm or get_llm()).call("profile_assistant", convo, system=SYSTEM, schema=AssistantReply,
                                      step="profile_assistant", max_tokens=4000)
    except BudgetExceeded as exc:
        state.notes = [str(exc)]
        return state
    except Exception as exc:  # noqa: BLE001 - shown to the user in the chat
        state.messages.append({"role": "assistant", "content": f"(The assistant could not reply: {exc})"})
        state.notes = [f"The assistant could not reply: {str(exc)[:200]}"]
        return state
    out: AssistantReply = res.parsed
    state.notes = []
    if out.kind == "draft" and out.yaml.strip():
        fixed, notes = enforce_rules(out.yaml, state)
        state.draft_yaml = fixed
        state.check = profile_check(fixed)
        state.notes = notes
        state.messages.append({"role": "assistant", "content": f"{out.message}\n\nDraft:\n{fixed}"})
    else:
        state.messages.append({"role": "assistant", "content": out.message})
    return state
