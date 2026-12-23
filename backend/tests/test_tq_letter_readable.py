"""A TQ / CFC reply a manager reads in one pass (owner, 17 Dec 2026: "hard to read for a manager and not senior-engineer writing"):

  A. each item's heading sentence ('<subject> \u2013 <standing>.') stands on its own line, its sentences under it; its words and its
     evidence entry are unchanged (the Word letter too);
  B. a quote that stops short (ends on a function word, or a long quote stopping inside its source's sentence) is LABELLED in the
     evidence and its sentence carries the wavy mark; its words and class are never changed (the quote check still passes it);
  C. the app is told how an item reads (answer first, at most three supporting sentences, one action, 30 words, no semicolons, whole
     quotes after a colon), with the #2306 stance rules unchanged; an app-style answer is read through `host_model.parse_json`.
Invented values only; no model, no network."""

from __future__ import annotations

import json

from app import technical_query_letter as L
from app import technical_query_reply_format as F

PASSAGE = "The invented pit depth shall be checked by the contractor before starting the excavation works. Other text follows."
CUT = "shall be checked by the contractor before starting the"
WHOLE = "The invented pit depth shall be checked by the contractor before starting the excavation works."
CITES = [{"label": "S1", "evidence_id": "e1", "document_id": "d1", "page": 3, "exact_quote": CUT},
         {"label": "S2", "evidence_id": "e2", "document_id": "d1", "page": 3, "exact_quote": WHOLE}]
EVIDENCE = [{"id": "e1", "document_id": "d1", "exact_quote": PASSAGE, "authority": "contract_requirement", "source_name": "Invented Spec Z",
             "source_kind": "contract document"},
            {"id": "e2", "document_id": "d1", "exact_quote": PASSAGE, "authority": "contract_requirement", "source_name": "Invented Spec Z",
             "source_kind": "contract document"}]  # fmt: skip


def _draft(answer: str) -> dict:
    return {"answer": answer, "model": "claude (through MCP) invented-app-model", "system": True, "citations_json": json.dumps(CITES),
            "unresolved_json": "[]", "assumptions_json": "[]", "id": "d1", "version": 1}  # fmt: skip


# ------------------------------------------------------------------ A. item headings


def test_item_heading_reads_a_subject_and_a_short_standing_only():
    for yes in ("Invented pit depth \u2013 clarified.", "2. Invented cable route \u2013 not accepted.", "Invented room height — accepted on a condition",
                "**Invented duct size - clarified.**"):  # fmt: skip
        assert L.item_heading(yes), yes
    for no in ("COMPANY does not accept the reduced invented height.", "The pump - which is new - runs.",
               "Invented height \u2013 the contractor shall revise the layout and resubmit it.", "Clause 7.2 requires 3,650 mm \u2013 see below.",
               "", "A \u2013 b c d e f g h i j k l \u2013 clarified."):  # fmt: skip
        assert not L.item_heading(no), no


def test_an_inline_item_heading_gets_its_own_line_and_keeps_its_evidence():
    answer = ("**Company evaluation**\n"
              "Invented pit depth \u2013 clarified [S2]. COMPANY confirms the depth [S2]. The contractor shall resubmit the pit drawing. "
              "Invented cable route \u2013 not accepted. The route crosses the invented road [S2].\n")  # fmt: skip
    out = L.split(_draft(answer), EVIDENCE)
    heads = [line for line in out["lines"] if len(line) == 1 and line[0].get("head")]
    assert [h[0]["t"].strip() for h in heads] == ["Invented pit depth \u2013 clarified.", "Invented cable route \u2013 not accepted."]
    # the sentences under each heading are a paragraph of their own; nothing is lost or renumbered
    texts = [" ".join(p["t"].strip() for p in line) for line in out["lines"]]
    assert texts.index("Invented pit depth \u2013 clarified.") + 1 == texts.index(
        "COMPANY confirms the depth. The contractor shall resubmit the pit drawing.")
    assert [e["n"] for e in out["evidence"]] == list(range(1, 6))
    assert all(e["in_letter"] for e in out["evidence"])
    assert "Invented pit depth \u2013 clarified.\nCOMPANY confirms" in out["text"]


def test_the_word_letter_prints_an_item_heading_as_its_own_bold_paragraph():
    from app.technical_query_docx import letter_xml

    out = L.split(_draft("Invented pit depth \u2013 clarified [S2]. COMPANY confirms the depth [S2].\n"), EVIDENCE)
    xml = letter_xml(out, team=False)
    assert xml.count("<w:p>") + xml.count("<w:p ") == 2
    assert "<w:b/>" in xml.split("COMPANY confirms")[0]


# ------------------------------------------------------------------ B. a quote cut short


def test_quote_cut_short_rules():
    assert L.quote_cut_short(CUT)  # ends on "the"
    assert L.quote_cut_short("the invented words of", None)
    # a short complete quote is never cut (#2310 review A): under four words, or running to its source sentence's end
    assert not L.quote_cut_short("Class A", None)
    assert not L.quote_cut_short("Class A", "The invented pump shall be Class A rated.")
    agreed = "The invented route shall be to be agreed upon. Other text."
    assert not L.quote_cut_short("to be agreed upon", agreed)
    assert not L.quote_cut_short("route shall be to be agreed upon.", agreed)
    assert L.quote_cut_short("to be agreed upon", None)  # no source known: the function-word rule applies
    assert not L.quote_cut_short(WHOLE, PASSAGE)  # a whole sentence
    assert not L.quote_cut_short("not less than 3650 mm", PASSAGE)  # short exact operative words: never labelled for where it stops
    assert not L.quote_cut_short("", PASSAGE)
    long_cut = "The invented pit depth shall be checked by the contractor before starting"
    assert L.quote_cut_short(long_cut, PASSAGE)  # long, and the source's sentence goes on after it
    assert not L.quote_cut_short(long_cut, None)  # no source known: only the function-word rule applies
    assert not L.quote_cut_short("invented words not in the passage at all here today", PASSAGE)


def test_a_cut_quote_is_labelled_and_marked_never_rewritten():
    answer = f'Clause 4 requires the depth to be [S1 "{CUT}"] excavation. Clause 4 states: [S2 "{WHOLE}"]\n'
    out = L.split(_draft(answer), EVIDENCE)
    first, second = out["evidence"][:2]
    assert first["flag"] and first["why"] == L.CUT_WHY
    assert any(c.startswith(L.CUT_LABEL) for c in first["checks"])
    assert first["class"] not in ("unverified", "recommendation")  # the quote WAS found: its class stays
    assert CUT in first["sentence"]  # the AI's words are kept as written
    assert not second["flag"] and not any(c.startswith(L.CUT_LABEL) for c in second["checks"])
    assert out["flagged"] == 1


# ------------------------------------------------------------------ C. the app is told how an item reads


def test_the_app_instruction_carries_the_writing_rules_and_keeps_the_stance_rules():
    for words in ("answer first", "at most one supporting sentence", "No sentence longer than 22 words", "No semicolons",
                  "introduced with a colon", "Prefer a paraphrase with the clause number"):  # fmt: skip
        assert words in F.INSTRUCTION, words
    assert "In `stances`, give EVERY evaluation paragraph its stance" in F.INSTRUCTION
    assert F.SCHEMA["properties"]["stances"]["items"]["properties"]["stance"]["enum"] == list(F.STANCES)
    assert "stances" in F.SCHEMA["required"]


def test_an_app_style_answer_is_read_by_the_lanes_parser_and_lays_out_item_by_item():
    from app.aim_review import host_model

    obj = {"evaluation": ["Invented pit depth \u2013 clarified [S2]. COMPANY confirms the depth [S2]. The contractor shall resubmit the "
                          "pit drawing [S2]."],
           "resolution": ["Resubmit the invented pit drawing."], "next_step": None, "basis": ["Invented Spec Z clause 4 [S2]"],
           "position": None, "information_required": [], "stances": [{"paragraph": 1, "stance": "confirmed", "sources": [2]}]}  # fmt: skip
    raw = "I have drafted the reply below.\n```json\n" + json.dumps(obj) + "\n```\nLet me know if you want changes."
    parsed = host_model.parse_json(raw, F.KEYS)
    assert parsed == obj
    text = F.assemble(raw)
    assert "I have drafted" not in text and "Let me know" not in text
    out = L.split(_draft(text), EVIDENCE)
    heads = [line[0]["t"].strip() for line in out["lines"] if len(line) == 1 and line[0].get("head")]
    assert heads == ["Invented pit depth \u2013 clarified."]
    assert out["flagged"] == 0  # every sentence cites the source its stance rests on: nothing held


# ------------------------------------------------------------------ #2310 review A


def test_an_accepting_heading_with_no_citation_is_held_whatever_the_stance():
    from app.answer import QUERY_POSITION_LABEL

    for standing in ("accepted", "no objection", "agreed"):
        para = f"Invented pit depth \u2013 {standing}. The invented route crosses the road [S2]."
        for stance in ("not_accepted", "information_only", "not_yet_confirmed"):
            held = F.held_paragraph(para, {"stance": stance, "sources": {2}}, False)
            assert held.split("[S2]")[0].count(QUERY_POSITION_LABEL) == 1, (standing, stance)
            assert held.count(QUERY_POSITION_LABEL) == 1  # the cited sentence is not held by it
        cited = F.held_paragraph(f"Invented pit depth \u2013 {standing} [S2].", {"stance": "not_accepted", "sources": {2}}, False)
        assert QUERY_POSITION_LABEL not in cited  # a heading citing its source is not held by this rule
    for standing in ("not accepted", "clarified", "rejected"):
        para = f"Invented pit depth \u2013 {standing}. The route crosses the road [S2]."
        assert QUERY_POSITION_LABEL not in F.held_paragraph(para, {"stance": "not_accepted", "sources": {2}}, False), standing
    assert L.heading_accepts("Invented pit depth \u2013 accepted.")
    assert not L.heading_accepts("Invented pit depth \u2013 not accepted.")


def test_a_bulleted_basis_line_keeps_its_bullet_and_is_never_a_heading():
    from app.technical_query_docx import letter_xml

    for line in ("- Invented Spec Z clause four \u2013 agreed.", "* Invented Spec Z \u2013 clarified.", "\u2022 Invented Spec Z \u2013 accepted."):
        assert not L.item_heading(line), line
    out = L.split(_draft("**Basis**\n- Invented Spec Z clause four \u2013 agreed [S2].\n"), EVIDENCE)
    assert not any(p.get("head") for line in out["lines"] for p in line)
    xml = letter_xml(out, team=False)
    assert "ListBullet" in xml


def test_a_heading_does_not_quote_what_its_own_item_says_but_never_loses_a_condition():
    """Scores of 22 Dec 2026: each item opened with a long quote its next sentence said again."""
    from app import technical_query_letter as L

    def head(quote, sentence):
        lines = [[{"t": "Evaluation"}], [{"t": f"Pit depth \u2013 accepted \u201c{quote}\u201d.", "head": True}, {"t": sentence}]]
        L._not_said_twice(lines)
        return lines[1][0]["t"]

    said = "COMPANY accepts it, because the Drawing allows a pit depth of 3 m."
    assert "\u201c" not in head("the drawing allows a pit depth of 3 m", said)
    for more in ("the drawing allows a pit depth of 4 m", "the drawing allows a pit depth of 3 m unless water is found", "the walls are lined with brick on every side"):
        assert more in head(more, said)
    for quote, sentence in (
        ("cable reuse is allowed for indoor areas", "COMPANY accepts the cable reuse, which is allowed."),
        ("the cable shall not be reused in the north area", "The cable may be reused in the area. The north tray is not part of this query."),
        ("5 m for pipes and 3 m for cables", "3 m for pipes and 5 m for cables."),
        ("reuse is allowed", "No reuse is allowed."),
        ("reuse is allowed", "The contractor can't say reuse is allowed."),
        ("the tolerance is \u00b13 mm", "The tolerance is 3 mm."),
        ("the temperature is - 5 degrees", "The temperature is 5 degrees."),
    ):
        assert quote in head(quote, sentence)


def test_a_clause_quoted_after_a_whole_sentence_stands_under_basis_and_a_condition_stays_beside_it():
    from app import technical_query_letter as L

    twice: list[tuple[str, str]] = []
    only = "\u201cthe lid is taken only after a witnessed test\u201d"

    def shown(text: str, *rest: str) -> list[str]:
        entry = {"sources": [{"label": "S1", "page": 7}, {"label": "S2", "page": 9}], "cited_as": [(q.strip("\u201c\u201d"), "S1") for q in (a, b, only)] + twice}
        lines = [[{"t": t, "n": entry}] for t in (text, *rest)]
        L._quotes_to_basis(lines, {"S1": "Invented plan", "S2": "Invented list"})
        return [" ".join(p["t"] for p in row) for row in lines]

    a, b = "\u201cany invented change is sent to COMPANY\u201d", "\u201cCONTRACTOR keeps the invented lid closed\u201d"
    assert shown(f"The lid goes to COMPANY {a} {b}.") == ["The lid goes to COMPANY.", "", "**Basis**", f"- Invented plan, page 7: {a}", f"- Invented plan, page 7: {b}"]
    # under the Basis that is there, before the section after it; a quote the list prints already is not printed again
    assert shown(f"The lid goes to COMPANY {a}.", "**Basis**", "- Invented schedule", "", "**Next steps**") == [
        "The lid goes to COMPANY.", "**Basis**", "- Invented schedule", f"- Invented plan, page 7: {a}", "", "**Next steps**"]  # fmt: skip
    assert shown(f"The lid goes to COMPANY {a}.", "**Basis**", f"- Invented plan {a}") == ["The lid goes to COMPANY.", "**Basis**", f"- Invented plan: {a}"]
    assert shown(f"The lid is accepted {only}.") == [f"The lid is accepted ({only})."]
    assert shown(f"The lid is accepted only after a test {only}.")[0] == "The lid is accepted only after a test."
    for same in (f"The invented clause states that {a}.", f"The invented clause says: {a}.", "The lid is listed as \u201cClass 300\u201d.", f"The lid {a} is blue.", "\u201cinvented"):
        assert shown(same) == [same]
    # the paper is the one the quote was given with; a quote with no paper to name stays where it is
    twice.append(("the lid is painted in blue", "S2"))
    assert shown("The lid is painted blue \u201cthe lid is painted in blue\u201d.")[-1] == "- Invented list, page 9: \u201cthe lid is painted in blue\u201d"
    assert shown("The lid is painted blue \u201cthe lid is painted green all over\u201d.") == ["The lid is painted blue (\u201cthe lid is painted green all over\u201d)."]
    # words that turn a decision: a risk, a time, a limit, a receipt
    for turn in ("the lid is taken at CONTRACTOR risk alone", "the lid is taken following receipt of the drawing", "the lid is taken during the first year",
                 "the lid is taken provided a test is made", "the lid is not less than 4 mm thick", "the lid is taken in writing by COMPANY"):  # fmt: skip
        twice.append((turn, "S1"))
        assert shown(f"The lid is accepted \u201c{turn}\u201d.") == [f"The lid is accepted (\u201c{turn}\u201d)."], turn
