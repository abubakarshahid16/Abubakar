"""COMPANY'S ANSWERS TO THE BIDDERS, for the look-through of a query (score of 23 Dec 2026: a CFC was decided the wrong way because two
answers in the contract's record of clarifications were never handed over: among all documents they stood outside the hits a search
gives, and the look-through did not know that they exist).

Read by code from the held contract documents the person may read: the pages that are a record of clarifications
(`technical_query_entries.is_record`: by their answer labels, whatever the file is called), then the entries on the query's subject,
each request of the query looked for on its own: by its distinctive words (rare words count more), then by the reranker when it is
there. Entries that stand together on a page support each other. The same entry held in two files is given once. The caller keeps each
one as a source (whole, with COMPANY's answer). Local reading only; nothing is stored or logged here.
"""

from __future__ import annotations

import math
import re
from collections import Counter

#: Entries given for one request of the query, and for the whole query.
PER_REQUEST, MOST = 8, 14
#: Entries the words choose for the reranker, for one request.
SHORTLIST = 40
#: The entry's text the reranker reads and the start by which the same entry in two files is known.
READ_CHARS, SAME_CHARS = 2000, 160
#: The most requests of one query looked for on their own.
MOST_REQUESTS = 8
_K1, _B = 1.2, 0.6

HEAD = (
    "COMPANY'S ANSWERS TO THE BIDDERS NEAREST THIS SUBJECT (chosen by code from the contract's record of clarifications): {refs}. Read each "
    "one to its answer. An answer on the same item or the same question is COMPANY's decision for this contract: name it in the sources "
    "of that point, and say so when it changes what a clause alone would say. Leave out those about something else. They are not all the "
    "answers: search the record again in other words when a point is still open."
)


def _words(text: str) -> list[str]:
    from .technical_query_match import MIN_TERM_LEN, STOP, WORD, stem

    return [stem(w) for w in WORD.findall(text or "")
            if w.casefold() not in STOP and (len(w) >= MIN_TERM_LEN or any(c.isdigit() for c in w))]  # fmt: skip


def entries(conn, contracts: list[str]) -> list[dict]:
    """The passages standing on a page of a record of clarifications, in the documents' own order; the same one held twice, once."""
    from .technical_query_entries import is_record

    if not contracts:
        return []
    marks = ",".join("?" for _ in contracts)
    titles = {r[0]: " ".join(str(x or "") for x in r[1:]) for r in conn.execute(
        f"SELECT d.id, d.filename, c.title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})",
        contracts)}  # fmt: skip
    records = {(r[0], r[1]) for r in conn.execute(f"SELECT document_id, page_no, text FROM pages WHERE document_id IN ({marks})", contracts)
               if is_record(titles.get(r[0]), r[2] or "")}  # fmt: skip
    if not records:
        return []
    out, known = [], set()
    for r in conn.execute(
        f"SELECT document_id, page_start, page_end, text FROM chunks WHERE retrievable=1 AND document_id IN ({marks}) ORDER BY document_id, ordinal",
        contracts,
    ):
        text = str(r[3] or "").strip()
        same = re.sub(r"\W+", "", text).casefold()[:SAME_CHARS]
        if (r[0], r[1]) in records and same and same not in known:
            known.add(same)
            out.append({"document_id": r[0], "page_start": r[1], "page_end": r[2], "text": text})
    return out


def _by_words(asked: list[str], held: list[Counter]) -> list[tuple[int, float]]:
    """(entry, score), best first: the asked words an entry holds, a rare one counting more, a long entry gaining nothing by its length."""
    mean = sum(sum(h.values()) for h in held) / max(1, len(held)) or 1.0
    weight = {}
    for term in set(asked):
        n = sum(1 for h in held if term in h)
        if n:
            weight[term] = math.log(1 + (len(held) - n + 0.5) / (n + 0.5))
    scored = []
    for at, h in enumerate(held):
        size = _K1 * (1 - _B + _B * sum(h.values()) / mean)
        score = sum(w * h[t] * (_K1 + 1) / (h[t] + size) for t, w in weight.items() if h[t])
        if score > 0:
            scored.append((at, score))
    return sorted(scored, key=lambda s: (-s[1], s[0]))


def _best(request: str, found: list[dict], held: list[Counter]) -> list[int]:
    """The entries nearest one request, best first (`PER_REQUEST` at most)."""
    from . import reranker

    short = [at for at, _s in _by_words(_words(request), held)[:SHORTLIST]]
    place = {at: 1 / (10 + n) for n, at in enumerate(short)}
    read = reranker.rerank(request, [(str(at), found[at]["text"][:READ_CHARS]) for at in short])
    for n, (at, _s) in enumerate(sorted(read, key=lambda r: -r[1])):
        place[int(at)] += 1 / (10 + n)
    page = {at: (found[at]["document_id"], found[at]["page_start"]) for at in short}
    beside = {at: max((place[o] for o in short if o != at and page[o] == page[at]), default=0.0) for at in short}
    return sorted(short, key=lambda at: (-(place[at] + beside[at] / 4), at))[:PER_REQUEST]


def nearest(conn, contracts: list[str], subject: str, requests: list[str]) -> list[dict]:
    """At most `MOST` entries for the query: the best of each request in turn, each entry once. `subject`: the query's title or its lead
    line, read with every request (an item seldom says its subject)."""
    found = entries(conn, contracts)
    if not found:
        return []
    held = [Counter(_words(e["text"])) for e in found]
    asked = [" ".join(f"{subject} {r}".split()) for r in requests[:MOST_REQUESTS] if r.strip()] or [subject]
    ranked = [_best(a, found, held) for a in asked]
    order = dict.fromkeys(r[n] for n in range(PER_REQUEST) for r in ranked if n < len(r))
    return [found[at] for at in list(order)[:MOST]]
