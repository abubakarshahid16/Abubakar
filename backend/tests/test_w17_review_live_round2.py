"""Round 2: a stored sentence is shown as written; only a bare code is replaced. Real sentences of the review's own words."""

import json

from app import aim_review_live as L
from app.aim_review_child import fault_words
from app.aim_review_jobs import MCP_NOT_AVAILABLE_WORDS, SWITCHED_OFF_WORDS
from tests.test_aim_sheet_rule import BOOK, PAPER, RUN, world  # noqa: F401 - fixture
from tests.test_crs_endpoint import temp_db  # noqa: F401 - fixture
from tests.test_w17_review_live import _live
from tests.test_w17_review_live_ended import _set


def test_a_fault_sentence_keeps_its_disclosure_that_material_had_gone_to_claude():
    said = fault_words("MemoryError", True)
    assert "had already gone to Claude" in said
    assert L.plain_stop(said) == said


def test_the_engines_own_stop_sentences_are_not_called_errors():
    assert L.plain_stop(SWITCHED_OFF_WORDS) == SWITCHED_OFF_WORDS
    assert L.plain_stop(MCP_NOT_AVAILABLE_WORDS) == MCP_NOT_AVAILABLE_WORDS
    # a sentence that starts with its own code keeps the sentence, loses the code
    assert (
        L.plain_stop(f"mcp_not_available: {MCP_NOT_AVAILABLE_WORDS}")
        == MCP_NOT_AVAILABLE_WORDS
    )
    assert (
        L.plain_stop("cancelled by an engineer before it finished")
        == "cancelled by an engineer before it finished"
    )


def test_only_a_whole_string_code_is_replaced():
    for code in ("StepTimeLimit", "review_process_ended", "MemoryError"):
        assert L.plain_stop(code) == L.GENERIC_STOP
    assert L.plain_stop("") is None and L.plain_stop(None) is None


def test_the_route_serves_the_fault_sentence_whole(world):  # noqa: F811
    _set("failed", fault_words("MemoryError", True), lines=False)
    assert "had already gone to Claude" in _live().json()["ended_note"]


def test_a_failed_or_cancelled_run_with_no_job_shows_no_step_completed(world):  # noqa: F811
    for status in ("failed", "cancelled"):
        _set(status, "StepTimeLimit", lines=False)
        body = _live().json()
        assert all(s["state"] == "pending" for s in body["steps"]), status
        assert all(
            c["state"] != "completed"
            for c in body["capabilities"]
            if c["id"] in ("checklist", "judging")
        ), status


def test_no_hidden_filename_or_title_appears_anywhere_in_the_live_json(world):  # noqa: F811
    text = json.dumps(_live(allowed=(PAPER, BOOK)).json())
    for forbidden in ("invented-secret", "doc_inv_secret"):
        assert forbidden not in text
