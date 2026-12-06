"""THE ATTACK ON A BIG CHECKLIST, IN PARTS (MCP lane only, `mcp_sizes`). On the Claude API the attack is one call with all the
material, as before. On the MCP lane the material may be several times larger (a big rule book read in batches): one call with
all of it would be a step of hundreds of thousands of characters, handed to the connected app in dozens of parts and far past
what one answer can weigh. So when the attack's prompt would pass `mcp_sizes.ATTACK_ONE_CALL`, it is asked once per material
batch (the same batches the checklist was written from, `material._batches`, each about 50,000 characters): each part is shown
the items whose own rule rows are in it (`attack_local._own_rows`; an item with none, a knowledge item, goes with the first
part) and its batch of rules. The answers are joined and applied by the same code as one answer (`checklist.s3_attack`). A part
that fails is counted under "Steps that did not run", its items stay as the first engineer wrote them, and the checklist is not
saved for reuse (the attack log's "parts_failed"); a stop of the lane, or the run's Stop between parts, stops the run. Also the home of `attack_adds` (moved from `checklist`, which may not grow past its size limit).
"""

from __future__ import annotations

import json

from . import faults
from .engine import StepFailed
from .mcp_sizes import ATTACK_ONE_CALL, on

#: What each part's prompt adds (a part sees only its own items): the other parts' items exist, so no item is added twice.
PART_NOTE = (
    "\n\nTHIS IS PART %(k)d OF %(n)d of a big checklist's attack: the material above is one part of the rule books, and the "
    "items above are those that cite it (and the knowledge items, in part 1). The other parts' items exist already: add an "
    "item only for a requirement of THIS part's rules that no item above checks."
)


def ask(ask_one, rows: list[dict], shown: list[dict]) -> dict:
    """The attack's answer {"remove", "fix", "add"}: `ask_one(rows, shown, note)` once with everything, or, on the MCP lane when
    that prompt would pass ATTACK_ONE_CALL characters, once per material batch with that batch's items, the answers joined."""
    from .attack_local import _own_rows
    from .checklist import HELD
    from .material import _batches, _material_line

    total = sum(len(_material_line(r)) for r in rows) + sum(
        len(json.dumps(s, ensure_ascii=False)) for s in shown
    )
    if not on() or total <= ATTACK_ONE_CALL:
        return ask_one(rows, shown, "")
    parts = _batches(rows)
    where: dict[int, int] = {}
    for k, part in enumerate(parts):
        for r in part:
            where.setdefault(id(r), k)
    mine: list[list[dict]] = [[] for _ in parts]
    for s in shown:
        own = _own_rows(s, rows) if s.get("source") == HELD else []
        mine[min((where[id(r)] for r in own if id(r) in where), default=0)].append(s)
    got: dict = {"remove": [], "fix": [], "add": []}
    failed = 0
    for k, part in enumerate(parts):
        # a big checklist is many steps: the run's Stop ends it between them
        if faults.stop_asked():
            raise StepFailed("aim_attack: stop cancelled")
        try:
            out = ask_one(part, mine[k], PART_NOTE % {"k": k + 1, "n": len(parts)})
        except StepFailed as exc:
            if exc.stops_run:
                raise
            faults.record(
                "aim_attack_cut",
                "an attack part",
                f"the step failed: {str(exc).split(':', 1)[-1].strip()[:60]}",
            )
            failed += 1
            continue
        for key in ("remove", "fix", "add"):
            got[key] += list((out.get(key) if isinstance(out, dict) else None) or [])
    # a checklist an attack part failed on is never saved for reuse (`engine._lost_knowledge`): a later run builds it again
    return {**got, "parts_failed": failed} if failed else got


def not_saved() -> bool:
    """True, and said on the run page ("The checklist was not saved for reuse ..."): an attack part failed (`engine._lost_knowledge`)."""
    faults.record("aim_checklist_save", "saving the checklist", "an attack part failed")
    return True


def attack_adds(
    out: dict, n: int, by_id: dict, text, alias_to_book: dict, log: dict, most: int
) -> None:
    """The attack's new items: a held item only with its rule quote found on the book page; at most `most` knowledge items (the
    rest rejected and logged). Numbered after the `n` items already there."""
    from .checklist import HELD, _clean_item, check_rule_quote

    knowledge_added = 0
    for r in out.get("add") or []:
        if not isinstance(r, dict):
            continue
        it = _clean_item(r)
        if it["source"] == HELD and not check_rule_quote(text, it, alias_to_book):
            log["rejected"].append(
                {"topic": it["topic"], "why": "add: rule quote not found"}
            )
            continue
        if it["source"] != HELD:
            if knowledge_added >= most:
                log["rejected"].append(
                    {
                        "topic": it["topic"],
                        "why": f"add: over the cap of {most} knowledge items",
                    }
                )
                continue
            knowledge_added += 1
        n += 1
        it["id"] = f"C{n:03d}"
        it["added_by_attack"] = True
        by_id[it["id"]] = it
        log["added"].append({"id": it["id"], "why": str(r.get("why") or "")[:120]})
