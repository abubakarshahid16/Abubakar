"""THE PAGE PASS OF THE FOCUSED REVIEW (16 Dec 2026). Measured on the six papers of release f030e9b9 (stored runs, no answer keys):
106 of 225 text pages ended with no line at all, almost all in the long papers (a job specification of 84 pages: 42; a procedure of
69 pages: 43) and in the two papers that hold no rule book. The writer reads the whole paper but writes only the problems it
sees; the checking engineer sweeps the checklist, which is written for the paper's TYPE and names none of its pages. A page no
comment reached was therefore never looked at on its own, and nothing said so.

On the connected Claude app's lane (`mcp_sizes.on`, USD 0), after the checking engineer and its item sweep, the pages no writer's
or checker's comment names are given back to the AI as the checking engineer (`aim_check`, its own gates and words), in batches
of whole pages (`PAGE_CHARS` a request), with the run's books and as many of its rules as fit. It writes a comment for every real
problem (the writer's rules: engineering knowledge where no rule is held, a clarification where a value is missing; never a
compliance comment) and reports EVERY page: raised, nothing to raise (with what the page holds), or cannot read. Then each such
page ends with a line on All points (`lines`):

  * a comment the pass wrote (an "E" comment, noted "added by the page pass"), decided by code like every comment;
  * "read by the AI, nothing to raise": one line for the page, AI opinion, the observation note (kept on All points, never sent);
  * otherwise "not reviewed (<why>)": a Question, not judged (never sent) - the request failed, the review stopped, or the page
    was not reported. Never silent.

Off the lane nothing is asked (every request as before, byte for byte); the run record says how many pages no comment reached and
that the pass runs on the connected Claude app only (`record`). The page counts are counts only: no page text is logged.
"""

from __future__ import annotations

import json

from .mcp_sizes import on

#: The page text of one request (characters); a page longer than this goes alone.
PAGE_CHARS = 120_000
#: The page pass's own step name: its answer is {"comments": [...], "pages": [...]}, not the checker's (`prompts.ANSWER_KEYS`).
STEP = "aim_check_pages"
COVERAGE_STEP = "aim_page_coverage"  # code's row in the run record: the counts
RAISED, NOTHING, CANNOT = "raised", "nothing to raise", "cannot read"
STATUSES = (RAISED, NOTHING, CANNOT)
ADDED = "added by the page pass"
NOTHING_NOTE = "page read by the AI, nothing to raise"
FAILED = "the page pass request failed"
STOPPED = "the review stopped before the page pass"
NOT_REPORTED = "the page pass did not report this page"
MOVED = "the comment that named it quotes another page"
RAISED_NO_COMMENT = "reported raised, but no comment names this page"
LANE_ONLY = "the page pass runs on the connected Claude app only"
ID = "PG"

PAGE_TASK = """TASK - YOU ARE THE CHECKING ENGINEER. Above are pages %(pages)s of the paper. The review so far wrote NO comment on
these pages.
THE PAPER: %(identity)s

THE RULE BOOKS of this review:
%(books)s

SOME RULES held for this paper (%(shown)s of %(total)s; rule id, book alias, clause, the rule's words):
%(rules)s

%(basis_rule)s
%(bar)s
Read EACH page above completely, as a senior engineer of the client, against the rules above, the governing codes and good
engineering practice. Write a comment for every real problem: an error, a wrong or physically implausible value (show the
arithmetic in "numbers"), an inconsistency with another page, a requirement not met, missing information that matters at this
stage (all blank, "by vendor" or "to be advised" entries of one kind in ONE comment, as a clarification), or a genuine question.
A finding that rests on no rule above is "engineering knowledge". Do NOT write a comment to say something complies. Every quote
is copied exactly from the page you name.
Then report EVERY page above once: {"page": <page number>, "status": "raised" | "nothing to raise" | "cannot read",
"why": "<one short sentence: what the page holds, or why it cannot be read>"}.

Reply with ONE JSON object only: {"comments": [<comment>, ...], "pages": [<page row>, ...]} where each comment is
%(shape)s
"""


def _dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


def uncovered(paper, comments: list[dict]) -> list[int]:
    """The paper's pages that hold text and that no comment (writer's or checker's, standing or taken off) names, in order."""
    named = {c.get("page") for c in comments}
    return [
        p
        for p in sorted(paper.pages)
        if str(paper.pages[p] or "").strip() and p not in named
    ]


def batches(paper, pages: list[int]) -> list[list[int]]:
    """Whole pages, in order, at most `PAGE_CHARS` of text a batch (a longer page alone)."""
    out: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for p in pages:
        n = len(paper.pages[p] or "")
        if cur and size + n > PAGE_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(p)
        size += n
    return out + ([cur] if cur else [])


def run(state, mdl, paper, m: dict, comments: list[dict], lead: str, start: int, cancelled=None) -> tuple[list[dict], dict]:  # fmt: skip
    """(the comments the pass wrote, E ids from `start` + 1; {page: (status, why)} for every page it was given). Off the lane:
    ([], {}) and nothing is asked."""
    if not on():
        return [], {}
    from . import faults
    from . import focused as F
    from . import focused_groups as FG
    from . import focused_items as FI
    from . import focused_prompts as FP
    from .engine import StepFailed
    from .steps import paper_block

    adds: list[dict] = []
    status: dict[int, tuple[str, str]] = {}
    bad = 0
    for batch in batches(paper, uncovered(paper, comments)):
        if F._stopped(state, cancelled):
            status.update(dict.fromkeys(batch, (CANNOT, STOPPED)))
            continue
        cached = paper_block(paper, batch)
        rules = FG._take(m, list(m["items"]), len(cached)) if m["items"] else {}
        prompt = PAGE_TASK % {
            "pages": ", ".join(str(p) for p in batch), "identity": F._identity(state), "books": F._books_text(m),
            "shown": len(rules), "total": len(m["items"]), "rules": F._rules_text({**m, "items": rules}),
            "basis_rule": FP.BASIS_RULE, "bar": FI._bar(), "shape": FP.shape(),
        }  # fmt: skip
        try:
            out = F._ask(
                mdl,
                STEP,
                lead,
                cached,
                prompt,
                m["carries"],
                F.CHECK_MAX_TOKENS,
            )
        except StepFailed as exc:
            if exc.stops_run:
                state.stop(str(exc))
            faults.record(
                STEP,
                "the page pass",
                f"{len(batch)} pages not reviewed: {F._code(exc)}",
            )
            status.update(dict.fromkeys(batch, (CANNOT, FAILED)))
            continue
        new, n = F._comments(out, "E", start + len(adds), "comments")
        for c in new:
            c["notes"].append(ADDED)
        adds += new
        bad += n + _pages(out, batch, status, F.safe)
        for p in batch:  # a page the answer did not report: said, never silent
            status.setdefault(p, (CANNOT, NOT_REPORTED))
    F._unread(STEP, "page pass", bad)
    return adds, status


def _pages(out, batch: list[int], status: dict, safe) -> int:
    """The page rows of one answer into `status` (only pages of its own batch); returns the rows that could not be read."""
    rows = out.get("pages") if isinstance(out, dict) else None
    if not isinstance(rows, list):
        return 0 if rows in (None, "") else 1
    bad = 0
    for row in rows:
        page = row.get("page") if isinstance(row, dict) else None
        page = int(page) if isinstance(page, str) and page.strip().isdigit() else page
        st = (
            str(row.get("status") or "").strip().lower()
            if isinstance(row, dict)
            else ""
        )
        if page not in batch or st not in STATUSES:
            bad += 1
            continue
        status.setdefault(page, (st, safe(row.get("why") or "no reason given")[:160]))
    return bad


def _text_pages(paper) -> list[int]:
    return [p for p in sorted(paper.pages) if str(paper.pages[p] or "").strip()]


def _all_pages(paper) -> set[int]:
    """The paper's distinct pages, each once: the read pages and the pages the unread list names ("page 7", or its "page")."""
    import re

    got = set(paper.pages)
    for i in getattr(paper, "unread", None) or []:
        page = i.get("page") if isinstance(i, dict) else None
        hit = (
            re.fullmatch(r"page (\d+)", str(i.get("where") or ""))
            if isinstance(i, dict)
            else None
        )
        got |= (
            {page} if isinstance(page, int) else {int(hit.group(1))} if hit else set()
        )
    return got


def lines(paper, status: dict, decided: list[dict], m: dict) -> list[dict]:
    """On the lane, one line on All points for each text page that no DECIDED line sits on (its page as code found the quote,
    which may differ from the page the AI named): "read by the AI, nothing to raise" (AI opinion, observation note: never sent),
    else "not reviewed (<why>)" (Question, not judged: never sent). A page the pass was not given because a comment named it,
    whose quote code then found on another page, is "not reviewed" too: never silent. Off the lane: none."""
    from . import OBSERVATION
    from . import steps as S

    if not on():
        return []
    named = {ln.get("page") for ln in decided}
    out = []
    for p in _text_pages(paper):
        if p in named:
            continue
        st, why = status.get(p, (CANNOT, MOVED))
        it = {
            "id": f"{ID}{p:03d}",
            "clause": "",
            "source": S.KNOWLEDGE,
            "topic": f"page {p}",
            "named_books": [],
        }
        if st == NOTHING:
            line = S._decide(it, None, paper, m["books"], "")
            line.update(label="AI opinion", comment=f"Page {p}: read by the AI, nothing to raise ({why}).",
                        code=f"{OBSERVATION}: {NOTHING_NOTE}")  # fmt: skip
        else:
            why = RAISED_NO_COMMENT if st == RAISED else why
            line = S._decide(
                it, None, paper, m["books"], f"page {p} not reviewed - {why}"
            )
        line.update(page=p, book_document_id=None, finding_no=1)
        line["producer"] = "page pass" if st == NOTHING else "code"  # the issue record
        out.append(line)
    return out


def record(meter, paper, decided: list[dict], status: dict) -> dict[str, int]:
    """The page account in the run record (counts only), with its boundary: the text pages of the paper; the pages without text
    (pictures, unread pages) are not in this pass. A page counts as having a line by the DECIDED line's page. Off the lane it
    says how many text pages no line reached, and why."""
    from .engine import CallRecord

    named = {
        ln.get("page")
        for ln in decided
        if not str(ln.get("item_id") or "").startswith(ID)
    }  # the pass's own lines apart
    text = _text_pages(paper)
    total = len(_all_pages(paper))
    no_text = total - len(text)
    left = [p for p in text if p not in named]
    got = {"pages": len(text), "with a line": len(text) - len(left)}
    if on():
        got["read, nothing to raise"] = sum(
            1 for p in left if status.get(p, ("",))[0] == NOTHING
        )
        got["not reviewed"] = len(left) - got["read, nothing to raise"]
    else:
        got["no line"] = len(left)
    head = f"{len(text)} of {total} pages hold text; {no_text} without text (pictures, unread) not in this pass"
    note = (
        head
        + "; "
        + "; ".join(f"{k} {v}" for k, v in got.items())
        + ("" if on() else f" ({LANE_ONLY})")
    )
    meter.calls.append(
        CallRecord(
            step=COVERAGE_STEP, model="code", prompt_chars=0, code="coverage", note=note
        )
    )
    return got
