"""A letter that comes by e-mail goes to the letters list; an e-mail that may hold a question stays with the questions, exactly as before
(owner, 25 Dec 2026). Invented numbers and text; no network."""

from __future__ import annotations

import httpx
import pytest

from app import access, db, letters
from app import letter_mail as LM
from tests.test_letter_reader import MINE
from tests.test_letters import TODAY, A, _in, _paper
from tests.test_tq_bundle_split import (  # noqa: F401 - `store` is the fixture
    PRE,
    _pdf,
    _queries,
    store,
)
from tests.test_tq_files_split import _form
from tests.test_tq_zip_attachments import (  # noqa: F401 - `prepared` is a fixture
    _bring,
    _Client,
    _zip,
    prepared,
)

pytestmark = pytest.mark.usefixtures("store", "prepared")
LETTER = f"{MINE}00031"


def _mail(files: dict[str, bytes], subject: str, body_only: bool = False, **more) -> _Client:
    client = _Client(files, subject)
    for key, value in more.items():
        setattr(client.message, key, value)
    if body_only:
        client.message.attachments = []
    return client


def _count(table: str) -> int:
    with db.connect() as conn:
        letters.ensure(conn)
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _row(letter: str = A + "31") -> dict:
    return next(r for r in letters.overview(access.unrestricted_scope(), TODAY)["rows"] if r["letter"] == letter)


@pytest.mark.parametrize("zipped", [False, True])
def test_a_letter_by_mail_is_a_letter_and_never_a_question(zipped, prepared):  # noqa: F811
    paper = {f"{LETTER}.pdf": _pdf(["Subject: PUMPS"])}
    client = _mail({"letters.zip": _zip(paper)} if zipped else paper, "New letter from us")
    done = _bring(client)
    assert (done["letter"], done["duplicate"]) == (A + "31", False)
    assert (_count("technical_queries"), _count("query_messages"), _count("documents"), prepared) == (0, 0, 1, [])
    row = _row()  # it stands in the list at once, before its file is read
    assert (row["subject"], row["state"], row["mails"][0]["left_out"]) == ("New letter from us", "No reply yet", [])
    assert _bring(client)["duplicate"] and _count("letter_mail") == 1 and _count("documents") == 1


def test_the_mails_own_words_stand_beside_the_letter_and_a_file_not_read_is_named():
    _bring(_mail({f"{LETTER}.pdf": _pdf(["Subject: PUMPS"]), "list.xlsx": b"x"}, f"{LETTER} Pumps", body="Please find our letter. Kindly confirm receipt."))
    mail = _row()["mails"][0]
    assert (mail["body"], mail["left_out"]) == ("Please find our letter. Kindly confirm receipt.", ["list.xlsx"])


def test_a_mail_with_no_paper_stays_with_the_questions_even_about_a_letter_the_app_knows():
    _bring(_mail({f"{LETTER}.pdf": _pdf(["Subject: PUMPS"])}, f"{LETTER} Pumps"))
    _bring(_mail({}, f"RE: {LETTER} Pumps", body_only=True, provider_message_id="g2"))
    assert _count("technical_queries") == 1 and len(_row()["mails"]) == 1


def test_a_fault_while_taking_a_letter_costs_no_question():
    client = _mail({"papers.zip": _zip({f"{LETTER}.pdf": _pdf(["A letter"])})}, "A question")
    client.message.attachments[0]["size_bytes"] += 1  # the size does not match, at every try
    with pytest.raises(ValueError, match="size"):
        _bring(client)
    assert _count("technical_queries") == 1  # as before this change: the question stands, its file is missing


def test_the_same_file_known_under_another_name_is_linked_and_a_questions_attachment_becomes_a_library_paper():
    paper = _pdf(["Subject: PUMPS"])
    _bring(_mail({"scan1.pdf": paper}, "Papers"))
    ok, words = LM.store(f"{LETTER}.pdf", paper, None, "u1")
    with db.connect() as conn:
        assert conn.execute("SELECT filed_at FROM query_attachments").fetchone()[0]
    assert ok and "already" in words and _row()["document_id"] and _row()["unread"] and _count("documents") == 1


@pytest.mark.parametrize(
    ("files", "subject"),
    [
        ({f"{PRE}TQ-00004.pdf": _form("TQ-00004", "Please confirm the pipe."), f"{LETTER}.pdf": _pdf(["A letter"])}, "Papers"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, f"{PRE}CFC-00007 Pipe"),
        ({f"{LETTER}_TQ_answers.pdf": _pdf(["A letter"])}, "Papers"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, "Technical query about the pumps"),
        ({f"{LETTER}.pdf": _pdf(["A letter"]), "form.pdf": _form("TQ-00004", "Please confirm the pipe.")}, "Papers"),
        ({"papers.zip": _zip({f"{LETTER}.pdf": _pdf(["A letter"]), f"{PRE}TQ-00004.pdf": _form("TQ-00004", "Please confirm.")})}, "Papers"),
        ({"question.pdf": _pdf(["Which pipe?"])}, "A question"),
        ({f"{LETTER}.pdf": _pdf(["A letter"]), "annex.pdf": _pdf(["Which pipe?"])}, f"{LETTER} Pumps"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, f"Question on {LETTER}"),
        ({f"RFI-00012 {LETTER}.pdf": _pdf(["A letter"])}, "Papers"),
        ({f"{LETTER}.pdf": _form("TQ-00004", "Please confirm the pipe.")}, "Papers"),
        ({f"{LETTER}.pdf": _pdf(["Our letter", "CONFLICT FINDING CLARIFICATION\nCFC No.: CFC-00004\nPlease confirm."])}, "Papers"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, "TQ00004 pumps"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, "T.Q. 4 pumps"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, "Clarification on the pumps"),
        ({f"{LETTER}.pdf": _pdf(["A letter"])}, "Enquiry about the pumps"),
    ],
)  # fmt: skip
def test_a_mail_that_may_hold_a_question_stays_with_the_questions(files, subject):
    done = _bring(_mail(files, subject))
    assert done["query_id"] and _count("letter_mail") == 0 and _count("technical_queries") >= 1


@pytest.mark.parametrize(
    "body",
    [
        f"Please also answer {PRE}TQ-00005",
        "Which pressure applies?",
        "Attached. Please advise the wall thickness.",
        "Kindly confirm receipt and confirm the pipe size.",
        "Please clarify the flange rating.",
        "Our letter is attached. Let us know the design pressure.",
    ],
)
def test_a_question_written_in_the_mail_itself_keeps_it_with_the_questions(body):
    done = _bring(_mail({f"{LETTER}.pdf": _pdf(["A letter"])}, "Papers", body=body))
    assert done["query_id"] and _count("letter_mail") == 0


@pytest.mark.parametrize(
    "body",
    ["Please find attached our letter.\nShould you need any clarification, do not hesitate to contact us.", "Please acknowledge receipt. https://x.test/?a=1", None],
)
def test_a_covering_mail_is_no_question(body):
    assert _bring(_mail({f"{LETTER}.pdf": _pdf(["A letter"])}, "Our letter", body=body))["letter"] == A + "31"


def test_our_own_letter_by_mail_stands_under_its_own_number_not_under_the_one_it_answers():
    ours = "XYZ-AB-PKG9-L-0014-31"
    done = _bring(_mail({f"{ours}.pdf": _pdf(["Reply"])}, f"RE: {LETTER} Pumps"))
    assert done["letter"] == letters.key(ours)


def test_google_not_answering_twice_leaves_the_mail_with_the_questions(monkeypatch):
    def gone(*_a, **_k):
        raise httpx.ConnectTimeout("no answer")

    monkeypatch.setattr(LM, "take", gone)
    client = _mail({f"{LETTER}.pdf": _pdf(["A letter"])}, "A question", provider_message_id="g77")
    with pytest.raises(httpx.ConnectTimeout):
        _bring(client)
    assert _count("technical_queries") == 0
    assert _bring(client)["query_id"] and _count("technical_queries") == 1


def test_a_thread_that_is_a_question_stays_one_and_a_mail_held_before_is_not_moved():
    first = _bring(_mail({}, f"{PRE}TQ-00005 Pipe", body_only=True))
    later = _bring(_mail({f"{LETTER}.pdf": _pdf(["A letter"])}, "RE: Pipe", provider_message_id="g2"))
    assert later["query_id"] == first["query_id"] and _count("letter_mail") == 0


def test_a_letter_the_safety_check_refuses_is_not_lost(monkeypatch):
    monkeypatch.setattr(LM.attachment_safety, "check_before_library", lambda _data: {"status": "flagged", "findings": ["macro"]})
    done = _bring(_mail({f"{LETTER}.pdf": _pdf(["A letter"])}, f"{LETTER} Pumps"))
    assert done["query_id"] and _count("letter_mail") == 0


def test_somebody_who_may_not_open_a_letter_reads_nothing_of_its_mail():
    _bring(_mail({f"{LETTER}.pdf": _pdf(["Subject: PUMPS"])}, f"{LETTER} Pumps"))
    nobody = access.AccessScope(user_id="u9", allowed_document_ids=frozenset())
    assert letters.overview(nobody, TODAY)["rows"] == []


def test_the_questions_are_word_for_word_the_same_before_and_after_the_letters_are_in():
    _bring(_mail({}, f"{PRE}TQ-00005 Pipe", body_only=True))
    _bring(_mail({f"{PRE}CFC-00006.pdf": _form("CFC-00006", "Please confirm.")}, f"{PRE}CFC-00006 Tank", provider_message_id="g2", thread_id="t2"))

    def held() -> list:
        with db.connect() as conn:
            return [[tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in ("technical_queries", "query_messages", "query_attachments")]

    before = held()
    _bring(_mail({f"{LETTER}.pdf": _pdf(["Subject: PUMPS"])}, "A letter", provider_message_id="g3", thread_id="t3"))
    _paper("d15", f"{MINE}00015.pdf", _in())
    letters.read_files()
    letters.choose(A + "15", "u1", person="AB")
    assert held() == before and len(before[0]) == 2
