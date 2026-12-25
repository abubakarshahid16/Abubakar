"""How COMPANY's own letters begin and end: who signs, for which project and contract, and who is addressed. Read from COMPANY's newest letters in
the library, never written in code: another project's letters bring their own names. What they do not show stays an open place."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass

from . import letters
from .correspondence_store import page_texts

#: How many of the newest letters are looked at. The words most of them print are taken: one badly read scan never names the signatory.
_NEWEST = 8
_CLOSING = re.compile(r"(?:(?:best|kind|with|warm)\s+)*regards\W*|yours\s+(?:faithfully|sincerely|truly)\W*", re.I)
_OURS = re.compile(r"(?:the\s+)?company(?:.?s)?\s+representative", re.I)
_THEIRS = re.compile(r"(?:the\s+)?contractor(?:.?s)?\s+representative", re.I)
_CONTRACT = re.compile(r"contract\s+no\.?\s*:?\s*([A-Z0-9][A-Z0-9/-]{3,30})", re.I)
#: A person's or a company's name as a line of its own: letters, points and hyphens, no label ending in a colon.
_NAME = re.compile(r"[^\W\d_][^\W\d_.'\u2019&,()-]*(?:[ .'\u2019&,()-]+[^\W\d_]+)+[.)]?")


@dataclass(frozen=True)
class Form:
    signatory: str | None = None
    project: str | None = None
    contract: str | None = None
    addressee: str | None = None
    addressee_company: str | None = None


def _name(line: str) -> str | None:
    return line if len(line) <= 90 and _NAME.fullmatch(line) else None


def read(text: str) -> Form:
    lines = [x for x in (" ".join(raw.split()) for raw in text.splitlines()) if re.search(r"\w\w", x)]
    signatory = project = addressee = firm = None
    end = next((i for i, x in enumerate(lines) if _CLOSING.fullmatch(x) and any(_OURS.fullmatch(y) for y in lines[i + 1 : i + 5])), len(lines))
    for i in range(end + 1, len(lines)):
        if _OURS.fullmatch(lines[i]):
            signatory, project = _name(lines[i - 1]) if i - 1 > end else None, _name(lines[i + 1]) if i + 1 < len(lines) else None
            break
    for i in range(1, end):
        if _THEIRS.fullmatch(lines[i]):
            addressee, firm = _name(lines[i - 1]), _name(lines[i + 1]) if i + 1 < end else None
            break
    contract = next((m[1] for x in lines[:end] if (m := _CONTRACT.fullmatch(x))), None)
    return Form(signatory, project if signatory else None, contract, addressee, firm if addressee else None)


def of_company(conn) -> Form:
    if not letters._tables(conn):
        return Form()
    rows = conn.execute("SELECT document_id, letter, facts FROM letter_files WHERE letter IS NOT NULL AND is_letter=1").fetchall()
    side = letters.sides([r["letter"] for r in conn.execute("SELECT DISTINCT letter FROM letter_files WHERE letter IS NOT NULL")])
    ours = [r for r in rows if side.get(letters._parts(r["letter"])[0]) == letters.OUT]
    ours.sort(key=lambda r: (json.loads(r["facts"] or "{}").get("dated") or "", letters._parts(r["letter"])[1]), reverse=True)
    found, seen = [], set()
    for r in ours:
        if r["letter"] not in seen:  # one letter lies here as a draft, a signed copy and a scan: it counts once
            seen.add(r["letter"])
            found.append(read("\n".join(page_texts(conn, r["document_id"], 6))))
        if len(seen) == _NEWEST:
            break

    def most(*fields: str) -> tuple:
        said = Counter(t for f in found if (t := tuple(getattr(f, x) for x in fields))[0])
        return said.most_common(1)[0][0] if said else (None,) * len(fields)

    return Form(*most("signatory", "project"), *most("contract"), *most("addressee", "addressee_company"))
