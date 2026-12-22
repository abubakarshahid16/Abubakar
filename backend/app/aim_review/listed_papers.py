"""THE OTHER PAPERS ON THE LIST SHOWN BEFORE THE START, GIVEN TO THE AI (7 Dec 2026; way back AIM_LISTED_PAPERS_ENABLED).

THE FAULT IT CLOSES. The review page lists, before the start, the documents a review will use (`review_leaving`, stored with the
run by `review_shown`), and the job hands the run that whole list (`aim_review_jobs.allowed_books`). But only a RULE BOOK reached
a request: the writer's and the checking engineer's material is built from checklist items (`focused.material`), and a listed
project paper (a specification, a datasheet, a calculation, a part of the contract package) is no rule book, so it was never in
any request; the one step that read such a paper (`references.check`, a contract's Schedules) does not run in the focused review.
An independent benchmark found 0 of 20 and 0 of 2 listed papers used, so the expected cross-document checks (a datasheet against
its specification, a calculation against the datasheet it feeds) were never made.

WHAT IS DONE (`gather`, after the checklist, before the writer). Every document on the run's list (`allowed_books`: the list
shown, minus the paper and an earlier revision, inside the starter's access; a local run: the books its plan would list) that is
NOT a rule book (`library.is_rule_book`) is a LISTED PAPER. For each, in order:
  1. its stored page text (`library.BookText`: text, else the reading) - none: "listed, not used: no page text is stored for it";
  2. the send gate for a request that carries it (`engine.gate_checker`: `claude_approved.refusal` with the block list, the list
     shown and the contract consent; the connected app's own gate on the MCP lane; nothing on Local only) - refused: "listed, not
     used: the send gate refused it (<code>)". The gate is unchanged; this only asks it BEFORE a request is built, so a refused
     paper never makes the writer's whole request fail;
  3. its pages, within a stated size: every page when the paper fits; else the pages that name the paper's RECORDED equipment tag
     or the equipment type the run named (by the app's own vocabulary, `subject_scope`), each with the page after it, first, then
     the rest in order (the selection `contract_reqs._pick` makes for a contract part). Never by shared words. What is cut is
     counted ("N of M pages given"); a paper past the run's size for other papers: "listed, not used: ..." with the size.
The papers given go into the writer's and the checking engineer's requests, after the paper in the CACHED part, again with every
such request (the record counts the requests and the characters really sent), with an alias (O1, O2, ...), their name and pages,
and each request declares them (`claude_approved.carrying` through `mdl.ask`): the send gate is asked again at send time, as for
every request (`gather` runs at the start of `focused.review`). The judge path (AIM_FOCUSED_REVIEW_ENABLED off) gives none: each
listed paper is said as not used, with that reason (`rows_of`, at the run's end).

AI-FIRST, CODE VERIFIES (`cite`). The AI decides whether a listed paper bears on a finding. A comment that rests on one names it
in "other" ({paper, page, quote}). Code then: finds the quote WORD FOR WORD on that paper's given pages (`find_exact`); a quote found is
cited in the comment's own words ("Compared with <name>, page N: "<quote>".") and the line names the paper in `named_books`, so a
viewer who may not open it sees neither its name nor its words (`aim_review_view`) and every later request that carries the comment
declares it (`aim_review_editor_pass`, `support`); a quote not found is said in the team note and is never cited. When the AI gave
numbers, code reads the other paper's value from that verified quote (`verify.value_in`) and compares it with the paper's value from
the paper's verified quote (`code_numbers.compare_quoted`): the result is a team note, never a change of the AI's label.

NEVER SILENTLY DROPPED. The run's record (`Result.listed_papers`, ids, names, counts and fixed reasons only, never text) holds a row
for every listed paper: used (pages given, comments citing it, quotes verified) or "listed, not used: <reason>"; the page says how
many of how many were used. A listed paper the viewer may not open is counted, never named (`aim_review_view`).

General only: nothing here names an equipment type, a standard, a paper, a client or a layout. Nothing writes, logs document text
or opens a socket.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app import tag_cross

log = logging.getLogger(__name__)

#: The code note of a line that cites a listed paper. It starts with the cross-document note, so the view's rule-5 hiding and the
#: editor pass's carried ids cover it (`aim_review_view.line_view`, `aim_review_editor_pass._named`).
NOTE = f"{tag_cross.NOTE}: listed paper"
NOTE_VERIFIED = f"{NOTE} quote verified by code"
NOTE_NOT_FOUND = f"{NOTE} quote not found on its page by code, to be checked"
NOTE_UNKNOWN = f"{NOTE} named that is not one this review was given, to be checked"
#: The comment a viewer who may not open the listed paper sees in its place (rule 5; `hidden_comment`, read by `aim_review_view`).
HIDDEN_COMMENT = (
    "Compared with another paper listed for this review, which you may not open."
)
USED, NOT_USED = "used", "listed, not used"
NO_TEXT = "no page text is stored for it, so it could not be read"
#: The reasons are plain words for a manager; the technical code of each goes in the row's own `code` (team note), never in
#: the reason.
NOT_READ = "its pages could not be read"
REFUSED = "the privacy check did not allow it to be sent; nothing of it was sent"
GATE_FAULT = "the privacy check could not be run, so nothing of it was sent"
SIZE_USED = (
    "the space this review gives other papers was used up by the papers before it"
)
JUDGE_PATH = "this review used the older method, which does not read other papers"
JUDGE_PATH_CODE = "AIM_FOCUSED_REVIEW_ENABLED off"
STOPPED = "the review stopped before the other papers were read"
#: The sizes in characters: one paper, and all listed papers together, in ONE request. The block is sent again with every writer
#: and checking-engineer request (in the cached part of the request); the run's record counts every request and every character
#: really sent (`Listed.carried`). The Claude API (cost per character) and the local model (a small window) keep small sizes; the
#: connected Claude app (USD 0) reads more, each step still far under its own time limit.
SIZES = {"api": (12_000, 40_000), "local": (4_000, 12_000), "mcp": (40_000, 150_000)}
#: A paper is given only when at least this much of the run's size is left for it.
MIN_CHARS = 600


def on() -> bool:
    from app.config import settings

    return bool(getattr(settings, "aim_listed_papers_enabled", True))


def _lane() -> str:
    from . import budget, mcp_sizes

    return "mcp" if mcp_sizes.on() else "local" if budget.is_local() else "api"


@dataclass
class Paper:
    alias: str
    doc_id: str
    name: str
    pages: dict[int, str]  # the pages GIVEN to the AI (verification looks only here)
    held: int  # pages held
    cited: int = 0  # comments that cite it with a verified quote
    unverified: int = 0  # comments that name it with a quote code did not find

    def chars(self) -> int:
        return sum(len(t) for t in self.pages.values())


@dataclass
class Listed:
    papers: list[Paper] = field(default_factory=list)  # the papers given to the AI
    #: one row per listed paper, in order (used and not used)
    record: list[dict] = field(default_factory=list)
    #: the writer and checking-engineer requests that carried the papers given (each one sends them again), and the characters of
    #: their block in all those requests together: what was really sent
    requests: int = 0
    chars_sent: int = 0
    #: code's facts of the paper against the drawings among the papers given (`tag_cross.drawing_facts`); None: none asked
    facts: object = None

    def aliases(self) -> dict[str, str]:
        return {p.doc_id: p.alias for p in self.papers}

    def carried(self, chars: int) -> None:
        """One more request carried the block of `chars` characters."""
        self.requests += 1
        self.chars_sent += int(chars)

    def ids(self) -> set[str]:
        return {p.doc_id for p in self.papers}

    def by_alias(self, alias) -> Paper | None:
        a = str(alias or "").strip().upper()
        return next((p for p in self.papers if p.alias == a), None)

    def rows(self) -> list[dict]:
        """The run's record: each row with its counts as they are now (ids, names, counts, fixed words; never a page's text). A
        paper given also says how many requests carried it and its characters in all of them (what was really sent)."""
        out = []
        for row in self.record:
            p = next((x for x in self.papers if x.doc_id == row["id"]), None)
            got = dict(row)
            if p is not None:
                got.update(
                    comments=p.cited,
                    quotes_not_found=p.unverified,
                    requests=self.requests,
                )
                got["chars_sent"] = p.chars() * self.requests
            out.append(got)
        return out


# ------------------------------------------------------------------ which documents are listed papers


def _entries(conn, ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT d.id AS id, d.filename AS filename, c.document_number AS document_number, c.document_role AS document_role,"
        f" c.title AS title FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id WHERE d.id IN ({marks})",
        ids,
    ).fetchall()
    return {str(r["id"]): dict(r) for r in rows}


def listed_ids(conn, paper_id: str, allowed_books) -> list[tuple[str, dict]]:
    """The listed papers: the documents on the run's list that are not the paper and not a rule book, in id order (a rule book
    reaches the AI through the checklist's rules). A document no longer held is skipped (nothing to read, nothing to name)."""
    ids = sorted({str(d) for d in allowed_books or ()} - {str(paper_id)})
    from . import library as L

    rows = _entries(conn, ids)
    return [(d, rows[d]) for d in ids if d in rows and not L.is_rule_book(rows[d])]


def _name(entry: dict) -> str:
    from . import library as L

    title = str(entry.get("title") or "").strip()
    ident = L.identifier_of(entry)
    return (
        f"{ident}: {title}"
        if title and title not in ident
        else ident or title or str(entry.get("id"))
    )


# ------------------------------------------------------------------ which pages of a listed paper


def _names_item(t: str, tags: list[str], types: set[str]) -> bool:
    from app import subject_scope

    from . import contract_reqs as CR
    from . import library as L

    if any(CR._token_in(g, t) for g in tags):
        return True
    return bool(types) and any(
        L.type_id_of(n) in types for n in subject_scope.vocabulary().equipment_in(t)
    )


#: WHY these pages were given (a record word per paper; plain words in `HOW_WORDS`).
HOW_ALL, HOW_NAMED, HOW_ORDER = "all", "named", "order"
HOW_WORDS = {
    HOW_ALL: "every page was given",
    HOW_NAMED: "the pages that name the paper's tag or subject, and the page after each, were given first, then the rest in order until the space ran out",
    HOW_ORDER: "no page names the paper's tag or subject, so pages were given in order until the space ran out",
}


def pick(
    pages: dict[int, str], tags: list[str], types: set[str], budget: int
) -> dict[int, str]:
    """The pages given within `budget` characters (see `pick_how`)."""
    return pick_how(pages, tags, types, budget)[0]


def pick_how(
    pages: dict[int, str], tags: list[str], types: set[str], budget: int
) -> tuple[dict[int, str], str]:
    """The pages given within `budget` characters and WHY those: all of them when they fit; else the pages that name the paper's
    recorded tag or equipment type (and the page after each, where a sentence runs on) first, then the rest in order. Never by
    shared words."""
    if sum(len(t) for t in pages.values()) <= budget:
        return dict(pages), HOW_ALL
    near = sorted(
        {
            q
            for p, t in pages.items()
            if _names_item(t, tags, types)
            for q in (p, p + 1)
            if q in pages
        }
    )
    chosen, used = {}, 0
    for p in [*near, *sorted(pages)]:
        if p not in chosen and used + len(pages[p]) <= budget:
            chosen[p], used = pages[p], used + len(pages[p])
    return dict(sorted(chosen.items())), (HOW_NAMED if near else HOW_ORDER)


def not_read_words(name: str, given, held) -> str:
    """ "The other N pages of <name> were not read." (empty when nothing was left out or the counts are unknown)."""
    try:
        n = int(held) - int(given)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    return f"The other {n} page{'' if n == 1 else 's'} of {name} {'was' if n == 1 else 'were'} not read."


# ------------------------------------------------------------------ the run's step


def _row(
    doc_id: str,
    name: str,
    status: str,
    reason: str = "",
    given: int | None = None,
    held: int | None = None,
    code: str = "",
    how: str = "",
) -> dict:
    return {
        "id": doc_id,
        "name": name,
        "status": status,
        "reason": reason,
        "pages_given": given,
        "pages_held": held,
        "pages_how": how,  # why these pages (`HOW_WORDS`); "" for a paper not used
        "code": code,  # team only: the technical word behind the reason (a gate code, an error name, a switch)
    }


def not_used(
    conn, paper_id: str, allowed_books, why: str, code: str = ""
) -> Listed | None:
    """Every listed paper said as not used, with `why` (the judge path; a run that stopped first). Switch off: None."""
    if not on():
        return None
    return Listed(
        [],
        [
            _row(d, _name(e), NOT_USED, why, code=code)
            for d, e in listed_ids(conn, paper_id, allowed_books)
        ],
    )


def _gate_row(gate_ok, doc_id: str, name: str, held: int) -> dict | None:
    """The "not used" row of a paper the send gate refuses (or cannot be asked about: it sends nothing), else None."""
    try:
        code = gate_ok(doc_id)
    except Exception as exc:  # noqa: BLE001 - a gate that cannot answer sends nothing
        log.warning(
            "listed papers: the send gate could not be asked (%s)", type(exc).__name__
        )
        return _row(doc_id, name, NOT_USED, GATE_FAULT, 0, held, type(exc).__name__)
    return _row(doc_id, name, NOT_USED, REFUSED, 0, held, str(code)) if code else None


def gather(conn, paper_id: str, ident: dict, allowed_books, text) -> Listed | None:
    """The listed papers of this run, read and checked against the send gate, with the pages given to the AI. Switch off: None
    (nothing read, nothing said, every request byte for byte as before). A fault of one paper is that paper's "not used" row."""
    if not on():
        return None
    from . import contract_reqs as CR
    from . import library as L
    from .engine import gate_checker

    found = listed_ids(conn, paper_id, allowed_books)
    out = Listed()
    if not found:
        return out
    per, total = SIZES[_lane()]
    tags = CR.tags_of(conn, paper_id)
    types, _family = L.type_set((ident or {}).get("equipment_type"))
    gate_ok, left = gate_checker(), total
    readable: list[tuple[str, str, dict[int, str], bool]] = []
    for d, entry in found:
        name = _name(entry)
        try:
            pages = {
                int(n): str(t or "")
                for n, t in text.pages(d).items()
                if str(t or "").strip()
            }
        except Exception as exc:  # noqa: BLE001 - one paper's fault is its own row, never the review's stop
            out.record.append(
                _row(d, name, NOT_USED, NOT_READ, code=type(exc).__name__)
            )
            continue
        if not pages:
            out.record.append(_row(d, name, NOT_USED, NO_TEXT, 0, 0))
            continue
        if row := _gate_row(gate_ok, d, name, len(pages)):
            out.record.append(row)
            continue
        about = any(_names_item(t, tags, types) for t in pages.values())
        readable.append((d, name, pages, about))
    # a paper that names this paper's tag or equipment type is given first; then the others, each in id order
    for d, name, pages, _about in sorted(readable, key=lambda x: not x[3]):
        given, how = (
            pick_how(pages, tags, types, min(per, left))
            if left >= MIN_CHARS
            else ({}, "")
        )
        if not given:
            out.record.append(
                _row(
                    d,
                    name,
                    NOT_USED,
                    SIZE_USED,
                    0,
                    len(pages),
                    f"{total:,} characters for all other papers",
                )
            )
            continue
        left -= sum(len(t) for t in given.values())
        out.papers.append(
            Paper(
                alias=f"O{len(out.papers) + 1}",
                doc_id=d,
                name=name,
                pages=given,
                held=len(pages),
            )
        )
        out.record.append(_row(d, name, USED, "", len(given), len(pages), how=how))
    order = {d: i for i, (d, _e) in enumerate(found)}
    out.record.sort(key=lambda r: order.get(r["id"], len(order)))
    out.facts = _drawing_facts(conn, paper_id, out)
    log.info("listed papers: %d listed, %d given", len(found), len(out.papers))
    return out


def _drawing_facts(conn, paper_id: str, listed: Listed):
    """Code's facts of the paper against the drawings GIVEN (on the list shown, past the send gate): a drawing not given is only
    counted (`tag_cross.drawing_facts`). None on the local model (Local only: the facts are shown by code, not judged, in the review's
    disclosed line) or when no drawing is given. A fault: None, recorded in the run (the facts then stay code's disclosed line)."""
    if not listed.papers or _lane() == "local" or not tag_cross.drawings_on():
        return None
    try:
        got = tag_cross.drawing_facts(conn, paper_id, frozenset(listed.ids()))
    except Exception as exc:  # noqa: BLE001 - an addition: the review stands without it, and its run says so
        from . import faults

        faults.record("aim_cross_document", "the drawing facts for the AI", exc)
        return None
    return got if tag_cross.given_ids(got, listed.aliases()) else None


def shape(base: str, listed: Listed | None) -> str:
    """The writer's and checking engineer's answer shape: with its "fact" line when drawing facts are given, else `base` as is."""
    if listed is None or listed.facts is None:
        return base
    return tag_cross.shape(base, listed.facts, listed.aliases())


def facts_judged(state, mdl) -> None:
    """After the writer ran to its end: the run's record names the drawings whose facts the AI was given and judged (ids only), so
    the review's disclosed line does not repeat them (`tag_cross.drawing_lines`). Nothing when none was given or the writer stopped."""
    listed = getattr(state, "listed", None)
    if (
        listed is None
        or listed.facts is None
        or state.stop_reason
        or not listed.requests
    ):
        return
    from .engine import CallRecord
    from .focused import STEP_WRITE

    if any(
        getattr(c, "step", None) == STEP_WRITE and not getattr(c, "ok", True)
        for c in mdl.meter.calls
    ):
        return  # rows of the writer's answer could not be read: its facts count as NOT judged (code's line keeps them)
    shown = tag_cross.facts_shown(listed.facts, listed.aliases())
    mdl.meter.calls.append(CallRecord(step=tag_cross.FACTS_STEP, model="code", prompt_chars=0,
                                      code=f"drawing facts given to the AI and judged by it: {len(shown)}",
                                      note=",".join(f["key"] for f in shown)))  # fmt: skip


def rows_of(conn, state, allowed_books) -> list[dict]:
    """The run's record at its end. A run whose listed papers were never read (the judge path; a stop before the writer) says each
    as not used, with the reason: never dropped. Switch off: []. A fault here never changes the run."""
    listed = getattr(state, "listed", None)
    if listed is None and on():
        from . import focused

        judge = not focused.on() and not state.stop_reason
        why = JUDGE_PATH if judge else STOPPED
        try:
            listed = not_used(
                conn,
                state.paper_id,
                allowed_books,
                why,
                JUDGE_PATH_CODE if judge else "",
            )
        except Exception:  # noqa: BLE001 - the record of a run never turns it into a fault
            log.warning(
                "general review: the listed papers of run %s were not recorded",
                state.run_id,
            )
            return []
    return listed.rows() if listed is not None else []


# ------------------------------------------------------------------ the prompt


BLOCK = """
OTHER PAPERS ON THE LIST SHOWN BEFORE THE START: project papers this review may compare the paper with (alias, name, the pages
given). Use them to find where the paper under review disagrees with them or leaves out what they require: a value, a unit, a
rating, a material, a requirement, a revision (for example a data sheet against its specification, a calculation against the data
sheet it feeds). A comment that rests on one of them keeps "page" and "quote" for the paper under review and adds
"other": {"paper": "<alias, e.g. O1>", "page": <page number of that paper>, "quote": "<a SHORT verbatim quote copied exactly from
that page of that paper>"}. Never write a comment only because they differ in wording; never quote one of them as the paper.
%(papers)s
"""


def block(listed: Listed | None) -> str:
    """The prompt's block of the papers given ("" when none: the prompt is byte for byte as without this step)."""
    if not listed or not listed.papers:
        return ""
    parts = []
    for p in listed.papers:
        cut = (
            ""
            if len(p.pages) == p.held
            else f"; {len(p.pages)} of its {p.held} pages given"
        )
        head = f"=== {p.alias}: {p.name}{cut} ==="
        body = "\n".join(
            f"[{p.alias} page {n}]\n{t.strip()}" for n, t in sorted(p.pages.items())
        )
        parts.append(f"{head}\n{body}")
    return BLOCK % {"papers": "\n".join(parts)} + tag_cross.facts_block(
        listed.facts, listed.aliases()
    )


# ------------------------------------------------------------------ code verifies


def other_of(raw) -> dict | None:
    """The AI's "other" of one comment as {paper, page, quote}, or None (absent or not an object)."""
    got = raw.get("other") if isinstance(raw, dict) else None
    if not isinstance(got, dict) or not str(got.get("paper") or "").strip():
        return None
    page = got.get("page")
    if isinstance(page, str) and page.strip().isdigit():
        page = int(page.strip())
    page = page if isinstance(page, int) and not isinstance(page, bool) else None
    out = {
        "paper": str(got.get("paper")).strip(),
        "page": page,
        "quote": str(got.get("quote") or "").strip(),
    }
    fact = str(got.get("fact") or "").strip()
    return {**out, "fact": fact} if fact else out


def _note_safe(words: str) -> str:
    """Code's own words in a code note: one part, no ";" (a reader splits parts on it)."""
    return " ".join(str(words or "").split()).replace(";", ",")


def _compare_note(line: dict, nums, other_quote: str) -> str:
    """Code's comparison of the paper's value (from the paper's verified quote) with the listed paper's (from its verified quote),
    as a team note; "" when the AI gave no numbers. Never a label."""
    from . import code_numbers as CN
    from .verify import OPS, value_in

    if not isinstance(nums, dict) or nums.get("rule_value") in (None, ""):
        return ""
    other = value_in(nums.get("rule_value"), nums.get("rule_unit"), other_quote)
    if other is None:
        return f"{NOTE} value is not in its verified quote"
    paper = value_in(
        nums.get("paper_value"), nums.get("paper_unit"), str(line.get("quote") or "")
    )
    if paper is None:
        return f"{NOTE} not compared by code, the paper value is not in the paper's verified quote"
    op = str(nums.get("operator") or "").strip()
    if not other.get("op"):
        if op not in OPS:
            return f"{NOTE} not compared by code, no comparison was given"
        other = {**other, "op": op}
    got = CN.compare_quoted(paper, other, other_quote)
    return _note_safe(
        f"{NOTE} compared by code ({got.get('result')}), {got.get('why') or ''}"
    )


def find_exact(quote: str, pages: dict[int, str], hint=None) -> int | None:
    """The given page that holds `quote` WORD FOR WORD (`verify.quote_in(loose=False)`: never the local model's loose match), the
    hinted page first: an AI wording is never shown in quotation marks as another paper's text."""
    from .verify import quote_in

    order = ([hint] if hint in pages else []) + [n for n in sorted(pages) if n != hint]
    return next((n for n in order if quote_in(quote, pages[n], loose=False)), None)


def cite(line: dict, other: dict | None, listed: Listed | None, nums=None) -> None:
    """Code's part for a comment that names a listed paper: the quote looked for on that paper's given pages; found: the comment
    cites the paper, its page and the quote, and the line names the paper (`named_books`); not found or not a paper of this run:
    said in the team note, never cited. The AI's label is never changed."""
    if not other or listed is None:
        return
    p = listed.by_alias(other.get("paper"))
    notes: list[str] = []
    if p is None:
        notes.append(NOTE_UNKNOWN)
    else:
        named = [b for b in line.get("named_books") or [] if isinstance(b, dict)]
        if not any(str(b.get("id")) == p.doc_id for b in named):
            named.append({"id": p.doc_id, "name": p.name})
        line["named_books"] = named
        quote = other.get("quote") or ""
        page = find_exact(quote, p.pages, other.get("page")) if quote else None
        if page is None:
            p.unverified += 1
            notes.append(NOTE_NOT_FOUND)
        else:
            p.cited += 1
            notes.append(NOTE_VERIFIED)
            line["comment"] = (
                str(line.get("comment") or "").rstrip()
                + f' Compared with {p.name}, page {page}: "{quote}".'
            ).strip()
            if cmp_ := _compare_note(line, nums, quote):
                notes.append(cmp_)
        notes += _fact_notes(line, other, listed, p, page)
    line["code"] = "; ".join(x for x in (*notes, line.get("code")) if x)


def _fact_notes(line: dict, other: dict, listed: Listed, p: Paper, page) -> list[str]:
    """Code's flags on a comment the AI rests on a drawing fact (`tag_cross.check_fact`, `revision_note`): team notes only."""
    if not other.get("fact") or listed.facts is None:
        return []
    comment = str(line.get("comment") or "")
    fact = listed.facts.by_id(other["fact"])
    notes = tag_cross.check_fact(
        fact, p.doc_id, page if page is not None else other.get("page"), comment
    )
    rev = tag_cross.revision_note(listed.facts.drawings.get(p.doc_id), comment)
    return [_note_safe(x) for x in (*notes, rev) if x]


# ------------------------------------------------------------------ the page


def summary(record) -> dict | None:
    """{"listed", "used", "cited", "sentence"} of a run's record; None for a run without one (an older run, or the switch off)."""
    rows = (
        [r for r in record or [] if isinstance(r, dict)]
        if isinstance(record, list)
        else []
    )
    if not rows:
        return None
    used = [r for r in rows if r.get("status") == USED]
    cited = sum(int(r.get("comments") or 0) for r in used)
    m, n = len(rows), len(used)
    sentence = (
        f"Other papers listed before the start (not counting rule books, which are counted apart): {n} of {m} {'was' if n == 1 else 'were'} given to the reviewer"
        f"; {cited} comment{'' if cited == 1 else 's'} cite{'s' if cited == 1 else ''} one of them, each with a quote code found word for word on the page (a quote code did not find was not cited)."
    )
    calls = max((int(r.get("requests") or 0) for r in used), default=0)
    if calls:  # what was really sent: the papers go again with every writer and checking-engineer request
        chars = sum(int(r.get("chars_sent") or 0) for r in used)
        sentence += f" Their pages went with {calls} request{'' if calls == 1 else 's'}: {chars:,} characters in all."
    return {
        "listed": m,
        "used": n,
        "cited": cited,
        "requests": calls,
        "sentence": sentence,
    }


#: What the page says instead of a listed paper's name when the viewer may not open it (rule 5).
HIDDEN_PAPER_WORDS = "a paper you may not open"


def view_of(conn, run: dict, scope) -> dict | None:
    """The page's `listed_papers`: `summary` plus each paper with its status and reason. A paper the viewer may not open (or no
    longer held) is counted, never named (rule 5). None for a run without the record (an older run, or the switch off)."""
    record = run.get("listed_papers")
    out = summary(record)
    if out is None:
        return None
    papers = []
    for r in (x for x in record if isinstance(x, dict)):
        doc_id = str(r.get("id") or "")
        row = (
            conn.execute(
                "SELECT filename FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()
            if doc_id
            else None
        )
        hidden = row is None or (scope is not None and not scope.may_read(doc_id))
        papers.append({
            "name": HIDDEN_PAPER_WORDS if hidden else str(r.get("name") or ""),
            "title": None if hidden else str(row["filename"] or ""),
            "status": str(r.get("status") or ""), "reason": str(r.get("reason") or ""),
            "pages_given": r.get("pages_given"), "pages_held": r.get("pages_held"),
            "pages_how": HOW_WORDS.get(str(r.get("pages_how") or ""), "") if r.get("status") == USED else "",
            "not_read": not_read_words(HIDDEN_PAPER_WORDS if hidden else str(r.get("name") or ""), r.get("pages_given"), r.get("pages_held")) if r.get("status") == USED else "",
            "comments": r.get("comments"), "quotes_not_found": r.get("quotes_not_found"),
            "code": str(r.get("code") or ""),  # team only, for the team file's note
        })  # fmt: skip
    return {**out, "papers": papers}


def hidden_comment(row: dict) -> str:
    """The comment a viewer who may not open the other paper sees on a cross-document line (rule 5): a listed paper's own fixed
    words for a line citing one (the WHOLE comment is hidden: the AI's sentence can carry the paper's values, clauses, tags or
    title, and no word check can prove it clear), else the check by tag's, unchanged (`tag_cross.HIDDEN_COMMENT`)."""
    note = str(row.get("code_note") or "")
    return HIDDEN_COMMENT if note.startswith(NOTE) else tag_cross.HIDDEN_COMMENT


def view_entry(conn, run: dict, scope) -> dict:
    """{"listed_papers": ...} for the page, or {} for a run without the record (the switch off, an older run): the page as before."""
    got = view_of(conn, run, scope)
    return {} if got is None else {"listed_papers": got}


def used_ids(record) -> list[str]:
    """The ids of the listed papers a run gave to the reviewer ([] for a run without the record)."""
    rows = record if isinstance(record, list) else []
    return [
        str(r["id"])
        for r in rows
        if isinstance(r, dict) and r.get("status") == USED and r.get("id")
    ]
