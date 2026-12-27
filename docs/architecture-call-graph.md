# Production call graph — as the code is (B2 record)

- **Commit read:** `main` at `1b445af` (2026-09-24), clean tree. Nothing was run to produce
  this document; every row was read from code. Source trace: a read-only sweep of
  `backend/app/`, `backend/tests/` and `frontend/src/`, checked against spot reads.
- **Deployment state:** live backend on this PC runs `main` `f8f07d1` (the only later commit,
  `1b445af`, is docs-only), `AUTH_MODE=demo_required`, 127.0.0.1:8000.
- **A record of 24 Sep 2026**, kept for its line references. The current overview is
  [`architecture.md`](architecture.md); the current list of modules is [`system-map.md`](system-map.md).
  Where this file says "docs/architecture.md section N" it means the September text, in the git history.

Legend: **LIVE** = reachable from a registered HTTP route or one of the two background
threads. **OFF** = wired but disabled by a config default. **DEAD** = no production caller.

## 0. Process shape

One FastAPI process (`run.py`). Routes: 108 `@app.*` in `main.py` plus one router,
`watch_api` (`main.py:204`, the only `include_router`). Startup (`main.py:91-172`) runs the
schema ensures and migrations, `fail_orphaned_review_runs`, `standards.recover_stale_extraction_jobs`,
then starts **exactly two background threads**: `IngestionWorker` (`ingest.py:90`) and
`FolderWatcher` (`watcher.py:363`).

## 1. Library processing

| Stage | Implementation | Production caller | Gate / config default | Tests | State |
|---|---|---|---|---|---|
| Upload | `upload.ingest` (`upload.py:237`): stream, hash, `jobs` row, classification suggestion | `POST /api/documents` (`main.py:317`), watcher `_handle` (`watcher.py:702`) | `max_upload_mb=512` | test_upload* , test_xlsx_upload | LIVE |
| Office/scanned datasheet input | `datasheet_inputs.page_texts` / `pairs_from_rows`; seams in `upload.ingest` (.docx), `extract.extract_document` (`_office_rows`), `datasheets.pdf_condition` / `_pairs_from_pdf_page` / `_pairs_from_ocr_fallback`, `tables.parse_page_tables` | the upload and ingest worker above | `DATASHEET_OFFICE_INPUT=false` | test_datasheet_inputs | OFF by default |
| Watcher | `FolderWatcher.scan_once` → `_handle` → `upload.ingest` → `_apply_role` → `classification.set_role(only_if_unset)` | startup thread | `watch_folder=""` = off; `watch_interval_seconds=300`. **The three `watch_*` settings are declared twice in `config.py`** (:407-453 and :476-522) | test_watch_folder | LIVE when configured (configured on this PC) |
| Worker loop | `IngestionWorker._run` → `process` (`ingest.py:360`), status-driven QUEUED → EXTRACTING → CHUNKING → INDEXING_KEYWORD → PARTIALLY_SEARCHABLE (OCR, embed) → READY | startup thread | `job_max_retries=3`, `job_retry_base_seconds=60` | test_stage_atomicity, test_job_queue_177, test_job_claiming_race | LIVE |
| Text | `extract.extract_document` (`extract.py:138`), PyMuPDF in a process pool, writes `pages` | worker; `POST .../extract` (`main.py:588`) | `extract_processes=1` | test_extract | LIVE |
| OCR | `ocr.recognise_document` (`ocr.py:274`), RapidOCR + PP-OCRv6 det/rec tiny ONNX, writes `page_ocr`; only pages flagged `needs_ocr`; runs AFTER the keyword index | worker | `ocr_dpi=150`, `ocr_processes=1`, `ocr_threads=1` | test_ocr | LIVE (0 scanned pages in this corpus — untested on real scans) |
| Chunking | `chunker.chunk_document` + `quality.py` gate, writes `chunks`, `exclusions` | worker; `POST .../chunk` (`main.py:598`) | `chunk_target_tokens=300`, overlap 60, max 480 | test_chunker, test_quality_gate | LIVE |
| Keyword index | `fts_index.index_document`, FTS5 `chunks_fts` (`fts_index.py:28`) + `chunks_vocab` | worker | — | test_keyword | LIVE |
| Embeddings | `IngestionWorker.embed_pending` (`ingest.py:578`) → `Embedder.embed_passages`; e5-small ONNX int8; float32 BLOBs in SQLite `chunk_vectors` | worker; `POST .../embed` (`main.py:618`) | `embed_model_dir`, `embed_batch_size=16` | test_embedder, test_vectorcache | LIVE |
| READY hooks | `_finish_if_embedded` (`ingest.py:716`): queue requirement extraction (COMPANY_STANDARD); extract facts, classify equipment type, classify metadata (CONTRACTOR_SUBMITTAL) | worker | keyed on `document_role` | test_ingest_fact_extraction, test_submittal_metadata_classification | LIVE — **see gap G1** |
| Requirement extraction | `standards.extract_requirements` (`standards.py:608`): deterministic sentence split + mandatory-verb regex, **no model**; queued via `enqueue_extraction`, claimed atomically by `next_extraction_job` (:1120), run by `run_extraction_job` (:1152), drained by the worker only when no document needs work (`ingest.py:300`) | READY hook, `set_role`, `POST .../requirements/extract-async` (`main.py:2693`), sync admin route (`main.py:2583`) | — | test_standards_3b, test_job_queue_177 | LIVE |
| Datasheet facts | `datasheets.extract_facts` (`datasheets.py:1843`): deterministic grid + text-block parsing; `replace=True` supersedes (ADR-0024). Vision tier `_pairs_from_vision_fallback` is a hard-coded `return []` (the B4 vision reader below is separate). B4: with `GEOMETRY_READER_ENABLED` (default off) `geometry_reader.read_page_rows` adds `extraction_method='geometry'` facts (rule reader wins; disagreement kept as `validation_state='conflict'`; geometry-only pages stay not-read in the page ledger), and `comparison.run_comparison` names numeric requirements and labels via `field_naming.ensure_names` (labelling provider, code-verified quotes; under REASONING_PROVIDER=per_task, in a Claude-lane review run, field naming (b4-naming2) follows MATCH_ENGINE and the clause-check proposal (`ai_requirements.propose_checks`) follows AI_CLAUSE_REVIEW_ENGINE; requirement_value_question stays local - LP3) and pairs by field-name equality before containment; such a pairing never carries a verdict. B4 items 1-3 (same flag): `vision_reader.read_page` sends each page image through `reasoning_provider.ClaudeProvider` -> `reader_api.build_request(images=...)` -> `reader_transport` (Claude only, step `b4-vision`) and keeps a label/value only when code proves it on the text layer beside its label, or in a geometry cell (`extraction_method='vision'`; rule/geometry facts win; vision-only pages stay not-read in the ledger, with the model's page kind as a recorded reason); `row_noise.noise_reason` drops page furniture from every reader; field naming (step `b4-naming2`) now also names BLANK fields, and a field-name pairing is always NEEDS_ENGINEER_REVIEW. With `DATASHEET_AI_READER` (`off` default | `ollama` | `claude`; not yet measured) `datasheet_ai.read_pages` reads every page with text through `claude_datasheet.read_page` before the write transaction (ollama: `reasoning_provider.OllamaProvider` -> `model_transport`; claude: `reasoning_provider.claude_unavailable` gate, then `reader_transport` wrapped in `claude_spend.metered`, step `datasheet-ai-reader`) and `datasheet_ai.merge_readings` merges it with the rule facts per page and field: agreed = one fact at 0.7, disagreement = both kept as `validation_state='conflict'`, AI-only = `extraction_method='model'`; engine failure = rules only with a reason | READY hook; `create_review_run` → `_extract_facts_if_none` | — | test_datasheets, test_179_layouts, test_b40_fact_orphan_guard | LIVE (vision tier DEAD) |
| Classification | `suggest` at upload; `classify_equipment_type_for_submittal`, `classify_metadata_for_submittal` from READY hooks only; `confirm` from `PUT /api/documents/{id}/classification` (`main.py:1119`) | as stated | — | test_classification_*, test_document_roles | LIVE — **see gap G1** |

**Page ledger (B3, ADR-0025).** `page_ledger` table + `page_ledger.py`: one row per page of
every document - native text status, OCR status, index status with the excluding rule,
layout/vision status (both "no stage yet"), and for a submittal whether fields were read
from the page and, if not, why. Refreshed by the ingest READY / no-searchable hooks, by
`extract_facts` (which now records its per-page outcome instead of discarding it) and by
every review run; read by `GET /api/documents/{id}/page-ledger` (scoped) and summarised on
the run as `page_coverage`. Before B3 page state was spread over `pages`, `page_ocr` and
`exclusions`, and the fact-parse outcome was not stored anywhere.

## 2. Engineering review

`POST /api/reviews/run` (`main.py:1866`, admin-gated, 409 if a run of the same document is
running) calls, in order:

1. `submittal_review.create_review_run` (`submittal_review.py:493`) — inserts the run
   (`running`), extracts facts if the document has no current facts.
2. `applicability.select(..., persist=True)` (`applicability.py:378`) — **deterministic, no
   model**: standards cited in the submittal, four attribute matches (equipment type,
   discipline, service, project), and `_match_semantic` (:291), which despite its name is
   **FTS5 keyword search only** over up to 12 distinctive terms. Cited-but-absent standards
   are recorded as missing.
3. `comparison.run_comparison` (`comparison.py:962`):
   - **Requirement inventory, not top-k:** every `standard_requirements` row of every
     applicable standard (`standards.list_requirements`). The hybrid top-k
     `standards.search_requirements` had **no caller** and was retired (#197).
   - **Pairing:** `match_by_containment` (:1288, deterministic) first; `match_by_model`
     (:1632) only if containment found nothing AND `settings.match_enabled` — **default
     True since 2026-10-11 (owner order item 4)**: the model's choice passes
     `match_rules.refusal`; a refused proposal is never used, an allowed one is a
     normal pairing labelled `MODEL_PAIR_PREFIX`; off, the rationale is tagged
     `MODEL_DISABLED`.
   - **Verdict:** `compare` (:266) — deterministic unit arithmetic (`claims.normalise`);
     unit guard and ambiguity force `NEEDS_ENGINEER_REVIEW`.
   - **Citation check:** `create_finding` (:633) → `_citation_resolves` (:610): chunk
     exists, belongs to the document, covers the page.
   - `model_opinions` / `_reconcile` exist but the route passes no opinions — never runs.
4. Review code: `recommend_code` (:858) → `_store_run_outcome`; engineer code via
   `POST /api/reviews/runs/{id}/code` (`main.py:1663`).
5. CRS: `GET /api/reviews/runs/{id}/crs` (`main.py:3251`) and `/crs/preview` (:3297) →
   `_crs_content` → `crs_mapping.build_crs_rows` → `crs_export.build_crs` / `build_crs_view`.

**Corrected 2026-10-18 (order 117 item 8): the live review DOES call the model by default.**
The paragraph that stood here described `1b445af` (2026-09-24) and said the review made no
model call and that no model output reached a finding; both are no longer true:

- **The AI datasheet reader** (`datasheet_ai.py`, `settings.datasheet_ai_reader = "ollama"`)
  reads fields during extraction, each value with its page quote. A value decides like a
  code-read fact only when code has proved its quote on the page (`quote_on_page` in its
  provenance, `comparison.ai_quote_proved`).
- **The requirement matcher** (`settings.match_enabled = True`, `match_engine = "ollama"`)
  pairs a requirement with a submitted field (`comparison`); its choice is checked
  (`_checked_choice`), and a malformed or failed one is recorded as such.
- Both run on the local model through `model_transport.py`; either uses the Claude API only
  under the gates of CLAUDE.md rule 1. `quotes.py` (B23) no longer exists.
- **The division scope** (`ai_applicability.division_gate_for_run`,
  `settings.ai_division_scope_engine = "ollama"`) reads a standard's part scopes through
  `ai_task_runner.run_task`. With `claude`, `division_text.claude_reader` hands it a
  `ClaudeProvider` (`rp.claude_for_task`, step `division_scope`), so each call passes
  `claude_spend.answer_on_file` and `reserve` and leaves through `reader_transport`. Unread
  parts hold their rules. In a Claude-lane run with the local engine setting, the step is
  skipped by `local_engine_bar` and listed as not checked.

**Who may use Claude under `per_task` (12 Nov 2026).** Each step that has its own engine setting asks
`reasoning_provider.claude_unavailable_for_task(<setting>)`; the settings a normal review reads are listed once, in
`local_engine_bar.REVIEW_ENGINE_SETTINGS` (`match_engine`, `vision_reader_engine`, `datasheet_ai_reader`,
`crs_ai_wording_engine`, `review_ai_check_engine`, `ai_clause_review_engine`, `ai_division_scope_engine`,
`ai_engineering_review_pass_engine`). The chat has its own, `chat_model_engine` (`CHAT_MODEL_ENGINE`, default ollama), which
is not in that list and never bars a review: under `per_task` the model picker offers Claude, and an explicit "claude"
request goes out through `ClaudeProvider` (`reader_transport`, `claude_spend` caps, approved and block lists), only when it
says claude (`chat_model._gate`); the default stays the local model. The AI reviewer (rule review and general review) has its own,
`agent_review_engine` (`AGENT_REVIEW_ENGINE`, default ollama): `agent_claude.gate_open` and
`agent_review_gate.claude_lane_open` (the agent-status route) are open under `claude`, or under `per_task` only when that
setting says claude; `ollama` closes both. `local_engine_bar.is_claude_lane_run` is true under `claude`, and under `per_task`
only when one of `REVIEW_ENGINE_SETTINGS` says claude: a normal review with every engine local is not barred. The bar is decided per job by
`is_claude_lane_run(agent_job)`: the AI reviewer's job (`jobs.stage = agent_review`, it carries `review_jobs._review_scope`) is
barred exactly when its own gate is open; a normal review by the rule above. The reviewer's own setting does not bar a
normal review. The page re-read before a silent line (`agent_review_reread`, switch `AGENT_REVIEW_REREAD_SILENT_ENABLED`, default off) costs, per silent line, at most one page re-read by the second model, one re-ask of the lead on that page, the normal second opinion and the context check of a Fail, all through `Runner.call`, so the step gate, the lane gate, the approved-document check and the caps apply as to any call. Stored answers (`agent_review_reuse`, switch `AGENT_REVIEW_REUSE_ANSWERS_ENABLED`, default off) are used INSIDE `Runner.call`, before `_admit` and before `agent_claude._call`: a stored complete answer to a byte-identical reader batch request stands in only when the lane is open and the approved-document check passes, makes no call, reaches no spend, and is decided again by the same gate; only the first-reader and second-reader batch calls ask for it (`reuse=`), never the per-item second opinion, the context check or the page re-read. The app's second opinion on a Claude review is Claude (`agent_review_run`); the local second opinion exists
only in `scripts/run_agent_review.py`.

Section 2's line references above are still those of `1b445af`.

## 2b. General review (`aim_review`): the one Review button since 18 Nov 2026 (added 26 Nov 2026, builder A, read from code)

The old engine above is off behind its way-back switch (`REVIEW_OLD_ENGINE_ENABLED`). The Review button starts a general review job:
`POST /api/reviews/start` -> `aim_review_jobs` (the job) -> `aim_review.run` -> `aim_review/engine.run` -> `engine._steps`, in order:
page pictures (`pictures.read`, own switch `AIM_PAGE_PICTURES_ENABLED`, off), the stored paper (`paper.load_paper`, unread pages
named by `unread`), naming (`steps.s1_identify`, step `aim_identify`), the checklist (`checklist`: selection `aim_select`, the
build `aim_checklist` / `aim_checklist_knowledge`, the attack `aim_attack`), the judge (`aim_judge`, side by side), then
`_after_judge`: the reference papers (`references`, `aim_reference`), the second read (`aim_second_read`), the whole-paper check
(`aim_answered`) and the editor (`aim_edit`). Code decides each line (`steps._decide`: quotes, numbers, labels). The run is stored
by `aim_review_store.finish_run`.

**Where the paper is placed** (`document_groups.route`, called on the naming step's answer in `engine`; code only, no model, no
network). `document_groups.place` chooses the paper's family and document group from its kind, its subject and subject key, its
file name and the equipment type the naming recorded. Strongest signal first: a group that LISTS that equipment type (`equipment`:
equipment taxonomy ids an owner or engineer assigned to the group, checked against the taxonomy on load; update 14), a group name
standing whole in the text, a name whose every word stands in it (any order, plurals folded), a group naming the equipment's main
word. When the client's own list is loaded (`backend/data/document_groups.local.json`, git-ignored) only its groups are used; with
no match and not exactly one group of the paper's kind, the paper keeps its family and no group (never an invented repository
example). A paper placed by its kind only RECORDS the placement (`identity.document_group`, `kind_placed`): its prompts, lines and
measured score are unchanged. A paper the naming calls `other` is reviewed with its family's route kind only with
`KIND_FAMILY_ROUTE_ENABLED` on (off by default).

**The ways out of a general review.**
- **Every model call** goes through the run's ONE model object: `engine._Carried` around `ClaudeModel` (Claude) or
  `local_model.LocalModel` (Local). `ClaudeModel.ask` holds the run's meter (USD cap), declares the call's documents
  (`claude_approved.carrying(carries)`, which the approval gate checks), and sends through `reader_transport` and
  `agent_claude._send_once`, so every call is a `claude_spend` ledger line under its own step name. `LocalModel` reaches only the
  local engine (`model_transport`).
- **Page pictures** are the exception: `pictures._Metered` -> `reasoning_provider.ClaudeProvider` -> `reader_transport`, charged to
  the same run meter (step `aim_page_pictures`).
- No other path in `aim_review` opens a connection.

**The nine-role record** (`aim_review/roles.py`, with `AIM_U13_ENABLED` on; off, nothing is imported and no table is made).
- `updates.nine_wrap` puts `roles.Recorded` around `engine._Carried`: every call writes a "sent" call row and one read row per
  document it declares (the paper's pages by their marked text, a book's pages by its rules, pages and clause windows found in
  the request, a reference paper's windows) BEFORE it is handed on, then its end state. A request holding the paper's pages
  without declaring the paper is refused there.
- The page-picture reader gets the same record (`Recorded.pictures`): page, picture count, checksum of the picture bytes.
- `aim_review_jobs._roles_end` -> `roles.finish` writes each role's end state, calls, cost and counts when the run ends.
- `scripts/nine_record_check.py` checks a run's record read-only, including that every ledger reservation of the run matches a
  recorded call by step and documents.

## 3. Model and network layer

Every module that can open a socket:

| Module | Destination | Production caller | Gate | State |
|---|---|---|---|---|
| `model_transport.py` | `settings.ollama_url`, validated by `config.check_model_url` at settings load (:794) and before every request (:111) | `answer._call_model` (Tier 2 chat), `analysis.ollama_generate` (summary, recommendation), `comparison._ask_model_once`, `metrics` probes | `answer_model_allow_remote_host=False`, `answer_model_allowed_hosts=()` | LIVE, loopback only |
| `market_transport.py` | `market_allowed_hosts` | `POST /api/market/search` (`main.py:1369`) | `market_live_enabled=False`, `market_allow_public_egress=False` | OFF |
| `reader_transport.py` | Anthropic API | only `claude_api.py` | `standards_reader_enabled=False`, `..._allow_public_egress=False` | DEAD |
| `notifications.py:64` (`smtplib.SMTP`) | `smtp_host` | management-summary e-mail, deliverable/risk notifications | `smtp_enabled=False` | OFF — covered by `tests/test_socket_containment.py` since #196 (`smtplib`/`ssl` roots; sole importer); bodies pinned by `tests/test_196_notification_bodies.py` |

Models configured: `answer_model="hf.co/unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_XL"` (the default since 27 Oct 2026; before it `qwen3.5:4b`) (Ollama 0.34.3 at 127.0.0.1:11434; installed
`qwen3.5:4b`, `qwen3.5:9b`, `mistral:7b`); embeddings e5-small int8 ONNX; reranker
ms-marco-MiniLM-L-6-v2 int8 ONNX; OCR PP-OCRv6 tiny ONNX.

**The Claude lane (revived 2026-09-25, #222):** `claude_api.router` is registered in `main.py`; its routes answer
409 `model_disabled` unless both standards-reader egress flags are on. `reasoning_provider.get_provider()` picks
`ClaudeProvider` only when `REASONING_PROVIDER=claude` AND both flags AND a key; otherwise `OllamaProvider`, with
the reason logged. Every Claude call leaves through `reader_transport` (the one socket) and is priced and capped by
`claude_spend` (USD 5 per step of one review run, USD 10 for AI clause review, at most USD 15 for the whole run; per step all time for a call with no run, #1584; USD 100 a day; total; ledger without text). Since 2026-09-30 the check is a RESERVATION:
`claude_spend.reserve` checks the call's worst case and writes it to the ledger in one step under a lock (a
process-local mutex plus an OS lock on `<ledger>.lock`), so threads and processes sharing one ledger cannot all
pass on the same last dollars; `settle` replaces it with the reported cost, and `settle_failure` charges a call that
failed after it may have been sent (timeout, dropped stream, 1 MB cap) its final usage or its worst case, releasing it
only when `reader_transport.unbilled` proves no billable work. `ClaudeProvider` (`reason`, `stream`, and a batch
via `reserve_all`) reserves itself and caches by (model, prompt version, input hash); the three `claude_api` review
routes get the same reservation and ledger through `claude_spend.metered(transport, step)` inside `_model_call_or_409(step)`
(one step per route, e.g. `claude-recheck`), plus `claude_budget`'s per-run call cap, and are NOT cached (fixed
2026-09-27: before that they had only the call cap and their spend never reached the USD ledger). Page IMAGES (B4 vision reader, behind `GEOMETRY_READER_ENABLED`) ride in the same request: `Packet.images` -> `reader_api.build_request(images=...)` (PNG/JPEG only; same gates) -> `reader_transport`; the image digests are part of the prompt hash and cache key, and the worst-case cost counts image tokens.

AI clause review on the Claude lane (`AI_CLAUSE_REVIEW_ENGINE=claude`, default local): `clause_review.for_review` ->
`clause_review_claude.for_review` -> `rp.claude_for_task` -> `claude_batch_run.run(max_wait_s=0)` -> `reader_transport.batch_*`,
step `clause_review`. It submits and returns; `ingest` idle loop -> `worker_review._idle_wait` -> `clause_review_claude.poll_due`
reads the batch, writes the rows through `clause_review._store_row` and closes the status. Otherwise `clause_review.run`, local, with its limit.

## 4. Conversation

- Routes: `GET /api/answer` (`main.py:710`) → `answer.answer` (`answer.py:475`);
  `POST /api/conversations/{id}/ask` (`main.py:2374`) → `chat.ask` → `answer.answer`.
- History: `chat.resolve_followup` uses up to `FOLLOWUP_WINDOW` prior **user questions**;
  prior answers never reach retrieval. The rewritten query is not stored
  (B9A work). (Since 2026-09-26 the MODEL sees the permission-filtered conversation as
  labelled context, `chat_model.history`; on the Claude-first lane it is sent in the first
  USER message inside `<prior_conversation>` delimiters, never in the system prompt -
  `chat_claude_first._first_message`, 2026-09-30.) Claude-first tools are scoped by
  `chat.claude_scope` (the conversation's/selected document, intersection only).
- Retrieval: `search.search` (`search.py:797`) = FTS5 BM25 + exact cosine through
  `vector_store.search` (sqlite-vec `vec0`, numpy `vectorcache` fallback), scope applied
  **before** top-k inside the KNN, fused by RRF
  (`RRF_K=60`), identifier boost, then the local cross-encoder reranker (falls back to RRF
  order if the model file is missing). `search_candidates=30`, `rerank_candidates=16`.
- Tier 1 returns a verbatim passage without a model; Tier 2 calls Ollama; credibility floor
  `MIN_RERANK_SCORE=-3.0`; `validate_citations` and `strip_half_citation` check output.
- Analysis (`/api/analysis/*`) retrieves with `rerank=False, dense=False` (`analysis.py:517`).
- Chat reuses none of the review's evidence/validation services (B9's target).
- Records answers (update 14, #1926; builder C): `chat.ask` asks `chat_records.result` just after the collection summary and
  BEFORE the library count and the Claude-first lane, only when no paper is picked and the conversation is not about one paper.
  `chat_records.kind_of` checks `chat_db_tools.enabled()` (CHAT_DATABASE_TOOLS_ENABLED, off) FIRST, so with the switch off no
  records question is answered at all, the list by kind included, and Chat goes on exactly as before (review of #1926: the
  list by kind had answered with the switch off, naming papers with no document id a reopened chat could withhold, and taking
  over questions about picked papers). With it on, code answers from the database on both engines with no model: signed
  reviews, a paper's face review, technical queries waiting for evidence (their own visibility), papers by kind; each from the
  reader's read set minus the register and the block list (`chat_db_tools._documents`). Queued for update 15
  (`o14/u15-C-chat-privacy2`): every paper an answer names stored in `derived_document_ids` (withheld once unreadable),
  `chat_model.history` skipping every records answer, and the block list applied to every document a comment names
  (`tag_cross._papers`, `chat_db_tools.withheld_names`).

## 5. Access control

`access.current_scope` (`access.py:280`): `unrestricted_scope` under `AUTH_MODE=disabled`,
empty scope for an anonymous caller under `demo_required`, otherwise `scope_for_user` (one
grant-table query). Applied as a mask before top-k in keyword and dense search, and as SQL
`_scope_clause` in review, standards and CRS. Classification can only narrow. System actors
(`run_extraction_job`, ingest fact extraction) use every document id, by design.

## 6. Gaps found (new issues)

- **G1 — role set after READY skips downstream work (#195).** `PUT .../classification` (`confirm`)
  setting `COMPANY_STANDARD` queues no requirement extraction (only `set_role` does);
  a `CONTRACTOR_SUBMITTAL` role set after READY by either route runs no fact extraction
  (lazy at review time) and **never** runs equipment/metadata classification.
- **G2 — socket containment incomplete (#196). Closed by #196:** `smtplib` and `ssl` are
  network roots, `notifications.py` is the fourth allowlisted socket module and the only
  `smtplib` importer, and each sender's message is pinned to its template. CLAUDE.md once
  said only `market_transport` may open a socket (false; retraction: honesty audit entry 49).
- **G3 — dead and duplicate code (#197).** `quotes.py`, `extraction_schema.py`,
  `standards.search_requirements`, the vision no-op; duplicate definitions of
  `analysis.is_comprehensive` (:73, :313), `analysis._synthesise` (:717, :754), and the
  `watch_*` settings — the later definition silently wins.
- Existing issues covering the rest: #181 (reasoning on the review route), #180 (vision),
  #183 (title-block metadata), #182 (standards inventory), #193 (facts not pairing),
  #192 (pre-B40 orphans).

## 7. Target architecture (master order B2) vs. today

| Target step | Today | Stage |
|---|---|---|
| Durable jobs | Only requirement extraction is a queued job; every other stage runs inline in one worker thread | B11 |
| Page inspection and routing, page ledger | Ledger built (B3); OCR still routed by `needs_ocr` flag only | B3, B4 |
| Native / OCR / table-layout / selective vision | Native + OCR + rule-based table parsing; vision DEAD | B4, B7 |
| Cited facts, clauses, metadata | Yes, deterministic; metadata classifier from #176 | B4, B5 |
| Structure-preserving chunks, embeddings, keyword index | Yes | B6 |
| Classification → standards and edition applicability | Live since 2026-09-25: applied only on evidence (cited, equipment/service/project classification, or a verified scope clause via `applicability_v2` with an owner-approved taxonomy); discipline-only and similarity-only are considered, not applied; cited-but-not-held is `MISSING_LOCALLY` and blocks approval. No edition model | B5 |
| Requirement inventory | Yes (all rows of applicable standards) | B5 |
| Evidence retrieval for review | Containment on field names; no retrieval per requirement | B6, B8 |
| Bounded AI reasoning + independent validation | OFF / DEAD (`match_enabled=False`, seam unused, `quotes.py` unused) | B8 |
| Findings, coverage report, CRS, engineer approval | Findings + CRS + engineer code: yes; coverage report: no single definition | B10 |
| Conversation: permitted history, cited answer | Yes, questions-only history, no query rewrite stored. Recorded requirements: `chat-requirements-b6c-b9.md` | B6C, B9, B9A |

Primary-source research behind these choices is in ADR-0019 (layout/tables: Docling,
DocLayNet), ADR-0020 (visually rich retrieval: ColPali), ADR-0021 (structured requirements:
CODE-ACCORD), ADR-0022 (retrieval/evaluation: Microsoft RAG guidance), ADR-0023
(queueing/backfill: AWS large-scale pattern). No component is replaced by this stage: B2
changes documentation only.
