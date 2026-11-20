"""A failed run makes no summary: it counts as a (failed) run, never as a summary."""
from __future__ import annotations

from helpers import approve, make_profile

from horizonscan.schemas import Digest, Run
from horizonscan.storage import get_storage


def _failed_run(p, st):
    run = st.put(Run(profile_id=p.id, status="failed"))
    st.put(Digest(run_id=run.run_id, profile_id=p.id, status="failed", summary="Harvest failed."))  # failure notice
    return run


def test_counts_everywhere(keys):
    from horizonscan.profiles import delete_profile
    from horizonscan.web.pages import digests as summary_page
    from horizonscan.web.pages import profiles as page

    st = get_storage()
    p = make_profile()
    approve(p)
    _failed_run(p, st)

    question = str(page.delete_question(p))
    assert "1 run " in question and "0 summaries" in question
    states, notes = page.workflow_state(p.id)
    assert states[3] == "blocked" and notes[3] == "No summary yet: 1 failed run"
    assert summary_page._profiles_with_digests() == [] and summary_page._digest_options(p.id) == []

    ok = st.put(Run(profile_id=p.id, status="delivered"))
    st.put(Digest(run_id=ok.run_id, profile_id=p.id, status="delivered", summary="Two new agents."))
    states, notes = page.workflow_state(p.id)
    assert states[3] == "done" and notes[3] == "1 summary: 1 ok; 1 failed run"
    assert [x.id for x in summary_page._profiles_with_digests()] == [p.id]
    assert len(summary_page._digest_options(p.id)) == 1
    assert delete_profile(p.id) == {"runs": 2, "summaries": 1}
