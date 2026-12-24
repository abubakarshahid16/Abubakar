"""WHY SEVERAL PAPERS CARRY ONE NUMBER (owner, 24 Dec 2026): a person should see only the numbers that need a choice.

`relation` says what the papers of one number are to each other:
  same_text  the same words in every file (a paper loaded twice, an e-mail's copy)
  word_pdf   a Word file and the PDF made from it (nearly every word of the Word file stands in the PDF)
  near_text  the same paper but for a few words, none of them with a digit (the words are named)
  attachment one paper and the attachments its file names say belong to it
  editions   papers with different printed issue dates: told apart (which one governs is the edition rule's business, never this list's)
  revisions  papers with different revisions that nobody has linked: a person says which one replaces which
  look       anything else: a person has to look, and `why` says at what
Copies are folded first, so two editions that were each loaded twice are still two editions. Nothing is stored, linked or marked as
replaced here. Pure, except `words`, which reads the pages' text of the papers asked for.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter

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
#: Checked on the live library's queries, 24 Dec 2026: a Word file and its own PDF share 95% or more of the Word file's words; a pair
#: under that had words changed or a reply added.
_IN_PDF = 0.95
_NEAR_SIZE = 0.65
_NEAR_TEXT = 0.99
#: The id a digital signature prints on the page: never a word of the paper.
_SIGNATURE_ID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
_ATTACHMENT = re.compile(r"(?<![a-z])attachments?(?![a-z])", re.I)

_CACHE: dict[str, tuple[str | None, Counter, str]] = {}


def words(conn, document_id: str, stamp: str | None) -> tuple[Counter, str]:
    """(the paper's words with their counts, a fingerprint of them in order), read once per reading of the paper."""
    held = _CACHE.get(document_id)
    if held is None or held[0] != stamp:
        found: list[str] = []
        for r in conn.execute("SELECT text FROM pages WHERE document_id = ? ORDER BY page_no", (document_id,)):
            # one way of writing for "½" and "1/2", a bold and a plain digit
            text = unicodedata.normalize("NFKC", _SIGNATURE_ID.sub(" ", r[0] or "")).casefold()
            found += re.findall(r"[^\W_]+", text)
        held = (stamp, Counter(found), hashlib.sha256(" ".join(found).encode()).hexdigest() if found else "")
        _CACHE[document_id] = held
    return held[1], held[2]


def _word_pdf(a: dict, b: dict) -> bool:
    kinds = {a["ext"], b["ext"]}
    if not (kinds & {"doc", "docx"} and "pdf" in kinds):
        return False
    word, pdf = (a, b) if a["ext"] != "pdf" else (b, a)
    n_word, n_pdf = sum(word["words"].values()), sum(pdf["words"].values())
    both = sum((word["words"] & pdf["words"]).values())
    return bool(n_word) and both / n_word >= _IN_PDF and both / max(n_word, n_pdf) >= _NEAR_SIZE


def _few_words(a: dict, b: dict) -> list[str] | None:
    """The words by which two papers differ, when they are few and none holds a digit (a value may have changed); else None."""
    both = sum((a["words"] & b["words"]).values())
    if not both or both / max(sum(a["words"].values()), sum(b["words"].values())) < _NEAR_TEXT:
        return None
    differ = sorted((a["words"] - b["words"]) | (b["words"] - a["words"]))
    return differ if not any(re.search(r"\d", w) for w in differ) else None


def relation(papers: list[dict]) -> tuple[str, str]:
    """(relation, why) of papers {"ext", "words", "print", "revision", "date", "name"} that carry one number."""
    main = [p for p in papers if not _ATTACHMENT.search(p.get("name") or "")]
    attached = bool(main) and len(main) < len(papers)
    papers = main or papers
    differ: set[str] = set()
    kept: list[dict] = []
    seen: set[str] = set()
    for p in papers:
        for k in kept:
            if p["print"] and p["print"] == k["print"]:
                seen.add("same_text")
                break
            if _word_pdf(p, k):
                seen.add("word_pdf")
                break
            if (few := _few_words(p, k)) is not None and p["date"] == k["date"]:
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
    if apart("date"):
        return "editions", f"{WORDS['editions']}: {', '.join(sorted(str(p['date']) for p in kept))}"
    if any(not p["print"] for p in kept):
        return "look", "One of the files has no text that can be read"
    return "look", "Same number, but the text is different and no revision or date tells them apart"
