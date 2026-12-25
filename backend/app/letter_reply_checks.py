"""WHAT CODE CHECKS OF A LETTER THE AI WROTE (`letter_reply`): its parts, every quote on its page, and what a person has to settle before it goes.

Nothing here rewrites a sentence or takes a decision out: a fault is listed beside the letter in plain words and holds approval until a person says
that it is settled; a blank COMPANY has to fill in holds it in any case."""

from __future__ import annotations

import re
from typing import Any

from . import letter_reader, letters
from . import technical_query_direct as D
from .db import connect

_HEADS = {"verdict": "verdict", "findings": "findings", "subject": "subject", "references": "references?", "letter": "letter",
          "notes": r"notes(?: for company)?(?: \(not sent\))?", "sources": "sources"}  # fmt: skip
_HEAD = re.compile(r"^[ \t#*_]{0,6}(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _HEADS.items()) + r")[ \t*_:]{0,6}$", re.IGNORECASE)
_MARK = re.compile(r"\[S(\d{1,3})\]")
_BLANK = re.compile(r"\[\s*COMPANY (?:to|has to|must)\b[^\[\]]{0,400}\]", re.IGNORECASE)
_DECIDE = re.compile(r"^[*_]{0,3}decide first\b[*_]{0,3}\s?[:.,-]?[*_]{0,3}\s*", re.IGNORECASE)
VERDICTS = ("right", "incomplete", "wrong")


def shown_as_sent(row: dict[str, Any]) -> bool:
    """A letter of ours counts as gone out when a person's log holds it with a status and no step still to do."""
    return bool(row["in_log"] and row["state"] != letters.WRITTEN and (row["log_status"] or "").strip())


def _parts(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {k: [] for k in _HEADS}
    now = None
    for line in str(text or "").replace("\r", "").split("\n"):
        head = _HEAD.match(line)
        if head and head.lastgroup != now and now != "sources":
            now = head.lastgroup
        elif now:
            out[now].append(line)
    if not any(x.strip() for x in out["letter"]):
        raise D.NotWritten("its answer could not be read")
    return out


def _lines(lines: list[str]) -> list[str]:
    """The points of a list, a line that goes on joined to its point."""
    out: list[str] = []
    for line in lines:
        said = line.strip()
        if not said:
            continue
        if re.match(r"[-*\u2022]\s+", said) or not out:
            out.append(re.sub(r"^[-*\u2022]\s+", "", said))
        else:
            out[-1] += f" {said}"
    return [x for x in out if x.lower().strip(" .") not in ("none", "n/a")]


def made(text: str, check: bool, reader, task: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The AI's answer as it is stored and shown. Raises `NotWritten` when it is not in the form asked for."""
    parts = _parts(text)
    marked = {k: D.plain_marks("\n".join(parts[k])).split("\n") for k in ("verdict", "findings", "letter", "notes")}
    verdict = " ".join(_MARK.sub("", " ".join(marked["verdict"])).split()).strip("*_ ") if check else None
    if check and not re.match(rf"(?:{'|'.join(VERDICTS)})\b", verdict or "", re.IGNORECASE):
        raise D.NotWritten("it gave no verdict")
    notes = _lines(marked["notes"])
    named = D.sources_of(parts["sources"])
    sources, read = [], {d for d, _page in reader.opened}  # words that are right by chance in a paper nobody opened prove nothing
    with connect() as conn:
        for n, s in sorted(named.items()):
            if s["document_id"] not in read:
                sources.append({"n": n, "document_id": None, "name": s["paper"] or "a paper that was not opened", "page": s["page"], "clause": s["clause"], "quote": s["quote"], "found": "no", "clause_seen": True})
                continue
            got = D.checked_source(conn, s, reader)
            sources.append({"n": n, "document_id": s["document_id"], "name": s["paper"] or D._stored_name(conn, s["document_id"]) or "a paper held without a title", "page": got["page"], "clause": s["clause"],
                            "quote": got["words"] or s["quote"], "found": "yes" if got["words"] else "picture" if got["seen"] else "no", "clause_seen": got["clause_seen"]})  # fmt: skip
        opened = " ".join(D._page_text(conn, d, p, p) for d, p in sorted(reader.opened))
    letter = re.sub(r"\n{3,}", "\n\n", "\n".join(marked["letter"])).strip()
    said = {
        "verdict": verdict, "findings": _lines(marked["findings"]) if check else [], "subject": " ".join(" ".join(parts["subject"]).split()).strip("*_ "),
        "references": _lines(parts["references"]), "letter": letter, "decide": [_DECIDE.sub("", x) for x in notes if _DECIDE.match(x)],
        "notes": [x for x in notes if not _DECIDE.match(x)], "sources": sources,
        "numbers": D.lone_numbers(re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "", letter), f"{opened} {task}"),
    }  # fmt: skip
    return again(said, rows)


def again(said: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The faults and blanks of the text as it stands now (after the AI, and after each change by a person)."""
    text = f"{said['subject']}\n" + "\n".join(said["references"]) + f"\n{said['letter']}"
    used = {int(n) for n in _MARK.findall(said["letter"])}
    listed = {s["n"]: s for s in said["sources"]}
    faults = []
    if gone := sorted(n for n in used if n not in listed or listed[n]["found"] == "no"):
        faults.append(f"The words behind {_which(gone)} were not found on the page named. Read the page before you rely on the sentence.")
    if seen := sorted(n for n in used if n in listed and listed[n]["found"] == "picture"):
        faults.append(f"The words behind {_which(seen)} were read from the picture of a page. Compare them.")
    if unseen := sorted(n for n in used if n in listed and listed[n]["found"] == "yes" and not listed[n]["clause_seen"]):
        faults.append(f"The clause number of {_which(unseen)} was not seen on its page. Check it.")
    if not used:
        faults.append("The letter names no source.")
    if lone := [x for x in said.get("numbers", []) if re.search(rf"(?<![\w.]){re.escape(x)}(?!\w)", _MARK.sub("", said["letter"]))]:
        faults.append(f"Numbers in the letter that stand on no page the AI opened: {', '.join(lone[:12])}. Check them.")
    ours = {r["letter"]: r for r in rows if r["side"] == letters.OUT}
    named = [letters.key(n) for n in letter_reader.numbers(text)]
    if kept := [ours[n]["reference"] for n in dict.fromkeys(named) if n in ours and not shown_as_sent(ours[n])]:
        faults.append(f"It names a letter of ours that nobody has shown as sent: {', '.join(kept)}.")
    return {**said, "faults": faults, "blanks": list(dict.fromkeys(m.group(0) for m in _BLANK.finditer(text)))}


def _which(numbers: list[int]) -> str:
    said = [f"S{n}" for n in numbers]
    return ("source " if len(said) == 1 else "sources ") + (said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}")


def clean(text: str) -> str:
    """The letter as it goes out: no source marks."""
    return re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]*\[S\d{1,3}\]", "", text))
