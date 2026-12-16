"""The one place in this codebase that may open a socket to the standards reader.

THE THIRD OUTBOUND LANE, and the one that carries the most. The market lane
sends an approved phrase; the answer-model lane sends retrieved passages to a
loopback host. This lane sends ONE SENTENCE OF A CLIENT'S STANDARD to
`api.anthropic.com`, so that a model can propose what the sentence states and
`reader_api.accept` can try to throw the proposal away. Nothing about that
can be sanitised: the sentence IS the payload. The only controls that mean
anything are WHETHER it may leave and WHERE it goes, and both are here.

THE SHAPE IS `market_transport.py`'s, deliberately. One file, one function,
readable in full before deciding whether to trust it. `reader_api` builds the
request - destination, headers, body, timeout, and the two-flag check - and
hands it to a callable; this module is that callable. The split means the
module that can READ a standard (`standards`, via `db`) and the module that
can SEND are never the same file, and `tests/test_socket_containment.py`
parses the source to keep it that way.

THREE GATES BEFORE A BYTE LEAVES, redundant on purpose:

  1. `available()` - both flags, checked before a client is built. With them
     off, `transport()` returns None: no client, no connection pool, no code
     path that could construct one.
  2. The host, re-checked HERE against `ReaderSettings.allowed_hosts`
     immediately before the request. `reader_api.build_request` checked the
     URL it built; this checks the URL that is about to be requested, which
     is the last thing between the destination and the socket.
  3. The OS. A firewall rule confining this process is the real control;
     this file makes an accident loud.

WHAT IS NOT SENT. No cookies, no redirects followed (a 302 is a host the
allowlist never saw), no ambient proxy, a User-Agent naming the software and
nothing about the deployment. The API key travels only in the `x-api-key`
header that `reader_api` put there, and never appears in a log or an error
raised from here.

EVERY REQUEST IS LOGGED AT WARNING, because every request is client text
leaving the machine: host, model, status, token counts and a digest of what
was sent. Never the text. `usage` on the returned callable accumulates the
same counts, so a caller can say what one standard cost before anyone runs
the corpus through this.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Mapping

import httpx

from .config import model_host_of
from .reader_api import ReaderRefused, ReaderSettings

log = logging.getLogger(__name__)

#: Names the software and nothing about who runs it or what corpus it holds.
USER_AGENT = "rag-intelligence/1.0 (standards reader; offline-first)"

#: Bytes. A Messages response for one sentence is a few KB; a megabyte is
#: something else and is refused rather than read.
MAX_RESPONSE_BYTES = 1 * 1024 * 1024


class TransportRefused(RuntimeError):
    """A request this module will not make, or an answer it will not read.
    Distinct from an HTTP error. `sent` is False when the request never
    happened, True when it did and the ANSWER was refused (too large) - the
    API may have billed for that one."""

    def __init__(self, message: str = "", *, sent: bool = False):
        super().__init__(message)
        self.sent = sent


#: CLAUDE-ONLY REASONING, NO PAID API (owner, 16 Dec 2026: "No paid Claude API, no local-model reasoning fallback"). Every AI
#: reasoning step runs on the connected Claude app (`claude_only`, `claude_host`; USD 0). So every BILLED request of this lane -
#: a Messages call, a stream, a batch create - is refused HERE, before a client is built, whatever the flags, the key, the engine
#: settings or the way back `LOCAL_REASONING_ENABLED` say. No switch turns it back on. A refused call was never sent, so
#: `unbilled` is True and `claude_spend.metered` charges nothing. Reads that cost nothing (the model list, a batch's status or
#: results, a cancel) are unchanged. Only tests of this file's own wire handling set `_PAID_API_REFUSED` False on the module.
PAID_API_WORDS = "This step runs on the Claude app; the paid API is not used"
_PAID_API_REFUSED = True


class PaidApiRefused(TransportRefused):
    """A billed Claude API request refused before anything was built or sent (Claude-only reasoning). Its text is always
    `PAID_API_WORDS`, our own sentence, so a screen may show it."""

    def __init__(self) -> None:
        super().__init__(PAID_API_WORDS, sent=False)


def refuse_paid() -> None:
    """Raises `PaidApiRefused` (nothing sent, nothing billed): the paid Claude API is never called."""
    if _PAID_API_REFUSED:
        log.info(
            "reader transport: a paid Claude API request was refused (Claude-only reasoning; nothing sent)"
        )
        raise PaidApiRefused()


def paid_refusal_in(exc: BaseException | None) -> bool:
    """True when `exc`, or an exception it was raised from, is the paid-API refusal (walks __cause__ / __context__)."""
    seen = 0
    while exc is not None and seen < 12:
        if isinstance(exc, PaidApiRefused) or str(exc) == PAID_API_WORDS:
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


def unbilled(exc: BaseException) -> bool:
    """True only when `exc` proves the API did no billable work: refused here
    before sending, a connection never made, or a 4xx rejection. Anything
    else - a read timeout, a 5xx, an oversized answer - may have been billed,
    and `claude_spend.metered` charges its worst case."""
    if isinstance(exc, ReaderRefused):
        return True
    if isinstance(exc, TransportRefused):
        return not exc.sent
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return 400 <= exc.response.status_code < 500
    return False


def available() -> bool:
    """Whether a transport can exist at all. Both flags, read the same way
    `reader_api.build_request` reads them - process environment first,
    `backend/.env` behind it - so the two never disagree."""
    cfg = ReaderSettings.from_env()
    return bool(cfg.enabled and cfg.allow_public_egress)


#: THE API'S MESSAGE IS NEVER SHOWN. A 4xx message is free text that can echo request content (a quoted field value) or a
#: credential, and rule 1 forbids document text in a log. So a rejection is reported as its TYPE plus, only for a closed list,
#: OUR OWN fixed sentence; the one pattern-matched case fills it with the numbers or the date parsed from the message. Anything
#: else is the type alone. (A 400 with no readable cause cost a day: 12 Nov 2026.)
_DIGITS = r"([0-9]{1,9})"
#: (error types that may carry a sentence, anchored regex of the API's message or None, OUR sentence with {0} {1} for the
#: parsed numbers/date). `None`: the type alone decides and nothing is read from the message.
_SAFE: tuple[tuple[tuple[str, ...], str | None, str], ...] = (
    (
        ("rate_limit_error",),
        None,
        "The Claude API is limiting the request rate; try again shortly.",
    ),
    (("overloaded_error",), None, "The Claude API is overloaded; try again shortly."),
    (("api_error",), None, "The Claude API had an internal error; try again shortly."),
    (("request_too_large",), None, "The request was too large for the Claude API."),
    (
        ("not_found_error",),
        None,
        "The Claude model was not found (its id may be wrong or retired).",
    ),
    (
        ("invalid_request_error",),
        r"Your credit balance is too low to access the Anthropic API\.(?: Please go to Plans & Billing to upgrade or purchase credits\.)?",
        "The Claude account has no credit (the owner tops it up in the Anthropic console).",
    ),
    (
        ("invalid_request_error",),
        r"You have reached your specified API usage limits\. You will regain access on ([0-9]{4}-[0-9]{2}-[0-9]{2})(?: at [0-9:]{4,8} UTC)?\.?",
        "The Claude account's usage limit is reached; access returns on {0}.",
    ),
    (
        ("invalid_request_error",),
        rf"max_tokens: {_DIGITS} > {_DIGITS}(?:, which is the maximum allowed number of output tokens for [A-Za-z0-9._\-]{{1,60}})?\.?",
        "max_tokens {0} is above the model's limit {1}.",
    ),
    (
        ("invalid_request_error",),
        rf"prompt is too long: {_DIGITS} tokens > {_DIGITS} maximum",
        "The prompt is too long: {0} tokens, the model's maximum is {1}.",
    ),
)
#: Our own sentences as patterns, so a later layer can tell one from free text.
_SENTENCES = tuple(
    re.compile(re.sub(r"\\\{[0-9]\\\}", r"[0-9-]{1,10}", re.escape(template)))
    for _, _, template in _SAFE
)


def is_fixed_sentence(text: str) -> bool:
    """True when `text` is one of OUR fixed sentences (never the API's own words)."""
    return any(p.fullmatch(text) for p in _SENTENCES)


def api_error(payload: object, status: int = 400) -> tuple[str, str]:
    """(error type, OUR fixed sentence or "") from a 4xx body already parsed as JSON; ("", "") when it is not the API's error shape.

    The API's message is only MATCHED against the closed patterns above, never passed on: no free text of the API reaches a
    log, an exception or the screen. 401 and 403 (authentication, permission) never get a sentence. The type must have the
    shape of the API's own enum, else it is dropped."""
    err = payload.get("error", {}) if isinstance(payload, dict) else {}
    if not isinstance(err, dict):
        return "", ""
    kind = str(err.get("type") or "")
    kind = kind if re.fullmatch(r"[a-z][a-z_]{0,39}", kind) else ""
    if status in (401, 403) or not kind:
        return kind, ""
    message = " ".join(str(err.get("message") or "").split())
    for types, pattern, sentence in _SAFE:
        if kind not in types:
            continue
        if pattern is None:
            return kind, sentence
        found = re.fullmatch(pattern, message)
        if found:
            return kind, sentence.format(*found.groups())
    return kind, ""


def _rejection(status: int, host: str, payload: object) -> str:
    kind, message = api_error(payload, status)
    detail = ": ".join(part for part in (kind, message) if part)
    return f"{status} from {host}" + (f" ({detail})" if detail else "")


def _json_or_none(parse, host: str):
    """`parse()` -> the parsed JSON body, or None when the body is not JSON (the status alone is reported, #655)."""
    try:
        return parse()
    except (ValueError, TypeError) as exc:  # #655: the status alone is reported
        log.debug("error body from %s was not JSON (%s)", host, type(exc).__name__)
        return None


def _raise_rejected(status: int, host: str, response, parse, body: Mapping) -> None:
    """A 4xx: the status, the host, the API's error type and short message in the error and in one log line; never the
    request (the log line carries only the model id and a digest)."""
    said = _rejection(status, host, _json_or_none(parse, host))
    log.warning(
        "standards reader: rejected, %s model=%s digest=%s",
        said,
        body.get("model"),
        _digest(body),
    )
    raise httpx.HTTPStatusError(said, request=response.request, response=response)


def _digest(body: Mapping) -> str:
    """A fingerprint of what left, for the audit line. Not the text."""
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:12]


def transport():
    """A callable `(url, headers=..., body=..., timeout=...) -> dict`, or None.

    None IS THE DEFAULT AND None IS SAFE: `reader_api.call_claude` is never
    handed a callable when the flags are off, so the off state is the absence
    of a transport rather than the presence of an unused one.

    The callable carries `.usage` - calls, input_tokens, output_tokens,
    bytes_sent - accumulated across every request it makes.
    """
    if not available():
        return None

    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "bytes_sent": 0}

    def _send(url: str, *, headers: Mapping[str, str], body: Mapping, timeout: float) -> dict:
        refuse_paid()  # Claude-only reasoning: the paid API is never called
        if not available():
            # Somebody kept a reference across a settings change. Belt and
            # braces; `transport()` already refused to build this.
            raise TransportRefused(
                "standards reader egress is disabled; both "
                "STANDARDS_READER_ENABLED and STANDARDS_READER_ALLOW_PUBLIC_EGRESS "
                "must be true")

        # GATE 2. `build_request` checked the URL it built; this checks the
        # URL about to be requested, against the same one allowlist.
        allowed = ReaderSettings.from_env().allowed_hosts
        host = model_host_of(url)
        if not url.startswith("https://") or host not in allowed:
            raise ReaderRefused(
                f"reader transport refuses host {host!r}; allowed {allowed!r}")

        sent_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        sent_headers.update(dict(headers or {}))
        payload = json.dumps(dict(body), ensure_ascii=False).encode("utf-8")

        with httpx.Client(
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,   # a 302 is a host the allowlist never saw
            cookies=None,             # nothing about one request may shape the next
            trust_env=False,          # no ambient HTTP_PROXY routing this elsewhere
        ) as client:
            response = client.post(url, headers=sent_headers, content=payload)

        if response.status_code >= 400:
            # The status, the HOST, and the API's error TYPE. Never the URL,
            # never the headers - the key is in the headers and this string
            # reaches a log - and never the error MESSAGE, which is free text
            # the provider writes and could echo a request field. The type is
            # a fixed enum (`authentication_error`, `invalid_request_error`,
            # `rate_limit_error`...) and is what a reader of the log needs:
            # the first real call failed with a bare "400" that took a second
            # probe to read as "credit balance too low".
            _raise_rejected(response.status_code, host, response, response.json, body)
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise TransportRefused(
                f"response from {host} is {len(response.content)} bytes, over "
                f"the {MAX_RESPONSE_BYTES} limit", sent=True)

        decoded = response.json()
        counts = decoded.get("usage") if isinstance(decoded, dict) else None
        counts = counts if isinstance(counts, Mapping) else {}
        usage["calls"] += 1
        usage["input_tokens"] += int(counts.get("input_tokens") or 0)
        usage["output_tokens"] += int(counts.get("output_tokens") or 0)
        usage["bytes_sent"] += len(payload)
        log.warning(
            "standards reader: sent %d bytes to %s model=%s status=%d "
            "in=%s out=%s digest=%s",
            len(payload), host, body.get("model"), response.status_code,
            counts.get("input_tokens"), counts.get("output_tokens"), _digest(body))
        return decoded

    _send.usage = usage
    return _send


def stream(url: str, *, headers: Mapping[str, str], body: Mapping, timeout: float, cancel=None):
    """The Messages API as a stream: yield each server-sent event's data.

    THE SAME THREE GATES AS `transport()`'s callable, in the same order, and
    the same audit line (sent once the stream ends, with `cancelled` when the
    reader stopped it). No second path to the socket: this is the same file,
    the same host check, the same client settings. `cancel` (a
    threading.Event) closes the connection - the provider stops generating
    and bills only what it produced.
    """
    import threading

    refuse_paid()  # Claude-only reasoning: the paid API is never called
    if not available():
        raise TransportRefused(
            "standards reader egress is disabled; both "
            "STANDARDS_READER_ENABLED and STANDARDS_READER_ALLOW_PUBLIC_EGRESS "
            "must be true")
    allowed = ReaderSettings.from_env().allowed_hosts
    host = model_host_of(url)
    if not url.startswith("https://") or host not in allowed:
        raise ReaderRefused(f"reader transport refuses host {host!r}; allowed {allowed!r}")

    sent_headers = {"User-Agent": USER_AGENT, "Accept": "text/event-stream"}
    sent_headers.update(dict(headers or {}))
    payload = json.dumps({**dict(body), "stream": True}, ensure_ascii=False).encode("utf-8")
    counts = {"input_tokens": None, "output_tokens": None}
    received = 0
    cancelled = False
    finished = threading.Event()
    client = httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False,
                          cookies=None, trust_env=False)
    opened: dict = {}

    def _trace(name: str, info: dict) -> None:
        # The TCP connection as it opens, so Stop can shut its socket down
        # even while the request still waits for its first byte - closing the
        # client from another thread does not interrupt a blocked read.
        if name == "connection.connect_tcp.complete":
            opened["stream"] = info.get("return_value")

    def _watch() -> None:
        import socket as _socket

        while not finished.is_set():
            if cancel.wait(0.1):
                sock = opened["stream"].get_extra_info("socket") if opened.get("stream") else None
                if sock is not None:
                    try:
                        sock.shutdown(_socket.SHUT_RDWR)
                    except OSError as exc:  # #655: already closed by the peer
                        log.debug("cancel: socket shutdown skipped (%s)", type(exc).__name__)
                client.close()
                return

    if cancel is not None:
        threading.Thread(target=_watch, daemon=True).start()
    status = 0
    try:
        with client.stream("POST", url, headers=sent_headers, content=payload,
                           extensions={"trace": _trace}) as response:
            status = response.status_code
            if status >= 400:
                _raise_rejected(
                    status, host, response, lambda: json.loads(response.read()), body
                )
            for line in response.iter_lines():
                if cancel is not None and cancel.is_set():
                    cancelled = True
                    return
                received += len(line)
                if received > MAX_RESPONSE_BYTES:
                    raise TransportRefused(
                        f"stream from {host} passed the {MAX_RESPONSE_BYTES} byte limit", sent=True)
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if event.get("type") == "message_start":
                    usage = (event.get("message") or {}).get("usage") or {}
                    counts["input_tokens"] = usage.get("input_tokens")
                elif event.get("type") == "message_delta":
                    counts["output_tokens"] = (event.get("usage") or {}).get("output_tokens")
                yield event
    except (httpx.TransportError, RuntimeError):
        if cancel is not None and cancel.is_set():
            cancelled = True
            return
        raise
    finally:
        finished.set()
        client.close()
        log.warning(
            "standards reader: streamed %d bytes to %s model=%s status=%d "
            "in=%s out=%s digest=%s%s",
            len(payload), host, body.get("model"), status,
            counts["input_tokens"], counts["output_tokens"], _digest(body),
            " cancelled" if cancelled else "")


def list_models(*, timeout: float | None = None) -> list[str]:
    """The model ids this key may use (GET /v1/models), through the same gates
    as `transport()`: both flags, https, allowed host. Ids only - nothing else
    from the response is returned or logged.

    `timeout` (seconds) overrides the reader's own for a quick reachability
    check (`vision_reader.reader_status`): a status line must not hang for
    the length of a page read. Costs no tokens either way."""
    from .reader_api import build_models_request  # the one request builder

    if not available():
        raise TransportRefused("standards reader egress is disabled")
    request = build_models_request()
    host = model_host_of(request["url"])
    if not request["url"].startswith("https://") or host not in ReaderSettings.from_env().allowed_hosts:
        raise ReaderRefused(f"reader transport refuses host {host!r}")
    sent_headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **request["headers"]}
    with httpx.Client(timeout=httpx.Timeout(request["timeout"] if timeout is None else timeout),
                      follow_redirects=False,
                      cookies=None, trust_env=False) as client:
        response = client.get(request["url"], headers=sent_headers)
    if response.status_code >= 400:
        raise httpx.HTTPStatusError(f"{response.status_code} from {host}",
                                    request=response.request, response=response)
    log.warning("standards reader: listed models at %s status=%d", host, response.status_code)
    return [str(m.get("id")) for m in response.json().get("data", []) if isinstance(m, dict)]


# ------------------------------------------------------ Message Batches API
#
# The same lane, the same three gates, for many requests at once at half the
# price (owner order 2026-09-25: the one-time scope records of every held
# standard). Three calls - create, retrieve, results - each through `_gated`:
# both flags, https, allowed host, no redirects / cookies / proxy. The body of
# a create is the list of Messages bodies `reader_api.build_request` built;
# nothing here adds text. Logged: counts, bytes and a digest - never a prompt,
# never an answer, never the key.

#: Bytes. The results file of a few hundred scope records is a few MB.
MAX_BATCH_RESULTS_BYTES = 64 * 1024 * 1024
BATCHES_SUFFIX = "/batches"


def _gated(method: str, url: str, *, headers: Mapping[str, str], timeout: float,
           content: bytes | None = None, limit: int = MAX_RESPONSE_BYTES):
    """One request through the gates; returns the httpx response."""
    if not available():
        raise TransportRefused(
            "standards reader egress is disabled; both "
            "STANDARDS_READER_ENABLED and STANDARDS_READER_ALLOW_PUBLIC_EGRESS "
            "must be true")
    host = model_host_of(url)
    if not url.startswith("https://") or host not in ReaderSettings.from_env().allowed_hosts:
        raise ReaderRefused(f"reader transport refuses host {host!r}")
    sent = {"User-Agent": USER_AGENT, "Accept": "application/json", **dict(headers or {})}
    with httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False,
                      cookies=None, trust_env=False) as client:
        response = (client.post(url, headers=sent, content=content) if method == "POST"
                    else client.get(url, headers=sent))
    if response.status_code >= 400:
        kind = ""
        try:
            err = response.json().get("error", {})
            kind = str(err.get("type") or "") if isinstance(err, dict) else ""
        except ValueError as exc:  # #655: the status alone is reported
            log.debug("error body from %s was not JSON (%s)", host, type(exc).__name__)
        raise httpx.HTTPStatusError(f"{response.status_code} from {host}" + (f" ({kind})" if kind else ""),
                                    request=response.request, response=response)
    if len(response.content) > limit:
        raise TransportRefused(f"response from {host} is {len(response.content)} bytes, over the {limit} limit",
                               sent=True)
    return response


def batch_create(messages_url: str, *, headers: Mapping[str, str], requests: list[dict],
                 timeout: float = 120.0) -> dict:
    """POST `{"requests": [{"custom_id", "params"}]}` to the Message Batches
    endpoint beside `messages_url` (the URL `reader_api.build_request` built).
    Returns the batch object (id, processing_status, ...)."""
    refuse_paid()  # Claude-only reasoning: the paid API is never called
    url = messages_url.rstrip("/") + BATCHES_SUFFIX
    body = {"requests": list(requests)}
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    response = _gated("POST", url, headers=headers, timeout=timeout, content=payload)
    decoded = response.json()
    log.warning("standards reader: batch create sent %d bytes (%d requests) to %s status=%d digest=%s",
                len(payload), len(body["requests"]), model_host_of(url), response.status_code, _digest(body))
    return decoded


def batch_retrieve(messages_url: str, batch_id: str, *, headers: Mapping[str, str],
                   timeout: float = 60.0) -> dict:
    """GET one batch's status object."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", batch_id or ""):
        raise TransportRefused("batch id is not a plain identifier")
    url = messages_url.rstrip("/") + BATCHES_SUFFIX + "/" + batch_id
    response = _gated("GET", url, headers=headers, timeout=timeout)
    decoded = response.json()
    counts = decoded.get("request_counts") if isinstance(decoded, dict) else None
    log.warning("standards reader: batch status %s at %s status=%d counts=%s",
                decoded.get("processing_status") if isinstance(decoded, dict) else None,
                model_host_of(url), response.status_code, json.dumps(counts, sort_keys=True))
    return decoded


def batch_cancel(
    messages_url: str,
    batch_id: str,
    *,
    headers: Mapping[str, str],
    timeout: float = 60.0,
) -> dict:
    """POST a batch's cancel. Requests already finished stay finished, and billed; the batch ends once the rest stop."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", batch_id or ""):
        raise TransportRefused("batch id is not a plain identifier")
    url = messages_url.rstrip("/") + BATCHES_SUFFIX + "/" + batch_id + "/cancel"
    response = _gated("POST", url, headers=headers, timeout=timeout, content=b"")
    decoded = response.json()
    log.warning(
        "standards reader: batch cancel at %s status=%d",
        model_host_of(url),
        response.status_code,
    )
    return decoded


def batch_results(results_url: str, *, headers: Mapping[str, str], timeout: float = 300.0) -> list[dict]:
    """GET the JSONL results file of an ended batch. `results_url` comes from
    the API's own answer, so it is held to the same https + allowed-host gate
    as every other URL here."""
    response = _gated("GET", results_url, headers=headers, timeout=timeout, limit=MAX_BATCH_RESULTS_BYTES)
    rows = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    kinds: dict[str, int] = {}
    tokens_in = tokens_out = 0
    for row in rows:
        result = row.get("result") or {}
        kinds[str(result.get("type"))] = kinds.get(str(result.get("type")), 0) + 1
        usage = (result.get("message") or {}).get("usage") or {}
        tokens_in += int(usage.get("input_tokens") or 0)
        tokens_out += int(usage.get("output_tokens") or 0)
    log.warning("standards reader: batch results %d rows from %s status=%d types=%s in=%d out=%d",
                len(rows), model_host_of(results_url), response.status_code, json.dumps(kinds, sort_keys=True),
                tokens_in, tokens_out)
    return rows
