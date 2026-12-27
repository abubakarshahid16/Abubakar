"""What a query is about, in one line, when its subject is only a number or a file name (owner, 22 Dec 2026: the screen must be easy to
read; about fifty rows of the live list all read as the same project code).

The words are the contractor's own: the first numbered request, else the sentence that asks. Only the polite opening ("The contractor
kindly requests COMPANY to") is taken off, and a long line is cut at a word with a visible mark. Pure code: no AI, nothing is stored. A
line built from an attachment is given only to a person who may read that attachment (rule 5), by `lines` and by the caller of `line`."""

from __future__ import annotations

import re
from typing import Any

#: The longest line shown.
MAX_CHARS = 120

_FILE_END = re.compile(r"\.(?:pdf|docx?|xlsx?|msg|eml|zip|txt|png|jpe?g|tiff?)\b", re.IGNORECASE)
#: A project's query number ("90000-ABC-XYZ-TQ-00012"), a short one ("TQ 12") or the bare type. A project prefix is a number and one or two
#: short all-capital parts joined by hyphens or underscores, nothing looser: "4500 psi relief valve TQ-00012" keeps its words.
_PROJECT = re.compile(r"(?<![A-Za-z0-9])\d{3,}(?:[-_][A-Z0-9]{2,5}){1,2}[-_](?=(?:TQ|CFC|IQ)(?![A-Za-z]))")
_QUERY_REF = re.compile(r"(?<![A-Za-z0-9])(?:TQ|CFC|IQ)(?:[-_ ][A-Z](?=[-_ ]*\d))?(?:[-_ ]*\d+)?(?![A-Za-z0-9])", re.IGNORECASE)
_MAIL = re.compile(r"^\s*(?:(?:fw|fwd|re)\s*:\s*)+", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{3,}")
_ASKS = re.compile(r"\?|\b(?:requests?|asks?|clarify|clarification|confirm|confirmation|advise|approve|whether|provide)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.?!])\s+(?=[A-Z(])")
_POLITE = re.compile(
    r"^(?:(?:the\s+)?contractor\s+(?:hereby\s+|therefore\s+)?(?:kindly\s+)?(?:asks?|requests?)\s+(?:to\s+)?(?:the\s+)?company(?:'s|\u2019s)?\s+(?:to\s+)?"
    r"|(?:kindly|please),?\s+)(?:kindly\s+|please\s+)?",
    re.IGNORECASE,
)
_LABEL = re.compile(r"^about .{0,300}?, the contractor asks for the following:?\s*$|^the contractor asks for the following:?\s*$", re.IGNORECASE)
_LEAD = re.compile(r"\s*about\s+(.{1,300}?),\s+the contractor asks for the following", re.IGNORECASE)
#: The name of the form or the mail, not of what it asks ("Technical query", "Conflict Finding Clarification form").
_KIND = re.compile(r"(?:\W|\d|_|\b(?:the|a|for|of|new|technical|quer(?:y|ies)|questions?|conflicts?|finding|clarifications?|requests?|information|forms?|tq|cfc|rfi|iq|from|contractor)\b)*", re.IGNORECASE)
#: A project's code alone: a number and short all-capital parts.
_CODE = re.compile(r"[\W_]*\d{3,}(?:[-_][A-Z0-9]{1,5})*[\W_]*")
#: A page's own heading that ran into the text ("AB001CD24 90000-PRM-0002 Page 2 of 2 Company General Use"): at a line's start, or with its mark.
_PAGE_HEAD = re.compile(
    r"(?:(?<!\S)(?:[A-Z0-9][\w-]*\d[\w-]*\s+){1,4}Page\s+\d+\s+of\s+\d+\s+Company\s+General\s+Use|^[ \t]*(?:[A-Z0-9][\w-]*\d[\w-]*\s+){1,4}Page\s+\d+\s+of\s+\d+(?!\s+(?:is|are|was|were)\b)|\bPage\s+\d+\s+of\s+\d+\s+Company\s+General\s+Use|^\s*Page\s+\d+\s+of\s+\d+)"
    r"(?:\s+QUESTION\b)?\s*",
    re.MULTILINE,
)
_OPENING = re.compile(
    r"^(?:(?:the\s+)?(?:contractor|consultant)\s+(?:(?:hereby|therefore|respectfully|kindly)\s+)*(?:asks?|requests?)\s+(?:to\s+)?(?:(?:the\s+)?company(?:['\u2019\u00b4]s)?\s+)?(?:to\s+)?"
    r"|(?:the\s+)?company\s+(?:is\s+(?:(?:kindly|therefore)\s+)*requested\s+)?to\s+)(?:kindly\s+)?(?!(?:if|that|whether)\b)",
    re.IGNORECASE,
)

#: An e-signature service's stamp on a page, its id included: never what a query asks. The id is letters and digits in groups, or one long code.
_E_SIGN = re.compile(
    r"\b(?:(?:docusign|(?:adobe\s+)?(?:acrobat\s+)?sign|adobesign|hellosign|pandadoc|signnow)\s+)?(?:envelope|transaction)\s+id\b\s*[:#]?"
    r"(?:\s*(?=[A-Z0-9-]*\d)[A-Z0-9]{4,}(?:-[A-Z0-9]+)*)?",
    re.IGNORECASE,
)
#: The words a form heads its columns with. A run of them is a table's heading, not a sentence.
_HEADS = frozenset(
    "area by category code contractor date department description discipline doc document drawing equipment item line location name no number page plant "
    "project qty quantity ref reference remarks rev revision section service sheet size status subject system tag title type unit".split()
)
_INSTRUCTION = re.compile(
    r"^\W*(?:please\s+|kindly\s+)?(?:advise|answer|approve|clarify|comment|confirm|note|provide|reply|respond|review|see|submit)\b"
    r"(?:\W+(?:item|no|point|query|question|request))?[\W\d_]*$",
    re.IGNORECASE,
)


#: Cells of the form's own table, or its sign-off block: a label that stands before a person's name, never what the query
#: asks: the whole line is left out, a name in it with it.
_FORM_CELLS = re.compile(
    r"\|\s*\||\b(?:(?:prepared|checked|reviewed|approved|issued|signed|raised|requested|originated|submitted)\s+by|originator|initiator|"
    r"signature|initials|designation|job\s+title|attention|attn)\b\s*[:|]",
    re.IGNORECASE,
)


def _says_nothing(text: str) -> bool:
    """True for a form's column heads ("ITEM TYPE AREA REF") and for a bare instruction word with a number ("Confirm: 1")."""
    if _INSTRUCTION.match(text):
        return True
    words = re.findall(r"[^\W\d_]+", text)
    if len(words) < 3 or "?" in text:
        return False
    heads = sum(w.lower() in _HEADS for w in words)
    return heads == len(words) or (text == text.upper() and heads * 2 >= len(words) and not _ASKS.search(text))


def only_a_number(subject: str | None) -> bool:
    """True when nothing readable is left of a subject once its query numbers and file endings are taken off."""
    left = _FILE_END.sub(" ", _MAIL.sub("", str(subject or "")))
    left = _QUERY_REF.sub(" ", _PROJECT.sub(" ", left)).replace("_", " ")
    return not _WORD.search(left)


def a_file_name(subject: str | None) -> bool:
    """True when a subject ends as a file's name does ("TQ-00012 - Pump seal_signed.pdf"): it names a file, not what the query is about."""
    return bool(re.search(_FILE_END.pattern + r"\W*$", str(subject or ""), re.IGNORECASE))


def of_question(question: str | None) -> str | None:
    """One line saying what a question asks, in its own words; None when it holds none."""
    from .technical_query_items import items_of

    text = "\n".join(ln for ln in _E_SIGN.sub(" ", str(question or "")).splitlines() if not _LABEL.match(ln.strip()) and not _FORM_CELLS.search(ln))
    items = items_of(text)
    text = re.sub(r"(?m)^[ \t]*\(?\d{1,2}[.):][ \t]+", "\n", text)  # one numbered request: its number goes, its paragraph stays
    said = next((i for i in items if not _says_nothing(i)), "")
    if not said:
        sentences = [s.strip() for p in re.split(r"\n\s*\n", text) for s in _SENTENCE.split(" ".join(p.split())) if s.strip()]
        sentences = [s for s in sentences if not _says_nothing(s)]
        said = next((s for s in sentences if _ASKS.search(s)), sentences[0] if sentences else "")
    said = _POLITE.sub("", " ".join(said.split())).strip(" -\u2013:;.")
    if not _WORD.search(said):
        return None
    if len(said) > MAX_CHARS:
        said = said[:MAX_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:-") + " \u2026"
    return said[0].upper() + said[1:]


def _bare(text: str) -> bool:
    """Only numbers and a project's code, with or without a query number ("FW: 90000-ABC-XYZ-PKG-3")."""
    left = _QUERY_REF.sub(" ", _FILE_END.sub(" ", _MAIL.sub("", text)))
    return only_a_number(text) or bool(_CODE.fullmatch(left))


def _own_name(question: str | None) -> str | None:
    """The form's own title, kept in the lead-in of its question ("About Pump seal size, the contractor asks for the following:")."""
    found = _LEAD.match(str(question or ""))
    name = _FILE_END.sub(" ", _MAIL.sub("", found[1])).replace("_", " ").strip() if found else ""
    if not name or _bare(name) or _KIND.fullmatch(name):
        return None
    if " " not in name:  # a file's name ("Pump-seal-size")
        name = name.replace("-", " ")
    name = " ".join(name.split())
    return name[0].upper() + name[1:]


def _plain(said: str | None) -> str | None:
    """A request as a title: without the polite opening, in the forms seen live."""
    left = _OPENING.sub("", re.sub(r"^(?:\d{1,2}[.)]\s+)+", "", said or "")).strip()
    return left[0].upper() + left[1:] if _WORD.search(left) else said


def line(item: dict[str, Any]) -> str | None:
    """The line for one query the caller has already been cleared for; None when its own subject says what it is about."""
    title = str(item.get("title_short") or "").strip()  # often the file name itself ("TQ-00012 - 90000-ABC-TQ-00012.pdf")
    if (title and not _bare(title)) or not _bare(str(item.get("subject") or "")):
        return None
    # the engineer's own wording first, in the order the evidence search uses; the form's own title says it best (walk of 25 Dec 2026: "Confirm
    # our understanding" stood for a question whose form is titled)
    asks = [item.get(k) for k in ("confirmed_question", "edited_question", "proposed_question", "extracted_question")]
    return next((name for ask in asks if (name := _own_name(ask))), None) or next((_plain(said) for ask in asks if (said := of_question(_PAGE_HEAD.sub("\n\n", str(ask or ""))))), None)


def lines(rows: list[dict[str, Any]], readable: frozenset[str] | None) -> dict[str, str]:
    """{query id: its line} for a list. `readable` is None for a person who may read everything; else a query with an attachment outside
    it gets no line, because its question may have been read from that attachment."""
    wanted = {row["id"]: said for row in rows if (said := line(row))}
    if not wanted or readable is None:
        return wanted
    from .db import connect

    with connect() as conn:
        held = conn.execute(
            "SELECT m.query_id AS query_id, a.document_id AS document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id "
            "WHERE a.document_id IS NOT NULL"
        ).fetchall()
    closed = {r["query_id"] for r in held if r["document_id"] not in readable}
    return {key: said for key, said in wanted.items() if key not in closed}
