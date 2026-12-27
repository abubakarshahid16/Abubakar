"""WHAT SHOULD I DECIDE TODAY (owner, 25 Dec 2026: the Dashboard's counts add no value for a manager). One press asks the assistant's analyst
(`chat_analyst`) one fixed question; its newest answer stands on the Dashboard with its time. Every morning it is asked again by itself when something
came in or changed (`morning`), with the news of the app beside it: what it finds new for cost, delay, claims and savings.

It is an ordinary question of the person who pressed, asked in a conversation of their own through `chat.ask`: the same rights, send gate and
checks, USD 0, and the whole answer with its evidence can be opened there. This module keeps only where that answer stands and how each
question it names stood, in a card or in any sentence. A person sees it who may see every contractor question and every paper it rests on (`chat_analyst.still_open`). A card
whose question changed since is left out and counted; then every sentence over all of them is left out too, because it may rest on that card.
What code could not prove or count stands in the note. Another fixed question (`money_terms.READING`) has its own place and table (`Fixed`)."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from . import card_letters, chat, chat_analyst, chat_model, claude_session, letters, technical_query_inbox
from .access import AccessScope
from .db import connect

log = logging.getLogger(__name__)

QUESTION = "What should I decide today, and why?"
TITLE = "What to decide today"
TABLE = "assistant_today"
NOT_GIVEN = "Claude could not answer this now. The counted figures still stand. Try again later."
MORNING_FAILED = "The reading of this morning did not work. What is shown is the last one that did, with its own time."
AWAY = "Claude is not connected to the app now, so nobody was asked. Ask an administrator to connect it, then try again."
CHANGED = "A question changed since this was written, so part of it is left out. Ask again for a new answer."

#: One at a time for the whole app, however many people press.
_lock = threading.Lock()
#: Two fixed questions pressed together are read one after the other: the analyst takes one at a time and would refuse the second.
_turn = threading.Lock()


@dataclass
class Fixed:
    """One fixed question with a place of its own on the Dashboard, and where its newest answer stands."""

    question: str
    title: str
    table: str
    #: what code knows for certain and the reader should start from, for the person who asks
    #: (its words, the papers they come from)
    facts: Callable[[AccessScope], tuple[str, frozenset[str]]] | None = None
    #: who checks this reading
    label: str = chat_analyst.LABEL
    running: threading.Thread | None = None
    failed: str | None = None

    def busy(self) -> bool:
        return self.running is not None and self.running.is_alive()


#: How many new papers are named to the reader; the others are counted.
NEW_NAMED = 30
CARD_FORM = """Everything is judged by KJO's interest: money KJO can lose, money KJO can save or claim, what can delay the project, and a right of KJO that runs out. Give each card these more fields:
- "side": the one of these it is about most: "lose", "save", "delay" or "right".
- "short": one sentence of at most 16 words with what KJO loses or gains by it, never what the app counts.
- "do": one sentence of at most 16 words with the next step and its date when there is one.
- "save": one sentence of at most 16 words with what KJO can get back or need not pay in the same matter (less work, a credit), only when a paper or the contractor's own words say so; else empty. A credit needs the clause on changes: read it, and when it asks for a formal change first, say so, with every way to one that the clause gives. A cost that stays with the contractor anyway, or a right we only reserved, is no saving: leave it empty.
- "sum": the one amount this matter is about, only the figure with its currency as a line you quote for this card prints it; empty when no paper names it. Never an amount you worked out.
All of them are as careful as the text and say nothing that the papers do not say; the rules for the text hold for them too. Never say that the app saved money. Look for a saving as hard as for a loss, but name none that no paper shows.
The headline, a title, "do" and "decide" with its "then" never close a matter for good ("accept nothing", "refuse", "write a reply that refuses", "the contract person refuses", "seek a credit"): say what is missing first ("confirm nothing yet", "answer after the contract person has read it"). When our contract already gives the contractor a part of what they ask, that part stands in "short" or "do".
When you say that KJO may owe time or money, name in the same sentence the conditions the clause sets (whose delay it is, whether the contractor must give notice first); when they do not fit, say "only if the contract's conditions are met". Money and time have conditions of their own: never use the ones for more time for money, or the other way round; when money needs a formal change first, say so. A card about a delay names its conditions too. Never say that silence helps the contractor unless a clause you quote says so.
Never advise to ask the contractor for a price or a proposal. Name a letter of ours with its whole short number and its year, as the list gives it ("our letter L-0009-26"), and theirs as "letter L-00012"; never a number alone.
A reply of ours that is older than the contractor's letter does not answer it: compare both dates before you advise to check or send it. A due date that only our own log gives is "the date in our log". Say whose duty a date is: ours or the contractor's. When the list says that the app has written a reply, the step is to check that reply, not to write one. Never advise to ask for what one of our letters has asked for already. What only the contractor says is told as its word ("the contractor says"), in every field.
When you quote somebody who is neither the contractor nor us (a bidder, a licensor), say whose words they are. Never call one matter the largest, the costliest or the most serious when no sum is known.
Give in "questions" only a question whose own words are about this matter; one that only a draft of ours connects with it is none."""
LOOK_FOR = """Look for what matters to KJO's business in the questions, letters and papers: extra cost, a delay, a claim, money or time KJO can save. Begin with what is new or changed since the last reading, when that decides something; say in "why" what changed. In each card the tag names who acts (a role, never a person's name).
The first reader is a manager who has never seen the project, so every card can be explained to another person in one sentence. One card, one matter: what belongs to the same matter stands in one card, and two cards never rest on the same question. The title is the step to take, in at most six plain words, without a code.
There is one order: the first card is the matter that "decide" and the headline speak of, and they name no other step beside it.
""" + CARD_FORM


def since(scope: AccessScope, about: Fixed) -> dict[str, Any] | None:
    """What came in or changed after the newest reading, over what this person may see; None: there is no reading to compare with."""
    if (kept := _newest(scope, about)) is None:
        return None
    made_at, analysis, stood = kept
    now = _stamps(scope)
    with connect() as conn:
        came = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE uploaded_at > ? ORDER BY uploaded_at DESC", (made_at,)) if scope.may_read(r["id"])]
    return {"at": made_at, "questions": [i for i, stamp in now.items() if stood.get(i) != stamp], "papers": came, "by": str((analysis.get("decide") or {}).get("by") or "")}


def _known(scope: AccessScope) -> tuple[str, frozenset[str]]:
    """What the reading of the day starts from: what to look for, and what is new since the last one."""
    from . import chat_queries

    lines = [LOOK_FOR]
    if (new := since(scope, TODAY)) is None:
        return LOOK_FOR, frozenset()
    refs = {r.row["id"]: chat_queries._short(r) for r in chat_queries._rows(scope.user_id, scope.is_admin, scope.readable_with_attachments)}
    lines.append(f"The last reading was made on {new['at'][:16].replace('T', ' ')} UTC.")
    lines.append(f"New or changed contractor questions since then ({len(new['questions'])}): {', '.join(sorted(refs.get(i, '') for i in new['questions'])) or 'none'}.")
    named = chat_analyst.hand_over(frozenset(new["papers"][:NEW_NAMED]))
    if new["papers"]:
        with connect() as conn:
            names = {r["id"]: r["title"] or r["filename"] for r in conn.execute("SELECT d.id, d.filename, k.title FROM documents d LEFT JOIN document_classification k ON k.document_id = d.id "
                     "WHERE d.id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(named)),))}  # fmt: skip
        lines.append(f"New papers in the library since then ({len(new['papers'])}{f', the newest {len(names)} named' if len(names) < len(new['papers']) else ''}): " + "; ".join(f"{names[i]} (id {i})" for i in new["papers"] if i in names) + ".")
    return "\n".join(lines), named


TODAY = Fixed(QUESTION, TITLE, TABLE, facts=_known)


def allowed(scope: AccessScope) -> bool:
    """Only who may see every contractor question: a part of them could name the wrong decision as the first."""
    return scope.is_admin and chat_analyst.enabled() and claude_session.program() is not None


def _create(conn, table: str) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, made_at TEXT NOT NULL, message_id TEXT NOT NULL, stamps TEXT NOT NULL)")


def _stamps(scope: AccessScope) -> dict[str, str]:
    """{question id: how it stands now}: another status, reply, e-mail, deadline or confirmed question makes another stamp."""
    from . import chat_queries

    with connect() as conn:
        newest = {r["query_id"]: r["n"] for r in conn.execute("SELECT query_id, MAX(version) AS n FROM query_drafts GROUP BY query_id")}
        mails = {r["query_id"]: r["n"] for r in conn.execute("SELECT query_id, COUNT(*) AS n FROM query_messages GROUP BY query_id")}
    rows = chat_queries._rows(scope.user_id, scope.is_admin, scope.readable_with_attachments)
    return {r.row["id"]: "|".join(str(v) for v in (r.status, newest.get(r.row["id"]), mails.get(r.row["id"]), r.line["deadline"], r.row.get("due_at"), r.row.get("proposed_question"), r.row.get("confirmed_question"))) for r in rows}


def start(scope: AccessScope, about: Fixed = TODAY) -> None:
    """Ask it, unless it is being asked."""
    with _lock:
        if about.busy():
            return
        about.failed = None
        about.running = threading.Thread(target=_ask, args=(scope, about), daemon=True, name=about.table)
        about.running.start()


def _ask(scope: AccessScope, about: Fixed) -> None:
    if chat_model.unavailable_words() == chat_model.APP_AWAY_WORDS:  # said at once: the ways below would search for a minute first
        about.failed = AWAY
        return
    with _turn:
        _ask_now(scope, about)


def _ask_now(scope: AccessScope, about: Fixed) -> None:
    try:
        before, began = _stamps(scope), datetime.now(UTC).isoformat(timespec="seconds")  # what comes in while it is read is new to the next one
        made = chat.create_conversation(about.title, owner_user_id=scope.user_id)["id"]
        known, papers = about.facts(scope) if about.facts else ("", frozenset())
        message = chat.ask(made, about.question, facts=known, tier="generated", model="claude", allowed_document_ids=scope.allowed_document_ids, query_attachment_ids=scope.query_attachment_ids,
                           include_unowned_records=scope.is_admin, asker_user_id=scope.user_id, asker_unrestricted=scope.unrestricted, analyst=True)["assistant_message"]  # fmt: skip
        if not message.get("analysis"):
            about.failed = str(message.get("text") or "") if message.get("answer_type") == "guidance" else NOT_GIVEN
            return
        with connect() as conn:
            _create(conn, about.table)
            if papers or about.label != chat_analyst.LABEL:
                payload = json.loads(conn.execute("SELECT payload FROM messages WHERE id=?", (message["id"],)).fetchone()["payload"])
                payload["notices"] = [about.label if n == chat_analyst.LABEL else n for n in payload.get("notices") or []]
                # the answer rests on these papers too: a right taken away later withholds it
                payload["context_document_ids"] = sorted(papers | set(payload.get("context_document_ids") or ()))
                conn.execute("UPDATE messages SET payload=? WHERE id=?", (json.dumps(payload), message["id"]))
            conn.execute(f"INSERT INTO {about.table}(made_at, message_id, stamps) VALUES (?,?,?)", (began, message["id"], json.dumps(before)))
    except Exception as exc:  # noqa: BLE001 - said on the page; only the kind of fault is logged
        about.failed = NOT_GIVEN
        log.warning("%s: no answer (%s)", about.table, type(exc).__name__)


def _newest(scope: AccessScope, about: Fixed) -> tuple[str, dict[str, Any], dict[str, str]] | None:
    with connect() as conn:
        _create(conn, about.table)
        row = conn.execute(f"SELECT t.made_at, t.stamps, m.payload FROM {about.table} t JOIN messages m ON m.id = t.message_id ORDER BY t.id DESC LIMIT 1").fetchone()
    payload = json.loads(row["payload"]) if row and row["payload"] else {}
    if not payload.get("analysis") or not chat_analyst.still_open(payload, user_id=scope.user_id, is_admin=scope.is_admin, readable=scope.readable_with_attachments):
        return None
    return row["made_at"], payload["analysis"], json.loads(row["stamps"])


def rests_on(scope: AccessScope, about: Fixed) -> frozenset[str]:
    """Every paper the newest reading rests on: an answer that repeats it is withheld with them."""
    with connect() as conn:
        _create(conn, about.table)
        row = conn.execute(f"SELECT m.payload FROM {about.table} t JOIN messages m ON m.id = t.message_id ORDER BY t.id DESC LIMIT 1").fetchone()
    return chat_analyst._papers(json.loads(row["payload"])) if row and row["payload"] else frozenset()


def _went(about: Fixed, made_at: str | None) -> dict[str, Any]:
    """How the app's own daily look went: when it last looked and found nothing new, and what went wrong after the reading that is shown."""
    from . import morning

    last = morning.last(about.table)
    looked = last["at"] if last and last["ended"] == morning.SAME and (made_at is None or last["at"] > made_at) else None
    trouble = MORNING_FAILED if last and last["ended"] == morning.TROUBLE and (made_at is None or last["at"] > made_at) else None
    return {"looked_at": looked, "trouble": about.failed or trouble}


def _papers(card: dict[str, Any], analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """The papers a card rests on: only pages on which code found the words it quotes."""
    behind = [e for e in analysis["evidence"] if e["found"] and e.get("document_id") and e["n"] in (card.get("sources") or [])]
    return [{k: e[k] for k in ("document_id", "name", "page", "quote")} for e in behind]


def _answered(card: dict[str, Any]) -> list[str]:
    """The questions a card speaks of that KJO has answered already: said on the card, whatever its words advise."""
    if "answered" in card:  # a reading of the morning of 25 Dec 2026 kept too many: only what the card shows counts
        seen = {*(q["ref"] for q in card["questions"]), *chat_analyst.named_in(f"{card['title']} {card.get('text') or ''} {card.get('tag') or ''} {card.get('short') or ''} {card.get('do') or ''} {card.get('save') or ''}")}
        return [s for s in card["answered"] if s.upper() in {n.upper() for n in seen}]  # `named_in` writes in capitals
    return sorted(q["ref"] for q in card["questions"] if q.get("status") in chat_analyst.ANSWERED)  # a reading made before the card kept them


#: One printed amount with its currency before or after it. Another currency or a range is refused. No pattern knows every way
#: to print an amount (three reviews, 25 Dec 2026), so the screen says that the AI read it there, never that code vouches for it.
_COIN = r"(?:US\s?\$|USD|\$|SAR|SR|KWD|KD|EUR|€)"
_FIGURE = rf"(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?(?![.,]?\d)(?:[\s-]*(?:thousand|[mbt]r?illions?|mn|mm|m|k|bn|tn|lakh|crore)\b)?(?![ ]*(?:-|\u2013|to\b)?[ ]*(?:{_COIN}\s?)?\d)(?![a-z%])"
_AMOUNT = re.compile(rf"(?<!\w){_COIN}\s?{_FIGURE}|(?<![\w.,])(?<!\d )(?<!\d to ){_FIGURE}\s?{_COIN}(?!\w)", re.I)
_SAME_COIN = {"US$": "USD", "$": "USD", "SR": "SAR", "KD": "KWD", "€": "EUR"}
_SAME_WORD = {"mn": "million", "mm": "million", "m": "million", "k": "thousand", "bn": "billion", "tn": "trillion"}


def _amount(printed: str) -> tuple[str, str, str]:
    """Currency, figure and scale of one printed amount, however it is written: "US$ 2,500.00" is "USD 2500"."""
    coin = re.search(_COIN, printed, re.I)[0]
    rest = printed.replace(coin, "").replace(",", "").lower()
    figure = re.search(r"\d+(?:\.\d+)?", rest)[0]
    word = rest.replace(figure, "").strip().removesuffix("s")
    coin = re.sub(r"\s", "", coin.upper())
    return _SAME_COIN.get(coin, coin), figure.rstrip("0").rstrip(".") if "." in figure else figure, _SAME_WORD.get(word, word)


def _sum(card: dict[str, Any], analysis: dict[str, Any]) -> str | None:
    """The amount a card names, only when it is one amount and nothing else, and a quote of the card, found on its page, prints that same amount."""
    said = (card.get("sum") or "").strip().removesuffix(".")
    if not card["proven"] or not _AMOUNT.fullmatch(said):
        return None
    behind = [e["quote"] for e in analysis["evidence"] if e["found"] and e.get("quote") and e["n"] in (card.get("sources") or [])]
    return said if any(_amount(said) == _amount(m[0]) for q in behind for m in _AMOUNT.finditer(q)) else None


def _about(scope: AccessScope, ids: set[str]) -> dict[str, str]:
    """{question id: what it is about}, as its own page says it: a number alone says nothing to a manager."""
    from . import chat_queries

    return chat_queries._titles([r for r in chat_queries._rows(scope.user_id, scope.is_admin, scope.readable_with_attachments) if r.row["id"] in ids])


#: Said of the letters on contract and money alone, never of all letters (live, 27 Dec 2026).
_LONGEST = re.compile(r"\b([Tt])he one waiting longest is(?= (?:letter )?(?:[A-Z0-9]+-)*L-\d)")


def shown(scope: AccessScope, about: Fixed = TODAY) -> dict[str, Any]:
    if not allowed(scope):
        return {"allowed": False, "state": "none"}
    running, failed = about.busy(), about.failed
    out: dict[str, Any] = {"allowed": True, "state": "running" if running else "failed" if failed else "none", "note": None if running else failed}
    kept = _newest(scope, about)
    out |= _went(about, kept[0] if kept else None)
    if kept is None or running:
        return out
    made_at, analysis, stood = kept
    now = _stamps(scope)

    names = analysis.get("names") or {}
    changed = {ref for ref, i in names.items() if i not in now or now[i] != stood.get(i)}

    cards = [c for c in analysis["cards"] if not changed & {*c.get("names", names), *(q["ref"] for q in c["questions"])}]
    whole = not changed
    doubtful = [*analysis["unchecked"], *analysis["uncounted"]]
    settled = [s for s in analysis["settled"] if s not in changed]
    about_words = _about(scope, {q["id"] for c in cards for q in c["questions"]})
    since = sum(now.get(i) != stamp for i, stamp in stood.items()) + sum(i not in stood for i in now)
    listed = letters.overview(scope, technical_query_inbox.today())["rows"] if cards else []
    drawn = []
    for c in cards:
        papers = _papers(c, analysis)
        about_letters = card_letters.of(c, papers, listed)
        aside = card_letters.beside(c, analysis, about_letters)
        drawn.append((c | {"questions": [q | {"beside": q["id"] in aside} for q in c["questions"]], "title": card_letters.careful(c["title"]), "do": card_letters.careful(c.get("do"))}, papers, about_letters))
    return out | {
        "state": "ready", "made_at": made_at, "dropped": len(analysis["cards"]) - len(cards),
        "cards": [{k: c[k] for k in ("title", "text", "tone", "proven")} | {"questions": [q | {"about": about_words.get(q["id"]) or None} for q in c["questions"]], "tag": c.get("tag"), "short": c.get("short") or None, "do": c.get("do") or None, "side": c.get("side") or None, "save": c.get("save") or None, "sum": _sum(c, analysis), "papers": papers, "letters": about_letters, "answered": _answered(c)} for c, papers, about_letters in drawn],
        "headline": card_letters.careful(analysis["headline"]) if whole else None, "decide": analysis["decide"] | {"why": _LONGEST.sub(r"\1he letter on contract or money that waits longest is", analysis["decide"].get("why") or "")} | {k: card_letters.careful(analysis["decide"].get(k)) for k in ("what", "then") if k in analysis["decide"]} if whole and analysis["decide"]["what"] else None,
        "against": (analysis["against"] or None) if whole else None, "limits": (analysis["limits"] or None) if whole else None,
        "note": " ".join(p for p in (
            None if whole else CHANGED, f"{since} contractor question{' has' if since == 1 else 's have'} changed or come in since this reading." if since else None, f"Not proven, check before using: {', '.join(doubtful)}." if doubtful else None,
            f"Already approved, sent, closed or answered by a KJO reply on record: {', '.join(settled)}." if settled else None, about.label, analysis.get("check_first") if about.label == chat_analyst.LABEL else None) if p),
    }  # fmt: skip
