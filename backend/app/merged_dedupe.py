"""Is a part of a merged PDF already in the library, in other bytes? (WP008, owner 2 Dec 2026.)

Exact bytes are found by the upload's own SHA-256 (`upload.find_by_hash`). This module finds the same document
saved again: another producer, the same pages. It compares PAGE TEXT, using the text the library already holds
(`pages.text`, written by `extract.extract_batch`) and the same extraction for the part (`get_text("text")` then
`quality.normalise_text`, read by `merged_split`).

THE KEY OF A PAGE is a digest of its words, lower-cased and SORTED: the same words in another reading order give
the same key; one changed value gives another. A page with fewer than `MIN_WORDS` words (a picture, a blank page,
a stamp) has NO key: it cannot be compared and is never a match.

ALREADY HELD (review A of #2051: a changed value on one page is a real revision, never a duplicate), all of:
  - the same number of pages;
  - the same number of pages without words on each side, and at least one page with words;
  - every page with words matches a page of the held document (counted with repeats).
Anything less is read in. When at least half the pages match (page counts within one), the part is noted as
"may be a new revision" of that held document, so an engineer can compare; it is still read in.

ACCESS (rule 5). A held document counts only when every role that may read the merged file may also read it, so
nobody loses a page they uploaded because its twin sits where they cannot see it. Unfiled technical-query
attachments are not library documents and are never candidates.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass

MIN_WORDS = 20
#: The share of pages that makes a part "may be a new revision" of a held document; never a duplicate.
REVISION_SHARE = 0.5
PAGE_COUNT_SLACK = 1
DUPLICATE, REVISION = "duplicate", "revision"
_WORD = re.compile(r"\w+")
_IN_BATCH = 400


def page_key(text: str | None) -> bytes | None:
    """The comparable key of one page's text, or None when it holds too few words to compare."""
    words = _WORD.findall((text or "").lower())
    if len(words) < MIN_WORDS:
        return None
    return hashlib.blake2b(
        " ".join(sorted(words)).encode("utf-8"), digest_size=16
    ).digest()


@dataclass(frozen=True)
class Match:
    """The held document (or "part:<n>", an earlier part) a part repeats or may revise, with its counts."""

    held: str
    kind: str
    matched: int
    pages: int
    no_text: int

    @property
    def note(self) -> str:
        if self.kind == REVISION:
            return (
                f"{self.matched:,} of {self.pages:,} pages have the same words as a document already held:"
                " this may be a new revision of it"
            )
        line = f"all {self.pages - self.no_text:,} pages with words are the same as a document already held"
        if self.no_text:
            line += f"; {self.no_text:,} pages have no words and were not compared"
        return line


class HeldIndex:
    """Page keys of candidate documents, by document. Candidates are ids, or "part:<n>" for an earlier part."""

    def __init__(self) -> None:
        self.keys_of: dict[str, Counter] = {}
        self.pages_of: dict[str, int] = {}
        self.no_text_of: dict[str, int] = {}
        self.by_key: dict[bytes, set[str]] = defaultdict(set)

    def add(
        self, name: str, keys: list[bytes | None], pages: int | None = None
    ) -> None:
        counted = Counter(key for key in keys if key is not None)
        self.keys_of[name] = counted
        self.pages_of[name] = len(keys) if pages is None else pages
        self.no_text_of[name] = len(keys) - sum(counted.values())
        for key in counted:
            self.by_key[key].add(name)

    def _judge(
        self, name: str, counted: Counter, pages: int, no_text: int
    ) -> Match | None:
        held_pages = self.pages_of[name]
        if abs(held_pages - pages) > PAGE_COUNT_SLACK:
            return None
        held = self.keys_of[name]
        matched = sum(min(count, held[key]) for key, count in counted.items())
        compared = sum(counted.values())
        exact = (
            held_pages == pages
            and compared > 0
            and matched == compared == sum(held.values())
            and no_text == self.no_text_of[name]
        )
        if exact:
            return Match(name, DUPLICATE, matched, pages, no_text)
        if matched >= max(1, math.ceil(REVISION_SHARE * max(pages, held_pages))):
            return Match(name, REVISION, matched, pages, no_text)
        return None

    def match(self, keys: list[bytes | None]) -> Match | None:
        """The held candidate this part repeats (a duplicate first), or may revise, or None."""
        counted = Counter(key for key in keys if key is not None)
        no_text = len(keys) - sum(counted.values())
        best: Match | None = None
        names = (
            set().union(*(self.by_key.get(key, set()) for key in counted))
            if counted
            else set()
        )
        for name in sorted(names):
            found = self._judge(name, counted, len(keys), no_text)
            if found is None:
                continue
            rank = (found.kind == DUPLICATE, found.matched)
            if best is None or rank > (best.kind == DUPLICATE, best.matched):
                best = found
        return best


def readers_of(conn, ids: list[str]) -> dict[str, set[str]]:
    """The roles that may read each of these documents: one query per batch, never one per document."""
    out: dict[str, set[str]] = defaultdict(set)
    for start in range(0, len(ids), _IN_BATCH):
        batch = ids[start : start + _IN_BATCH]
        marks = ",".join("?" * len(batch))
        for row in conn.execute(
            f"SELECT document_id, role_id FROM document_role_access"
            f" WHERE permission = 'read' AND document_id IN ({marks})",
            batch,
        ):
            out[row["document_id"]].add(row["role_id"])
    return out


def _candidates(conn, parent_id: str, sizes: set[int]) -> dict[str, int]:
    """Held documents of a fitting page count that every reader of the parent may read too."""
    from . import technical_queries

    wanted = sorted(
        {
            size + d
            for size in sizes
            for d in range(-PAGE_COUNT_SLACK, PAGE_COUNT_SLACK + 1)
        }
    )
    if not wanted:
        return {}
    marks = ",".join("?" * len(wanted))
    rows = conn.execute(
        f"SELECT id, page_count FROM documents WHERE page_count IN ({marks}) AND id != ?"
        " AND id NOT IN (SELECT child_id FROM merged_pdf_parts WHERE parent_id = ? AND child_id IS NOT NULL)",
        (*wanted, parent_id, parent_id),
    ).fetchall()
    apart = technical_queries.unfiled_attachment_ids(conn)
    readers = readers_of(conn, [parent_id, *(row["id"] for row in rows)])
    mine = readers.get(parent_id, set())
    return {
        row["id"]: row["page_count"]
        for row in rows
        if row["id"] not in apart and mine <= readers.get(row["id"], set())
    }


def held_index(
    conn, parent_id: str, sizes: set[int], beat: Callable[[], None] = lambda: None
) -> HeldIndex:
    """The page keys of every candidate held document, read from the library's stored page text."""
    index = HeldIndex()
    candidates = _candidates(conn, parent_id, sizes)
    ids = sorted(candidates)
    for start in range(0, len(ids), _IN_BATCH):
        batch = ids[start : start + _IN_BATCH]
        keys: dict[str, list[bytes | None]] = {doc: [] for doc in batch}
        marks = ",".join("?" * len(batch))
        for row in conn.execute(
            f"SELECT document_id, text FROM pages WHERE document_id IN ({marks}) ORDER BY document_id, page_no",
            batch,
        ):
            keys[row["document_id"]].append(page_key(row["text"]))
        for doc, page_keys in keys.items():
            if page_keys:
                index.add(doc, page_keys, pages=candidates[doc])
        beat()
    beat()
    return index
