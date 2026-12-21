"""TWO REVISIONS OF ONE CONTRACT PART, BOTH HELD (independent live read of 22 Dec 2026: an older and a newer set of the general
conditions, the job specification and three Schedule B attachments were both live as contract documents; the search did not prefer the
newer one, and a reply quoted a time limit from the OLDER revision that the newer one changed).

Which held contract documents are ONE PART, from STORED facts only (never a guess): the same recorded document number, the same
contract part by its own page-1 heading (`contract_checks.package_part`), or the same recorded title once its revision and date words
are left out. Which of them is NEWER, from stored facts only, in this order: a recorded replacement (`superseded_by`); the recorded
revision when every copy has one of one kind (`aim_review.references._revision`: all numbers or all letters); the recorded document
date (else effective date) when every copy has one. Otherwise the order is NOT KNOWN and said so ("revision not known"), never guessed
from a file name or an upload date.

Used by the query's evidence: the newest is ranked first, an older one is shown only with a plain "older revision" mark (on the evidence
row, in the source line the AI reads, and as a mark beside a reply that cites it). Read only; code only; nothing is sent.
"""

from __future__ import annotations

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

NEWEST = "newest"
OLDER = "older"
UNKNOWN = "unknown"
OLDER_WORDS = "older revision: a newer revision of this contract part is held"
UNKNOWN_WORDS = "revision not known: another copy of this contract part is held"
#: The start of every mark this module puts beside a reply (read back by its start).
MARK_START = "Revision check: "
#: Revision and date words left out of a title before titles are compared ("Rev 3", "Rev. B", "Revision 04", "Issued for ...", dates).
_TITLE_NOISE = re.compile(
    r"\b(?:rev(?:ision)?\.?[ \t]{0,2}[a-z0-9]{1,3}|issued[ \t]+for[ \t]+[a-z]{1,12}|ifc|ifa|ifr|\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|"
    r"(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z0-9]+")


def _title_key(title: str | None) -> str | None:
    words = _WORD.findall(_TITLE_NOISE.sub(" ", str(title or "")).lower())
    return " ".join(words) if len(words) >= 2 else None


def _number_key(number: str | None) -> str | None:
    key = re.sub(r"[^A-Z0-9]", "", str(number or "").upper())
    return key if len(key) >= 4 else None


def _facts(conn, ids: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        marks = ",".join("?" for _ in chunk)
        for r in conn.execute(
            "SELECT document_id, document_number, title, revision, document_date, effective_date, superseded_by FROM "
            f"document_classification WHERE document_role = 'CONTRACT_DOCUMENT' AND document_id IN ({marks})",
            tuple(chunk),
        ):
            out[str(r["document_id"])] = dict(r)
    return out


def _part_keys(conn, document_id: str, facts: dict[str, Any]) -> set[tuple]:
    from . import contract_checks as CC
    from .technical_query_cited import _page_one

    keys: set[tuple] = set()
    number = _number_key(facts.get("document_number"))
    if number:
        keys.add(("number", number))
    title = _title_key(facts.get("title"))
    if title:
        keys.add(("title", title))
    try:
        parts = CC.package_part([(1, _page_one(conn, document_id))])
    except Exception as exc:  # noqa: BLE001 - a page that cannot be read gives no part key; the other keys stand
        log.info("revision check: page 1 not read for its part (%s)", type(exc).__name__)
        parts = []
    if parts:
        keys.add(("part", tuple(sorted(str(p) for p in parts))))
    return keys


def _groups(conn, ids: list[str]) -> tuple[list[list[str]], dict[str, dict[str, Any]]]:
    """The held contract documents among `ids` that are one part, in groups of two or more (union of shared keys)."""
    facts = _facts(conn, ids)
    parent = {d: d for d in facts}

    def root(d: str) -> str:
        while parent[d] != d:
            parent[d] = parent[parent[d]]
            d = parent[d]
        return d

    owner: dict[tuple, str] = {}
    for d in sorted(facts):
        for key in _part_keys(conn, d, facts[d]):
            if key in owner:
                parent[root(d)] = root(owner[key])
            else:
                owner[key] = d
    groups: dict[str, list[str]] = {}
    for d in facts:
        groups.setdefault(root(d), []).append(d)
    return [sorted(g) for g in groups.values() if len(g) > 1], facts


def _order(group: list[str], facts: dict[str, dict[str, Any]], conn) -> dict[str, str]:
    """{id: NEWEST | OLDER | UNKNOWN} for one group, from stored facts only."""
    from .aim_review.references import _revision

    replaced = {d for d in group if facts[d].get("superseded_by")}
    live = [d for d in group if d not in replaced]
    out = {d: OLDER for d in replaced}
    if len(live) == 1:
        out[live[0]] = NEWEST
        return out
    revs = {d: _revision(conn, d) for d in live}
    if all(r is not None for r in revs.values()) and len({type(r) for r in revs.values()}) == 1:
        top = max(revs.values())
        newest = [d for d in live if revs[d] == top]
        if len(newest) == 1:
            out.update({d: (NEWEST if d in newest else OLDER) for d in live})
            return out
    for column in ("document_date", "effective_date"):
        dates = {d: str(facts[d].get(column) or "").strip()[:10] for d in live}
        if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) for v in dates.values()):
            top = max(dates.values())
            newest = [d for d in live if dates[d] == top]
            if len(newest) == 1:
                out.update({d: (NEWEST if d in newest else OLDER) for d in live})
                return out
    out.update({d: UNKNOWN for d in live})
    return out


def standings(conn, among) -> dict[str, str]:
    """{document id: NEWEST | OLDER | UNKNOWN} for each held contract document among `among` (ids the caller may read) that shares its
    part with another one among them; a document alone in its part is not listed."""
    ids = sorted({str(d) for d in among or () if d})
    if not ids:
        return {}
    groups, facts = _groups(conn, ids)
    out: dict[str, str] = {}
    for group in groups:
        out.update(_order(group, facts, conn))
    return out


def words(standing: str | None) -> str | None:
    return OLDER_WORDS if standing == OLDER else UNKNOWN_WORDS if standing == UNKNOWN else None


def ranked(rows: list[dict[str, Any]], standing: dict[str, str]) -> list[dict[str, Any]]:
    """`rows` (evidence rows or passages, each with a `document_id`) with every OLDER revision's row moved after the others, order
    otherwise kept, each row carrying `revision_standing` and `revision_words`."""
    marked = [{**r, "revision_standing": standing.get(str(r.get("document_id"))),
               "revision_words": words(standing.get(str(r.get("document_id"))))} for r in rows]  # fmt: skip
    return [r for r in marked if r["revision_standing"] != OLDER] + [r for r in marked if r["revision_standing"] == OLDER]


def reply_marks(passages: list[dict[str, Any]], cited: list[int]) -> list[str]:
    """The marks beside a reply that cites an older revision, or a copy whose revision is not known (`passages`: what the reply was
    given, numbered from 1; `cited`: the numbers it cites). Flagged for the engineer, never moved or rewritten."""
    older = [n for n in cited if isinstance(n, int) and 1 <= n <= len(passages) and passages[n - 1].get("revision_standing") == OLDER]
    unknown = [n for n in cited if isinstance(n, int) and 1 <= n <= len(passages)
               and passages[n - 1].get("revision_standing") == UNKNOWN]  # fmt: skip
    out = []
    if older:
        out.append(f"{MARK_START}the reply cites an OLDER revision of a contract part ({_sources(older)}); a newer revision is held. "
                   "Check that the newer revision says the same (a limit or a date may have changed) before approval.")
    if unknown:
        out.append(f"{MARK_START}the revision of {_sources(unknown)} is not known: another copy of that contract part is held. "
                   "Check which revision applies before approval.")
    return out


def _sources(numbers: list[int]) -> str:
    unique = list(dict.fromkeys(numbers))
    return ("source " if len(unique) == 1 else "sources ") + " and ".join(str(n) for n in unique)
