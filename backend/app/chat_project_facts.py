"""W19 F2: CHAT USES THE PERSON-CONFIRMED PROJECT FACTS (`project_facts`).

A project fact (a work commencement date, an effective date, a notice to proceed ...) is a date a PERSON entered, kept apart from the
contract's own words. Before this module only the facts screen read them, so a chat asked for a programme answered "the start date is
not stated" while the owner had entered it.

WHAT A TURN GETS. The current (never superseded) DATE facts of every collection whose anchor document the person may read
(`project_facts.may_read_scope`: intersection, never union; classification is not access control). The scope document does not need
to be in the turn. A fact of a scope the person may not read gives nothing: no value, no kind, no id, not even a count (the
docstring of `project_facts.facts_for`: no hint that anything exists). The facts go to the model as ONE labelled block (`project_facts.prompt_block` plus how to use them) beside the
conversation, never merged into a passage or a document's text.

WHICH LANE. Facts are owner-entered dates, but each is scoped to a contract document, so this module treats them as content of that
document for the send gate:
  * the connected Claude app (MCP): the scope documents must be in the turn's readable set (`chat_continuation.app_readable`: grants
    now, less the block file) and are DECLARED to the send gate and consented for the app with the turn's other documents
    (`AppTurn.declare`), so the usage record lists them;
  * the local model: nothing leaves the machine; the scope documents are declared anyway (`claude_approved.carrying`), so a request
    that ever reached the Claude API would be refused for them, not sent;
  * the Claude API: NOT SENT. Rule 1 of CLAUDE.md gives chat on the Claude API document content only for the files a person picked
    for that request; a fact is not one of them. The turn says the facts were not sent (counted only).

WHEN. The intent step (`chat_continuation.decide`) decides whether a message is about dates where it runs: a Gantt chart or timeline,
or its own `about_dates` reading. Where no step ran (a first question, an Explain, the step failed or was not asked), the facts are
given whenever there are any: they are short and labelled, so giving them is cheap and safe. No word list decides.

DATES BY CODE. A cited passage that says "N calendar days from the <fact kind>" (the effective date, the work commencement date, the
notice to proceed, the contract award date) gets `project_facts.add_days(fact, N)`, labelled "calculated by code from the owner's
provisional date" (or the fact's own basis). Working days are never worked out without the contract's weekend days, which no fact
holds: such a passage is refused with that reason. A Gantt or timeline date equal to a fact or a calculated date that the cited
sources do not print is an owner assumption (`chat_gantt.date_status`), never "found in the source".

The way back: CHAT_PROJECT_FACTS_ENABLED=false (chat exactly as before). Nothing here logs a fact's value, note or any passage text:
log lines carry counts and exception types only.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date

from . import project_facts
from .config import settings

log = logging.getLogger(__name__)

LANE_APP = "app"
LANE_LOCAL = "local"
LANE_API = "api"

#: The fact kinds a passage can count days from, and the words a passage uses for each (matched as whole phrases, any case).
FROM_KINDS: dict[str, tuple[str, ...]] = {
    "work_commencement_date": (
        r"works?\s+commencement\s+date",
        r"commencement\s+date",
        r"date\s+of\s+commencement(?:\s+of\s+(?:the\s+)?works?)?",
    ),
    "effective_date": (r"effective\s+date", r"contract\s+effective\s+date"),
    "notice_to_proceed": (r"notice\s+to\s+proceed", r"NTP"),
    "contract_award_date": (r"contract\s+award\s+date", r"award\s+of\s+(?:the\s+)?contract", r"contract\s+award"),
}
_KIND_OF = [(kind, re.compile(rf"^(?:{p})$", re.IGNORECASE)) for kind, pats in FROM_KINDS.items() for p in pats]
_FROM = re.compile(
    # possessive runs only (review A of #2236: the earlier runs overlapped and were quadratic on layout spaces)
    r"(?<![\d.])(\d{1,4})\)?(?:\s*+|-)(?:\(?\s*+(calendar|working|work|business)\s*+\)?[\s-]*+)?days?\b"
    r"(?:[\s,-]*+\(?\s*+(calendar|working|work|business)\b(?:\s*+\))?)?"
    r"[\s,]++(?:after|from|following)\s++(?:the\s++)?(?:date\s++of\s++(?:the\s++)?)?(?:contract'?s?\s++)?"
    r"(" + "|".join(p for pats in FROM_KINDS.values() for p in pats) + r")\b",
    re.IGNORECASE,
)

CALCULATED_LABEL = "calculated by code from the owner's provisional date"
FACT_LABEL = "person-confirmed project fact, owner-provided provisional, not from the contract"
WORKING_DAYS_REFUSED = (
    "counts working days, and no weekend days are set for this contract, so code does not work out the date"
)
AMBIGUOUS_REFUSED = "two project facts of this kind give different dates, so code does not choose one"
OTHER_DATE_REFUSED = (
    "the passage may count from the date of something other than the contract or the works, so code does not use the project fact"
)
RANGE_REFUSED = "the passage gives a range of days, so code does not choose a date in it"
#: What may follow the kind phrase for code to count from the project fact (an ALLOW-LIST: a further qualifier, "of Termination",
#: "of the Amendment", "for Phase 2", "Amendment", is a different date): "of the Contract / Agreement / Works" at most once, then
#: the end of the sentence or clause, or a word that only joins or ends the phrase.
_OF_OURS = re.compile(r"\s+of\s+the\s+(?:contract|agreement|works)\b", re.IGNORECASE)
#: Punctuation proves nothing by itself ("Effective Date) of Phase 2", "Effective Date, being the date of termination"): after a
#: comma, colon, semicolon or bracket only the end of the text, a joining word or the next count ("; 30 working days") may
#: follow; a full stop must end the sentence.
#: "is" / "are" join only when no further qualifier follows ("is for Phase 2", "is of the Annex" is a different date).
_JOINING = (r"(?:and|or|shall|will|(?:is|are)\b(?!\s++(?:for|of|in|on|at|to|from|the|a|an)\b)|whichever|unless|until|but|subject|provided|plus"
            r"|at\s+the\s+latest)\b")
_ENDS = re.compile(
    # possessive runs: no alternative re-reads the spaces another one gave up (review A of #2236: the earlier form was quadratic)
    r"\s*+(?:$|\.(?:\s|$)|[,;:)\]]++\s*+$|(?<=\s)" + _JOINING + r"|[,;:)\]]++\s++" + _JOINING
    + r"|[,;:]\s++(?=\d+\s*+(?:\(?\s*+(?:calendar|working|work|business)\s*+\)?\s*+)?days?\b))",  # or the next count starts
    re.IGNORECASE,
)
#: Only the next words decide where the clause ends; a long run of layout spaces is cut, never scanned.
_ENDS_LOOK = 200
#: How much text after a match is copied for the clause-end look (the look itself reads _ENDS_LOOK of it).
_REST_LOOK = 250
_SPACES = re.compile(r"\s{2,}")
#: A number just before "N days" that makes it the end of a range: "30-45 days", "30 to 45 days", "30 or 45 days".
_RANGE_BEFORE = re.compile(r"\d\s*+\)?\s*+(?:[-\u2013\u2014](?:\s*+[-\u2013\u2014])*+|to|and|or)\s*+\(?$", re.IGNORECASE)
#: Only the words just before a count can make it a range end; the rest of the passage is never scanned.
_RANGE_LOOK = 40

#: The instructions that travel with the facts (beside the conversation, never in a passage).
HOW_TO_USE = (
    "Use a project fact only with its label: when your answer uses one, say which fact and its basis (for an owner-provided "
    "provisional date: \"" + FACT_LABEL + "\"). Never present it as something a source says, and never cite it as [Sn]. "
    "In a ```gantt or ```timeline block, a project fact or a date calculated by code from one is an anchor or a date with basis "
    "\"owner assumption\", never \"stated\". Do not work out a date from a fact yourself: code does it."
)


def enabled() -> bool:
    return bool(getattr(settings, "chat_project_facts_enabled", True))


def lane_for(model: str | None, app_turn) -> str:
    """The lane this chat turn answers on: the connected app (bound for the turn), the local model, or the Claude API."""
    if app_turn is not None:
        return LANE_APP
    if local_lane(model):
        return LANE_LOCAL
    return LANE_API  # Claude chosen without the app bound (a picked document, or the Claude API): the facts are not given


def local_lane(model: str | None) -> bool:
    """The local model answers this turn: Claude not chosen and not the engine that would answer (`chat_model.claude_will_answer`).
    Claude chosen while the app is away is NOT counted here (the facts are then not given at all: the safe side)."""
    from . import chat_model

    return model != chat_model.CLAUDE and not chat_model.claude_will_answer(model)


@dataclass
class TurnFacts:
    """The project facts ONE chat turn may use: the facts (current date facts of readable scopes), the lane, and what code
    calculated from them. Facts of scopes the person may not read are not in it at all."""

    lane: str
    facts: list[project_facts.Fact] = field(default_factory=list)
    access: object | None = None
    computed: list[dict] = field(default_factory=list)
    refused: list[dict] = field(default_factory=list)
    #: the block really went into a prompt this turn (`chat.ask`'s history); set by the caller
    sent: bool = False
    #: the intent step itself read the message as about dates
    asked_dates: bool = False

    @property
    def given(self) -> bool:
        """The facts go to the model this turn (never on the Claude API)."""
        return bool(self.facts) and self.lane in (LANE_APP, LANE_LOCAL)

    def document_ids(self) -> frozenset[str]:
        """The documents the facts are scoped to, and a cited basis document the person may open (its id is in the label)."""
        ids = {f.scope_id for f in self.facts}
        ids |= {f.basis_document_id for f in self.facts if f.basis_document_id and self.access is not None
                and self.access.may_read(f.basis_document_id)}  # fmt: skip
        return frozenset(i for i in ids if i)

    def dates(self) -> frozenset[str]:
        """The facts' dates and the dates code calculated from them: owner dates for the Gantt check."""
        return frozenset({f.value for f in self.facts} | {c["date"] for c in self.computed})

    def block(self) -> str:
        """The labelled block for the model ("" when nothing is given)."""
        if not self.given:
            return ""
        parts = [project_facts.prompt_block(self.facts, self.access)]
        if self.computed:
            parts.append(
                "DATES CALCULATED BY CODE from those facts (" + CALCULATED_LABEL + "; not stated in the contract):\n"
                + "\n".join(f"- {c['date']}: {c['how']}" for c in self.computed)
            )
        parts.append(HOW_TO_USE)
        return "\n".join(parts) + "\n\n"


def gather(conn, readable: frozenset[str], *, lane: str, user_id: str | None = None) -> TurnFacts:
    """The current date facts of every scope in `readable` (through `project_facts.facts_for`, which itself asks `may_read_scope`).
    Of any other scope: nothing, not even a count (`project_facts.facts_for`: no count, no name, no hint)."""
    from . import access

    scope = access.AccessScope(user_id=user_id, allowed_document_ids=frozenset(readable))
    got = TurnFacts(lane=lane, access=scope)
    kinds = sorted(project_facts.DATE_KINDS)
    marks = ",".join("?" for _ in kinds)
    try:
        rows = conn.execute(
            f"SELECT DISTINCT scope_id FROM project_facts WHERE superseded_by IS NULL AND kind IN ({marks})",
            kinds,
        ).fetchall()
    except Exception as exc:  # noqa: BLE001 - no facts table (an old copy): no facts, said nowhere, nothing widened
        log.info("chat project facts: not read (%s)", type(exc).__name__)
        return got
    for (scope_id,) in rows:
        if not project_facts.may_read_scope(scope, scope_id):
            continue  # not this person's: nothing of it, not even a count
        got.facts.extend(f for f in project_facts.facts_for(conn, scope, scope_id) if f.kind in project_facts.DATE_KINDS)
    return got


def asked_dates(decision, *, step_ran: bool) -> bool:
    """The intent step answered and read the message as about dates (a Gantt chart, a timeline, or `about_dates`)."""
    return bool(step_ran and decision is not None and (decision.format in ("gantt", "timeline") or decision.about_dates is True))


def wanted(decision, *, step_ran: bool) -> bool:
    """Whether this message is about dates. The intent step decides where it ran and answered: a Gantt chart or timeline, or its own
    `about_dates` reading (an answer that left that key out says nothing against it). Where no step answered: yes."""
    if not step_ran or decision is None:
        return True
    if decision.format in ("gantt", "timeline"):
        return True
    return decision.about_dates is not False


def _fact_for(kind: str, facts: list[project_facts.Fact], document_id: str | None) -> tuple[project_facts.Fact | None, str | None]:
    """The fact a passage counts from: the one of the passage's own scope first; else the only value of that kind; else refused."""
    of_kind = [f for f in facts if f.kind == kind and f.current]
    own = [f for f in of_kind if document_id and f.scope_id == document_id]
    pick = own or of_kind
    if not pick:
        return None, None
    if len({f.value for f in pick}) > 1:
        return None, AMBIGUOUS_REFUSED
    return pick[0], None


def _kind_of(phrase: str) -> str | None:
    words = " ".join(phrase.split())
    for kind, rx in _KIND_OF:
        if rx.match(words):
            return kind
    return None


def calculate(passages: list[dict], facts: list[project_facts.Fact], *, weekend: frozenset[int] | None = None,
              source_words: str = "source") -> tuple[list[dict], list[dict]]:
    """Every "N (calendar) days from the <fact kind>" in the passages, worked out by code from the fact (`project_facts.add_days`).
    Returns (computed, refused). Working days are worked out only with a weekend set (`project_facts.add_working_days`); without
    one they are refused with the reason. Each record names the source number, the days, the fact kind and value and the
    convention; never the passage's words."""
    computed: list[dict] = []
    refused: list[dict] = []
    seen: set[tuple] = set()
    for n, passage in enumerate(passages or [], start=1):
        # every run of white space read as one space, in this copy only: no pattern below ever walks a long layout gap
        text = _SPACES.sub(" ", str(passage.get("text") or ""))
        for m in _FROM.finditer(text):
            kind = _kind_of(m.group(4))
            if kind is None:
                continue
            days = int(m.group(1))
            qualifier = (m.group(2) or m.group(3) or "").lower()
            fact, why = _fact_for(kind, facts, passage.get("document_id"))
            if fact is None and why is None:
                continue  # no fact of that kind: nothing to work out from
            key = (n, days, qualifier, kind)  # the qualifier is part of it: "30 calendar" and "30 working" days are two counts
            if key in seen:
                continue
            seen.add(key)
            words = project_facts.KIND_WORDS[kind]
            rest = text[m.end():m.end() + _REST_LOOK]
            ours = _OF_OURS.match(rest)
            after = rest[ours.end():] if ours else rest
            look = after[:_ENDS_LOOK]
            ended = _ENDS.match(look)
            # a look cut short of the text never reads its own cut as the end of the clause (more than 200 commas)
            if ended is not None and len(after) > _ENDS_LOOK and ended.end() == len(look):
                ended = None
            if ended is None:
                refused.append({"source": n, "days": days, "kind": kind,
                                "reason": f"{source_words} {n}: {days} days from a {words}: {OTHER_DATE_REFUSED}"})
                continue
            if _RANGE_BEFORE.search(text[max(0, m.start() - _RANGE_LOOK):m.start()]):
                refused.append({"source": n, "days": days, "kind": kind,
                                "reason": f"{source_words} {n}: a range of days ending at {days} from the {words}: {RANGE_REFUSED}"})
                continue
            if why is not None:
                refused.append({"source": n, "days": days, "kind": kind,
                                "reason": f"{source_words} {n}: {days} days from the {words}: {why}"})
                continue
            start = date.fromisoformat(fact.value)
            if qualifier in ("working", "work", "business"):
                if not weekend:
                    refused.append({"source": n, "days": days, "kind": kind, "fact_id": fact.id,
                                    "reason": f"{source_words} {n}: {days} {qualifier} days from the {words} {WORKING_DAYS_REFUSED}"})
                    continue
                got = project_facts.add_working_days(start, days, weekend=weekend)
            else:
                got = project_facts.add_days(start, days)
            label = CALCULATED_LABEL if fact.basis == project_facts.BASIS_PROVISIONAL else f"calculated by code from a {fact.basis} date"
            computed.append({
                "date": got.value.isoformat(), "source": n, "days": days, "kind": kind, "fact_id": fact.id, "fact_value": fact.value,
                "basis": fact.basis, "label": label, "convention": got.convention,
                "how": f"{days} days from the {words} {fact.value} ({source_words} {n}; {got.convention}; {label})",
            })
    return computed, refused


def _used(text: str, value: str) -> bool:
    return bool(value) and value in (text or "")


def notices(turn: TurnFacts, answer_text: str | None) -> list[str]:
    """Plain words for the turn: which facts the answer used and their basis; what code calculated; what it refused and why; facts
    the person may read that were not sent to the Claude API (counted). Facts of scopes the person may not read: nothing at all."""
    out: list[str] = []
    if turn.lane == LANE_API and turn.facts:
        out.append(f"{len(turn.facts)} project fact(s) entered by people were not given to Claude for this answer: on Claude they are "
                   "used only through the Claude app on this computer with no document picked; the local model always uses them.")
        return out
    if not (turn.given and turn.sent):
        return out  # nothing went into a prompt: nothing is said (and nothing about facts the person may not read, ever)
    text = answer_text or ""
    used = [f for f in turn.facts if _used(text, f.value) or any(c["fact_id"] == f.id and _used(text, c["date"]) for c in turn.computed)]
    if used:
        listed = "; ".join(f"{project_facts.KIND_WORDS[f.kind]} {f.value} ({f.label_for(turn.access)})" for f in used)
        out.append(f"This answer uses project facts entered by people, not the contract: {listed}.")
    else:
        out.append(f"{len(turn.facts)} project fact(s) entered by people were given to the AI; the answer does not use them.")
    if turn.computed:  # code's own results, said whether or not the answer repeats them
        out.append("Dates calculated by code: " + "; ".join(f"{c['date']} = {c['how']}" for c in turn.computed) + ".")
    for r in turn.refused:
        out.append(f"Not calculated: {r['reason']}.")
    return out


def merge(turn: TurnFacts, computed: list[dict], refused: list[dict]) -> None:
    """Add what code calculated from the answer's own sources to what it calculated before the answer (one record per date and
    fact; one refusal per number of days, fact kind and fact)."""
    have = {(c["date"], c["fact_id"]) for c in turn.computed}
    turn.computed.extend(c for c in computed if (c["date"], c["fact_id"]) not in have)
    said = {(r["days"], r["kind"], r.get("fact_id")) for r in turn.refused}
    turn.refused.extend(r for r in refused if (r["days"], r["kind"], r.get("fact_id")) not in said)


def record(turn: TurnFacts) -> dict:
    """What the turn stores: ids, dates and counts (the fact ids and the calculated dates; never a note or a passage's words). Only
    when the facts went into a prompt; otherwise nothing derived from a fact is kept (a calculated date and its convention carry the
    fact's value). The caller adds `turn.document_ids()` to the turn's context documents whenever `holds_fact` says so."""
    sent = turn.given and turn.sent
    return {
        "lane": turn.lane,
        "fact_ids": [f.id for f in turn.facts] if sent else [],
        "computed": [{k: c[k] for k in ("date", "source", "days", "kind", "fact_id", "label", "convention")} for c in turn.computed]
        if sent else [],
        "refused": len(turn.refused) if sent else 0,
    }


def holds_fact(stored: dict) -> bool:
    """A stored record carries something derived from a fact (an id or a calculated date): the turn must be withheld with the scope."""
    return bool(stored.get("fact_ids") or stored.get("computed"))
