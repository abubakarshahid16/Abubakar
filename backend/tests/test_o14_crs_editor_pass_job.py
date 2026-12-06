# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE CRS EDITOR PASS at the end of a review's own job (the dry run's whole review on the fake model; no network, no money)."""

from __future__ import annotations

from app import aim_review_editor_pass as EP
from app import aim_review_store, db
from app.aim_review import crs_editor as E
from tests.test_aim_dry_run import _review, dry  # noqa: F401 - fixture
from tests.test_p3_review_jobs import temp_storage  # noqa: F401 - fixture

# ------------------------------------------------------------------------------------------------ the review's job runs it at its end


def test_the_reviews_job_runs_the_pass_at_its_end_on_its_own_model_within_the_list_shown(
    dry,
):
    """The dry run's whole review (plan, start with the list shown, the job on the fake model): the job's last step is the editor
    pass, on the starter's read set, and everything it carried was on the list the screen showed (`_review` checks every call)."""
    got = _review(dry, "datasheet")
    steps = [c.get("step") for c in got["page"]["calls"]]
    assert E.STEP in steps
    with db.connect() as conn:
        rec = aim_review_store.run(conn, got["run_id"])["editor"]
    assert (
        rec["status"] == EP.APPLIED and rec["rows_before"] == rec["rows_after"]
    )  # the fake proposes nothing: nothing changes
