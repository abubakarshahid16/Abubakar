"""THE SIZES OF A REVIEW THE CONNECTED CLAUDE APP ANSWERS (MCP lane, USD 0). Restrictions inventory of 6 Dec 2026, rows 4, 5,
9, 14 and "rest": the sizes below were set for the paid Claude API (cost per character) and also held on the MCP lane, where a
step costs nothing. On that lane only they are raised; the Claude API and the local model keep every earlier size, so their
prompts are byte for byte as before.

THE LANE is the one the code already marks: a run inside `host_model.host_run()` (the job raises it for a review whose model is
the connected Claude app; the judge's threads copy the context, so they see it too). Nothing here opens a lane, asks a gate or
touches a money cap: the send gate (`host_model.gate_refusal`) still decides every step.

WHAT CHANGES on the lane, and why each stays under the app's own step time (`aim_mcp_host_timeout_seconds`, 1,200 s):
  * the checklist reads a big rule book in more batches (`material`): the tagged rules first, then by the subjects the tagged
    rules share, then by page, until the book's rules are covered or `BOOK` characters are read. A batch stays `BATCH_CHARS`
    (50,000): measured on the live run records of 6 Dec 2026, one such step took 31 s (median) and 57 s at most, far under the
    timeout; more material means MORE steps, never a larger one. The attack is asked in parts of the same size (`attack_parts`).
  * the judge gets the whole clause (`clause_text`, up to `CLAUSE_CHARS`), not a window of about 1,350 characters;
  * every picture page of the paper is read (`figure_pages`, at most `PICTURE_PAGES` as a guard), with a time note;
  * every place an item fails is listed in its one comment (`places`), and the judge is asked for every place;
  * more knowledge items where a book is not held (`checklist.s3_knowledge`).
  * every chosen rule book offers every subject to the checklist, not S2's short subject list (`checklist.all_subjects`).
Every cut that remains is stated in the run ("N of M read", `say_read_in_part`).
"""

from __future__ import annotations

#: The checklist material on the lane (characters): all books, one book's rules, one no-rule book's pages, one rule's text.
#: A book of about 4,000 stored rules (the largest held, at about 210 characters a rule) is read whole: about 20 batches of
#: about 30 s each on the app, and each batch's items are judged later (about 30 items a batch, 8 to a judge step of about
#: 30 s), so such a first review runs about an hour; the checklist is saved and reused for the type.
MATERIAL = 2_000_000
BOOK = 1_000_000
TEXT_BOOK = 150_000
RULE_CHARS = 3_000
#: The contract parts of ONE contractor paper the app reads (`contract_reqs.kept`): every part that applies, in order, while their
#: text (each at most TEXT_BOOK) stays within MATERIAL; this count is only a guard (the Claude API and the local model keep six).
CONTRACT_PARTS = 40
_SIZES = {
    "material": MATERIAL,
    "book": BOOK,
    "text_book": TEXT_BOOK,
    "rule": RULE_CHARS,
    "contract_parts": CONTRACT_PARTS,
}
#: An attack whose prompt would pass this many characters is asked in parts, one per material batch (`attack_parts`). Below it
#: the attack is one call, as on the Claude API.
ATTACK_ONE_CALL = 200_000
#: The longest clause text the judge is given (as `agentic_rag.CLAUSE_CHARS`).
CLAUSE_CHARS = 6_000
#: A guard on the picture pages of ONE review (a 2,000-page scan would take hours): past it, each page is named as not read.
PICTURE_PAGES = 400
#: Seconds one picture page took the connected app, measured on the live run records of 6 Dec 2026 (median 5.6 s, slowest 11 s):
#: the plan's time note says "about", never a promise.
SECONDS_PER_PICTURE = 10
#: Knowledge items where a book is not held: at most this many in all, and this many per standard not held.
KNOWLEDGE_MOST, KNOWLEDGE_PER_BOOK = 100, 12
#: The step a cut of the checklist material is stated under in the run (`faults.NOT_APPLIED_WORDS`).
CUT_STEP = "aim_material_cut"


def on() -> bool:
    """True inside a review the connected Claude app answers."""
    from .host_model import in_host_run

    return in_host_run()


def size(value: int, name: str, lane: bool | None = None) -> int:
    """`value` (the method's constant) off the lane; the lane's own size on it. `lane` given: that lane (the plan, which runs
    before the run and knows its lane from the plan's own AI review part), else the run's own (`on`)."""
    return _SIZES[name] if (on() if lane is None else lane) else value


def all_subjects() -> bool:
    """True on the lane: every chosen book offers EVERY subject to the checklist (`checklist._chosen`), as on the local model. S2's
    subject list was a cut of paid characters; the catalog shows a book's six most common subjects only, and the library's
    subjects are nearly one per rule (233 subjects for 297 rules of one governing book), so a list of five subjects offered five
    rules of a book the paper must meet. The Claude API keeps S2's list (its prompts are main's, byte for byte)."""
    return on()


#: The mark of a checklist built on the lane with every subject (`checklist.build`): never reused off the lane.
ALL_SUBJECTS = "all_subjects"


def narrowed(saved) -> bool:
    """True when a saved checklist is NOT reused by this run (`engine._saved_current`): on the lane, one a book of which was read
    by S2's subject list (the next lane review builds it once with every subject; one read whole is reused); off the lane, one
    the lane built with every subject (the Claude API and the local model keep their own, asked in one request)."""
    if not isinstance(saved, dict):
        return False
    if not all_subjects():
        return bool(saved.get(ALL_SUBJECTS))
    return any(isinstance(b, dict) and b.get("chosen_subjects", "all") != "all" for b in saved.get("books") or [])  # fmt: skip


def knowledge(most: int, per_book: int) -> tuple[int, int]:
    """(the most knowledge items, items per standard not held): the lane's on it, the method's off it."""
    return (KNOWLEDGE_MOST, KNOWLEDGE_PER_BOOK) if on() else (most, per_book)


def read_in_part(stats) -> list[str]:
    """One phrase per rule book the checklist read in part: "<book>: 216 of 3,899 rules read" (pages for a book with no stored
    rules; "N rules shown cut at C characters" when a rule's text was cut). Identifiers only, never a rule's words."""
    out = []
    for s in stats if isinstance(stats, list) else []:
        if not isinstance(s, dict):
            continue
        name = str(s.get("identifier") or s.get("alias") or "a rule book")
        if s.get("cut") and "rules_total" in s:
            out.append(
                f"{name}: {int(s.get('rules_offered') or 0):,} of {int(s['rules_total']):,} rules read"
            )
        elif s.get("cut") and "pages_total" in s:
            out.append(
                f"{name}: {int(s.get('pages_offered') or 0):,} of {int(s['pages_total']):,} pages read"
            )
        if s.get("rules_text_cut"):
            out.append(
                f"{name}: {int(s['rules_text_cut']):,} rule(s) shown cut at {int(s.get('rule_chars') or 0):,} characters"
            )
    return out


def say_read_in_part(checklist) -> None:
    """The run states every remaining cut of the checklist's rule books (a built checklist and a saved one alike): one row of
    the run's calls, no model, no cost (`faults.record`), shown in plain words on the run page and the team file."""
    from . import faults

    said = read_in_part((checklist or {}).get("material"))
    if said:
        # the rule books' names stay in the run record; the app log gets the count only
        faults.record(
            CUT_STEP,
            "reading the rule books whole",
            "; ".join(said),
            logged=f"{len(said)} cut(s)",
        )


def picture_minutes(pages: int) -> str:
    """The plan's honest time note for `pages` picture pages."""
    if pages <= 0:
        return ""
    minutes = max(1, round(pages * SECONDS_PER_PICTURE / 60))
    return (
        f" Reading them takes about {minutes} minute{'s' if minutes > 1 else ''} (about {SECONDS_PER_PICTURE} seconds a page "
        "on earlier reviews; a slow answer takes longer)."
    )
