"""Letters read their own number, dates, references and kind (owner, 25 Dec 2026). Every letter, name and number here is invented."""

from __future__ import annotations

from datetime import date

import pytest

from app import letter_reader as lr

MINE = "99001-ABCDE-XYZ-L-"


def _in(number="00015", subject="REQUEST FOR PUMP DATA SHEETS", body="Please send the pump data sheets.", dated="November 04th, 2031",
        own=None, yours="N/A", wanted="Yes", by="At the Earliest"):
    return (
        f"P.O Box 1, Invented Town\nDate:   {dated}\nOur Ref. No.:      {own or MINE + number}\nYour Ref. No.:     {yours}\n"
        f"Attention to:      Invented Person\nSubject:           {subject}\nDear Sir,\n{body}\nYours faithfully,\nInvented Name\n"
        f"Attachment(s):    No\nReply required:   {wanted}\nReply date:       {by}\nPage 1 of 1\n"
    )


def _out(number="0014-31", subject="Response to pump data", reference=f"Contractor Letter {MINE}00015, dated 4th November 2031",
         body="COMPANY sends the data sheet.", dated="December 9, 2031", behind=""):
    return (
        f"XYZ-AB-PKG9-L-{number}            {dated}\nAttention:  Invented Person\nProject:  Invented Works\nSubject:  {subject}\n"
        f"Reference:  {reference}\nWith reference to the above subject, {body}\nBest Regards,\nInvented Name\n"
        f"Attachment(s):  N/A\nRequire Response:   Yes  : No \n{behind}"
    )


def test_a_contractor_letter_reads_whole():
    got = lr.read(_in())
    assert (got.reference, got.series, got.number) == (MINE + "00015", "99001-ABCDE-XYZ", 15)
    assert got.subject == "REQUEST FOR PUMP DATA SHEETS"
    assert got.dated == date(2031, 11, 4)
    assert (got.reply_wanted, got.reply_by, got.reply_soon) == (True, None, True)
    assert (got.kind, got.needs_person, got.answers) == ("technical", False, ())


def test_a_company_reply_names_the_letter_it_answers():
    got = lr.read(_out())
    assert got.reference == "XYZ-AB-PKG9-L-0014-31"
    assert got.answers == (MINE + "00015",)
    assert got.dated == date(2031, 12, 9) and not got.date_doubt
    assert got.reply_wanted is None  # both words are printed; the tick is not in the text


def test_short_numbers_take_the_series_before_them_also_over_a_line_break():
    got = lr.read(_out(reference=f"Contractor Letters {MINE}00061 (5th May 2031),\nL-00063 and L-00064, and L-\n00067"))
    assert got.answers == tuple(MINE + n for n in ("00061", "00063", "00064", "00067"))


def test_a_reply_does_not_take_the_date_or_number_of_the_letter_attached_behind_it():
    got = lr.read(_out(dated="[unreadable]", behind="\f" + _in(number="00077", body="We claim extra cost.")))
    assert got.reference == "XYZ-AB-PKG9-L-0014-31"
    assert got.dated is None
    assert MINE + "00077" not in got.answers + got.mentions
    assert got.kind == "technical" or "claim" not in got.signs


def test_a_reminder_with_two_numbers_on_its_own_line():
    both = f"{MINE}00071, {MINE}00079"
    assert lr.read(_in(own=both), filename=f"24_{MINE}00079.pdf").reference == MINE + "00079"
    assert lr.read(_in(own=both), filename=f"24_{MINE}00079.pdf").answers == (MINE + "00071",)


def test_the_file_name_gives_the_number_only_when_the_letter_does_not():
    assert lr.read("", filename=f"12_{MINE}00099_scan.pdf").reference == MINE + "00099"
    assert lr.read(_in(), filename=f"12_{MINE}00099.pdf").reference == MINE + "00015"


def test_a_letter_naming_a_query_keeps_its_own_number():
    got = lr.read(_in(subject="REMINDER OF 99001-ABCDE-XYZ-TQ-00005"))
    assert got.reference == MINE + "00015"
    assert all("TQ" not in n for n in got.answers + got.mentions)


@pytest.mark.parametrize("text, want", [
    ("9th of December 2031", date(2031, 12, 9)), ("21ST December 2031", date(2031, 12, 21)), ("December 01st, 2031", date(2031, 12, 1)),
    ('November 04", 2031', date(2031, 11, 4)), ("12 December 2031", date(2031, 12, 12)), ("Sept. 3, 2031", date(2031, 9, 3)),
    ("31 November 2031", None), ("03/04/2031", None), ("N/A", None), ("", None),
])
def test_dates(text, want):
    assert lr.day(text) == want


@pytest.mark.parametrize("by, day, soon", [
    ("At the Earliest", None, True), ("N/A", None, False), ("NA", None, False), ("14th December 2031", date(2031, 12, 14), False), ("", None, False),
])
def test_the_reply_date(by, day, soon):
    got = lr.read(_in(by=by))
    assert (got.reply_by, got.reply_soon) == (day, soon)


def test_a_reply_date_that_cannot_be_read_is_kept_as_written():
    got = lr.read(_in(by="6th of December 2"))
    assert (got.reply_by, got.reply_soon, got.reply_by_said) == (None, False, "6th of December 2")


@pytest.mark.parametrize("wanted, want", [("Yes", True), ("No", False), ("YesO :No", None), ("Ye Oo :No 4", None), ("", None)])
def test_a_lost_tick_is_not_read_as_an_answer(wanted, want):
    assert lr.read(_in(wanted=wanted)).reply_wanted is want


def test_an_internal_note_does_not_take_the_number_of_the_letter_it_is_about():
    note = f"From: Manager\nRef. No.\nXYZ-ONF-PKG9-005-31\nDate:\nNovember 30, 2031\nSubject: {MINE}00088 - Invented plant codes\nPlease review.\n"
    got = lr.read(note + _in(number="00088"))
    assert got.reference is None and got.dated == date(2031, 11, 30)


def test_a_reply_date_on_the_next_line():
    assert lr.read(_in(by="\n14th December 2031")).reply_by == date(2031, 12, 14)


def test_a_wrong_printed_year_is_shown_as_a_doubt():
    assert lr.read(_out(dated="[25th November 2030]")).date_doubt


@pytest.mark.parametrize("body", [
    "Contractor reserves all its rights under the Contract.", "This is sent without prejudice.", "Contractor is entitled to more time.",
    "Contractor shall not be liable.", "This is a claim.", "The Work is suspended: a suspension of ten days.",
])
def test_a_letter_that_claims_or_refuses_is_a_contract_letter_whatever_its_subject(body):
    got = lr.read(_in(body=body))
    assert (got.kind, got.needs_person) == ("contract", True) and got.signs


@pytest.mark.parametrize("body", [
    "A Change Order is needed.", "This has an impact on the project schedule.", "Extra cost will follow.", "Please pay the invoice.",
    "An Amendment is requested.", "Contractor hereby notifies COMPANY.", "Critical Milestone 4 is met in part.",
])
def test_a_word_in_passing_keeps_the_kind_of_the_subject_and_still_calls_a_person(body):
    got = lr.read(_in(body=body))
    assert (got.kind, got.needs_person) == ("technical", True) and got.signs
    assert lr.read(_in(subject="GOOD WISHES", body=body)).kind == "contract"


@pytest.mark.parametrize("subject, kind", [
    ("BIDDER LIST FOR PUMPS", "vendor_list"), ("SAFETY MANAGER CV", "staff"), ("INVITATION TO PUMP WORKSHOP", "admin"),
    ("PUMP TAG NUMBERS", "technical"), ("GOOD WISHES", "unsure"), ("ACCESS TO THE STORES SYSTEM AND USER TRAINING", "access"),
    ("ACCESS TO THE SITE FOR A SUBCONTRACTOR", "access"), ("SITE SECURITY CONTACTS", "access"), ("APPROVAL OF SUBCONTRACTORS FOR A SURVEY", "subcontractor"),
    ("ADVANCE PAYMENT INVOICE", "contract"), ("CHANGE REQUEST - PUMP RELOCATION", "contract"), ("SOCIAL SECURITY AND TAX REPRESENTATIVE", "contract"),
])
def test_kinds(subject, kind):
    got = lr.read(_in(subject=subject, body="Please see attached."))
    assert (got.kind, got.needs_person) == (kind, kind != "technical")


def test_nothing_is_invented_for_an_empty_letter():
    got = lr.read(None)
    assert (got.reference, got.number, got.subject, got.dated, got.reply_by, got.reply_wanted) == (None,) * 6
    assert (got.kind, got.needs_person, got.answers, got.mentions) == ("unsure", True, (), ())


@pytest.mark.parametrize("name", ["IQ IQ-L-0001 - 99001-IQ-L-0001 - signed.pdf", "Reply_to_99001-IQ-L-0001.pdf", "99001-ABCDE-TQ-L-0004.pdf"])
def test_an_interface_query_is_no_letter(name):
    assert lr.numbers(name.replace("_", " ")) == ()


@pytest.mark.parametrize(
    "name", ["ABCD-L-105.pdf", "ABCD-L-105 Piping limits 2031-01.pdf", "XY-L-001.DOC", "31-ABCDEF-L-012.pdf", "Volume 3 - ABCD-L-105.pdf"]
)
def test_the_number_of_a_standard_is_no_letter(name):
    assert lr.numbers(name.replace("_", " ")) == ()


def test_a_colon_on_the_line_below_its_label_still_reads_the_letter():
    torn = _in().replace("Subject:           ", "Subject \n: \n").replace("Attention to:      ", "Attention to : \n")
    got = lr.read(torn)
    assert lr.is_letter(got) and (got.reference, got.subject) == (MINE + "00015", "REQUEST FOR PUMP DATA SHEETS")


def test_labels_printed_above_each_other_keep_their_own_words():
    stacked = _out().replace("Subject:  Response to pump data\nReference:  Contractor", "Subject: \nReference: \nResponse to pump data \nand motors \nContractor")
    got = lr.read(stacked)
    assert lr.is_letter(got) and got.subject == "Response to pump data and motors"
    assert got.answers == (MINE + "00015",)


def test_labels_above_each_other_without_a_letter_number_stay_as_printed():
    got = lr.read(_out(reference="").replace("Subject:  Response to pump data\nReference:  ", "Subject: \nReference: \nResponse to pump data"))
    assert got.answers == ()


def test_a_very_long_line_is_read_quickly():
    import time

    began = time.monotonic()
    lr.read("Subject:\nReference:\n" + "a " * 100_000)
    assert time.monotonic() - began < 2


def test_all_letters_of_a_long_reference_block_are_answered():
    listed = "\n".join(f"{n}. {MINE}000{n}, dated 4 October 2031" for n in range(20, 29))
    found = lr.read(_in(yours="").replace("Your Ref. No.:     \n", f"Your Ref. No.:\n{listed}\n"), None)
    assert len(found.answers) == 9


@pytest.mark.parametrize("label", ["Ref:", "Ref.", "Ref. No.", "Reference"])
def test_the_file_name_says_which_of_two_printed_numbers_is_the_own_one(label):
    text = f"Date: 4 November 2031\n{label} {MINE}00014\nLetter No: {MINE}00020\nAttention: Invented\nSubject: PUMP\nDear Sir,\nText."
    assert lr.read(text, f"{MINE}00020.pdf").number == 20


def test_a_letter_number_below_a_bare_reference_is_the_reference():
    found = lr.read(_in(yours="").replace("Your Ref. No.:     \n", f"Reference:\nLetter No. {MINE}00012\n"), f"{MINE}00015.pdf")
    assert found.number == 15 and [x[-2:] for x in found.answers] == ["12"]


@pytest.mark.parametrize("head", [
    "Our Ref. No.: XYZ-AB-PKG9-L-0020-31\nYour Letter No.: {m}00015", "Ref: XYZ-AB-PKG9-L-0020-31\nYour letter No: {m}00015", "Letter No: XYZ-AB-PKG9-L-0020-31\nRef: {m}00015"])  # fmt: skip
def test_a_file_named_after_the_letter_it_answers_keeps_its_own_number(head):
    text = f"Date: 4 November 2031\n{head.format(m=MINE)}\nAttention: Invented\nSubject: PUMP\nDear Sir,\nText."
    assert lr.read(text, f"Reply to {MINE}00015.pdf").number == 20


@pytest.mark.parametrize("first", ["Reference: Letter No. ", "Reference:\nLetter No. "])
def test_a_reference_list_of_letter_lines_is_read_whole(first):
    listed = first + "\nLetter No. ".join(f"{MINE}000{n}" for n in (12, 13, 14)) + "\n"
    assert len(lr.read(_in(yours="").replace("Your Ref. No.:     \n", listed), f"{MINE}00015.pdf").answers) == 3


OWN = "XYZ-AB-PKG9-L-0020-31"


@pytest.mark.parametrize("name", ["Reply to {m}00015.pdf", OWN + " reply to {m}00015.pdf", "scan.pdf"])
@pytest.mark.parametrize("head", [
    "Our Ref: {o}\nReference: Contract No. 1234\nLetter No. {m}00015 dated 1 May 2031", "Ref: {o}\nReference: Contract No. 1234\nLetter No. {m}00015 dated 1 May 2031",
    "Letter No: {o}\nYour Ref: TQ-012\nLetter No: {m}00015", "Ref: {o}\nDear Sir,\nWe refer to your\nletter no. {m}00015 dated then.",
    "Our Ref {o}\nLetter No: {m}00015", "Letter No: {o}\nLetter No: {m}00015",
    "Your Ref: {m}00015\nA\nB\nC\nD\nE\nF\nG\nRef: {o}"])  # fmt: skip
def test_the_own_number_is_never_the_one_of_the_letter_answered(head, name):
    found = lr.read(f"Date: 4 November 2031\n{head.format(o=OWN, m=MINE)}\nSubject: PUMP\nText.", name.format(m=MINE))
    assert found.number == 20 and [x[-2:] for x in (*found.answers, *found.mentions)] == ["15"]
