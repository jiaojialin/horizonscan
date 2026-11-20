from __future__ import annotations

from datetime import timedelta

from fakes import NOW, fixture_clients

from horizonscan.profiles import save_profile
from horizonscan.retrieval.search_plan import decide, make_plan
from horizonscan.schemas import Profile, Run


def make_profile(**kw) -> Profile:
    data = dict(id="mas-memory", name="Multi-agent LLM systems", scope="Coordination and shared memory in multi-agent LLM systems.",
                include=["multi-agent", "shared memory", "KV cache sharing"], exclude=["medical imaging"],
                sources=["arxiv", "github", "rss", "hackernews"], first_run_window_days=30, cadence="weekly",
                notify="me@example.com")
    data.update(kw)
    p = Profile.model_validate(data)
    save_profile(p, overwrite=True)
    return p


def approve(profile: Profile, use_llm: bool = False):
    plan = make_plan(profile, use_llm=use_llm)
    return decide(plan.plan_id, True)


def window():
    return NOW - timedelta(days=30), NOW


def new_run(profile: Profile) -> Run:
    s, e = window()
    return Run(profile_id=profile.id, window_start=s, window_end=e, status="running")


def clients(fail=None):
    return fixture_clients(fail)
