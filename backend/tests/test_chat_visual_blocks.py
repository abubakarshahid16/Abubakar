"""Charts and diagrams in a chat answer: the claim check lets a block through untouched, the check still removes an uncited figure
beside it, the stream shows a block whole or not at all, and ONLY the Claude chat lane's prompt asks for blocks. Invented values."""

from app import answer, chat_claude_first, chat_documents_compare, chat_stream, chat_visual_blocks

PASSAGES = [{"text": "The design pressure of vessel V-100 is 12 bar and the design temperature is 85 C.", "document_id": "d1", "page_start": 1}]
CHART = '```chart\n{"type": "bar", "title": "Pressure", "y_label": "Pressure", "unit": "bar", "labels": ["V-100", "V-200"], "series": [{"name": "Design", "values": [12, 99]}], "sources": [1]}\n```'
DIAGRAM = '```diagram\n{"direction": "LR", "nodes": [{"id": "a", "label": "Pump"}, {"id": "b", "label": "Tank 7"}], "edges": [{"from": "a", "to": "b", "label": "water"}], "sources": [1]}\n```'


def test_stash_and_restore_round_trip():
    text = f"Here it is:\n{CHART}\nDone."
    stashed, blocks = chat_visual_blocks.stash(text)
    assert blocks == [CHART] and "```" not in stashed and not any(c.isdigit() for c in stashed.split("\n")[1])
    assert chat_visual_blocks.restore(stashed, blocks) == text


def test_other_fences_and_unfinished_blocks_are_left_alone():
    for text in ("```python\nx = 12\n```", '```chart\n{"type": "bar"'):
        assert chat_visual_blocks.stash(text) == (text, [])


def test_claim_check_keeps_the_block_but_still_removes_an_uncited_figure():
    text = f'The design pressure is 12 bar [S1 "design pressure of vessel V-100 is 12 bar"].\nThe wall is 40 mm thick.\n{CHART}\n{DIAGRAM}'
    clean, verification, _claims, removed = answer.verify_claims(text, PASSAGES)
    assert CHART in clean and DIAGRAM in clean
    assert "40 mm" not in clean and removed == 1
    assert verification["verified"] == 1


def test_a_figure_inside_a_block_is_not_counted_as_a_claim():
    clean, verification, _c, removed = answer.verify_claims(CHART, PASSAGES)
    assert clean == CHART and removed == 0 and verification["total"] == 0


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
    assert CHART in shown and turn.shown[-1] == CHART
    half, shown_half = _stream(["Intro.\n", CHART[: len(CHART) // 2]])
    assert "```" not in shown_half and "bar" not in shown_half


def test_only_the_claude_chat_prompt_asks_for_blocks():
    assert chat_visual_blocks.INSTRUCTIONS in chat_claude_first.SYSTEM_PROMPT
    assert "```chart" in chat_claude_first.SYSTEM_PROMPT and "```diagram" in chat_claude_first.SYSTEM_PROMPT
    for prompt in (answer.SYSTEM_PROMPT, answer.SYSTEM_PROMPT_VERIFIED, chat_documents_compare.SYSTEM_PROMPT):
        assert "```" not in prompt and "TABLES, CHARTS" not in prompt
