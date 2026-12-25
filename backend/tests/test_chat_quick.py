"""Known questions answered at once by code, and a contract question searched more than once (owner, 25 Dec 2026: "too slow", "not easy to
read"). Invented records only; no model, no network."""

from __future__ import annotations

import pytest

from app import (
    answer,
    answer_sections,
    chat,
    chat_agentic,
    chat_claude_first,
    chat_quick,
    chat_tools,
    db,
    intent,
)
from tests.test_chat_queries import (  # noqa: F401 - autouse: invented queries on an invented day
    storage,
)

TYPED = "can you tell me that mya klkl cotnractssa r eorganzied and seachable and also what i ahve to do tody"
FILES = ("c1", "c2", "c3", "s1")


@pytest.fixture
def files(storage):  # noqa: F811
    with db.connect() as conn:
        for n, (doc, role, number, status) in enumerate((
            ("c1", "CONTRACT_DOCUMENT", "INV-9001", "ready"), ("c2", "CONTRACT_DOCUMENT", "INV-9001", "ready"),
            ("c3", "CONTRACT_DOCUMENT", "INV-9003", "failed"), ("s1", "COMPANY_STANDARD", "INV-STD-1", "ready"),
        )):  # fmt: skip
            conn.execute("INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) VALUES (?,?,?,1,?,?,3,?)",
                         (doc, f"Invented {doc}.pdf", f"sha{n}", f"{doc}.pdf", status, "2026-12-23T08:00:00Z"))  # fmt: skip
            conn.execute("INSERT INTO document_classification (document_id,document_role,document_number,suggested_by) VALUES (?,?,?,'rules')", (doc, role, number))


def ask(question, allowed=FILES, user="u1", **kw):
    return chat_quick.answer(question, allowed=frozenset(allowed), user_id=user, **kw)


@pytest.mark.parametrize("question,parts", (
    (TYPED, {"library": ["contracts"], "today": True}),
    ("are my contracts organised and searchable, and what do I have to do today", {"library": ["contracts"], "today": True}),
    ("are my contracts in the library searchable", {"library": ["contracts"]}), ("are my contract documents searchable", {"library": ["contracts"]}),
    ("what do i have to do today", {"today": True}), ("what are my tasks today", {"today": True}),
    ("give me latest news of our project and what i have to do today", {"today": True, "news": True}),
    ("also tell em zorvo news priejct nwews", {"news": True}), ("news about the zorvo gas project", {"news": True}),
    ("whats new in the app this week", {"new": True}), (chat_quick.NEW_ASK, {"new": True}),
))  # fmt: skip
def test_known_questions_are_read_typing_mistakes_included(question, parts):
    assert chat_quick.read(question) == {"library": [], "today": False, "news": False, "new": False, **parts}


@pytest.mark.parametrize("question", (
    "", "hello", "open ones", "the closed ones", "are my ISO standards searchable", "are my IFC documents searchable", "are my HVDC contracts searchable",
    "what is new in project 4 this week", "what do i have to do today on job 5", "is my library unorganised", "are my contacts searchable",
    "what is new in the app and what do i have to do next week", "any news on the warranty", "any news on the leak", "any news from the client", "news of the permit",
    "what should we do now?", "what do we do next", "what do we have to do first with this", "is this document searchable", "is this contract organised", "can you organise my library", "search my library", "views", "are welding contracts searchable", "who has to do what today", chat_quick.DECIDE_ASK, "search my contracts for penalties", "what is due today",
    "what tq do i have to do today", "what must the contractor do now", "what do our contracts say about work", "what do i have to do today for CFC-101",
    "how do i search documents", "what is the latest standard", "what is a gate valve", "any news from the contractor", "any news on the delay penalties",
    "news about the valve datasheet", "news on CFC 12", "any news about ahmed and what do i have to do today for welding", "what must we do first in the gas field project",
))  # fmt: skip
def test_a_word_that_could_be_a_condition_leaves_the_question_to_the_others(question):
    assert chat_quick.read(question) is None and ask(question) is None


def test_the_figures_are_the_registers_and_the_pages_own(files):
    library, today = ask(TYPED)["quick"]["parts"]
    assert library["head"] == "Mostly: 2 of 3 files of your contracts can be searched."
    said = " ".join(p["text"] for p in library["points"])
    assert "1 cannot be searched." in said and "2 files share 1 number with another file. A person must say which one is in force." in said
    assert today["head"] == "Start today with the 2 late contractor questions."
    assert [p["text"] for p in today["points"]] == [
        "2 contractor questions are late: TQ-9053, CFC-7. The longest is 4 days late.", "1 contractor question is due today.", "3 replies are written and wait for an engineer to check.",
        "2 approved replies have no sending recorded: check first whether a reply already went out."]
    assert today["points"][0]["to"] == "/technicalQueries?show=overdue"


def test_new_this_week_counts_what_came(files):
    (part,) = ask(chat_quick.NEW_ASK)["quick"]["parts"]
    assert part["head"] == "In the last 7 days 4 contractor questions and 4 papers came in."


@pytest.mark.parametrize("question,mine", (
    ("wich reviews are not singed", True), ("show me all reviews waiting for a signature", True), ("how many unsigned reviews", True), ("which reviews are signed", False), ("which reviews are not assigned", False), ("which reviews do not need a signature", False), ("how do i sign a review", False), ("is a signature needed for a review", False), ("how many reviews wait for me to sign", False),
    ("which valve reviews are not signed", False), ("which letters are not signed", False), ("which reviews are not signed by the contractor", False), ("review the pump datasheet", False),
))  # fmt: skip
def test_the_reviews_that_wait_for_a_signature_are_the_dashboards_own(files, monkeypatch, question, mine):
    from app import main

    scopes = []
    monkeypatch.setattr(main, "review_dashboard_figures", lambda scope: (scopes.append(scope), {"awaiting_document_ids": ["c1", "c2", "c3", "s1"]})[1])
    assert chat_quick.asks_unsigned_reviews(question) is mine
    if mine:
        (part,) = ask(question)["quick"]["parts"]
        assert part["head"] == "4 reviews wait for a signature." and part["points"][0]["to"] == "/review?show=unsigned" and scopes[0].allowed_document_ids == frozenset(FILES)
        assert part["points"][0]["text"].startswith("The newest are: ") and part["points"][0]["text"].endswith(", and 1 more.")
        assert ask(question)["context_document_ids"] == ["c1", "c2", "c3"]  # a grant taken away withholds the names too
    else:
        assert ask(question) is None


def test_open_work_is_never_called_nothing(files):
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET due_at='2027-01-03' WHERE id='q09'")
        conn.execute("DELETE FROM query_drafts")
        conn.execute("UPDATE technical_queries SET status='received', due_at=NULL WHERE id NOT IN ('q09')")
    (part,) = ask("what do i have to do today")["quick"]["parts"]
    assert part["head"].startswith("Nothing is late or due today") and "10 contractor questions are still open. The next is due in 10 days." in part["points"][0]["text"]


def test_news_with_the_web_search_switched_on_goes_its_own_way(files):
    assert ask("project news", web=True) is None and ask("what do i have to do today", web=True)


def test_what_a_person_may_not_open_or_see_is_not_counted(files):
    assert ask("are my contracts searchable", allowed=("c1", "s1"))["quick"]["parts"][0]["head"] == "Yes, the one file of your contracts can be searched."
    assert ask("are my contracts searchable", allowed=())["quick"]["parts"][0] == {"head": "I find no contracts that you may open in the app.", "points": []}
    assert "9099" not in str(ask("what do i have to do today")) and "Nothing waits" in ask("what do i have to do today", user=None)["quick"]["parts"][0]["head"]


def test_a_question_without_a_deadline_is_said_and_news_is_never_guessed(files):
    got = ask("what do i have to do today")["quick"]
    assert "3 open questions have no confirmed deadline, so they cannot show as late." in got["how"] and got["next"]["ask"] == chat_quick.DECIDE_ASK
    news = ask("project news")
    assert news["answer"].startswith(f"**{chat_quick.NO_NEWS}**") and news["quick"]["next"]["ask"] == chat_quick.NEW_ASK and news["passages"] == []


@pytest.mark.parametrize("question,starts", ((TYPED, "**Mostly: 2 of 3"), ("hi", "Hello! What would you like to know?")))
def test_in_chat_no_model_is_asked_and_the_answer_reopens(files, monkeypatch, question, starts):
    def never(*a, **k):
        raise AssertionError("a model was asked")

    monkeypatch.setattr(chat_claude_first, "answer", never)
    monkeypatch.setattr(chat_agentic, "answer", never)
    chat_id = chat.create_conversation(owner_user_id="u1")["id"]
    said = chat.ask(chat_id, question, allowed_document_ids=frozenset(FILES), model="claude")["assistant_message"]
    assert said["text"].startswith(starts) and not said.get("notices")
    if question == TYPED:
        assert len(said["quick"]["parts"]) == 2 and chat.get_messages(chat_id, allowed_document_ids=frozenset(FILES))[-1]["quick"] == said["quick"]


# ---------------------------------------------------------------------------------------------------------------- answers from the papers


def test_a_contract_question_is_known_by_its_words():
    for question in ("what are the delay penalties and is there a maximum", "who pays for the insurance", "what is the order of precedence", "is there a retention",
                     "can we extend the warrenty", "what is the penelty", "when is paymant due", "liabilty of the contractor"):  # one slip of the fingers
        assert chat_agentic.about_contract_terms(question), question
    for question in ("what is a gate valve", "maximum pressure of the pump", "validation of the compilation", "detention time of the separator", "insulation thickness", "assurance", ""):
        assert not chat_agentic.about_contract_terms(question), question


def test_the_contracts_come_first_for_such_a_question_and_only_the_readable_ones(monkeypatch):
    asked = []

    def search(self, query, within):
        asked.append(within)
        return [{"chunk_id": f"h-{d}", "document_id": d} for d in sorted(within)]

    monkeypatch.setattr(chat_agentic.agentic_rag.Loop, "_search", search)
    monkeypatch.setattr(chat_agentic.ChatInvestigation, "_with_standards", lambda self, q, within: [{"chunk_id": "r", "document_id": "report"}, {"chunk_id": "h-c1", "document_id": "c1"}])
    run = object.__new__(chat_agentic.ChatInvestigation)
    run.contract_terms, run._held_contracts = True, frozenset({"c1", "c2", "hidden"})
    within = frozenset({"report", "c1", "c2"})
    assert [h["chunk_id"] for h in run._contracts_too("delay", within, run._with_standards("delay", within))] == ["h-c1", "h-c2", "r"]
    assert asked == [frozenset({"c1", "c2"})]
    run.contract_terms = False
    assert [h["chunk_id"] for h in run._contracts_too("delay", within, run._with_standards("delay", within))] == ["r", "h-c1"]


def test_a_letter_seen_only_in_part_is_said(files):
    seen = [{"document_id": "c1", "page_start": 2, "page_end": 2}, {"document_id": "c2", "page_start": 1, "page_end": 3}]
    note = chat_tools.part_read_note(db.connect(), seen)
    assert "document c1 has 3 pages and you have not seen page 1, 3" in note and "c2" not in note and "Invented" not in note
    with db.connect() as conn:
        conn.execute("UPDATE documents SET page_count = 40 WHERE id = 'c1'")
    assert chat_tools.part_read_note(db.connect(), seen) == ""


@pytest.mark.parametrize("written,mark", (
    ('It is so [S3 "the exact words here"].', 'It is so [S3 "the exact words here"].'),
    ("It is so [S27 Schedule Z and its Attachments].", "It is so [S27]."),
    ("It is so [S1, S2].", "It is so [S1] [S2]."),
    ('It is so [S1 "one two three", S2 "four five six"].', 'It is so [S1 "one two three"] [S2 "four five six"].'),
    ('So [S1 "one two three" and "four five six"].', 'So [S1 "one two three"] [S1 "four five six"].'),
    ('So [S1, S2 "one two three"].', 'So [S1] [S2 "one two three"].'),
    ("So [S4 SS316 datasheet], [S5 CLASS3 pipe], [S1-S3].", "So [S4], [S5], [S1] [S2] [S3]."),
    ('"type A", S2 "grade five" steel [S1]', '"type A", S2 "grade five" steel [S1]'),
    ("It is so [S17 [X] Process; [X] Piping].", "It is so [S17]."),
    ('It is so [S17 "[X] Invented box ticked"].', 'It is so [S17 "X Invented box ticked"].'),
    ("No mark here [see note].", "No mark here [see note]."),
))  # fmt: skip
def test_a_mark_with_more_than_the_quote_in_it_is_cleaned_and_no_quote_is_made_up(written, mark):
    assert answer.clean_marks(written) == mark


def test_a_line_that_only_says_what_comes_next_is_not_part_of_the_answer():
    assert chat_claude_first._only_narrates("Let me look for that in your documents.")
    assert not chat_claude_first._only_narrates('The limit is five units [S1 "five units"].')


def test_every_way_of_writing_from_papers_is_told_to_answer_first():
    for system in (chat_claude_first.system_prompt(), chat_agentic._labelled_system(chat_agentic.SYSTEM)):
        assert answer_sections.WRITE in system and answer_sections.SEARCH_RULE in system
    assert intent.SAID_BY_CODE < set(intent.SMALL_TALK)


def test_an_older_revision_stands_last_and_is_named(files, monkeypatch):
    from app import technical_query_revisions

    monkeypatch.setattr(technical_query_revisions, "_older", lambda conn, allowed: frozenset({"c1"}))
    monkeypatch.setattr(chat_agentic.ChatInvestigation, "_with_standards", lambda self, q, within: [{"document_id": "c1"}, {"document_id": "c2"}])
    run = object.__new__(chat_agentic.ChatInvestigation)
    run.contract_terms, run.readable = False, frozenset(FILES)
    assert [h["document_id"] for h in run._search("warranty", run.readable)] == ["c2", "c1"]
    assert "older revision" in run.label(db.connect(), "c1") and "older revision" not in run.label(db.connect(), "c2")


PAGE = [{"document_id": "c1", "filename": "Invented", "page_start": 1, "page_end": 1, "text": "The notice is given within 30 days of the event."}]
PROVED = 'Notice is due within 30 days [S1 "within 30 days of the event"].'


@pytest.mark.parametrize("sentence", (
    "So plan for 45 days.", "The penalty is 30% per day.", "Notice is not required within 30 days.", "The Contractor shall indemnify COMPANY for all losses without limit.",
))  # fmt: skip
def test_only_the_line_without_a_source_is_unconfirmed(sentence):
    def labels(text):
        clean, checked, _claims, _removed = answer.verify_claims(f"[Evidence: verified contract fact]\n{text}", PAGE, evidence_labels=True)
        return [(s["label"], clean.split("\n")[s["line"]]) for s in checked["evidence_labels"]["sections"]]

    proved, doubt, again = labels(f"- {PROVED}\n- {sentence}\n- {PROVED}")
    assert proved[0] == again[0] == answer_sections.CONTRACT and doubt == (answer_sections.UNVERIFIED, f"- {sentence}")
    ((label, _line),) = labels(f"{PROVED} {sentence}")  # in one line with it: the whole line is in doubt
    assert label == answer_sections.UNVERIFIED
    assert len(labels(f"- {PROVED}\n- {PROVED}\n\n{PROVED}")) == 1  # nothing wrong: one part, one label


@pytest.mark.parametrize("text, doubtful", (
    (f"The cap is 15 percent:\n- {PROVED}\n- The limit is 20 percent.", ("The cap is 15 percent:", "- The limit is 20 percent.")),
    (f"{PROVED}\nThe owner may end it at any time without cause.\nThe limit is 20 percent.", ("The owner may end it at any time without cause.",)),
))  # fmt: skip
def test_a_line_that_proves_nothing_never_stands_under_its_neighbours_verified(text, doubtful):
    clean, checked, _claims, _removed = answer.verify_claims(f"[Evidence: verified contract fact]\n{text}", PAGE, evidence_labels=True)
    lines, starts = clean.split("\n"), {s["line"]: s["label"] for s in checked["evidence_labels"]["sections"]}
    for line in doubtful:
        assert starts[max(n for n in starts if n <= lines.index(line))] == answer_sections.UNVERIFIED


def test_quoted_words_that_cannot_be_read_whole_are_never_passed_over():
    good = '"within 30 days of the event"'
    for rest in (", 'the owner's right to cancel at will'", " and \u2018sent by registered post only\u2019", ', "sent by registered post only', " ('sent by registered post only')", "/'sent by registered post only'"):
        text = f"[Evidence: verified contract fact]\nNotice is due within 30 days and must be sent by post [S1 {good}{rest}]."
        (section,) = answer.verify_claims(text, PAGE, evidence_labels=True)[1]["evidence_labels"]["sections"]
        assert section["label"] == answer_sections.UNVERIFIED, rest


def test_a_bold_first_line_with_a_source_is_the_answer_and_carries_its_own_label():
    for quote, label in (("within 30 days of the event", answer_sections.CONTRACT), ("sent by registered post", answer_sections.UNVERIFIED)):
        text = f'[Evidence: verified contract fact]\n**Notice is due within 30 days [S1 "{quote}"].**'
        (row,) = answer.verify_claims(text, PAGE, evidence_labels=True)[1]["evidence_labels"]["sections"]
        assert row["label"] == label and row["line"] == row["until"] == 0


def test_a_picture_reading_never_becomes_a_verified_fact_when_a_lead_in_goes():
    seen = [PAGE[0] | {"ai_reading": True}]
    lead = 'The clause states [S1 "within 30 days of the event"]:'
    (row,) = answer.verify_claims(f"[Evidence: verified contract fact]\n{PROVED} {lead}", seen, evidence_labels=True)[1]["evidence_labels"]["sections"]
    assert row["label"] == answer_sections.UNVERIFIED
    (row,) = answer.verify_claims(f"[Evidence: verified contract fact]\n{PROVED} {lead}", PAGE, evidence_labels=True)[1]["evidence_labels"]["sections"]
    assert row["label"] == answer_sections.CONTRACT


def test_a_table_without_outer_bars_is_one_part():
    text = "[Evidence: verified contract fact]\nItem | Value\n---|---\nCasing | 47 mm\nCover | 12 mm"
    assert len(answer.verify_claims(text, PAGE, evidence_labels=True)[1]["evidence_labels"]["sections"]) == 1


def test_a_part_says_where_it_ends():
    text = f"## Rule\n[Evidence: verified contract fact]\n{PROVED}\n- {PROVED}\n\n## Advice\nSend it early."
    clean, checked, _claims, _removed = answer.verify_claims(text, PAGE, evidence_labels=True)
    (row, *_rest) = checked["evidence_labels"]["sections"]
    assert clean.split("\n")[row["until"]].startswith("- Notice") and row["until"] > row["line"]


@pytest.mark.parametrize("mark", ('[S1 "within 30 days of the event", S2]', '[S1 "within 30 days of the event" and S99]'))
def test_a_source_named_beside_a_good_quote_is_still_checked(mark):
    assert ("[S2]" in answer.clean_marks(mark)) != ("[S99]" in answer.clean_marks(mark))
    text = f"[Evidence: verified contract fact]\nNotice is due within 30 days and no valve is fire safe {mark}."
    (section,) = answer.verify_claims(text, PAGE, evidence_labels=True)[1]["evidence_labels"]["sections"]
    assert section["label"] == answer_sections.UNVERIFIED


def test_a_quote_that_is_not_there_still_makes_the_whole_part_unconfirmed():
    page = [{"document_id": "c1", "filename": "Invented", "page_start": 1, "page_end": 1, "text": "The notice is given within 30 days of the event."}]
    text = '[Evidence: verified contract fact]\nNotice must be sent by post [S1 "within 30 days of the event" and "sent by registered post only"].'
    (section,) = answer.verify_claims(text, page, evidence_labels=True)[1]["evidence_labels"]["sections"]
    assert section["label"] == answer_sections.UNVERIFIED


def test_a_paper_the_gate_holds_back_is_not_named_by_the_note(files, monkeypatch):
    seen = [{"document_id": "c1", "page_start": 2, "page_end": 2, "text": "x"}]
    monkeypatch.setattr(chat_tools, "_dispatch", lambda *a, **k: (chat_tools.ToolRun("search_documents", {}, "Searched", True, list(seen)), None))
    kw = {"allowed_document_ids": frozenset(FILES), "pages_used": []}
    assert "document c1 has 3 pages" in chat_tools.dispatch("search_documents", {}, may_send=lambda ids: ids, **kw)[0].caveat
    assert "c1" not in chat_tools.dispatch("search_documents", {}, may_send=lambda ids: set(), **kw)[0].caveat


def test_beside_a_page_the_assistant_opens_with_that_pages_own_state(files, monkeypatch):
    """The owner's screen of the Reviews page, 25 Dec 2026: it opened with contractor questions. The words are Chat's own, and only over what the person may open."""
    from app import access, main

    monkeypatch.setattr(main, "review_dashboard_figures", lambda scope: {"awaiting_document_ids": [d for d in ("c1", "s1") if scope.may_read(d)]})
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset(FILES), unrestricted=False)
    for page, question in (("review", "Which reviews wait for a signature?"), ("letters", "Which letters need a reply?"), ("documents", "Are my documents searchable?"), ("standards", "Are my standards searchable?")):
        here = chat_quick.beside(page, scope)
        (part,) = ask(question)["quick"]["parts"]
        assert here["title"] and (here["head"], here["points"]) == (part["head"], part["points"])
    assert ask("Which letters are about money?") is not None  # the other ready question of the Letters list
    assert chat_quick.beside("review", scope)["head"] == "2 reviews wait for a signature."
    assert chat_quick.beside("review", access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"c1"}), unrestricted=False))["head"] == "1 review waits for a signature."
    assert chat_quick.beside("dashboard", scope) is None and chat_quick.beside(None, scope) is None


def test_the_letters_that_wait_stand_in_the_opening(files, monkeypatch):
    """The owner's screen of Chat, 25 Dec 2026: the opening knew only TQs and CFCs while letters waited. The menu's own count."""
    from app import access, letters

    def row(state=letters.OPEN, side=letters.IN, late=0):
        return {"side": side, "state": state, "days_late": late, "reference": "L-1", "document_id": None}

    held: list = []
    monkeypatch.setattr(letters, "overview", lambda scope, today: {"rows": held})
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset(FILES), unrestricted=False)
    assert chat_quick.letters_wait(scope) is None
    held += [row(late=3), row(), row(state=letters.WRITTEN, late=9), row(side=letters.OUT)]
    got = chat_quick.letters_wait(scope)
    assert got == {"text": "2 letters need our reply, 1 past the reply date", "late": 1, "ask": "Which letters need a reply?"} and chat_quick.asks_letters(got["ask"])
    held[:] = [row()]
    assert chat_quick.letters_wait(scope)["text"] == "1 letter needs our reply"
