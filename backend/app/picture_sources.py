"""A stored picture reading (`document_parts`, found through `part_search`) as numbered, citable SOURCES, for every module that answers
people: chat (`chat_tools`), the agentic loop behind technical-query replies and multi-document chat (`agentic_rag`), the technical
query's attachment material and the comparison of documents.

One home, so every module says the same thing: a reading is handed over WHOLE (cut at line ends into pieces, never at a character
count that loses a drawing's title block), each piece opens with the store's own label and says "AI reading of the picture, to be
checked", and carries `ai_reading` (evidence class "AI reading": it never states a requirement and is never a verdict). A quote from a
piece is checked against that piece's OWN text by the claim check, never against the page's text layer. Pure functions; reads nothing.
"""

from __future__ import annotations

#: The most characters of one reading a numbered source holds (a long reading is cut at a line and is several sources).
READING_PIECE = 1400
#: What a person reads beside a reading used as a source (the part store's own words for a code reading otherwise).
AI_READING_WORDS = "AI reading of the picture, to be checked"


def pieces(text: str, size: int = READING_PIECE) -> list[str]:
    """A reading cut at line ends into pieces of at most `size` characters (a longer line is cut hard)."""
    out: list[str] = []
    current = ""
    for line in str(text or "").splitlines() or [""]:
        while len(line) > size:
            if current:
                out.append(current)
                current = ""
            out.append(line[:size])
            line = line[size:]
        if current and len(current) + len(line) + 1 > size:
            out.append(current)
            current = ""
        current = f"{current}\n{line}" if current else line
    if current.strip():
        out.append(current)
    return [p for p in out if p.strip()]


def sources(hit: dict, words: list[str] | None = None, *, filename: str = "") -> list[dict]:
    """One stored reading (`part_search.as_hit(..., full=True)`) as numbered SOURCES, a piece each, scored by the question's words
    when given. An AI's reading carries `ai_reading` and says what it is in its section; a reading code made from the file itself (an
    equation, a note) says so instead."""
    from . import part_search

    ai = hit.get("origin") == part_search.AI_INTERPRETATION
    page = hit.get("page_no")
    out = []
    for i, piece in enumerate(pieces(hit["text"])):
        low = piece.lower()
        score = sum(1.0 for w in (words or []) if w in low)
        out.append({
            "chunk_id": f"reading:{hit['document_id']}:{hit['kind']}-{hit['part_no']}:{i}", "document_id": hit["document_id"],
            "filename": filename, "page_start": page, "page_end": page,
            "section": AI_READING_WORDS if ai else "read from the file by code",
            # each piece opens with the store's own label (a sheet read in part says how many parts were not read)
            "text": f"{hit['label']}\n{piece}", "score": score,
            "ai_reading": ai, "reading_origin": hit.get("origin"), "reading_label": hit["label"],
        })  # fmt: skip
    return out
