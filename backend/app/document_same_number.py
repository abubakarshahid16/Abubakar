"""WHY SEVERAL PAPERS CARRY ONE NUMBER (owner, 24 Dec 2026): a person should see only the numbers that need a choice.

`relation` says what the papers of one number are to each other:
  same_text  the same words in every file (a paper loaded twice, an e-mail's copy)
  word_pdf   a Word file and the PDF made from it (nearly every word of the Word file stands in the PDF, and every value of it, after the
             same word)
  near_text  the same paper but for a few words, the rest in the same order; never a word with a digit, nor one that turns a requirement
             round ("not", "shall"); the words are named
  attachment one paper and the attachments its file names say belong to it
  editions   papers with different printed issue dates: told apart (which one governs is the edition rule's business, never this list's)
  revisions  papers with different revisions that nobody has linked: a person says which one replaces which
  look       anything else: a person has to look, and `why` says at what
Papers that print different revisions, or different dates, are never folded as copies, and neither is a scan with next to no words.
Copies are folded first, so two editions that were each loaded twice are still two editions. Nothing is stored, linked or marked as
replaced here. Pure, except `words`, which reads the pages' text of the papers asked for.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from .word_fold import fold_compat

#: The relations a person must act on.
OPEN = ("revisions", "look")
WORDS = {
    "same_text": "Same text in each file",
    "word_pdf": "Word and PDF of the same paper",
    "near_text": "Same paper, only a few words differ",
    "attachment": "The paper and its attachments",
    "editions": "Different editions of the same paper",
    "revisions": "Different revisions, not linked yet",
    "look": "Needs a look",
}
#: Said of a number whose papers are linked, one of them current: nobody has to act.
LINKED = "Different revisions, linked: one is marked as current"
#: Checked on the live library's queries, 24 Dec 2026: a Word file and its own PDF share 95% or more of the Word file's words; a pair
#: under that had words changed or a reply added.
_IN_PDF = 0.95
_NEAR_SIZE = 0.65
_NEAR_TEXT = 0.99
#: Two editions of one paper share at least this much of the shorter one's words; less is another paper under the same number.
_SAME_PAPER = 0.3
#: The id a digital signature prints on the page: never a word of the paper.
_SIGNATURE_ID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
_NOT_PLAIN = re.compile(r"[^\x00-\x7f]+")
_ATTACHMENT = re.compile(r"(?<![a-z])attachments?(?![a-z])", re.I)

#: A word that turns a requirement round or changes its strength: two papers that differ by one are not the same paper.
_WEIGHTY = frozenset(["no", "not", "nor", "non", "never", "none", "neither", "without", "except", "unless", "only", "excluding", "including", "shall", "should", "may", "must", "will", "can", "cannot", "minimum", "maximum", "min", "max", "above", "below"])
#: Fewer words a page than this (a scan with a date line) say nothing about what the pages hold.
_MIN_PER_PAGE = 15

_CACHE: dict[str, tuple[str | None, dict]] = {}


def paper(tokens, pages: int = 1) -> dict:
    """What `relation` compares, from a paper's words in order and its number of pages."""
    tokens = tuple(tokens)
    values = Counter((tokens[i - 1] if i else "", w) for i, w in enumerate(tokens) if re.search(r"\d", w))
    enough = len(tokens) >= _MIN_PER_PAGE * max(1, pages)
    return {"tokens": tokens, "words": Counter(tokens), "values": values, "enough": enough,
            "print": hashlib.sha256(" ".join(tokens).encode()).hexdigest() if tokens else ""}  # fmt: skip


def words(conn, document_id: str, stamp: str | None) -> dict:
    """`paper` of a stored document; its pages are read once per reading of it."""
    held = _CACHE.get(document_id)
    if held is None or held[0] != stamp:
        found: list[str] = []
        n_pages = 0
        for r in conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)):
            n_pages += 1
            # one way of writing for "½" and "1/2", a bold and a plain digit
            text = _NOT_PLAIN.sub(lambda m: fold_compat(m.group()), _SIGNATURE_ID.sub(" ", r[0] or "")).casefold()
            found += re.findall(r"[^\W_]+", text)
        held = (stamp, paper(found, n_pages))
        _CACHE[document_id] = held
    return held[1]


def _same_issue(a: dict, b: dict) -> bool:
    """Neither the revision nor the date the two print says they are different issues."""
    return all(not (a[f] and b[f]) or str(a[f]).strip().casefold() == str(b[f]).strip().casefold() for f in ("revision", "date"))


def _word_pdf(a: dict, b: dict) -> bool:
    kinds = {a["ext"], b["ext"]}
    if not (kinds & {"doc", "docx"} and "pdf" in kinds):
        return False
    word, pdf = (a, b) if a["ext"] != "pdf" else (b, a)
    n_word, n_pdf = sum(word["words"].values()), sum(pdf["words"].values())
    both = sum((word["words"] & pdf["words"]).values())
    missing = word["words"] - pdf["words"]
    if any(w in _WEIGHTY for w in missing) or any(pair not in pdf["values"] for pair in word["values"]):
        return False
    return bool(n_word) and both / n_word >= _IN_PDF and both / max(n_word, n_pdf) >= _NEAR_SIZE


def _few_words(a: dict, b: dict) -> list[str] | None:
    """The words by which two papers differ, when they are few, none holds a digit or turns a requirement round, and all the other words
    stand in the same order; else None."""
    both = sum((a["words"] & b["words"]).values())
    if not both or both / max(sum(a["words"].values()), sum(b["words"].values())) < _NEAR_TEXT:
        return None
    differ = sorted((a["words"] - b["words"]) | (b["words"] - a["words"]))
    if any(re.search(r"\d", w) or w in _WEIGHTY for w in differ):
        return None
    out = set(differ)
    return differ if [w for w in a["tokens"] if w not in out] == [w for w in b["tokens"] if w not in out] else None


def relation(papers: list[dict]) -> tuple[str, str]:
    """(relation, why) of papers (`paper`, with "ext", "revision", "date" and "name") that carry one number."""
    main = [p for p in papers if not _ATTACHMENT.search(p.get("name") or "")]
    attached = bool(main) and len(main) < len(papers)
    papers = main or papers
    differ: set[str] = set()
    kept: list[dict] = []
    seen: set[str] = set()
    for p in papers:
        for k in kept:
            if not (p["enough"] and k["enough"] and _same_issue(p, k)):
                continue
            if p["print"] and p["print"] == k["print"]:
                seen.add("same_text")
                break
            if _word_pdf(p, k):
                seen.add("word_pdf")
                break
            if (few := _few_words(p, k)) is not None:
                seen.add("near_text")
                differ |= set(few)
                break
        else:
            kept.append(p)
    if len(kept) == 1:
        how = next((h for h in ("near_text", "word_pdf", "same_text") if h in seen), "attachment" if attached else "same_text")
        words = WORDS[how] + (f": {', '.join(sorted(differ)[:6])}" if how == "near_text" and differ else "")
        return how, words + (", with attachments" if attached and how != "attachment" else "")

    def apart(field: str) -> bool:
        values = [str(p[field] or "").strip().casefold() for p in kept]
        return all(values) and len(set(values)) == len(values)

    if apart("revision"):
        return "revisions", WORDS["revisions"]
    def alike(a: dict, b: dict) -> bool:
        return not (a["enough"] and b["enough"]) or sum((a["words"] & b["words"]).values()) >= _SAME_PAPER * min(len(a["tokens"]), len(b["tokens"]))

    if apart("date") and all(alike(a, b) for i, a in enumerate(kept) for b in kept[i + 1 :]):
        return "editions", f"{WORDS['editions']}: {', '.join(sorted(str(p['date']) for p in kept))}"
    if any(not p["enough"] for p in kept):
        return "look", "One of the files has too little text to compare"
    return "look", "Same number, but the text is different and no revision or date tells them apart"
