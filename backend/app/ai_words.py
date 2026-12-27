"""ONE NAME FOR THE AI (owner, 25 Dec 2026: "wherever there is Claude written, use the word AI"; the exact name is for the system owner
only). The app's insides keep naming the engine: the run records, the spend ledger, the approvals and the audit say exactly which engine
was used and whether text left the computer. What a PERSON gets says "the AI". So the name is changed at the places where words leave
the server, never in the records:

  every JSON answer and every event of the chat stream   `PlainAiNames` (added last in main.py, so it runs outermost)
  a comment sheet                                        `shown`: its data, before the file is built and compared
  a report, a check e-mail                               `written` / `engine`: the app's own lines only

A document's own words are never changed: a quotation, a page's text, a file name or a title keeps every letter (`DOCUMENT_WORDS`), and a
person called Claude keeps that name. Keys and codes ("claude", "claude-opus-5-6" standing alone) are not words and stay, as the screens
read them; the screens never print them (frontend/src/aiName.test.ts).

It never says that text stays on this computer when it does not: "sent to Claude" becomes "read by the AI".
Way back: PLAIN_NAMES_ENABLED=false.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import brand
from .config import settings

_NAME = re.compile(r"claude|anthropic", re.IGNORECASE)
_ID = r"claude-[a-z0-9][\w.-]*\w"
#: A code or a key standing alone ("claude", "claude_mcp", "claude-opus-5-6"): what the screens compare, never shown.
_CODE = re.compile(r"(?:claude|anthropic)[\w.:/-]*")
_MODEL = r"(?:Opus|Sonnet|Haiku|Fable)(?: \d+(?:\.\d+)?)?"
#: Someone's own name: "Jean-Claude", "Mr. Claude", "Claude Dupont".
_PERSON = re.compile(
    r"\b[A-Z][a-zé]+-Claude\b|\b(?:Mr|Mrs|Ms|Dr|Eng|Engr|M|Mme)\.? Claude\b"
    r"|\b[A-Z][A-Za-z\u00e9-]+, Claude(?=$|[,;.)\n])|\b[Ss]igned by Claude\b|\bClaude (?!API\b|MCP\b|USD\b)[A-Z]{3,}\b"
    r"|\bClaude (?!Opus|Sonnet|Haiku|Fable|Code|Batch|Only|Could|Did|Is|Was)[A-Z][a-zé]+(?!\w)"
)
_AFTER_ARTICLE = re.compile(
    r"(?:\b(?:the|a|an|no|any|each|every|old|paid|whole|this|that|stored|connected|connect|own)|/)\s*$",
    re.IGNORECASE,
)
_NOUN = re.compile(
    r" (?:account|access|key|connection|lane|calls?|draft|start|steps?|models?|reader|batch|spend\w*|spending|run|chat|address|path|route|setting"
    r"|program|subscription|approval|answers?|reviews?|reply|web|reasoning|service|USD|sign-in|helper|app)\b"
)
_THIS_COMPUTER = (
    r"(?: (?:connected to|on|through) this computer)?(?: \((?:MCP|through MCP)\))?"
)

_KIND = r"(?:large|AI|language|model|assistant|system)"
_MADE = r"(?:made|built|developed|created|trained)"
#: Here the thought is over: nothing after it depends on the words that go.
_ENDS = r"(?=\s*(?:[.,;:!?)]|$)| and\b| or\b)"

#: In order: the long ways of naming it first.
_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(a), b)
    for a, b in (
        (r"\bAI reviewer on Claude\b", "AI reviewer"),
        # Chat about itself: "I'm built on Claude, a model made by Anthropic" became "built on the AI, a model made by The AI service" (live,
        # 27 Dec 2026). The maker is left out only where the sentence stands without it; everywhere else the verb stays, with "an outside company".
        (
            rf", (?:which is )?(?:(?:a|an|the)(?: {_KIND}){{1,4}} )?{_MADE} by Anthropic{_ENDS}",
            "",
        ),
        (rf"(\b(?:a|an|the)(?: {_KIND}){{0,3}} (?:model|assistant|system)) {_MADE} by Anthropic{_ENDS}", r"\1"),
        (rf"\b({_MADE}) by Anthropic\b", r"\1 by an outside company"),
        (
            rf"\b(I(?:['\u2019]m| am)) Claude(?: {_MODEL})?(?=\s*(?:[.!?]|$)|, (?:a|an|the|your)(?: \w+)? (?:AI|assistant)\b)",
            rf"\1 {brand.APP_NAME}",
        ),
        (
            rf"\b(built on|based on|powered by|running on|run on) (?:Anthropic['\u2019]s )?Claude(?: {_MODEL})?{_ENDS}",
            r"\1 an AI model",
        ),
        (r"^claude_\w+: ", ""),
        (
            rf"\bClaude \((?:{_ID}|[^()]*(?:not recorded|not reported)[^()]*|{_MODEL})\)(?:,? through the Claude (?:app|API))?",
            "Claude",
        ),
        (rf"\bClaude {_MODEL}", "Claude"),
        (
            r"\bClaude,? through the (?:connected )?Claude app\b" + _THIS_COMPUTER,
            "Claude",
        ),
        (rf"\s{{0,3}}\((?:{_ID}|Anthropic)\)", ""),
        (r"\bOpen the Claude app on this computer\b", "Connect the AI"),
        (r"\bopen the Claude app on this computer\b", "connect the AI"),
        (
            r"\bOpen Terminal, run claude, and sign in\b",
            "Sign in to it again on the app's computer",
        ),
        (r'\brun "claude auth login" there\b', "sign in there"),
        (
            r"\b([Oo])pen (?:the Claude app|it) to use Claude\b",
            r"connect it to use Claude",
        ),
        (r"\s{0,3}\(the Claude app connected to this computer\)", ""),
        (r"\s{0,3}\(Claude app(?:, subscription)?\)", ""),
        (r"\b([Tt])he (?:connected )?Claude app\b" + _THIS_COMPUTER, r"\1he AI"),
        (r"\bClaude app\b" + _THIS_COMPUTER, "AI"),
        (r"\b([Tt])he (?:paid )?Claude API", r"\1he paid AI service"),
        (r"\bClaude API\b", "paid AI service"),
        (r"\bClaude through MCP\b", "Claude"),
        (r"\bsent to (?:the )?Claude\b(?: \(Anthropic\))?(?!')", "read by the AI"),
        (r"\bsend (it|them|this contract) to Claude\b", r"let the AI read \1"),
        (r"\bleaves this computer for Claude\b", "is read by the AI"),
        (r"\bleave this computer for Claude\b", "are read by the AI"),
        (r"\bthe Anthropic console\b", "the AI account"),
        (r"\bAnthropic\b", "The AI service"),
        (r"\bClaude-(only|lane)\b", r"AI-\1"),
        (rf"\b{_ID}", "the AI"),
    )
)
#: A quotation inside the app's own sentence: 'the paper says "Approved by Claude"'.
_QUOTATION = re.compile(
    r'(?<=(?:says|hows|eads|ates|ires) )(?:"[^"\n]*"|\u201c[^\u201d\n]*\u201d)|(?<=(?:says|hows|eads|ates|ires): )(?:"[^"\n]*"|\u201c[^\u201d\n]*\u201d)'
)
_WHO = re.compile(
    rf"Claude(?: \([^()]*\)| {_MODEL})(?: through the Claude (?:app|API))?"
)
_SENTENCE_START = re.compile(r"(?:^|[.!?:]\s+|\n\s*|[\u201c\"(]|[·|]\s*)$")


def _the_ai(text: str) -> str:
    out, at = [], 0
    for found in re.finditer(r"\bClaude\b", text):
        # a few characters each way are enough, and a long text stays quick
        before = text[max(0, found.start() - 40) : found.start()]
        after = text[found.end() : found.end() + 40]
        out.append(text[at : found.start()])
        at = found.end()
        first = bool(_SENTENCE_START.search(before))
        if _AFTER_ARTICLE.search(before):
            word = (
                "the AI" if re.search(r"\bconnect\s*$", before, re.IGNORECASE) else "AI"
            )
        elif _NOUN.match(after) or (first and re.match(r"\s*(?:$|[:·|)])", after)):
            word = "AI"
        else:
            word = "The AI" if first else "the AI"
        out.append(word)
    return "".join(out) + text[at:]


def plain(text: str) -> str:
    """`text` with "the AI" where it names Claude; anything else, a bare code and a person's name are returned as they are."""
    if not _NAME.search(text) or _CODE.fullmatch(text):
        return text
    if _WHO.fullmatch(
        text
    ):  # a name in a list, joined into a sentence by the reader ("Written by" ...)
        return "the AI"
    people: list[str] = []

    def keep(found: re.Match[str]) -> str:
        people.append(found.group())
        return f"\x00{len(people) - 1}\x00"

    said = _PERSON.sub(keep, _QUOTATION.sub(keep, text))
    for rule, to in _RULES:
        said = rule.sub(to, said)
    said = _the_ai(said)
    said = re.sub(r"\b([Aa]) (AI\b)", r"\1n \2", said)
    said = re.sub(r"\b([Tt]he) the AI\b", r"\1 AI", said)
    if text[:1].isupper() and said.startswith("the AI"):
        said = "T" + said[1:]
    return re.sub(r"\x00(\d+)\x00", lambda m: people[int(m.group(1))], said)


#: Keys that hold a document's words: everything under them, at any depth, stays letter for letter.
_QUOTED = frozenset(
    {
        "quote", "quotes", "quoted", "quotation", "exact_quote", "paper_quote", "clause_quote", "rule_quote", "quote_paper", "quote_rule", "excerpt",
        "excerpts", "original", "original_text", "source_text", "clause_text", "page_text", "raw", "raw_text", "paper_text", "text_on_page",
        "words_on_page", "snippet", "paper_says", "paper_value", "rule_text", "check_text", "requirement",
    }
)  # fmt: skip
#: The same by the shape of the key, so that a new one is safe too: "contractor_evidence_text", "stored_rule_text", "field_value", "quote_b".
_QUOTED_KEY = re.compile(
    r".*(?:quote|quotes|excerpt|snippet|source_text|evidence_text|rule_text|rule_stored|\w_value)|quote_(?:a|b|other)"
)
#: Lists of sources: their "text" and "words" are a document's; what the app says about them is not.
_SOURCES = frozenset(
    {"evidence", "sources", "passages", "passage", "citations", "cited"}
)
#: A name something is found by, or a person's own words. "model" holds codes the screens compare; no screen prints it as it is.
DOCUMENT_WORDS = _QUOTED | {
    "filename", "file_name", "file", "name", "title", "document_title", "doc_title", "document_name", "sheet", "subject", "question",
    "question_text", "body", "body_text", "content_text", "sender", "from_name", "to_name", "author", "username", "display_name", "email", "owner",
    "tag", "document", "path", "model", "models",
}  # fmt: skip
#: On the pages of a contractor's question the reply is opened in an editor and saved again, and a sentence is sent back to be ticked:
#: these must come back exactly as they are stored.
_REPLY_WORDS = frozenset({"answer", "sentence", "edited_question", "edited_answer"})


def clean(
    value: Any, key: str = "", also: frozenset[str] = frozenset(), source: bool = False
) -> Any:
    """`value` with every sentence of the app cleaned and every document's word as it is. `also`: more keys to leave alone."""
    if key in _QUOTED or _QUOTED_KEY.fullmatch(key):
        return value
    if isinstance(value, str):
        return (
            value
            if key in DOCUMENT_WORDS
            or key in also
            or (source and key in ("text", "words"))
            else plain(value)
        )
    source = source or key in _SOURCES
    if isinstance(value, list):
        return [clean(v, key, also, source) for v in value]
    if type(value) is tuple:
        return tuple(clean(v, key, also, source) for v in value)
    if isinstance(value, dict):
        return {k: clean(v, str(k), also, source) for k, v in value.items()}
    return value


def shown(value: Any) -> Any:
    """What a file is written FROM (a review's view, its points). Cleaned before the file is built and compared, never after: the
    completeness check compares each cell with the same words."""
    return clean(value) if settings.plain_names_enabled else value


def engine(model: Any) -> str:
    """The AI behind a stored model name, for a report: "the AI" for the engine whose name is not shown, else the name as recorded."""
    name = str(model or "")
    return "the AI" if settings.plain_names_enabled and _NAME.search(name) else name


def written(text: str) -> str:
    """The words of a report or an e-mail the app wrote."""
    return plain(text) if settings.plain_names_enabled else text


#: The engine setting itself keeps the exact name; it is for an administrator only (`api/review_model.py`).
EXACT_NAME_PATHS = ("/api/admin/review-model",)
#: A paper's own pages, pieces and clauses, word for word.
_PAPER_TEXT_PATHS = re.compile(
    r"/api/(?:documents|standards)/[^/]+/(?:pages|chunks?|clauses)(?:/.*)?"
)


def _as_it_is(path: str) -> bool:
    return path.startswith(EXACT_NAME_PATHS) or bool(_PAPER_TEXT_PATHS.fullmatch(path))


_REPLY_PATHS = re.compile(r"/api/technical-quer.*")
#: A letter's draft is opened in an editor and saved again, too, and it names people and papers.
_LETTER_PATHS = re.compile(r"/api/letters/.*")
_LETTER_WORDS = frozenset({"letter", "references", "blanks"})


def _own_words(path: str) -> frozenset[str]:
    return _REPLY_WORDS if _REPLY_PATHS.match(path) else _LETTER_WORDS if _LETTER_PATHS.match(path) else frozenset()


def _json(body: bytes, also: frozenset[str] = frozenset()) -> bytes:
    if not _NAME.search(body.decode("utf-8", "ignore")):
        return body
    try:
        said = clean(json.loads(body), also=also)
    except ValueError:
        return body
    return json.dumps(said, ensure_ascii=False, separators=(",", ":")).encode()


def _events(chunk: bytes) -> bytes:
    lines = chunk.split(b"\n")
    return b"\n".join(
        b"data: " + _json(line[5:].strip()) if line.startswith(b"data:") else line
        for line in lines
    )


class PlainAiNames:
    """The words of every JSON answer and chat event, changed as they leave. Files pass untouched: an original paper is never changed."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if (
            scope["type"] != "http"
            or not settings.plain_names_enabled
            or _as_it_is(scope["path"])
        ):
            await self.app(scope, receive, send)
            return
        start: dict | None = None
        kind = ""
        held: list[bytes] = []

        async def out(message: dict) -> None:
            nonlocal start, kind
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message["headers"]}
                of = headers.get(b"content-type", b"").split(b";")[0]
                kind = (
                    ""
                    if b"content-encoding" in headers
                    else {
                        b"application/json": "json",
                        b"text/event-stream": "events",
                    }.get(of, "")
                )
                if (
                    kind == "json"
                ):  # its length may change: the start waits for the whole body
                    start = message
                    return
            elif message["type"] == "http.response.body":
                if kind == "events":
                    message = {**message, "body": _events(message.get("body", b""))}
                elif kind == "json":
                    held.append(message.get("body", b""))
                    if message.get("more_body"):
                        return
                    body = _json(
                        b"".join(held),
                        _own_words(scope["path"]),
                    )
                    assert start is not None
                    if scope["method"] != "HEAD":
                        start["headers"] = [
                            (
                                k,
                                str(len(body)).encode()
                                if k.lower() == b"content-length"
                                else v,
                            )
                            for k, v in start["headers"]
                        ]
                    await send(start)
                    message = {
                        "type": "http.response.body",
                        "body": body,
                        "more_body": False,
                    }
            await send(message)

        await self.app(scope, receive, out)
