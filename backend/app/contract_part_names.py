"""The name of a contract part, read from its first pages (owner's corrective action 4, 2 Dec 2026).

`find(pages)` reads the first lines of a part's first pages and returns what is PRINTED there, or None:
  - a schedule letter or number ("SCHEDULE B", "Schedule 3"), an attachment, appendix, annex or exhibit number
    ("ATTACHMENT 2 TO SCHEDULE B"), the title that follows it (on the same line after a dash or colon, else on the next
    line that reads as a title), and, when printed, a document number and revision (the classification readers);
  - a running header (a line many parts share: `merged_names.running_lines`, `contract_package._running_headers`) is never read;
  - a contents page gives nothing; a label word one letter off ("SCHEDULF") is read as the word (OCR), never a short word;
  - nothing reliable printed: None. It never invents, and the current name stays.
`name` is the shown name ("Schedule B, Attachment 2 - Scope of Work - Rev 2"); `evidence` is (page, line) of the words used.

`propose` / `apply` are the controlled update: a dry-run lists current name against proposed name with the evidence and
writes nothing; `apply` goes through `document_names.rename` only (history: old name kept, who = the name finder, when).
A name an engineer set by hand is never overwritten; the file name, the id and everything else stay as they are.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
from dataclasses import dataclass, field

FINDER = "name-finder"  # `document_name_history.renamed_by` of a rename made here
TOP_LINES = 10
_LABELS = {"schedule": "Schedule", "attachment": "Attachment", "appendix": "Appendix", "annex": "Annex", "exhibit": "Exhibit"}
_VALUE = r"(?P<{n}>[A-Z]{{1,2}}|\d{{1,3}}(?:\.\d{{1,2}})?|[IVX]{{1,5}})"
_END = r"(?=$|[\s\-:\u2013\u2014.,])"
_STRIP = " ,.:-\u2013\u2014"
_SMALL = {"of", "and", "the", "for", "to", "in", "on", "a", "an", "or", "at", "by"}
_CONTENTS = re.compile(r"^(?:table\s+of\s+)?contents\b|^index\b|^list\s+of\b", re.I)
_LEADER = re.compile(r"\.{4,}|\s\d{1,3}\s*$")
_WORDS = ("schedule", "attachment", "appendix", "annex", "exhibit")
_REV = re.compile(r"^[ \t]*(?:rev(?:ision)?\b\.?[ \t]*(?:no\b\.?)?[ \t]*:?[ \t]*)(?P<v>\d{1,2}|[A-Z])[ \t]*$", re.I)


@dataclass
class Found:
    name: str
    schedule: str | None = None
    attachment: str | None = None
    title: str | None = None
    number: str | None = None
    revision: str | None = None
    evidence: list[tuple[int, str]] = field(default_factory=list)


def _one_apart(a: str, b: str) -> bool:
    from .aim_review.contract_package import _one_apart as apart

    return apart(a, b)


def _label_word(token: str) -> str | None:
    """The label a token is (exactly, or one letter off for a word of 7 letters or more), else None."""
    low = re.sub(r"[^a-z]", "", token.lower())
    if low in _LABELS:
        return _LABELS[low]
    if len(low) >= 7:
        for w in _WORDS:
            if len(w) >= 7 and _one_apart(low, w):
                return _LABELS[w]
    return None


def _norm(line: str) -> str:
    from .merged_names import _key

    return _key(line)


def _lines(text: str, running: frozenset[str]) -> list[str]:
    raw = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return [ln for ln in raw if _norm(ln) not in running][:TOP_LINES]


def _contents_page(lines: list[str]) -> bool:
    if lines and _CONTENTS.search(lines[0]):
        return True
    labels = sum(1 for ln in lines if _label_word(ln.split()[0]) and _LEADER.search(ln))
    leaders = sum(1 for ln in lines if re.search(r"\.{4,}", ln))
    return labels >= 2 or leaders >= 3


def _upper_ok(value: str, rest: str) -> bool:
    """A letter label must be printed as a capital ("Schedule b shall ..." is a sentence, not a heading)."""
    return not value.isalpha() or (rest.startswith(value.upper()) and value == value.upper())


def _split_label(line: str):
    """(schedule, attachment, rest of line) when the line is a heading that opens with a label, else None."""
    parts = line.split(None, 1)
    if len(parts) < 2:
        return None
    word = _label_word(parts[0])
    if not word:
        return None
    rest = parts[1].strip()
    m = re.match(_VALUE.format(n="v") + _END, rest)
    if not m or not _upper_ok(m.group("v"), rest):
        return None
    first = m.group("v")
    tail = rest[m.end():].lstrip(_STRIP).strip()
    schedule = attachment = None
    if word == "Schedule":
        schedule = f"Schedule {first}"
    else:
        attachment = f"{word} {first}"
        link = re.match(r"(?:to|of)\s+(\S+)\s+" + _VALUE.format(n="s") + _END, tail, re.I)
        if link and _label_word(link.group(1)) == "Schedule" and _upper_ok(link.group("s"), tail[link.start("s"):]):
            schedule = f"Schedule {link.group('s')}"
            tail = tail[link.end():].lstrip(_STRIP).strip()
    return schedule, attachment, tail


def _title_case(text: str) -> str:
    if text != text.upper():
        return text
    words = text.lower().split()
    return " ".join(w if (i and w in _SMALL) else w.capitalize() for i, w in enumerate(words))


def _title_ok(line: str) -> bool:
    from . import classification, merged_detect, pdf_headings
    from .merged_names import _NOT_TITLE, _STAMP

    if merged_detect.footer_marks(line) or classification._document_number_hits(1, line):
        return False
    if classification._revision_hits(1, line) or _STAMP.match(line) or _NOT_TITLE.search(line) or _REV.match(line):
        return False
    return len(line.split()) >= 2 and pdf_headings._reads_as_title(line) and not _split_label(line)


def _is_plain(tail: str) -> bool:
    return bool(tail) and len(tail.split()) <= 12 and not tail.endswith((".", ";", ","))


def find(pages, running: frozenset[str] = frozenset()) -> Found | None:
    """`pages`: the texts of the part's first pages (page 1 first); a list of strings or of (page_no, text)."""
    items = [(p if isinstance(p, tuple) else (i, p)) for i, p in enumerate(pages, start=1)]
    items = [(n, t) for n, t in items if (t or "").strip()][:2]
    if not items:
        return None
    first_no, first_text = items[0]
    first_lines = _lines(first_text, running)
    if _contents_page(first_lines):
        return None
    for page_no, text in items:
        lines = _lines(text, running)
        if page_no != first_no and _contents_page(lines):
            break
        for i, line in enumerate(lines[:8]):
            got = _split_label(line)
            if not got:
                continue
            schedule, attachment, tail = got
            evidence = [(page_no, line)]
            title = None
            if tail and _is_plain(tail) and not _label_word(tail.split()[0]):
                title = _title_case(tail)
            elif not tail:
                for nxt in lines[i + 1:i + 3]:
                    if _title_ok(nxt):
                        title = _title_case(nxt)
                        evidence.append((page_no, nxt))
                        break
            return _compose(schedule, attachment, title, "\n".join(lines), page_no, evidence)
    # no label printed: a printed document number with a title is still a reliable name
    from . import classification

    top = "\n".join(first_lines)
    titles = [ln for ln in first_lines if _title_ok(ln)]
    if classification._document_number_hits(1, top) and titles:
        return _compose(None, None, _title_case(titles[0]), top, first_no, [(first_no, titles[0])])
    return None


def _compose(schedule, attachment, title, top: str, page_no: int, evidence) -> Found:
    from . import classification

    numbers = classification._document_number_hits(1, top)
    rev_lines = [ln for ln in top.splitlines() if _REV.match(ln)]
    number = numbers[0][0] if numbers else None
    revision = _REV.match(rev_lines[0]).group("v").upper() if rev_lines else None
    if number:
        evidence.append((page_no, numbers[0][1]))
    if revision:
        evidence.append((page_no, rev_lines[0]))
    head = ", ".join(x for x in (schedule, attachment) if x)
    name = " - ".join(b for b in (head, title) if b)
    if number and not head:
        name = f"{name} - {number}"
    if revision:
        name += f" - Rev {revision}"
    return Found(name=name, schedule=schedule, attachment=attachment, title=title, number=number,
                 revision=revision, evidence=evidence)


# ---------------------------------------------------------------- the controlled update

def _compare(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\.pdf$", "", name or "", flags=re.I).lower()).strip()


def set_by_hand(conn, document_id: str) -> bool:
    """The shown name is one an engineer chose: its latest rename was not the finder's, or a name is set with no history."""
    row = conn.execute("SELECT display_name FROM documents WHERE id = ?", (document_id,)).fetchone()
    last = conn.execute(
        "SELECT renamed_by FROM document_name_history WHERE document_id = ? ORDER BY id DESC LIMIT 1",
        (document_id,)).fetchone()
    if last is not None:
        return last["renamed_by"] != FINDER
    return bool(row and row["display_name"])


def _page_texts(conn, document_id: str) -> list[tuple[int, str]]:
    out = []
    for r in conn.execute("SELECT page_no, text FROM pages WHERE document_id = ? ORDER BY page_no LIMIT 3", (document_id,)):
        text = r["text"] or ""
        if not text.strip():
            try:
                o = conn.execute("SELECT text FROM page_ocr WHERE document_id = ? AND page_no = ?",
                                 (document_id, r["page_no"])).fetchone()
            except sqlite3.OperationalError:  # a copy made before the recognised-text table existed
                o = None
            text = (o["text"] if o else "") or ""
        out.append((int(r["page_no"]), text))
    return out


def candidate_ids(conn) -> list[str]:
    """Documents cut from a package (a split child) or held as a contract: where a weak part name can be."""
    ids = [r[0] for r in conn.execute("SELECT DISTINCT child_id FROM merged_pdf_parts WHERE child_id IS NOT NULL")]
    with contextlib.suppress(sqlite3.OperationalError):  # a database without the kinds table
        ids += [r[0] for r in conn.execute("SELECT document_id FROM document_kinds WHERE kind = 'contract'")]
    return list(dict.fromkeys(ids))


def propose(conn, ids=None) -> list[dict]:
    """Current name against proposed name, with the evidence. Writes nothing."""
    from . import document_names, merged_names
    from .aim_review import contract_package

    ids = list(ids) if ids is not None else candidate_ids(conn)
    firsts = {i: _page_texts(conn, i) for i in ids}
    running = set(merged_names.running_lines(next((t for _n, t in p[:1]), "") for p in firsts.values()))
    with contextlib.suppress(sqlite3.OperationalError):
        running |= set(contract_package._running_headers(conn, ids))
    rows = []
    for i in ids:
        doc = conn.execute("SELECT filename, display_name FROM documents WHERE id = ?", (i,)).fetchone()
        if doc is None:
            rows.append({"id": i, "status": "not found", "current": None, "proposed": None, "evidence": []})
            continue
        current = document_names.shown(doc)
        row = {"id": i, "current": current, "proposed": None, "evidence": [], "status": "no reliable name found"}
        rows.append(row)
        found = find(firsts[i], frozenset(running))
        if found is None:
            continue
        row["evidence"] = [{"page": p, "words": w} for p, w in found.evidence]
        try:
            proposed = document_names.validate(found.name)
        except document_names.InvalidName:
            row["status"] = "proposed name not acceptable"
            continue
        row["proposed"] = proposed
        label = found.schedule or found.attachment
        if set_by_hand(conn, i):
            row["status"] = "kept: set by hand"
        elif _compare(proposed) == _compare(current):
            row["status"] = "already named"
        elif label and not merged_names.is_fallback(current) and _compare(label) in _compare(current) and (
                not found.title or _compare(found.title) in _compare(current)):
            row["status"] = "kept: current name already says it"
        else:
            row["status"] = "will rename"
    return rows


def apply(conn, ids) -> list[dict]:
    """Rename the listed documents whose proposal says "will rename", through `document_names.rename` only."""
    from . import document_names

    out = []
    for row in propose(conn, list(ids)):
        if row["status"] == "will rename":
            res = document_names.rename(row["id"], row["proposed"], FINDER)
            row["status"] = "renamed" if res["changed"] else "already named"
        out.append(row)
    return out
