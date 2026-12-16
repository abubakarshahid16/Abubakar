"""THE FOCUSED REVIEW'S REQUESTS IN GROUPS OF CHECKLIST ITEMS (16 Dec 2026, connected Claude app lane only).

On the app's lane a checklist may hold hundreds of items (`mcp_sizes.all_subjects`: every subject of a chosen rule book). The
writer, the checking engineer and the item sweep (`focused`, `focused_items`) give the AI the rules of the items with the paper
part; with every item in one request, a long checklist and a long paper part would pass the app's context, and the checking
engineer's status row for every item would pass its answer room. So on the lane the items are asked in GROUPS, in checklist
order: each request carries the same paper part and at most `ITEMS_MOST` items, and its whole text stays near `REQUEST_CHARS`.
No item is dropped or asked twice: the groups are a partition of the items (`groups`), checked by `asked`.

Off the lane there is ONE group holding every item, and `view` returns the material itself: every request is byte for byte as
before (the Claude API and the local model).

Each request's room is measured just before it is asked (the comments and findings earlier requests added count). A group's
checking engineer is shown, and may challenge, only the comments on its own items (the first group also those on no item, the
generic checks and the writer's observations); a challenge named twice is kept once (`dedupe`), and the resolution decides at
most `RESOLVE_MOST` challenges a request (`resolve`). A request may pass `REQUEST_CHARS` only when the paper part and the
findings alone leave less than `RULES_FLOOR` for the rules.

A failed group is never silent: a failed step in the run record (`failed`); a writer's or checker's failed group does not stop
the run, its items are left to the other requests and the item sweep; an item the sweep cannot judge either is a "not judged"
line on All points (`focused_items.not_judged_lines`), as before.
"""

from __future__ import annotations

from .mcp_sizes import on

#: The observation step's own step name: its answer is {"observations": [...]}, not the checker's (`prompts.ANSWER_KEYS`).
STEP_OBSERVE = "aim_check_observations"
#: The most characters of one request (the paper part, the rules of the group, the books, the comments and the task).
REQUEST_CHARS = 200_000
#: The most checklist items in one request: the checking engineer writes a status row for each (about 25 tokens a row) inside
#: its 16,000-token answer, with its comments.
ITEMS_MOST = 150
#: Room kept for the task's own words and the books.
TASK_ROOM = 20_000
#: The least room for the rules of one group, even beside a paper part that leaves less (the request then runs longer).
RULES_FLOOR = 30_000
#: Said in a request of a group after the first: the generic checks and the writer's observations are asked in the first only.
GENERIC_ELSEWHERE = (
    "(asked in another request of this check: report only the items below)"
)
GROUP_LINE = (
    " THE RULES of this request are group %(g)d of this review's checklist items, asked in several requests with the same "
    "pages; judge only these items, and challenge only the comments shown."
)
#: The most challenges one resolution request decides (its answer room is `focused.RESOLVE_MAX_TOKENS`).
RESOLVE_MOST = 30


def item_chars(m: dict, i: str) -> int:
    """One item's characters in a request: its rule row and its coverage row (the checking engineer is shown both)."""
    from .focused import _coverage_text, _rules_text

    one = {**m, "items": {i: m["items"][i]}}
    return len(_rules_text(one)) + len(_coverage_text(one)) + 2


def _take(m: dict, left: list[str], fixed: int) -> dict:
    """The next group from `left` (checklist order): as many items as fit beside `fixed` characters, at most `ITEMS_MOST`, at
    least one."""
    room = max(REQUEST_CHARS - fixed - TASK_ROOM, RULES_FLOOR)
    cur: dict = {}
    size = 0
    for i in left:
        n = item_chars(m, i)
        if cur and (size + n > room or len(cur) >= ITEMS_MOST):
            break
        cur[i] = m["items"][i]
        size += n
    return cur


def ask_groups(m: dict, fixed):
    """(group number, items, line) for each request, the group's room measured just before it is asked (`fixed()`: the paper
    part, the listed papers, the comments and the earlier findings AS THEY ARE NOW, so what earlier requests added counts). Off
    the lane ONE request with the material's own item dict and no line (as before). The groups asked are checked to be the items,
    each once, in order (when every group was asked)."""
    if not on():
        yield 0, m["items"], ""
        return
    left, done, g = list(m["items"]), [], 0
    while left or g == 0:
        items = _take(m, left, fixed())
        left = left[len(items) :]
        done += list(items)
        yield g, items, (GROUP_LINE % {"g": g + 1} if left or g else "")
        g += 1
    asked(m["items"], [dict.fromkeys(done)])


def groups(m: dict, fixed_chars: int) -> list[dict]:
    """Every group at once, for a fixed room (the measure in the tests)."""
    return [items for _g, items, _l in ask_groups(m, lambda: fixed_chars)]


def asked(items: dict, parts: list[dict]) -> None:
    """Every item in exactly one group, in order (raises otherwise: a grouping fault must never drop or repeat an item)."""
    flat = [i for g in parts for i in g]
    if flat != list(items):
        raise ValueError(
            f"item groups do not cover the items: {len(flat)} asked of {len(items)}"
        )


def view(m: dict, items: dict) -> dict:
    """The material of one group (off the lane: the material itself, unchanged)."""
    return m if items is m["items"] else {**m, "items": items}


def comments_for(comments: list[dict], m: dict, items: dict, first: bool) -> list[dict]:
    """The comments a group's checking engineer is shown (and may challenge or bar-check): those whose basis cites an item of its
    group; the first group also those citing no checklist item of this review. Off the lane: every comment (as before)."""
    if not on():
        return comments
    from .focused_items import cited

    return [
        c for c in comments if (cited(c, m) & set(items)) or (first and not cited(c, m))
    ]


def in_groups(held: list[dict]) -> list[dict]:
    """The writer's observations a checking-engineer request answers: off the lane every one (as before); on the lane none (they
    are asked in their own step after the groups, `observations`)."""
    return [] if on() else held


def note_unchecked(failed: dict, checked: set, note) -> None:
    """A comment shown to a failed group and checked by no other: noted not checked, once (`note`: `focused._not_checked`)."""
    for cid, (c, code) in failed.items():
        if cid not in checked:
            note([c], code)


OBS_MOST = 30
OBS_TASK = """TASK - YOU ARE THE CHECKING ENGINEER. %(part)s
THE PAPER: %(identity)s

The writer kept the comments below off the author's sheet as OBSERVATIONS. THE RULES they cite:
%(rules)s

THE OBSERVATIONS:
%(comments)s

%(ask)s
Reply with ONE JSON object only: {"observations": [<observation answer>, ...]}
"""


def _obs_batches(
    paper, parts, m: dict, held: list[dict]
) -> list[tuple[int, list[dict]]]:
    """(part, observations) batches: each observation in the first part that holds its page (else the first part), at most
    `OBS_MOST` a batch and within the request size; checked: every observation in exactly one batch."""
    from .focused import _dumps, _shown_comment

    by_part: dict[int, list[dict]] = {}
    for c in held:
        k = next((k for k, win in enumerate(parts) if c.get("page") in win), 0)
        by_part.setdefault(k, []).append(c)
    out = []
    for k, cs in sorted(by_part.items()):
        room = max(
            REQUEST_CHARS - fixed_chars(paper, parts, k, m) - TASK_ROOM, RULES_FLOOR
        )
        cur, size = [], 0
        for c in cs:
            n = len(_dumps(_shown_comment(c))) + sum(
                item_chars(m, i) for i in _cites(c, m)
            )
            if cur and (len(cur) >= OBS_MOST or size + n > room):
                out.append((k, cur))
                cur, size = [], 0
            cur.append(c)
            size += n
        out.append((k, cur))
    ids = [c["id"] for _k, b in out for c in b]
    if sorted(ids) != sorted(c["id"] for c in held) or len(set(ids)) != len(ids):
        raise ValueError("observation batches do not cover the observations")
    return out


def _cites(c: dict, m: dict) -> list[str]:
    from .focused_items import cited

    return [i for i in m["items"] if i in cited(c, m)]


def observations(
    state, mdl, paper, m: dict, parts, held: list[dict], lead: str, cancelled=None
) -> None:
    """On the app's lane only: the writer's observations answered in their own step, after every checker group: each batch shows
    the observation comments themselves, the rules of the items they cite and the paper part of their page. An answer counts only
    for an observation of its own batch (by id, `comment_bar.record_answers`). A failed or stopped batch, and an observation its
    batch left unanswered, is marked failed (`comment_bar.failed`: it stays held and is listed), never issued unchecked."""
    if not on() or not held:
        return
    from . import comment_bar as CB
    from . import faults
    from . import focused as F
    from . import focused_prompts as FP
    from .engine import StepFailed

    bad = 0
    for k, batch in _obs_batches(paper, parts, m, held):
        if state.stop_reason or F._stopped(state, cancelled):
            CB.failed(batch)
            continue
        ask = FP.OBS_CHECK.replace("5. ", "", 1) % {
            "ids": ", ".join(c["id"] for c in batch)
        }
        prompt = OBS_TASK % {
            "part": F._part_line(paper, parts, k), "identity": F._identity(state),
            "rules": F._rules_text({**m, "items": {i: m["items"][i] for c in batch for i in _cites(c, m)}}),
            "comments": "\n".join(F._dumps(F._shown_comment(c)) for c in batch), "ask": ask,
        }  # fmt: skip
        try:
            out = F._ask(mdl, STEP_OBSERVE, lead, F._cached(paper, parts, k) + F._listed_in(m), prompt, m["carries"], F.CHECK_MAX_TOKENS)  # fmt: skip
        except StepFailed as exc:
            if exc.stops_run:
                state.stop(str(exc))
            faults.record(
                STEP_OBSERVE,
                "the writer's observations",
                f"{len(batch)} observations not answered: {F._code(exc)}",
            )
            CB.failed(batch)
            continue
        bad += CB.record_answers(
            *F._rows(out, "observations"), batch, "checker", F.safe
        )
        CB.failed(
            [c for c in batch if "obs_answer" not in c]
        )  # left unanswered: stays held, listed
    F._unread(STEP_OBSERVE, "checking engineer (observations)", bad)


def dedupe(challenges: list[dict]) -> list[dict]:
    """On the lane: one challenge per (comment, action, merge target), the first kept (several groups or parts may name the same
    comment); code's re-base requests are all kept. Off the lane: the list itself (as before)."""
    if not on():
        return challenges
    seen, out = set(), []
    for ch in challenges:
        basis = tuple(sorted((ch.get("basis") or {}).items()))
        key = (ch.get("id"), ch.get("action"), ch.get("merge_with"), basis)
        if ch.get("by_code") or key not in seen:
            seen.add(key)
            out.append(ch)
    return out


def resolve(resolve_one, state, mdl, paper, m, comments, challenges, lead, cancelled):
    """{challenge number: decision}: off the lane one request (as before); on the lane at most `RESOLVE_MOST` challenges a request
    (numbered as in the whole list), the checking engineer's observations answered in the first request only."""
    if not on() or len(challenges) <= RESOLVE_MOST:
        return resolve_one(state, mdl, paper, m, comments, challenges, lead, cancelled)
    got: dict[int, dict] = {}
    for o in range(0, len(challenges), RESOLVE_MOST):
        part = resolve_one(
            state,
            mdl,
            paper,
            m,
            comments,
            challenges[o : o + RESOLVE_MOST],
            lead,
            cancelled,
            observe=o == 0,
        )
        size = len(challenges[o : o + RESOLVE_MOST])
        got.update(
            {n + o: d for n, d in part.items() if isinstance(n, int) and 1 <= n <= size}
        )  # never onto another batch
    return got


def fixed_chars(paper, parts, k: int, m: dict, extra: str = "") -> int:
    """The characters of a request that do not depend on the group: the paper part, the listed papers' block, `extra` (comments)."""
    from .focused import _cached
    from .listed_papers import block

    return (
        len(_cached(paper, parts, k)) + len(block(m.get("listed")) or "") + len(extra)
    )


def failed(g: int, items: dict, code: str, step: str) -> None:
    """A failed request of one group (on the lane, the run goes on): a failed step in the run record (counts only); its items are
    left for the checking engineer's other requests and the item sweep (an item none of them judges is a "not judged" line)."""
    from . import faults

    faults.record(
        step,
        f"checklist items, group {g + 1}",
        f"{len(items)} items not judged by this request: {code}",
    )
