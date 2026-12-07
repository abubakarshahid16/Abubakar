# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS EDITOR PASS at the end of a review's own job (the dry run's whole review on the fake model; no network, no money)."""

from __future__ import annotations

from app import aim_review_editor_pass as EP
from app import aim_review_store, db
from app.aim_review import crs_editor as E
from tests.test_aim_dry_run import _review, dry  # noqa: F401 - fixture
from tests.test_p3_review_jobs import temp_storage  # noqa: F401 - fixture

# ------------------------------------------------------------------------------------------------ the review's job runs it at its end


def test_the_reviews_job_runs_the_pass_at_its_end_and_a_review_not_answered_by_the_app_is_not_edited(
    dry,
):
    """The dry run's whole review (plan, start with the list shown, the job on the fake model): the job's last step is the editor
    pass; the fake model is not the connected Claude app, so the pass makes no call and the run's calls say so (S5: no paid call)."""
    got = _review(dry, "datasheet")
    said = [c for c in got["page"]["calls"] if c.get("step") == E.STEP]
    assert (
        len(said) == 1
        and said[0]["model"] == "code"
        and EP.API_WORDS in said[0]["code"]
    )
    with db.connect() as conn:
        rec = aim_review_store.run(conn, got["run_id"])["editor"]
    assert rec["status"] == EP.SKIPPED and rec["why"] == EP.API_WORDS
