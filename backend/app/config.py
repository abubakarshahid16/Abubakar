from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .settings_ext import SettingsExt, answer_affecting_when_changed


class ModelHostRefused(RuntimeError):
    """A model endpoint this system will not talk to.

    Deliberately NOT an `httpx` error. An HTTP error means the request
    happened and failed; this means it never happened, and the two must not be
    collapsed - `analysis._generate_or_refuse` turns an `httpx.HTTPError` into
    a polite "the model is unavailable", which is exactly the wrong answer for
    a misconfigured destination. A refusal has to be loud.
    """


class NotificationConfigError(RuntimeError):
    """SMTP notifications were enabled without a complete configuration."""


class SmtpTlsRefused(NotificationConfigError):
    """#440: the SMTP lane could not set up verified TLS, so nothing was sent."""


class UnsafeBindRefused(RuntimeError):
    """The server was told to listen beyond this machine with nobody signing in."""


#: Host header values that always name this machine. `testserver` (the
#: TestClient's name) is deliberately NOT here: the tests add it through
#: `tests/env_isolation.isolate`, so a production default never trusts it.
LOOPBACK_HOST_HEADERS = frozenset({"localhost", "127.0.0.1", "::1"})

#: Bind addresses that mean "every interface" - not a name a browser uses.
WILDCARD_BINDS = frozenset({"0.0.0.0", "::", ""})


def is_loopback_bind(host: str) -> bool:
    """Whether binding `host` keeps the port on this machine."""
    h = (host or "").strip().strip("[]").lower()
    if h in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def host_header_name(value: str) -> str:
    """The host part of a Host header, lowercased, port removed.

    `[::1]:8000` -> `::1`; `localhost:5173` -> `localhost`; a bare IPv6
    literal with no brackets is taken whole.
    """
    v = (value or "").strip().lower()
    if v.startswith("["):
        end = v.find("]")
        return v[1:end] if end > 0 else ""
    if v.count(":") == 1:
        return v.split(":", 1)[0]
    return v


def trusted_host_names(cfg: "Settings") -> frozenset[str]:
    """Every Host header value this server answers. Read per request.

    DNS REBINDING is why this exists. The server binds loopback, but a web
    page on `attacker.example` can re-point its own name at 127.0.0.1 and
    then read this API from the victim's browser as a same-origin request -
    CORS never applies, and under `AUTH_MODE=disabled` every document is
    served. The browser still sends `Host: attacker.example`, so refusing any
    name this machine was not configured to be called closes it.
    """
    names = set(LOOPBACK_HOST_HEADERS)
    bind = (cfg.host or "").strip().strip("[]").lower()
    if bind not in WILDCARD_BINDS:
        names.add(bind)
    names.update(h.strip().lower() for h in (cfg.allowed_hosts or "").split(",")
                 if h.strip())
    return frozenset(names)


#: Host names that mean "this machine" without being an IP literal.
#: `localhost` only. NOT any name a resolver happens to point at 127.0.0.1: a
#: DNS name is somebody else's to change, and a check that trusts resolution
#: is a check whose answer can be edited from outside the machine.
LOOPBACK_NAMES = frozenset({"localhost"})


def model_host_of(url: str) -> str:
    """The host a request to `url` would actually be sent to, parsed properly.

    PARSED, NEVER SPLIT. `market_providers._host_of` extracts a host with
    `split("://")` / `split("@")` / `split(":")`, and that is a live bypass
    bug: `https://evil.test?@api.openalex.org/` has the authority
    `evil.test` (the `?` starts the query, so the `@` is inside it), while the
    hand-parser reads everything after the last `@` and reports
    `api.openalex.org`. It approves one host and requests another. This
    function asks `urllib.parse` - the same parser httpx uses to decide where
    to connect - so the string that is checked and the string that is dialled
    cannot disagree.

    Returns the lowercased host, or "" when the URL names none.
    """
    return (urlsplit(url).hostname or "").lower()


def check_model_url(
    url: str,
    *,
    allow_remote: bool = False,
    allowed_hosts: tuple[str, ...] = (),
) -> tuple[str, str | None]:
    """Validate the answer-model endpoint. Returns `(base_url, remote_host)`.

    `remote_host` is None for the normal loopback case and the host name when
    a deliberately permitted non-loopback host was accepted - the caller uses
    it to decide whether an audit row is owed. Anything else raises
    `ModelHostRefused`.

    THE PROMISE THIS ENFORCES. README:14 and ADR-0002 say client document
    content never leaves this machine. The prompt posted to this endpoint
    carries retrieved passages verbatim (`answer._build_prompt`,
    `synthesis.build_prompt`), so this URL is the largest outbound lane in the
    system and it was an unvalidated `.env` string with a loopback *default*
    and no check of any kind. One wrong `OLLAMA_URL` sent document text to an
    arbitrary host, silently. See docs/status-honesty-audit.md entry 25.

    WHY NON-LOOPBACK IS REFUSED BY DEFAULT AND NOT MERELY WARNED ABOUT. A
    model on another host - however private the network - is the ADR's
    forbidden "hosted inference API" as far as the client's documents are
    concerned: the passages leave this machine, and no wording of "private
    subnet" changes what left. So loopback-only is the default and the
    refusal is total. A deployment that genuinely runs the model on another
    box must say so TWICE, on the market lane's two-flag precedent:
    `answer_model_allow_remote_host` (this deployment permits it at all) and
    `answer_model_allowed_hosts` (this exact destination). One careless edit
    cannot open the lane, and using it writes an audit row.

    Errors name the HOST and never the whole URL: a URL can carry credentials
    or a key in a query string, and these strings reach logs and API
    responses. Same rule as `market_transport._fetch`.
    """
    parts = urlsplit(url.strip())

    if parts.scheme not in ("http", "https"):
        raise ModelHostRefused(
            f"answer model URL has scheme {parts.scheme!r}; only http and "
            f"https are usable, and a missing scheme means the value is not a "
            f"URL at all"
        )

    host = (parts.hostname or "").lower()
    if not host:
        raise ModelHostRefused("answer model URL names no host; refusing to guess one")

    # Credentials in the URL are refused rather than stripped. A value shaped
    # like `http://user:pass@host` is either an accident or a proxy nobody
    # documented; sending a prompt built from client documents through it is
    # not something to do on a silent guess. Checked BEFORE the loopback test
    # so `http://user:pass@127.0.0.1` is refused too.
    if parts.username or parts.password:
        raise ModelHostRefused(
            f"answer model URL for host {host!r} carries embedded "
            f"credentials; refused (the value is not echoed, it may hold a "
            f"secret)"
        )

    # A base URL is a scheme, a host and a port. A path, query or fragment
    # here means the value is not what this setting is for - and it is also
    # the shape the `?@` bypass hides in, so refusing it closes that family
    # of value twice over, independently of the parse.
    if parts.path.strip("/") or parts.query or parts.fragment:
        raise ModelHostRefused(
            f"answer model URL for host {host!r} carries a path, query or "
            f"fragment; this setting is a base URL (scheme, host, port) and "
            f"the request path is appended by the transport"
        )

    loopback = host in LOOPBACK_NAMES
    if not loopback:
        try:
            loopback = ipaddress.ip_address(host.strip("[]")).is_loopback
        except ValueError:
            loopback = False   # a name that is not `localhost`: not loopback

    base = f"{parts.scheme}://{parts.netloc}"
    if loopback:
        return base, None

    if not allow_remote:
        raise ModelHostRefused(
            f"answer model host {host!r} is not loopback. The prompt sent to "
            f"this host contains retrieved document passages, and ADR-0002 "
            f"says client document content never leaves this machine. Set "
            f"answer_model_allow_remote_host=true AND list the host in "
            f"answer_model_allowed_hosts to override deliberately; the "
            f"override is audited."
        )
    if host not in tuple(h.lower() for h in allowed_hosts):
        raise ModelHostRefused(
            f"answer model host {host!r} is not in answer_model_allowed_hosts. "
            f"Permitting remote inference is not permitting every host: the "
            f"flag says this deployment may, the list says which."
        )
    return base, host

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def shared_backend_dir(backend: Path = BACKEND_DIR) -> Path:
    """The MAIN checkout's `backend/` when this code runs from a git worktree.

    #315: each `git worktree` has its own `backend/data/`, so a ledger kept
    there is one ledger per checkout - a script run from a worktree checked
    the owner's USD 20 total cap against its own nearly empty file while the
    main checkout's showed USD 7.79 spent. A worktree's `.git` is a FILE
    (`gitdir: <main>/.git/worktrees/<name>`); its `commondir` names the main
    repository's `.git`, whose parent is the main checkout. Anything that does
    not read as exactly that shape answers `backend` itself: no git, a normal
    clone, a main checkout without a `backend/` (the guess is never wider).
    """
    marker = backend.parent / ".git"
    try:
        if not marker.is_file():
            return backend
        text = marker.read_text(encoding="utf-8").strip()
        if not text.startswith("gitdir:"):
            return backend
        gitdir = Path(text[len("gitdir:"):].strip())
        if not gitdir.is_absolute():
            gitdir = (marker.parent / gitdir).resolve()
        common_file = gitdir / "commondir"
        common = ((gitdir / common_file.read_text(encoding="utf-8").strip()).resolve()
                  if common_file.is_file() else gitdir.parent.parent)
    except OSError:
        return backend
    candidate = common.parent / "backend"
    return candidate if common.name == ".git" and candidate.is_dir() else backend


class Settings(SettingsExt, BaseSettings):
    # ANCHORED, like every other path in this class. It was `".env"` - a
    # relative path, resolved by pydantic-settings against the process working
    # directory - while `data_dir`, `db_path` and the model directories were
    # all built from BACKEND_DIR. So the database and the models were found
    # wherever the process started, and the file deciding whether anyone needs
    # to log in was not.
    #
    # Launched from the repository root, `backend/.env` was simply not read:
    #
    #     from repo root :  auth_mode = disabled       secret len = 0
    #     from backend/  :  auth_mode = demo_required  secret len = 64
    #
    # A security control that can be switched on and stay off, with no error
    # and no log line. The startup guard in auth.py that refuses a weak secret
    # under `demo_required` could not help, because it never saw
    # `demo_required` - the same mechanism that disabled the control also
    # bypassed its guard.
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # Bind loopback only. Never 0.0.0.0 - document content must not be reachable.
    # ENFORCED, not only advised: a non-loopback bind under AUTH_MODE=disabled
    # is refused at startup unless `allow_unauthenticated_network_bind` is set.
    host: str = "127.0.0.1"
    port: int = 8000
    #: Extra names the server may be addressed by, comma-separated (the Host
    #: header check - see `trusted_host_names`). localhost, 127.0.0.1, ::1
    #: and a named `host` are always trusted; empty is the right value for a
    #: laptop. Add a name only when a browser really reaches this server by it.
    allowed_hosts: str = ""
    #: The deliberate override for serving the network with nobody signing
    #: in. Every caller would see every document. Off, and should stay off.
    allow_unauthenticated_network_bind: bool = False
    #: /docs, /redoc and /openapi.json describe every route. Served only under
    #: AUTH_MODE=disabled (a developer's machine) unless this is set.
    api_docs_enabled: bool = False

    data_dir: Path = BACKEND_DIR / "data"
    upload_dir: Path = BACKEND_DIR / "data" / "uploads"
    db_path: Path = BACKEND_DIR / "data" / "rag_intelligence.sqlite"

    embed_model_dir: Path = BACKEND_DIR / "models" / "e5-small"

    # ------------------------------------------------------------------ OCR
    #: Weights are VENDORED and addressed by explicit path. RapidOCR resolves
    #: an unset model_path by downloading from modelscope.cn on first
    #: construction, which fails on an air-gapped machine at the first
    #: recognition rather than at install. Staged by scripts/fetch_models.py.
    #: `disabled` (default) or `demo_required`. Disabled must behave exactly as
    #: the system did before authorisation existed, so every pre-existing test
    #: passes unchanged with it off - which is what proves the enforcement is
    #: additive, and what makes the rollback a config change rather than a
    #: revert. The enforcement path runs in BOTH modes; only the contents of
    #: the scope differ.
    auth_mode: str = "disabled"

    #: HMAC signing key for bearer tokens. Empty is FINE under `disabled` and
    #: refused at STARTUP under `demo_required` - a system that boots and then
    #: rejects everyone looks broken, and one that boots with a guessable key
    #: looks like it is working. See auth.check_secret_or_refuse.
    auth_secret: str = ""
    #: Eight hours, and no refresh token: a refresh flow makes short tokens
    #: tolerable, a long token is the alternative to it. A Tier 2 answer takes
    #: ~50 s and an ingest runs for minutes, so a short token means a login
    #: screen appearing in the middle of a demo.
    auth_token_seconds: int = 8 * 60 * 60
    auth_cookie_secure: str = "auto"  # auto | true | false (auth.cookie_plan)
    #: Failed logins per email before a lockout, and the window. In memory,
    #: never a table: a row per failed login would let anyone who can reach
    #: the port write to the SQLite file ingestion is using.
    auth_max_attempts: int = 8
    auth_lockout_seconds: int = 300

    # Gmail OAuth configuration is read from backend/.env into Settings,
    # without exporting the client secret to child processes.
    gmail_client_id: str = ""
    gmail_client_secret: str = Field(default="", repr=False)
    gmail_redirect_uri: str = ""
    #: THE WAY-BACK SWITCH FOR THE WHOLE TECHNICAL-QUERY FEATURE (order 14; owner, 25 Nov 2026). OFF (default): no technical-query route
    #: does any work (404), no mailbox poller starts, no tables are made, no menu entry is shown, and no Gmail call opens a socket.
    technical_queries_enabled: bool = False
    #: The engine of a technical query's draft answer ("local" or "claude"; owner approved the Claude lane on #1584 comment 7170031292).
    #: Local by default. "claude" is honoured only when REASONING_PROVIDER lets this step use Claude (`claude`, or `per_task` with this
    #: setting), for the contract documents the engineer chooses for that one query (its own consent record), under the claude_spend caps.
    technical_query_draft_engine: str = "local"

    ocr_model_dir: Path = BACKEND_DIR / "models" / "ocr"
    ocr_det_model: str = "PP-OCRv6_det_tiny.onnx"
    #: The recogniser is the open decision. PP-OCRv6 ships no English model, so
    #: this multilingual one can emit CJK into an English document - measured:
    #: 凤, 日, ≦ for "Save". `en_PP-OCRv5_rec_mobile.onnx` cannot, by
    #: construction, at 2.16 s/page against 0.90. Switch when the client
    #: confirms whether the corpus contains Arabic. See ADR-0005.
    ocr_rec_model: str = "PP-OCRv6_rec_tiny.onnx"
    ocr_cls_model: str = "ch_ppocr_mobile_v2.0_cls_mobile.onnx"

    #: 150, measured, not assumed. 300 dpi produced WORSE text on these
    #: documents for 39% more time and 186 MB more RSS - it splits words and
    #: drops letters from proper names. See ADR-0005.
    ocr_dpi: int = 150
    #: Kept ON. Turning it off saved 1% and changed the output on 2 of 12
    #: pages; a 1% saving is not worth a behaviour change.
    ocr_use_cls: bool = True
    #: Bounded explicitly. Never -1: that takes all 12 logical cores and
    #: allocates a per-thread arena each, which is how the reranker came to
    #: reserve 829 MB for a 22 MB model.
    # Laptop-safe defaults: OCR is CPU-heavy and a second worker competes with
    # the local answer model for all cores and memory.
    ocr_threads: int = 1
    ocr_rec_batch: int = 2
    ocr_max_side_len: int = 2000
    #: A drawing sheet (A3 side or longer) is recognised in parts at full size, with the English recogniser (`sheet_ocr`): made 2,000
    #: dots long as a whole, its tags cannot be read. The way back: OCR_SHEETS_IN_PARTS=false.
    ocr_sheets_in_parts: bool = True
    ocr_sheet_rec_model: str = "en_PP-OCRv5_rec_mobile.onnx"
    #: Memory-bound, not CPU-bound, and ONE - corrected by measuring the real
    #: stage rather than one worker in isolation. Isolated workers peaked at
    #: 524-549 MB, which suggested two would fit in the 1.15 GiB free at demo
    #: time. Running the actual stage measured the WHOLE operation, parent plus
    #: children at their simultaneous peak: 1,399 MB for two workers against
    #: 598 MB for one. Two do not fit. NOT scaled to cores - that is how the
    #: reranker came to reserve 829 MB for a 22 MB model.
    ocr_processes: int = 1
    ocr_batch_size: int = 8
    #: Characters outside this script in recognised text are a recognition
    #: failure, not a curiosity. Counted and flagged, never deleted.
    ocr_expected_script: str = "latin"
    #: OCR ROUTING (audit F6), decided per page by `ocr.route_page`. A page is
    #: recognised when its text layer is under `ocr_min_usable_chars`, OR when
    #: raster images cover at least `ocr_image_coverage_min` of the page AND
    #: the text layer is thin for it - under `ocr_max_text_density` characters
    #: per square inch of page, or text blocks covering under
    #: `ocr_max_text_to_image_area` of the image area. The second rule is the
    #: scanned page carrying a digital header, footer or DCC stamp (238 chars,
    #: never read under the old count-only rule). A normal text page has no
    #: large image and never reaches it; a scan that already carries an
    #: invisible OCR text layer is dense text over the image and is not
    #: recognised again. Changing these changes which pages are read: bump
    #: nothing, but run `scripts/reroute_ocr.py` so stored pages are re-decided.
    ocr_min_usable_chars: int = 100
    ocr_image_coverage_min: float = 0.5
    ocr_max_text_density: float = 6.0
    ocr_max_text_to_image_area: float = 0.10

    #: A per-page mean/min confidence hides a SINGLE badly-read word inside an
    #: otherwise good page: one wrong digit in a pressure rating can sit next
    #: to 40 confidently-read words and the page average still looks fine.
    #: RapidOCR already scores every individual word box (`res.scores`); this
    #: is the threshold below which a box counts toward `page_ocr.low_conf_boxes`
    #: instead of being discarded after the mean/min are taken. RapidOCR's
    #: recognition score is 0-1; 0.70 is a starting point, not a measured
    #: number - `ocr.recognise_batch` stores it as data (like mean/min already
    #: are) so it can be tuned from real counts later, never hidden.
    ocr_low_conf_threshold: float = 0.70

    #: THE ANSWER MODEL'S ADDRESS, AND THE ONE OUTBOUND URL ON THE QUERY PATH
    #: THAT CARRIES DOCUMENT TEXT. Validated by `check_model_url`, at startup
    #: (below) and again immediately before every request
    #: (`model_transport`). The default has always been loopback; what was
    #: missing was anything that made the default a rule.
    ollama_url: str = "http://127.0.0.1:11434"
    #: Does this DEPLOYMENT permit the answer model to live on another host.
    #: False, and false means refused rather than warned about: the passages in
    #: the prompt would leave this machine. Two settings on the
    #: `market_live_enabled` / `market_allow_public_egress` precedent, so
    #: opening this lane cannot be one careless edit.
    answer_model_allow_remote_host: bool = False
    #: WHICH host, if the flag above is set. Empty by default, so the flag
    #: alone still refuses everything. Checked with a real URL parser, never a
    #: string split - see `model_host_of`.
    answer_model_allowed_hosts: tuple[str, ...] = ()
    #: ONE local default (owner, 25 Nov 2026 23:25: "let us not use the 35 billion parameter model, it crashes memory"): the
    #: 9B model for Chat's local answers, technical-query drafts and the general review on Local only (lead-4, 26 Nov 2026: the
    #: 14B did not finish a valve review on this Mac, 3 of 3 runs stopped by the swap rule; the 9B finished in 32.5 minutes
    #: with no swap rise). The 14B and the 35B stay installed and are loaded only when chosen (ANSWER_MODEL or Review model).
    answer_model: str = "qwen3.5:9b-q4_K_M"
    answer_prompt_variant: str = "default"
    #: Resident size of the answer model: the 9B MEASURED at 5.35 GB in the engine with a 28,672-token window (26 Nov 2026
    #: 07:33 PKT, /api/ps; Chat's 8,192-token window needs less); the 14B was 11.10 GB, the 35B about 24 GB. Warns BEFORE
    #: Explain is pressed. Set it with ANSWER_MODEL when pinning another model.
    answer_model_ram_bytes: int = 5_350_000_000

    # ---------------------------------------------------------- AI task runner
    # (#644). Small strict model tasks run from a background queue by
    # `ai_task_runner`. The model is a SETTING, never code: "qwen3.5:2b" by
    # default (the owner's decision of 2026-10-09), "qwen3.5:4b" or a larger
    # local model by changing this one value.
    ai_task_model: str = "qwen3.5:2b"
    #: The model the P1-AI exam (eval/p1ai, #674) asks. A setting, never a
    #: constant: the final choice is benchmarked on the Mac Studio (#683).
    p1_ai_model: str = "qwen3.5:2b"
    #: About this many words of source text per task. Longer input is refused
    #: by name (never cut silently): the caller splits it into passages.
    ai_task_max_words: int = 300
    #: Seconds a task may take. A reply after this is "could not read".
    ai_task_timeout_s: float = 120.0
    #: How long the model stays loaded between the tasks of ONE batch. When the
    #: batch ends the runner unloads it (keep_alive 0).
    ai_task_batch_keep_alive: str = "10m"
    #: The queue pauses below this much free memory, so a chat answer is never
    #: starved by background work.
    ai_task_min_free_ram_gb: float = 1.5
    #: #141 a part limited by its own scope sentence to one construction
    #: (`ai_applicability.division_gate`). ON (#805 rule 1); off: nothing changes; a part not read or past the limit is HELD.
    ai_division_scope_enabled: bool = True
    ai_answer_reuse_enabled: bool = True  # order 205: off for the final client test
    ai_division_scope_max_per_run: int = 120
    scope_type_words_rule_enabled: bool = False  # order 210 draft, off
    #: #645 clause to check: for a clause sentence with no stored limit that
    #: the review could not decide, the model PROPOSES a check (the local runner; in a Claude-lane run Claude when
    #: AI_CLAUSE_REVIEW_ENGINE says claude, LP3) (field, limit, unit, condition, quote); code verifies every part and keeps what
    #: passes as a DRAFT for the engineer, never a verdict. ON by default
    #: (#805 rule 1); at most this many sentences per run (one call each).
    ai_clause_checks_enabled: bool = True
    #: The way back per live update (owner via the planner, 26 Nov 2026): each update's review-changing parts, OFF until a quick
    #: score switches them on (`aim_review/updates.py`). All three off: a review runs exactly as main 475adb91.
    aim_u6b_enabled: bool = False
    aim_u7b_enabled: bool = False
    aim_u8_enabled: bool = False
    #: Update 13's method part (`aim_review.updates.u13`): the always-on items G2 and G3 read the app's own form and pair data.
    aim_u13_enabled: bool = False
    #: The contract's order of precedence decides (`aim_review/contract_precedence.py`, owner 2 Dec 2026, corrective action 2):
    #: a contract comment that says two parts conflict gets the contract's own deciding sentence, or says plainly that the contract
    #: does not resolve it. Code only, no model, contract papers only. Out of AIM_U13_ENABLED; ON. The way back: false (then only
    #: with AIM_U13_ENABLED, as before). Env: AIM_CONTRACT_PRECEDENCE_ENABLED.
    aim_contract_precedence_enabled: bool = True
    #: CRS ROUND 2 (`aim_round2`): the general review of a new revision also gives every comment of the earlier revision's latest
    #: comment sheet a status (closed / still open / not checked) and marks a finding that repeats one. The way back: off, no link,
    #: no step, no sheet; a review is exactly as before. Env: CRS_ROUND2_ENABLED.
    crs_round2_enabled: bool = True
    #: The document register (owner, 2 Dec 2026 20:15 PKT): the Documents page is a document controller's register (number, title,
    #: revision, type, discipline, originator, status, date, each read from the file name and first page, never invented) with
    #: plain type buttons whose counts are counted over the same rows as their lists, and the register reader at ingestion fills
    #: empty fields and links the revisions of one number (`document_register_store`). The way back: off, nothing is read at
    #: ingestion, `/api/register` answers 404 and the page shows its earlier list. Env: DOCUMENT_REGISTER_ENABLED.
    document_register_enabled: bool = True
    #: The six comment classes with their basis (owner's corrective action 5, 2 Dec 2026; `aim_review_card.point_class`): Must fix
    #: (code's Fail, or a substantiated AI non-compliance on a held rule with no number at stake), Check a value (a number at
    #: stake), Missing information, Clarification question, Recommendation, Please confirm. A signed review keeps the classes it was
    #: signed with. ON; this is the way back (off: the four classes as before). Env: CRS_CLASSES_V2_ENABLED.
    crs_classes_v2_enabled: bool = True
    #: THE CRS ON HELD-RULE POINTS (owner order of 7 Dec 2026; `aim_review_held_quality`, card rule
    #: `aim_review_card.RULE_HELD_QUALITY`): a finding about wording, a citation, a standard's number, a tag's or number's format
    #: or a spelling whose quote stands on a page reading that may be garbled is labelled and held for the engineer (never issued
    #: as the paper's error until an engineer decides it); a garbled standard name is never listed by name; a held-clause finding
    #: that is not about its clause is read as engineering judgment (the clause only in the team note). Code only, read time; a
    #: signed review keeps its file. ON; this is the way back (off: as before). Env: AIM_HELD_QUALITY_ENABLED.
    aim_held_quality_enabled: bool = True
    #: THE SECOND READER CHALLENGES THE CHECKLIST (work package 004, 1 Dec 2026): besides wrong and foreign items it must name
    #: every requirement of the clauses that no item covers, the relations between the paper's own values that an engineer
    #: always checks, and the exceptions a clause states; it may not agree by silence. Off: the attack prompt is main's.
    #: Measured before it is switched on. Env: AIM_CHALLENGE_ENABLED.
    aim_challenge_enabled: bool = False
    #: The formula checks (`aim_review/formulas.py`), their own switch since update 9 (lead-4: proven by the free code-only replay,
    #: found unchanged, 3 new Not met lines all true, no comment duplicated). Off: no formula lines, as main 475adb91.
    aim_formula_checks_enabled: bool = True
    #: Datasheet numbers compared by code where the rule has a limit (owner, 2 Dec 2026; `aim_review.code_numbers.reads_more`): code
    #: reads the paper value and the rule's single limit itself when the judge gave no numbers, on every engine, and a rule figure
    #: takes the operator of the requirement it completes ("The minimum X shall be 3 mm"). Pass or Fail only from verified quotes
    #: in compatible units, as before. ON; this is the way back. Env: AIM_CODE_READS_NUMBERS_ENABLED.
    aim_code_reads_numbers_enabled: bool = True
    #: Code compares and computes every value it can (A10/A4/A5, 6 Dec 2026; `aim_review.updates.numeric_lines`): when the judge's
    #: numbers do not stand on the verified quotes, code reads the paper's figure and the rule's single limit itself; the physical
    #: relations between values one paper states are computed (`aim_review/relations.py`: a calculation by code, never a Pass or a
    #: Fail without a held tolerance); a point whose own quote contradicts it, or does not show its field, is labelled; and every
    #: point code did not decide says why ("not compared by code (<group>): <reason>"). ON; this is the way back. Env:
    #: AIM_NUMERIC_CHECKS_ENABLED.
    aim_numeric_checks_enabled: bool = True
    #: AI-FIRST NUMBERS (owner decision of 7 Dec 2026, "AI-first engineering review"; `aim_review.updates.ai_first`): no number
    #: sets, changes or overrides a verdict, label or comment the AI wrote. Code still COMPUTES a value the AI supplied with its
    #: verified quote, recorded as a calculation and, when it disagrees with the AI, flagged as an unresolved discrepancy for human
    #: review (team note and All points; never moved, held or rewritten); values code reads itself are calculation flags (stored
    #: lines of their own for the checking engineer, never sent: `aim_review/calc_flags.py`). ON; this is the
    #: way back (off: as before). Env: AIM_AI_FIRST_NUMBERS_ENABLED.
    aim_ai_first_numbers_enabled: bool = True
    #: THE FOCUSED REVIEW (7 Dec 2026, measured on three papers against independent reference answers; `aim_review/focused.py`):
    #: after the checklist, one WRITER pass over the whole paper (never compacted; a long paper in parts of consecutive pages with
    #: a small overlap) with the run's held rules, one CHECKING-ENGINEER pass (the checklist as a coverage list: adds and
    #: challenges) and one RESOLUTION; code only verifies (quotes on their page, clauses in the held book, calculations as flags;
    #: labels AI opinion / Question, never Met or Not met from the AI). Every request through the run's model and its gates. ON;
    #: this is the way back (off: the judge and the passes after it, exactly as before). Env: AIM_FOCUSED_REVIEW_ENABLED.
    aim_focused_review_enabled: bool = True
    #: A QUESTION SET IS ANSWERED (independent benchmark, 7 Dec 2026: 2 of 9 question sets got a document review and no answer;
    #: `aim_review/question_set.py`): S1 is unchanged; a paper on which code sees request lines is asked once whether it is a set of
    #: questions the contractor asks the COMPANY; if so each question gets one line with the draft answer from the documents this
    #: run may use (the technical-query evidence search, the run's own model and gates) and a quote code checks, else a Question
    #: saying why; each carries the review's AI mark. ON; the way back (off: nothing asked, every line exactly as before).
    #: Env: AIM_QUESTION_SET_ANSWERS_ENABLED.
    aim_question_set_answers_enabled: bool = True
    #: THE OTHER PAPERS ON THE LIST SHOWN, GIVEN TO THE AI (7 Dec 2026; `aim_review/listed_papers.py`): every document on the run's
    #: list that is not a rule book (a specification, a datasheet, a calculation, a contract part) is read, asked of the send gate
    #: (unchanged) and its pages about the paper's recorded tag or equipment type given to the focused review's writer and checking
    #: engineer; a comment that rests on one cites it with a page and a quote code finds; each listed paper is said as used or
    #: "listed, not used: <reason>". ON; this is the way back (off: nothing read or said, every request as before).
    #: Env: AIM_LISTED_PAPERS_ENABLED.
    aim_listed_papers_enabled: bool = True
    #: THE COMMENT BAR (7 Dec 2026, independent benchmark: 95% of points acceptable but 45% firm; `aim_review/comment_bar.py`): the
    #: focused review's writer and checking engineer class every comment ("defect", "needed question", or an observation: "checklist
    #: item, no defect found", "owner's own setting", "editorial", "not raised" with a list of patterns a senior reviewer does not
    #: raise); an observation is kept on All points with its reason ("observation: ..."), never a Comments row, never deleted; a sent
    #: line with no quote code found on its page is labelled "no_verified_quote" (a label only, never held; a flag under AI-first output). ON;
    #: this is the way back (off: prompts and lines exactly as before). Env: AIM_COMMENT_BAR_ENABLED.
    aim_comment_bar_enabled: bool = True
    #: THE CHECKER CHALLENGES THE BAR (7 Dec 2026, review of #2211; `aim_review/comment_bar.py`, `focused_prompts.BAR_CHECK`): the
    #: focused review's checking engineer, in its existing request (no new call), names each comment whose bar it disagrees with (a
    #: real defect the writer held off the sheet, or a generic ask with no defect the writer let through). Code only labels: the point
    #: stays where the writer's bar put it and carries "Checker disagrees: may be a real defect" or "Checker: no defect stated" for
    #: the engineer (a flag under AI-first output). 8 Dec 2026: it also answers each writer's observation once (and the writer, in
    #: the resolution, each of its own); code routes it (`comment_bar.route`): kept, sent with the overrule note, or sent labelled
    #: "AI observation, not re-checked" when no answer came. Needs the comment bar. ON; this is the way back (off: the checking engineer's
    #: prompt and every line exactly as with the comment bar alone). Env: AIM_AI_BAR_CHECK_ENABLED.
    aim_ai_bar_check_enabled: bool = True
    #: THE FIGURES A PAPER DERIVES, RECOMPUTED BY CODE (independent benchmark, 7 Dec 2026: 15 of 21 misses were stated totals,
    #: percentages, conversions, calculated values and durations nobody recomputed; `aim_review/derived.py`): one added step lists each
    #: derived figure with its inputs (quote, page, value, unit), a fixed expression form and the stated result (pairing by AI);
    #: code finds each quote on its page and computes the expression with units (no eval). Agreement is the run's record ("checked
    #: by code"); a disagreement is a Question on the engineer's Please confirm list, never sent by itself; never Pass or Fail.
    #: Through the run's own model and gates (the paper only). ON; this is the way back. Env: AIM_DERIVED_FIGURES_ENABLED.
    aim_derived_figures_enabled: bool = True
    #: One point, one comment for the ALWAYS-ON items G1-G3 (`aim_review_view._keys`), out of AIM_U7B_ENABLED (F, 27 Nov 2026: a
    #: WRONG comment on a live review titled one field and carried five other, unrelated missing entries). View code only: no prompt,
    #: no model, the same points; a signed review keeps the groups it was signed with. Off: as before (one comment per G item).
    aim_always_by_field_enabled: bool = True
    #: Held company standards nobody cites (7 Dec 2026, acceptance benchmark; `aim_review/book_owner.py`): a held company-role book of a family
    #: that neither the paper nor its contract cites is said to the AI, the plan and the CRS basis line as reference practice only,
    #: applicability to be confirmed; nothing is removed, no label or comment changes. ON; this is the way back (off: nothing marked, prompts,
    #: record and sheets as before). Env: AIM_OTHER_OWNER_BOOKS_ENABLED.
    aim_other_owner_books_enabled: bool = True
    #: Does a held company standard govern this paper? The AI judges it (8 Dec 2026, regression run 3; `aim_review/book_judgement.py`):
    #: in the request that names the paper (S1, no extra call) the AI says for each held company standard on the run's list whether
    #: it governs the paper or is reference practice only, with a quote of the paper; code checks only that the quote stands on the
    #: paper and the book is held. Verified reference practice: marked "reference practice only (AI judgement, to be checked)"; a quote
    #: not found: "applicability to be confirmed". Marks only add to `aim_other_owner_books_enabled`'s; nothing is removed or saved
    #: with the type's checklist. ON; this is the way back (off: S1's request, the record and the marks exactly as before).
    #: Env: AIM_AI_GOVERNING_JUDGEMENT_ENABLED.
    aim_ai_governing_judgement_enabled: bool = True
    #: A held rule book whose verified scope record is the other side of the paper's scope (onshore / offshore; 16 Dec 2026, live
    #: score; `aim_review/book_scope.py`) gets the same "see also" mark with the scope words: the AI, the run record, the plan and the
    #: basis line say its use as basis is to be confirmed; a run with S1's verified location gets a labelled AI reading in the team note
    #: of each line on such a book instead (never a contractor or client file). ON; the way back (off: no mark, no note).
    #: Env: AIM_BOOK_SCOPE_MARK_ENABLED.
    aim_book_scope_mark_enabled: bool = True
    #: A contract paper's checklist carries the contract-drafting checks (16 Dec 2026, owner's live contract review;
    #: `aim_review/prompts.CONTRACT_DRAFTING_ASK`, its own checklist method so a saved contract checklist is built again once),
    #: the comment bar says a conflict between two clauses is at least "should fix", a writer's own action counts as its ask, and a
    #: point the checking engineer says states no defect is held as an observation. OFF until a scored live run shows found not
    #: down and WRONG not up (review of #2315: "Claude reviews unchanged" with it off). Env: AIM_CONTRACT_DRAFTING_ENABLED.
    aim_contract_drafting_enabled: bool = False
    #: The review reads the paper's parts that are not plain text (owner, 1 Dec 2026; `aim_review.parts`, `part_reading`): a
    #: Word file's equations, text boxes and notes by code; its pictures by the connected Claude app in an MCP run (no API
    #: call). ON; this is the way back. Env: AIM_PART_READING_ENABLED.
    aim_part_reading_enabled: bool = True
    #: A page with a whole-page picture reading whose text is a scan's or so short its reading is a full copy (`aim_review.misread`): the AI reader is
    #: given the picture reading FIRST and the page's text marked machine-read, may be garbled; a quote says whether it stood in the
    #: picture reading too; a quote resting only on machine-read text that looks misread is flagged "page text may be misread -
    #: check the original page" (independent scorer, 8 Dec 2026). ON; this is the way back. Env: AIM_PICTURE_READING_FIRST_ENABLED.
    aim_picture_reading_first_enabled: bool = True
    #: The CRS editor pass (owner's acceptance targets, 7 Dec 2026; `aim_review_editor_pass`): at the end of a general review answered by
    #: the connected Claude app, one call GROUPS the draft client rows (joins of the identical fields, or of different fields sharing a page and a value with its unit or an identifier, points of a list of blank values
    #: attached to the row asking them); code checks each and writes every word from the rows' own (a signed review keeps what it was
    #: signed with). ON; this is the way back. Env: CRS_EDITOR_PASS_ENABLED.
    crs_editor_pass_enabled: bool = True
    #: Duplicate-comment step 4 (planner, 16 Dec 2026; `aim_review_same_issue`): at the end of a general review answered by the
    #: connected Claude app (never the Claude API, never the local model), the pairs of lines code flagged as possible repeats go to the
    #: AI, which says which are one decision; code joins a group only when every pair of it was flagged and passes code's guards (page
    #: or field, numbers and units, tags, opposite words, a near-identical sentence), from the lines' own words. ON; this is the way
    #: back (off: no call, and an unsigned review shows its AI joins apart again). Env: AIM_AI_SAME_ISSUE_ENABLED.
    aim_ai_same_issue_enabled: bool = True
    #: AI-first output (owner decision of 7 Dec 2026, "AI-first engineering review"; `aim_review_ai_first`, card rule `ai_first_output`):
    #: each AI line's own label, words and grouping reach the page, the team file and the client sheet unchanged; code's checks (a quote
    #: not found, a clause number not confirmed, the two readers differing, asks nothing, a reading in doubt) are FLAGS in the team
    #: note, never edits, holds or removals. ON (the owner's decision: the review runs AI-first); OFF is the way back: the comment sheet
    #: as before, byte for byte. Env: CRS_AI_FIRST_ENABLED.
    crs_ai_first_enabled: bool = True
    #: A document's tables are read row by row with their header cells and page, and its formulas with the meaning of their
    #: variables, at ingestion (`table_parts`, kinds in `document_parts`), searchable by `part_search` as "table row, page N" and
    #: "formula, page N"; a scanned page's tables are listed as not read. ON; this is the way back. Env: TABLE_FORMULA_READING_ENABLED.
    table_formula_reading_enabled: bool = True
    #: A contract paper's rule books by its subject and its own package as context (owner, 2 Dec 2026; `aim_review.contract_package`):
    #: a commercial contract paper keeps only the books it cites, a technical one loses the kind's pool; the general terms, the parts it
    #: names and the agreed clarifications are listed before the start and read for its open questions. ON; this is the way back.
    #: Env: CONTRACT_PACKAGE_CONTEXT_ENABLED.
    contract_package_context_enabled: bool = True
    #: The project contract and its specifications as a requirement source of a CONTRACTOR paper's review (owner's goal 1, 6 Dec
    #: 2026; `aim_review.contract_reqs`): the parts the paper cites, that name its equipment tag, or of that contract package about
    #: its equipment type, listed before the start; comments labelled "contract requirement". ON; this is the way back.
    #: Env: CONTRACT_REQUIREMENTS_ENABLED.
    contract_requirements_enabled: bool = True
    #: Page pictures in a review (owner, 26 Nov 2026, #1584 7188761254; `aim_review.pictures`): off until a scored run.
    aim_page_pictures_enabled: bool = False
    #: Discipline reviewers (owner 25 Nov 2026): the judge with a mechanical or contract section and worked examples
    #: (`aim_review/disciplines.py`, `reference/discipline_reviewers.json`). OFF until scored against the general judge.
    aim_discipline_reviewers_enabled: bool = False
    ai_clause_checks_max_per_run: int = 20
    #: Rule trust (`rule_trust.py`, owner decision on AI-compiled rules): a rule the AI compiled may
    #: decide a verdict WITHOUT one-by-one engineer approval only when its family (standard x equipment
    #: type) has been PROVEN on an answer key of at least `rule_proof_min_cases` cases with no error (rule
    #: of three: 0 errors in 300 bounds the error rate at 1% with 95% confidence), and the rule passes
    #: code's second check. OFF by default: the owner switches it on after the first family is proven.
    #: A share `rule_audit_rate` (clamped 2-5%, at least one) of automatic findings is drawn for an engineer's
    #: spot-check; one audit error drops the family to unproven. Safety fields and condition words: reference data.
    rule_auto_use_enabled: bool = False
    rule_proof_min_cases: int = 300
    rule_audit_rate: float = 0.03
    deferred_value_is_query_enabled: bool = True  # D2, #1475
    rule_trust_reference_path: Path = BACKEND_DIR / "app" / "reference" / "rule_trust.json"

    # Measured on the target CPU - see docs/benchmarks.md
    num_thread: int = 12
    num_batch: int = 2048
    #: How long Ollama keeps the answer model resident after an INTERACTIVE
    #: call. SENT BY EVERY CALL SITE through `model_transport.runner_options`
    #: - one path (OllamaProvider) sent none, so Ollama's own default applied
    #: and a call site that did not say could unload the model during a demo
    #: pause (a 23.6 s cold load on the laptop, docs/benchmarks.md).
    #: "5m" since #666. It was "30m", and a model left resident for 30 minutes
    #: after every call blocked both owner PC sessions for about two hours:
    #: the memory was not free for the next job. A batch is separate: the AI
    #: task runner keeps its model for `ai_task_batch_keep_alive` during one
    #: batch and unloads it at the end. Still a setting (env OLLAMA_KEEP_ALIVE)
    #: for a machine that wants the longer warm window.
    ollama_keep_alive: str = "5m"
    # 1536 -> 4096, and this is a DECISION, not a tuning pass. The execution
    # plan's change budget forbade touching model settings mid-sprint so the
    # evidence base would stay comparable; the project owner overrode that
    # after the measurement in #82, which showed why: at 1536 the evidence
    # budget fits TWO passages, so a question naming two documents can never
    # show the model both of them, and every multi-document feature was
    # structurally impossible rather than merely weak. Measured on the same
    # question, same machine (1.6 GB free): 1536 -> two passages, refuses, 18 s;
    # 4096 -> six of eight, a correct doc17-vs-doc20 comparison, 88 s. The cost is
    # real, not a regression; below ~1.5 GB free it swaps anyway. PROMPT size only.
    num_ctx: int = 4096
    local_num_ctx: int = Field(8192, ge=2048, le=131072)

    # -------------------------------- model-assisted requirement matching
    #
    # THE SECOND TIER OF §14, AND IT ONLY EVER CHOOSES. The model is handed a
    # numbered list Python built and may pick one entry or decline; it never
    # names a field, never sees a value or a unit, and never sets a status.
    # Containment runs first and the model is consulted only where containment
    # found nothing.

    #: OFF BY DEFAULT, AND IT FAILED ITS OWN GATE TO GET HERE.
    #:
    #: Measured on datasheet 1, 2026-09-19 (§10 of
    #: docs/design/model-assisted-matching.md): 37 requirements reached the
    #: model, it declined 30 and proposed 7 pairings. SIX WERE FALSE FRIENDS
    #: and three of those produced a NON_COMPLIANT verdict against the
    #: contractor - a weld-cleaning distance paired with a corrosion
    #: allowance, an interpass temperature with a service temperature, a
    #: cooling-water outlet with a vessel design temperature. Every one of
    #: them cited correctly, which is what makes a wrong pairing dangerous
    #: rather than obviously broken.
    #:
    #: The design's hard gate is zero false pairings, so the tier does not run
    #: until it is redesigned. The code stays: it is tested, it is honest
    #: about why it declined, and the one genuine pairing it found is recall
    #: containment structurally cannot reach.
    #:
    #: False turns the tier off entirely and the findings SAY SO in their
    #: rationale - a review that silently stopped asking would look identical
    #: to one where the model declined every time.
    #:
    #: ON BY DEFAULT since the owner order of 2026-10-11 (item 4, "AI proposes
    #: rule-value matches"), REDESIGNED so the 2026-09-19 failure cannot reach
    #: a verdict: the model's choice passes the same refusal rules as a
    #: containment pairing (`match_rules.refusal`, refusals counted by rule
    #: and said on the finding). A proposal that passes every rule is a normal
    #: pairing and code decides its verdict (planner decision 2026-10-11); it
    #: is labelled as AI-paired, at medium confidence. Tests pin it off
    #: (`tests/env_isolation.py` TEST_PINS). Env: MATCH_ENABLED.
    match_enabled: bool = True
    #: Which engine answers the matcher's question: "ollama" (the default,
    #: local) or "claude" - the Claude API, only when REASONING_PROVIDER=claude
    #: AND both STANDARDS_READER_* egress flags AND a key, every call metered
    #: by `claude_spend` under the step `requirement-matcher` (R32). What
    #: leaves is the requirement's sentence and the candidate field names.
    #: LP3 (17 Nov 2026): in a Claude-lane review run it also governs the field naming (`field_naming.naming_provider`,
    #: step `b4-naming2`: requirement sentences and sheet labels against a numbered list). Env: MATCH_ENGINE.
    match_engine: str = "ollama"
    #: #193 plan B4 (order 5.5): the geometry reader (`geometry_reader.py`)
    #: adds its form and table readings to `submittal_facts` during
    #: `datasheets.extract_facts`, as `extraction_method='geometry'` rows with
    #: their boxes. OFF by default - OFF is the pre-B4 extraction, byte for byte. When ON, a rule-reader fact
    #: for the same page and label always wins; a geometry reading that DISAGREES with it is kept with
    #: `validation_state='conflict'`, never used to overwrite it.
    #: B4 items 1-3 (same flag): the VISION READER (`vision_reader.py`, Claude
    #: only - it also needs REASONING_PROVIDER=claude and both standards-reader
    #: egress flags) adds page-image readings kept only where code proves them
    #: against the text layer (`extraction_method='vision'`); a code-only noise
    #: filter (`row_noise.py`) drops page furniture from every reader. Env:
    #: GEOMETRY_READER_ENABLED. The owner flips it.
    geometry_reader_enabled: bool = False
    #: #830 / #501: WHICH ENGINE the page-image (vision) reader uses under
    #: REASONING_PROVIDER=per_task. "ollama" (default): none - the local model
    #: reads no images, so under per_task no page image leaves. "claude":
    #: page images of the datasheet go to the Claude API, with both egress
    #: flags and a key, for documents on the approved list.
    #: `GEOMETRY_READER_ENABLED` alone never sends an image under per_task:
    #: its first job is a LOCAL code reader. Under REASONING_PROVIDER=claude
    #: (every reasoning step) the vision reader behaves as it always has.
    #: Env: VISION_READER_ENGINE.
    vision_reader_engine: str = "ollama"
    #: B7: at most this many pages of one datasheet are sent to the vision
    #: reader, and only pages no text-based reader could read (see
    #: datasheets.vision_route). A ceiling on cost and time per document, on
    #: top of claude_spend's USD caps. Env: VISION_MAX_PAGES_PER_DOCUMENT.
    vision_max_pages_per_document: int = 10
    #: "AI READS, CODE CHECKS" (`datasheet_ai.py`): during
    #: `datasheets.extract_facts`, every page with text is also read by a model
    #: (`claude_datasheet.read_page`: two runs must agree, and every fact must
    #: quote the page) and the reading is MERGED with the rule readers' facts -
    #: agreement raises confidence (never to "high"), disagreement keeps both
    #: flagged `validation_state='conflict'`, an AI-only fact is kept only
    #: because its quote was proved on the page. One of:
    #:   "off"    - extraction is exactly what it was before the AI reader.
    #:   "ollama" - THE DEFAULT since the owner order of 2026-10-11 ("AI reads
    #:              every datasheet box, any layout"): the local engine,
    #:              through `model_transport` (loopback, or a host
    #:              `check_model_url` permits). Nothing leaves the machine.
    #:   "claude" - the Claude API, only when REASONING_PROVIDER=claude AND
    #:              both STANDARDS_READER_* egress flags AND a key, and every
    #:              call metered by `claude_spend` (USD caps) under the step
    #:              `datasheet-ai-reader`.
    #: An engine that is unavailable, fails or is refused by a cap leaves the
    #: page to the rule readers, with the reason recorded; ingestion never
    #: fails on it. A call that runs past DATASHEET_AI_TIMEOUT_SECONDS, and
    #: every page left once DATASHEET_AI_MAX_SECONDS is spent on a document,
    #: keeps the code readers' reading, and the review says so. Any other
    #: value is refused with a reason. Env: DATASHEET_AI_READER. Tests pin it
    #: off (`tests/env_isolation.py` TEST_PINS).
    datasheet_ai_reader: str = "ollama"
    #: Seconds one AI-reader model call may take before the page keeps the
    #: code readers' reading (the provider's own default is 15 minutes).
    #: Env: DATASHEET_AI_TIMEOUT_SECONDS.
    datasheet_ai_timeout_seconds: float = 180.0
    #: Answer budget (tokens) of one "claude" engine call: a page of values,
    #: not the reader lane's one-sentence 512. 8192 since R32 (2026-10-11):
    #: at 4096, five answers on the first real sheet stopped at the limit. `claude_spend` prices the
    #: worst case from it before the call leaves. Env:
    #: DATASHEET_AI_CLAUDE_MAX_TOKENS.
    datasheet_ai_claude_max_tokens: int = 8192
    #: Seconds ONE AI reading pass may spend on one document; the pages after
    #: that keep the code readers' reading, each with the reason. Checked
    #: before each page: a page already started finishes (two calls, each up
    #: to DATASHEET_AI_TIMEOUT_SECONDS), so a pass can run up to two timeouts
    #: past it (F1 2026-10-11: 907 s and 1056 s against 900). PER PASS: in
    #: DATASHEET_READER_MODE "form" the form reader and the merge reading each
    #: have this budget, so one document can take up to about twice it.
    #: Env: DATASHEET_AI_MAX_SECONDS.
    datasheet_ai_max_seconds: float = 900.0
    #: The local model the "ollama" engine uses; empty = `answer_model`.
    #: Env: DATASHEET_AI_OLLAMA_MODEL.
    datasheet_ai_ollama_model: str = ""
    #: How many fields one form-reader call asks for (1 to 25). Measured on the
    #: PC (17 Oct 2026, local qwen3.5:4b, a real pump sheet, 46 fields): 25 per
    #: call never finished inside DATASHEET_AI_TIMEOUT_SECONDS (0 form facts); 8
    #: per call read the page and agreed with all 24 code-read values. A faster
    #: engine may take more. Env: FORM_READER_BATCH_SIZE.
    form_reader_batch_size: int = 8
    #: #620: a Company standard whose first upload grant is AT OR AFTER this
    #: time and was granted by a non-admin only is held for an administrator's
    #: confirmation before reviews use it. Empty = every such standard,
    #: however old (owner options a/b/c on #620; 272 of 280 standards on the
    #: 18 Oct data were granted by a non-admin, so "every" would hold them).
    #: Env: COMPANY_STANDARD_CONFIRM_FROM (ISO time, UTC).
    company_standard_confirm_from: str = "2026-10-18T00:00:00"
    #: A held standard whose number and edition are clear, the only file of its number, comes into use by itself (owner, 24 Dec 2026;
    #: `company_standard_clear`). False: every held one waits for an administrator. Env: COMPANY_STANDARD_CLEAR_BY_ITSELF.
    company_standard_clear_by_itself: bool = True
    #: WHICH AI READING runs inside extraction (the engine is still
    #: DATASHEET_AI_READER; with that "off" no AI reading runs in any mode):
    #:   "form"  - THE DEFAULT (planner 17 Oct, #882): TWO model passes per
    #:             datasheet. `form_reader` fills the equipment type's fixed
    #:             FIELD LIST (from `reference/datasheet_checks.json`, widened
    #:             by the included standards' requirement subjects) with
    #:             value, unit and a verbatim quote, AND the "merge" reading
    #:             below runs too: its readings are kept for every field the
    #:             form did not read, and for a field it did read whenever they
    #:             contradict the form (a conflict for the engineer). Code
    #:             only verifies; the rule readers' facts are the cross-check
    #:             in the same merge. Any layout, no layout code. Measured
    #:             (PF1 invented group, 19 Oct): the same counts as "merge",
    #:             0 false Meets, about 12% more minutes (A-1004).
    #:   "merge" - the old default: `datasheet_ai` reads every row it can see
    #:             and the reading is merged with the rule readers'.
    #:   "rules" - no AI reading at all (the rule readers only).
    #: Any other value is refused at startup. Env: DATASHEET_READER_MODE.
    datasheet_reader_mode: str = "form"
    #: B8: after the structural answerability checks, a reasoning model
    #: (local Ollama, or Claude through reader_transport under the USD caps)
    #: judges whether the passages ANSWER the question. It may only downgrade
    #: a "supported" verdict or point to a lower passage, and a "yes" is
    #: accepted only with a quote verified verbatim in the passage it names.
    #: OFF by default: it costs a model call per answer. Env:
    #: ANSWER_JUDGE_ENABLED. The owner flips it.
    answer_judge_enabled: bool = False
    #: B5: the OWNER-APPROVED equipment taxonomy the scope decision
    #: (`applicability_v2.decide`) matches scope terms against - a JSON file
    #: `{"lexicon": {phrase: [level, name]}, "types": {type: {"family": ...,
    #: "class": ...}}}`. None (the default) means no taxonomy is approved, and
    #: the live review records that the scope decision was not run rather than
    #: deciding with an unapproved one. Env: APPLICABILITY_TAXONOMY_PATH.
    applicability_taxonomy_path: Path | None = None
    #: Owner request 2026-09-28: the scope decision by AI reasoning instead
    #: of `applicability_taxonomy_path` - no manual equipment lexicon. When
    #: True, `applicability.select()` decides scope with
    #: `applicability_reasoning.decide_with_confirmation_by_reasoning` against
    #: each standard's stored, verified scope record (`standard_scope_records`,
    #: written only by the explicit `scripts/generate_scope_records.py` step) and
    #: the submittal's own classified equipment type - no taxonomy needed. Same
    #: asymmetric safety rule as the taxonomy path: an unconfirmed
    #: NOT_APPLICABLE is still reported as UNKNOWN. ON by default since #736
    #: (owner decision 2026-10-10): the F1 baseline was measured with it on,
    #: and a run without the owner's settings file used to drop the standards
    #: it chooses. Env: APPLICABILITY_REASONING_ENABLED (false turns it off).
    applicability_reasoning_enabled: bool = True
    #: #946 (planner 23:54 PKT, measured on the real PF1 database): the AI
    #: scope-reasoning step used to ask about EVERY library standard that has
    #: a stored scope record, not just ones another route already found
    #: plausible - `_cached_scope_decision`'s own docstring already measured
    #: "hundreds of live API calls per review" for this, and PF1's own corpus
    #: measured ~260-270 of a library asked per sheet, almost all ending
    #: UNKNOWN/NOT_APPLICABLE (never included). `select()` now caps the pool
    #: it asks about to every standard a cheaper route already surfaced
    #: (cited, equipment, governing, service, project) plus up to this many
    #: MORE, ranked by the submittal's own distinctive words (the same
    #: retrieval the semantic route already uses, a wider net than its own
    #: 5-item suggestion cap). A standard with neither a cheap-route signal
    #: nor textual similarity to the submittal is not asked - the SAME
    #: bounded risk the semantic route already accepts for SUGGESTING a
    #: standard to an engineer, applied here to CHECKING one by AI. This
    #: default is chosen to bias toward recall (a hidden standard is the
    #: worst failure mode this module is built against), not speed; tune it
    #: with the real counts from `scripts/measure_applicability_routes.py`
    #: on PF1 sheets 1 and 2 once the PC is free. 0 disables the cap (asks
    #: about the whole library, the old behaviour). Env:
    #: APPLICABILITY_SCOPE_REASONING_CANDIDATE_CAP.
    applicability_scope_reasoning_candidate_cap: int = 150
    #: #791 part 0: print every review step to the backend console and to
    #: `<data_dir>/debug/review-<run>.log` (git-ignored, this machine only),
    #: through the `review.debug` logger (`review_trace`). OFF by default; the
    #: lines carry document values. Env: REVIEW_DEBUG.
    review_debug: bool = False
    #: With `review_debug`: one more line per checklist item and per CRS row.
    #: Env: REVIEW_DEBUG_DETAIL.
    review_debug_detail: bool = False
    #: R26 step 8 (#763): when a review finishes, the configured model
    #: (`reasoning_provider`: the local engine, or the Claude lane when it is
    #: on) rewrites each machine CRS comment in a reviewing engineer's voice;
    #: `crs_wording.lock` refuses any rewrite that changes a number, unit,
    #: clause, page or standard, and the template stays. Accepted rewrites print
    #: in the INTERNAL copy's "AI Review Comments" column only - never in the
    #: issue copy. ON by default (owner rule "AI-first", 11 Oct): a model that
    #: is down or slow stops the step with a recorded reason, never the review.
    #: Env: CRS_AI_WORDING_ENABLED (false turns it off).
    crs_ai_wording_enabled: bool = True
    #: Seconds one local wording call may take before the step stops for the
    #: run (templates kept). Env: CRS_AI_WORDING_TIMEOUT_S.
    crs_ai_wording_timeout_s: float = 60.0
    #: #819 (owner decision 2026-10-12: standards text may go to the cloud
    #: model under the approved-documents list). "ollama" (default): the
    #: wording stays on the local model. "claude": under
    #: REASONING_PROVIDER=per_task, with both egress flags and a key, the
    #: wording of a review runs on the Claude API when EVERY document of that
    #: review - its standards too - is on the approved list; else local.
    #: Env: CRS_AI_WORDING_ENGINE.
    crs_ai_wording_engine: str = "ollama"
    #: B4 (nozzle schedules): ONLY the geometry reader's TABLE path - a ruled
    #: grid read cell by cell under its column heading ("N1 Size 4", "N1
    #: Flange Rating CL-150"). A schedule is one row per item across many
    #: columns, which the label/value readers pair into nonsense ("raised face
    #: -> <the nozzle's service>") that the value gate then rightly rejects, so a
    #: whole nozzle schedule was lost. The FORM path and the vision reader stay
    #: behind GEOMETRY_READER_ENABLED: on a pump sheet the form path paired
    #: "IMPELLER DIA." with "RATED *". The same precedence as the full flag
    #: applies - a rule-reader fact always wins, and a geometry reading never
    #: makes a page "read into fields" in the ledger.
    #: Env: GEOMETRY_TABLE_READER_ENABLED. ON by default (owner, 2026-09-25, after the
    #: measurement above); false goes back to the rule readers alone.
    geometry_table_reader_enabled: bool = True
    table_text_cells_enabled: bool = False  # order 271.4 fix B: standards re-extraction
    #: Datasheets that are NOT a PDF text layer (`datasheet_inputs.py`): an
    #: uploaded .docx is accepted, an .xlsx or .docx is INDEXED (its pages
    #: are the rendered sheets / document, read by `datasheet_inputs` instead
    #: of PyMuPDF) rather than stored as `stored_not_indexed`, the datasheet
    #: reader pairs their rows and records `extraction_method` 'xlsx' /
    #: 'docx', and a scanned page's OCR text also yields table-shaped lines
    #: ("label  value  unit", "label | value | unit") beside "LABEL: VALUE",
    #: still at the OCR fallback's low confidence and engineer-review state.
    #: Trade-off: a CRS template workbook is then indexed too. OFF. Env: DATASHEET_OFFICE_INPUT.
    datasheet_office_input: bool = False
    procedure_path_enabled: bool = True  # #1476, see procedure_text
    #: Word (.docx) as a first-class input (W5b-01, #525). ON: an uploaded .docx
    #: is accepted and indexed through the SAME pipeline as a PDF, read by
    #: `docx_reader` with its structure kept and cited by heading path and
    #: paragraph. OFF: refused unless DATASHEET_OFFICE_INPUT is on. Env: DOCX_INPUT_ENABLED.
    docx_input_enabled: bool = True
    #: #1473: a page counts as READ when a recorded text or picture reading came
    #: back for it, apart from "fields found" (`page_ledger.coverage` adds
    #: `pages_read` / `pages_not_read`), and a Word file reaches the fact reader
    #: through `word_flow`. OFF: nothing changes. Env: PAGE_READ_BY_READING_ENABLED.
    page_read_by_reading_enabled: bool = True
    #: Generous, because a refusal costs more than a wait: a timeout is
    #: `model_unavailable` and the requirement falls back to
    #: MISSING_INFORMATION, so a tight bound would quietly convert slow
    #: hardware into missing pairings.
    match_timeout_seconds: float = 30.0
    #: Fixed seed. The determinism check calls twice and refuses to pair when
    #: the two answers disagree, which is only meaningful if the sampler is
    #: pinned - with a random seed every requirement would be a coin toss
    #: tossed twice.
    match_seed: int = 0
    #: A CEILING ON A REVIEW, not a tuning knob. §10 of the design expects
    #: tens of calls per review on this corpus; a review that wants hundreds
    #: has a pre-filter defect, and the budget makes that visible as
    #: `model_budget` on the remaining requirements instead of as an hour of
    #: silence.
    match_max_calls_per_run: int = 200
    #: #882 technique 2: at most this many requirements per review, still
    #: without a value after the rules and the AI matcher, are asked about by
    #: one small exact question to the local model (`ai_task_model`, two
    #: calls each). Under `match_enabled`. 0 = never asked: OFF BY DEFAULT
    #: (planner order 51, 17 Oct, the #985 pattern) until its ON before/after
    #: on the real PF1 sheets is posted (Mac, #499); the default flips to 20
    #: in its own PR then. Set MATCH_ASK_MAX_PER_RUN=20 to try it.
    match_ask_max_per_run: int = 0
    #: Raised from 100 after measuring what the gold questions actually need.
    #: At 100, 5 of 12 Tier 2 generations stopped mid-sentence and one stopped
    #: inside a citation marker. At 250, 0 of 12 did, and the largest answer
    #: used 108 tokens - so 250 is roughly twice the observed worst case rather
    #: than a round number.
    #:
    #: This costs nothing in latency for answers that already fit: num_predict
    #: is a CEILING, not a target, and a generation that finishes early stops
    #: early. Measured medians moved in both directions across the four
    #: questions (Q1 19.9->24.3s, Q2 21.9->16.1s, Q4 30.5->25.6s), which is
    #: machine noise, not a cost. The extra tokens are paid only by the answers
    #: that were previously being cut off.
    max_output_tokens: int = 250
    temperature: float = 0.1

    upload_chunk_bytes: int = 1024 * 1024
    #: Ceiling on a single upload, enforced DURING the stream in
    #: `upload.stream_to_temp` - the count is checked per block and the read
    #: aborts the moment it is exceeded, rather than discovering afterwards
    #: that the whole file was already on disk. This is the only unbounded
    #: untrusted input in the system.
    #:
    #: SET FROM MEASUREMENT, not from a round number. The largest document
    #: ingested is book4 at 37.6 MB / 1,400 pages (27.5 KB per page); the
    #: corpus ranges 3.6-27.5 KB per page. 512 MB is 13.6x that largest file
    #: and about 19,000 pages at the observed density - comfortably above any
    #: real specification, while bounding what a single malicious request can
    #: write to a volume with ~45 GB free. The previous value of 2048 MB was
    #: 54x the largest real document and had never been measured against
    #: anything.
    max_upload_mb: int = 512
    #: `PRAGMA synchronous` for every connection (db.connect). NORMAL under
    #: WAL: safe against an application crash, cannot corrupt the file, but a
    #: power cut or OS crash can lose the last few committed transactions.
    #: FULL fsyncs every commit - measured 4.8 s of fsync for one 1,355-finding
    #: review run written a finding at a time. Only FULL or NORMAL accepted.
    sqlite_synchronous: str = "NORMAL"
    #: How many per-SCOPE merged acronym maps are kept (LRU): one per distinct
    #: (document, caller scope) pair recently asked about.
    acronym_cache_scopes: int = 64
    #: Automatic risk detection (#478): every this many seconds, in a background
    #: thread (0 = off). The digest email is rate-limited to one per interval
    #: below. GET /api/risks never runs detection.
    #: A10/#924: OFF by default. At 900s on 143,558 live findings this grew the
    #: risks table to 147,770 open rows, one per finding, unusable to an
    #: engineer. A deployment that wants it sets this explicitly.
    risk_detection_interval_seconds: int = 0
    risk_digest_min_interval_seconds: int = 3600
    #: Gap analysis work budget (#606). A run that reaches any of these stops,
    #: returns what it has, and says `truncated: true` with the reason.
    analysis_gaps_budget_seconds: float = 25.0
    analysis_max_evidence: int = 60
    analysis_max_claims: int = 1500
    #: Warm the embedder, reranker and acronym maps in a background thread at
    #: startup, so the first question does not pay the model loads. Never
    #: blocks the server start and never writes the database.
    startup_warmup: bool = True
    #: Papers are read, and the rules of new standards are taken out, in a process of its own (`helper_process`), so the pages stay
    #: quick meanwhile (24 Dec 2026). The way back: READING_PROCESS_ENABLED=false runs that work inside the server, as before.
    reading_process_enabled: bool = True
    page_batch_size: int = 32
    #: WP008 (owner, 2 Dec 2026): a MERGED PDF (several documents combined into one file, found by file-name
    #: bookmarks or by "Page N of M" restarting at 1) is split into its documents by the ingest worker
    #: (`merged_split`); each part is read in on its own and the merged file is kept unindexed. ON; the way
    #: back. Env: MERGED_PDF_SPLIT_ENABLED.
    merged_pdf_split_enabled: bool = True
    #: A new contract paper, price or letter starts closed to the teams; an administrator opens it (`admin_only_papers`, owner,
    #: 25 Dec 2026). The way back: CONTRACT_PAPERS_ADMIN_ONLY=false.
    contract_papers_admin_only: bool = True
    extract_processes: int = 1
    #: Passages per embedder forward pass. READ by `embedder.EmbedderConfig`
    #: (it used to be declared here and ignored: the embedder hard-coded 32).
    #: Measured with `bench_embed2.py` (2 threads, arena on): bs 16 peaks at
    #: 1,466 MB and bs 32 at 2,203 MB for the same passages/s; bs 64 peaks at
    #: 4,580 MB. Vectors are identical across batch sizes (checked, max
    #: difference 0.0), so this is a memory setting, not an accuracy one.
    embed_batch_size: int = 16
    #: ONNX intra-op threads for the e5 embedder. 0 means "derive": half the
    #: logical cores, at least 1 (`embed_intra_op_threads`). It was a
    #: hard-coded 12, which is MORE threads than the demo box's 4C/8T has and
    #: measured 4.2x slower than 1 thread on a 2-vCPU box (0.95 against 4.00
    #: passages/s; single query 43.5 ms against 7.5 ms). Set EMBED_THREADS to
    #: pin it per machine.
    embed_threads: int = 0

    # ------------------------------------------------------- job retries (#177)
    #: How many times a failed stage is RE-TRIED before it is poisoned. Three
    #: retries is four attempts in all. Small on purpose: every stage here is
    #: deterministic local work, so a failure that survives four attempts
    #: spread over several minutes is a property of the input, not bad luck,
    #: and retrying it further only burns the one worker's time.
    job_max_retries: int = 3
    #: First retry delay in seconds; each later retry doubles it (60, 120,
    #: 240 s by default). See `job_queue.backoff_seconds`.
    job_retry_base_seconds: float = 60.0
    #: B11: at most this many background jobs of one stage run at once. A claim
    #: past the limit gets nothing. 1 matches the one worker thread today; the
    #: limit is what keeps it true if a second worker is ever started.
    job_max_running: int = 1

    # ------------------------------------------------------- CRS export
    #: Row 1 of the Comment Resolution Sheet when the caller names no company.
    #: FROM `.env` (CRS_COMPANY_NAME), never a literal in tracked code: the
    #: operating company's name is a client identifier and does not belong in
    #: git. EMPTY BY DEFAULT, and empty prints nothing - a sheet headed by a
    #: guessed company name would misstate who issued it.
    crs_company_name: str = ""

    # ------------------------------------------------------- watched folder
    #: The drop folder. EMPTY IS THE DEFAULT AND EMPTY MEANS OFF - there is no
    #: separate `watch_enabled` boolean, because two settings that can disagree
    #: are two settings that eventually do: a folder configured with the
    #: boolean left false is a client dropping documents into a system that is
    #: not looking, and reports nothing wrong. One value, and its emptiness is
    #: the switch.
    #:
    #: FROM `.env` AND FROM NOWHERE ELSE. Never a request body, never a query
    #: parameter, never an admin form. A path supplied by a caller is a
    #: file-disclosure hole: the watcher reads whatever directory it is given
    #: and copies what it finds into a corpus the caller can then search, so a
    #: client-settable path turns "read my drop folder" into "read any folder
    #: this process can open". The value being operator-supplied at deploy time
    #: is what makes reading it safe at all - and it is still withheld from
    #: non-administrators by /api/watch/status, because host filesystem layout
    #: is not corpus data.
    #:
    #: A str rather than a Path, deliberately: `Path("")` is `.`, so an unset
    #: Path setting would silently mean "watch the working directory". The
    #: emptiness has to survive being read.
    watch_folder: str = ""
    #: Five minutes. This is a POLL, not an OS filesystem event subscription -
    #: a network share and a synced folder both fail to deliver events, and the
    #: client's drop folder is expected to be one or the other. Polling costs a
    #: directory listing per interval, which is nothing, and it is the same
    #: code path on every kind of volume.
    #:
    #: Latency is not the constraint people expect it to be: a file is only
    #: eligible once it has been seen UNCHANGED on two consecutive scans, so a
    #: document appears in the corpus one to two intervals after it is dropped
    #: regardless. That two-scan rule is what stops a half-copied 40 MB PDF
    #: being ingested as a truncated document, and shortening this interval
    #: buys latency at the cost of making that race likelier on a slow share.
    watch_interval_seconds: int = 300
    #: WHO the documents the folder brings in belong to. An email of an
    #: EXISTING user, and empty by default.
    #:
    #: A file sitting in a folder carries no identity. Somebody put it there
    #: and the filesystem does not record who in any way this system can
    #: trust, so the two available answers were to invent a service account -
    #: a permanent false record of who supplied every document the client ever
    #: drops - or to have the administrator STATE which real person owns what
    #: the folder brings in. This is the second. `admin.grant_on_upload` then
    #: gives the document exactly the grants a manual upload by that user
    #: would have given it: their disciplines, plus the admin capability. No
    #: more, and it is deliberately the same call rather than a similar one.
    #:
    #: WITHOUT THIS THE FEATURE DOES NOTHING under `AUTH_MODE=demo_required`,
    #: which is the only mode anyone deploys. `document_role_access` is
    #: written by `admin.grant()` and by nothing else, so a document ingested
    #: with no owner is readable by nobody - not by an engineer, not by an
    #: administrator - while holding disk and occupying the worker. The
    #: watcher refuses rather than creating one, and this setting is what
    #: turns that refusal into an ingest.
    #:
    #: FROM `.env` AND FROM NOWHERE ELSE, for a sharper reason than the path
    #: is. This value decides WHO CAN READ the documents: a request that could
    #: set it could point the folder's output at its own roles and read every
    #: specification the client drops. It is an access-control decision, and
    #: access-control decisions in this system come from the grant tables and
    #: from operator configuration, never from a caller.
    #:
    #: The named user must hold a DISCIPLINE role. One who does not would send
    #: every dropped document to no discipline at all, which is the orphan
    #: again wearing a name; the watcher checks and says so rather than
    #: ingesting into a void. See `watcher.resolve_owner`.
    watch_owner_email: str = ""

    # Chunking. e5-small has a hard 512-token limit; stay below it so the
    # model never silently truncates a chunk.
    chunk_target_tokens: int = 300
    chunk_overlap_tokens: int = 60
    chunk_max_tokens: int = 480

    # Retrieval. Defaults chosen from measurement on this CPU, not by guess:
    # reranking 30 candidates at 320 tokens costs ~1025ms, 20 at 256 costs
    # ~500ms, which is what keeps the Tier 1 answer inside its 1-2s budget.
    search_candidates: int = 30       # retrieved from each side before fusion
    #: Dense-search backend (`vector_store.py`), env VECTOR_BACKEND:
    #:   auto        sqlite-vec when the extension loads, else exact numpy
    #:   sqlite_vec  asked for explicitly; still falls back, and says so
    #:   numpy       the memory-mapped exact matrix, never the extension
    #: Both are EXACT: the choice changes latency, never which chunks rank.
    #: Whichever is active, and why, is on System Health (`/api/metrics`).
    vector_backend: str = "auto"
    #: How many candidates the cross-encoder sees. Reduced from 20 to claw
    #: back the latency that widening the rerank window cost, measured over
    #: the independent 15-question set:
    #:
    #:   candidates   retrieval  citation  tokens  refusal  false  median
    #:           20      10/10       9/9   10/10      5/5      0   2213 ms
    #:           16      10/10       9/9   10/10      5/5      0   1961 ms
    #:           12       9/10       8/9    9/10      5/5      0   1712 ms
    #:           10      10/10       9/9   10/10      5/5      0   1697 ms
    #:
    #: 16, not 10. The result is NOT monotonic - 12 degrades and 10 recovers -
    #: which means the shortlist composition is changing under the questions
    #: rather than the depth being genuinely unnecessary. One perfect run at 10
    #: sitting next to a degraded run at 12 is noise, not evidence, so 16 keeps
    #: a margin above the unstable region for the 250 ms it costs.
    rerank_candidates: int = 16
    #: MUST cover chunk_max_tokens, or the cross-encoder judges a chunk on a
    #: fragment of it and is asked to rate relevance it was never shown.
    #:
    #: At 256 this silently broke every long chunk. NORSOK's clause 11 holds
    #: Table 3 flattened to 486 tokens, and "Holiday detection NACE RP0188
    #: voltage" sits at token 350 - so the reranker scored the passage on its
    #: first 256 tokens, which are about environmental conditions and visual
    #: examination, and returned -10.95. That score was CORRECT about what it
    #: had been given and wrong about the passage. The evaluation recorded it
    #: as a retrieval failure, and it was a truncation failure.
    #:
    #: Measured cost of covering the whole chunk, 20 candidates, median of 5:
    #:   256 tokens   583 ms
    #:   320 tokens   603 ms
    #:   384 tokens   910 ms
    #:   480 tokens   796 ms
    #:   512 tokens  1182 ms
    #: +213 ms against 256, which keeps Tier 1 inside its 1-2 second target.
    rerank_max_tokens: int = 480
    rerank_batch: int = 16
    #: ONNX intra-op threads for the RERANKER session only (the embedder has
    #: its own setting). 0 = derive from the CPUs this process may run on
    #: (`rerank_thread_count`). It used to be `num_thread` = 12, measured on
    #: the 12-thread laptop - and on a 2-vCPU box the same 12 threads made a
    #: 16-passage rerank 9.5x slower (8,979 ms vs 946 ms; retrieval audit L1).
    #: Thread count changes scheduling, not arithmetic. Env: RERANK_THREADS.
    rerank_threads: int = 0

    #: THE ONE top-k. How many ranked passages an answer considers: the
    #: lexical gate examines this many, the chat and /api/answer return this
    #: many by default, and `scripts/eval_retrieval.py` reports recall at
    #: exactly this k - so the benchmark's recall@k is the recall a chat user
    #: actually gets. It was three places: the gate claimed 5, the chat asked
    #: search for 3 (so the gate saw 3), and the benchmark reported r@5.
    #: Retrieval still reranks `rerank_candidates` (16) before cutting to it.
    answer_top_k: int = 5

    #: ONNX Runtime's CPU arena allocator reserves large per-thread blocks
    #: and never returns them. Measured on this machine (16 GB, 12 threads):
    #:
    #:                       process RSS   tier-1 query   embed
    #:   both arenas on          3,247 MB       ~1,926 ms   6.9 c/s
    #:   rerank off, embed on    2,438 MB       ~2,493 ms   6.8 c/s
    #:   both off                  503 MB       ~2,500 ms   5.7 c/s
    #:
    #: Rerank scores are BIT-IDENTICAL either way (np.array_equal, max diff
    #: 0.0) - arena configuration changes allocation, not arithmetic. So there
    #: is no accuracy trade here, but there IS a latency one: roughly 2.7 GB
    #: against roughly 575 ms.
    #:
    #: DEFAULT IS ON, deliberately. Two hypotheses for turning it off were
    #: tested and both failed:
    #:   * that it would recover the latency lost to memory pressure - it does
    #:     not, it costs latency
    #:   * that freeing memory would speed up Explain, which needs ~2.5 GB for
    #:     qwen3.5:4b - measured warm, Explain is 7.4-7.9 s with the arena on
    #:     against 8.3-10.5 s with it off. A 63 s Explain measured earlier was
    #:     Ollama's cold model load, not the arena.
    #: Left configurable because 503 MB against 3,247 MB is a real option on a
    #: machine that demos at 92% RAM - but it buys stability, not speed.
    onnx_cpu_arena_rerank: bool = True
    #: THE EMBEDDER'S ARENA IS NOW OFF BY DEFAULT (perf audit item 5). The
    #: reasoning above is about the RERANKER, whose arena buys ~575 ms per
    #: query and stays on. The embedder is different: queries need one 8 ms
    #: single-text embed, and the arena it grows while INGESTING is held for
    #: the life of the process. Measured (bench_embed2.py, bs 16, 1 thread):
    #: arena on peaks at 1,466 MB and 4.00 passages/s, arena off at 958 MB and
    #: 3.86 passages/s (within the noise of a shared box); vectors are
    #: identical. The laptop table above measured 6.9 -> 5.7 c/s with BOTH
    #: arenas off at 12 threads, so re-measure on the laptop; set
    #: ONNX_CPU_ARENA_EMBED=true to restore the old behaviour.
    onnx_cpu_arena_embed: bool = False
    # Small-to-big. Retrieval runs on the small chunk; the reader is shown
    # the surrounding parent block, expanded to neighbours up to this many
    # characters. The generated budget is smaller because three sources have
    # to fit inside num_ctx alongside the prompt.
    answer_context_chars: int = 2400
    generated_context_chars: int = 1200
    #: How many sources a LOCAL-model Tier 2 prompt carries. Three, as before:
    #: the 4B model's num_ctx has to hold them (`context_budget` still guards
    #: the token count). Chosen per provider - see the claude_context_* pair.
    generated_context_passages: int = 3
    #: The CLAUDE lane's Tier 2 packing. It was packed exactly like the local
    #: model (3 x 1,200 chars inside the 4,096-token local window) although
    #: nothing about Claude needs that. COST, stated rather than hidden: the
    #: evidence grows from at most ~3,850 tokens (the local guard) to at most
    #: `claude_context_tokens`; at claude-sonnet-5's USD 2 per million input
    #: tokens that is at most +USD 0.016 per Claude Tier 2 answer (typically
    #: ~+USD 0.004: 5 x 2,400 chars of prose is ~3,000 tokens against ~900).
    #: Every call is still checked against the `claude_spend` USD caps
    #: by `claude_spend` before it leaves. Set these equal to the local values
    #: to pay nothing extra. Env: CLAUDE_CONTEXT_PASSAGES / _CHARS / _TOKENS.
    claude_context_passages: int = 5
    claude_context_chars: int = 2400
    #: Token guard for the Claude lane's evidence (estimate, `context_budget`),
    #: in place of the local `num_ctx - max_output_tokens`. A CEILING on what
    #: one answer's evidence can cost, not a target.
    claude_context_tokens: int = 12000
    running_line_threshold: float = 0.03   # fraction of pages; a running head repeats per chapter, not book-wide
    # Only the top/bottom N lines of a page are considered for running
    # header/footer removal. NORSOK stacks four lines of furniture -
    # "NORSOK standard M-501" / "Rev. 5, June 2004" / "NORSOK standard" /
    # "Page 6 of 20" - so a 3-line window caught the first three and left the
    # page number prepended to the text of nearly every chunk. The short-page
    # guard inside strip_running_lines keeps a wider window safe.
    running_line_scan_lines: int = 5

    # #1474: decide a document's KIND (datasheet, procedure, specification,
    # contract, ...) from its title block and cover, and stop the body-text
    # equipment fallback for documents that are not datasheets. No model call.
    # ON by default since Lock 3 (#1626); off, nothing is stored and nothing changes.
    document_kind_enabled: bool = True

    # 2 Dec 2026: a procedure, contract, specification, transmittal, FEED or standard takes an equipment type only
    # when its own title names it (store time and read time, one rule: `document_kind.equipment_suggestion_allowed`).
    # Way-back switch, ON by default; off, every path is as before. Env: EQUIPMENT_GUESS_BY_KIND_ENABLED.
    equipment_guess_by_kind_enabled: bool = True

    # 6 Dec 2026: a Word file's pages are drawn like a PDF's (the .docx converted to PDF once per checksum by local LibreOffice,
    # `word_render`); the quote is searched on the converted pages. Way-back switch, ON by default; off, "a Word document has no
    # printed pages" as before. Local only. Env: WORD_PAGE_PICTURES_ENABLED.
    word_page_pictures_enabled: bool = True

    # Content-quality gate. A chunk failing these does not read like natural
    # language and is stored but not retrievable. Tuned against known-good
    # book1 prose and known-bad book2 symbol-font tables.
    quality_min_alpha_ratio: float = 0.55
    quality_max_symbol_ratio: float = 0.20
    quality_min_wordish_ratio: float = 0.45
    quality_min_avg_word_len: float = 2.5
    quality_max_unbroken_run: int = 45
    quality_max_control_chars: int = 3      # only the top/bottom N lines of a page

    # ------------------------------------------- live public-market egress
    #: THE MASTER SWITCH, and it is OFF. With this false the product behaves
    #: EXACTLY as it did before any of the market provider code existed:
    #: `market.findings()` returns the labelled samples, `market.egress_state()`
    #: reports both flags false, and no provider is constructed. That identity
    #: is asserted by a test rather than asserted here, because "behaves the
    #: same" is a claim about behaviour and belongs in something that runs.
    #:
    #: It is a separate flag from `allow_public_egress` on purpose. This one
    #: says "the feature is built and wired"; that one says "this deployment
    #: permits traffic to leave". Both must be true for anything to be sent,
    #: so switching the feature on in a build cannot by itself open egress on
    #: a client machine.
    #:
    #: FROM `.env` AND FROM NOWHERE ELSE, for the same reason as
    #: `watch_owner_email`: a request that could set this could turn on
    #: outbound network access for the process holding the client's corpus.
    #: That is an operator decision, never a caller's.
    market_live_enabled: bool = False

    #: The second half of the switch: does this DEPLOYMENT permit egress.
    #: Kept distinct so the two questions - "is the feature finished" and "is
    #: this machine allowed to talk to the internet" - cannot be answered by
    #: one careless edit.
    market_allow_public_egress: bool = False

    # ------------------------------------------------- the standards reader
    #
    # THE SAME TWO-FLAG SHAPE AS THE MARKET LANE ABOVE, and here it guards
    # more: what leaves is CLAUSE TEXT FROM THE CLIENT'S STANDARDS, not a
    # human-typed search phrase. Both flags must be true before
    # `reader_api.build_request` will build anything. A fresh install calls
    # nothing.
    #
    # WHY THESE MOVED HERE. `reader_api.ReaderSettings.from_env` read them
    # from `os.environ`, and `backend/.env` NEVER REACHES `os.environ` -
    # pydantic-settings populates this model and exports nothing. Measured:
    # `AUTH_MODE` is in that file, `settings.auth_mode` is `demo_required`,
    # and `"AUTH_MODE" in os.environ` is False. So a key placed in the file
    # rule 2 names as its only home was invisible to the reader, which
    # refused with "no API key in the environment" - and the two flags could
    # not be switched on from that file at all. `extra="ignore"` meant the
    # keys were dropped with no error and no log line, which is the same
    # shape as the defect recorded above `model_config`.
    #
    # The alternative was `load_dotenv`, one line, which would copy EVERY
    # secret in that file into the process environment - `AUTH_SECRET`
    # included, where it is not today. Three fields is more code and keeps
    # the blast radius at three names.
    standards_reader_enabled: bool = False

    #: The second half of the switch: does this DEPLOYMENT permit standards
    #: text to leave the machine. Distinct from the flag above for the same
    #: reason the market lane keeps its two apart.
    standards_reader_allow_public_egress: bool = False

    #: FROM `backend/.env` AND FROM NOWHERE ELSE. Never a default, never a
    #: literal, never logged and never echoed in an error - `.gitleaks.toml`
    #: exists because a key in a source tree is a key that has been
    #: published. It stays on this model rather than being exported to
    #: `os.environ`, so it cannot be inherited by a subprocess or read out of
    #: a dump of one.
    anthropic_api_key: str = ""

    # --------------------------------------------- the reasoning provider
    #
    # OWNER DECISION 2026-09-25: AI reasoning may run on the Claude API.
    # `claude` is chosen ONLY when this says claude AND both standards-reader
    # egress flags above are true AND a key is present - the new switch is
    # ANDed with the old ones, never ORed (reasoning_provider's EGRESS rule).
    # Anything missing: the local Ollama engine, with the reason logged.
    reasoning_provider: str = "ollama"
    #: Model ids from CONFIGURATION, never from code: reasoning (Sonnet class)
    #: and simple labelling (Haiku class). Checked against the key's model list
    #: (`reader_transport.list_models`) before a measured run.
    claude_reasoning_model: str = "claude-sonnet-5"
    claude_labelling_model: str = "claude-haiku-4-5-20251001"
    #: USD caps, enforced in code BEFORE a call leaves (`claude_spend`): the worst case of the next call must fit
    #: under both. Owner, #1584: per review run 5 per step, 10 for AI clause review, 15 in all (no run: 5 per step, all time); plan change 4 (#805, 28 Oct 2026): 25 per converted standard (the
    #: `standards_convert:` steps) and 500 in total for November (`claude_spend.total_cap`: 20 again from 1 Dec).
    claude_budget_usd_per_step: float = 5.0
    claude_budget_usd_per_standard: float = 25.0
    #: Order 270.3: folder of the converter's draft files (outside the repo). Empty = the review reads none.
    standards_converter_dir: str = ""
    #: #806 S3: a Claude call is refused, before it leaves, unless every document its prompt carries is on the owner's
    #: approved list (`<data_dir>/claude_approved_documents.json`, by file sha256) - and when its caller declared nothing
    #: (`claude_approved`). ON, and it stays on: the switch exists for the test suite (pinned off in `tests/env_isolation.py`,
    #: whose fakes carry invented documents) and for a measurement on a copy. Env: CLAUDE_APPROVED_LIST_ENFORCED.
    claude_approved_list_enforced: bool = True
    claude_budget_usd_total: float = 500.0
    #: Local JSONL ledger: one line per call - time, step, model, tokens, cost,
    #: prompt digest. Never prompt or document text, never the key.
    #: ONE ledger per machine, not per checkout (#315): a worktree writes and
    #: checks the main checkout's file, so the USD caps are the caps.
    claude_spend_log: Path = shared_backend_dir() / "data" / "claude_spend.jsonl"
    #: Response cache (`claude_answer_cache`): the same request is served from here at USD 0.
    #: It holds model answers, so it sits with the database, never in git.
    #: None: `<data_dir>/claude_cache`, so it moves with DATA_DIR.
    claude_cache_dir: Path | None = None

    # ------------------------------------------------------------- the chat
    #
    # OWNER ORDER 2026-09-26 (chat redesign). The chat answers through the
    # reasoning provider above (Claude when configured, else the local engine)
    # and every Claude call is charged to the step "chat" in the ledger.
    #: The chat answer's output cap on the Claude lane. Was 250, which cut a normal
    #: multi-point answer short; raised to 1500, then to 4000 (owner order 2026-09-27,
    #: Claude-first mode): a tool-use answer that reads a document AND a standard needs
    #: more room than a single-passage extract did. A CEILING, not a target. The local
    #: engine keeps `max_output_tokens`: its 4096-token window has to hold the evidence
    #: too (`context_budget` subtracts the output cap from it).
    chat_max_output_tokens: int = 4000
    #: Low for answers grounded in documents; a little warmer for general
    #: knowledge, where a fixed phrasing helps nobody. Ignored by models that
    #: reject `temperature` (claude_models_without_temperature).
    chat_temperature_document: float = 0.2
    chat_temperature_general: float = 0.5
    #: How much of the conversation the model sees: at most this many recent
    #: turns, within this many (estimated) tokens. Filtered by the caller's
    #: permissions before either limit is applied.
    chat_history_turns: int = 10
    chat_history_token_budget: int = 3000
    #: The local engine's history budget. Its 4096-token window must hold the
    #: EVIDENCE first; memory never pushes a retrieved passage out.
    chat_history_local_token_budget: int = 600
    #: Chat redesign PR 6: the "Web" switch in the chat composer. OFF BY DEFAULT, and on
    #: its own it sends nothing: a chat web search also needs the market lane's two
    #: egress flags (`market_live_enabled`, `market_allow_public_egress`) and goes
    #: through that lane's whitelist, host allowlist, rate limit and audit. FROM `.env`
    #: ONLY.
    chat_web_enabled: bool = False
    #: Owner order 2026-09-26 (2d): the AI engineering check - Claude reads the
    #: datasheet and drafts observations a reviewer would raise, each gated
    #: (ai_engineering_check.accept) and stored as a pending, unconfirmed draft that
    #: never counts in the review code. ON BY DEFAULT since R26 step 7 (#763, owner rule
    #: "AI-first", 11 Oct): it runs on the configured model - the Claude lane when it is
    #: on (REASONING_PROVIDER=claude, both STANDARDS_READER_* egress flags and a key,
    #: within the USD caps), else the LOCAL model, which sends nothing off the machine.
    #: A slow or failed call is recorded on the run (a warning), never a failed review.
    #: Env: REVIEW_AI_CHECK_ENABLED (false turns it off).
    #: Part of #805, step 3 (owner order 3 Nov 2026, "the best CRS"): the AI senior review (A's code checks plus B's AI rows, only rows A
    #: lacks). OFF by default; nothing runs while it is off. Env: AI_SENIOR_REVIEW_ENABLED.
    ai_senior_review_enabled: bool = False
    review_ai_check_enabled: bool = True
    #: #1494: progress block of a running review (reads the jobs row only); off: no
    #: `progress_detail`. Env: REVIEW_PROGRESS_BAR_ENABLED.
    review_progress_bar_enabled: bool = True
    #: Owner, 25 Dec 2026: people read "the AI"; the engine's exact name stays in the records (`ai_words`). False = the way back.
    plain_names_enabled: bool = True
    #: Owner, 27 Dec 2026: the time and number of every request, in `<data>/logs/requests.jsonl` (`request_times`). False = the way back.
    request_times_enabled: bool = True
    review_progress_stall_amber_s: int = 120  # env REVIEW_PROGRESS_STALL_AMBER_S
    #: Owner order 3 Nov 2026: a requirement pairs with a datasheet field only when its SUBJECT is the same quantity
    #: (`subject_pairing`); a requirement with no subject stays unpaired, an engineer's question. Off by default.
    #: Env: PAIRING_SUBJECT_GATE_ENABLED.
    pairing_subject_gate_enabled: bool = False
    #: Seconds one LOCAL-model call of the AI engineering check may take before
    #: the check stops for the run (recorded). The Claude lane keeps its own.
    #: Env: REVIEW_AI_CHECK_LOCAL_TIMEOUT_S.
    review_ai_check_local_timeout_s: float = 300.0
    #: #501 (owner decision 2026-10-12): a SECOND, datasheet-only opinion by the Claude
    #: API after the check has run. "ollama" (default) = none. "claude" = asked only
    #: under REASONING_PROVIDER=per_task (or claude), both egress flags and a key; the
    #: packet carries the datasheet alone - no standard's text, no clause list - and
    #: declares only the submittal, so the approved-document lock decides per datasheet.
    #: Env: REVIEW_AI_CHECK_ENGINE.
    review_ai_check_engine: str = "ollama"
    #: #844: seconds the AI engineering check may take in total on the LOCAL
    #: model (it asks one page per call); pages left are named on the run.
    #: Env: REVIEW_AI_CHECK_LOCAL_MAX_SECONDS.
    review_ai_check_local_max_seconds: float = 1200.0
    #: #838: when a review's documents are not approved for the cloud model, the re-
    #: check runs on the LOCAL model. Seconds one such call may take, and seconds the
    #: whole run may take before it stops with what it has (the route answers a waiting
    #: request). Env: CLAUDE_RECHECK_LOCAL_TIMEOUT_S, CLAUDE_RECHECK_LOCAL_MAX_SECONDS.
    claude_recheck_local_timeout_s: float = 120.0
    claude_recheck_local_max_seconds: float = 600.0
    #: Output token cap per `review_ai_check` call. Raised from 4000 (2026-09-27):
    #: every one of the 10 historical calls at that cap hit `finish_reason ==
    #: "length"` and produced zero storable items - the check was truncating
    #: silently on every single run. Still finite (a worst-case estimate feeds
    #: `claude_spend.reserve` before the call leaves).
    review_ai_check_max_output_tokens: int = 12000
    #: Owner order 2d-2: for a standard the datasheet cites but the library does not
    #: hold, an OPTIONAL check against a PUBLIC web copy. OFF BY DEFAULT. Never for a
    #: company standard (SAES/SAMSS and the like) - those always read "Company
    #: standard - upload required" and nothing is searched for them. On its own this
    #: flag sends nothing either: it also needs the market lane's own two egress flags
    #: (`market_live_enabled`, `market_allow_public_egress`) and a configured search
    #: tier, and goes through that lane's host allowlist, rate limit and audit.
    review_web_standards_enabled: bool = False

    # ------------------------------------------------- Claude-first chat (tools)
    #
    # OWNER ORDER 2026-09-27. When Model=Claude and Claude is available, the
    # chat sends every message to Claude with tools (`chat_tools.py`) instead
    # of the router+gate+template pipeline above, which stays exactly as-is
    # as the fallback for Model=Local, Claude unavailable, over budget, or any
    # error mid-loop (`chat_claude_first.py`).
    #: A runaway tool loop is a runaway bill: refuse the NEXT tool call once
    #: this many have run for one answer, and answer with what was learned so
    #: far rather than looping forever.
    chat_tool_max_calls: int = 6
    #: Extended thinking (Claude's own reasoning channel, shown to the reader
    #: as "Thought for N s"), used only for a question judged complex - a
    #: comparison, a compliance question, one naming several documents, or an
    #: overview. Off (0) disables it outright.
    chat_thinking_budget_tokens: int = 2000
    #: `look_at_page` (vision): at most this many pages sent as images for one
    #: answer - a ceiling on cost and time, on top of claude_spend's USD caps.
    chat_vision_max_pages_per_answer: int = 4

    #: THE ONE HOST ALLOWLIST. Every outbound URL any tier builds is checked
    #: against this and refused if its host is not here. One list, in one
    #: place, so "where can this talk to" has a single answer that can be read
    #: without grepping three provider modules.
    #:
    #: CODE-LEVEL ALLOWLISTING IS DEFENCE IN DEPTH AND NOT THE CONTROL. A process that
    #: can open a socket can reach any host it likes; this list only stops the code in
    #: THIS repository from doing so by accident or through a mistaken config value. The
    #: real control is an OS-level firewall rule (or an egress proxy) restricting the
    #: backend process to these hosts, applied outside the application, where the
    #: application cannot edit it. This list is what makes an accident loud; the
    #: firewall is what makes a deliberate exfiltration hard.
    #:
    #: No tier-1 host is listed by default because no tier-1 vendor is chosen.
    market_allowed_hosts: tuple[str, ...] = (
        "api.openalex.org",
        "en.wikipedia.org",
    )

    #: Tier 1, general web search. GENERIC NAME, not a vendor's.
    #:
    #: The vendor originally suggested has started asking for a billing address, so the
    #: choice is unsettled. A setting called `tavily_api_key` would have to be renamed
    #: the day that changes, and renaming an environment variable on a client's machine
    #: is a silent breakage: the old name keeps being read from their `.env`, resolves
    #: to nothing, and the tier reports itself unconfigured while the operator believes
    #: they configured it. The vendor is named by `market_search_provider` and the
    #: credential is generic, so swapping vendors is a value change rather than a
    #: rename.
    #:
    #: EMPTY IS A NORMAL STATE, not an error. Tier 1 unconfigured means tier 1
    #: is not attempted, which is reported in `tiers_attempted`, and tiers 2
    #: and 3 still answer.
    market_search_api_key: str = ""
    #: Which tier-1 adapter to use. Empty means no tier-1 provider at all.
    #: Named separately from the key so a key can be present while the vendor
    #: is switched off, which is what you want while testing a migration.
    market_search_provider: str = ""
    #: The tier-1 endpoint, config-driven so a vendor swap needs no code
    #: change. Its host is still checked against `market_allowed_hosts`, so
    #: setting this alone cannot open a new destination.
    market_search_endpoint: str = ""

    #: Tier 2, OpenAlex. THE OPERATOR'S ADDRESS, NEVER THE CLIENT'S, and
    #: EMPTY BY DEFAULT.
    #:
    #: OpenAlex asks for a contact address to put a caller in its "polite pool" - better
    #: rate limits in exchange for being identifiable. That is a reasonable trade for
    #: whoever RUNS this software and an unreasonable one to make on the client's
    #: behalf: their address in an outbound query string tells OpenAlex which
    #: organisation is researching which standards, which is exactly the kind of
    #: inference this product exists to prevent. So it defaults to empty, the tier works
    #: without it on the common pool, and if it is set it must be the address of the
    #: operator deploying the system.
    market_openalex_contact_email: str = ""

    #: PER-TIER TIMEOUT. An offline-first product must not hang because somebody's
    #: network is slow. These are deliberately short: the feature is advisory background
    #: context, and a reader waiting on a spinner for a "reference - background only"
    #: row is worse served than one told the tier did not answer.
    market_tier_timeout_seconds: float = 6.0

    #: PER-TIER RATE LIMIT, as a minimum interval between outbound calls to
    #: the same tier. Not a quota: a floor on spacing, which is the shape that
    #: protects a free public API from a user holding down a button. Tier 2
    #: and tier 3 are donated public infrastructure and being a bad citizen on
    #: them is both rude and a fast route to being blocked.
    market_tier_min_interval_seconds: float = 1.0

    # ------------------------------------------------------------- notifications
    # Disabled by default: the local-only product must not open an SMTP
    # connection merely because a reminder was calculated. When enabled, the
    # validator below requires an explicit server, sender and recipient.
    smtp_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_recipient: str = ""
    # #440: exactly one TLS mode - STARTTLS on a plain port (587) or SMTPS
    # from the first byte (465). With neither, the lane refuses to start.
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: float = 10.0
    # Scheduled summaries are opt-in. The worker calls notifications.run_scheduled_summary.
    summary_schedule: str = "disabled"  # disabled, daily, weekly
    summary_hour_utc: int = 8
    summary_weekday_utc: int = 0  # Monday=0

    @model_validator(mode="after")
    def _refuse_a_non_local_answer_model(self) -> "Settings":
        """The process refuses to start on a misconfigured model host.

        FAILING CLOSED, AT THE EARLIEST POSSIBLE MOMENT. Audit entry 24 - the
        pre-commit hook that warned and exited 0 - is the reason this raises:
        a control whose absence is invisible is not a control, so a bad
        `OLLAMA_URL` stops the backend rather than logging something nobody
        reads and then posting the client's passages anyway.

        This is NOT the only gate, and deliberately so. `settings` is a live
        object: a test or a plugin can assign `settings.ollama_url` after
        import and pydantic does not revalidate on assignment. So
        `model_transport` checks again with the same function immediately
        before the socket - the market lane's gate-1/gate-2 arrangement, for
        the same reason: the early check can be bypassed, and the late one
        cannot be bypassed by anything short of editing that file.
        """
        check_model_url(
            self.ollama_url,
            allow_remote=self.answer_model_allow_remote_host,
            allowed_hosts=self.answer_model_allowed_hosts,
        )
        return self

    @model_validator(mode="after")
    def _refuse_an_open_unauthenticated_bind(self) -> "Settings":
        """HOST=0.0.0.0 (or any LAN address) with AUTH_MODE=disabled serves
        every document to anyone who can reach the port. Refused at startup
        unless `allow_unauthenticated_network_bind` says it is deliberate."""
        if (self.auth_mode == "disabled" and not is_loopback_bind(self.host)
                and not self.allow_unauthenticated_network_bind):
            raise UnsafeBindRefused(
                f"HOST={self.host!r} is not loopback and AUTH_MODE=disabled: "
                "every caller on the network would see every document. Set "
                "AUTH_MODE=demo_required, bind 127.0.0.1, or set "
                "ALLOW_UNAUTHENTICATED_NETWORK_BIND=true deliberately.")
        return self

    @model_validator(mode="after")
    def _datasheet_ai_time_limits_are_positive(self) -> "Settings":
        """A zero or negative limit would skip every page silently (budget)
        or fail every call at once (timeout): refused at startup instead."""
        if self.datasheet_ai_timeout_seconds <= 0 or self.datasheet_ai_max_seconds <= 0:
            raise ValueError("DATASHEET_AI_TIMEOUT_SECONDS and DATASHEET_AI_MAX_SECONDS must be positive")
        return self

    @model_validator(mode="after")
    def _form_reader_batch_size_is_sane(self) -> Settings:
        """0 would ask for nothing, more than the form's own cap would send one
        call bigger than the reader's schema allows: refused at startup."""
        if not 1 <= int(self.form_reader_batch_size) <= 25:
            raise ValueError("FORM_READER_BATCH_SIZE must be between 1 and 25")
        return self

    @model_validator(mode="after")
    def _datasheet_reader_mode_is_known(self) -> Settings:
        """A misspelt mode would silently run the default reader instead."""
        if str(self.datasheet_reader_mode).strip().lower() not in ("rules", "merge", "form"):
            raise ValueError("DATASHEET_READER_MODE must be one of: rules, merge, form")
        return self

    @model_validator(mode="after")
    def _validate_smtp_notifications(self) -> "Settings":
        """Fail closed when outbound notifications are explicitly enabled."""
        if not self.smtp_enabled:
            return self
        missing = [name for name, value in (
            ("SMTP_HOST", self.smtp_host),
            ("SMTP_FROM", self.smtp_from),
            ("SMTP_RECIPIENT", self.smtp_recipient),
        ) if not str(value).strip()]
        if missing:
            raise NotificationConfigError(
                "SMTP notifications are enabled but missing: "
                + ", ".join(missing))
        if not 1 <= self.smtp_port <= 65535:
            raise NotificationConfigError("SMTP_PORT must be between 1 and 65535")
        if bool(self.smtp_username) != bool(self.smtp_password):
            raise NotificationConfigError(
                "SMTP_USERNAME and SMTP_PASSWORD must be provided together")
        if self.smtp_timeout_seconds <= 0:
            raise NotificationConfigError("SMTP_TIMEOUT_SECONDS must be positive")
        if not self.smtp_starttls and not self.smtp_ssl:
            raise SmtpTlsRefused(
                "SMTP notifications need TLS: set SMTP_STARTTLS=true or SMTP_SSL=true")
        if self.smtp_starttls and self.smtp_ssl:
            raise NotificationConfigError(
                "set only one of SMTP_STARTTLS and SMTP_SSL")
        return self

    def embed_intra_op_threads(self) -> int:
        """`embed_threads`, or half the logical cores (at least 1) when 0."""
        if self.embed_threads and self.embed_threads > 0:
            return int(self.embed_threads)
        return max(1, (os.cpu_count() or 2) // 2)

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.upload_dir):
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()

# numparse may not import the app, so the app hands it the switch (#1515).
from . import numparse as _numparse  # noqa: E402

_numparse.LEADING_DOT_SWITCH = lambda: settings.leading_dot_decimal_enabled

#: The settings that can change an ANSWER. Kept beside the settings so the list
#: drifts with them rather than living in the reports module and going stale.
#: Deliberately excludes host, port, paths and auth: a report generated on a
#: different port is not a different answer.
ANSWER_AFFECTING_SETTINGS = (
    "answer_model", "num_ctx", "max_output_tokens", "temperature",
    "chat_max_output_tokens", "chat_temperature_document", "chat_temperature_general",
    "chat_history_turns", "chat_history_token_budget", "chat_history_local_token_budget",
    "chat_tool_max_calls", "chat_thinking_budget_tokens", "chat_vision_max_pages_per_answer",
    "chunk_target_tokens", "chunk_overlap_tokens", "chunk_max_tokens",
    "search_candidates", "rerank_candidates", "rerank_max_tokens",
    "generated_context_chars", "answer_context_chars",
    "answer_top_k", "generated_context_passages",
    "claude_context_passages", "claude_context_chars", "claude_context_tokens",
    "ocr_rec_model", "ocr_expected_script",
    "local_num_ctx",
    # A8/#922: these change a REVIEW's verdict (which engine answered, which
    # reader read the sheet, whether applicability is decided by taxonomy or
    # by model reasoning), not only a chat answer; config_version is stamped
    # on every review run (review_jobs.py, submittal_review.py) as well as on
    # chat reports, so leaving them out hid a change of a run's AI settings.
    "ai_task_model", "datasheet_ai_reader", "match_engine",
    "applicability_reasoning_enabled",
    "ai_division_scope_enabled",
    "ai_answer_reuse_enabled",
)
ANSWER_AFFECTING_SETTINGS += ("answer_prompt_variant",)
ANSWER_AFFECTING_SETTINGS += ("scope_type_words_rule_enabled",)


def config_version() -> str:
    """First 16 hex of a hash over the answer-affecting settings, sorted.

    Stamped on every report so two reports can be told apart when the answer
    machinery changed between them, and NOT told apart when only the port did.
    """
    import hashlib
    import json

    subset = {k: getattr(settings, k) for k in sorted(ANSWER_AFFECTING_SETTINGS)}
    subset.update(answer_affecting_when_changed(settings))
    return hashlib.sha256(
        json.dumps(subset, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]
