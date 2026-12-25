"""A letter that comes by e-mail goes to the letters list; an e-mail that may hold a question stays with the questions, exactly as before
(owner, 25 Dec 2026). Invented numbers and text; no network."""

from __future__ import annotations

import time

import httpx
import pytest

from app import access, db, letters
from app import letter_mail as LM
from tests.test_letter_reader import MINE, _out
from tests.test_letters import TODAY, A, _in, _paper
from tests.test_tq_bundle_split import (  # noqa: F401 - `store` is the fixture
    PRE,
    _pdf,
    _queries,
    store,
)
from tests.test_tq_files_split import _form, _word
from tests.test_tq_zip_attachments import (  # noqa: F401 - `prepared` is a fixture
    _bring,
    _Client,
    _zip,
    prepared,
)

pytestmark = pytest.mark.usefixtures("store", "prepared")
LETTER = f"{MINE}00031"
PAPER = _pdf([_in("00031", subject="PUMPS")])  # reads as the letter itself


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
    paper = {f"{LETTER}.pdf": PAPER}
    client = _mail({"letters.zip": _zip(paper)} if zipped else paper, "New letter from company")
    done = _bring(client)
    assert (done["letter"], done["duplicate"]) == (A + "31", False)
    assert (_count("technical_queries"), _count("query_messages"), _count("documents"), prepared) == (0, 0, 1, [])
    row = _row()  # it stands in the list at once, before its file is read
    assert (row["subject"], row["state"], row["mails"][0]["left_out"]) == ("New letter from company", "No reply yet", [])
    assert _bring(client)["duplicate"] and _count("letter_mail") == 1 and _count("documents") == 1


def test_the_mails_own_words_stand_beside_the_letter():
    _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps", body="Please find our letter. Kindly acknowledge receipt."))
    mail = _row()["mails"][0]
    assert (mail["body"], mail["left_out"]) == ("Please find our letter. Kindly acknowledge receipt.", [])


def test_a_mail_with_no_paper_stays_with_the_questions_even_about_a_letter_the_app_knows():
    _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps"))
    _bring(_mail({}, f"RE: {LETTER} Pumps", body_only=True, provider_message_id="g2"))
    assert _count("technical_queries") == 1 and len(_row()["mails"]) == 1


def test_a_fault_while_taking_a_letter_costs_no_question():
    client = _mail({"papers.zip": _zip({f"{LETTER}.pdf": PAPER})}, "A question")
    client.message.attachments[0]["size_bytes"] += 1  # the size does not match, at every try
    with pytest.raises(ValueError, match="size"):
        _bring(client)
    assert _count("technical_queries") == 1  # as before this change: the question stands, its file is missing


def test_the_same_file_known_under_another_name_is_linked_and_a_questions_attachment_becomes_a_library_paper():
    paper = PAPER
    _bring(_mail({"scan1.pdf": paper}, "Papers"))
    ok, words = LM.store(f"{LETTER}.pdf", paper, None, "u1")
    with db.connect() as conn:
        assert conn.execute("SELECT filed_at FROM query_attachments").fetchone()[0]
    assert ok and "already" in words and _count("documents") == 1
    assert letters.overview(access.unrestricted_scope(), TODAY)["waiting"] == 1  # still being read
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status='ready'")
    letters.read_files()
    assert letters.overview(access.unrestricted_scope(), TODAY)["problems"]["unsure"] == [A + "31"]


SUBJECTS = ("C.F.C. 4 pumps", "R.F.I. 4 pumps", "TQNo4 pumps", "T-Q-4 pumps", "Design pressure needed for pump P-1", f"TQNo4 {LETTER}")
FORMS = ("TECHNICAL QUERY No. 4", "TECHNICAL QUERY FORM TQ00004", "TQ FORM\nTQ No.: 4", "RFI No. 4")


@pytest.mark.parametrize(
    ("files", "subject"),
    [
        ({f"{PRE}TQ-00004.pdf": _form("TQ-00004", "Please confirm the pipe."), f"{LETTER}.pdf": PAPER}, "Papers"),
        ({f"{LETTER}.pdf": PAPER}, f"{PRE}CFC-00007 Pipe"),
        ({f"{LETTER}_TQ_answers.pdf": PAPER}, "Papers"),
        ({f"{LETTER}.pdf": PAPER}, "Technical query about the pumps"),
        ({f"{LETTER}.pdf": PAPER, "form.pdf": _form("TQ-00004", "Please confirm the pipe.")}, "Papers"),
        ({"papers.zip": _zip({f"{LETTER}.pdf": PAPER, f"{PRE}TQ-00004.pdf": _form("TQ-00004", "Please confirm.")})}, "Papers"),
        ({"question.pdf": _pdf(["Which pipe?"])}, "A question"),
        ({f"{LETTER}.pdf": PAPER, "annex.pdf": _pdf(["Which pipe?"])}, f"{LETTER} Pumps"),
        ({f"{LETTER}.pdf": PAPER}, f"Question on {LETTER}"),
        ({f"RFI-00012 {LETTER}.pdf": PAPER}, "Papers"),
        ({f"{LETTER}.pdf": _form("TQ-00004", "Please confirm the pipe.")}, "Papers"),
        ({f"{LETTER}.pdf": _pdf([_in("00031"), "CONFLICT FINDING CLARIFICATION\nCFC No.: CFC-00004\nPlease confirm."])}, "Papers"),
        ({f"{LETTER}.pdf": PAPER}, "TQ00004 pumps"),
        ({f"{LETTER}.pdf": PAPER}, "T.Q. 4 pumps"),
        ({f"{LETTER}.pdf": PAPER}, "Clarification on the pumps"),
        *[({f"{LETTER}.pdf": PAPER}, words) for words in SUBJECTS],
        *[({f"{LETTER}.pdf": _pdf([_in("00031", subject="PUMPS", body=words)])}, "Letter") for words in FORMS],
        ({f"{LETTER}.docx": _word("TQ-00004", "Please confirm the pipe.")}, "Papers"),
        ({f"{LETTER}.pdf": _pdf([""])}, "Letter"),
        *[({f"{LETTER}.pdf": PAPER, name: b"x"}, "Letter") for name in ("form.doc", "fwd.msg", "scan1.jpg", "list.xlsx", "papers.zip")],
        ({f"{LETTER}.pdf": PAPER}, "Enquiry about the pumps"),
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
        "Please share the design pressure.",
        "Kindly provide the design pressure.",
        "Kindly specify the flange rating.",
        "Is 10 mm wall acceptable for line 5",
        "We need the design pressure for pump P-1.",
        "If you have any concern with 10 mm wall, please advise the thickness.",
        "Our letter is attached.\nRegards,\nInvented Name\nPS need the design pressure",
        "Dear Sir\n\nConfirm pump pressure",
        "Hi Ali\nNeed pump curves.",
        "Hi need pump curves",
        "Dear Team\nProvide wall thickness\n\nRegards",
        "Attached.\nThanks\nDesign pressure of pump P-1 required",
        "Letter attached.\nRegards,\nPipe wall thickness missing for line 5",
        "Please submit the information mentioned in the attached document",
        "Please see the pump attached",
        "Please find attached our letter. Kindly forward us the documents mentioned in the letter.",
        "No attachments received with the attached letter.",
        "This e-mail is confidential and for the recipient only. Please advise the wall thickness.",
        "Is MS pipe in our contract",
        "Is this in our contract",
        "Letter attached. Our contract",
        "This e-mail is confidential and for the recipient only; send the pump curves",
        "This e-mail is confidential and for the recipient only: send the pump curves",
        "Dear Eng. Confirm",
        " \n ",
    ],
)
def test_a_question_written_in_the_mail_itself_keeps_it_with_the_questions(body):
    done = _bring(_mail({f"{LETTER}.pdf": PAPER}, "Papers", body=body))
    assert done["query_id"] and _count("letter_mail") == 0


@pytest.mark.parametrize(
    "body",
    [
        "Dear Mr. Example,\n\nPlease find attached our letter for your records.\n\nBest regards,\nSender\nProject Manager, Vendor\nTel. +00 000 000",
        f"Dear Sir,\nKindly find the attached letter {LETTER}.\nRegards\n\nThis e-mail is confidential and meant for the recipient only.",
        "Please acknowledge receipt.",
        "Letter attached.\nRegards\nContracts Manager",
        None,
    ],
)
def test_a_covering_mail_is_no_question(body):
    assert _bring(_mail({f"{LETTER}.pdf": PAPER}, "Our letter", body=body))["letter"] == A + "31"


def test_a_word_that_asks_is_never_taken_for_a_part_of_the_senders_name():
    assert LM._covers("Letter attached. Regards Example", "Example <approval.review@example.com>")
    assert not LM._covers("Letter attached for approval", "Example <approval.review@example.com>")
    assert not LM._covers("Letter for your review", "Review Team <a@example.com>")


def test_our_own_letter_by_mail_stands_under_its_own_number_not_under_the_one_it_answers():
    ours = "XYZ-AB-PKG9-L-0014-31"
    done = _bring(_mail({f"{ours}.pdf": _pdf([_out(body="COMPANY sends the sheets.")])}, f"RE: {LETTER} Pumps"))
    assert done["letter"] == letters.key(ours)


def test_google_not_answering_twice_leaves_the_mail_with_the_questions(monkeypatch):
    def gone(*_a, **_k):
        raise httpx.ConnectTimeout("no answer")

    monkeypatch.setattr(LM, "take", gone)
    client = _mail({f"{LETTER}.pdf": PAPER}, "A question", provider_message_id="g77")
    with pytest.raises(httpx.ConnectTimeout):
        _bring(client)
    assert _count("technical_queries") == 0
    assert _bring(client)["query_id"] and _count("technical_queries") == 1


def test_a_thread_that_is_a_question_stays_one_and_a_mail_held_before_is_not_moved():
    first = _bring(_mail({}, f"{PRE}TQ-00005 Pipe", body_only=True))
    later = _bring(_mail({f"{LETTER}.pdf": PAPER}, "RE: Pipe", provider_message_id="g2"))
    assert later["query_id"] == first["query_id"] and _count("letter_mail") == 0


def test_a_letter_the_safety_check_refuses_is_not_lost(monkeypatch):
    monkeypatch.setattr(LM.attachment_safety, "check_before_library", lambda _data: {"status": "flagged", "findings": ["macro"]})
    done = _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps"))
    assert done["query_id"] and _count("letter_mail") == 0


def test_somebody_who_may_not_open_a_letter_reads_nothing_of_its_mail():
    _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps"))
    nobody = access.AccessScope(user_id="u9", allowed_document_ids=frozenset())
    assert letters.overview(nobody, TODAY)["rows"] == []


def test_the_questions_are_word_for_word_the_same_before_and_after_the_letters_are_in():
    _bring(_mail({}, f"{PRE}TQ-00005 Pipe", body_only=True))
    _bring(_mail({f"{PRE}CFC-00006.pdf": _form("CFC-00006", "Please confirm.")}, f"{PRE}CFC-00006 Tank", provider_message_id="g2", thread_id="t2"))

    def held() -> list:
        with db.connect() as conn:
            return [[tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in ("technical_queries", "query_messages", "query_attachments")]

    before = held()
    _bring(_mail({f"{LETTER}.pdf": PAPER}, "A letter", provider_message_id="g3", thread_id="t3"))
    _paper("d15", f"{MINE}00015.pdf", _in())
    letters.read_files()
    letters.choose(A + "15", "u1", person="AB")
    assert held() == before and len(before[0]) == 2


def test_a_letter_whose_mail_stays_with_the_questions_still_stands_in_the_letters_list():
    done = _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps", body="We need the design pressure for pump P-1."))
    with db.connect() as conn:  # the app has read the file
        doc = conn.execute("SELECT id FROM documents").fetchone()["id"]
        conn.execute("UPDATE documents SET status='ready'")
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,1,0)", (doc, _in("00031", subject="PUMPS")))
    letters.read_files()
    row = _row()
    assert done["query_id"] and (row["subject"], row["document_id"], row["with_question"]) == ("PUMPS", None, True)
    nobody = access.AccessScope(user_id="u9", allowed_document_ids=frozenset())
    assert letters.overview(nobody, TODAY)["rows"] == []


def test_somebody_who_may_open_only_an_annex_reads_nothing_of_a_letter_not_read_yet():
    _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps", body="Please find attached our letter."))
    _paper("annex", f"{LETTER} annex.pdf", "A table of pumps")
    with db.connect() as conn:
        letters.ensure(conn)
        conn.execute("INSERT INTO letter_files(document_id,letter,is_letter,reader,read_at) VALUES ('annex',?,0,2,'2031')", (A + "31",))
    some = access.AccessScope(user_id="u9", allowed_document_ids=frozenset({"annex"}))
    assert letters.overview(some, TODAY)["rows"] == []


def test_a_strange_text_never_holds_the_app_up():
    begin = time.monotonic()
    for text in ("hello " + "a" * 3000 + "!", "dear " * 700, "this e-mail " * 300, "tel " + "0 " * 1900 + "x", "tq " * 1200):
        LM._covers(text)
    assert time.monotonic() - begin < 2


def test_a_copy_in_the_library_is_the_one_that_opens():
    _bring(_mail({f"{LETTER}.pdf": PAPER}, f"{LETTER} Pumps", body="We need the design pressure."))
    with db.connect() as conn:
        letters.ensure(conn)
        conn.execute("UPDATE documents SET status='ready'")
        doc = conn.execute("SELECT id FROM documents").fetchone()["id"]
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,1,0)", (doc, _in("00031", subject="PUMPS")))
    letters.read_files()
    _paper("copy", f"{LETTER}.pdf", _in("00031", subject="PUMPS"))
    letters.read_files()
    assert (_row()["document_id"], _row()["with_question"]) == ("copy", False)
