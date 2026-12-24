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
    ("what do i have to do today", {"today": True}), ("what are my tasks today", {"today": True}),
    ("give me latest news of our project and what i have to do today", {"today": True, "news": True}),
    ("also tell em zorvo news priejct nwews", {"news": True}), ("news about the zorvo gas project", {"news": True}),
    ("whats new in the app this week", {"new": True}), (chat_quick.NEW_ASK, {"new": True}),
))  # fmt: skip
def test_known_questions_are_read_typing_mistakes_included(question, parts):
    assert chat_quick.read(question) == {"library": [], "today": False, "news": False, "new": False, **parts}


@pytest.mark.parametrize("question", (
    "", "hello", "open ones", "the closed ones", "views", "are welding contracts searchable", "who has to do what today", chat_quick.DECIDE_ASK, "search my contracts for penalties", "what is due today",
    "what tq do i have to do today", "what must the contractor do now", "what do our contracts say about work", "what do i have to do today for CFC-101",
    "how do i search documents", "what is the latest standard", "what is a gate valve", "any news from the contractor", "any news on the delay penalties",
    "news about the valve datasheet", "news on CFC 12", "any news about ahmed and what do i have to do today for welding", "what must we do first in the gas field project",
))  # fmt: skip
def test_a_word_that_could_be_a_condition_leaves_the_question_to_the_others(question):
    assert chat_quick.read(question) is None and ask(question) is None


def test_the_figures_are_the_registers_and_the_pages_own(files):
    library, today = ask(TYPED)["quick"]["parts"]
    assert library["head"] == "Mostly yes: 2 of 3 files of your contracts can be searched."
    said = " ".join(p["text"] for p in library["points"])
    assert "1 cannot be searched." in said and "2 files share 1 number with another file. A person must say which one is in force." in said
    assert today["head"] == "Start today with the 2 late contractor questions."
    assert [p["text"] for p in today["points"]] == [
        "2 contractor questions are late: TQ-9053, CFC-7. The longest is 4 days late.", "1 contractor question is due today.", "3 replies are written and wait for an engineer to check."]
    assert today["points"][0]["to"] == "/technicalQueries?show=overdue"


def test_new_this_week_counts_what_came(files):
    (part,) = ask(chat_quick.NEW_ASK)["quick"]["parts"]
    assert part["head"] == "In the last 7 days 4 contractor questions and 4 papers came in."


@pytest.mark.parametrize("question,mine", (
    ("wich reviews are not singed", True), ("show me all reviews waiting for a signature", True), ("how many unsigned reviews", True), ("which reviews are signed", False),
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
    else:
        assert ask(question) is None


def test_what_a_person_may_not_open_or_see_is_not_counted(files):
    assert ask("are my contracts searchable", allowed=("c1", "s1"))["quick"]["parts"][0]["head"] == "Yes: 1 of 1 file of your contracts can be searched."
    assert ask("are my contracts searchable", allowed=())["quick"]["parts"][0] == {"head": "I find no contracts that you may open in the app.", "points": []}
    assert "9099" not in str(ask("what do i have to do today")) and "Nothing waits" in ask("what do i have to do today", user=None)["quick"]["parts"][0]["head"]


def test_a_question_without_a_deadline_is_said_and_news_is_never_guessed(files):
    got = ask("what do i have to do today")["quick"]
    assert "3 open questions have no confirmed deadline, so they cannot show as late." in got["how"] and got["next"]["ask"] == chat_quick.DECIDE_ASK
    news = ask("project news")
    assert news["answer"].startswith(f"**{chat_quick.NO_NEWS}**") and news["quick"]["next"]["ask"] == chat_quick.NEW_ASK and news["passages"] == []


@pytest.mark.parametrize("question,starts", ((TYPED, "**Mostly yes"), ("hi", "Hello! What would you like to know?")))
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
    for question in ("what are the delay penalties and is there a maximum", "who pays for the insurance", "what is the order of precedence", "is there a retention"):
        assert chat_agentic.about_contract_terms(question), question
    for question in ("what is a gate valve", "maximum pressure of the pump", ""):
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


@pytest.mark.parametrize("sentence,label", (
    ("So plan for 30 days.", answer_sections.INTERPRETATION),  # its figure stands in the source the part quotes
    ("So plan for 45 days.", answer_sections.UNVERIFIED),
))  # fmt: skip
def test_a_sentence_without_its_own_quote_is_a_reading_only_when_the_quoted_source_holds_its_figures(sentence, label):
    page = [{"document_id": "c1", "filename": "Invented", "page_start": 1, "page_end": 1, "text": "The notice is given within 30 days of the event."}]
    text = f'[Evidence: verified contract fact]\nNotice is due within 30 days [S1 "within 30 days of the event"]. {sentence}'
    (section,) = answer.verify_claims(text, page, evidence_labels=True)[1]["evidence_labels"]["sections"]
    assert section["label"] == label
