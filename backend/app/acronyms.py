"""Acronym expansions harvested from the documents themselves.

The lexical gate refuses a question naming something absent from the corpus,
which is right, and it made one thing wrong: a document that spells out
"nominal dry film thickness" without ever writing "NDFT" refused a question
asking for the NDFT. The term genuinely was not there, and the reader was
still asking a fair question.

NORSOK happens to carry a clause 3.2 Abbreviations, so relying on a glossary
clause would have looked sufficient. It is not. Engineering specifications are
dense with acronyms - SSPC, EEMUA, MAWP, PWHT, NDT - and a client uploads their own
documents. One without a glossary clause would refuse half their questions.

So the map is built from the document in every form the definition occurs:

    nominal dry film thickness (NDFT)     parenthetical
    NDFT (nominal dry film thickness)     inverse parenthetical
    NDFT   nominal dry film thickness     glossary or abbreviations row

and matching is bidirectional: asking about "nominal dry film thickness" finds
chunks that only write NDFT, and asking about NDFT finds chunks that only
spell it out.

THE VALIDATOR IS THE WHOLE THING. Harvesting these patterns without one
produces mostly rubbish - measured on this corpus it gave "AB" meaning "show
that" and "BC" meaning "e interpret this by the two boundary conditions",
because the pattern captures whatever lowercase run happens to sit next to a
capitalised token. Requiring the expansion's word initials to spell the
acronym removes essentially all of it: "coating procedure specification" is
CPS, and "show that" is not AB.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import inspect
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import live_guard
from .config import settings
from .db import connect, rows_at_once

#: Words an acronym is allowed to skip. "National Association of Corrosion
#: Engineers" is NACE, not NAOCE.
SKIPPABLE = {"of", "and", "the", "for", "in", "on", "at", "to", "a", "an", "or", "with"}

#: An acronym as documents write them: upper case, short, possibly hyphenated
#: or slashed. Two characters minimum - a single letter is not an abbreviation.
_ACRONYM = re.compile(r"^[A-Z][A-Z0-9]*(?:[-/][A-Z0-9]+)*$")

#: "nominal dry film thickness (NDFT)"
#:
#: THE DEFINITION OF A MATCH, AND NEVER RUN OVER A WHOLE TEXT. With no leading
#: anchor, `finditer` tried it at every letter of the corpus and each attempt
#: walked up to seven words before failing: 9.2 s of a 9.5 s harvest over
#: 3.4 MB (perf audit item 2). `_parentheticals` below finds the bracket first
#: and runs this only over the words that could precede it; the matches are
#: identical, which a golden-diff test holds it to.
_PARENTHETICAL = re.compile(
    r"([A-Za-z][A-Za-z\-]*(?:\s+[A-Za-z][A-Za-z\-]*){1,6})\s*\(\s*([A-Z][A-Z0-9\-/]{1,9})\s*\)"
)

#: The bracketed acronym alone - the cheap, rare thing to look for first.
#: Exactly the tail of `_PARENTHETICAL`, so every place that pattern can end
#: is one of these hits.
_BRACKETED = re.compile(r"\(\s*[A-Z][A-Z0-9\-/]{1,9}\s*\)")

#: The characters a `_PARENTHETICAL` word may contain.
_WORD_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-")

#: How many words `_PARENTHETICAL` allows before the bracket: one, then 1-6.
_MAX_WORDS = 7

#: "NDFT (nominal dry film thickness)"
_INVERSE = re.compile(
    r"\b([A-Z][A-Z0-9\-/]{1,9})\s*\(\s*([A-Za-z][A-Za-z\-]*(?:\s+[A-Za-z][A-Za-z\-]*){1,6})\s*\)"
)

#: A glossary row: the acronym, then its expansion, then the next acronym.
#: Abbreviations clauses extract as one long run rather than as table rows, so
#: the boundary is the next all-caps token rather than a newline.
#: The expansion words may be capitalised - NORSOK's row reads "NACE National
#: Association of Corrosion Engineers" - but a word in ALL CAPS is the next
#: acronym, not part of this expansion, so only the first letter may be upper.
#: A hyphenated compound is ONE word whose parts may each be capitalised
#: ("Post-Weld Heat Treatment", "Non-Destructive Examination"). The old class
#: `[a-z\-]*` stopped at the capital after the hyphen, so every row with such a
#: compound failed the whole match and its acronym was never harvested
#: (2026-10-05: PWHT in a standard's own acronym list).
_EXPANSION_WORD = r"[A-Za-z][a-z]*(?:-[A-Za-z][a-z]*)*"
_GLOSSARY_ROW = re.compile(
    r"\b([A-Z][A-Z0-9\-/]{1,9})\s+"
    r"(" + _EXPANSION_WORD + r"(?:\s+" + _EXPANSION_WORD + r"){1,7})"
    r"(?=\s+[A-Z][A-Z0-9\-/]{1,9}\s|\s*$)"
)

MIN_ACRONYM_LENGTH = 2
MAX_EXPANSION_WORDS = 8

#: PER-DOCUMENT MAPS: (database, document) -> (the signature it was read at, its map). ONE per document, the newest, so the memory
#: follows the library. It was an LRU of 4,096 maps: with 5,588 papers every search over the library threw out the maps it was about to
#: need and read the library's text again, minutes inside the server (25 Dec 2026). A number of papers is never the limit here.
_doc_cache: dict[tuple[str, str], tuple[tuple, dict[str, frozenset[str]]]] = {}

#: PER-SCOPE MERGED MAPS, bounded LRU. A scope's map is the UNION of the maps
#: of the documents it may read - never more - so the scoping rule is the
#: same as before: a document outside the caller's grants contributes nothing.
_scope_cache: OrderedDict[tuple, dict[str, set[str]]] = OrderedDict()

_cache_lock = threading.Lock()

#: ONE BUILD AT A TIME (#606). Two requests that both find a document's map
#: cold used to both read and scan the document's text. The second now waits
#: for the first and finds the map in the cache.
_build_lock = threading.Lock()

#: Set (to a list) inside a USER REQUEST by `request_scope`. While it is set,
#: a document map that is not already cached is NOT built: the document is
#: skipped, recorded in the list, and the caller says so in its result. The
#: build belongs to the startup warm-up and to `warm_in_background`, never to
#: a request (cold build measured at about 21 s on 40,293 chunks).
_NO_BUILD: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar(
    "acronyms_no_build", default=None)


#: A QUESTION IN THE RUNNING SERVER READS AT MOST THIS MANY PAPERS ITSELF (about a second). With more to read (right after a start on a
#: library nobody has read yet, or a big load) it goes on without them, is not kept as a finished answer (`left_out`), and the background
#: reads them. The built-in list and every map already read still apply.
READ_IN_A_QUESTION = 20
_left_out = 0


def left_out() -> int:
    """Moves each time a map was put together without some of its papers. A caller that keeps results compares it before and after."""
    return _left_out


@contextmanager
def request_scope() -> Iterator[list[str]]:
    """Inside, `harvest` never builds a missing document map. Yields the list
    of document ids that were skipped because their map was not built yet."""
    skipped: list[str] = []
    token = _NO_BUILD.set(skipped)
    try:
        yield skipped
    finally:
        _NO_BUILD.reset(token)


def looks_like_acronym(term: str) -> bool:
    """Is this token written the way documents write abbreviations?"""
    return (
        len(term) >= MIN_ACRONYM_LENGTH
        and len(term) <= 12
        and bool(_ACRONYM.match(term))
        and any(c.isalpha() for c in term)
    )


def initials_match(acronym: str, expansion: str) -> bool:
    """Do the expansion's word initials spell the acronym?

    Skippable function words may be omitted but never inserted, and every
    letter of the acronym has to be consumed in order. This is what separates
    "coating procedure specification" = CPS from "show that" = AB.
    """
    letters = [c for c in acronym.upper() if c.isalnum()]
    words = [w for w in re.split(r"[\s\-]+", expansion.strip()) if w]
    if not letters or not words or len(words) > MAX_EXPANSION_WORDS:
        return False

    i = 0
    for word in words:
        if i < len(letters) and word[:1].upper() == letters[i]:
            i += 1
            continue
        if word.lower() in SKIPPABLE:
            continue
        # a substantive word that does not contribute a letter means this is
        # not an expansion of this acronym
        return False
    return i == len(letters)


def normalise_expansion(expansion: str) -> str:
    """One canonical spelling of an expansion.

    The patterns capture whatever precedes the bracket, so "the nominal dry
    film thickness (NDFT)" yields a leading article. Left in, the stored
    expansion no longer equals the phrase a reader types, and the reverse
    lookup silently misses - which is how "nominal dry film thickness" failed
    to find NDFT while "the nominal dry film thickness" would have found it.
    """
    words = [w for w in " ".join(expansion.split()).strip(" .,;:").split() if w]
    while words and words[0].lower() in SKIPPABLE:
        words.pop(0)
    return " ".join(words).lower()


def _add(found: dict[str, set[str]], acronym: str, expansion: str) -> None:
    acronym = acronym.strip()
    expansion = normalise_expansion(expansion)
    if not expansion or not looks_like_acronym(acronym):
        return
    if not initials_match(acronym, expansion):
        return
    found.setdefault(acronym.upper(), set()).add(expansion)


def _parentheticals(text: str):
    """`_PARENTHETICAL.finditer(text)`, the same matches, without the scan.

    Each bracketed acronym is found first, and `_PARENTHETICAL` is searched
    only in the stretch that could hold its words: at most seven runs of
    letters and hyphens, separated by whitespace, directly before it - never
    before the end of the previous match, because `finditer` does not overlap.
    A match cannot span a bracket (no word character is one), so the leftmost
    match ending at this bracket is exactly the one `finditer` would return.
    """
    floor = 0
    for hit in _BRACKETED.finditer(text):
        if hit.start() < floor:
            continue
        i = hit.start()
        while i > floor and text[i - 1].isspace():
            i -= 1
        for _ in range(_MAX_WORDS):
            j = i
            while j > floor and text[j - 1] in _WORD_CHARS:
                j -= 1
            if j == i:
                break
            i = j
            k = i
            while k > floor and text[k - 1].isspace():
                k -= 1
            if k == i:
                break
            i = k
        m = _PARENTHETICAL.search(text, i, hit.end())
        if m is not None and m.end() == hit.end():
            floor = m.end()
            yield m


def _harvest_text(found: dict[str, set[str]], text: str) -> None:
    for m in _parentheticals(text):
        _add(found, m.group(2), m.group(1))
    for m in _INVERSE.finditer(text):
        _add(found, m.group(1), m.group(2))
    for m in _GLOSSARY_ROW.finditer(text):
        _add(found, m.group(1), m.group(2))


def _signatures(document_id: str | None,
                allowed_document_ids: frozenset[str]) -> dict[str, tuple]:
    """document id -> fingerprint of its retrievable chunks, for the scope.

    COUNT + MAX/SUM(rowid) catch additions, deletions and a chunk being
    excluded or restored (the `retrievable` flag); `chunk_signature` catches a
    re-chunk that happens to reuse rowids (vectorcache.signature's lesson).
    A document with no retrievable chunk is absent, and contributes nothing.
    """
    conn = connect()
    if document_id:
        if document_id not in allowed_document_ids:
            return {}
        counts = _counts(conn, " AND document_id = ?", (document_id,))
        marks = rows_at_once(conn, "SELECT id, chunk_signature FROM documents WHERE id = ?", (document_id,))
    else:
        counts = _library_counts(conn)
        marks = rows_at_once(conn, "SELECT id, chunk_signature FROM documents")
    marks = dict(marks)
    return {d: (*counts[d], marks.get(d)) for d in allowed_document_ids if d in counts}


def _counts(conn, where: str = "", params: tuple = ()) -> dict[str, tuple]:
    return {d: (n, newest, total) for d, n, newest, total in rows_at_once(
        conn, "SELECT document_id, COUNT(*) AS n, MAX(rowid) AS newest, SUM(rowid) AS total FROM chunks WHERE retrievable = 1"
        f"{where} GROUP BY document_id", params)}


#: (database, the library's token) -> the counts of every paper: one library state at a time. A search asks several times, and each count
#: read a line for every passage of the library (25 Dec 2026).
_library: tuple[tuple, dict[str, tuple]] | None = None


def _library_counts(conn) -> dict[str, tuple]:
    """`_counts` of the whole library, read once for each state of it: a trigger gives a new random token at every passage added, removed,
    or left out of search (`db.VECTOR_GENERATION_SQL`). Read before the counts: a write in between costs one more reading, never a stale one."""
    global _library
    try:
        token = conn.execute("SELECT token FROM vector_generation WHERE document_id = ''").fetchone()
    except sqlite3.OperationalError:  # a database from before the tokens
        token = None
    key, held = (str(settings.db_path), token and token[0]), _library
    if held is not None and token is not None and held[0] == key:
        return held[1]
    counts = _counts(conn)
    _library = (key, counts)
    return counts


# ---------------------------------------------------------------- kept over a restart
#
# One line a paper in a file beside the database, so a start does not read 650,000 passages again (4 to 5 minutes, 25 Dec 2026). Only the
# running server writes it. A line counts only for the very signature it was read at, and the file only for this database and these rules
# of harvesting; anything else in it is passed over and read again from the text. It is derived: it may be lost at any time.

_file_lock = threading.Lock()
#: database -> lines in its file (None: there is no file this code may add to; UNWRITABLE: writing failed in this run)
_file_lines: dict[str, int | None] = {}
UNWRITABLE = -1
#: The file is written anew when this many of its lines are of no use any more.
STALE_LINES = 200


def _file() -> Path:
    return settings.data_dir / "acronym_maps" / "maps.jsonl"


def _rules_mark() -> str:
    """The rules that read a text, as one hash. Taken once, at import: a later look would read the source of an update not running yet."""
    rules = [inspect.getsource(f) for f in (looks_like_acronym, initials_match, normalise_expansion, _add, _parentheticals,
                                            _harvest_text, read_document_map)]
    rules += [p.pattern for p in (_ACRONYM, _PARENTHETICAL, _BRACKETED, _INVERSE, _GLOSSARY_ROW)]
    rules += [sorted(SKIPPABLE), sorted(_WORD_CHARS), _MAX_WORDS, MIN_ACRONYM_LENGTH, MAX_EXPANSION_WORDS]
    return hashlib.sha256(repr(rules).encode()).hexdigest()


def _about() -> dict:
    """What the file must have been written for to be believed: this database, and these rules."""
    return {"format": 1, "database": str(Path(settings.db_path).resolve()), "rules": _RULES}


def _line(document_id: str, signature: tuple, document_map: dict[str, frozenset[str]]) -> str:
    # the line break comes first: a line cut short by a power cut never swallows the next one
    return "\n" + json.dumps([document_id, signature, {a: sorted(e) for a, e in document_map.items()}])


def _load_saved() -> None:
    """Once per database and process: the maps an earlier run kept. A map already read in this run is never replaced."""
    database = str(settings.db_path)
    if database in _file_lines:
        return
    with _file_lock:
        if database in _file_lines:
            return
        saved, lines = {}, None
        try:
            with _file().open(encoding="utf-8") as file:
                if json.loads(file.readline()) == _about():
                    lines = 0
                    for text in file:
                        if not text.strip():
                            continue
                        lines += 1
                        with contextlib.suppress(ValueError, TypeError, AttributeError):  # a damaged line: that paper is read again
                            document_id, signature, found = json.loads(text)
                            saved[(database, document_id)] = (tuple(signature), {a: frozenset(e) for a, e in found.items()})
        except (OSError, ValueError):  # none yet, or damaged
            lines = None
        with _cache_lock:
            for key, value in saved.items():
                _doc_cache.setdefault(key, value)
        _file_lines[database] = lines


def _save(document_id: str | None = None) -> None:
    """In the server: add this paper's line, or (None, or a file that cannot be added to) write the whole file anew."""
    if not live_guard.is_server_process():
        return
    database = str(settings.db_path)
    with _file_lock:
        lines = _file_lines.get(database)
        if document_id is not None and lines == UNWRITABLE:
            return  # one try for each look at the whole library, not one a paper
        path = _file()
        try:
            if document_id is not None and lines is not None and path.is_file():
                with _cache_lock:
                    held = _doc_cache.get((database, document_id))
                if held is None:  # forgotten meanwhile (`_tidy`): the next look reads it again
                    return
                with path.open("a", encoding="utf-8") as out:
                    out.write(_line(document_id, *held))
                _file_lines[database] = lines + 1
                return
            with _cache_lock:
                kept = {d: v for (base, d), v in _doc_cache.items() if base == database}
            path.parent.mkdir(parents=True, exist_ok=True)
            new = path.with_suffix(".tmp")
            with new.open("w", encoding="utf-8") as out:
                out.write(json.dumps(_about()))
                out.writelines(_line(d, *v) for d, v in kept.items())
                out.flush()
                os.fsync(out.fileno())
            new.replace(path)
            _file_lines[database] = len(kept)
        except OSError as exc:  # the maps in memory answer; only the next start has to read again
            _file_lines[database] = UNWRITABLE
            logging.getLogger("uvicorn.error").warning("acronyms: the maps were not saved (%s)", type(exc).__name__)


def _tidy(database: str, present: set[str]) -> None:
    """After the whole library was looked at: forget the papers that are gone, in memory and in the file, and the file's old lines."""
    with _cache_lock:
        gone = [key for key in _doc_cache if key[0] == database and key[1] not in present]
        for key in gone:
            del _doc_cache[key]
        kept = sum(1 for key in _doc_cache if key[0] == database)
    lines = _file_lines.get(database)
    if gone or lines == UNWRITABLE or (lines is not None and lines - kept > STALE_LINES):
        _save()


def _cached_document_map(key: tuple) -> dict[str, frozenset[str]] | None:
    """`key`: (database, document, its present signature). A map read at another signature is no map of this document."""
    _load_saved()
    with _cache_lock:
        cached = _doc_cache.get(key[:2])
    return cached[1] if cached is not None and cached[0] == key[2] else None


def _document_map(document_id: str, signature: tuple) -> dict[str, frozenset[str]] | None:
    """The document's acronym map. None only inside `request_scope`, when it is
    not built yet (the caller reports that; it is never read as "no acronyms")."""
    key = (str(settings.db_path), document_id, signature)
    cached = _cached_document_map(key)
    if cached is not None:
        return cached
    skipped = _NO_BUILD.get()
    if skipped is not None:
        skipped.append(document_id)
        return None
    with _build_lock:
        # Another thread may have built it while this one waited.
        cached = _cached_document_map(key)
        if cached is not None:
            return cached
        return _build_document_map(document_id, key)


def read_document_map(document_id: str) -> dict[str, frozenset[str]]:
    """Acronym -> expansions of one document, from its text."""
    found: dict[str, set[str]] = {}
    for row in connect().execute(
            "SELECT text FROM chunks WHERE retrievable = 1 AND document_id = ?",
            (document_id,)):
        _harvest_text(found, row["text"])
    return {acronym: frozenset(exp) for acronym, exp in found.items()}


_RULES = _rules_mark()


def _build_document_map(document_id: str, key: tuple, *, apart: bool = False) -> dict[str, frozenset[str]]:
    """Read and remembered. `apart` (the warm-up of the whole corpus): read in the low-priority look-up process, so the server's pages do
    not wait beside it (286 s of the server's own time after a start, 24 Dec 2026)."""
    from . import helper_process

    frozen = helper_process.LOOKUP.run(read_document_map, document_id) if apart else read_document_map(document_id)
    # a paper written to while its text was read: this list answers now and is not kept, here or in the file
    if _signatures(document_id, frozenset({document_id})).get(document_id) == key[2]:
        with _cache_lock:
            _doc_cache[key[:2]] = (key[2], frozen)
        _save(document_id)
    return frozen


def _for_the_background(signatures: dict[str, tuple]) -> set[str]:
    """In the running server: the papers a question must not read itself, because there are too many of them. The background starts on
    them. Scripts, tests, and a server whose background work is off read everything themselves, as before."""
    if _NO_BUILD.get() is not None or not settings.startup_warmup or not live_guard.is_server_process():
        return set()
    base = str(settings.db_path)
    waits = {d for d, signature in signatures.items() if _cached_document_map((base, d, signature)) is None}
    if len(waits) <= READ_IN_A_QUESTION:
        return set()
    if warm_in_background():
        logging.getLogger("uvicorn.error").info("acronyms: %d paper(s) not read yet, a question went on without them", len(waits))
    return waits


def harvest(
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> dict[str, set[str]]:
    """Acronym -> expansions, built from the retrievable text the caller may read.

    Scoped because `lexical.assess` expands every question term through this
    map before asking whether it occurs: an unscoped map let a document the
    caller cannot read supply the expansion that decided their verdict, and
    the expansions themselves are phrases lifted from that document's text.

    Built per DOCUMENT and cached per document; the caller's map is the union
    of the documents in their scope (and, when `document_id` is given, of that
    one document only if it is in scope).
    """
    if not allowed_document_ids:
        return {}
    signatures = _signatures(document_id, allowed_document_ids)
    # The scope and every contributing document's fingerprint are the key.
    # Without the scope, one caller's map was served to the next.
    key = (str(settings.db_path), document_id, allowed_document_ids,
           tuple(sorted(signatures.items())))
    with _cache_lock:
        cached = _scope_cache.get(key)
        if cached is not None:
            _scope_cache.move_to_end(key)
            return cached

    global _left_out
    waits = _for_the_background(signatures)
    found: dict[str, set[str]] = {}
    complete = True
    for doc_id in sorted(signatures):
        doc_map = None if doc_id in waits else _document_map(doc_id, signatures[doc_id])
        if doc_map is None:
            complete = False      # not built yet; reported by request_scope
            continue
        for acronym, expansions in doc_map.items():
            found.setdefault(acronym, set()).update(expansions)

    if not complete:
        _left_out += 1
    else:
        # An incomplete merge is never cached as the scope's map.
        with _cache_lock:
            _scope_cache[key] = found
            _scope_cache.move_to_end(key)
            while len(_scope_cache) > max(1, settings.acronym_cache_scopes):
                _scope_cache.popitem(last=False)
    return found


# ------------------------------------------------------------- background warm

_warm_lock = threading.Lock()
_warm_thread: threading.Thread | None = None


def warm_all() -> int:
    """Build every missing document map for the whole corpus, under the build
    lock. Returns how many documents were built. Reads only."""
    from . import helper_process
    from .search import every_document_id

    allowed = every_document_id()
    if not allowed:
        return 0
    built = 0
    signatures = _signatures(None, allowed)
    for doc_id, signature in sorted(signatures.items()):
        key = (str(settings.db_path), doc_id, signature)
        if _cached_document_map(key) is not None:
            continue
        with _build_lock:
            if _cached_document_map(key) is None:
                try:
                    _build_document_map(doc_id, key, apart=True)
                except helper_process.ServerStopping:
                    return built
                except helper_process.HelperStopped as exc:  # one document never keeps the others from being read
                    logging.getLogger("uvicorn.error").warning("acronyms: a document's text was not read (%s)", type(exc).__name__)
                    continue
                built += 1
        time.sleep(0.001)  # a question waiting for the lock gets its turn; without this the loop takes it again at once
    _tidy(str(settings.db_path), set(signatures))
    return built


def warm_in_background() -> bool:
    """Start `warm_all` in a daemon thread unless one is already running.
    Returns True when a thread was started. Called after a document finishes
    indexing (its map changed) and when a request found maps not built."""
    global _warm_thread
    if not settings.startup_warmup:      # off in the test suite, as the startup warm-up is
        return False
    with _warm_lock:
        if _warm_thread is not None and _warm_thread.is_alive():
            return False

        def run() -> None:
            from . import db
            log = logging.getLogger("uvicorn.error")
            started = time.monotonic()
            log.info("acronym warm-up started")
            try:
                built = warm_all()
                log.info("acronym warm-up finished in %.1fs, %d document map(s) built",
                         time.monotonic() - started, built)
            except Exception:  # logged; the next trigger retries
                log.exception("acronym warm-up failed after %.1fs", time.monotonic() - started)
            finally:
                db.close_thread_connection()

        _warm_thread = threading.Thread(target=run, name="acronym-warm", daemon=True)
        _warm_thread.start()
        return True


def reverse_map(
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> dict[str, set[str]]:
    """Expansion -> acronyms, so a question can be asked either way round."""
    out: dict[str, set[str]] = {}
    for acronym, expansions in harvest(
            document_id, allowed_document_ids=allowed_document_ids).items():
        for expansion in expansions:
            out.setdefault(expansion, set()).add(acronym)
    return out


#: A SMALL built-in list of common engineering abbreviations, used ONLY to
#: widen what a typed abbreviation may match. It is never evidence: nothing here
#: is quoted to the reader, and an expansion that appears in no passage in scope
#: matches nothing, so a question about an abbreviation the library never uses
#: still refuses. The library's own definitions (`harvest`) are always
#: consulted too and add to this list; they never get replaced by it.
#: Kept to abbreviations with ONE meaning in this domain: PT, MT, UT, RT and
#: CP are deliberately absent because each means several things.
BUILTIN: dict[str, tuple[str, ...]] = {
    "PWHT": ("post weld heat treatment",),
    "PMI": ("positive material identification",),
    "NDE": ("non-destructive examination",),
    "NDT": ("non-destructive testing",),
    "HAZ": ("heat affected zone",),
    "WPS": ("welding procedure specification",),
    "PQR": ("procedure qualification record",),
    "MPI": ("magnetic particle inspection",),
    "LPI": ("liquid penetrant inspection",),
    "ITP": ("inspection and test plan",),
    "FAT": ("factory acceptance test",),
    "SAT": ("site acceptance test",),
    "HIC": ("hydrogen induced cracking",),
    "SSC": ("sulfide stress cracking", "sulphide stress cracking"),
    "CUI": ("corrosion under insulation",),
    "MAWP": ("maximum allowable working pressure",),
    "DFT": ("dry film thickness",),
    "NDFT": ("nominal dry film thickness",),
}


def _spellings(expansion: str) -> list[str]:
    """An expansion as written, and with its hyphens as spaces: a standard
    prints "post-weld" where another prints "post weld"."""
    flat = " ".join(expansion.replace("-", " ").split())
    return [expansion] if flat == expansion else [expansion, flat]


def _known_for(acronym: str, document_id, allowed_document_ids,
               is_typed_as_abbreviation: bool) -> list[str]:
    found = set(harvest(
        document_id, allowed_document_ids=allowed_document_ids).get(acronym, ()))
    if is_typed_as_abbreviation:
        found.update(BUILTIN.get(acronym, ()))
    return sorted(found)


def expansion_phrases(
    question: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> list[str]:
    """Words in the question that name a spelled-out form of an abbreviation
    the library defines or the built-in list knows, as the ABBREVIATIONS they
    stand for (additive match terms for the keyword side only)."""
    flat = " ".join(question.lower().replace("-", " ").split())
    out: list[str] = []
    reverse = reverse_map(document_id, allowed_document_ids=allowed_document_ids)
    pairs = [(e, {a}) for a, exps in BUILTIN.items() for e in exps]
    pairs += list(reverse.items())
    for phrase, acronyms_ in pairs:
        if " " not in phrase.replace("-", " "):
            continue
        key = " ".join(phrase.replace("-", " ").split())
        if key not in flat:  # cheap first: a regex is built only for the few phrases the question holds (M5: thousands per search)
            continue
        if re.search(r"(?<![a-z])" + re.escape(key) + r"(?![a-z])", flat):
            out.extend(a for a in sorted(acronyms_) if a not in out)
    return out


def rewrites(
    question: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> list[str]:
    """The question worded the other way round, for the reranker to score as
    well: each abbreviation typed in it spelled out, and, separately, each
    spelled-out phrase abbreviated. Empty when nothing applies. The caller
    keeps the HIGHER score of the wordings (as it does for glossary.rewrite),
    so a passage that fits neither stays low and an absent answer stays absent.
    """
    out: list[str] = []
    spelled = question
    for word in dict.fromkeys(re.findall(r"[A-Za-z][A-Za-z0-9/\-]*", question)):
        if not (word.isupper() and looks_like_acronym(word)):
            continue
        full = [e for e in equivalents(
            word, document_id, allowed_document_ids=allowed_document_ids)
            if " " in e]
        if full:
            spelled = re.sub(r"(?<![\w-])" + re.escape(word) + r"(?![\w-])",
                             full[0], spelled)
    if spelled != question:
        out.append(spelled)
    short = question
    for acronym in expansion_phrases(
            question, document_id, allowed_document_ids=allowed_document_ids):
        for expansion in _known_for(acronym, document_id, allowed_document_ids, True):
            pattern = re.compile(
                re.escape(expansion).replace(r"\ ", r"[\s-]+")
                .replace(r"\-", r"[\s-]"), re.IGNORECASE)
            short, n = pattern.subn(acronym, short)
            if n:
                break
    if short != question:
        out.append(short)
    return out


def retrieval_tails(expansion: str) -> list[str]:
    """The last two words of a 3+ word expansion ("heat treatment" of "post
    weld heat treatment"): how a clause that says only "heat treatment" is
    found for a question typed as the abbreviation. CANDIDATE GENERATION
    ONLY - the lexical gate never counts a tail as covering the term."""
    words = expansion.replace("-", " ").split()
    return [" ".join(words[-2:])] if len(words) >= 3 else []


def equivalents(
    term: str,
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> list[str]:
    """Other ways this corpus writes the same thing, `term` excluded.

    Bidirectional: an acronym returns its expansions, an expansion returns its
    acronyms. Returns an empty list when the corpus never defines it, which is
    the case that must still refuse.
    """
    # Normalised the same way on lookup as on store, or a reader typing the
    # phrase with its article would match and one typing it without would not.
    term_norm = normalise_expansion(term)
    out: list[str] = []

    def keep(form: str) -> None:
        for spelled in _spellings(form):
            if spelled != term_norm and spelled not in out:
                out.append(spelled)

    for expansion in _known_for(
            term.upper(), document_id, allowed_document_ids, term.isupper()):
        keep(expansion)

    reverse = reverse_map(document_id, allowed_document_ids=allowed_document_ids)
    flat_norm = " ".join(term_norm.replace("-", " ").split())
    for expansion, acronyms_ in reverse.items():
        if " ".join(expansion.replace("-", " ").split()) == flat_norm:
            for acronym in sorted(acronyms_):
                if acronym.lower() != term_norm and acronym not in out:
                    out.append(acronym)
    for acronym, expansions in BUILTIN.items():
        if any(" ".join(e.replace("-", " ").split()) == flat_norm for e in expansions):
            if acronym not in out:
                out.append(acronym)

    return out


def known_expansions(
    document_id: str | None = None,
    *,
    allowed_document_ids: frozenset[str],
) -> list[str]:
    """Multi-word expansions this corpus defines, longest first.

    Needed because a question is tokenised into single words, so the PHRASE
    "nominal dry film thickness" was never looked up at all and its acronym
    was never found. Longest first so "post weld heat treatment" is matched
    before any shorter phrase inside it.
    """
    phrases = {
        spelled
        for expansions in harvest(
            document_id, allowed_document_ids=allowed_document_ids).values()
        for expansion in expansions
        for spelled in _spellings(expansion)
        if " " in spelled
    }
    return sorted(phrases, key=len, reverse=True)


# TEST HOOK (#661): called by the tests to start from a clean state; the app does not call it.
def reset_cache() -> None:
    """For tests. A re-chunk no longer needs it: the signatures change."""
    with _cache_lock:
        _doc_cache.clear()
        _scope_cache.clear()
        _file_lines.clear()
