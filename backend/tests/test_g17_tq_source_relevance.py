"""Goal 17, the passages a technical query's reply is written from bear on the question (independent live read of 16 Dec 2026: the
cited passages were mostly unrelated to the question, 6 of 7 and 3 of 4). The reranker's score alone let every searched part's best
passage through (the fair share lists each part's best, whatever it is about), so a draft could cite a payment clause for a flange
question. Measured here on INVENTED fixtures: four questions, each with passages on its subject and distractor passages that the
reranker scored above the relevance floor, as the live search did. Precision = on-topic passages / passages handed to the draft.
Invented values only; no model, no network."""

from __future__ import annotations

from app import technical_query_auto as auto
from app import technical_query_relevance as R
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)

ON, OFF = True, False

#: (question, subject, [(passage, rank_score or None for a clause the form cites, item_no, on_topic)])
FIXTURES = [
    (
        "Please confirm the minimum design pressure of the fire water pump discharge flanges. Is Class 300 acceptable per SAES-X-901 "
        "clause 5.2?",
        "Fire water pump flange rating",
        [
            ("5.2 Fire water pump discharge flanges shall be Class 300 minimum.", None, None, ON),
            ("The fire water pump discharge piping shall be designed for the pump shut-off pressure plus 10 percent.", 3.1, None, ON),
            ("Flanges in fire water service shall be raised face, Class 300 minimum.", 1.2, None, ON),
            ("The Contractor shall submit the monthly progress report within five days of month end.", 0.4, None, OFF),
            ("Payment shall be made within 45 days of receipt of a valid invoice.", -0.2, None, OFF),
            ("Potable water storage tanks shall be inspected once a year.", -0.8, None, OFF),
            ("Design reviews shall be held at 30, 60 and 90 percent completion.", -1.0, None, OFF),
        ],
    ),
    (
        "Please confirm the following for the instrument air compressor package:\n"
        "1. Dew point of instrument air at the dryer outlet.\n"
        "2. Material of the air receiver drain valves.",
        "Instrument air package",
        [
            ("Instrument air dew point at the dryer outlet shall be -40 C at line pressure.", 2.0, 1, ON),
            ("Air receiver drain valves shall be stainless steel 316 body.", 0.5, 2, ON),
            ("The instrument air compressor package shall include two 100 percent dryers.", 1.5, None, ON),
            ("Valves in sour service shall comply with the sour service standard.", -0.5, 2, OFF),
            ("The receiving inspection report shall be issued within 48 hours.", -0.9, None, OFF),
            ("Return temperature of the cooling water at the exchanger shall not exceed 45 C.", -0.3, 1, OFF),
        ],
    ),
    (
        "Is galvanizing acceptable instead of painting for the pipe supports in the substation area?",
        "Pipe support coating",
        [
            ("Pipe supports shall be hot-dip galvanized; painting is not required for galvanized pipe supports.", 2.5, None, ON),
            ("Structural steel and pipe supports in substation areas shall be galvanized.", 0.1, None, ON),
            ("The substation building HVAC shall maintain 24 C.", -0.6, None, OFF),
            # shares "painting" and the subject's "coating": still given (a known limit, measured)
            ("Painting of the storage tank roof shall use coating system CS-3.", -0.4, None, OFF),
            ("Hazardous area classification drawings shall be updated at each revision.", -1.1, None, OFF),
        ],
    ),
    (
        "What is the required hydrotest pressure for the carbon steel process piping?",
        "Hydrotest pressure",
        [
            ("Hydrotest pressure for process piping shall be 1.5 times the design pressure.", 3.0, None, ON),
            ("Carbon steel process piping shall be hydrotested before painting at the pressure in the test package.", 0.9, None, ON),
            # a hard distractor: three of the question's words, another subject; the floor keeps it (a known limit, measured)
            ("Carbon steel pressure vessels shall be post weld heat treated above 38 mm.", -0.2, None, OFF),
            ("Hydrotest water shall be of potable quality.", 0.8, None, OFF),
            ("The project schedule shall show the mechanical completion dates.", -0.7, None, OFF),
        ],
    ),
]


def _item(question: str, subject: str, rows) -> dict:
    evidence = [
        {
            "id": f"e{n}", "document_id": f"doc-{n}", "page_start": 1, "page_end": 1, "exact_quote": text, "locator": None,
            "evidence_state": "proposed", "supersession_state": "current", "found_for": auto.key(question),
            "rank_score": score, "item_no": item_no, "on_topic": on,
        }
        for n, (text, score, item_no, on) in enumerate(rows, 1)
    ]
    return {"id": "q-inv", "subject": subject, "title_short": subject, "proposed_question": question, "evidence": evidence}


def measure() -> dict:
    """Over the four fixtures: passages handed to the draft, how many are on topic (precision), and on-topic passages kept (recall)."""
    given = on_given = on_total = 0
    for question, subject, rows in FIXTURES:
        item = _item(question, subject, rows)
        picked = auto.draft_passages(item, frozenset(), set(), unrestricted=True)
        given += len(picked)
        on_given += sum(1 for e in picked if e["on_topic"])
        on_total += sum(1 for e in item["evidence"] if e["on_topic"])
    return {"given": given, "on_topic_given": on_given, "on_topic_total": on_total}


def test_the_draft_reads_only_passages_that_bear_on_the_question():
    m = measure()
    print("relevance fixtures:", m)
    # before this change (origin/main d46f7547): 23 given, 10 on topic (precision 10 of 23); after: 12 given, 10 on topic (10 of 12),
    # every on-topic passage kept. Two distractors are still given, known limits of a word rule: fixture 4's shares three of the
    # question's words on another subject; fixture 3's tank-roof painting shares "painting" and the subject's "coating"
    assert m["on_topic_given"] == m["on_topic_total"] == 10
    assert m["given"] == 12


def test_a_passage_sharing_no_question_word_is_below_the_floor_and_a_cited_one_never_is():
    q = "Is galvanizing acceptable instead of painting for the pipe supports?"
    assert not R.bears_on(q, "", {"exact_quote": "Payment shall be made within 45 days.", "rank_score": 2.0})
    assert not R.bears_on(q, "", {"exact_quote": "Painting of the tank roof shall use system CS-3.", "rank_score": 2.0})  # one word
    assert R.bears_on(q, "", {"exact_quote": "Pipe supports shall be galvanized.", "rank_score": -1.0})
    # a clause the form itself cites (stored with no reranker score) is never dropped, whatever its words
    assert R.bears_on(q, "", {"exact_quote": "Payment shall be made within 45 days.", "rank_score": None})
    # an identifier the question names (a standard, a clause number, a tag) is enough on its own
    assert R.bears_on("Which revision of SAES-X-901 applies?", "", {"exact_quote": "SAES-X-901 governs this item.", "rank_score": 0.0})
    assert R.bears_on("Is clause 7.4.2 met?", "", {"exact_quote": "7.4.2 Coating thickness", "rank_score": 0.0})
    # the subject's words count with the question's (a short question about the subject in its title)
    assert R.bears_on("Is this acceptable?", "Pipe support coating", {"exact_quote": "Pipe supports shall be galvanized.", "rank_score": 0.0})


def test_an_engineers_kept_passage_is_always_given_whatever_its_words():
    question, subject, rows = FIXTURES[0]
    item = _item(question, subject, rows)
    item["evidence"][4]["evidence_state"] = "verified"  # the payment clause, kept by an engineer: their decision
    picked = auto.draft_passages(item, frozenset(), set(), unrestricted=True)
    assert "e5" in {e["id"] for e in picked}


def test_when_no_found_passage_shares_the_questions_words_the_rerankers_choice_stands():
    # a question worded quite unlike its sources: the words cannot tell, so they do not decide (recall kept, said in the module note)
    q = "Kindly advise on the acceptability of the proposed alternative."
    rows = [{"exact_quote": "Flanges shall be Class 300.", "rank_score": 1.0}, {"exact_quote": "Bolts shall be B7.", "rank_score": 0.2}]
    assert R.on_topic(q, "", rows) == rows
    # one passage that does bear on it: the others go
    rows.append({"exact_quote": "An alternative proposed by the Contractor needs written acceptance.", "rank_score": -0.5})
    assert R.on_topic(q, "", rows) == rows[2:]


def test_a_tag_the_question_names_is_enough_and_a_cited_standard_by_its_documents_name_too():
    q = "Which seal plan applies to pump 90-P-9001A?"
    assert R.bears_on(q, "", {"exact_quote": "Seal plan 53B for 90-P-9001A.", "rank_score": -1.0})  # tag + one word
    assert R.bears_on(q, "", {"exact_quote": "90-P-9001A duty: standby.", "rank_score": -1.0})  # the tag alone
    # the question cites the standard; the passage's own words do not name it, its source document does
    q2 = "Is the coating thickness per SAES-X-901 met?"
    row = {"exact_quote": "Minimum dry film 250 micron.", "rank_score": 0.0, "source_name": "SAES-X-901 Rev 3"}
    assert R.bears_on(q2, "", row) and not R.bears_on(q2, "", {**row, "source_name": "Invented spec"})


def test_the_passages_not_given_to_the_draft_are_counted_and_said():
    question, subject, rows = FIXTURES[0]
    item = _item(question, subject, rows)
    left_out, judged = auto.off_subject(item, frozenset(), set(), unrestricted=True)
    assert {e["id"] for e in left_out} == {"e4", "e5", "e6", "e7"} and judged == 7  # the cited clause counts among the found
    shown = auto.annotate_off_subject(item, frozenset(), set(), unrestricted=True)
    assert shown["off_subject_mark"].startswith("4 of the 7 found sources you can see were not given to the draft")
    assert [e["id"] for e in shown["evidence"] if e["not_given_to_draft"]] == ["e4", "e5", "e6", "e7"]
    assert shown["off_subject_mark"] in shown["ready"]["marks"]


def _ab(question: str) -> dict:
    # A: on the subject; B and C: not. Each its own document.
    rows = [("Pipe supports shall be hot-dip galvanized.", 1.0, None, ON),
            ("Payment shall be made within 45 days.", 0.5, None, OFF),
            ("The monthly report is due on day five.", 0.2, None, OFF)]
    return _item(question, "", rows)


def test_a_passage_the_draft_is_given_by_the_fallback_is_never_marked_not_given():
    # the reviewer's A/B case: the only on-topic passage (A) is one this person may not read (or a query's own attachment), so the
    # draft falls back to the reranker's choice and IS given B; B must not be marked "not given"
    q = "Is galvanizing acceptable for the pipe supports?"
    item = _ab(q)
    for allowed, attachments in ((frozenset({"doc-2"}), set()), (frozenset({"doc-1", "doc-2"}), {"doc-1"})):
        given = {e["id"] for e in auto.draft_passages(item, allowed, attachments)}
        shown = auto.annotate_off_subject(item, allowed, attachments)
        assert "e2" in given and shown["off_subject_mark"] is None
        assert not any(e["not_given_to_draft"] for e in shown["evidence"])


def test_the_count_is_over_what_this_person_can_see():
    q = "Is galvanizing acceptable for the pipe supports?"
    item = _ab(q)
    restricted = auto.annotate_off_subject(item, frozenset({"doc-1", "doc-2"}), set())
    assert restricted["off_subject_mark"].startswith("1 of the 2 found sources you can see was not given to the draft")
    everyone = auto.annotate_off_subject(item, frozenset(), set(), unrestricted=True)
    assert everyone["off_subject_mark"].startswith("2 of the 3 found sources you can see were not given to the draft")
