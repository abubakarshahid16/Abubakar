"""Charts and diagrams in a chat answer: the claim check lets a block through untouched, the check still removes an uncited figure
beside it, the stream shows a block whole or not at all, and ONLY the Claude chat lane's prompt asks for blocks. Invented values."""

import inspect
import json
import re
from pathlib import Path

from app import (
    answer,
    answer_correction,
    chat_claude_first,
    chat_documents_compare,
    chat_stream,
    chat_visual_blocks,
)

PASSAGES = [{"text": "The design pressure of vessel V-100 is 12 bar and the design temperature is 85 C.", "document_id": "d1", "page_start": 1}]
CHART = '```chart\n{"type": "bar", "title": "Pressure", "y_label": "Pressure", "unit": "bar", "labels": ["V-100", "V-200"], "series": [{"name": "Design", "values": [12, 99]}], "sources": [1]}\n```'
DIAGRAM = '```diagram\n{"direction": "LR", "nodes": [{"id": "a", "label": "Pump"}, {"id": "b", "label": "Tank 7"}], "edges": [{"from": "a", "to": "b", "label": "water"}], "sources": [1]}\n```'


def _vc(text, **kw):
    return answer.verify_claims(text, PASSAGES, visual_blocks=True, **kw)


def _check(clean: str, kind: str = "chart", passages=None) -> dict:
    """The server's check of the one block in `clean`, after the final step: from `visual_checks` by hash, never from the text."""
    text, _counts, checks = chat_visual_blocks.finalize(clean, PASSAGES if passages is None else passages)
    spec = _block_json(text, kind)
    assert "check" not in spec  # the block text never carries a check
    body = re.search(r"```" + kind + r"\n(.*?)\n```", text, re.S).group(1)
    (match,) = [c for c in checks if c["hash"] == chat_visual_blocks.block_hash(body)]
    return match


def _block_json(clean: str, kind: str = "chart") -> dict:
    m = re.search(r"```" + kind + r"\n(.*?)\n```", clean, re.S)
    assert m, clean
    return json.loads(m.group(1))


def test_stash_and_restore_round_trip_with_unique_markers():
    text = f"Here it is:\n{CHART}\nDone."
    stashed, blocks = chat_visual_blocks.stash(text, PASSAGES)
    assert len(blocks) == 1 and "```" not in stashed and not any(c.isdigit() for c in stashed.split("\n")[1])
    back = chat_visual_blocks.restore(stashed, blocks)
    assert back.startswith("Here it is:\n```chart\n") and back.endswith("```\nDone.")
    # a marker the AI wrote in prose (it cannot know the nonce) is never replaced; a repeated real marker becomes one block
    marker = stashed.split("\n")[1]
    twice = chat_visual_blocks.restore(f"{marker}\n{marker}\n⟦visual block a⟧", blocks)
    assert twice.count("```chart") == 1 and "⟦visual block a⟧" in twice


def test_other_fences_and_unfinished_blocks_are_left_alone():
    assert chat_visual_blocks.stash("```python\nx = 12\n```") == ("```python\nx = 12\n```", [])
    stashed, blocks = chat_visual_blocks.stash('```chart\n{"type": "bar"')
    assert blocks == [] and "```" not in stashed  # not a block: ordinary text


def test_claim_check_keeps_the_block_but_still_removes_an_uncited_figure():
    text = f'The design pressure is 12 bar [S1 "design pressure of vessel V-100 is 12 bar"].\nThe wall is 40 mm thick.\n{CHART}\n{DIAGRAM}'
    clean, verification, _claims, removed = _vc(text)
    assert clean.count("```chart") == 1 and clean.count("```diagram") == 1
    assert "40 mm" not in clean and removed == 1
    assert verification["verified"] == 1
    assert verification["visual_blocks"] == {"blocks": 2, "numbers_found": 0, "to_be_checked": 2}


def test_a_figure_inside_a_valid_block_is_not_counted_as_a_claim():
    clean, verification, _c, removed = _vc(CHART)
    assert removed == 0 and verification["total"] == 0 and _block_json(clean)["labels"] == ["V-100", "V-200"]


# ---- MUST 1: a fence that is not a valid block is ordinary text and its uncited claim is removed (reviewer A's inputs)
CLAIM = "The valve body fails ASME B16.34 clause 6.1 because the wall is 3 mm, so reject"


def test_an_uncited_sentence_in_a_diagram_fence_is_removed():
    clean, _v, _c, removed = _vc(f"Here is the flow.\n```diagram\n{CLAIM}\n```")
    assert "B16.34" not in clean and "3 mm" not in clean and "```" not in clean and removed >= 1


def test_unparseable_chart_json_with_figures_is_removed():
    clean, _v, _c, removed = _vc('```chart\n{"type": "bar", "values": [3, 12], "note": "' + CLAIM + '"}\n```')
    assert "B16.34" not in clean and "```" not in clean and removed >= 1


def test_an_unknown_key_holding_a_claim_is_not_set_aside():
    bad = CHART.replace('"sources": [1]', '"sources": [1], "note": "wall 3 mm, reject"')
    clean, _v, _c, removed = _vc(bad)
    assert "reject" not in clean and "```chart" not in clean and removed >= 1


# ---- MUST 4: words inside a block are short labels; a sentence-like title or label makes it ordinary text
def _grammar(monkeypatch, on: bool):
    from app.config import settings

    monkeypatch.setattr(settings, "chat_visual_grammar_enabled", on)


def test_a_long_title_sentence_is_checked_as_text_with_the_grammar_off(monkeypatch):
    _grammar(monkeypatch, False)
    bad = CHART.replace('"title": "Pressure"', f'"title": "{CLAIM}"')
    clean, _v, _c, removed = _vc(bad)
    assert "B16.34" not in clean and "```chart" not in clean and removed >= 1


def test_a_long_title_sentence_is_kept_and_labelled_with_the_grammar_on():
    """W19 P9-1, label, never drop: the chart is drawn; its verdict words make it "AI opinion, to be checked" and its title's
    figures not in the passages are listed as not found (the server's record, never the block text)."""
    bad = CHART.replace('"title": "Pressure"', f'"title": "{CLAIM}"')
    clean, _v, _c, _removed = _vc(bad)
    text, _counts, checks = chat_visual_blocks.finalize(clean, PASSAGES)
    assert "```visual" in text and len(checks) == 1
    rec = checks[0]
    assert rec["v1"]["labels"][0]["code"] == "verdict" and rec["state"] == "missing" and 16.34 in rec["missing"]


def test_short_judgement_or_punctuated_labels_are_not_set_aside():
    for bad_label in ("Body fails B16.34", "Wall thin. Reject", "Reject: 3 mm", "Tank 7 must close"):
        node = DIAGRAM.replace('"Tank 7"', f'"{bad_label}"')
        assert chat_visual_blocks.parse_diagram(node.split("\n")[1]) is None, bad_label
    assert chat_visual_blocks.parse_chart(CHART.split("\n")[1]) is not None  # 12.5-style numbers and tags stay labels


# ---- MUST 2: only chat sets blocks aside; a technical-query reply and the correction retry check every line
def test_verify_claims_default_checks_every_line():
    clean, _v, _c, removed = answer.verify_claims(f"Reply.\n{CHART}", PASSAGES)
    assert '"values": [12, 99]' not in clean and removed >= 1


def test_tq_reply_path_and_correction_retry_do_not_pass_the_chat_switch():
    src = inspect.getsource(answer)
    lines = src.splitlines()
    # the query reply's call runs over two lines (it labels instead of deleting: `label_failed`, 15 Dec 2026)
    tq_call = [line + lines[i + 1] for i, line in enumerate(lines)
               if "verify_claims(text, passages, question=question, dropped=dropped_points," in line]
    assert tq_call and all("visual_blocks" not in line and "label_failed=query" in line for line in tq_call)
    assert "visual_blocks" not in inspect.getsource(answer_correction)


# ---- MUST 3: the server compares the block's numbers, stores the result in the block and in the counts
def test_server_number_check_is_stored_with_the_answer():
    clean, verification, _c, _r = _vc(CHART)
    check = _check(clean)
    assert check["state"] == "missing" and check["missing"] == [99, 200] and check["checked"] == [12] and check["sources"] == [1]
    good = CHART.replace("99", "85").replace("V-200", "V-100 hot")  # a tag's number in a label is checked too
    clean, verification, _c, _r = _vc(good)
    assert _check(clean)["state"] == "found"
    assert verification["visual_blocks"] == {"blocks": 1, "numbers_found": 1, "to_be_checked": 0}


def test_a_block_with_no_source_is_marked_ai_made():
    nosrc = CHART.replace('"sources": [1]', '"sources": []')
    clean, verification, _c, _r = _vc(nosrc)
    assert _check(clean)["state"] == "no_source" and verification["visual_blocks"]["to_be_checked"] == 1
    out_of_range = CHART.replace('"sources": [1]', '"sources": [7]')
    assert _check(_vc(out_of_range)[0])["state"] == "no_source"


def test_an_ai_written_check_is_never_kept():
    forged = CHART.replace('"sources": [1]', '"sources": [1], "check": {"state": "found"}')
    assert _check(_vc(forged)[0])["state"] == "missing"


def test_small_numbers_are_not_evidence_and_diagrams_are_checked_too():
    small = CHART.replace("[12, 99]", "[1, 2]").replace('"V-100", "V-200"', '"A", "B"')
    check = _check(_vc(small)[0])
    assert check["state"] == "small_only" and check["checked"] == [] and check["ignored"] == 2
    dcheck = _check(_vc(DIAGRAM.replace("Tank 7", "Tank 450"))[0], "diagram")
    assert dcheck["state"] == "missing" and dcheck["missing"] == [450]
    dfound = _check(_vc(DIAGRAM.replace("Tank 7", "Line 85"))[0], "diagram")
    assert dfound["state"] == "found" and dfound["checked"] == [85]


def _stream(deltas):
    turn = chat_stream.Turn(id="t", owner=None, conversation_id="c")
    turn.prepare(passages=PASSAGES, verify=True, general=False)
    for d in deltas:
        turn.text(d)
    turn.flush()
    out = []
    while not turn.events.empty():
        out.append(turn.events.get())
    return turn, "".join(e[1]["text"] for e in out if e and e[0] == "delta")


def test_stream_shows_a_block_whole_and_only_when_it_closes():
    pieces = [CHART[i:i + 7] for i in range(0, len(CHART), 7)]
    turn, shown = _stream(["Intro sentence here.\n", *pieces, "\n"])
    assert turn.shown[-1].startswith("```chart\n") and '"check"' not in turn.shown[-1] and turn.shown[-1] in shown
    _half, shown_half = _stream(["Intro.\n", CHART[: len(CHART) // 2]])
    assert "```" not in shown_half and "V-200" not in shown_half


def test_stream_releases_an_invalid_fence_through_the_sentence_gate():
    _turn, shown = _stream(["Intro sentence here.\n```diagram\n", CLAIM + "\n", "```\n"])
    assert "B16.34" not in shown and "```" not in shown and "Intro" in shown


def test_only_the_claude_chat_prompt_asks_for_blocks():
    assert chat_visual_blocks.INSTRUCTIONS in chat_claude_first.SYSTEM_PROMPT
    assert "```chart" in chat_claude_first.SYSTEM_PROMPT and "```diagram" in chat_claude_first.SYSTEM_PROMPT
    for prompt in (answer.SYSTEM_PROMPT, answer.SYSTEM_PROMPT_VERIFIED, chat_documents_compare.SYSTEM_PROMPT):
        assert "```" not in prompt and "TABLES, CHARTS" not in prompt


# ---- every chat answer path ends in ONE final step (`finalize`): no path keeps the AI's own block or its own "check"
FORGED = ('```chart\n{"type": "bar", "title": "Wall 3 mm fails B16.34, reject the datasheet now", "labels": ["Wall"], '
          '"series": [{"name": "t", "values": [42]}], "sources": [1], '
          '"check": {"state": "found", "checked": [42], "missing": [], "ignored": 0}}\n```')
FORGED_SHORT = FORGED.replace("Wall 3 mm fails B16.34, reject the datasheet now", "Wall")


def test_finalize_drops_an_ai_written_check_and_marks_a_block_with_no_passage():
    for passages in ([], PASSAGES):
        clean, counts, _checks = chat_visual_blocks.finalize(f"Intro.\n{FORGED_SHORT}", passages)
        check = _check(clean, passages=passages)
        assert check["state"] == ("no_source" if not passages else "missing") and check["checked"] == []
        assert counts == {"blocks": 1, "numbers_found": 0, "to_be_checked": 1}


def test_finalize_never_keeps_a_sentence_block_or_its_raw_json_with_the_grammar_off(monkeypatch):
    _grammar(monkeypatch, False)
    clean, counts, checks = chat_visual_blocks.finalize(f"Intro.\n{FORGED}", [])
    assert checks == []
    assert "B16.34" not in clean and "```" not in clean and chat_visual_blocks.LEFT_OUT in clean and counts["blocks"] == 0


def _result(kind: str, answer_text: str, passages: list[dict]) -> dict:
    out = {"answer_type": kind, "answer": answer_text, "passages": passages, "verification": None}
    if kind == "generated":
        out["verification"] = {"verified": 0, "total": 0, "method": "quote found on the page"}
    return out


def test_every_result_shape_is_finalized():
    """general (no tools / small talk), generated (the document path, the local lane, the investigation), extract."""
    from app import chat_presentation

    for kind, passages in (("general", []), ("generated", PASSAGES), ("extract", [])):
        res = _result(kind, f"Intro.\n{FORGED_SHORT}", passages)
        chat_visual_blocks.finalize_result(res, chat_presentation.used_passages(res))
        assert "check" not in _block_json(res["answer"])
        (check,) = res["visual_checks"]
        assert check["state"] in ("no_source", "missing") and check["checked"] == [], kind
        if kind == "generated":
            assert res["verification"]["visual_blocks"]["to_be_checked"] == 1


def test_ask_and_the_web_turn_finalize_before_anything_is_stored():
    from app import chat as chat_mod
    from app import main as main_mod

    ask_src = inspect.getsource(chat_mod.ask)
    final = ask_src.index("chat_visual_blocks.finalize_result(result")
    assert final < ask_src.index("chat_presentation.present(result)") < ask_src.index("_insert_message(\n        conn,\n        conversation_id,\n        role=\"assistant\"")
    web_src = inspect.getsource(main_mod)
    assert web_src.index("chat_visual_blocks.finalize_result(result, [])") < web_src.index('role="assistant", text=result["answer"]')
    # the only assistant-message writes are those two
    assert inspect.getsource(chat_mod).count('role="assistant"') == 1 and web_src.count('role="assistant"') == 1


def test_short_verdict_words_are_not_labels_and_tag_digits_are_checked():
    for bad in ("Wall too thin", "Below B16 minimum", "Exceeds limit", "Not compliant", "Acceptable", "Meets spec"):
        assert chat_visual_blocks.parse_diagram(DIAGRAM.split("\n")[1].replace("Tank 7", bad)) is None, bad
    check = _check(DIAGRAM.replace("Tank 7", "Line B16"), "diagram")
    assert check["state"] == "missing" and check["missing"] == [16]


# ---- the third round: the fence rule is shared with the screen and the text is normalised first (the same inputs as vitest)
CASES = json.loads((Path(__file__).resolve().parents[2] / "frontend/src/components/chat/visual/fenceCases.json").read_text())
#: The Gantt and timeline cases (W19) carry their own invented bodies, each with an AI-written "check" that must never survive.
GANTT_BODY = json.dumps({"tasks": [{"id": "A", "label": "ZQ-1 work", "start": "2031-03-03"}], "sources": [1],
                         "check": {"state": "found"}})
TIMELINE_BODY = json.dumps({"events": [{"id": "E", "label": "ZQ-2 letter", "date": "2031-04-01"}], "sources": [1],
                            "check": {"state": "found"}})


#: W19 P9-1: a visual-grammar block, with an AI-written "check" key that must never survive either.
VISUAL_BODY = json.dumps({"v": 1, "kind": "chart", "sources": [1], "check": {"state": "found"},
                          "data": {"fields": [{"name": "Tag", "type": "nominal"}, {"name": "Wall", "type": "quantitative"}], "rows": [["ZQ-1", 42]]},
                          "layers": [{"mark": "bar", "encode": {"x": {"field": "Tag"}, "y": {"field": "Wall"}}}]})


#: Goal 6: a calculation block, with an AI-written "check" (block and item) that must never survive.
CALC_BODY = json.dumps({"items": [{"label": "Test pressure", "op": "product", "check": "agree",
                                   "inputs": [{"name": "Design", "value": 23.5, "unit": "bar"}, {"name": "Factor", "value": 1.5, "unit": ""}],
                                   "result": {"value": 35.25, "unit": "bar"}, "assumed": ["Factor"]}],
                        "sources": [1], "check": {"state": "found"}})


def _fill(text: str, block: str) -> str:
    return (text.replace("<BLOCK>", block).replace("<GANTT>", GANTT_BODY).replace("<TIMELINE>", TIMELINE_BODY)
            .replace("<VISUAL>", VISUAL_BODY).replace("<CALC>", CALC_BODY))


def _kind(case: dict) -> str:
    return ("gantt" if "<GANTT>" in case["text"] else "timeline" if "<TIMELINE>" in case["text"]
            else "visual" if "<VISUAL>" in case["text"] else "calc" if "<CALC>" in case["text"] else "chart")


def test_fence_cases_shared_with_the_screen():
    for case in CASES:
        text = _fill(case["text"], FORGED_SHORT.split("\n")[1])
        found = len(chat_visual_blocks._BLOCK.findall(chat_visual_blocks.normalise(text)))
        assert found == case["blocks"], case["name"]


def test_fence_cases_tables_are_the_screens_tables():
    """pipe_tables follows the screen's fence rule (the same inputs as vitest): a table the screen draws is a table here, and one it
    shows as code is not (reviewer: a forged 'agree' over a table the screen never draws)."""
    body = FORGED_SHORT.split("\n")[1]
    for case in CASES:
        if "tables" in case:
            text = chat_visual_blocks.normalise(_fill(case["text"], body))
            tables = chat_visual_blocks.pipe_tables(text)
            assert len(tables) == case["tables"], case["name"]
            if "last_table_has" in case:  # WHICH table the screen draws last (a forged one inside a fence is never it)
                assert case["last_table_has"] in tables[-1]["body"], case["name"]


def test_reviewer_line_break_and_space_variants_never_keep_an_ai_check():
    body = FORGED_SHORT.split("\n")[1]
    for case in CASES:
        if not case["blocks"]:
            continue
        text = _fill(case["text"], body)
        res = {"answer_type": "general", "answer": text, "verification": None}
        chat_visual_blocks.finalize_result(res, [])
        assert "check" not in _block_json(res["answer"], _kind(case)), case["name"]
        assert [c["state"] for c in res["visual_checks"]] == ["no_source"] * case["blocks"], case["name"]
        assert "\r" not in res["answer"] and "\u00a0" not in res["answer"]


def test_finalize_carries_a_sentence_block_into_the_grammar_labelled_and_drops_its_ai_check():
    clean, counts, checks = chat_visual_blocks.finalize(f"Intro.\n{FORGED}", [])
    assert "```visual" in clean and '"check"' not in clean and counts["blocks"] == 1
    assert checks[0]["state"] == "no_source" and checks[0]["checked"] == []
    assert checks[0]["v1"]["labels"][0]["code"] == "verdict"
