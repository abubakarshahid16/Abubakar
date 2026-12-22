"""THE QUESTION OF A TQ / CFC, read from ALL pages of its form (independent live read of 22 Dec 2026: in 5 of 12 replies the extracted
question lost its substance: the real ask on page 2 never extracted, a hollow "please approve the above proposal" kept as the whole
question, three items listed twice as six). Code only; the model's list is given. Invented forms only."""

from __future__ import annotations

import time

import pytest

from app import technical_queries as tq
from app import technical_query_questions as Q

PAGE_1 = """INVENTED TECHNICAL QUERY FORM
Invented project
Invented form number

Question
CONTRACTOR proposes the following for the invented vessel:
1. The invented vessel nozzle loads are taken from the invented table.
2. The invented vessel shell thickness is checked for the invented wind case."""

PAGE_2 = """3. Which minimum design metal temperature shall apply to the invented vessel shell?

Answer
"""


def _ctx(*pages: str) -> list[dict]:
    return [{"filename": "invented-form.pdf", "page": n, "text": t} for n, t in enumerate(pages, 1)]


def test_the_real_ask_on_page_2_is_part_of_the_question(monkeypatch):
    # the model lists only what page 1 shows; the request section runs onto page 2 and its item 3 is the real ask
    monkeypatch.setattr(Q, "_ask", lambda text: ["The invented vessel nozzle loads are taken from the invented table."] if "nozzle" in text else [])
    out, note = Q.from_pages(_ctx(PAGE_1, PAGE_2))
    words = [p["question"] for p in out]
    assert note == ""
    assert "Which minimum design metal temperature shall apply to the invented vessel shell?" in words
    assert next(p for p in out if "metal temperature" in p["question"])["page"] == 2
    # each item once, intact
    assert sum("nozzle loads" in w for w in words) == 1
    assert any(w.startswith("The invented vessel shell thickness is checked") for w in words)


def test_with_nothing_listed_the_form_question_field_is_read_across_its_pages(monkeypatch):
    monkeypatch.setattr(Q, "_ask", lambda text: [])
    assert Q.from_pages(_ctx(PAGE_1, PAGE_2)) == ([], Q.NONE_FOUND)  # nothing proposed: said, as before
    got = Q.form_question(_ctx(PAGE_1, PAGE_2))
    assert "nozzle loads" in got and "minimum design metal temperature" in got  # the section's page-2 part is part of the question


def _shown(out: list[dict]) -> list[str]:
    """The numbered lines of the composed question, their numbers left out."""
    text = tq.propose_question("", out, "Invented")
    return [line.split(". ", 1)[1] for line in text.splitlines() if line[:1].isdigit() and ". " in line]


def _nothing_lost_nothing_doubled(out: list[dict]) -> list[str]:
    """Every request read (stored) stands in the question shown, and no line shown stands inside another (lead decision, #2329 round 5)."""
    shown = _shown(out)

    def words(text: str) -> str:
        return " " + " ".join(w for w, _n in Q._tokens(text)) + " "

    for p in out:  # whole words, in order and together: "316" is not found inside "316L"
        assert any(words(p["question"]) in words(line) for line in shown), (p["question"], shown)
    toks = [Q._tokens(line) for line in shown]
    assert not any(Q._within(a, b) for a in toks for b in toks), shown
    return shown


def test_a_code_found_request_never_replaces_a_request_the_ai_listed(monkeypatch):
    page = "Invented\nInvented\nInvented\nQuestion: Is the invented header rated for 10 bar?\nRequested reply date: invented"
    monkeypatch.setattr(Q, "_ask", lambda text: ["Is the invented header rated for 10 bar?"])
    out, _note = Q.from_pages(_ctx(page))
    # the AI's request stays first and whole; another reading that holds it is kept too (nothing is dropped), and shown once
    assert [p["question"] for p in out][0] == "Is the invented header rated for 10 bar?"
    assert all("from_above" not in p and "pass" not in p and "joined" not in p for p in out)
    assert len(_nothing_lost_nothing_doubled(out)) == 1
    notes = [n["line"] for n in Q.reading_notes(_ctx(page), out)]
    assert not any("look alike" in n for n in notes)
    if len(out) == 2:
        assert notes[0] == "Two readings of the same request were joined: 1."


def test_an_item_the_model_numbered_and_the_page_lists_is_listed_once(monkeypatch):
    page = "Invented form\nInvented title\nInvented number\n\nPlease confirm each item below:\n1. Invented alpha cable tray spacing is 300 mm.\n2. Invented beta cable tray cover is not needed.\n"
    monkeypatch.setattr(Q, "_ask", lambda text: ["1. Invented alpha cable tray spacing is 300 mm.", "Please confirm each item below:",
                                                 "Invented beta cable tray cover is not needed."])
    out, _note = Q.from_pages(_ctx(page))
    keys = [Q._item_key(p["question"]) for p in out]
    assert len(keys) == len(set(keys))
    assert sum("alpha cable tray" in k for k in keys) == 1 and sum("beta cable tray" in k for k in keys) == 1
    # the composed question numbers each request once too
    text = tq.propose_question("", out, "Invented trays")
    assert text.count("alpha cable tray") == 1 and text.count("beta cable tray") == 1


def test_a_hollow_request_is_replaced_by_what_it_points_at_or_dropped_when_that_is_listed():
    page = ("CONTRACTOR proposes to route the invented drain line below grade with a sealed invented pit.\n\n"
            "Please approve the above proposal.\n")
    assert Q.hollow("Please approve the above proposal.") and Q.hollow("Kindly review and confirm the same.")
    assert not Q.hollow("Please confirm the invented drain line may run below grade.")
    assert not Q.hollow("CONTRACTOR requests COMPANY confirmation on the following two points:")  # a lead-in, never hollow
    got = Q.tidy(["Please approve the above proposal."], page)
    assert got == [{"question": "CONTRACTOR proposes to route the invented drain line below grade with a sealed invented pit."}]
    # the proposal is already listed: the hollow line adds nothing and is dropped
    listed = "CONTRACTOR proposes to route the invented drain line below grade with a sealed invented pit."
    assert Q.tidy([listed, "Please approve the above proposal."], page) == [{"question": listed}]


def test_a_hollow_line_with_content_elsewhere_and_nothing_above_is_dropped_but_never_when_it_is_all_there_is():
    page = "Please approve.\n\nInvented gamma pump seal plan 53B is proposed for the invented service."
    assert Q.tidy(["Please approve.", "Invented gamma pump seal plan 53B is proposed for the invented service."], page) == [
        {"question": "Invented gamma pump seal plan 53B is proposed for the invented service."}]
    assert Q.tidy(["Please approve."], "Please approve.") == [{"question": "Please approve."}]


def test_a_question_read_from_page_1_only_is_said_on_the_query():
    page_2 = "Further, may the invented heater be tested at the invented shop instead of at site?"
    notes = Q.reading_notes(_ctx("Invented form page one with an invented request?", page_2),
                            [{"question": "Invented form page one with an invented request?", "filename": "invented-form.pdf", "page": 1}])
    assert len(notes) == 1
    assert notes[0]["line"] == ("The question was read from page 1 only of invented-form.pdf; page 2 also asks something. Read the form "
                                "before you reply.")
    # every asking page represented: nothing to say
    assert Q.reading_notes(_ctx("Invented one?", page_2), [{"filename": "invented-form.pdf", "page": 1, "question": "Invented one?"},
                                                           {"filename": "invented-form.pdf", "page": 2, "question": page_2}]) == []


# ------------------------------------------------------------------ review A and B of #2329 (invented forms D1, D4, D6, D10, F1)


def _listed(monkeypatch, page: str, model_list: list[str]) -> list[str]:
    monkeypatch.setattr(Q, "_ask", lambda text: list(model_list))
    out, _note = Q.from_pages(_ctx(page))
    return [p["question"] for p in out]


def test_d1_two_numbered_items_where_one_extends_the_other_are_both_kept(monkeypatch):
    page = ("Question\n1. Confirm the invented design pressure of the shell.\n"
            "2. Confirm the invented design pressure of the shell and of the jacket at the invented upset case.\n")
    got = _listed(monkeypatch, page, ["1. Confirm the invented design pressure of the shell.",
                                      "2. Confirm the invented design pressure of the shell and of the jacket at the invented upset case."])
    assert len(got) == 2
    # the AI dropped the marks: the page prints each as its own item, so still two
    got = _listed(monkeypatch, page, ["Confirm the invented design pressure of the shell.",
                                      "Confirm the invented design pressure of the shell and of the jacket at the invented upset case."])
    assert len(got) == 2


def test_d4_roman_items_where_ii_extends_i_are_both_kept(monkeypatch):
    page = ("Question\ni) Advise the invented mu pump speed for the invented duty.\n"
            "ii) Advise the invented mu pump speed for the invented duty at the invented turndown.\n")
    got = _listed(monkeypatch, page, ["i) Advise the invented mu pump speed for the invented duty."])
    assert sum("mu pump speed" in g for g in got) == 2  # ii) read from the section is added, never swallowed by i)


def test_d10_a_lead_in_and_two_near_identical_items_are_three_lines(monkeypatch):
    page = ("Question\nCONTRACTOR requests COMPANY confirmation on the following:\n"
            "1. The invented mu pump speed shall be 2950 rpm.\n2. The invented mu pump speed shall be 2950 rpm at the invented rated flow.\n")
    got = _listed(monkeypatch, page, ["CONTRACTOR requests COMPANY confirmation on the following:",
                                      "1. The invented mu pump speed shall be 2950 rpm.",
                                      "2. The invented mu pump speed shall be 2950 rpm at the invented rated flow."])
    assert len(got) == 3


def test_a_cut_copy_of_one_item_is_shown_once_as_the_whole_item(monkeypatch):
    page = ("Question\n1. The invented heater is proposed with an invented shell of the invented grade. Please confirm the invented "
            "grade is acceptable for the invented duty.\n")
    monkeypatch.setattr(Q, "_ask", lambda text: ["Please confirm the invented grade is acceptable for the invented duty.",
                                                 "1. The invented heater is proposed with an invented shell of the invented grade. Please "
                                                 "confirm the invented grade is acceptable for the invented duty."])
    out, _ = Q.from_pages(_ctx(page))
    shown = _nothing_lost_nothing_doubled(out)
    assert len(shown) == 1 and Q._unit_key(shown[0]).startswith("the invented heater")
    assert [n["line"] for n in Q.reading_notes(_ctx(page), out)] == ["Two readings of the same request were joined: 1."]


def test_d6_a_hollow_line_that_points_at_nothing_is_never_replaced_by_the_header_above():
    page = "INVENTED QUERY FORM\nQuery No: ZQ-001\nDate: invented\nSubject: invented\n\nPlease review and confirm.\n"
    assert Q.tidy(["Please review and confirm."], page) == [{"question": "Please review and confirm."}]
    # a pointing hollow line whose paragraph above is the header: kept as it is, never the header
    assert Q.tidy(["Please review and confirm the above."], page) == [{"question": "Please review and confirm the above."}]


def test_f1_the_section_paragraph_is_never_added_twice_beside_the_hollow_lines_replacement(monkeypatch):
    para = ("The invented contractor proposes to replace the invented gate valves with invented ball valves of the same invented "
            "rating in the invented utility service.")
    page = f"INVENTED FORM\ninvented\ninvented\n\nQuery\n{para}\n\nKindly review and confirm the same.\n"
    got = _listed(monkeypatch, page, ["Kindly review and confirm the same."])
    assert sum("ball valves" in g for g in got) == 1
    assert not any(g.startswith("Query") for g in got)  # the section label is not glued in front


def test_q11_a_request_cut_to_its_last_sentence_is_put_back_whole(monkeypatch):
    para = ("The invented contractor proposes an invented bolt grade for the invented flanges of the invented cooling water "
            "header, as the specified invented grade is not available within the invented schedule.")
    page = f"INVENTED FORM\ninvented\ninvented\n\nQuery\n{para}\n\nPlease confirm this is acceptable.\n"
    assert Q.hollow("Please confirm this is acceptable.")
    got = _listed(monkeypatch, page, ["Please confirm this is acceptable."])
    assert any("invented bolt grade" in g for g in got) and "Please confirm this is acceptable." not in got


@pytest.mark.parametrize("first, second", [
    ("- Confirm the invented design pressure of the shell.", "- Confirm the invented design pressure of the shell and of the jacket."),
    ("1.1 Confirm the invented design pressure of the shell", "1.2 Confirm the invented design pressure of the shell and of the jacket"),
    ("Item 1: Confirm the invented design pressure of the shell.", "Item 2: Confirm the invented design pressure of the shell and of the jacket."),
    ("Confirm the invented design pressure of the shell.", "Confirm the invented design pressure of the shell and of the jacket."),
    ("(a) Confirm the invented design pressure of the shell.", "(b) Confirm the invented design pressure of the shell and of the jacket."),
])
@pytest.mark.parametrize("listing", ["both", "both unmarked", "shorter only", "longer only"])
def test_one_request_inside_another_is_kept_shown_once_and_said(monkeypatch, first, second, listing):
    # bullets, "1.1 ", "Item 1:", unnumbered paragraphs, lettered items (reviews A and B of #2329, rounds 2 to 4): never dropped,
    # whatever the AI lists; shown once as the longer; said as joined, never as "look alike"
    page = f"Question\n{first}\n\n{second}\n"
    model = {"both": [first, second], "both unmarked": [Q._unit_key(first), Q._unit_key(second)], "shorter only": [first],
             "longer only": [second]}[listing]
    monkeypatch.setattr(Q, "_ask", lambda text: list(model))
    out, _ = Q.from_pages(_ctx(page))
    shown = _nothing_lost_nothing_doubled(out)
    assert len(shown) == 1 and "of the jacket" in shown[0], shown
    notes = [n["line"] for n in Q.reading_notes(_ctx(page), out)]
    assert not any("look alike" in n for n in notes), notes
    if len(out) == 2:
        assert "Two readings of the same request were joined: 1." in notes


@pytest.mark.parametrize("page, model", [
    # D1: item 2 wraps onto a second printed line
    ("Question\n1. Confirm the invented design pressure of the shell.\n2. Confirm the invented design pressure of the shell and of the "
     "jacket\nat the invented upset case.\n",
     ["1. Confirm the invented design pressure of the shell."]),
    # D4: ii) wraps onto a second printed line
    ("Question\ni) Advise the invented mu pump speed for the invented duty.\nii) Advise the invented mu pump speed for the invented duty\n"
     "at the invented turndown of the invented train.\n",
     ["i) Advise the invented mu pump speed for the invented duty."]),
    # an unnumbered asking paragraph over two printed lines after a shorter one
    ("Question\nPlease confirm the invented flare header size.\n\nPlease confirm the invented flare header size for the invented\n"
     "relief case of the invented column.\n",
     ["Please confirm the invented flare header size."]),
])
def test_a_wrapped_item_is_never_lost(monkeypatch, page, model):
    # review A of #2329, round 4: a distinct item whose text wraps to a second line was dropped with no note
    monkeypatch.setattr(Q, "_ask", lambda text: list(model))
    out, _ = Q.from_pages(_ctx(page))
    shown = _nothing_lost_nothing_doubled(out)
    tail = page.rstrip().splitlines()[-1].rstrip(".")
    assert any(tail in line for line in shown), shown  # the wrapped end of the longer item is in the question shown


def test_two_near_equal_requests_neither_inside_the_other_are_both_shown_and_said(monkeypatch):
    first, second = "Confirm the invented design pressure of the shell.", "Confirm the invented design pressures of the shells."
    page = f"Question\n{first}\n\n{second}\n"
    monkeypatch.setattr(Q, "_ask", lambda text: [first, second])
    out, _ = Q.from_pages(_ctx(page))
    assert len(_nothing_lost_nothing_doubled(out)) == 2
    assert [n["line"] for n in Q.reading_notes(_ctx(page), out)] == [
        "Two requests look alike in invented-form.pdf (page 1): both are kept. Read the form before you reply."]


def test_the_section_paragraph_is_never_shown_beside_the_listed_items_it_holds(monkeypatch):
    # review B of #2329, round 3: two dash bullets and a closing line; the AI lists the three; the section reading of the paragraph
    # (the last bullet and the closing line) must not show as a fourth item
    page = ("INVENTED QUERY FORM\nInvented project\nForm ZQ-TQ-0050\n\nQuery\nCONTRACTOR proposes the following changes to the invented "
            "pump:\n- Seal plan 53B is used instead of seal plan 52 for the invented pump.\n- The casing drain valve of the invented pump "
            "is deleted.\nPlease confirm the above changes are acceptable.\n")
    listed = ["Seal plan 53B is used instead of seal plan 52 for the invented pump.", "The casing drain valve of the invented pump is deleted.",
              "Please confirm the above changes are acceptable."]
    monkeypatch.setattr(Q, "_ask", lambda text: list(listed))
    out, _ = Q.from_pages(_ctx(page))
    assert len(_nothing_lost_nothing_doubled(out)) <= 3
    assert not any("look alike" in n["line"] for n in Q.reading_notes(_ctx(page), out))


def test_the_passage_budget_counts_each_request_once(monkeypatch):
    from app import technical_query_auto as auto

    page = "Question\n1. Confirm the invented design pressure of the shell.\n2. Confirm the invented design pressure of the shell and of the jacket.\n"
    monkeypatch.setattr(Q, "_ask", lambda text: ["1. Confirm the invented design pressure of the shell.",
                                                 "2. Confirm the invented design pressure of the shell and of the jacket."])
    out, _ = Q.from_pages(_ctx(page))
    one = [{"question": "Confirm the invented design pressure of the shell and of the jacket.", "filename": "invented-form.pdf", "page": 1}]
    assert auto.app_budget({"proposed_question": tq.propose_question("", out, "Invented")}) == auto.app_budget(
        {"proposed_question": tq.propose_question("", one, "Invented")})


def test_a_bare_numbered_ask_is_not_listed_beside_the_real_requests(monkeypatch):
    page = "Question\n1. The invented pump speed shall be 2950 rpm at the invented rated flow.\n2. Please advise.\n"
    got = _listed(monkeypatch, page, ["1. The invented pump speed shall be 2950 rpm at the invented rated flow."])
    assert got == ["1. The invented pump speed shall be 2950 rpm at the invented rated flow."]


def test_a_request_of_the_section_that_could_not_be_placed_is_said():
    page = ("Question\n1. Confirm the invented design pressure of the invented shell.\n"
            "2. Advise the invented test medium for the invented jacket.\n")
    notes = Q.reading_notes(_ctx(page), [{"filename": "invented-form.pdf", "page": 1,
                                          "question": "1. Confirm the invented design pressure of the invented shell."}])
    assert [n["line"] for n in notes] == ["1 request of the request section of invented-form.pdf is not in the question shown (page 1). "
                                          "Read the form before you reply."]


def test_new_patterns_read_long_runs_once():
    hostile = " " * 50_000 + "x"
    started = time.perf_counter()
    Q.hollow(hostile)
    Q._item_key(hostile)
    Q.fold([{"question": m + hostile} for m in ("", "1.", "(", "Item 1:", "-", "1.1")] + [{"question": "y" * 3000}, {"question": "y" * 2999 + "z"}])
    T = Q._tokens
    assert Q._near(T("y " * 50 + "a"), T("y " * 50 + "b")) and not Q._near(T("y" * 3000 + "a"), T("y" * 3000 + "b"))
    Q._unit_key("item " + hostile)
    Q._paragraph_above("Please confirm the above.", ("Label: " + hostile + "\n") * 3 + "\n\nPlease confirm the above.")
    Q._header([hostile, "a:" + hostile])
    Q.section_requests([{"filename": "f", "page": 1, "text": hostile}])
    Q.section_requests([{"filename": "f", "page": 1, "text": "Invented\nInvented\nInvented\nQuestion\n" + hostile}])
    Q.reading_notes([{"filename": "f", "page": 1, "text": hostile}, {"filename": "f", "page": 2, "text": hostile + "?"}], [])
    assert time.perf_counter() - started < 2.0


def test_the_same_request_in_two_attached_files_is_shown_once_and_said_under_the_longer():
    short = {"question": "Confirm the invented design pressure of the shell.", "filename": "invented-form.pdf", "page": 1}
    long = {"question": "Confirm the invented design pressure of the shell and of the jacket.", "filename": "invented-form.docx", "page": 1}
    ctx = [{"filename": "invented-form.pdf", "page": 1, "text": "Question\n" + short["question"]},
           {"filename": "invented-form.docx", "page": 1, "text": "Question\n" + long["question"]}]
    for out in ([short, long], [long, short]):
        assert len(_nothing_lost_nothing_doubled(out)) == 1
        joined = [(n["filename"], n["line"]) for n in Q.reading_notes(ctx, out) if "were joined" in n["line"]]
        assert joined == [("invented-form.docx (question)", "Two readings of the same request were joined: 1.")]


# review A of #2329, round 5: requests that differ only by a whole word, a number or a limiting word are DIFFERENT requests
DIFFERENT = [
    ("Confirm the invented trim material is 316.", "Confirm the invented trim material is 316L."),
    ("Confirm the invented flange rating is class 150.", "Confirm the invented flange rating is class 1500."),
    ("Confirm the invented pipe wall is schedule 40.", "Confirm the invented pipe wall is schedule 40S."),
    ("Confirm a 5 mm invented corrosion allowance for the shell.", "Confirm a 15 mm invented corrosion allowance for the shell."),
    ("Use a 5 mm invented corrosion allowance for the shell.", "Do not use a 5 mm invented corrosion allowance for the shell."),
    ("State the invented design temperature of the shell.", "State the invented design temperature of the shell for hot service only."),
    ("Confirm the invented test procedure is acceptable.", "Confirm the invented test procedure is acceptable is not required."),
    # review A of #2329 at 8051ff1b: a condition, an alternative or a carve-out added weakens the shorter demand
    ("Confirm the invented test pressure of the shell.", "Confirm the invented test pressure of the shell excl. the jacket."),
    ("Confirm the invented test pressure of the shell.", "Confirm the invented test pressure of the shell excl the jacket."),
    ("Confirm the invented test pressure of the shell.", "Confirm the invented test pressure of the shell if the jacket is fitted."),
    ("Provide the invented calculation for the shell.", "Provide the invented calculation for the shell or the jacket."),
    ("State the invented test pressure of the shell.", "State the invented test pressure of the shell: N/A."),
    ("Confirm the invented test pressure of the shell.", "Confirm the invented test pressure of the shell except for the jacket."),
    ("Confirm the invented test pressure of the shell.", "Confirm the invented test pressure of the shell subject to the jacket test."),
    ("Confirm the invented test pressure of the shell.", "Confirm the invented test pressure of the shell unless otherwise agreed."),
]


@pytest.mark.parametrize("first, second", DIFFERENT)
@pytest.mark.parametrize("marks", [("", ""), ("1. ", "2. "), ("(a) ", "(b) ")])
@pytest.mark.parametrize("files", ["one file", "two files"])
def test_different_requests_are_never_joined(first, second, marks, files):
    name2 = "invented-form.pdf" if files == "one file" else "invented-form.docx"
    a = {"question": marks[0] + first, "filename": "invented-form.pdf", "page": 1}
    b = {"question": marks[1] + second, "filename": name2, "page": 1}
    ctx = [{"filename": "invented-form.pdf", "page": 1, "text": "Question\n" + a["question"] + ("\n" + b["question"] if files == "one file" else "")}]
    if files == "two files":
        ctx.append({"filename": name2, "page": 1, "text": "Question\n" + b["question"]})
    for out in ([a, b], [b, a]):
        assert len(Q.fold(out)) == 2 and not any(p.get("joined") for p in Q.fold(out))
        shown = _nothing_lost_nothing_doubled(out)
        assert len(shown) == 2, shown
        notes = [n["line"] for n in Q.reading_notes(ctx, out)]
        assert not any("were joined" in n for n in notes), notes
        if files == "one file":  # two requests of one form that read alike: both shown, and said
            assert any("look alike" in n and "both are kept" in n for n in notes), notes


@pytest.mark.parametrize("first, second", DIFFERENT)
def test_the_e_mail_question_never_hides_a_different_request(first, second):
    # the e-mail says the longer; the attachment's shorter is a different request and is listed (and the other way round)
    for said, item in ((second, first), (first, second)):
        text = tq.propose_question(said, [{"question": item, "filename": "invented-form.pdf", "page": 1}], "Invented")
        assert "1. " + item in text, text
    # an item the e-mail says word for word, or inside a longer sentence that adds nothing limiting, is not listed again
    text = tq.propose_question("Please reply. " + first + " Thank you.", [{"question": first, "filename": "f", "page": 1}], "Invented")
    assert "1. " not in text


def test_join_and_look_alike_checks_are_quick_on_long_requests():
    import random

    rng = random.Random(7)
    vocab = [f"invented{n}" for n in range(30)]
    base = [rng.choice(vocab) for _ in range(400)]
    near = []
    for n in range(60):
        words = list(base)
        words[rng.randrange(400)] = f"other{n}"
        near.append({"question": " ".join(words), "filename": "f", "page": 1})
    huge = [{"question": f"invented{n} " + "x" * 50_000, "filename": "f", "page": 1} for n in range(60)]
    for proposals in (near, huge):
        started = time.perf_counter()
        Q.fold(proposals)
        Q.reading_notes([{"filename": "f", "page": 1, "text": "Question"}], proposals)
        tq.propose_question("", proposals, "Invented")
        assert time.perf_counter() - started < 2.0
