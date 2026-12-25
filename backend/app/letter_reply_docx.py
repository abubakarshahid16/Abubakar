"""A letter the app wrote or checked, as a Word file: the letter alone, the notes for COMPANY alone, or every check of COMPANY's own letters in one
file. Made from what is stored (`letter_reply`), with the Word parts of the query reply (`technical_query_docx`); no AI step, nothing is sent."""

from __future__ import annotations

import io
from datetime import date
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from . import ai_words
from . import letter_reply_checks as K
from . import technical_query_docx as D

DRAFT = "DRAFT, AI, to be checked: not approved by COMPANY"
APPROVED = "Words approved in the app. Not valid before COMPANY's Representative signs."
TEAM = "For COMPANY only, never for the contractor. AI, to be checked"
_FOUND = {"yes": "found on the page", "picture": "read from the picture of the page, to be compared", "no": "NOT found on the page: read it yourself"}


def _day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _package(body: list[str], left: str, foot: str) -> bytes:
    sect = (
        '<w:sectPr><w:headerReference w:type="default" r:id="rId2"/><w:footerReference w:type="default" r:id="rId3"/>'
        '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1273" w:bottom="1200" w:left="1273" w:header="560" w:footer="560" w:gutter="0"/></w:sectPr>'
    )
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {D._NS} '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>{"".join(body)}{sect}</w:body></w:document>'
    )
    out = io.BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as package:
        for name, text in (("[Content_Types].xml", D._CONTENT), ("_rels/.rels", D._RELS), ("word/_rels/document.xml.rels", D._DOC_RELS), ("word/styles.xml", D._STYLES),
                           ("word/header1.xml", D._header_xml(left)), ("word/footer1.xml", D._footer_xml(foot)), ("word/document.xml", document)):  # fmt: skip
            package.writestr(name, text)
    return out.getvalue()


def _letter_body(row: dict[str, Any], kept: dict[str, Any], today: date) -> list[str]:
    made, own = kept["made"], kept["kind"] == "check"
    head = [("Number", row["reference"] if own else "[COMPANY to fill in]"), ("Date", _day(today)), ("Attention", "CONTRACTOR's Representative"),
            ("Subject", made["subject"]), ("Reference", K.clean("\n".join(made["references"])) or ("" if own else row["reference"]))]  # fmt: skip
    return [
        D._para(D._run(APPROVED if kept["approved_at"] else DRAFT), "Banner"),
        D._table([[D._p(k, bold=True), D._p(v)] for k, v in head], [1700, 7660]),
        D._p("Dear Sir,"),
        *(D._p(block, md=True) for block in K.clean(made["letter"]).split("\n") if block.strip()),
        D._p("Yours faithfully,"),
        D._p("\n\n\nCOMPANY Representative\nName, signature and date"),
    ]


def _points(title: str, lines: list[str]) -> list[str]:
    return [D._heading(title, 2), *(D._p(f"\u2022 {ai_words.written(x)}", style="ListBullet", md=True) for x in lines)] if lines else []


def _notes_body(kept: dict[str, Any]) -> list[str]:
    made = kept["made"]
    out = [D._p(f"Result: {ai_words.written(made['verdict'])}", bold=True)] if made["verdict"] else []
    out += _points("What is not right in the letter", made["findings"])
    out += _points("Decide first", made["decide"]) + _points("To fill in", made["blanks"]) + _points("Check", made["faults"]) + _points("Notes", made["notes"])
    if made["sources"]:
        rows = [["No.", "Paper", "Clause / page", "The words on the page"]]
        rows += [[f"S{s['n']}", s["name"], ", ".join(x for x in (s["clause"], f"page {s['page']}") if x), f"\u201c{s['quote']}\u201d ({_FOUND[s['found']]})"] for s in made["sources"]]
        out += [D._heading("Sources", 2), D._table(rows, [600, 2700, 1700, 4360], header=True)]
    return out


def letter(row: dict[str, Any], kept: dict[str, Any], today: date) -> bytes:
    return _package(_letter_body(row, kept, today), f"{row['reference']}"[:140], APPROVED if kept["approved_at"] else DRAFT)


def notes(row: dict[str, Any], kept: dict[str, Any], _today: date) -> bytes:
    title = f"Notes on {'our letter' if kept['kind'] == 'check' else 'the reply to'} {row['reference']}"
    return _package([D._para(D._run(title), "Title"), D._para(D._run(TEAM), "Banner"), *_notes_body(kept)], row["reference"][:140], TEAM)


def checks(found: list[tuple[dict[str, Any], dict[str, Any]]], unchecked: int, today: date) -> bytes:
    """Every check of COMPANY's own letters: one table first, then each letter with what is wrong and its corrected text."""
    table = [["Our letter", "Subject", "Result"]] + [[r["reference"], r["subject"] or "", ai_words.written(k["made"]["verdict"] or "")] for r, k in found]
    body = [D._para(D._run("Our letters to the contractor, checked"), "Title"), D._para(D._run(TEAM), "Banner"),
            D._p(f"{len(found)} letters, checked by the app against the contract, the standards and the letters of both sides. {f'{unchecked} more of our letters with a file are not checked yet. ' if unchecked else ''}State of {_day(today)}."),
            D._table(table, [2700, 3300, 3360], header=True)]  # fmt: skip
    for r, k in found:
        body += [D._heading(r["reference"]), D._p(r["subject"] or ""), *_notes_body(k)]
        if k["made"]["result"] != K.RIGHT:
            body += [D._heading("The letter, corrected", 2), *_letter_body(r, k, today)]
    return _package(body, "Our letters, checked", TEAM)
