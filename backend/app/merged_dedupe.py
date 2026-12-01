"""Is a part of a merged PDF already in the library, in other bytes? (WP008, owner 2 Dec 2026.)

Exact bytes are found by the upload's own SHA-256 (`upload.find_by_hash`). This module finds the same document
saved again: another scan date, another producer, the same pages. It compares PAGE TEXT, using the text the
library already holds (`pages.text`, written by `extract.extract_batch`) and the same extraction for the part
(`get_text("text")` then `quality.normalise_text`, read by `merged_split`).

THE KEY OF A PAGE is a digest of its words, lower-cased and SORTED: the same words in another reading order (two
producers lay a page out differently) give the same key; one changed value gives another. A page with fewer than
`MIN_WORDS` words (a picture-only page, a blank page, a stamp) has NO key: it cannot be compared, it is never a
match and it is never a non-match on the held side; on the part's side it counts against the share, so a part
made mostly of pictures is never called a duplicate on the strength of its one page of words.

A DUPLICATE, both conditions:
  - page counts within one of each other (a cover sheet added or dropped);
  - pages that match (same key, counted with repeats) >= 90% of the LARGER of the two page counts.
90% of the larger count is symmetric (a short part is never a duplicate of a long document that merely contains
it) and leaves room for one changed page in ten (a stamp, a date). It is general: no threshold was tuned on a file.

ACCESS (rule 5). A held document counts only when every role that may read the merged file may also read it,
so nobody loses a page they uploaded because its twin sits where they cannot see it. Unfiled technical-query
attachments are not library documents and are never candidates.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

MIN_WORDS = 20
MATCH_SHARE = 0.9
PAGE_COUNT_SLACK = 1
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
    """The held document (or earlier part) a part repeats, with the counts that decided it."""

    held: str
    matched: int
    pages: int
    held_pages: int
    no_text: int

    @property
    def note(self) -> str:
        line = f"{self.matched:,} of {self.pages:,} pages have the same words as a document already held"
        if self.no_text:
            line += f"; {self.no_text:,} pages have no text and could not be compared"
        return line


class HeldIndex:
    """Page keys of candidate documents, by document. Candidates are ids, or "part:<n>" for an earlier part."""

    def __init__(self) -> None:
        self.keys_of: dict[str, Counter] = {}
        self.pages_of: dict[str, int] = {}
        self.by_key: dict[bytes, set[str]] = defaultdict(set)

    def add(self, name: str, keys: list[bytes | None]) -> None:
        counted = Counter(key for key in keys if key is not None)
        self.keys_of[name] = counted
        self.pages_of[name] = len(keys)
        for key in counted:
            self.by_key[key].add(name)

    def match(self, keys: list[bytes | None]) -> Match | None:
        """The best held candidate this part repeats, or None."""
        counted = Counter(key for key in keys if key is not None)
        pages = len(keys)
        best: Match | None = None
        for name in (
            set().union(*(self.by_key.get(key, set()) for key in counted))
            if counted
            else ()
        ):
            held_pages = self.pages_of[name]
            if abs(held_pages - pages) > PAGE_COUNT_SLACK:
                continue
            held = self.keys_of[name]
            matched = sum(min(count, held[key]) for key, count in counted.items())
            if matched < max(1, math.ceil(MATCH_SHARE * max(pages, held_pages))):
                continue
            if best is None or matched > best.matched:
                best = Match(
                    name, matched, pages, held_pages, pages - sum(counted.values())
                )
        return best


def _readers(conn, document_id: str) -> set[str]:
    return {
        r["role_id"]
        for r in conn.execute(
            "SELECT role_id FROM document_role_access WHERE document_id = ? AND permission = 'read'",
            (document_id,),
        )
    }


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
        f"SELECT id, page_count FROM documents WHERE page_count IN ({marks}) AND id != ?",
        (*wanted, parent_id),
    ).fetchall()
    readers = _readers(conn, parent_id)
    apart = technical_queries.unfiled_attachment_ids(conn)
    out: dict[str, int] = {}
    for row in rows:
        if row["id"] in apart or not readers <= _readers(conn, row["id"]):
            continue
        out[row["id"]] = row["page_count"]
    return out


def held_index(conn, parent_id: str, sizes: set[int]) -> HeldIndex:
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
                index.keys_of[doc] = Counter(
                    key for key in page_keys if key is not None
                )
                index.pages_of[doc] = candidates[doc]
                for key in index.keys_of[doc]:
                    index.by_key[key].add(doc)
    return index
