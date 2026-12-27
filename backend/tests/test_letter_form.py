"""The names in the Word file of a letter come from COMPANY's own letters. All names here are invented."""

from datetime import date

import pytest

from app import db, letter_form, letters
from app import letter_reply_docx as W
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the autouse database fixture
)

OURS = """XYZ-AB-PKG9-L-00{n}-31 \nDecember {d}, 2031 \nAttention: \nJohn Example Sample \nContractor Representative \nSample Builders Company Ltd. \nProject: \nNorth Plant Project \nContract No. ZZ001AB
Subject: \nPump data\nCONTRACTOR shall send the sheets to the Company Representative.\nBest Regards, \n \n   \n__ \n{who} \nCompany Representative \nNorth Plant Project \nNMS / ABC\nSIGN"""


def test_a_signed_letter_gives_its_names():
    got = letter_form.read(OURS.format(n=11, d=9, who="Adam B. Al-Sample"))
    assert got == letter_form.Form("Adam B. Al-Sample", "North Plant Project", "ZZ001AB", "John Example Sample", "Sample Builders Company Ltd.")





@pytest.mark.parametrize("text", [
    "", "Best Regards,", "Best Regards,\nCompany Representative", "Yours faithfully,\nJohn Example\nCONTRACTOR's Representative\n",
    "Attention:\nCompany Representative\nBest Regards,\nJohn Example\nCONTRACTOR's Representative",
])
def test_what_a_letter_does_not_show_is_not_guessed(text):
    got = letter_form.read(text)
    assert got.signatory is None and got.project is None


def _load(doc: str, name: str, text: str) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,'x','ready','2031-12-01')", (doc, name, doc))
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)", (doc, text, len(text)))


def test_most_of_the_newest_letters_decide_and_the_file_reads_like_them():
    for n, who in ((11, "Adam B. Al-Sample"), (12, "Adam B. Al-Sample"), (13, "Adarn B. Ai-Sarnple")):  # the newest is a badly read scan
        _load(f"d{n}", f"XYZ-AB-PKG9-L-00{n}-31.pdf", OURS.format(n=n, d=n, who=who))
    _load("in", "99001-ABCDE-XYZ-L-00015.pdf", "Our Ref. No.: 99001-ABCDE-XYZ-L-00015\nAttention: Someone\nSubject: Pumps\nYours faithfully,\nJohn Example Sample\nCONTRACTOR's Representative")
    letters.read_files()
    with db.connect() as conn:
        assert letter_form.of_company(conn).signatory == "Adam B. Al-Sample"
    made = {"subject": "Pump data", "references": [], "letter": "Send the sheets by [COMPANY to fill in: date]."}
    import io
    import re
    import zipfile

    data = W.letter({"reference": "99001-ABCDE-XYZ-L-00015"}, {"made": made, "kind": "reply", "approved_at": None}, date(2031, 12, 17))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode()
        for words in ("Send the sheets by", "This letter is issued for", "Best Regards,", "Attachment(s)"):  # no signature stands alone on a page
            assert "<w:keepNext/>" in xml[xml.rindex("<w:p>", 0, xml.index(words)) : xml.index(words)]
        body, foot = (" ".join(re.sub(r"<[^>]+>", " ", z.read(f"word/{x}.xml").decode()).split()) for x in ("document", "footer1"))
    assert "Date December 17, 2031 Attention John Example Sample CONTRACTOR's Representative Sample Builders Company Ltd." in body
    assert "[COMPANY to fill in: date]" in body and foot.startswith("Page") and "|" not in foot
    assert "Best Regards, Adam B. Al-Sample COMPANY Representative North Plant Project Attachment(s)" in body


def test_without_a_letter_of_ours_the_name_is_an_open_place():
    with db.connect() as conn:
        assert letter_form.of_company(conn) == letter_form.Form()
