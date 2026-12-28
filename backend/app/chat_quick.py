"""KNOWN QUESTIONS, ANSWERED AT ONCE BY CODE (owner, 25 Dec 2026: "too slow", "not easy to read"). Four things a manager asks every day need no
model: is my library organised and can it be searched, what do I have to do today, what is new, which reviews wait for a signature. "are my contracts organised and searchable, and
what do I have to do today" took 78 seconds and "project news" 72 seconds of reading papers that hold no news (live, 25 Dec 2026).

A question is taken only when EVERY word of it is one these answers know, typing mistakes included: a word that could be a condition ("welding",
"who", "late") leaves the whole question to the ways that read it, so nothing the person asked is dropped in silence. Counts only, over what the
person may open; no paper is read and nothing is sent. Public news comes from what the app looked up in the morning (`project_news`), never from papers;
"how is the project" and "what are the risks" from the newest checked readings of the Dashboard (`assistant_today`), each with its time."""

from __future__ import annotations

import difflib
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from . import first_matter
from . import technical_query_inbox as inbox

REASON = "counted from the app's own records, not from document text"
NO_NEWS = "I have no public news of the project."
NEWS_MEANS = "I did not guess the news from your papers."
#: How many reports are named; the Dashboard lists them all.
REPORTS = 4
NEW_ASK = "What is new in the app this week?"
DECIDE_ASK = "What should I decide today, and why?"
MONEY_ASK = "What do the contractor's letters on money and claims say, what can they cost us, and what should we answer?"
#: How many of the late questions are named; the list holds them all.
NAMED = 3

_COMMON = frozenset(
    "a about again all also and any app are assistant at can check could do does everything find for give good hello hey hi i if in inside into is it just know let "
    "me my now of ok okay on or our please properly really right show so system tell thank thanks that the them then there they this to us want we well what "
    "whats whether with would you your have has had now sir dear".split()
)
_STATE = frozenset("organised organized organise organize searchable search searched indexed sorted arranged tidy organisation".split())
_HOLDINGS = {
    "contract": "contracts", "contracts": "contracts", "standard": "standards", "standards": "standards", "document": "documents", "documents": "documents", "papers": "documents",
    "paper": "documents", "files": "documents", "file": "documents", "library": "documents", "database": "documents", "data": "documents",
}  # fmt: skip
_TODAY = frozenset("today now task tasks work must should need needs needed first next day start list job morning".split())
_NEWS = frozenset(
    "news gas field project projects offshore onshore internet online web public market oil energy company latest recent today update updates new headlines daily from this week month "
    "world outside media".split()
)
#: "news about <a name>": the name of a project or a company is no word of this file (the code is public). Up to NAMES words not known here may stand
#: beside the word news: nothing is claimed about them. Not one of these, though: the person then asks about a paper or a record of ours.
NAMES = 2
_OURS = re.compile(
    r"^(?:pump|valve|pipe|piping|vessel|tank|cable|weld|coat|paint|data ?sheet|drawing|repl|letter|review|submi|transmi|approv|reject|answer|quer|question|comment|clause|article|schedul|"
    r"delay|penalt|payment|invoice|warrant|guarant|leak|strike|insur|claim|budget|cost|price|deadline|accident|incident|safety|progress|inspect|permit|variation|client|test|vendor|supplier|material|design|procedure|calculation|specification|revision|deliver|milestone|meeting|email|mail)"
)
_NEW = frozenset("new news app system week today arrived added came received since happened happening changed latest recent update updates been library project".split())
#: Real words a typing mistake must never be read out of: each would change what is asked.
_NOT_THESE = frozenset(
    "who whose why how when where which not no never none dont don due late overdue old tq tqs cfc cfcs iq iqs crs ncr rfi hvac qa qc contractor contractors subcontractor contractual contracted engineer "
    "manager manual date dates update dated field filed than then them they one two undo redo tonight yesterday tomorrow without except only before after else more less most ones open one contact contacts".split()
)
_SHORT = {"mya": "my", "myy": "my", "yu": "you", "yr": "your", "ur": "your", "pls": "please", "plz": "please"}
#: How many reviews are named in an answer; the page lists them all.
NAMED = 3
_VOWEL = re.compile(r"[aeiouy]")


#: "which reviews are not signed", "show me all reviews waiting for a signature": the reviews that wait for a person to sign.
_REVIEWS = frozenset(
    "review reviews submittal submittals which what all list show me us my our the are is a an of in on by to be for from still not yet unsigned signed sign signing signature signatures "
    "waiting wait waits awaiting need needs needing pending without have has no do we i how many please you your can tell app now today engineer".split()
)


def asks_unsigned_reviews(question: str) -> bool:
    words = re.findall(r"[a-z]+|\d+", re.sub(r"['\u2019]", "", (question or "").lower()))
    if any(w.startswith(("assign", "unassign", "resign", "design")) for w in words):
        return False
    said = [w if w in _REVIEWS else next(iter(difflib.get_close_matches(w, _REVIEWS, n=1, cutoff=0.8)), None) if len(w) >= 4 else None for w in words]
    if not said or len(said) > 20 or None in said:
        return False
    has = set(said)
    if re.search(r"\bneeds? no\b|\bnot need|\bno (?:signature|sign)|\b(?:do|does) (?:we|i|it) (?:need|sign)|\bhow do\b|\bi (?:sign|need)\b|\bme to\b|\bis (?:a|the|our|my) (?:sign|review)", " ".join(said)):
        return False  # which need none, how one signs, or one person's own: other questions
    signing = has & {"signed", "sign", "signing", "signature", "signatures"}
    waits = has & {"not", "waiting", "wait", "waits", "awaiting", "need", "needs", "needing", "pending", "without", "no", "still"}
    return bool(has & {"review", "reviews"}) and ("unsigned" in has or bool(signing and waits)) and not (has & {"by", "from"})


#: "how many letters", "which letters are late", "letters that need our reply": only what `_letters` answers whole. A day, a subject, an answered
#: letter or what the contractor owes us is no word of this list, so such a question goes on to the ways that read it.
_LETTERS = frozenset(
    "or which what where all list show me us our the are is a any an of in on to for from do does did we i have has had how many much count total number please you can tell app "
    "late overdue pending waiting wait waits need needs needing reply replies open still contractor contractors came received there and that".split()
)
#: What a letter is about, as far as the Letters page knows it: the kind it gives a letter on contract, money or claims.
_MONEY = frozenset("money cost costs payment payments price prices claim claims".split())
_LETTER = frozenset("letter letters leter leters lettr lettrs lettes leterr leterrs letr letrs".split())
_ASKS_LETTERS = {**_SHORT, "r": "are", "hw": "how", "hwo": "how", "wich": "which", "whch": "which", "mny": "many", "recieved": "received", "recived": "received", "ovrdue": "overdue", "replys": "replies", "contarctor": "contractor", "contracter": "contractor"}


def asks_letters(question: str) -> bool:
    """A count or a list of letters, in these words only: what a letter SAYS, or one letter of a number, is for the papers."""
    words = re.findall(r"[a-z]+|\d+", re.sub(r"['\u2019]", "", (question or "").lower()))
    said = [_ASKS_LETTERS.get(w, w) for w in words]
    rest = {w for w in said if w not in _LETTER}
    money = bool(rest & _MONEY)
    if money:  # what the letters are about, never what they cost or claim
        kinds, one = "|".join(_MONEY), "|".join(_LETTER)
        beside = re.sub(rf"\b(?:about|on)(?: the)? (?:{kinds})(?: (?:and|or) (?:{kinds}))*\b|\b(?:{kinds}) (?:{one})\b", " ", text := " ".join(said))
        if beside == text or "much" in rest or _MONEY & set(beside.split()):
            return False
        rest -= _MONEY | {"about"}
    if len(said) > 16 or not set(said) & _LETTER or rest - _LETTERS:
        return False
    text = " ".join("letters" if w in _LETTER and w[-1] == "s" else "letter" if w in _LETTER else w for w in said)
    if re.search(r"\bletters? number\b|\b(?:the|a|this|my|what) letter\b|\bin the letters\b|\bour letters\b|\b(?:which|what) contractors?\b", text):
        return False  # one letter is meant, or a contractor
    if rest & {"contractor", "contractors"} and rest & {"reply", "replies", "waiting", "wait", "waits", "need", "needs", "needing", "pending", "open"}:
        return False  # who owes whom?
    if rest & {"did", "do", "does", "have", "has", "had", "came", "received", "are", "there"} and rest & {"reply", "replies"} and not rest & {"need", "needs", "needing", "waiting", "wait", "waits", "pending"}:
        return False  # what is answered already
    return money or bool(rest & {"how", "where", "count", "total", "number", "which", "what", "list", "show", "any", "late", "overdue", "pending", "waiting", "open", "need", "needs", "all"})


def _no_letters() -> dict:
    return {"head": "I find no letters in the list on the Letters page.", "points": [{"text": "A letter that is only a paper of the library is not counted here.", "to": "/documents"}]}


def _letters(scope, today) -> dict:
    """The letters as the Letters page counts them (`letters.overview`), never a second count."""
    from . import letters

    held = letters.overview(scope, today)
    rows = held["rows"]
    if not rows:
        return _no_letters()
    came = [r for r in rows if r["side"] != letters.OUT]
    wanting = [r for r in came if r["state"] == letters.OPEN]
    late = sorted((r for r in wanting if r["days_late"]), key=lambda r: -r["days_late"])
    found, written = (sum(1 for r in came if r["state"] == state) for state in (letters.CONFIRM, letters.WRITTEN))
    points = [{"text": f"{_n(len(came), 'came', 'came')} from the contractor and {_n(len(rows) - len(came), 'is ours', 'are ours')}.", "to": "/technicalQueries?kind=LETTER"}]
    if wanting:
        named = ", ".join(r["reference"] for r in (late or wanting)[:NAMED])
        said = f" {_n(len(late), 'is', 'are')} past the reply date, the longest by {_n(late[0]['days_late'], 'day', 'days')}" if late else " None is past a reply date the app knows"
        points.append({"text": f"{_n(len(wanting), 'has', 'have')} no reply that the app knows.{said}: {named}." if late else f"{_n(len(wanting), 'has', 'have')} no reply that the app knows: {named}.{said}.", "to": "/technicalQueries?kind=LETTER"})
    if found or written:
        behind = sum(1 for r in came if r["state"] == letters.WRITTEN and r["days_late"])
        past = "" if not behind else ", past its date" if written == 1 else f", {behind} of them past the date"
        parts = [p for p in (f"{found} with a reply found that a person must confirm" if found else "", f"{written} with a reply written and not sent{past}" if written else "") if p]
        points.append({"text": f"There {'is' if found + written == 1 else 'are'} also {' and '.join(parts)}.", "to": "/technicalQueries?kind=LETTER"})
    head = f"{_n(len(wanting), 'letter needs', 'letters need')} our reply." if wanting else "No letter from the contractor waits for our reply, by what the app knows."
    return {"head": f"The app holds {_n(len(rows), 'letter', 'letters')}. {head}", "points": points, "named": [r["document_id"] for r in rows if r["document_id"]]}


def _about_money(question: str) -> bool:
    return bool(_MONEY & set(re.findall(r"[a-z]+", question.lower())))


def _money_letters(scope, today) -> dict:
    """The contractor's letters the Letters page puts under contract, money or claims and that have no reply, the longest late first. The kind is
    read from a letter's subject, or chosen by a person: what the letters say is the reader's question (it took 80 to 157 s in live, 25 Dec 2026)."""
    from . import letters

    rows = letters.overview(scope, today)["rows"]
    if not rows:
        return _no_letters()
    came = [r for r in rows if r["side"] != letters.OUT and r["kind"] == "contract"]
    wanting = sorted((r for r in came if r["state"] == letters.OPEN), key=lambda r: (-r["days_late"], r["due"] or "9999", r["reference"]))
    late = sum(1 for r in wanting if r["days_late"])
    found = sum(1 for r in came if r["state"] in (letters.CONFIRM, letters.WRITTEN))
    to = "/technicalQueries?kind=LETTER"

    def when(r) -> str:
        return f"{_n(r['days_late'], 'day', 'days')} late" if r["days_late"] else f"reply by {_day_words(r['due'])}" if r["due"] and not r["due_doubt"] else "no sure reply date"

    points = [{"text": f"{r['reference']}, {when(r)}{': ' + r['subject'] if r['subject'] else ''}", "to": to} for r in wanting[:NAMED]]
    if len(wanting) > NAMED:
        points.append({"text": f"And {len(wanting) - NAMED} more on the Letters page.", "to": to})
    if found:
        points.append({"text": f"{_n(found, 'more has', 'more have')} a reply that was found or written; a person must confirm it.", "to": to})
    if not wanting:
        return {"head": "No letter on contract, money or claims waits for our reply, by what the app knows.", "points": points, "named": [r["document_id"] for r in came if r["document_id"]]}
    past = "none is past a reply date the app knows" if not late else "it is past its reply date" if late == len(wanting) == 1 else f"{late} {'is' if late == 1 else 'are'} past the reply date"
    return {"head": f"{_n(len(wanting), 'letter', 'letters')} on contract, money or claims {'waits' if len(wanting) == 1 else 'wait'} for our reply; {past}.", "points": points, "named": [r["document_id"] for r in came if r["document_id"]]}


def _reviews(scope) -> dict:
    """The papers whose newest review waits for a signature: the Dashboard's own count (`main.reviews_awaiting`), never a second one."""
    from . import chat_presentation, main

    papers = main.reviews_awaiting(scope)
    waiting = len(papers)
    if not waiting:
        return {"head": "No review waits for a signature.", "points": []}
    known = chat_presentation._roles(papers[:NAMED])
    names = [chat_presentation.display_name(known[p]) for p in papers[:NAMED] if p in known]
    more = waiting - len(names)
    points = [{"text": f"{'It is' if waiting == 1 else 'The newest are' if more else 'They are'}: {'; '.join(names)}{f', and {more} more' if more else ''}.", "to": "/review?show=unsigned"}] if names else []
    points += [{"text": f"{'It is' if waiting == 1 else 'They are'} listed on AI Submittal Review. Open one, read its comments and sign it there.", "to": "/review?show=unsigned"}]
    return {"head": f"{_n(waiting, 'review waits', 'reviews wait')} for a signature.", "points": points, "named": papers[:NAMED]}


def _near(word: str, known: frozenset[str]) -> str | None:
    """`word`, or the known word it is a typing mistake of; None: neither."""
    if word in known:
        return word
    if word in _NOT_THESE or word.isdigit():
        return None
    if word.startswith("un"):
        return None  # "unorganised" asks for the opposite
    if len(word) <= 3:  # "teh", "em": letters swapped. Not one letter more or less: ISO, IFC and MEP are no mistakes of "is", "if" and "me"
        return _SHORT.get(word) or next((k for k in sorted(known) if len(k) > 1 and sorted(k) == sorted(word)), None)
    best = difflib.get_close_matches(word, known, n=1, cutoff=0.7 if len(word) >= 6 else 0.74)
    if not best or abs(len(best[0]) - len(word)) > 2:
        return None
    return best[0] if len(word) > 5 or best[0][0] == word[0] or sorted(best[0]) == sorted(word) else None  # "ones" is no "news": a short word keeps its first letter


def read(question: str) -> dict[str, Any] | None:
    """{"library": the holdings asked about, "today": bool, "news": bool, "new": bool}, or None when a word of it is not known here."""
    words = re.findall(r"[a-z]+|\d+", re.sub(r"['\u2019]", "", (question or "").lower()))
    if not words or len(words) > 40:
        return None
    known = _COMMON | _STATE | frozenset(_HOLDINGS) | _TODAY | _NEWS | _NEW
    said: list[str] = []
    names = 0
    asks_news = [i for i, w in enumerate(words) if _near(w, frozenset(["news"]))]
    for i, w in enumerate(words):
        got = _near(w, known)
        if got is None:
            if (len(w) == 1 and w.isalpha()) or (len(w) >= 4 and not _VOWEL.search(w) and len(set(w)) <= 2):
                continue  # a letter torn off a word, or no word at all ("klkl"): it can be no condition
            names += 1
            if names <= NAMES and any(abs(i - at) <= 3 for at in asks_news) and not w.isdigit() and w not in _NOT_THESE and not _OURS.match(w):
                continue  # a name in a question for news
            return None
        said.append(got)
    has = set(said)
    if "next" in has and "week" in has and "news" not in has:
        return None  # "what do I have to do next week" is not today
    if {"contracts", "standards"} & {_HOLDINGS.get(w) for w in said} and not re.search(r"\b(?:contracts?|standards?) and (?:\w+ )?(?:documents?|files?|papers?)\b", " ".join(said)):
        said = [w for w in said if _HOLDINGS.get(w) != "documents"]  # "my contracts in the library", "contract files": the contracts are asked about
    text = " ".join(said)
    if re.search(r"\b(?:this|that|it|them|these|those)\b(?! (?:week|app|system|month|year|project|library|my|our|the|all)\b)", text) or re.match(r"(?:please |can |could |will |you )*(?:organi[sz]e|search|find|sort)\b", text):
        return None  # one thing the person means, or something to be done: no question about the whole library or day
    news = "news" in has or ("public" in has and bool(has & {"update", "updates"}))
    library = [_HOLDINGS[w] for w in dict.fromkeys(said) if w in _HOLDINGS] if has & _STATE else []
    today = bool(has & {"today", "tasks", "task"}) and bool(has & {"do", "tasks", "task", "work", "start"}) and "what" in has and _todo(said)
    new = not news and "what" in has | ({"what"} if "whats" in has else set()) and "new" in has and bool(has & {"app", "system", "week", "today", "library"})
    if not (news or library or today or new) or (names and not news):
        return None
    covers = _COMMON | (_STATE | frozenset(_HOLDINGS) if library else frozenset()) | (_TODAY if today else frozenset()) | (_NEWS if news else frozenset()) | (_NEW if new else frozenset())
    if has - covers:
        return None
    return {"library": list(dict.fromkeys(library)), "today": today, "news": news, "new": new}


def _todo(said: list[str]) -> bool:
    """"what (do) I have to do today", "what must I do first", "what are my tasks today"; not "what do contracts do now"."""
    text = " ".join(said)
    return bool(re.search(r"\bwhat (?:\w+ ){0,3}?(?:i|we)\b(?: \w+){0,4}? do\b|\bto do (?:today|now|first|next)\b|\b(?:my|our) (?:tasks?|work)\b", text))


def _day_words(day: str) -> str:
    """"2 December 2026", "December 2026"."""
    at = date.fromisoformat(f"{day}-01"[:10])
    return f"{at:%B %Y}" if len(day) == 7 else f"{at.day} {at:%B %Y}"


def _news() -> tuple[dict, list[str]]:
    """What the app found in the public press, and how it was found."""
    from . import project_news

    held = project_news.shown()
    if not held["items"]:
        why = ("It is switched off or the AI is not connected." if not held["on"] else "No public names to search for are set. An administrator sets them on the Dashboard, under Project news." if not held["words"]
               else held["trouble"] or ("It is being looked for now." if held["running"] else "Nothing was found." if held["looked_at"] else "It was not looked for yet."))  # fmt: skip
        return {"head": NO_NEWS, "points": [{"text": f"{why} {NEWS_MEANS}", "to": None}]}, []
    points = [{"text": f"{_day_words(i['day']) if i['day'] else 'Date not given'}, {i['site']}: {i['title']}.{' ' + i['what'] if i['what'] else ''}", "to": i["url"]} for i in held["items"][:REPORTS]]
    more = len(held["items"]) - len(points)
    if more > 0:
        points.append({"text": f"{more} more {'is' if more == 1 else 'are'} on the Dashboard.", "to": "/dashboard"})
    how = [f"From public web pages, last looked for on {_when(held['looked_at'])}. The summaries are the AI's: open the page before you rely on one. These reports are not project records."]
    if held["trouble"]:
        how.append(held["trouble"])
    return {"head": "What the public press says about the project:", "points": points}, how


def _when(iso: str | None) -> str:
    """A moment of the app in Saudi time, as everywhere on its pages."""
    if not iso:
        return "a day not known"
    at = datetime.fromisoformat(iso).astimezone(inbox.SAUDI)
    return f"{at.day} {at:%B}, {at:%H:%M} Saudi time"


#: "how is the project going", "project summary", "what are the biggest risks", "any business insight": in these words only. What is asked of
#: ONE thing (a discipline, a paper, a sum) holds another word and goes on to the reader.
_SUMMARY = frozenset(
    "summary summarise summarize status overview insight insights risks biggest main top major big business project our overall key current important problems issues how going doing "
    "stand stands standing situation what are is the a any give me show tell us we do does have now today please can you i want need of for in on my this kjo quick short brief and".split()
)
_SUMMARY_OF = frozenset("summary summarise summarize status overview insight insights risks situation problems issues".split())


def asks_summary(question: str, *, alone: bool = True) -> bool:
    """`alone`: nothing stands beside the question that it could mean instead: no question open, no earlier answer in the conversation. Then "the
    biggest risks" can only be the project's; else the project must be named."""
    words = re.findall(r"[a-z]+|\d+", re.sub(r"['\u2019]s?\b", "", (question or "").lower()))
    words = [{"r": "are", "wat": "what", "hw": "how"}.get(w, w) for w in words]
    said = [_SHORT.get(w, w) if w in _SUMMARY or len(w) < 4 else next(iter(difflib.get_close_matches(w, _SUMMARY, n=1, cutoff=0.82)), None) for w in words]
    if not said or len(said) > 16 or any(w not in _SUMMARY for w in said):
        return False
    has, text = set(said), " ".join(said)
    if re.search(r"\bthis\b(?! (?:project|business)\b)|\bwhat is (?:a |the )?(?:insight|status|business|project)$|\bwhat (?:is a|are) (?:project|business) (?:risks?|issues?|problems?|status|insights?|summary)$", text):
        return False  # one thing the person means, or what a word means
    named = "project" in has or bool(re.search(r"\b(?:our|my|the|kjo) business\b|\bbusiness (?:insights?|risks|status|overview|summary)\b", text))
    if has & _SUMMARY_OF and named:
        return True
    if alone and has & {"risks", "problems", "issues"} and has & {"biggest", "main", "top", "major", "big", "key", "important"}:
        return True
    return "project" in has and bool(re.search(r"\bhow (?:is|are) (?:the |our |my )?project\b|\bhow (?:do|does) (?:the |our |my )?project (?:stand|going|doing)\b", text))


def _summary(question: str, *, allowed: frozenset[str], attachments: frozenset[str], user_id: str | None, is_admin: bool) -> dict | None:
    """The project as the newest checked readings and the app's own counts say it, each with its time. None: there is no reading this person may
    see whole, so the question goes to the reader."""
    from . import access, assistant_today, learned, money_terms, technical_queries
    from . import chat_queries as Q

    scope = access.AccessScope(user_id=user_id, allowed_document_ids=frozenset(allowed), unrestricted=is_admin, query_attachment_ids=frozenset(attachments))
    if not technical_queries.enabled() or not assistant_today.allowed(scope):
        return None
    risks = re.search(r"(?i)\b(?:risks?|problems?|issues?)\b", question) is not None
    stands = not risks and re.search(r"(?i)\bhow\b|\bstat|\bsituation\b", question) is not None
    parts, how, papers = [], [], set()
    for about, name in ((assistant_today.TODAY, "To decide"), (money_terms.READING, "Money and risk")):
        shown = assistant_today.shown(scope, about)
        # a sentence over all points stands only while none of its questions changed; an old reading is no picture of today
        if shown["state"] != "ready" or not shown["headline"] or not _of_these_days(shown.get("looked_at") or shown["made_at"]):
            continue
        # three questions, three answers: where we stand is the counts and the sentence of each reading; the risks are its risks; a summary is all
        # of it. What was left out is said, and KJO's own answer to a question behind the sentence stays beside it.
        cards = [] if stands else [c for c in shown["cards"] if c["tone"] == "risk"] or shown["cards"] if risks else shown["cards"]
        left = [c for c in shown["cards"] if c not in cards]
        points = [{"text": f"{c['title']}: {c['text'] or ''}{'' if c['proven'] else ' (no quote stands behind this point)'}{' KJO has answered already: ' + ', '.join(c['answered']) + '.' if c['answered'] else ''}",
                   "to": f"/technicalQueries/{c['questions'][0]['id']}" if c["questions"] else "/dashboard"}
                  for c in sorted(cards, key=lambda c: c["tone"] != "risk")]  # fmt: skip
        if left:
            closed = sorted({q for c in left for q in c["answered"]})
            points.append({"text": f"{_n(len(left), 'point' if stands else 'other point', 'points' if stands else 'other points')} behind this on the Dashboard{f', {bare} without a quote' if (bare := sum(not c['proven'] for c in left)) else ''}.{' KJO has answered already: ' + ', '.join(closed) + '.' if closed else ''}", "to": "/dashboard"})
        # what code could not prove or count, and what changed since, stands with the sentence it is about, as on the Dashboard
        if doubt := " ".join(p for p in ((shown["note"] or "").replace(about.label, "").strip(), shown["trouble"]) if p):
            points.insert(0, {"text": f"Read this first: {doubt}", "to": None})
        if shown["limits"]:
            points.append({"text": f"What the AI could not check: {shown['limits']}", "to": None})
        if shown["against"]:
            points.append({"text": f"What speaks against this: {shown['against']}", "to": None})
        parts.append({"head": f"{name}: {shown['headline']}", "points": points})
        how.append(f"\u201c{name}\u201d was read by the AI on {_when(shown['made_at'])}{', and nothing new was found on ' + _when(shown['looked_at']) if shown.get('looked_at') else ''}. {about.label}")
        papers |= assistant_today.rests_on(scope, about)
    if not parts:
        return None
    matter = None if risks else first_matter.known(scope)
    now = _today(Q._rows(user_id, is_admin, allowed | attachments), after=matter is not None)
    if risks:  # what can cost money or time; the day's work is another question
        parts.reverse()
        how.insert(0, "The cards the AI marked as a risk stand first in each part. Nobody ranked them by money or by chance.")
    elif stands:  # where do we stand: the counts, then what they mean
        parts.insert(0, now)
    else:
        parts.append(now)
    if matter:
        parts.insert(0, _matter(matter))
        how.append(_how_first(matter))
        papers |= first_matter.rests_on(scope, matter)
    fixed = learned.in_use(user_id=user_id, is_admin=is_admin, readable=allowed | attachments, files=attachments)
    if fixed:  # the daily readings are for everybody and take no corrections
        parts.append({"head": f"{_n(fixed, 'correction', 'corrections')} by people {'is' if fixed == 1 else 'are'} in use and not in these readings.", "points": [{"text": "\u201cRead everything again now\u201d uses " + ("it." if fixed == 1 else "them."), "to": None}]})
    how.append(Q._boundary(is_admin))
    if not risks:
        how.append("The counts are the app's own.")
    return _made(question, parts, {"label": "Read everything again now", "ask": DECIDE_ASK, "note": "The AI reads every contractor question again. This takes 2 to 3 minutes."}, how, papers, True)


def _of_these_days(iso: str) -> bool:
    return datetime.now(UTC) - datetime.fromisoformat(iso) < timedelta(days=2)


def _n(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def _library(asked: list[str], scope) -> dict:
    """Is it organised, can it be searched: over the papers the person may open, by kind."""
    from . import document_register as R
    from . import document_register_list as L
    from . import states
    from .db import connect

    rows = L.all_rows(scope)
    if "documents" not in asked:
        wanted = {w.rstrip("s") for w in asked}
        rows = [r for r in rows if r["button"] in wanted]
    name = "documents" if "documents" in asked else " and ".join(asked)
    if not rows:
        return {"head": f"I find no {name} that you may open in the app.", "points": []}
    status = dict(connect().execute("SELECT id, status FROM documents").fetchall())
    ready = sum(1 for r in rows if status.get(r["document_id"]) in states.ANSWERABLE_STATES)
    stopped = sum(1 for r in rows if status.get(r["document_id"]) in states.NOT_SEARCHABLE_STATES)
    reading = len(rows) - ready - stopped
    shared = sum(1 for r in rows if L.in_need(r, "same_number"))
    numbers = len({R.number_key(r["number"]) for r in rows if L.in_need(r, "same_number")})
    bare = sum(1 for r in rows if L.in_need(r, "number"))
    kind = f"&kind={rows[0]['button']}" if len({r["button"] for r in rows}) == 1 and "documents" not in asked else ""
    points = []
    if stopped or reading:
        said = [p for p in (f"{stopped:,} cannot be searched" if stopped else "", f"{reading:,} {'is' if reading == 1 else 'are'} still being read" if reading else "") if p]
        points.append({"text": f"{' and '.join(said)}.", "to": f"/documents?needs=not_read_yet{kind}" if reading else "/documents"})
    if shared:
        points.append({"text": f"{_n(shared, 'file shares', 'files share')} {_n(numbers, 'number', 'numbers')} with another file. A person must say which one is in force.",
                       "to": f"/documents?needs=same_number{kind}"})  # fmt: skip
    if bare:
        points.append({"text": f"{_n(bare, 'file has', 'files have')} no document number on record.", "to": f"/documents?needs=number{kind}"})
    files = f"{ready:,} of {_n(len(rows), 'file', 'files')}"
    where = "in your library" if name == "documents" else f"of your {name}"
    if ready == len(rows):
        head = f"Yes, all {_n(ready, 'file', 'files')} {where} can be searched." if ready > 1 else f"Yes, the one file {where} can be searched."
    else:
        head = f"{'Mostly' if ready * 2 > len(rows) else 'Not yet'}: {files} {where} can be searched."
    return {"head": head, "points": points}


def beside(page: str | None, scope) -> dict | None:
    """What the assistant opens with on a page that is not about the contractor's questions: the same words Chat answers with (None: any other page)."""
    if page in ("review", "reports"):
        title, part = "Reviews now", _reviews(scope)
    elif page == "letters":
        title, part = "Letters now", _letters(scope, inbox.today())
    elif page in ("documents", "standards"):
        title, part = f"Can the {page} be searched?", _library([page], scope)
    elif page in ("analysis", "ingestion"):
        title, part = "Can the documents be searched?", _library(["documents"], scope)
    else:
        return None
    return {"title": title, "head": part["head"], "points": part["points"]}


def _matter(matter: dict) -> dict:
    """The matter that comes first, as on the Dashboard (`first_matter`)."""
    to = f"/technicalQueries/{matter['query_id']}" if matter["query_id"] else "/dashboard"
    points = [{"text": p, "to": at} for p, at in ((matter["words"], to), (f"Next step: {matter['do']}" if matter["do"] else None, to), (matter["known"], to)) if p]
    return {"head": f"Decide first: {matter['title'].rstrip('.')}.", "points": points}


def _how_first(matter: dict) -> str:
    return f"The matter to decide first is the one on the Dashboard, read by the AI on {_when(matter['made_at'])}: {'the first risk that a paper proves' if matter['risk'] else 'no risk is proven by a paper, so the first point that is'}, money before the rest. An engineer or the contract person checks it before anyone acts."


def _today(queries: list, after: bool = False) -> dict:
    """What waits for a person today, from the TQ and CFC page's own rows. `after`: one matter stands before it, so nothing else is called the start."""
    from . import chat_queries as Q

    rows = [r for r in queries if not r.test]
    late = sorted((r for r in rows if Q._has(Q.OVERDUE, r)), key=lambda r: (r.line["days_left"], r.row["id"]))
    due = [r for r in rows if r.owed and r.line["days_left"] == 0]
    waiting = [r for r in rows if r.status == inbox.AWAITING]
    ready = [r for r in rows if r.status == inbox.APPROVED]
    points = []
    if late:
        named = ", ".join(re.sub(r"-0+(?=\d)", "-", Q._short(r)) or Q._ref(r) for r in late[:NAMED])
        rest = len(late) - NAMED
        longest = -late[0].line["days_left"]
        points.append({"text": f"{_n(len(late), 'contractor question is', 'contractor questions are')} late: {named}{f' and {rest} more' if rest > 0 else ''}. The longest is {_n(longest, 'day', 'days')} late.",
                       "to": "/technicalQueries?show=overdue"})  # fmt: skip
    if due:
        points.append({"text": f"{_n(len(due), 'contractor question is', 'contractor questions are')} due today.", "to": "/technicalQueries?show=due"})
    if waiting:
        points.append({"text": f"{_n(len(waiting), 'reply is', 'replies are')} written and {'waits' if len(waiting) == 1 else 'wait'} for an engineer to check.", "to": "/technicalQueries?show=waiting"})
    if ready:
        points.append({"text": f"{_n(len(ready), 'approved reply has', 'approved replies have')} no sending recorded: {Q.CHECK_FIRST}.", "to": "/technicalQueries?show=approved"})
    if late:
        head = f"{'After that:' if after else 'Start today with'} the {_n(len(late), 'late contractor question', 'late contractor questions')}."
    elif due:
        head = f"{'After that:' if after else 'Start today with'} the {_n(len(due), 'contractor question', 'contractor questions')} due today."
    elif points:
        head = "Nothing is late by the dates I know."
    elif left := [r for r in rows if r.owed]:
        head = "Nothing is late or due today by the dates I know."
        dated = [r.line["days_left"] for r in left if r.line["days_left"] is not None]
        soon = f" The next is due in {_n(min(dated), 'day', 'days')}." if dated else ""
        points.append({"text": f"{_n(len(left), 'contractor question is', 'contractor questions are')} still open.{soon}", "to": "/technicalQueries"})
    else:
        head = "Nothing waits for you on the contractor questions I know."
    return {"head": head, "points": points}


def _new(scope, queries: list, today) -> dict:
    """What came into the app this week, from its own dates."""
    from . import chat_queries as Q
    from . import document_register_list as L

    first = today - timedelta(days=6)
    came = [r for r in queries if not r.test and not r.loaded and r.came and first <= r.came <= today]
    day_of = inbox.saudi_day
    added = {}
    for r in L.all_rows(scope):
        day = day_of(r["uploaded_at"]) if r["uploaded_at"] else None
        if day and first <= day <= today:
            added[r["type_words"]] = added.get(r["type_words"], 0) + 1
    total = sum(added.values())
    points = []
    if came:
        named = ", ".join(re.sub(r"-0+(?=\d)", "-", Q._short(r)) or Q._ref(r) for r in sorted(came, key=lambda r: r.came, reverse=True)[:NAMED])
        rest = len(came) - NAMED
        points.append({"text": f"{_n(len(came), 'contractor question', 'contractor questions')} came in: {named}{f' and {rest} more' if rest > 0 else ''}.", "to": "/technicalQueries?show=week"})
    if total:
        kinds = sorted(added.items(), key=lambda kv: (-kv[1], kv[0]))
        most = ", ".join(f"{n:,} {'without a clear kind' if k in ('Unknown', 'Other') else k}" for k, n in kinds[:NAMED])
        points.append({"text": f"{_n(total, 'paper was', 'papers were')} added to the library. Most: {most}.", "to": "/documents"})
    said = " and ".join(p for p in (_n(len(came), "contractor question", "contractor questions") if came else "", _n(total, "paper", "papers") if total else "") if p)
    return {"head": f"In the last 7 days {said} came in." if said else "Nothing new came into the app in the last 7 days.", "points": points}


def answer(question: str, *, allowed: frozenset[str], attachments: frozenset[str] = frozenset(), user_id: str | None = None, is_admin: bool = False, web: bool = False, alone: bool = True) -> dict | None:
    """The answer written by code (None: a question these do not know whole). `quick`: the same for the screen: parts, each a bold sentence and
    at most three points with the page that shows them, the one next step, and how it was counted. `alone`: see `asks_summary`."""
    if not web and asks_summary(question, alone=alone) and (ready := _summary(question, allowed=allowed, attachments=attachments, user_id=user_id, is_admin=is_admin)):
        return ready
    asked = read(question)
    reviews = asks_unsigned_reviews(question)
    letters_too = asked is None and not reviews and asks_letters(question)
    the_first = asked is None and not web and first_matter.asked(question)
    if the_first:
        asked = {"library": [], "today": True, "news": False, "new": False}
    if asked is None and (reviews or letters_too):
        asked = {"library": [], "today": False, "news": False, "new": False}
    if asked is None:
        return None
    if asked["news"] and web:
        return None  # the person switched the web search on: its own way asks what may be sent
    from . import access, technical_queries
    from . import chat_queries as Q

    on = technical_queries.enabled()
    if asked["today"] and not on:
        return None
    readable = allowed | attachments
    scope = access.AccessScope(user_id=user_id, allowed_document_ids=frozenset(allowed), unrestricted=is_admin, query_attachment_ids=frozenset(attachments))
    today = inbox.today()
    matter = first_matter.known(scope) if asked["today"] else None
    if the_first and matter is None:
        return None  # nothing is proven to come first: the lists answer as before
    queries = Q._rows(user_id, is_admin, readable) if on and (asked["today"] or asked["new"]) else []
    parts, how, step, named, everything = [], [], None, [], False
    if asked["library"]:
        parts.append(_library(asked["library"], scope))
        how.append("Files are counted over the library papers you may open. \"Can be searched\" means the app has read the file's words.")
    if asked["today"]:
        if matter:
            parts.append(_matter(matter))
            how.append(_how_first(matter))
            if the_first and not alone:  # it can be asked beside something else: what it covers is said
                parts[-1]["points"].append({"text": "This is over all contractor questions and letters. For one kind, ask \u201cwhat is the most urgent CFC\u201d.", "to": None})
            named += sorted(first_matter.rests_on(scope, matter))
            everything = True
        parts.append(_today(queries, after=matter is not None))
        how.append(Q._boundary(is_admin))
        undated = sum(1 for r in queries if not r.test and Q._has(Q.UNDATED, r))
        if undated:
            how.append(f"{_n(undated, 'open question has', 'open questions have')} no confirmed deadline, so {'it' if undated == 1 else 'they'} cannot show as late.")
        step = {"label": "Tell me what to decide, and why", "ask": DECIDE_ASK, "note": "I read every contractor question. This takes 2 to 3 minutes."}
    if asked["new"]:
        parts.append(_new(scope, queries, today))
        if any(r.test and r.came and today - timedelta(days=6) <= r.came <= today for r in queries):
            how.append("A record made to try the app is not counted; the page lists it.")
        how.append(f"Counted from the day each question or paper came into this app, {Q._date(today - timedelta(days=6))} to {Q._date(today)}. Papers and questions you may not open are not counted.")
    if asked["news"]:
        said, note = _news()
        parts.append(said)
        how += note
        step = step or {"label": NEW_ASK, "ask": NEW_ASK, "note": None}
    if reviews:
        parts.append(_reviews(scope))
        named += parts[-1].pop("named", [])
        how.append("One review is counted for each paper, its newest, as on the Dashboard. Papers you may not open are not counted.")
    if letters_too:
        money = _about_money(question)
        parts.append((_money_letters if money else _letters)(scope, today))
        named += parts[-1].pop("named", [])
        if money:
            how.append("What a letter is about is read from its subject, or chosen by a person. A letter with another subject can still cost money.")
            step = {"label": "Read what they say and what they can cost", "ask": MONEY_ASK, "note": "The AI reads the letters. This takes 1 to 3 minutes."}
        how.append("Counted as on the Letters page, over the letters you may open. A reply that went out another way may not be known here.")
    if not asked["news"]:
        how.append("The counts are the app's own." if matter else "Counted by the app itself. No AI wrote this.")
    return _made(question, parts, step, how, named, everything)


def _made(question: str, parts: list[dict], step: dict | None, how: list[str], named, everything: bool = False) -> dict:
    """`everything`: it repeats a reading over every question, so it reopens only for who may still see such a reading (`chat_analyst.still_open`)."""
    lines = []
    for p in parts:
        lines += [f"**{p['head']}**", *(f"- {x['text']}" for x in p["points"]), ""]
    return {
        "question": question, "retrieval_mode": "metadata", "reranked": False, "timings": {}, "candidates_considered": 0, "answer_type": "metadata",
        "answer": "\n".join(lines).strip(), "reason": REASON, "input_kind": "records_question", "examples": [], "passages": [], "seconds": 0.0,
        "context_document_ids": sorted(named),  # papers named here: a grant taken away withholds the answer too
        "quick": {"parts": parts, "next": step, "how": how, "everything": everything},
    }  # fmt: skip
