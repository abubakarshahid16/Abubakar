"""Questions about the corpus itself, and counts that pretend to be about it.

THE DEFECT. Document Q&A was asked how many standards there are, and answered
"there are 12 distinct standards" - from three retrieved passages, while the
library held 272. Two things were wrong, and this module is the fix for both:

1. THE QUESTION WENT TO THE WRONG PLACE. "How many standards do you have" is
   not a question about what any document SAYS. It is a question about the
   library, and the library is a table: a scoped COUNT answers it exactly.
   Retrieval can only ever return the closest few passages, so any count
   derived from it is a count of those passages - and the model, shown three
   passages, reported what it saw as though it had seen everything.

2. THE ANSWER STATED A COUNT AS A FACT ABOUT THE CORPUS. CLAUDE.md rule 4:
   every count states its boundary. A generated answer sees only the passages
   it was given, so any count of DOCUMENTS it produces is a count of those
   passages and must say so, in those words. That is enforced here on the
   model's OUTPUT, not requested in its prompt: the local model can ignore a
   prompt, and "enforced in code" is what the rule says.

WHY DOCUMENT KINDS AND NOT EVERY NUMBER. "The vessel has 4 nozzles [S1]" is a
count of things IN a cited passage, and the citation is its boundary - the
reader can open [S1] and count. "There are 12 standards" ranges over the
LIBRARY, which no passage contains and no citation can bound. So the guard
applies to counts of documents and their kinds - standards, specifications,
documents, files, datasheets, submittals, drawings, procedures, reports,
manuals, codes - and not to counts of things a single passage describes.

Classification is CONSERVATIVE, the rule intent.py already follows: a
question this module is unsure about is left to retrieval, which is where it
was before. A false positive would answer "which standards cover coating?"
with a library total and never search - the worse failure.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from . import document_copies, merged_state
from .db import connect

# ---------------------------------------------------------------- vocabulary

#: The noun a reader uses -> the document_role it means (None = every role).
#: Singular and plural, because "how many standard are there" still means it.
_NOUN_ROLE: dict[str, str | None] = {
    "standard": "COMPANY_STANDARD", "standards": "COMPANY_STANDARD",
    "specification": "COMPANY_STANDARD", "specifications": "COMPANY_STANDARD",
    "spec": "COMPANY_STANDARD", "specs": "COMPANY_STANDARD",
    "submittal": "CONTRACTOR_SUBMITTAL", "submittals": "CONTRACTOR_SUBMITTAL",
    "datasheet": "CONTRACTOR_SUBMITTAL", "datasheets": "CONTRACTOR_SUBMITTAL",
    "document": None, "documents": None, "file": None, "files": None,
    "pdf": None, "pdfs": None,
    # the contract package's parts (Form of Agreement, Schedules): their recorded role (planner 19 Nov 02:00: "how many contracts"
    # was answered from general knowledge)
    "contract": "CONTRACT_DOCUMENT", "contracts": "CONTRACT_DOCUMENT",
    # a paper KIND with no role of its own: counted from the app's recorded kinds (`document_kinds`), with its boundary
    "procedure": "KIND:procedure", "procedures": "KIND:procedure",
    "drawing": "KIND:drawing", "drawings": "KIND:drawing",
    "calculation": "KIND:calculation", "calculations": "KIND:calculation",
    "transmittal": "KIND:transmittal", "transmittals": "KIND:transmittal",
}
#: The prefix of a paper KIND counted from `document_kinds` (`_NOUN_ROLE`), not a `document_role`.
KIND_PREFIX = "KIND:"

#: How each role is named in an answer, singular and plural.
ROLE_LABEL: dict[str | None, tuple[str, str]] = {
    "COMPANY_STANDARD": ("company standard", "company standards"),
    "CONTRACTOR_SUBMITTAL": ("contractor submittal", "contractor submittals"),
    "CONTRACT_DOCUMENT": ("contract document", "contract documents"),
    "SUPPORTING_DOCUMENT": ("supporting document", "supporting documents"),
    "CRS_TEMPLATE": ("CRS template", "CRS templates"),
    None: ("document", "documents"),
}

#: Where the full list lives, for "list all" - a chat answer is the wrong
#: place to print 272 filenames, and a partial list would imply completeness.
_WHERE_LISTED: dict[str | None, str] = {
    "COMPANY_STANDARD": "the Standards Library page",
    None: "the Documents page",
}

#: A document is LOADED once it can answer questions. Anything else in scope
#: is still being processed, or failed, and is reported separately rather than
#: silently counted as loaded.
_LOADED = ("ready", "partially_searchable")
# WP008: a merged PDF split into its documents, or being split, is left out of every count below
# (`merged_state.kept_apart_sql`): its parts carry the content. Counting it too would report it "not yet loaded"
# forever and count one paper twice.

_NOUN = r"(?:" + "|".join(sorted(_NOUN_ROLE, key=len, reverse=True)) + r")"
#: Words that can sit between the verb and the noun without changing what is
#: being counted: "how many COMPANY standards", "list all THE documents".
_MODIFIERS = (r"(?:(?:company|contractor|distinct|different|unique|total|"
              r"separate|individual|the|your|all|every|of)\s+)*")

#: The phrasings of a question about the library. Each captures the noun.
_CORPUS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("count", re.compile(r"\bhow\s+many\s+" + _MODIFIERS + r"(" + _NOUN + r")\b")),
    ("count", re.compile(r"\b(?:total\s+)?number\s+of\s+" + _MODIFIERS
                         + r"(" + _NOUN + r")\b")),
    ("count", re.compile(r"\bcount\s+(?:of\s+)?" + _MODIFIERS + r"(" + _NOUN + r")\b")),
    ("list", re.compile(r"\b(?:list|show|name|enumerate)\s+(?:me\s+)?" + _MODIFIERS
                        + r"(" + _NOUN + r")\b")),
    ("list", re.compile(r"\b(?:which|what)\s+" + _MODIFIERS + r"(" + _NOUN
                        + r")\s+(?:do\s+you\s+have|have\s+you\s+got|are\s+"
                        r"(?:there|loaded|uploaded|available|stored|indexed|"
                        r"in\s+the\s+(?:library|system))|exist)\b")),
)

#: "what is loaded", "what's in the library" - no noun, so every role.
_WHAT_IS_LOADED = re.compile(
    r"\bwhat(?:'s|\s+is|\s+has\s+been)\s+(?:been\s+)?"
    r"(?:loaded|uploaded|available|indexed|in\s+the\s+(?:library|system))\b")

#: Words that ask about the collection without narrowing it. Anything a
#: question carries BEYOND these is content - "which standards cover
#: HYDROTESTING" - and makes it a question for retrieval as well.
# A word list reads as prose; ninety quoted literals would not. SIM905 is a
# style preference, and this is its only occurrence in the module.
_NEUTRAL = frozenset("""
    a an the all any every each of in on to for is are was were be been has
    have had do does did you your we our i my me us it its there here this
    that these those how many much what which whats list show name enumerate
    number count total tell give see read access can could would will please
    now currently today loaded uploaded available stored indexed ingested held
    library system corpus collection database repository machine altogether
    overall exist exists existing got company contractor distinct different
    unique separate individual readable accessible and plus also
""".split())  # noqa: SIM905

#: WORDS THAT NARROW A COUNT (review of #2093, 2 Dec 2026): a count that silently drops one of them is the wrong number. "how many
#: documents were uploaded TODAY", "how many CONTRACTOR documents", "how many documents are in THIS contract", "how many OPEN
#: queries": none of them is the library's total. The ONE list both library counts read (`narrowed`: `corpus` and `chat_counts`).
NARROWING = frozenset("""
    this that these those today yesterday tomorrow now currently ever so far open opened closed answered pending
    recent recently latest last newest oldest new old since before after during week weeks month months year years
    company contractor client vendor mine
    january february march april june july august september october november december
    jan feb apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday
""".split())  # noqa: SIM905  ("may" is left out: it is a verb far more often than the month)
#: A count INSIDE one thing ("standards in the contract", "documents of this package", "standards cited by the review") is no library
#: count: it asks what that thing holds (review of #2097).
_PAPER_NOUN = (r"(?:contracts?|documents?|papers?|datasheets?|drawings?|specifications?|specs?|standards?|reviews?|quer(?:y|ies)"
               r"|packages?|projects?|submittals?|procedures?|files?)")
_INSIDE = re.compile(
    r"\b(?:in|within|inside|under|from|by|cited\s+(?:in|by)|referenced\s+(?:in|by)|listed\s+in|named\s+in)\s+"
    r"(?:the|this|that|these|those|our|a|an|each|every|its|their)\s+" + _PAPER_NOUN + r"\b"
    # "how many standards does the contract hold": what one paper holds, not the library (review of #2105)
    r"|\b(?:does|do|did)\s+(?:the|this|that|these|those|a|an|each|its|their)\s+" + _PAPER_NOUN
    + r"\s+(?:hold|contain|have|list|include|cite|name|reference|mention)\b"
)
#: The phrases in which "company" or "contractor" NAME what is counted (a role), so they narrow nothing.
_ROLE_PHRASES = re.compile(r"\b(?:company\s+(?:standards?|specifications?|specs?)|contractor\s+(?:submittals?|datasheets?))\b")


def narrowed(question: str) -> bool:
    """The question narrows what it counts by a word the library's count does not apply (`NARROWING`). Such a question gets no
    library count at all: an exact count or none (the normal answer path). A NUMBER narrows too, but it is judged where the rest of
    the question is known (`classify`): alone beside the count it is no library count ("how many standards 610"); with real content
    the question is for the documents and carries the library's count apart, as before ("... for pump P-101A")."""
    text = _ROLE_PHRASES.sub(" ", _normalise(question))
    return bool(_INSIDE.search(text)) or any(w.strip("'-") in NARROWING for w in text.split())


@dataclass(frozen=True)
class CorpusQuestion:
    """What a corpus question asks for."""

    kind: str               # "count" or "list"
    role: str | None        # document_role, or None for every role
    #: Content beyond the collection itself - "which standards cover
    #: hydrotesting". Such a question gets BOTH answers, clearly separated:
    #: the library's count from the database, and retrieval for the rest.
    qualified: bool
    #: The words that made it qualified, for the record and the tests.
    content: tuple[str, ...] = ()


#: Typo repair only for the library nouns, never for a contract or a paper kind ("procedural" is not "procedure", "contracted"
#: is not "contract").
_REPAIRABLE = tuple(sorted(k for k, r in _NOUN_ROLE.items() if len(k) >= 6
                           and r != "CONTRACT_DOCUMENT" and not str(r).startswith("KIND:")))


def _repair(word: str) -> str:
    """One conservative typo repair: "standrds" -> "standards".

    Only a word of 6+ letters, same first letter, length within 1 of a noun
    and very close to it (difflib ratio >= 0.88) is repaired. Real words
    ("documented", "standardize") differ by 2+ letters and are left alone.
    """
    if len(word) < 6 or word in _NOUN_ROLE or word in _NEUTRAL:
        return word
    best, best_ratio = word, 0.0
    for noun in _REPAIRABLE:
        if noun[0] != word[0] or abs(len(noun) - len(word)) > 1:
            continue
        ratio = difflib.SequenceMatcher(None, word, noun).ratio()
        if ratio >= 0.88 and ratio > best_ratio:
            best, best_ratio = noun, ratio
    return best


def _normalise(question: str) -> str:
    words = re.sub(r"[^\w'\s-]", " ", (question or "").lower()).split()
    return " ".join(_repair(w) for w in words)


def classify(question: str) -> CorpusQuestion | None:
    """A question about the library, or None if it is not one.

    None is the default and the safe answer: it sends the question to
    retrieval, exactly where it went before this module existed.
    """
    text = _normalise(question)
    if not text or narrowed(text):
        return None
    kind = role = None
    span = None
    for pattern_kind, pattern in _CORPUS_PATTERNS:
        m = pattern.search(text)
        if m:
            kind, role, span = pattern_kind, _NOUN_ROLE[m.group(1)], m.span()
            break
    if kind is None:
        m = _WHAT_IS_LOADED.search(text)
        if not m:
            return None
        kind, role, span = "list", None, m.span()

    # Whatever is left once the corpus phrase and neutral words are gone is
    # CONTENT. "how many standards are there" leaves nothing; "how many
    # standards cover hydrotesting" leaves ("cover", "hydrotesting").
    rest = (text[:span[0]] + " " + text[span[1]:]).split()
    content = tuple(w for w in rest
                    if w.strip("'-") not in _NEUTRAL and w not in _NOUN_ROLE
                    and not w.isdigit())
    if not content and any(any(c.isdigit() for c in w) for w in rest):
        return None  # only a number beside the count: "how many standards 610" is no library count (review of #2093)
    return CorpusQuestion(kind=kind, role=role, qualified=bool(content),
                          content=content)


def named_roles(question: str) -> list[str | None]:
    """Every DISTINCT role named as a bare noun in `question`, in the order
    first named. "standards" and "submittals" name two different roles;
    "standards" and "specifications" name the same one once."""
    text = _normalise(question)
    roles: list[str | None] = []
    before = ""
    for word in text.split():
        key = word.strip("'-")
        after_role = _NOUN_ROLE.get(before) is not None
        before = key
        if key in _NOUN_ROLE and _NOUN_ROLE[key] is None and after_role:
            continue  # "contract documents", "standard files": the documents of the role just named, not every document
        if key in _NOUN_ROLE:
            role = _NOUN_ROLE[key]
            if role not in roles:
                roles.append(role)
    return roles


def inventory_question(question: str) -> list[str | None] | None:
    """The roles this question asks the LIBRARY's own count for - possibly
    more than one ("how many standards do we have and contractor
    submittals") - or None when it is not a pure inventory question: real
    content remains beyond the roles and the collection-phrase itself (a
    content question, for retrieval), or no corpus cue was found at all.

    Built ON `classify`, not a second classifier: a question this reports
    pure is, by definition, one `classify` itself found `qualified=False`
    for - this only additionally names every role asked about, since
    `classify` captures the first one only.
    """
    base = classify(question)
    if base is None or base.qualified:
        return None
    roles = named_roles(question)
    return roles if roles else [base.role]


# -------------------------------------------------------------- the count


def counts(*, allowed_document_ids: frozenset[str]) -> dict[str | None, dict]:
    """Documents the caller may read, by role, split into loaded and not.

    SCOPED IN THE QUERY, never in Python, and an empty scope counts nothing:
    the same rule as everywhere else, so a corpus answer cannot become the
    cheapest way to learn how many documents exist that you cannot read.
    """
    if not allowed_document_ids:
        return {}
    allowed_document_ids = document_copies.without_copies(connect(), allowed_document_ids)  # a paper held twice counts once
    marks = ",".join("?" for _ in allowed_document_ids)
    rows = connect().execute(
        f"""SELECT c.document_role AS role, d.status AS status, COUNT(*) AS n
            FROM documents d
            LEFT JOIN document_classification c ON c.document_id = d.id
            WHERE d.id IN ({marks}) AND d.id NOT IN {merged_state.kept_apart_sql()}
            GROUP BY c.document_role, d.status""",
        sorted(allowed_document_ids)).fetchall()
    out: dict[str | None, dict] = {}
    for r in rows:
        slot = out.setdefault(r["role"], {"loaded": 0, "not_loaded": 0})
        slot["loaded" if r["status"] in _LOADED else "not_loaded"] += r["n"]
    return out


def _label(role: str | None, n: int) -> str:
    if role and role.startswith(KIND_PREFIX):
        kind = role[len(KIND_PREFIX):]
        return f"document recorded as a {kind}" if n == 1 else f"documents recorded as {kind}s"
    singular, plural = ROLE_LABEL.get(role, (str(role), str(role)))
    return singular if n == 1 else plural


def kind_counts(kind: str, *, allowed_document_ids: frozenset[str]) -> dict:
    """{loaded, not_loaded, unrecorded}: documents the caller may read whose RECORDED paper kind (`document_kinds`, suggested or
    confirmed) is `kind`, split into loaded and not; and how many readable documents have no recorded kind at all (the count's
    boundary: a kind is recorded only for papers the app has read for kind). Scoped in the query; an empty scope counts nothing."""
    if not allowed_document_ids:
        return {"loaded": 0, "not_loaded": 0, "unrecorded": 0}
    from . import document_register_list

    # owner C.6: THE one answer to "what kind is this document" (the Documents page's buttons), over its one boundary
    found = [d for d, k in document_register_list.kinds(allowed_document_ids).items() if k == kind]
    out = {"loaded": 0, "not_loaded": 0,
           "unrecorded": document_register_list.kind_counts(allowed_document_ids)["awaiting_type"]}
    if found:
        marks = ",".join("?" for _ in found)
        for r in connect().execute(f"SELECT status, COUNT(*) AS n FROM documents WHERE id IN ({marks}) GROUP BY status", found):
            out["loaded" if r["status"] in _LOADED else "not_loaded"] += r["n"]
    return out


def _tally(role: str | None, by_role: dict, allowed_document_ids: frozenset[str]) -> dict:
    """{loaded, not_loaded[, unrecorded]} for one role, a paper kind (`KIND_PREFIX`) or every role (None)."""
    if role and role.startswith(KIND_PREFIX):
        return kind_counts(role[len(KIND_PREFIX):], allowed_document_ids=allowed_document_ids)
    if role == "CONTRACT_DOCUMENT":  # "how many contract documents": the contract itself, the Documents page's Contract button
        got = kind_counts("contract", allowed_document_ids=allowed_document_ids)
        return {"loaded": got["loaded"], "not_loaded": got["not_loaded"]}
    if role is None:
        return {"loaded": sum(v["loaded"] for v in by_role.values()),
                "not_loaded": sum(v["not_loaded"] for v in by_role.values())}
    return dict(by_role.get(role, {"loaded": 0, "not_loaded": 0}))


def _kind_boundary(slot: dict) -> str:
    """The boundary of a kind count: how many readable documents have no recorded kind ('' when none)."""
    n = slot.get("unrecorded") or 0
    if not n:
        return ""
    return (f" The kind is counted as the app recorded it; {n} document{'' if n == 1 else 's'} you can read "
            f"{'has' if n == 1 else 'have'} no recorded kind.")


def statement(question: CorpusQuestion, *,
              allowed_document_ids: frozenset[str]) -> dict:
    """The database's answer, as a sentence and as numbers.

    "272 company standards are loaded and readable by you." - the boundary is
    in the sentence itself: READABLE BY YOU is the scope, and LOADED is the
    status. A count with neither would read as the size of the world.
    """
    by_role = counts(allowed_document_ids=allowed_document_ids)
    slot = _tally(question.role, by_role, allowed_document_ids)
    loaded, not_loaded = slot["loaded"], slot["not_loaded"]

    if loaded == 0:
        # Not "0 standards exist": that would be a claim about documents this
        # caller cannot see. It is a claim about what THEY can read.
        text = f"No {_label(question.role, 0)} are loaded that you can read."
    else:
        verb = "is" if loaded == 1 else "are"
        text = f"{loaded} {_label(question.role, loaded)} {verb} loaded and readable by you."

    if question.role is None and loaded:
        # "What is loaded" deserves the breakdown, not just the total.
        # by the package a paper came in: "contract document" means the contract itself (`_tally`), so the package is named in full
        parts = [f"{v['loaded']} {'from the contract package' if role == 'CONTRACT_DOCUMENT' else _label(role, v['loaded'])}"
                 for role, v in sorted(by_role.items(), key=lambda kv: -kv[1]["loaded"])
                 if v["loaded"] and role is not None]
        unassigned = by_role.get(None, {}).get("loaded", 0)
        if unassigned:
            parts.append(f"{unassigned} with no role recorded")
        # Only when it says something: "1 document is loaded: 1 with no role
        # recorded" repeats the total as its own breakdown.
        if len(parts) > 1:
            text = text[:-1] + ": " + _join(parts) + "."
    if not_loaded:
        text += (f" {not_loaded} more {'is' if not_loaded == 1 else 'are'} not"
                 f" yet loaded - still being processed, or failed.")
    if question.kind == "list" and loaded:
        where = _WHERE_LISTED.get(question.role, _WHERE_LISTED[None])
        text += f" The full list is on {where}."
    text += _kind_boundary(slot)
    return {"text": text, "role": question.role, "loaded": loaded,
            "not_loaded": not_loaded, "kind": question.kind,
            "source": "database", "qualified": question.qualified}


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _family_counts(*, allowed_document_ids: frozenset[str]) -> dict[str, int]:
    """Company standards this caller may read and are loaded, grouped by
    family (SAES, ASME, API, ...) via `standards_inventory.family_from_identifier`
    - the same classifier the Standards Library page already uses, read
    from the file name, never from a model."""
    if not allowed_document_ids:
        return {}
    from . import standards_inventory

    allowed_document_ids = document_copies.without_copies(connect(), allowed_document_ids)  # as `counts` does
    marks = ",".join("?" for _ in allowed_document_ids)
    rows = connect().execute(
        f"""SELECT d.filename AS filename FROM documents d
            JOIN document_classification c ON c.document_id = d.id
            WHERE d.id IN ({marks}) AND c.document_role = 'COMPANY_STANDARD'
              AND d.status IN ({",".join("?" for _ in _LOADED)})""",
        sorted(allowed_document_ids) + list(_LOADED)).fetchall()
    out: dict[str, int] = {}
    for r in rows:
        family = standards_inventory.family_from_identifier(r["filename"])
        out[family] = out.get(family, 0) + 1
    return out


def inventory_statement(roles: list[str | None], *,
                        allowed_document_ids: frozenset[str]) -> dict:
    """One statement covering every role in `roles`, each counted from the
    database - the multi-role sibling of `statement`, for a question that
    named more than one kind in the same breath ("how many standards do we
    have and contractor submittals"). Same honesty rules: a role this
    caller may read none of reads "no X", never a claim about documents
    outside their own scope; a company-standard count is also broken down
    by family when there is more than one.
    """
    by_role = counts(allowed_document_ids=allowed_document_ids)
    sentences: list[str] = []
    breakdown: list[dict] = []
    boundaries: list[str] = []
    for role in roles:
        slot = _tally(role, by_role, allowed_document_ids)
        loaded, not_loaded = slot["loaded"], slot["not_loaded"]
        if (b := _kind_boundary(slot)) and b not in boundaries:
            boundaries.append(b)
        entry: dict = {"role": role, "loaded": loaded, "not_loaded": not_loaded}
        piece: str
        if loaded == 0:
            piece = f"no {_label(role, 0)} are loaded that you can read"
        else:
            verb = "is" if loaded == 1 else "are"
            piece = f"{loaded} {_label(role, loaded)} {verb} loaded and readable by you"
            if role == "COMPANY_STANDARD":
                families = _family_counts(allowed_document_ids=allowed_document_ids)
                if len(families) > 1:
                    entry["families"] = dict(
                        sorted(families.items(), key=lambda kv: -kv[1]))
                    fam_parts = [f"{n} {fam}" for fam, n in entry["families"].items()]
                    piece += f" ({_join(fam_parts)})"
        if not_loaded:
            piece += f"; {not_loaded} more not yet loaded"
        breakdown.append(entry)
        sentences.append(piece)
    text = (". ".join(s[0].upper() + s[1:] for s in sentences) + ".") if sentences else ""
    text += "".join(boundaries)
    # The SAME top-level shape `statement` returns (role/loaded/not_loaded),
    # so a caller of either function sees one contract: a single named role
    # reports itself there exactly as `statement` would; more than one
    # reports the combined total, with `breakdown` naming each role's own.
    combined_role = roles[0] if len(roles) == 1 else None
    combined_loaded = sum(b["loaded"] for b in breakdown)
    combined_not_loaded = sum(b["not_loaded"] for b in breakdown)
    return {"text": text, "role": combined_role, "loaded": combined_loaded,
           "not_loaded": combined_not_loaded, "breakdown": breakdown,
           "kind": "count", "source": "database", "qualified": False}


# ------------------------------------------ counts in a GENERATED answer

_NUMBER = (r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|"
           r"twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|"
           r"nineteen|twenty|thirty|forty|fifty|a\s+dozen)")
#: Markdown emphasis the model may wrap around any word of the count. FOUND ON
#: THE REAL MODEL: asked "how many standards cover hydrostatic testing", it
#: wrote "**five** distinct standards are referenced" - and the first version
#: of this pattern required whitespace straight after the number, so the bold
#: markers hid the count from it. The synthetic tests had used plain text.
_MD = r"[*_`]{0,3}"
_COUNT_ADJ = (r"(?:(?:distinct|different|separate|unique|individual|total|"
              r"other|relevant|applicable|company|contractor|referenced|"
              r"related|such|additional|more)" + _MD + r"\s+" + _MD + r"){0,3}")
_DOC_KINDS = (r"(?:standards|specifications|specs|documents|files|datasheets|"
              r"data\s+sheets|submittals|drawings|procedures|reports|manuals|"
              r"codes)")
#: "12 distinct standards", "twelve documents", "a total of 12 specs",
#: "**five** distinct standards".
#: Letter/digit lookarounds, not `\b`: an underscore is a WORD character to the
#: regex engine, so `\b` finds no boundary inside "_twelve_" and Markdown's
#: underscore emphasis would hide the count exactly as the bold did.
COUNT_CLAIM = re.compile(r"(?<![A-Za-z0-9])" + _NUMBER + _MD + r"\s+" + _MD
                         + _COUNT_ADJ + _DOC_KINDS + r"(?![A-Za-z0-9])",
                         re.IGNORECASE)

#: The same document count, but matching the SINGULAR noun too ("1 standard",
#: "2 procedures") - bound_counts itself only needs the plural form its own
#: tests fix (a count of exactly one is vanishingly rare model phrasing and
#: not worth widening THAT pattern for), but answer.ground_numbers uses this
#: wider match so a document count is never mistaken for a passage
#: measurement it must literally contain, whichever way the model wrote it.
_DOC_KINDS_EITHER = (r"(?:standards?|specifications?|specs?|documents?|files?|"
                     r"datasheets?|data\s+sheets?|submittals?|drawings?|"
                     r"procedures?|reports?|manuals?|codes?)")
DOC_COUNT_CLAIM = re.compile(r"(?<![A-Za-z0-9])" + _NUMBER + _MD + r"\s+" + _MD
                              + _COUNT_ADJ + _DOC_KINDS_EITHER + r"(?![A-Za-z0-9])",
                              re.IGNORECASE)

#: What stands before a number that belongs to a document's own number: "XX-9001" or, written with a space, "XX 9001".
_DOC_NUMBER_HEAD = re.compile(r"(?<![\w-])(?=[\w./-]*[A-Z])[A-Z0-9][\w./]*-(?:[\w./]+-)*$")
_LETTERS_HEAD = re.compile(r"(?<![\w-])[A-Z]{2,6}[ \t]$")
#: A number that is the name of a thing, not a count: "Package 3 documents", "the Phase 2 drawings" (live, 23 Dec 2026: the boundary stood in a letter).
#: Only written as a name (a capital): "in the package 3 documents are missing" counts.
_NUMBERED_THING = re.compile(
    r"(?<![A-Za-z])(?<!\b[Tt]his )(?<!\b[Ee]ach )(?<!\b[Tt]hat )(?<!very )(?:Package|Phase|Part|Item|Unit|Stage|Area|Zone|Train|Lot|Class|Category|Level|Type|Group|Section|Clause|Schedule|Appendix|"
    r"Annex|Attachment|Volume|Chapter|Table|Figure|Revision|Rev\.?|Addendum|Division|No\.)[ \t]{0,2}(?:-[ \t]?)?$")  # fmt: skip


def _names_a_document(sentence: str, match: re.Match) -> bool:
    before = sentence[max(0, match.start() - 60) : match.start()]
    return bool((_NUMBERED_THING.search(before) and match.group(0)[:1].isdigit()) or _DOC_NUMBER_HEAD.search(before) or (_LETTERS_HEAD.search(before) and re.match(r"\d{3,}", match.group(0))))


#: The words that make a count honest, required verbatim: the task says any
#: count "must say so IN THOSE WORDS". A sentence already carrying one is
#: left exactly as the model wrote it.
_BOUNDED = re.compile(r"\bretrieved\b", re.IGNORECASE)

#: Framing that asserts the LIBRARY, neutralised where it sits beside a count
#: so the corrected sentence does not argue with itself.
_FRAMING = (
    (re.compile(r"\b(?:the|this|your|our)\s+(?:library|corpus|collection|system|"
                r"database|repository)\s+(?:contains|holds|has|includes|lists)\b",
                re.IGNORECASE), "the retrieved passages mention"),
    (re.compile(r"\b(?:in|within|across)\s+(?:the|this|your|our)\s+(?:library|"
                r"corpus|collection|system|database|repository)\b",
                re.IGNORECASE), "in the retrieved passages"),
    (re.compile(r"\s+in\s+total\b", re.IGNORECASE), ""),
)

#: Sentence AND line boundaries, CAPTURED so they survive the round trip. A
#: first version split on sentences and re-joined with one space, which would
#: have flattened the paragraphs and bullet lists the prompt asks the model
#: for; and each bullet line needs checking on its own, not as one "sentence".
_SEPARATOR = re.compile(r"((?<=[.!?])[ \t]+|\n+)")


def bound_counts(text: str, retrieved: int) -> tuple[str, int]:
    """Make every count of documents in a generated answer name its boundary.

    Returns the corrected text and how many sentences were corrected.

    A sentence that counts documents and does NOT say "retrieved" gets the
    boundary inserted right after the count, where it cannot be missed:

        There are 12 distinct standards [S1].
     -> There are 12 distinct standards (counted in the 3 passages retrieved
        for this question, not in the library) [S1].

    Edited, not refused. The count may be a true count of what the passages
    show, and the citation still lets the reader check it; what was false was
    only its reach. This is the same kind of correction `answer` already
    makes to model text when it strips an invented citation.
    """
    if not text:
        return text, 0
    boundary = (f"counted in the {retrieved} passage{'' if retrieved == 1 else 's'}"
                f" retrieved for this question, not in the library")
    corrected = 0
    parts = _SEPARATOR.split(text)
    # Even indices are sentences or lines; odd indices are the separators,
    # passed through untouched.
    for i in range(0, len(parts), 2):
        sentence = parts[i]
        # a number that ends a document's own number ("XX-9001 Standards ...") is no count (22 Dec 2026: the boundary was written into
        # the middle of a procedure's name)
        match = next((m for m in COUNT_CLAIM.finditer(sentence) if not _names_a_document(sentence, m)), None)
        if match is None or _BOUNDED.search(sentence):
            continue
        corrected += 1
        head, tail = sentence[:match.end()], sentence[match.end():]
        leading_capital = head[:1].isupper()
        for pattern, replacement in _FRAMING:
            head = pattern.sub(replacement, head)
            tail = pattern.sub(replacement, tail)
        # A substitution at the very start of a sentence ("The library
        # contains" -> "the retrieved passages mention") must keep the
        # sentence's capital.
        if leading_capital and head[:1].islower():
            head = head[0].upper() + head[1:]
        parts[i] = f"{head} ({boundary}){tail}"
    return "".join(parts), corrected
