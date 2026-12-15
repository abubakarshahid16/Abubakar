"""Several visuals in one chat answer: the prompts say so, with the code's own limit, and the server keeps both blocks."""

from __future__ import annotations

import re

from app import chat_visual_blocks, visual_spec
from tests.test_agentic_rag_chat import App, ask, library, two_document_rounds  # noqa: F401 - autouse
from tests.test_w19_p9_2_answer_shape import CHART, GOOD, _rounds_with, shape  # noqa: F401

TIMELINE = {"v": 1, "kind": "timeline", "title": "ZQ key dates", "sources": [2],
            "data": {"lanes": [{"id": "l", "label": "ZQ"}],
                     "events": [{"id": "e1", "label": "ZQ start", "lane": "l", "date": "2031-03-01", "date_basis": "owner assumption"},
                                {"id": "e2", "label": "ZQ end", "lane": "l", "date": "2031-09-15", "date_basis": "owner assumption"}]}}  # fmt: skip


def test_every_prompt_states_the_code_limit_and_allows_several(shape):
    shape(True)
    limit = f"up to {chat_visual_blocks.VISUALS_MAX}"
    assert limit in visual_spec.PROMPT and "one block for each" in visual_spec.PROMPT
    assert "ONE fenced block" not in visual_spec.PROMPT
    line = chat_visual_blocks.several_visuals_line()
    assert limit in line and "one block for each" in line
    assert line in chat_visual_blocks.visual_instructions()
    for text in (visual_spec.PROMPT, line):
        assert [int(n) for n in re.findall(r"up to (\d+)", text)] == [chat_visual_blocks.VISUALS_MAX]


def test_a_chart_and_a_timeline_in_one_answer_are_both_kept(shape):
    shape(True)
    app = App(_rounds_with(GOOD + "\n[visual 1]\nDates follow.\n[visual 2]", [CHART, TIMELINE]))
    result = ask(app)
    assert result is not None and result["answer"].count("```visual") == 2
    chat_visual_blocks.finalize_result(result, result["passages"])
    assert len([c for c in result["visual_checks"] if c.get("hash")]) == 2
