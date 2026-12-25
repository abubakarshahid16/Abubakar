"""What an answer says about itself, in the words the Chat screen shows.

OWNER ORDER 2026-09-26 (chat redesign, section 2f): every assistant turn
carries - additively; every older field stays - what kind of answer it is, the
one grey line saying what was used and how long it took, its sources as
numbered chips, how many of its points were found on the page, the steps it
went through, and which engine wrote it at what cost.

EVERY FIELD IS DERIVED FROM WHAT HAPPENED, never asserted. The used-line names
the documents the answer actually drew on, counted by their recorded role (a
role not recorded is counted as a document, never guessed). `verification` is
reported only where it is literally true: a verbatim quotation IS on its page,
so an extract answer's points are its passages; generated prose gets a count
only once its claims are checked against the page, and until then it gets
none - a count of citation numbers that exist is not a count of points found.

No document TEXT is added here: sources carry ids, names, pages and clauses,
all of which the passages already hold, so `chat.referenced_document_ids`
withholds a turn exactly as before when access is revoked.
"""
from __future__ import annotations

from pathlib import PurePath

from . import document_names, front_matter
from .db import connect

DOCUMENT = "document"
GENERAL = "general"
WEB = "web"
MIXED = "mixed"
REWRITE = "rewrite"
ACTION = "action"
RECORDS = "records"
ANSWER_KINDS = (GENERAL, DOCUMENT, WEB, MIXED, REWRITE, ACTION, RECORDS)

_SUBMITTAL = "CONTRACTOR_SUBMITTAL"
_STANDARD = "COMPANY_STANDARD"


def _seconds(value) -> str:
    try:
        s = float(value)
    except (TypeError, ValueError):
        return ""
    return f"{s:.0f} s" if s >= 1 else "under 1 s"


def _roles(document_ids: list[str]) -> dict[str, dict]:
    if not document_ids:
        return {}
    marks = ",".join("?" * len(document_ids))
    rows = connect().execute(
        f"""SELECT d.id, {document_names.shown_sql('d')} AS filename, c.document_role, c.document_number, c.title
            FROM documents d LEFT JOIN document_classification c ON c.document_id = d.id
            WHERE d.id IN ({marks})""", list(document_ids)).fetchall()
    return {r["id"]: dict(r) for r in rows}


def display_name(meta: dict) -> str:
    """The document's recorded title, else its filename without the extension."""
    title = (meta.get("title") or "").strip()
    if title:
        return title
    return PurePath(meta.get("filename") or "document").stem


def _what_was_checked(document_ids: list[str], meta: dict[str, dict], *, picked: bool = True) -> str:
    if not picked:
        # nothing was picked: no document is "yours"; the counts are by what the library says each document is
        contracts = sum(1 for d in document_ids if (meta.get(d) or {}).get("document_role") == "CONTRACT_DOCUMENT")
        standards = sum(1 for d in document_ids if (meta.get(d) or {}).get("document_role") == _STANDARD)
        other = len(document_ids) - contracts - standards
        parts = [f"{n} {word}" for n, word in ((contracts, "contract document" if contracts == 1 else "contract documents"),
                                                (standards, "standard" if standards == 1 else "standards"),
                                                (other, "other document" if other == 1 else "other documents")) if n]
        if not parts:
            return "documents"
        return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    submittals = sum(1 for d in document_ids if (meta.get(d) or {}).get("document_role") == _SUBMITTAL)
    standards = sum(1 for d in document_ids if (meta.get(d) or {}).get("document_role") == _STANDARD)
    other = len(document_ids) - submittals - standards
    parts = []
    if submittals:
        parts.append("your submittal" if submittals == 1 else f"{submittals} submittals")
    if standards:
        parts.append("1 standard" if standards == 1 else f"{standards} standards")
    if other:
        parts.append(("1 document" if other == 1 else f"{other} documents")
                     if parts else ("your document" if other == 1 else f"{other} documents"))
    if not parts:
        return "your documents"
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _answer_passages(result: dict) -> list[dict]:
    """The passages the answer USED, in the order its source numbers refer to."""
    kind = result.get("answer_type")
    if kind in ("generated", "comparison") or (kind == "cancelled" and result.get("answer") and result.get("cited")):
        return list(result.get("passages") or [])  # stopped, with a checked answer already shown: its source numbers lead somewhere
    if kind == "extract":
        return list(result.get("answer_passages") or
                    ([result["passage"]] if result.get("passage") else []))
    return []


def used_passages(result: dict) -> list[dict]:
    """The passages an answer actually used, whatever its tier - extract
    (`passage`/`answer_passages`) or generated/comparison (`passages`).
    Public so another module answering per-side (`chat_comparison`) can ask
    "what did this side's own answer actually use" without a second
    dispatch on `answer_type`."""
    return _answer_passages(result)


def sources(result: dict) -> list[dict]:
    """Numbered source chips. For generated prose the numbers are the [S#]
    the model cited against; for a quotation, the passages quoted."""
    if result.get("answer_type") == "web":
        # the web lane numbers its own sources: site, date, link - never a document
        return list(result.get("sources") or [])
    used = _answer_passages(result)
    if not used:
        return []
    meta = _roles(sorted({p["document_id"] for p in used}))
    cited = set(result.get("cited") or [])
    from . import evidence_authority

    kinds = evidence_authority.of_passages(used)  # what each source IS (owner, 2 Dec 2026, corrective action 2)
    out = []
    for n, (p, kind) in enumerate(zip(used, kinds, strict=True), start=1):
        m = meta.get(p["document_id"], {})
        out.append({
            "n": n,
            "kind": DOCUMENT,
            "document_id": p["document_id"],
            "display_name": display_name({**m, "filename": m.get("filename") or p.get("filename")}),
            "document_number": m.get("document_number"),
            "page": p.get("page_start"),
            "page_end": p.get("page_end"),
            "clause": p.get("section"),
            "locator": p.get("locator"),
            "text_source": p.get("text_source"),
            "ocr_min_conf": p.get("ocr_min_conf"),
            "url": None,
            # extract: every quoted passage is the answer; generated: the ones
            # the model actually cited, the rest were supplied and left unused
            "cited": result.get("answer_type") == "extract" or n in cited,
            # Claude lane: the exact words each verified point stood on
            "quotes": [c["quote"] for c in (result.get("claims") or []) if c.get("n") == n],
            "rows": [],
            "authority": kind,
            "authority_words": evidence_authority.shown_words(kind) or None,  # nothing for "unknown"
        })
    return out


def verification(result: dict) -> dict | None:
    """{verified, total} only where it is literally true - see module doc.
    Generated prose carries one only when its claims were quote-checked
    (`answer.verify_claims`, the Claude lane)."""
    if result.get("verification") is not None:
        return result["verification"]
    if result.get("answer_type") == "extract":
        quoted = _answer_passages(result)
        if not quoted:
            return None
        # Every quoted passage is on its page by definition; it is a point
        # FOUND only when it answers the question. Front matter the question
        # did not ask about (a foreword, a revision history) is quoted
        # accurately and answers nothing, and was shown with a green tick
        # (#610) - it is counted in the total, never as verified.
        question = result.get("question") or ""
        answering = sum(1 for p in quoted if not front_matter.demoted(p, question))
        return {"verified": answering, "total": len(quoted), "method": "verbatim quotation"}
    return None


def steps(result: dict) -> list[dict]:
    """What the answer went through, in plain words, as it actually happened."""
    kind = result.get("answer_type")
    if result.get("retrieval_mode") == "claude_tools":
        # Claude-first (2026-09-27): the tool CALLS THEMSELVES are the real
        # steps ("Read the whole document", "Checked cited standards", ...),
        # built by `chat_claude_first` as they happen - never the fixed
        # search/rerank/read narrative below, which assumes a single
        # retrieval pass this pipeline does not make.
        return list(result.get("steps") or [])
    if kind in (None, "guidance", "web", "web_consent"):
        return []
    if found := result.get("analysis"):  # `chat_analyst`: it searched nothing here, it read the list and opened papers
        return [{"label": label, "count": found.get(n), "done": True} for n, label in (("questions", "Read the contractor questions"), ("papers", "Opened papers"), ("pages", "Read pages")) if found.get(n)]
    if kind == "metadata":
        return [{"label": "Counted from your library", "count": None, "done": True}]
    out = [{"label": "Searched your documents",
            "count": result.get("candidates_considered"), "done": True}]
    if result.get("reranked"):
        out.append({"label": "Ranked the closest passages", "count": None, "done": True})
    read = len(result.get("passages") or []) or len(_answer_passages(result))
    if read:
        out.append({"label": "Read the best sources", "count": read, "done": True})
    if kind == "generated":
        out.append({"label": "Wrote the answer from them", "count": None, "done": True})
    if kind == "comparison":
        out.append({"label": "Searched each named side on its own", "count": None, "done": True})
    return out


def answer_kind(result: dict) -> str:
    route = result.get("route")
    if route in (REWRITE, ACTION, RECORDS, WEB) or result.get("answer_type") in ("web", "web_consent"):
        return WEB if route == WEB or result.get("answer_type") in ("web", "web_consent") else route
    if result.get("answer_type") in ("guidance", "general"):
        return GENERAL
    return DOCUMENT


def _engine(result: dict) -> str:
    return "Claude" if result.get("provider") == "claude" else "The AI on this computer"


#: WHICH ENGINE WROTE AN ANSWER, on every answer (live walk of release d17e373a, 16 Dec 2026: the answer did not say it; only the
#: choice box above the chat did, and that is what was ASKED for, not what answered). From the answer's own record (`model`, the
#: model the server called; `provider`), never from the choice box: an answer no model wrote (a count, a quotation, nothing found)
#: says so.
ENGINE_CODE, ENGINE_LOCAL, ENGINE_CLAUDE_APP, ENGINE_CLAUDE_API = "code", "local", "claude_app", "claude_api"
ENGINE_CLAUDE = "claude"  # Claude, its route not in the record (an older record): no lane is claimed
ENGINE_CODE_WORDS = "code, from your library's records (no AI)"
_APP_MARK = "(through MCP"  # `claude_host.MODEL_PREFIX`: the Claude app connected to this computer, USD 0


def engine(result: dict) -> dict:
    """{kind, model, words}: the engine that wrote this answer, from the server's own record of the call."""
    from . import model_words

    model = str(result.get("model") or "").strip()
    if not model:
        # a record that holds no model: a generated answer says "model not recorded"; a count or quotation no model wrote says code
        if result.get("provider") == "claude":
            # the lane the answer's record names; never the paid API's wording for a record that does not say the API ran (MR23,
            # 16 Dec 2026: a summary asked of the Claude app, no model recorded, read as the API)
            if result.get("lane") == model_words.APP:
                return {"kind": ENGINE_CLAUDE_APP, "model": None, "words": model_words.words(model_words.APP, None)}
            if result.get("lane") == model_words.API or (result.get("cost_usd") or 0) > 0:
                return {"kind": ENGINE_CLAUDE_API, "model": None, "words": model_words.words(model_words.API, None)}
            return {"kind": ENGINE_CLAUDE, "model": None, "words": f"Claude ({model_words.NOT_RECORDED}; route not recorded)"}
        if result.get("answer_type") == "generated":
            return {"kind": ENGINE_LOCAL, "model": None, "words": model_words.words(model_words.LOCAL, None)}
        return {"kind": ENGINE_CODE, "model": None, "words": ENGINE_CODE_WORDS}
    if _APP_MARK in model:
        return {"kind": ENGINE_CLAUDE_APP, "model": model, "words": model_words.words(model_words.APP, model_words.app_model_name(model))}
    if result.get("provider") == "claude" or model.lower().startswith("claude"):
        return {"kind": ENGINE_CLAUDE_API, "model": model, "words": model_words.words(model_words.API, model)}
    return {"kind": ENGINE_LOCAL, "model": model, "words": model_words.words(model_words.LOCAL, model)}


def _comparison_line(result: dict) -> str | None:
    """What a compare REALLY searched, from its own per-side results: every
    named side that had a search run, and how many of those found text. The
    ordinary "Checked N" counts only documents that produced passages, which
    for a compare would claim fewer than were searched."""
    sides = (result.get("comparison") or {}).get("sides") or []
    if not sides:
        return None
    searched = [s for s in sides if s.get("searched", s.get("answer_type") != "not_in_library")]
    if not searched:
        return None
    found = sum(1 for s in searched if (s.get("source_count") or 0) > 0)
    reps = [(s.get("document_ids") or [None])[0] for s in searched]
    reps = [r for r in reps if r]
    if len(reps) == len(searched):
        what = _what_was_checked(reps, _roles(reps))
    else:
        what = "1 document" if len(searched) == 1 else f"{len(searched)} documents"
    line = f"Searched {what}, found text in {found if found else 'none'}"
    absent = len(sides) - len(searched)
    if absent:
        line += (", 1 named document not among those you can read" if absent == 1
                 else f", {absent} named documents not among those you can read")
    return line


def used_line(result: dict) -> str:
    """The one grey line above the answer: what was used, and how long it took."""
    kind = result.get("answer_type")
    route = result.get("route")
    took = _seconds(result.get("seconds"))
    tail = f" · {took}" if took else ""
    if read := result.get("analysis"):
        q, n, p = (read.get(k, 0) for k in ("questions", "pages", "papers"))
        opened = f" and opened {n} page{'' if n == 1 else 's'} of {p} paper{'' if p == 1 else 's'}" if n else ""
        return f"Read {q} contractor question{'' if q == 1 else 's'} you may see{opened}" + tail
    if result.get("document_comparison"):
        compared = result["document_comparison"]
        n = sum(1 for d in compared.get("documents") or [] if d.get("status") == "compared")
        k = compared.get("values_compared", sum(1 for v in compared.get("values") or [] if v.get("status") in ("same", "different")))
        return f"Compared {n} selected documents · {k} value{'' if k == 1 else 's'} compared by code" + tail
    if result.get("summary_coverage"):
        coverage = result["summary_coverage"]
        processed = coverage.get("processed", 0)
        requested = coverage.get("requested", 0)
        cited = coverage.get("cited_documents", 0)
        if kind == "generated":
            lead = "Partial summary · " if coverage.get("complete") is False else ""
            return f"{lead}Processed {processed} of {requested} selected documents · {cited} cited" + tail
        return f"Collection summary incomplete · {processed} of {requested} documents processed" + tail
    if kind == "guidance":
        return ""   # small talk needs no header
    if kind == "cancelled":
        return "Stopped" + tail
    if kind == "web_consent":
        return "Nothing has been sent"
    if kind == "web" and result.get("used_line"):
        return result["used_line"] + tail
    if route == RECORDS:
        n = len(result.get("records") or [])
        return f"Searched your workflow records · {n} found" + tail
    if route == ACTION and kind in ("general", "generated"):
        return "Drafted from the previous answer" + tail
    if route == REWRITE and kind == "generated":
        return "Rewrote the answer from the same sources" + tail
    if kind == "general":
        prefix = ("General knowledge" if route == REWRITE
                  else "General knowledge, not from your documents")
        return f"{prefix} · {_engine(result)}" + tail
    if kind == "metadata":
        records = result.get("input_kind") == "records_question"  # chat_records: reviews, queries, papers by kind
        return ("Read from the app's records" if records else "Counted from your library") + ", not from document text" + tail
    if kind == "comparison":
        line = _comparison_line(result)
        if line:
            return line + tail
    if result.get("contract_coverage"):
        from . import chat_contracts

        return chat_contracts.used_line(result["contract_coverage"]) + tail
    used = _answer_passages(result)
    if used:
        ids = list(dict.fromkeys(p["document_id"] for p in used))
        unpicked_investigation = result.get("retrieval_mode") == "agentic" and not result.get("picked")
        line = f"Checked {_what_was_checked(ids, _roles(ids), picked=not unpicked_investigation)}"
        if kind == "generated" and result.get("provider") == "claude":
            line += " · Claude"
        return line + tail
    if kind == "model_unavailable":
        return "Searched your documents · the answer model could not answer" + tail
    return "Searched your documents · nothing found that answers this" + tail


def suggestions(result: dict) -> list[str]:
    """Two or three next questions. Plain, honest, never a claim."""
    kind, route = result.get("answer_type"), result.get("route")
    if kind == "guidance":
        # Fix 1 (2026-09-27): up to 3 document examples plus one general one
        # - `intent.example_questions` never returns more than 4, so this is
        # not a truncation, just naming the ceiling `examples` already has.
        return list(result.get("examples") or [])[:4]
    if route in (REWRITE, ACTION, RECORDS):
        return []
    if kind in ("extract", "generated"):
        return ["Write that as a comment", "What else is missing?", "Explain simply"]
    if kind == "general":
        return ["Give me that in points", "Check against my documents"]
    return []


def draft(result: dict) -> dict | None:
    """An action answer's draft, for the reader to confirm (section 2g).
    Nothing is written anywhere until they do."""
    if result.get("route") != ACTION or not result.get("answer"):
        return None
    ai = rests_on_ai_reading(result)
    text = result["answer"]
    if ai and not text.startswith(AI_READING_PREFIX):
        text = f"{AI_READING_PREFIX} {text}"  # a comment written from an AI's reading says so, in the draft itself
    return {"type": "comment", "text": text, "status": "draft", "ai_reading": ai,
            "source_ids": [s["document_id"] for s in sources(result) if s.get("document_id")]}


#: Said in a drafted or filed comment, a rewrite and a report when a source is an AI's reading of a picture (6 Dec 2026).
AI_READING_PREFIX = "From an AI reading of the picture, to be checked:"
AI_READING_NOTICE = ("This answer uses an AI's reading of a picture (AI reading of the picture, to be checked), not the "
                     "document's own text")


def rests_on_ai_reading(result: dict) -> bool:
    """Does any passage the answer cites (every passage when none is named) carry an AI's reading of a picture?"""
    passages = [p for p in _answer_passages(result) if isinstance(p, dict)]
    cited = set(result.get("cited") or [])
    chosen = [p for n, p in enumerate(passages, start=1) if n in cited] if cited else passages
    return any(p.get("ai_reading") for p in chosen)


#: Why a point was not shown, in a manager's words (keys: substrings of the reasons `answer.verify_claims` records in `removed_points`).
_UNVERIFIED_WHY = (
    ("no quoted source", "It gave a figure, code or abbreviation but did not quote where it came from, so there was nothing to check it against."),
    ("promises an action", "It promised to do something instead of answering."),
    ("citation numbers with no words", "It pointed to a source without quoting any words from it."),
    ("source number that does not exist", "It pointed to a source that was not among the pages read."),
    ("page image not found", "The words it quoted were not found in the picture of the page."),
    ("quoted words not found", "The words it quoted were not found on the page it pointed to."),
    ("unit does not match", "The number is on the page, but with a different unit."),
    ("figure in it is not on the cited page", "A figure in it does not appear on the page it pointed to."),
    ("opposite", "It says the opposite of the words it quotes."),
    ("whose content was removed", "A heading or lead-in whose points could not be checked."),
)
UNVERIFIED_FALLBACK = "It could not be checked against the page."
MAX_UNVERIFIED = 20
CUT_AT = 2000  # `answer.verify_claims` stores each removed point up to this many characters; a longer one is cut WITH a mark


def unverified_points(result: dict) -> list[dict]:
    """The statements the evidence check did not show, kept so the person can open them ("not verified"), each with the reason in
    plain words. Never part of the answer text and never a source. At most 20, each at most 400 characters (as stored)."""
    out: list[dict] = []
    for p in result.get("removed_points") or []:
        if not isinstance(p, dict) or not str(p.get("text") or "").strip():
            continue
        why = str(p.get("why") or "")
        plain = next((words for key, words in _UNVERIFIED_WHY if key in why), UNVERIFIED_FALLBACK)
        text = str(p["text"]).strip()
        out.append({"text": text[:CUT_AT] + ("…" if len(text) > CUT_AT else ""), "reason": plain, "cut": len(text) > CUT_AT})
    return out[:MAX_UNVERIFIED]


def unverified_more(result: dict) -> int:
    """How many points were not listed (past the first `MAX_UNVERIFIED`): said on the screen, never dropped silently."""
    n = sum(1 for p in result.get("removed_points") or [] if isinstance(p, dict) and str(p.get("text") or "").strip())
    return max(0, n - MAX_UNVERIFIED)


def present(result: dict) -> dict:
    """The additive fields, ready to merge into the answer and its payload."""
    notices = list(result.get("notices") or [])
    if rests_on_ai_reading(result) and not any("AI reading of the picture" in n for n in notices):
        notices.append(AI_READING_NOTICE)  # a rewrite or an action keeps the mark the first answer carried
    return {
        "answer_kind": answer_kind(result),
        "used_line": used_line(result),
        "sources": sources(result),
        "verification": verification(result),
        "steps": steps(result),
        "suggestions": suggestions(result),
        "draft": draft(result),
        "notices": notices,
        "cost_usd": result.get("cost_usd"),
        "engine": engine(result),
        "unverified_points": [] if result.get("unverified_hidden") else unverified_points(result),
        "unverified_more": 0 if result.get("unverified_hidden") else unverified_more(result),
    }
