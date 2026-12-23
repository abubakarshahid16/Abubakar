"""A reply reads as a letter: proof stays beside it, and naming a document is not a figure to be checked (22 Dec 2026). Invented text."""
import json

import pytest

from app import answer as A
from app import technical_query_letter as L

PASSAGES = [
    {"text": "The Contractor shall provide a double seal at every invented purge point and update the drawing ZZ-DRW-9021."},
    {"text": "9001 Invented attachment Note QN- 0903. The seal is given to avoid mixing and to follow the invented plan. The gap is 40 mm."},
]
SAID = "the seal is allowed only after a witnessed test"


def letter(answer: str) -> dict:
    """The letter of a reply as it is stored: through the quote check first, then split."""
    stored, *_ = A.verify_claims(answer, [{"text": f"In general {SAID}. A second reading by the maker is needed."}], dropped=[], label_failed=True)
    return L.split({"answer": stored, "citations_json": json.dumps([{"label": "S1", "exact_quote": SAID}])}, [])


def test_a_heading_and_the_source_list_do_not_repeat_the_words_a_sentence_prints():
    out = letter(f'**Company evaluation**\nPurge seal \u2013 not accepted [S1 "{SAID}"]. COMPANY does not take the invented part [S1 "{SAID}"].\n\n'
                 f'**Basis**\n- Invented schedule, clause on parts [S1 "{SAID}"].\n- Invented plan [S1 "A second reading by the maker is needed"].')  # fmt: skip
    assert out["text"].count(SAID) == 1 and f"the invented part (\u201c{SAID}\u201d)" in out["text"]
    assert "A second reading by the maker is needed" in out["text"]  # printed nowhere else: stays
    assert "Purge seal \u2013 not accepted." in out["text"]


@pytest.mark.parametrize("raw", [True, False])
@pytest.mark.parametrize("body", [
    'The seal is allowed after a test [S1 "{q}"].',  # the sentence says most of the words, so it does not print the quote
    'Numbers compared: 40 mm (invented) against 50 mm (needed); difference 10 mm [S1 "{q}"].',  # goes to the panel, not the letter
    "COMPANY has read the request.",
])  # fmt: skip
def test_a_condition_never_leaves_the_whole_letter(body, raw):
    answer = (f'**Company evaluation**\nPurge seal \u2013 clarified [S1 "{SAID}"]. {body.format(q=SAID)}\n\n'
              f'**Basis**\n- Invented schedule [S1 "{SAID}"].')  # fmt: skip
    out = L.split({"answer": answer, "citations_json": json.dumps([{"label": "S1", "exact_quote": SAID}])}, []) if raw else letter(answer)
    assert "only after a witnessed test" in out["text"]


def test_an_item_never_loses_its_condition_to_another_item():
    out = letter(f'**Company evaluation**\nPurge seal \u2013 accepted [S1 "{SAID}"]. COMPANY has no further comment.\n\n'
                 f'Vent part \u2013 not accepted [S1 "{SAID}"]. COMPANY does not take the invented part [S1 "{SAID}"].')  # fmt: skip
    first = out["text"].split("Vent part")[0]
    assert "only after a witnessed test" in first and out["text"].count(SAID) == 2


def test_a_section_after_the_source_list_is_text_again():
    out = letter(f'COMPANY does not take the invented part [S1 "{SAID}"].\n\n**Basis**\n- Invented schedule [S1 "{SAID}"].\n\n'
                 f'**Next steps**\nThe maker of the part agrees to this rule [S1 "{SAID}"].')  # fmt: skip
    assert out["text"].count(SAID) == 2


def test_a_source_line_that_leans_on_its_quote_keeps_it():
    out = letter(f'COMPANY does not take the invented part [S1 "{SAID}"].\n\n**Basis**\n- The invented schedule states [S1 "{SAID}"].')
    assert out["text"].count(SAID) == 2


def held(text: str, passages=PASSAGES) -> bool:
    out, *_ = A.verify_claims(text, passages, dropped=[], label_failed=True)
    return "to be checked" in out


SEAL = '[S1 "shall provide a double seal at every invented purge point"]'
MIX = '[S2 "The seal is given to avoid mixing"]'


@pytest.mark.parametrize("text", [
    f"The contractor updates drawing ZZ-DRW-9021 {SEAL}.",
    f"Clarification 9001 gives the reason for the seal {MIX}.",
    f"Design Note QN-0903 asks for a double seal at every purge point {SEAL} {MIX}.",  # the source that prints the name is cited too
])  # fmt: skip
def test_a_name_the_cited_page_prints_is_not_a_figure_to_check(text):
    assert not held(text)


@pytest.mark.parametrize("text", [
    f"Design Note QN-0999 asks for a double seal at every purge point {SEAL}.",  # printed nowhere
    f"Design Note QN-0903 asks for a double seal at every purge point {SEAL}.",  # printed only on a page not cited
    f"Clarification 9002 gives the reason for the seal {MIX}.",
    f"Clarification 9001 gives the reason for the seal {SEAL}.",
    f"Design Note QN-0903 asks for a seal gap of 55 mm {MIX}.",  # a real figure stays checked
    f"The gap in Table QN-0903 55 mm applies {MIX}.",  # nor does the figure after a name become a table's number
])  # fmt: skip
def test_an_unprinted_name_or_a_wrong_figure_is_still_held(text):
    assert held(text)


@pytest.mark.parametrize("claim, here, elsewhere", [
    ("Pump P-0102 has a raised face flange", "P-0101", "P-0102"),
    ("The rating is CL-0150", "CL-0300", "CL-0150"),
    ("The bolts follow specification A193-B7", "bolts A193-B8M", "A193-B7"),
    ("Datasheet P-0102 has a raised face flange", "Datasheet for pump P-101A", "P-0102"),
    ("Design Note QN-0903 asks for the flange", "Design Note MEC-17", "See Design Note QN-0903"),
    ("The required response 60 seconds applies", "60 minutes", "none"),
    ("The response 40 % applies", "40 bar", "none"),
    ("Clarification 30 covers the flange", "Page 30 of 90", "none"),
    ("Response 7 covers the flange", "See clause 7 Flanges", "none"),
    ("Clarification 55 covers the flange", "gap 0.55 mm", "none"),
    ("The line size is 5-CL150", "2.5-CL150", "none"),
])  # fmt: skip
def test_a_name_the_cited_page_does_not_print_is_never_verified_from_another_page(claim, here, elsewhere):
    passages = [{"text": f"The invented flange shall be raised face with a spiral gasket. {here}."}, {"text": f"Other page: {elsewhere}."}]
    if A.ground_numbers(f"{claim} [S1].", passages)[1]:  # what the figure check held before this step is held still
        assert held(f'{claim} [S1 "shall be raised face with a spiral gasket"].', passages)


def test_long_text_is_read_fast():
    import time

    start = time.monotonic()
    A._without_printed_names("Design Note QN-0903 applies.", [{"text": " " * 100_000 + "x"}, {"text": " -" * 50_000}])
    A._without_printed_names("A-" * 50_000 + " response " * 10_000, PASSAGES)
    L._not_said_twice([[{"t": "\u201cinvented " * 20_000, "n": None}], [{"t": "a \u201cb\u201d " * 20_000, "n": None, "head": True}]])
    assert time.monotonic() - start < 3


def test_the_document_list_is_read_once_for_all_the_sources_of_a_query(monkeypatch):
    from app import technical_query_contracts as C
    from app.aim_review import library

    reads = []
    rows = [{"id": "d1", "document_role": "COMPANY_STANDARD", "title": "Invented one"}, {"id": "d2", "document_role": C.ROLE, "title": "Two"}]
    monkeypatch.setattr(library, "library", lambda conn, within=None, **_k: reads.append(1) or [r for r in rows if r["id"] in within])
    one = {d: C.source_of(None, d) for d in ("d1", "d2", "d3")}
    reads.clear()
    assert C.sources_of(None, ["d1", "d2", "d3", "d1"]) == one and len(reads) == 1


def test_chat_is_unchanged():
    out, _v, _c, removed = A.verify_claims(f"Design Note QN-0903 asks for a double seal {SEAL}.", PASSAGES)
    assert removed == 1 and "0903" not in out


def test_the_reply_rules_say_conflict_first_and_aim_short():
    from app.technical_query_reply_format import INSTRUCTION

    assert "IS THERE A CONFLICT" in A._QUERY_REPLY_LEAD and "COMPLETE FIRST" in INSTRUCTION


def test_the_reply_version_is_one_small_read_with_the_persons_own_view(monkeypatch):
    import sqlite3
    from contextlib import nullcontext

    from app import technical_queries as Q

    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE technical_queries(id, owner_user_id, assignee_user_id);"
                       "CREATE TABLE query_drafts(query_id, version);"
                       "INSERT INTO technical_queries VALUES ('q1','ann',NULL),('q2','ann','ben');"
                       "INSERT INTO query_drafts VALUES ('q2',1),('q2',3);")  # fmt: skip
    monkeypatch.setattr(Q, "connect", lambda: nullcontext(conn))
    assert Q.reply_version("q1", "ann", False, False) == 0
    assert Q.reply_version("q2", "ben", False, False) == 3
    assert Q.reply_version("q1", "ben", False, False) is None  # not theirs: the same as not found
    assert Q.reply_version("q1", None, False, False) is None
    assert Q.reply_version("q1", None, True, False) == 0


# ------------------------------------------------------------------ the shortening step (owner, 22 Dec 2026)

import json as _json  # noqa: E402

from app import technical_query_reply_format as _RF  # noqa: E402

def test_the_rules_ask_for_a_complete_reply_before_a_short_one():
    rules = _RF.INSTRUCTION
    assert rules.index("COMPLETE FIRST") < rules.index("20 to 130 words")
    for part in ("There is no conflict", "every condition", "what the scope really covers in full", "whose responsibility", "cost and schedule position"):
        assert part in rules


def test_a_quote_after_a_whole_sentence_stays_only_when_it_changes_what_the_sentence_says():
    from app.technical_query_letter import letter_words

    assert letter_words('The contractor develops the drain design [S1 "the drain design is developed by the contractor"].')[0] == (
        "The contractor develops the drain design.")
    assert "only in remote areas" in letter_words('The clause allows a local vessel [S1 "allowed only in remote areas"].')[0]
    for says in ("cannot be used underground", "prohibited underground", "after written consent", "at the cost of the contractor"):
        assert says in letter_words(f'The clause allows a local vessel [S1 "{says}"].')[0]
    # review of 56ff0870: a decision in words no list held, and its condition only in the quote
    for says, decision in (("on receipt of licensor endorsement in writing", "The deviation is granted"),
                           ("changes are endorsed following licensor review in writing", "COMPANY concurs with the proposal"),
                           ("the deviation is granted on receipt of licensor endorsement", "The licensor deviation endorsement is granted"),
                           ("the substitution is agreed at CONTRACTOR risk", "The substitution is agreed"),
                           ("85 dBA, CONTRACTOR bearing all risk and rectification", "The deviation to 85 dBA is granted"),
                           ("Hydrotest is waived for the piping with full radiography", "Hydrotest is waived for the piping"),
                           ("not less than two metres", "The clearance is two metres"),
                           ("not less than the design pressure of the vessel", "The rating is the design pressure of the vessel"),
                           ("not more than 10 bar", "The pressure is 10 bar"),
                           ("not less than design pressure", "The rating is the design pressure"),
                           ("316L is acceptable in dry gas service", "The use of 316L is acceptable")):  # fmt: skip
        assert says in letter_words(f'{decision} [S1 "{says}"].')[0]
    assert "a clear height" in letter_words('Clause 7.2 requires [S1 "a clear height of the pit"].')[0]


def test_a_condition_the_second_look_drops_stands_in_the_letter_again(monkeypatch):
    """Owner, 22 Dec 2026: "shorter doesn't mean incomplete". The comparison sends a lost condition back to the writer."""
    from app import answer as A
    from app import chat_model, claude_host
    from app import technical_query_reply_format as T
    from app import technical_query_second_look as S

    class Host(claude_host.HostProvider):
        def __init__(self):  # no queue: nothing is written
            pass

    host, asked = Host(), []
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: host)
    reply = {"evaluation": ["The change is not accepted unless the invented owner approves it first [S1]. " + "The invented reason goes on. " * 60], "resolution": ["Submit the revised layout."],
             "basis": ["Invented Standard Q [S1]"], "position": None, "information_required": [],
             "stances": [{"paragraph": 1, "stance": "not_accepted", "sources": [1]}]}  # fmt: skip

    def generate(system, prompt, **kw):
        asked.append(prompt)
        if system == S.COMPARE:
            whole = "unless the invented owner" in prompt.split("THE SHORT LETTER:")[1].split("NOTES OF")[0]
            first = {"n": 1, "verdict": "same", "where": ["unless the invented owner agrees"]} if whole else {"n": 1, "verdict": "changed", "what": "the owner"}
            return {"response": _json.dumps({"points": [first, *({"n": n, "verdict": "left_out", "needed": False} for n in range(2, 62))], "against": []})}
        said = "The change is not accepted unless the invented owner agrees first [S1]." if "YOUR LAST CORRECTION" in prompt else "The change is not accepted [S1]."
        return {"response": _json.dumps(reply if len(asked) == 1 else {**reply, "evaluation": [said]})}

    monkeypatch.setattr(chat_model, "generate", generate)
    with A.query_reply(None):
        out = A._call_model("QUESTION: invented", 5)["response"]
    letter = T.letter_part(out)
    assert len(asked) == 5 and "unless the invented owner agrees first" in letter and "The invented reason" not in letter
    assert "The invented reason goes on." in out  # beside it, for the engineer


_DOC_QUOTE = "Bidder shall follow the Design Basis (Doc. No. 12 Rev. 3) which forms the basis. It applies to all areas"


def test_a_full_stop_inside_a_quotation_never_cuts_it_or_puts_a_label_in_it():
    from app import answer as A
    from app import technical_query_auto as T
    from app import technical_query_unsupported as US

    line = f'COMPANY accepts the basis [S1 "{_DOC_QUOTE}"]. The contractor shall revise the layout.'
    assert A._segments(line) == [f'COMPANY accepts the basis [S1 "{_DOC_QUOTE}"].', "The contractor shall revise the layout."]
    assert len(US.sentences(line)) == 2
    text, verification, _claims, removed = A.verify_claims(line, [{"text": f"x {_DOC_QUOTE} y", "document_id": "d"}], question="q", label_failed=True)
    assert removed == 0 and verification["verified"] == 1 and "to be checked" not in text.split("[S1")[0]
    labelled, _ = US.label(line, [line.split(". The contractor")[0]], [])
    again, counts = T.label_false_quotes(labelled, {1: f"x {_DOC_QUOTE} y"})
    assert _DOC_QUOTE in again and counts["not_found"] == 0


def test_a_false_quotation_with_a_full_stop_in_it_is_still_labelled():
    from app import technical_query_auto as T

    out, counts = T.label_false_quotes(f'COMPANY accepts it [S1 "{_DOC_QUOTE}"]. Next.', {1: "Doc. No. 12 only"})
    assert counts["not_found"] == 1 and T.QUOTE_LABEL in out and f'"{_DOC_QUOTE}"' in out


def test_a_decision_keeps_the_words_of_its_quote_whatever_they_are():
    from app.technical_query_letter import letter_words

    for says, words in (("pending a fresh stress calculation", "The change is accepted"), ("at the contractor's sole risk", "The change is allowed"),
                        ("should COMPANY give its assent", "Accepted by the clause")):
        assert says in letter_words(f'{words} [S1 "{says}"].')[0]


def test_a_paper_not_seen_is_never_the_reason_for_no_conflict_in_what_the_app_is_told():
    """Three of ten scored replies (23 Dec 2026) said "no conflict, as the papers were not seen", and refused cost with it: the request asked for it."""
    from app import answer as A
    from app.technical_query_reply_format import WRITING

    assert "never a reason for" in " ".join(A._QUERY_REPLY_LEAD.split())
    assert "rule that decides the point in either case" in WRITING.split("in a conflict query")[1][:500]
    assert "A reply that decides nothing is no reply" in " ".join(A._QUERY_REPLY_LEAD.split())
    for text in (A._QUERY_REPLY_LEAD, WRITING):
        assert "conflict is shown in the contract documents seen" not in " ".join(text.split()).lower()


def test_the_number_of_a_package_is_no_count_and_a_letter_never_speaks_of_passages():
    from app import corpus

    for name in ("Update the Package 3 documents.", "The Phase 2 drawings are issued again.", "See the Part 1 specifications."):
        assert corpus.bound_counts(name, 99) == (name, 0)
    for count in ("There are 12 standards.", "In this section 12 standards are named.", "The package has 3 documents."):
        assert corpus.bound_counts(count, 99)[1] == 1
    out = letter(f"**Company evaluation**\n{corpus.bound_counts('COMPANY gave 3 documents.', 99)[0]}")
    assert "COMPANY gave 3 documents." in out["text"] and "passages" not in out["text"]
    assert any("counted in the 99 passages" in c for e in out["evidence"] for c in e["checks"])
