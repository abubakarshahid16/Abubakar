"""What leaves the app for a query reads as a senior engineer wrote it (owner, 23 Dec 2026): no name of an AI program in any part of an
approved file or e-mail, no Markdown sign on the page, yellow only on a sentence a check marks, no white letters. Invented words only."""

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

import pymupdf
import pytest

from app import technical_query_clean as C
from app import technical_query_docx as D
from app import technical_query_eml as E
from app import technical_query_letter as L
from app import technical_query_return as R

from .test_technical_queries import (
    temp_storage,  # noqa: F401 - the fixture is used by name
)
from .test_tq_return_document import docx, p, tbl, tc, tr, words

NAMES = re.compile(r"claude|sonnet|opus|haiku|qwen|written by|ai draft|anthropic", re.IGNORECASE)
SIGNS = re.compile(r"\*|__|##|`|\[S\d")
ANSWER = "\n".join([
    "AI draft, to be checked:",
    "## Evaluation",
    "**The lid is accepted. The bolts shall be M20.**",
    "- **Gasket** of type __B__ with `code 7` and a *soft* face",
    "1. The hinge** is kept.",
    "The spring is 2*3 mm.",
    "*Written by Claude Sonnet 4.5 (invented-model-1)*",
])  # fmt: skip


def say(text: str, **k) -> str:
    return "".join(r.text for r in C.inline([(text, None)], **k))


def query(answer: str = ANSWER, status: str = "approved", **more) -> dict:
    draft = {"id": "d1", "version": 1, "answer": answer, "citations_json": "[]", "assumptions_json": json.dumps(["**Dry** weather"]),
             "unresolved_json": json.dumps(["the Claude app did not answer in time"]), "model": "claude (through MCP) invented-sonnet-9"}  # fmt: skip
    return {"id": "q1", "subject": "TQ-90012 Invented lid", "status": status, "drafts": [draft], "evidence": [],
            "decisions": [{"decision": "approve", "draft_id": "d1"}] if status == "approved" else [],
            "messages": [{"from_address": "Ann <ann@example.com>", "subject": "TQ-90012 Invented lid", "is_inbound": 1}], **more}  # fmt: skip


def every_part(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n).decode() for n in z.namelist()}


# ------------------------------------------------------------------------------------------------------------ the signs

@pytest.mark.parametrize(("raw", "shown"), [
    ("**Bold** word", "Bold word"), ("open** word", "open word"), ("**never closed", "never closed"), ("__a__ and _b_", "a and b"),
    ("***both***", "both"), ("a **b * c** d", "a b * c d"), ("**A**B", "AB"), ("`x` and ` y", "x and y"), ("a ## b", "a b"), ("load * area", "load * area"),
    ("words* here", "words here"), ("size [S12] is", "size is"), ('size [S12 "is 3 m"] now', "size \u201cis 3 m\u201d now"),
    ("2*3", "2*3"), ("2 * 3", "2 * 3"),
    # a sign that multiplies or raises to a power is a part of the figure
    ("The load is (90-20)*1.5 = 105 kN.", "The load is (90-20)*1.5 = 105 kN."), ("F = (A+B)*3 kN", "F = (A+B)*3 kN"), ("The cost is (3 off)*2", "The cost is (3 off)*2"), ("1.5 *3 mm", "1.5 *3 mm"), ("1.5 x 10**-6 mm per year", "1.5 x 10**-6 mm per year"),
    ("10 ** 6 Pa", "10 ** 6 Pa"), ("50%*SMYS", "50%*SMYS"), ("1.5 * MAWP * (St/S)", "1.5 * MAWP * (St/S)"),
    ("pi*r**2", "pi*r**2"), ("(D/2)**2", "(D/2)**2"), ("b*d**2/6", "b*d**2/6"), ("x ** 2", "x ** 2"), ("V = pi*r**2*h", "V = pi*r**2*h"),
    ("pi/4*d**2*P", "pi/4*d**2*P"), ("Q = C*d**2*(P)**0.5", "Q = C*d**2*(P)**0.5"), ("**I = b*h**3/12**", "I = b*h**3/12"), ("**A = pi*r**2**", "A = pi*r**2"), ("Use DN 50 **100 mm** wide.", "Use DN 50 100 mm wide."),
    ("stress = load * area", "stress = load * area"),
    ("L * W", "L * W"), ("2**3", "2**3"), ("TAG_1_A", "TAG_1_A"), ("Name: ______", "Name: ______"),
    ("item #3 of 150# class", "item #3 of 150# class"), ("the note \u201cvalue 5* applies\u201d", "the note \u201cvalue 5* applies\u201d"), ("can`t", "can\u2019t"),
])  # fmt: skip
def test_signs_go_and_words_and_data_stay(raw, shown):
    assert say(raw) == shown


def test_the_contractors_own_star_stays_and_so_does_a_name():
    assert say("The value 5* is **firm**, says Claude: yes", own=False) == "The value 5* is firm, says Claude: yes"


def test_bold_over_two_sentences_is_bold_in_both():
    runs = C.inline([("**One.", 0), (" ", -1), ("Two.** Three.", 1)])
    assert [(r.text, r.bold) for r in runs] == [("One.", True), (" ", True), ("Two.", True), (" Three.", False)]


@pytest.mark.parametrize("raw", [
    "Written by Claude Sonnet 4.5.", "Written by Claude (invented-model-1) through the Claude app.", "Draft by Claude (m-1) \u2014 an engineer checks and signs before it is sent.",
    "AI draft, to be checked by an engineer", "Generated with Qwen3:9b", "This reply was written by the AI on this computer (m:9b).", "Claude:", "(written by Opus)",
])  # fmt: skip
def test_a_line_that_only_names_the_writer_goes(raw):
    assert C.inline([(raw, None)]) == []


def test_only_the_name_goes_from_a_line_that_says_more():
    assert say("Claude Sonnet 4.5: the lid is accepted.") == "The lid is accepted."
    assert say("The lid is accepted (written by Claude).") == "The lid is accepted."
    assert say("The lid is accepted. Written by Claude Opus 5. The bolt is not.") == "The lid is accepted. The bolt is not."
    for kept in ("The datasheet was prepared by the vendor.", "The note was written by Contractor (rev 2).", "The magnum opus of the works."):
        assert say(kept) == kept


@pytest.mark.parametrize("hostile", ["*", "**a", "* ", " *a", "_", "__a ", "`", "[S1 ", "[S1 \"", "(", "\u201c", "\"", "written by ", "Claude ", "#", ". Claude", " - ", "(written by "])
def test_long_hostile_lines_are_read_once(hostile):
    started = time.perf_counter()
    C.inline([(hostile * (60_000 // len(hostile)), None)])
    C.names_left(hostile * (60_000 // len(hostile)))
    C.part_text(hostile * 20_000)
    assert time.perf_counter() - started < 3


# ------------------------------------------------------------------------------------------------------------ the letter

def test_the_letter_every_part_is_clean_and_bold_is_real(tmp_path, temp_storage):  # noqa: F811
    parts = every_part(D.render(query(), tmp_path / "a.docx").read_bytes())
    for name, xml in parts.items():
        assert not NAMES.search(C.part_text(xml)), name
        assert "highlight" not in xml
    body = parts["word/document.xml"]
    said = words(body)
    assert not SIGNS.search(said.replace("2*3", "")) and "2*3" in said
    assert re.search(r"<w:b/>[^/]*</w:rPr><w:t[^>]*>The lid is accepted\.", body) and re.search(r"<w:b/></w:rPr><w:t[^>]*>The bolts shall be M20\.", body)
    assert 'w:val="Heading3"/></w:pPr><w:r><w:t xml:space="preserve">Evaluation' in body and "The hinge is kept." in said
    assert '<w:color w:val="000000"/>' in parts["word/styles.xml"].split("</w:docDefaults>")[0]


def test_the_draft_letter_keeps_its_draft_words_and_names_no_program(tmp_path, temp_storage):  # noqa: F811
    parts = every_part(D.render(query(status="awaiting_review"), tmp_path / "a.docx").read_bytes())
    everything = "\n".join(C.part_text(x) for x in parts.values())
    assert "DRAFT" in everything and "not yet approved by an engineer" in everything
    assert not re.search(r"claude|sonnet|written by", everything, re.IGNORECASE) and "did not answer in time" in everything


def test_a_name_left_in_an_approved_reply_stops_the_file_and_leaves_none(tmp_path, temp_storage):  # noqa: F811
    with pytest.raises(C.NameLeft, match="still names an AI program"):
        D.render(query("The lid was compared by Claude and is accepted."), tmp_path / "a.docx")
    assert not (tmp_path / "a.docx").exists()
    person = query("Mr Claude Martin may lift the lid.", extracted_question_main="May Claude Martin lift the lid?")
    assert "Claude Martin may" in words(every_part(D.render(person, tmp_path / "b.docx").read_bytes())["word/document.xml"])


def test_an_approved_letter_says_nothing_of_a_draft_and_a_number_stands_behind_its_own_sentence(tmp_path, temp_storage):  # noqa: F811
    q = query("The lid is accepted. The hinge is kept.", proposed_question="May the lid be used?")
    said = words(every_part(D.render(q, tmp_path / "a.docx").read_bytes())["word/document.xml"])
    assert "2. Response" in said and not re.search(r"draft|proposed answer|not yet confirmed", said, re.IGNORECASE)
    q["status"] = "awaiting_review"
    xml = every_part(D.render(q, tmp_path / "b.docx").read_bytes())["word/document.xml"].split("2. Proposed answer")[1]
    runs = [words(r) for r in re.findall(r"<w:r>.*?</w:r>", xml) if words(r)]
    assert runs[runs.index("1") - 1].endswith("accepted.")


# ------------------------------------------------------------------------------------------------------------ yellow

def test_yellow_is_on_the_marked_sentence_alone(tmp_path, temp_storage):  # noqa: F811
    q = query("The lid is accepted. The bolt is 40 mm (no source given - to be checked). **The hinge is kept.**", "awaiting_review")
    body = every_part(D.render(q, tmp_path / "a.docx").read_bytes())["word/document.xml"].split("2. Proposed answer")[1].split("Evidence for each")[0]
    yellow = [words(r) for r in re.findall(r"<w:r>.*?</w:r>", body) if "highlight" in r]
    assert yellow == ["The bolt is 40 mm."]
    out, _ = R.fill_word(docx(tbl(tr(tc(p("Company reply")), tc(p())))), R.reply_paragraphs(q, q["drafts"][0]), draft=True)
    xml = every_part(out)["word/document.xml"]
    assert [words(r) for r in re.findall(r"<w:r>.*?</w:r>", xml) if "highlight" in r] == ["The bolt is 40 mm."]


def test_a_part_note_that_fits_no_sentence_marks_only_what_states_a_figure():
    from app.technical_query_reply_checks import PART_LABEL

    answer = f"**1. Lid**\nThe lid suits the works well. The bolt is 40 mm.\n{PART_LABEL.format(n=7)}"
    pieces = [x for line in L.split({"answer": answer}, [])["lines"] for x in line if x["flag"]]
    assert {x["t"].strip() for x in pieces if not x.get("wide")} == {"The bolt is 40 mm."}
    held = [r[0] for para in R.reply_paragraphs({}, {"answer": answer}) for r in para.runs if r[2]]
    assert held == ["The bolt is 40 mm."]


# ------------------------------------------------------------------------------------------------------------ white letters

STYLES = ('<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
          '<w:style w:type="paragraph" w:styleId="Band"><w:rPr><w:color w:val="FFFFFF"/><w:shd w:val="clear" w:fill="FFFF00"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Under"><w:basedOn w:val="Band"/></w:style>'
          '<w:style w:type="table" w:styleId="Dark"><w:tblStylePr w:type="firstCol"><w:tcPr><w:shd w:val="clear" w:fill="1F3864"/></w:tcPr></w:tblStylePr></w:style>'
          "</w:styles>")  # fmt: skip


@pytest.mark.parametrize("kind", ["cell", "style", "table", "paragraph", "none"])
def test_the_answer_is_dark_on_white_whatever_the_form_does(kind):
    ppr = {"style": '<w:pPr><w:pStyle w:val="Under"/></w:pPr>', "paragraph": '<w:pPr><w:shd w:val="clear" w:fill="FFFF00"/><w:jc w:val="left"/></w:pPr>'}.get(kind, "")
    shade = '<w:shd w:val="clear" w:color="auto" w:fill="1F3864"/>' if kind == "cell" else ""
    form = tbl(tr(tc(p("Company reply")), tc(f"<w:p>{ppr}</w:p>", props=shade)))
    if kind == "table":
        form = form.replace("<w:tblPr/>", '<w:tblPr><w:tblStyle w:val="Dark"/></w:tblPr>')
    out, done = R.fill_word(docx(form, {"word/styles.xml": STYLES.encode()}), [R.Para(runs=[("The lid is accepted.", False, False)])], draft=False)
    assert done["placed"] == "in_form"
    para = re.search(r"<w:p>(?:(?!<w:p>).)*The lid is accepted.*?</w:p>", every_part(out)["word/document.xml"]).group(0)
    assert '<w:color w:val="auto"/>' in para and '<w:vanish w:val="0"/>' in para and "FFFF00" not in para and "Under" not in para
    assert ('w:fill="FFFFFF"' in para) == (kind in ("cell", "table"))


def test_the_added_section_never_takes_the_standard_styles_colour():
    out, done = R.fill_word(docx(p("An invented form.")), [R.Para(runs=[("The lid is accepted.", False, False)])], draft=False)
    assert done["placed"] == "appended"
    ours = every_part(out)["word/document.xml"].split("An invented form.")[1]
    assert all("<w:color " in r for r in re.findall(r"<w:r>.*?</w:r>", ours))


def test_a_pdf_field_with_white_letters_is_written_in_black_and_the_file_names_no_program():
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect = "Company response", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, 100, 500, 300)
    w.text_color, w.fill_color = (1, 1, 1), (0, 0, 0.3)
    page.add_widget(w)
    out, done = R.fill_pdf(doc.tobytes(), R.reply_paragraphs({}, {"answer": ANSWER}), False)
    made = pymupdf.open(stream=out, filetype="pdf")
    field = next(iter(made[0].widgets()))
    assert tuple(field.text_color) == (0, 0, 0) and tuple(field.fill_color) == (1, 1, 1)
    assert not NAMES.search(field.field_value + json.dumps(made.metadata)) and not SIGNS.search(field.field_value.replace("2*3", ""))
    assert done["placed"] == "in_form" and done["names"] == {}


def test_a_dark_place_on_a_pdf_is_not_written_on():
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(page.rect, fill=(0.1, 0.1, 0.3))
    page.insert_text((60, 100), "Company response:", color=(1, 1, 1))
    out, done = R.fill_pdf(doc.tobytes(), [R.Para(runs=[("The lid is accepted.", False, False)])], False)
    assert done["placed"] == "appended"
    spans = [s for b in pymupdf.open(stream=out, filetype="pdf")[-1].get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]]
    assert any("accepted" in s["text"] for s in spans) and {s["color"] for s in spans} == {0}


# ------------------------------------------------------------------------------------------------------------ the form and the e-mail

CORE = b'<cp:coreProperties xmlns:cp="c" xmlns:dc="d"><dc:creator>%s</dc:creator></cp:coreProperties>'


def _made(monkeypatch, tmp_path, q, form: bytes) -> dict:
    monkeypatch.setattr(R, "_folder", lambda: tmp_path)
    monkeypatch.setattr(R, "choices", lambda *_a: [{"attachment_id": "a1", "document_id": "f1", "filename": "form.docx", "kind": "word"}])
    monkeypatch.setattr(R, "_stored_bytes", lambda _d: form)
    return R.build(q, lambda _d: True)


def test_the_approved_form_and_its_email_are_clean_in_every_part(monkeypatch, tmp_path, temp_storage):  # noqa: F811
    form = docx(tbl(tr(tc(p("Company reply")), tc(p()))), {"docProps/core.xml": CORE % b"Ann"})
    made = _made(monkeypatch, tmp_path, query(), form)
    parts = every_part(Path(made["path"]).read_bytes())
    assert parts["docProps/core.xml"] == (CORE % b"Ann").decode()  # the contractor's own properties, as they were
    assert not any(NAMES.search(C.part_text(x)) for x in parts.values()) and "highlight" not in parts["word/document.xml"]
    raw, _info = E.build(query(), made)
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    text = msg.get_body(preferencelist=("plain",)).get_content()
    assert not NAMES.search(text + "".join(f"{k}{v}" for k, v in msg.items())) and not SIGNS.search(text.replace("2*3", ""))
    assert "The lid is accepted. The bolts shall be M20." in text


def test_a_name_in_the_contractors_own_form_never_stops_the_file(monkeypatch, tmp_path, temp_storage):  # noqa: F811
    form = docx(p("Raised by Claude Martin") + tbl(tr(tc(p("Company reply")), tc(p()))), {"docProps/core.xml": CORE % b"Claude"})
    assert "Raised by Claude Martin" in words(every_part(Path(_made(monkeypatch, tmp_path, query(), form)["path"]).read_bytes())["word/document.xml"])
    with pytest.raises(C.NameLeft):
        _made(monkeypatch, tmp_path, query("The lid was compared by Claude Sonnet and is accepted."), form)


def test_the_last_check_reads_a_word_cut_over_two_runs_and_the_properties():
    form = docx(p("x"))
    cut = docx("<w:p><w:r><w:t>Cla</w:t></w:r><w:r><w:t>ude</w:t></w:r></w:p>")
    for bad in (cut, docx(p("x"), {"docProps/core.xml": CORE % b"Qwen3"}), docx(p("x"), {"word/comments.xml": b'<w:c w:author="Claude"/>'})):
        with pytest.raises(C.NameLeft):
            C.refuse_docx(bad)
        with pytest.raises(C.NameLeft):
            C.refuse_docx(bad, form=form)
    C.refuse_docx(cut, form=cut)
