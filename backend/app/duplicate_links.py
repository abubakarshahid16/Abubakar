"""Duplicate documents found by their TEXT and LINKED, never merged (owner's mandatory corrective action 3, 2 Dec 2026).

A document arrives twice by many routes: a re-scan, the same PDF saved again by another program, a part split from a package
and also uploaded alone, an e-mail attachment that is also in the library. The upload already refuses the SAME BYTES
(`documents.sha256`); this module finds the SAME CONTENT in other bytes, and links it.

THE FINGERPRINT (`document_prints`, `document_page_prints`, `document_page_bands`; local only, made from the page text the
library already holds: the text layer, or the app's own reading of a scanned page when that is longer):
  - per page, a KEY: a digest of its words, lower-cased and sorted (`merged_dedupe.page_key`; one changed value gives another
    key). A page with fewer than `merged_dedupe.MIN_WORDS` words (a picture, a blank page, a stamp) has no key and is never
    a match;
  - per page, BANDS of a MinHash of its word set: two readings of the same page (a different scan) fall into a shared band,
    so they can be found without comparing every page with every page;
  - per document, a SIGNATURE: the page keys in order.

WHAT IS LINKED (`judge`, one pair at a time; the evidence is kept with the link: pages matched, number and revision):
  - SAME CONTENT: the same pages, every page with words matching ("5 of 5 pages match");
  - NEAR SAME CONTENT: every page with words of the smaller one is in the larger one, which has at most `NEAR_EXTRA` more
    pages and at least `NEAR_SHARE` of its pages matched: an extra cover page ("5 of 6 pages match");
  - PART OF: every page with words of the smaller one (at least `CONTAINED_MIN`) is inside a larger one with more pages than
    that: a part and its package. Containment, NEVER a duplicate;
  - REVISION OF: the same document number with another revision. Always a revision, NEVER a duplicate, however alike the text.
A page matches another by its KEY, or, only when the two documents share no key at all (two different readings of the same
paper), CLOSELY: word sets at least `CLOSE_PAGE` alike AND the same numbers AND the same revision marks. Two documents that
share some keys and differ on other pages are an edit, never a duplicate. Similar NAMES are never evidence.
Exact or near same content with two DIFFERENT recorded document numbers is only SUGGESTED: a person decides.

NON-DESTRUCTIVE. Nothing is deleted, moved or merged: each document keeps its id, file, pages, chunks, grants, citations,
classification, name and history. A link is a row of `document_links` (one row per pair of documents: who found it, when,
how; who confirmed or undid it, when), and every change of it is a row of `document_link_events`, which triggers keep
append-only. A link a person undid is never made again by the automatic check; a link a person confirmed is never changed by it.

ACCESS (rule 5: classification is not access control; a filter only narrows). Search and evidence lists (`searchable`) leave
out a linked copy's passages ONLY when the person may read the document kept, and never the last copy the person may read.
A person who cannot read the kept document keeps seeing their own copy. A document the person may not read is never named.

BOUNDED. The check runs on the ingestion worker's line: once for a new upload after indexing (`on_indexed`), and one held
document at a time when nothing else waits (`backfill_one`, lowest priority, real work first). An administrator can pause it.
Local only: nothing is sent anywhere, no model is called.

The way-back switch: DUPLICATE_LINKS_ENABLED=false (no fingerprint, no check, no hiding, no notes; the links stay recorded).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import merged_dedupe
from .db import schema_once

log = logging.getLogger(__name__)

PRINT_VERSION = 1
#: Two readings of one page: at least this share of their words in common (Jaccard on the word sets), with the same numbers.
CLOSE_PAGE = 0.85
#: Near same content: the larger document has at most this many pages more than are matched ...
NEAR_EXTRA = 2
#: ... and at least this share of its pages matched.
NEAR_SHARE = 0.75
#: A part of a package: at least this many pages with words, all inside the package.
CONTAINED_MIN = 2
#: A page key or band held by more documents than this is boilerplate (a common cover, a form's blank page): not used to
#: FIND candidates (it is still counted when two candidates are compared).
CROWDED = 40
#: At most this many candidate documents are compared with one document.
MAX_CANDIDATES = 25
#: MinHash: BANDS bands of ROWS rows. Two pages 0.8 alike share a band with a chance of about 98 percent.
BANDS, ROWS = 8, 4
_PRIME = (1 << 31) - 1
#: A held document whose check failed is tried again only after this long (one bad document never spins the idle line).
BACK_OFF_SECONDS = 600.0
#: The idle line rests this long after each document, so a long backfill never keeps the machine busy.
STEP_PAUSE_SECONDS = 0.2

SAME, NEAR, PART, REVISION = (
    "same_content",
    "near_same_content",
    "part_of",
    "revision_of",
)
RELATIONS = (SAME, NEAR, PART, REVISION)
#: The relations that let search leave a copy out: the kept document holds every page of it.
HIDING = frozenset({SAME, NEAR})
LINKED, SUGGESTED, CONFIRMED, UNDONE, WITHDRAWN = (
    "linked",
    "suggested",
    "confirmed",
    "undone",
    "withdrawn",
)
STATES = (LINKED, SUGGESTED, CONFIRMED, UNDONE, WITHDRAWN)
ACTIVE = frozenset({LINKED, CONFIRMED})
AUTOMATIC = "automatic"
METHOD_TEXT = "page text fingerprint"
METHOD_NUMBER = "document number and revision"

_WORD = re.compile(r"\w+")
_REV_WORD = re.compile(r"^(?:rev|revision)$")
_IN_BATCH = 400
_BACK_OFF: dict[str, float] = {}


def enabled() -> bool:
    """DUPLICATE_LINKS_ENABLED: the way-back switch (default on)."""
    from .config import settings

    return bool(getattr(settings, "duplicate_links_enabled", True))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS document_prints (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    -- what the print was made from (the file, when it was read, its pages): another reading makes it again
    stamp       TEXT NOT NULL,
    pages       INTEGER NOT NULL,
    keyed_pages INTEGER NOT NULL,
    signature   TEXT,
    made_at     TEXT NOT NULL,
    -- when it was last compared with the library; NULL: not yet
    checked_at  TEXT
);
CREATE TABLE IF NOT EXISTS document_page_prints (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     INTEGER NOT NULL,
    page_key    BLOB,
    words       INTEGER NOT NULL,
    PRIMARY KEY (document_id, page_no)
);
CREATE INDEX IF NOT EXISTS idx_page_prints_key ON document_page_prints(page_key);
CREATE TABLE IF NOT EXISTS document_page_bands (
    band        INTEGER NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_no     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_page_bands_band ON document_page_bands(band);
CREATE INDEX IF NOT EXISTS idx_page_bands_doc ON document_page_bands(document_id);
-- One row per PAIR of documents (pair_key: the two ids in order). NOT foreign keys, on purpose (the superseded_by precedent):
-- the record that two documents held the same content outlives either of them.
CREATE TABLE IF NOT EXISTS document_links (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    pair_key      TEXT NOT NULL UNIQUE,
    -- the copy (same content), the part (part of) or the earlier revision (revision of) ...
    document_id   TEXT NOT NULL,
    -- ... and the document kept, the package or the later revision
    other_id      TEXT NOT NULL,
    relation      TEXT NOT NULL,
    state         TEXT NOT NULL,
    method        TEXT NOT NULL,
    pages_matched INTEGER NOT NULL DEFAULT 0,
    pages_close   INTEGER NOT NULL DEFAULT 0,
    pages_this    INTEGER NOT NULL DEFAULT 0,
    pages_other   INTEGER NOT NULL DEFAULT 0,
    -- JSON: counts, and the recorded numbers and revisions of the two (local only; never document text)
    evidence      TEXT,
    found_at      TEXT NOT NULL,
    found_by      TEXT NOT NULL,
    decided_at    TEXT,
    decided_by    TEXT
);
CREATE INDEX IF NOT EXISTS idx_document_links_doc ON document_links(document_id);
CREATE INDEX IF NOT EXISTS idx_document_links_other ON document_links(other_id);
-- Every change of a link, kept for ever.
CREATE TABLE IF NOT EXISTS document_link_events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id  INTEGER NOT NULL,
    action   TEXT NOT NULL,
    state    TEXT NOT NULL,
    relation TEXT NOT NULL,
    at       TEXT NOT NULL,
    by_user  TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_document_link_events_no_update BEFORE UPDATE ON document_link_events
BEGIN SELECT RAISE(ABORT, 'document_link_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS trg_document_link_events_no_delete BEFORE DELETE ON document_link_events
BEGIN SELECT RAISE(ABORT, 'document_link_events is append-only'); END;
CREATE TABLE IF NOT EXISTS duplicate_scan_state (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    paused    INTEGER NOT NULL DEFAULT 0,
    paused_by TEXT,
    paused_at TEXT
);
"""


@schema_once
def ensure(conn) -> None:
    """The tables (additive only). Run once while the schema is unchanged (`db.schema_once`): a search never runs DDL."""
    conn.executescript(_SCHEMA)


# ------------------------------------------------------------------ the fingerprint


def _words(text: str | None) -> list[str]:
    return _WORD.findall((text or "").lower())


def _coefficients():
    import numpy as np

    rng = np.random.default_rng(20261202)
    a = rng.integers(1, _PRIME, size=BANDS * ROWS, dtype=np.uint64)
    b = rng.integers(0, _PRIME, size=BANDS * ROWS, dtype=np.uint64)
    return a, b


_COEF = None


def bands_of(words: set[str]) -> list[int]:
    """The page's MinHash bands, as signed 64-bit numbers (what SQLite keeps). Empty for a page too short to compare."""
    import numpy as np

    global _COEF
    if len(words) < 2:
        return []
    if _COEF is None:
        _COEF = _coefficients()
    a, b = _COEF
    x = np.fromiter(
        (zlib.crc32(w.encode("utf-8")) for w in words),
        dtype=np.uint64,
        count=len(words),
    )
    mins = ((a[:, None] * x[None, :] + b[:, None]) % np.uint64(_PRIME)).min(axis=1)
    out = []
    for n in range(BANDS):
        digest = hashlib.blake2b(
            n.to_bytes(1, "big") + mins[n * ROWS : (n + 1) * ROWS].tobytes(),
            digest_size=8,
        ).digest()
        out.append(int.from_bytes(digest, "big", signed=True))
    return out


def page_texts(conn, document_id: str) -> list[str]:
    """The page texts in order: the text layer, or the app's own reading of a scanned page when that is longer."""
    rows = conn.execute(
        "SELECT p.page_no, p.text, o.text AS ocr FROM pages p LEFT JOIN page_ocr o ON o.document_id = p.document_id"
        " AND o.page_no = p.page_no WHERE p.document_id = ? ORDER BY p.page_no",
        (document_id,),
    ).fetchall()
    return [
        (
            r["ocr"]
            if r["ocr"] and len(r["ocr"]) > len(r["text"] or "")
            else (r["text"] or "")
        )
        for r in rows
    ]


def _stamp_sql(alias: str = "d") -> str:
    return f"({alias}.sha256 || '|' || COALESCE({alias}.indexed_at, '') || '|' || COALESCE({alias}.page_count, ''))"


def _answerable() -> list[str]:
    from . import states

    return sorted(states.ANSWERABLE_STATES)


def _fresh_sql() -> str:
    """A print (`p`) of a document (`d`) that is read and was printed from its current reading. Parameters: the answerable
    states, then PRINT_VERSION."""
    marks = ",".join("?" * len(_answerable()))
    return f"d.status IN ({marks}) AND p.version = ? AND p.stamp = {_stamp_sql('d')}"


def make_print(conn, document_id: str) -> dict | None:
    """Make (or make again) the fingerprint of one document from its stored pages. None: not a document that is read."""
    marks = ",".join("?" * len(_answerable()))
    row = conn.execute(
        f"SELECT d.id, {_stamp_sql('d')} AS stamp FROM documents d WHERE d.id = ? AND d.status IN ({marks})",
        (document_id, *_answerable()),
    ).fetchone()
    if row is None:
        return None
    texts = page_texts(conn, document_id)
    keys = [merged_dedupe.page_key(t) for t in texts]
    signature = (
        hashlib.blake2b(
            b"".join((k if k is not None else b"-") for k in keys), digest_size=16
        ).hexdigest()
        if keys
        else None
    )
    with conn:
        conn.execute(
            "DELETE FROM document_page_prints WHERE document_id = ?", (document_id,)
        )
        conn.execute(
            "DELETE FROM document_page_bands WHERE document_id = ?", (document_id,)
        )
        for n, (text, key) in enumerate(zip(texts, keys, strict=True), 1):
            words = _words(text)
            conn.execute(
                "INSERT INTO document_page_prints (document_id, page_no, page_key, words) VALUES (?, ?, ?, ?)",
                (document_id, n, key, len(words)),
            )
            if key is not None:
                conn.executemany(
                    "INSERT INTO document_page_bands (band, document_id, page_no) VALUES (?, ?, ?)",
                    [(band, document_id, n) for band in bands_of(set(words))],
                )
        conn.execute(
            "INSERT INTO document_prints (document_id, version, stamp, pages, keyed_pages, signature, made_at, checked_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, NULL) ON CONFLICT(document_id) DO UPDATE SET version = excluded.version,"
            " stamp = excluded.stamp, pages = excluded.pages, keyed_pages = excluded.keyed_pages,"
            " signature = excluded.signature, made_at = excluded.made_at, checked_at = NULL",
            (
                document_id,
                PRINT_VERSION,
                row["stamp"],
                len(keys),
                sum(1 for k in keys if k is not None),
                signature,
                _now(),
            ),
        )
    return {"pages": len(keys), "keyed_pages": sum(1 for k in keys if k is not None)}


# ------------------------------------------------------------------ comparing two documents


@dataclass
class Side:
    """What one document brings to a comparison."""

    id: str
    pages: int
    keys: list[bytes | None]
    bands: dict[int, set[int]]  # page_no -> its bands
    number: str = ""
    revision: str = ""
    rank: tuple = ()
    texts: list[str] | None = None  # read only when a close match is tried

    @property
    def keyed(self) -> int:
        return sum(1 for k in self.keys if k is not None)


@dataclass(frozen=True)
class Found:
    """One link the check found: `document_id` is the copy / the part / the earlier revision, `other_id` the kept / the
    package / the later revision."""

    document_id: str
    other_id: str
    relation: str
    state: str
    method: str
    matched: int = 0
    close: int = 0
    pages_this: int = 0
    pages_other: int = 0
    evidence: dict = field(default_factory=dict)

    @property
    def pair_key(self) -> str:
        return "|".join(sorted((self.document_id, self.other_id)))


def _rev_norm(rev: str | None) -> str:
    from .transmittal_check import norm_rev

    s = re.sub(r"^REV(ISION)?\b", "", str(rev or "").strip().upper()).strip()
    return norm_rev(s)


def _number_norm(number: str | None) -> str:
    from .transmittal_check import norm

    return norm(number).strip("-")


def _revision_marks(words: list[str]) -> tuple[str, ...]:
    """The words that follow "rev" or "revision" on a page, in order: two readings of one page carry the same."""
    return tuple(words[i + 1] for i, w in enumerate(words[:-1]) if _REV_WORD.match(w))


def close_pages(a_text: str, b_text: str) -> bool:
    """Two readings of the same page: word sets at least CLOSE_PAGE alike, the same numbers, the same revision marks."""
    wa, wb = _words(a_text), _words(b_text)
    sa, sb = set(wa), set(wb)
    if len(wa) < merged_dedupe.MIN_WORDS or len(wb) < merged_dedupe.MIN_WORDS:
        return False
    if len(sa & sb) / max(1, len(sa | sb)) < CLOSE_PAGE:
        return False
    if {w for w in sa if any(c.isdigit() for c in w)} != {
        w for w in sb if any(c.isdigit() for c in w)
    }:
        return False
    return _revision_marks(wa) == _revision_marks(wb)


def _match_pages(conn, a: Side, b: Side) -> tuple[int, int]:
    """(pages matched, of them matched closely): one to one, by key first; closely only when the two share no key at all."""
    ka = Counter(k for k in a.keys if k is not None)
    kb = Counter(k for k in b.keys if k is not None)
    exact = sum(min(n, kb[k]) for k, n in ka.items())
    if exact:
        return exact, 0
    pairs = []
    for pa, bands_a in a.bands.items():
        for pb, bands_b in b.bands.items():
            if bands_a & bands_b:
                pairs.append((len(bands_a & bands_b), pa, pb))
    if not pairs:
        return 0, 0
    if a.texts is None:
        a.texts = page_texts(conn, a.id)
    if b.texts is None:
        b.texts = page_texts(conn, b.id)
    used_a: set[int] = set()
    used_b: set[int] = set()
    close = 0
    for _shared, pa, pb in sorted(pairs, key=lambda p: (-p[0], p[1], p[2])):
        if pa in used_a or pb in used_b:
            continue
        if (
            pa <= len(a.texts)
            and pb <= len(b.texts)
            and close_pages(a.texts[pa - 1], b.texts[pb - 1])
        ):
            used_a.add(pa)
            used_b.add(pb)
            close += 1
    return close, close


def _evidence(a: Side, b: Side, matched: int, close: int) -> dict:
    return {
        "pages": {a.id: a.pages, b.id: b.pages},
        "pages_with_words": {a.id: a.keyed, b.id: b.keyed},
        "matched": matched,
        "close": close,
        "number": {a.id: a.number or None, b.id: b.number or None},
        "revision": {a.id: a.revision or None, b.id: b.revision or None},
    }


def judge(conn, a: Side, b: Side) -> Found | None:
    """The one rule for a pair of documents (see the module's text). None: not linked."""
    from .aim_round2 import later

    na, nb = _number_norm(a.number), _number_norm(b.number)
    ra, rb = _rev_norm(a.revision), _rev_norm(b.revision)
    if na and na == nb and ra and rb and ra != rb:
        order = later(b.revision, a.revision)
        if (
            order is None
        ):  # code cannot order the two marks: the earlier upload is said first, and the evidence says so
            first, second = (a, b) if a.rank[2:] <= b.rank[2:] else (b, a)
        else:
            first, second = (a, b) if order else (b, a)
        evidence = _evidence(first, second, 0, 0) | {"order_known": order is not None}
        return Found(
            first.id,
            second.id,
            REVISION,
            LINKED,
            METHOD_NUMBER,
            0,
            0,
            first.pages,
            second.pages,
            evidence,
        )
    matched, close = _match_pages(conn, a, b)
    if matched == 0:
        return None
    small, big = (a, b) if (a.keyed, a.pages) < (b.keyed, b.pages) else (b, a)
    evidence = _evidence(small, big, matched, close)
    numbers_differ = bool(na and nb and na != nb)
    state = SUGGESTED if numbers_differ else LINKED
    evidence["numbers_differ"] = numbers_differ
    same = (
        a.pages == b.pages and a.keyed == b.keyed and matched == a.keyed and a.keyed > 0
    )
    if same or (
        matched == small.keyed > 0
        and big.pages - matched <= NEAR_EXTRA
        and matched >= math.ceil(NEAR_SHARE * big.pages)
    ):
        copy, kept = (a, b) if a.rank > b.rank else (b, a)
        return Found(copy.id, kept.id, SAME if same else NEAR, state, METHOD_TEXT, matched, close, copy.pages, kept.pages,
                     evidence)  # fmt: skip
    if matched == small.keyed >= CONTAINED_MIN and big.pages > small.pages:
        return Found(
            small.id,
            big.id,
            PART,
            LINKED,
            METHOD_TEXT,
            matched,
            close,
            small.pages,
            big.pages,
            evidence,
        )
    return None


# ------------------------------------------------------------------ the check of one document


def _sides(conn, ids: list[str]) -> dict[str, Side]:
    """The printed documents among these ids, with their keys, bands, recorded number and revision and rank."""
    from . import technical_queries

    if not ids:
        return {}
    apart = technical_queries.unfiled_attachment_ids(conn)
    out: dict[str, Side] = {}
    for start in range(0, len(ids), _IN_BATCH):
        batch = ids[start : start + _IN_BATCH]
        marks = ",".join("?" * len(batch))
        for r in conn.execute(
            f"SELECT p.document_id, p.pages, d.uploaded_at, c.document_number, c.revision FROM document_prints p"
            f" JOIN documents d ON d.id = p.document_id LEFT JOIN document_classification c ON c.document_id = p.document_id"
            f" WHERE p.document_id IN ({marks}) AND {_fresh_sql()}",
            (*batch, *_answerable(), PRINT_VERSION),
        ):
            doc = r["document_id"]
            # the kept one: a library document before an unfiled attachment, then more pages, then the earlier upload
            rank = (
                doc in apart,
                -int(r["pages"] or 0),
                str(r["uploaded_at"] or ""),
                doc,
            )
            out[doc] = Side(doc, int(r["pages"] or 0), [None] * int(r["pages"] or 0), defaultdict(set),
                            str(r["document_number"] or ""), str(r["revision"] or ""), rank)  # fmt: skip
        for r in conn.execute(
            f"SELECT document_id, page_no, page_key FROM document_page_prints WHERE document_id IN ({marks})",
            batch,
        ):
            side = out.get(r["document_id"])
            if side is not None and 1 <= r["page_no"] <= side.pages:
                side.keys[r["page_no"] - 1] = r["page_key"]
        for r in conn.execute(
            f"SELECT document_id, page_no, band FROM document_page_bands WHERE document_id IN ({marks})",
            batch,
        ):
            side = out.get(r["document_id"])
            if side is not None:
                side.bands[r["page_no"]].add(r["band"])
    return out


def _kin(conn, document_id: str) -> set[str]:
    """A merged file and the parts it wrote: their relation is the split's own record, never a duplicate."""
    out: set[str] = set()
    for r in conn.execute(
        "SELECT parent_id, child_id FROM merged_pdf_parts WHERE (parent_id = ? OR child_id = ?) AND child_id IS NOT NULL",
        (document_id, document_id),
    ):
        out.update((r["parent_id"], r["child_id"]))
    out.discard(document_id)
    return out


def candidates(conn, me: Side) -> list[str]:
    """The printed documents that share a page key or a band with this one (boilerplate left out), best first, and the
    documents with the same recorded number."""
    score: Counter = Counter()
    keys = sorted({k for k in me.keys if k is not None})
    for start in range(0, len(keys), _IN_BATCH):
        batch = keys[start : start + _IN_BATCH]
        marks = ",".join("?" * len(batch))
        crowded = {
            r[0]
            for r in conn.execute(
                f"SELECT page_key FROM document_page_prints WHERE page_key IN ({marks}) GROUP BY page_key"
                f" HAVING COUNT(DISTINCT document_id) > ?",
                (*batch, CROWDED),
            )
        }
        wanted = [k for k in batch if k not in crowded]
        if wanted:
            marks = ",".join("?" * len(wanted))
            for r in conn.execute(
                f"SELECT document_id, COUNT(*) AS n FROM document_page_prints WHERE page_key IN ({marks})"
                f" AND document_id != ? GROUP BY document_id",
                (*wanted, me.id),
            ):
                score[r["document_id"]] += r["n"] * BANDS
    bands = sorted({b for page in me.bands.values() for b in page})
    for start in range(0, len(bands), _IN_BATCH):
        batch = bands[start : start + _IN_BATCH]
        marks = ",".join("?" * len(batch))
        crowded = {
            r[0]
            for r in conn.execute(
                f"SELECT band FROM document_page_bands WHERE band IN ({marks}) GROUP BY band"
                f" HAVING COUNT(DISTINCT document_id) > ?",
                (*batch, CROWDED),
            )
        }
        wanted = [b for b in batch if b not in crowded]
        if wanted:
            marks = ",".join("?" * len(wanted))
            for r in conn.execute(
                f"SELECT document_id, COUNT(*) AS n FROM document_page_bands WHERE band IN ({marks})"
                f" AND document_id != ? GROUP BY document_id",
                (*wanted, me.id),
            ):
                score[r["document_id"]] += r["n"]
    best = [
        doc
        for doc, _n in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[
            :MAX_CANDIDATES
        ]
    ]
    number = _number_norm(me.number)
    if number:
        for r in conn.execute(
            "SELECT c.document_id, c.document_number FROM document_classification c JOIN document_prints p"
            " ON p.document_id = c.document_id WHERE c.document_id != ? AND c.document_number IS NOT NULL",
            (me.id,),
        ):
            if (
                _number_norm(r["document_number"]) == number
                and r["document_id"] not in best
            ):
                best.append(r["document_id"])
    return best


def check(conn, document_id: str) -> list[Found]:
    """Compare one printed document with the library and record what is found. Automatic links of this document that are no
    longer found are withdrawn; a link a person confirmed or undid is never changed."""
    me = _sides(conn, [document_id]).get(document_id)
    if me is None:
        return []
    kin = _kin(conn, document_id)
    others = [doc for doc in candidates(conn, me) if doc not in kin]
    sides = _sides(conn, others)
    found = [
        f
        for f in (judge(conn, me, sides[doc]) for doc in others if doc in sides)
        if f is not None
    ]
    changed = False
    with conn:
        for f in found:
            changed = _record(conn, f) or changed
        kept = {f.pair_key for f in found}
        for r in conn.execute(
            "SELECT id, pair_key, relation FROM document_links WHERE (document_id = ? OR other_id = ?) AND found_by = ?"
            " AND state IN (?, ?)",
            (document_id, document_id, AUTOMATIC, LINKED, SUGGESTED),
        ).fetchall():
            if r["pair_key"] not in kept:
                conn.execute(
                    "UPDATE document_links SET state = ? WHERE id = ?",
                    (WITHDRAWN, r["id"]),
                )
                _event(
                    conn,
                    r["id"],
                    "no longer found",
                    WITHDRAWN,
                    r["relation"],
                    AUTOMATIC,
                )
                changed = True
        conn.execute(
            "UPDATE document_prints SET checked_at = ? WHERE document_id = ?",
            (_now(), document_id),
        )
    if changed:
        _cleared()
    return found


def _event(conn, link_id: int, action: str, state: str, relation: str, by: str) -> None:
    conn.execute(
        "INSERT INTO document_link_events (link_id, action, state, relation, at, by_user) VALUES (?, ?, ?, ?, ?, ?)",
        (link_id, action, state, relation, _now(), by),
    )


def _record(conn, f: Found) -> bool:
    """Write what the check found. True when a link changed."""
    row = conn.execute(
        "SELECT * FROM document_links WHERE pair_key = ?", (f.pair_key,)
    ).fetchone()
    values = (f.document_id, f.other_id, f.relation, f.method, f.matched, f.close, f.pages_this, f.pages_other,
              json.dumps(f.evidence, sort_keys=True))  # fmt: skip
    if row is None:
        cur = conn.execute(
            "INSERT INTO document_links (pair_key, document_id, other_id, relation, method, pages_matched, pages_close,"
            " pages_this, pages_other, evidence, state, found_at, found_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (f.pair_key, *values, f.state, _now(), AUTOMATIC),
        )
        _event(conn, cur.lastrowid, "found", f.state, f.relation, AUTOMATIC)
        return True
    if row["state"] in (UNDONE, CONFIRMED):
        return False  # a person's decision stands
    before = (row["document_id"], row["other_id"], row["relation"], row["method"], row["pages_matched"], row["pages_close"],
              row["pages_this"], row["pages_other"], row["evidence"])  # fmt: skip
    if before == values and row["state"] == f.state:
        return False
    conn.execute(
        "UPDATE document_links SET document_id = ?, other_id = ?, relation = ?, method = ?, pages_matched = ?, pages_close = ?,"
        " pages_this = ?, pages_other = ?, evidence = ?, state = ?, found_at = ?, found_by = ? WHERE id = ?",
        (*values, f.state, _now(), AUTOMATIC, row["id"]),
    )
    _event(conn, row["id"], "found again", f.state, f.relation, AUTOMATIC)
    return True


def _cleared() -> None:
    """A kept search result may hold a copy's passages: forget them."""
    from . import search

    search.clear_search_cache()


# ------------------------------------------------------------------ when it runs


def paused(conn) -> bool:
    row = conn.execute(
        "SELECT paused FROM duplicate_scan_state WHERE id = 1"
    ).fetchone()
    return bool(row and row["paused"])


def set_paused(conn, value: bool, by: str | None) -> None:
    with conn:
        conn.execute(
            "INSERT INTO duplicate_scan_state (id, paused, paused_by, paused_at) VALUES (1, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET paused = excluded.paused, paused_by = excluded.paused_by,"
            " paused_at = excluded.paused_at",
            (1 if value else 0, by, _now()),
        )


def _to_print(conn, limit: int) -> list[str]:
    marks = ",".join("?" * len(_answerable()))
    return [
        r[0]
        for r in conn.execute(
            f"SELECT d.id FROM documents d LEFT JOIN document_prints p ON p.document_id = d.id WHERE d.status IN ({marks})"
            f" AND (p.document_id IS NULL OR p.version != ? OR p.stamp != {_stamp_sql('d')}) ORDER BY d.uploaded_at, d.id"
            " LIMIT ?",
            (*_answerable(), PRINT_VERSION, int(limit)),
        )
    ]


def _to_check(conn, limit: int) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            f"SELECT p.document_id FROM document_prints p JOIN documents d ON d.id = p.document_id WHERE p.checked_at IS NULL"
            f" AND {_fresh_sql()} ORDER BY d.uploaded_at, d.id LIMIT ?",
            (*_answerable(), PRINT_VERSION, int(limit)),
        )
    ]


def step(conn, document_id: str) -> list[Found]:
    """Print one document when its print is missing or stale, then compare it with the library."""
    if _needs_print(conn, document_id):
        make_print(conn, document_id)
    return check(conn, document_id)


def _needs_print(conn, document_id: str) -> bool:
    marks = ",".join("?" * len(_answerable()))
    row = conn.execute(
        f"SELECT 1 FROM documents d LEFT JOIN document_prints p ON p.document_id = d.id WHERE d.id = ? AND d.status IN ({marks})"
        f" AND (p.document_id IS NULL OR p.version != ? OR p.stamp != {_stamp_sql('d')})",
        (document_id, *_answerable(), PRINT_VERSION),
    ).fetchone()
    return row is not None


def on_indexed(document_id: str) -> None:
    """After a new upload is indexed, on the ingestion worker's line: its fingerprint, then the check. Never raises."""
    if not enabled():
        return
    try:
        from .db import connect

        conn = connect()
        ensure(conn)
        if paused(conn):
            return  # the idle line picks it up when the check is resumed
        step(conn, document_id)
    except Exception as exc:  # noqa: BLE001 - logged by type only; a fault here never fails the ingestion worker
        log.warning("duplicates: not checked after indexing (%s)", type(exc).__name__)


def backfill_one(conn=None) -> bool:
    """ONE held document printed and checked, when nothing else waits (the ingestion worker's lowest priority). False:
    nothing left, paused, real work waiting, or switched off."""
    if not enabled():
        return False
    from . import drawing_tags
    from .db import connect

    conn = conn or connect()
    ensure(conn)
    if paused(conn) or drawing_tags.work_waiting(conn):
        return False
    now = time.monotonic()
    pending = [d for d in _to_print(conn, 5 + len(_BACK_OFF)) + _to_check(conn, 5 + len(_BACK_OFF))
               if _BACK_OFF.get(d, 0.0) <= now]  # fmt: skip
    if not pending:
        return False
    doc = pending[0]
    try:
        step(conn, doc)
    except Exception:
        _BACK_OFF[doc] = now + BACK_OFF_SECONDS
        raise
    time.sleep(STEP_PAUSE_SECONDS)
    return True


def progress(conn) -> dict:
    """Counts over the whole library (for an administrator), never a name."""
    ensure(conn)
    marks = ",".join("?" * len(_answerable()))
    held = conn.execute(
        f"SELECT COUNT(*) FROM documents WHERE status IN ({marks})", _answerable()
    ).fetchone()[0]
    return {
        "documents": held,
        "to_fingerprint": len(_to_print(conn, 1_000_000)),
        "to_check": len(_to_check(conn, 1_000_000)),
        "paused": paused(conn),
        "switched_on": enabled(),
    }


# ------------------------------------------------------------------ search and the screens


def _active_hiding(conn) -> list[tuple[str, str]]:
    marks = ",".join("?" * len(HIDING))
    rows = conn.execute(
        f"SELECT document_id, other_id FROM document_links WHERE state IN (?, ?) AND relation IN ({marks})",
        (*sorted(ACTIVE), *sorted(HIDING)),
    )
    return [(r["document_id"], r["other_id"]) for r in rows]


def hidden_among(
    edges: list[tuple[str, str]], allowed: frozenset[str]
) -> frozenset[str]:
    """The copies to leave out of a search within `allowed`. Links run copy -> kept; a document with no link onward (within
    `allowed`) stays shown. A copy is left out only when a chain of links from it ends on a document that stays shown, so the
    content is always still there for the person. A loop that never ends on a shown document (never made, never trusted
    either) hides nothing."""
    onward: dict[str, set[str]] = defaultdict(set)
    back: dict[str, set[str]] = defaultdict(set)
    for copy, kept in edges:
        if copy in allowed and kept in allowed and copy != kept:
            onward[copy].add(kept)
            back[kept].add(copy)
    shown_ends = [doc for doc in back if doc not in onward]
    reaches: set[str] = set(shown_ends)
    queue = list(shown_ends)
    while queue:
        doc = queue.pop()
        for copy in back.get(doc, ()):
            if copy not in reaches:
                reaches.add(copy)
                queue.append(copy)
    return frozenset(doc for doc in onward if doc in reaches)


def searchable(allowed) -> frozenset[str]:
    """`allowed` without the linked copies whose kept document the person may also read (an intersection: never widened)."""
    allowed = frozenset(allowed)
    if not enabled() or len(allowed) < 2:
        return allowed
    try:
        from .db import connect

        conn = connect()
        ensure(conn)
        return allowed - hidden_among(_active_hiding(conn), allowed)
    except Exception as exc:  # noqa: BLE001 - a fault here never empties a search: every readable document stays
        log.warning("duplicates: search not narrowed (%s)", type(exc).__name__)
        return allowed


def _pages_words(matched: int, of: int) -> str:
    return f"{matched:,} of {of:,} pages match"


def words_for(link: dict, me: str, other_name: str) -> str:
    """What a document's screen says about one active link, from that document's side."""
    rel, mine = link["relation"], link["document_id"] == me
    if rel in HIDING:
        of = max(int(link["pages_this"] or 0), int(link["pages_other"] or 0))
        line = f"Same content as {other_name} ({_pages_words(int(link['pages_matched'] or 0), of)}"
        if int(link["pages_close"] or 0):
            line += f"; {int(link['pages_close']):,} read as a different scan of the same page"
        return line + ")"
    if rel == PART:
        n = int(link["pages_matched"] or 0)
        return f"Part of {other_name} (its {n:,} pages with words are inside it)" if mine else (
            f"Holds {other_name} ({n:,} pages with words)")  # fmt: skip
    ev = json.loads(link["evidence"] or "{}")
    if not ev.get("order_known", True):
        return f"Another revision of {other_name} (which came first is not known)"
    return (
        f"Earlier revision of {other_name}"
        if mine
        else f"Later revision of {other_name}"
    )


def notes_for(ids, scope) -> dict[str, list[dict]]:
    """{document id: what its screen says about its active links}, naming only documents the caller may read."""
    from .document_names import shown_by_ids

    ids = [str(i) for i in ids]
    if not enabled() or not ids:
        return {}
    from .db import connect

    conn = connect()
    ensure(conn)
    links: list[dict] = []
    for start in range(0, len(ids), _IN_BATCH):
        batch = ids[start : start + _IN_BATCH]
        marks = ",".join("?" * len(batch))
        links += [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM document_links WHERE state IN (?, ?) AND (document_id IN ({marks}) OR other_id IN ({marks}))",
                (*sorted(ACTIVE), *batch, *batch),
            )
        ]
    wanted = set(ids)
    ends = {doc for link in links for doc in (link["document_id"], link["other_id"])}
    names = shown_by_ids(doc for doc in sorted(ends) if scope.may_read(doc))
    out: dict[str, list[dict]] = defaultdict(list)
    for link in sorted(links, key=lambda link: link["id"]):
        for me, other in (
            (link["document_id"], link["other_id"]),
            (link["other_id"], link["document_id"]),
        ):
            if me in wanted and other in names:
                out[me].append({"link_id": link["id"], "relation": link["relation"], "document_id": other,
                                "words": words_for(link, me, names[other])})  # fmt: skip
    return dict(out)


# ------------------------------------------------------------------ an administrator's list and decisions


def counts(conn) -> dict:
    ensure(conn)
    by: dict[str, dict[str, int]] = {rel: dict.fromkeys(STATES, 0) for rel in RELATIONS}
    for r in conn.execute(
        "SELECT relation, state, COUNT(*) AS n FROM document_links GROUP BY relation, state"
    ):
        if r["relation"] in by and r["state"] in by[r["relation"]]:
            by[r["relation"]][r["state"]] = r["n"]
    return by


def listing(conn, relation: str | None = None, state: str | None = None) -> list[dict]:
    """Every link with its evidence, newest first (for an administrator: the admin role holds every document)."""
    from .document_names import shown_by_ids

    ensure(conn)
    where, params = [], []
    if relation:
        where.append("l.relation = ?")
        params.append(relation)
    if state:
        where.append("l.state = ?")
        params.append(state)
    sql = (
        "SELECT l.*, COALESCE(NULLIF(u.display_name, ''), u.email) AS decided_by_name FROM document_links l"
        " LEFT JOIN users u ON u.id = l.decided_by"
        + (f" WHERE {' AND '.join(where)}" if where else "")
        + " ORDER BY l.found_at DESC, l.id DESC"
    )
    rows = [dict(r) for r in conn.execute(sql, params)]
    names = shown_by_ids(
        {r["document_id"] for r in rows} | {r["other_id"] for r in rows}
    )
    out = []
    for r in rows:
        ev = json.loads(r["evidence"] or "{}")
        side = _side_of(names, ev)
        out.append({
            "id": r["id"], "relation": r["relation"], "state": r["state"], "method": r["method"],
            "document": side(r["document_id"]), "other": side(r["other_id"]),
            "pages_matched": r["pages_matched"], "pages_close": r["pages_close"],
            "numbers_differ": bool(ev.get("numbers_differ")),
            "words": words_for(r, r["document_id"], names.get(r["other_id"]) or "a document no longer held"),
            "found_at": r["found_at"], "found_by": r["found_by"], "decided_at": r["decided_at"],
            "decided_by": r["decided_by_name"] if r["decided_by"] else None,
        })  # fmt: skip
    return out


def _side_of(names: dict[str, str], ev: dict):
    def side(doc: str) -> dict:
        return {"id": doc, "name": names.get(doc), "held": doc in names,
                "pages": (ev.get("pages") or {}).get(doc), "number": (ev.get("number") or {}).get(doc),
                "revision": (ev.get("revision") or {}).get(doc)}  # fmt: skip

    return side


class UnknownLink(KeyError):
    pass


def decide(conn, link_id: int, action: str, user_id: str | None) -> dict:
    """An administrator confirms a link (it counts from now on, and the automatic check never changes it) or undoes it (it no
    longer counts, and the automatic check never makes it again). Recorded as an event; nothing else is touched."""
    ensure(conn)
    state = {"confirm": CONFIRMED, "undo": UNDONE}[action]
    with conn:
        row = conn.execute(
            "SELECT * FROM document_links WHERE id = ?", (int(link_id),)
        ).fetchone()
        if row is None:
            raise UnknownLink(link_id)
        changed = row["state"] != state
        if changed:
            conn.execute(
                "UPDATE document_links SET state = ?, decided_at = ?, decided_by = ? WHERE id = ?",
                (state, _now(), user_id, row["id"]),
            )
            _event(conn, row["id"], "confirmed" if action == "confirm" else "undone", state, row["relation"],
                   user_id or "an administrator")  # fmt: skip
    _cleared()
    return {"id": int(link_id), "state": state, "changed": changed}


def recheck_all(conn) -> int:
    """Compare every printed document with the library again over idle time (after numbers or revisions were corrected).
    Decisions a person made stand. Returns how many documents will be checked again."""
    ensure(conn)
    with conn:
        return conn.execute(
            "UPDATE document_prints SET checked_at = NULL WHERE checked_at IS NOT NULL"
        ).rowcount
