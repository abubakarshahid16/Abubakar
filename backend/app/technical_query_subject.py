"""Who is this query? Read from the SUBJECT of its email by code (owner, 26 Nov 2026, 02:40).

A query email's subject carries a document number with a type code: `<project>-<contractor>-<company>-<TYPE>-<running number> - <DISCIPLINE>_..._<title>`
(TYPE is TQ = technical query, CFC = conflict finding clarification, or IQ; an IQ number may carry one letter after its type, "IQ-A-<n>", as
the library's own correspondence reader reads it). The reference is the query's identity: a forward or a reply with the same
reference joins the SAME query. A subject with no reference is not dropped: it is flagged "needs a person". Shapes only here; no real number is in
this file or in its tests (invented ones).
"""

from __future__ import annotations

import re

TYPES = ("TQ", "CFC", "IQ")
TYPE_WORDS = {"TQ": "Technical query", "CFC": "Conflict finding clarification", "IQ": "IQ query"}
_REPLY = re.compile(r"^\s*(?:(?:re|fw|fwd|aw|wg)\s*:\s*)+", re.IGNORECASE)
REF = re.compile(
    r"(?<![A-Za-z0-9])(?P<pre>(?:[A-Za-z0-9._]+-){0,5})(?P<type>TQ|CFC|IQ)(?:(?<=[Ii][Qq])-[A-Za-z])?-(?P<num>\d{1,9})(?!\d)",
    re.IGNORECASE,
)
_REF = REF  # the older private name, still imported elsewhere
_DISCIPLINE = re.compile(r"^\s*[-–—]?\s*(?P<disc>[A-Za-z]{2,8})(?=[_\s]|$)")


_MORE = re.compile(  # what follows a number that begins a range or a list: "to 7", "-00007", ", 2 and 3", "& CFC-4"
    r"\s{0,3}(?P<join>to|till|until|through|thru|and|&|,|/|~|[-\u2013\u2014])(?P<gap>\s{0,3})(?P<type>(?:[A-Za-z0-9._]+-){0,5}(?:TQ|CFC|IQ)-?)?"
    r"(?P<n>\d{1,9})(?![\w.\"'])(?P<end>\s{0,3}(?:$|[-,;:&_()/\u2013\u2014]|and\b|to\b|response|reply|replies|answers?\b))?",
    re.IGNORECASE,
)
_SPAN = frozenset({"to", "till", "until", "through", "thru", "~"})


def is_range(subject: str | None) -> bool:
    """The subject names a range or a list of numbers ("CFC-00001 to 00007", "TQ-5 and TQ-6"): then no one number is the e-mail's own. A
    figure of the title ("CFC-5, 24 inch pipe", "TQ-12 and 2 pumps") is no second number: without its type it must be written with as many
    figures, be the higher one, and end the list."""
    text = _REPLY.sub("", str(subject or ""))
    found = REF.search(text)
    more = _MORE.match(text, found.end()) if found else None
    if more is None:
        return False
    if more.group("type"):
        return True
    first, second, join = found.group("num"), more.group("n"), more.group("join").lower()
    if int(second) <= int(first) or (join in "-\u2013\u2014" and more.group("gap")) or more.group("end") is None:
        return False
    return join in _SPAN or len(second) == len(first)


def series(reference: str) -> str:
    """The part of a number before its type and running number: the project's own "<project>-<contractor>-<company>"."""
    return reference.rsplit("-", 2)[0] if reference.count("-") >= 2 else ""


def parts_code(prefix: str) -> str | None:
    """The contractor's code in a number's prefix "<project>-<contractor>-<company>-": the part before the company's, or None."""
    parts = prefix.strip("-").split("-")
    return parts[-2] if len(parts) >= 3 else None


def display_number(query: dict) -> str | None:
    """THE one way a query's number is written, for the screen's API and the Word letter: the reference as the contractor wrote it in the
    subject (leading zeros kept, "...-TQ-00078"), else the stored key, else "<type>-<number>"; None when the query has no number."""
    found = REF.search(re.sub(_REPLY, "", str(query.get("subject") or "")))
    if found and not is_range(query.get("subject")):
        kind, running = found.group("type").upper(), int(found.group("num"))
        stored = str(query.get("ref_key") or "").upper()
        if stored:  # the subject's wording only when it is exactly the stored reference (the parser's own form: prefix, type, number)
            same = stored == f"{found.group('pre').upper()}{kind}-{running}"
        elif query.get("ref_type") or query.get("ref_number"):  # a list row carries no key: its type and number must be the same
            same = str(query.get("ref_type") or "").upper() == kind and str(query.get("ref_number") or "").lstrip("0") == str(running)
        else:
            same = True  # nothing stored: the number as written is all there is
        if same:  # a subject may name another query's number first: then the stored one stands. Zeros and an IQ letter are kept as written
            return found.group(0).upper()
    if query.get("ref_key"):
        return str(query["ref_key"])
    if query.get("ref_type") and query.get("ref_number"):
        return f"{query['ref_type']}-{query['ref_number']}"
    return None


def parse(subject: str | None) -> dict | None:
    """`{"reference", "type", "number", "discipline", "contractor_code", "title"}` from a subject, or None when it carries no TQ, CFC or IQ reference.

    `prefixed` is False for a bare number ("TQ-12"): two senders or projects can send the same bare number, so it never joins a query.
    `reference` is the identity: the part before the type (project, contractor, company), the type and the running number, upper case, with the
    number's leading zeros removed so "TQ-007" and "TQ-7" are one. Re:/Fwd: prefixes are ignored. `discipline` is the code after the number (None
    when there is none); `title` is the last part after the underscores (or the rest of the subject), at most 200 characters."""
    text = _REPLY.sub("", str(subject or "")).strip()
    found = REF.search(text)
    if not found:
        return None
    kind = found.group("type").upper()
    number = str(int(found.group("num")))
    prefix = found.group("pre").upper()
    rest = text[found.end() :]
    disc = _DISCIPLINE.match(rest)
    parts = [p.strip() for p in rest.split("_") if p.strip()]
    title = (
        parts[-1] if len(parts) > 1 else (rest[disc.end() :] if disc else rest)
    ).strip(" -–—_:")[:200]
    return {
        "reference": f"{prefix}{kind}-{number}",
        "prefixed": bool(prefix),  # only a number with its project-contractor-company prefix is a query's identity; a bare "TQ-12" is not
        "type": kind,
        "number": number,
        "discipline": disc.group("disc").upper() if disc else None,
        # the contractor's code: the part just before the company's in "<project>-<contractor>-<company>-<TYPE>-<n>" (None when the
        # number does not carry all three)
        "contractor_code": parts_code(prefix),
        "title": title or None,
    }
