# Claude-only reasoning: inventory of every AI call site

Owner requirement (16 Dec 2026): every AI REASONING step runs on Claude through the Claude app connected to this computer (MCP, the
owner's subscription, USD 0). No paid Claude API. No local-model reasoning. The Claude app away = the step waits and says so. The
local model keeps only extraction, OCR, embeddings and search.

Read from the code on `main` after #2298 (merged) and this change. No client data: modules and step names only.

## How it is enforced (three chokepoints, one guard test)

| Chokepoint | What it does | Where |
|---|---|---|
| Paid API | Every BILLED request of the only Claude API socket module (a Messages call, a stream, a batch create) is refused before a client is built, with the plain sentence "This step runs on the Claude app; the paid API is not used". No switch turns it back on (not the flags, the key, `REASONING_PROVIDER`, the engine settings, nor `LOCAL_REASONING_ENABLED`). Never sent, so never charged. Free reads (model list, a batch's status, results, cancel) unchanged. | `reader_transport.refuse_paid` |
| Local model | `OllamaProvider.reason` / `.stream` refuse while Claude-only holds; every direct `model_transport` write call (`/api/generate`, `/api/chat`) is guarded by `claude_only` in its own function, or is on a short list of calls that reason about nothing. | `reasoning_provider._local_reasoning_allowed`, `claude_only.refuse_local` |
| App lane | Every moved step asks the shared adapter `claude_host.HostProvider` (feature `reasoning`) under its own step name; the send gate (`claude_spend._refuse_unapproved` -> `claude_approved.refusal`) is asked before the request is written and again after any wait. | `claude_only.app_provider`, `claude_host` |

Guard tests: `backend/tests/test_claude_only_no_api_no_local.py` (walks every local write call site in `backend/app`,
`backend/tools` and `scripts`; checks the paid-API refusal in source and in behaviour with every switch on; the three
`claude_api` routes; the moved steps; the screens) and `backend/tests/test_claude_only_every_step.py` (every moved step end to
end through the real `HostProvider` and its own reader, app-style answer).

`LOCAL_REASONING_ENABLED` (the way back of #2298) is RETIRED: set true it has no effect and only logs "ignored: reasoning runs on
the Claude app". Nothing in the running app can turn local reasoning or the paid API back on. The old local paths are reached only
by the test suite, through the test seam `claude_only._LOCAL_FOR_TESTS` (set by `backend/tests/conftest.py` alone).

## Counts

Counted by the rows of the tables below (one row = one reasoning step or one route of a step).

| | Rows |
|---|---|
| Reasoning rows found | 38 |
| On the Claude app before this change (#2298 and earlier) | 19 |
| Moved to the Claude app now | 4 (page-picture reader `b4-vision`, the general review's page-picture stage, the AI engineering check's second opinion, the rule clause equipment scope) |
| Refused routes of a step that runs on the app another way | 4 (the general review's Claude API model, the general review's Local only, the old AI reviewer on the local model, chat through the Claude API) |
| Moved to the Claude app by the standards change (o14/claude-app-standards) | 4 rows (the four batch jobs; the label lane with the approval step and its judge; the standards converter; figure reading of rule books) |
| Remaining with no app route, refused in plain words | 7 after the standards change (the table REMAINING below); before it 11. Live-reachable among them: the old AI reviewer (old method only), the two old `claude_api` routes, the online rule-book search (off by default); the rest are offline scripts or admin jobs |
| Non-reasoning local calls (allowed) | extraction, OCR, embeddings, search, model unload, readiness probe |

## Reasoning call sites

Engine: **app** = the connected Claude app (`HostProvider` / `aim_review.host_model`), USD 0. **refused** = refused before
anything is sent. Reach: **live** = reachable from the running app; **offline** = a script only.

### General review (the one Review button)

| Step | Module | Engine now | Reach |
|---|---|---|---|
| identify, select, checklist, attack, judge, editor, quote support, same-issue groups, part reading | `aim_review` (`host_model`) | app; waits when away | live |
| book scope, MCP sizes | `aim_review.book_scope`, `aim_review.mcp_sizes` | app | live |
| page-picture stage (`aim_page_pictures`) | `aim_review.pictures` | app (MOVED NOW; was the paid API) | live, behind `AIM_PAGE_PICTURES_ENABLED` |
| Claude API model of the general review | `aim_review.engine.ClaudeModel` | refused (paid API); the plan refuses "APP_OFF" when the app lane is off | live only with the app lane off |
| Local only (`aim_review.local_model`) | `aim_review.local_model._post` | refused (reached only by the test suite) | not reachable in the running app |

### Old review method (way back `REVIEW_OLD_ENGINE_ENABLED`) and its steps

| Step | Module | Engine now | Reach |
|---|---|---|---|
| matcher pair choice, field naming | `comparison`, `match_claude`, `field_naming` | app | live |
| datasheet AI reader | `datasheet_ai` | app | live |
| page-picture reader (`b4-vision`) | `vision_reader`, `picture_stage`, `datasheets` | app (MOVED NOW; was the paid API) | live |
| CRS wording | `crs_wording` | app | live |
| AI engineering check | `ai_engineering_check` | app | live |
| AI engineering check, second opinion | `ai_engineering_check.run_datasheet_opinion` | app (MOVED NOW; was the paid API) | live |
| engineering review pass | `ai_review_pass` | app | live |
| clause review (local and Claude paths, batch) | `clause_review`, `clause_review_claude` | app | live |
| division scope | `division_text`, `ai_applicability` | app | live |
| applicability scope reasoning | `applicability` | app | live |
| AI tasks (requirements, value question, chunks) | `ai_task_runner`, `ai_requirements`, `ai_requirement_chunks` | app | live |
| cross-paper meaning | `cross_doc_meaning` | app | live (off by default) |
| finding re-check route | `claude_api.claude_recheck_findings` | app | live |
| old AI reviewer (agent loop, rule review, re-read, general parts) | `agent_claude`, `agent_review_run`, `agent_review_request`, `agent_review_reread`, `agent_general_parts` | refused: the plan says "the old AI reviewer runs only on the paid Claude API, which is not used" | live only in the old method |
| old AI reviewer on the local model | `agent_review_local`, `agent_local`, `agent_local_lead` | refused (reached only by the test suite) | not reachable in the running app |
| standards choice route, datasheet reading route | `claude_api` select-standards, read-datasheet | refused, 409 with the plain sentence | live (old screens) |

### Chat, Analysis Hub, technical queries

| Step | Module | Engine now | Reach |
|---|---|---|---|
| chat answers, intent step, agentic chat, contracts, project facts, comparison of papers | `chat_model`, `chat_continuation`, `chat_agentic`, `chat_contracts`, `chat_documents_compare` | app; Local refused | live |
| answer judge | `answerability` | app (chat lane) | live (off by default) |
| Analysis Hub summary of several documents | `analysis` | app; local writers refused | live |
| TQ / CFC drafts, agent, pictures, source fit | `technical_query_*`, `api/technical_queries` | app (`TECHNICAL_QUERY_MCP_ENABLED`); the API draft path is refused | live |
| TQ question proposing | `technical_query_questions` | app | live |
| drawing pictures backfill | `drawing_pictures` | app | live |
| chat through the Claude API (stream) | `chat_claude_first` | refused (paid API) | live only when Claude is chosen and the app lane is off |

### Standards intelligence (rule books)

| Step | Module | Engine now | Reach |
|---|---|---|---|
| rule clause equipment scope | `rule_equipment_scope.ask_local_model` | app (MOVED NOW; was local, then "stays unknown") | offline (`scripts/reextract_rule_equipment_scope.py`) |
| standards compiler, rule field naming, typed checks, material references | `standards_compiler`, `rule_field_naming`, `rule_typed_check`, `material_reference` (`claude_batch_run` -> `claude_batch_app`) | app (MOVED, #claude-app-standards): the batch-to-queue adapter, one app task per request, steps `standards-compile`, `rule-field-naming`, `rule-typed-check`, `material-reference`; waits while the app is away; resumes from the stored answers | offline / admin jobs |
| rule labels (pass a) | `rule_label_job`, `rule_label_lane` | app (MOVED): `rule_label_lane.app_call`, step `rule-labels`, only inside the standards lane | offline |
| label pass b, second-model rule approval and its judge | `rule_label_job`, `rule_second_approval` | app route BUILT (steps `rule-second-approval`, `rule-second-judge`) but REFUSED in code whenever a Claude model already answered (the app is always Claude; `rule_label_lane.app_refuses`), before anything is sent; the family is read from the ANSWERING model with the app tag taken off, and an app answer with no model name never settles anything. The rule stays unlabelled / not approved and the run says so (remaining row 6) | offline |
| online search for rule books not held | `standards_web_search` | refused (paid API) | live, off by default |
| standards converter | `standards_converter`, `scripts/convert_standards.py` | app (MOVED): step `standards-convert` (its local variant still refused by the local chokepoint) | offline |
| figure reading of rule books | `scripts/standards_figures.py` | app (MOVED): step `rule-figure-reading`, the page as a picture; rules to a file first, the judged sample before the library | offline |
| scope records, part scopes, reader score, rule box | `scripts/generate_scope_records.py`, `read_part_scopes.py`, `reader_score_standard.py`, `rule_box_tools` | `generate_scope_records`: app (`get_provider`); the others refused (paid API) | offline |
| numeric limit naming, rule roles | `scripts/name_numeric_limits.py`, `scripts/propose_rule_roles.py` | refused (local chokepoint) | offline |
| document categories | `scripts/categorize_documents.py` | refused (local) | offline |
| benches and trials | `scripts/datasheet_bench.py`, `trial_chat_once.py`, `e14_contract_review.py` | refused (paid API / local) | offline |

## Non-reasoning local calls (allowed)

| Call | Why it is not reasoning |
|---|---|
| text and OCR extraction, page text, tables | reads characters, decides nothing |
| search embeddings | vectors for search |
| `ai_task_runner._unload`, `model_memory.unload`, `aim_review.local_model._unload`, `scripts/reextract_rule_equipment_scope._unload_models` | unload a model: an empty prompt |
| `aim_review.local_model._probe` | readiness probe: a fixed tiny prompt, no document |
| model lists, `/api/show`, `/api/ps`, `/api/tags` | engine status |

## REMAINING: the refused steps after the standards change, the product goal each blocks

Product goals (CLAUDE.md): G1 review any contractor document and write a draft CRS; G2 TQ / CFC replies; G3 Claude-like chat;
G4 understand newly uploaded standards and use them in later reviews; G5 keep all 11 menus, easy to use; G6 one common review method.

DONE by the standards change (the batch-to-queue adapter, `claude_batch_app`; the label lane's app route, `rule_label_lane.app_call`):
rows 1 to 7 of the earlier table (standards compiler, rule field naming, typed checks, material references, rule labels pass a,
the standards converter, figure reading of rule books). NOT done: label pass b, the second-model approval and its judge need a
model of another family than Claude, so on the app they are refused before sending (remaining row 6). Each runs on the Claude app under its
own step name, through the same send gate asked before the request and again after any wait (the rule book declared with
`claude_approved.carrying` by the batch runner per job, or by `standards_lane.open_for`), USD 0, and says "waiting for the Claude app
(N of M)" while the app is away. Proof of G4 end to end on a practice copy: `backend/tests/test_goal4_new_standard_end_to_end.py`
(an invented standard PDF uploaded, compiled on the app into held rules, used by a later general review of an invented datasheet
THROUGH ITS PAGES, the point saying on the team sheet what it used: "rule read from the rule book's text; no compiled rule used; not
yet approved by an engineer", `rule_approval`). Goal 4 "a new standard used in later reviews": true, via its pages. "Compiled rules
used by reviews": NOT YET (the general review reads labelled rules or pages, never `compiled_rules`); the compiled rules are stored
held, not approved, and are never claimed on a review point. Real-gate tests: `backend/tests/test_claude_app_standards.py`.

| # | Refused step | Engine before | Reach | Product goal it blocks | What it needs |
|---|---|---|---|---|---|
| 1 | Scope records' part scopes, reader score, rule box (`read_part_scopes.py`, `reader_score_standard.py`, `rule_box_tools`) | paid API | offline | G4 (which part of a standard applies), G1 standard selection | one app request and parse test each (the provider `claude_only.app_provider`) |
| 2 | Online search for rule books not held (`standards_web_search`) | paid API web-search tool | live, off by default | G1 (a missing standard disclosed with its public scope) | an app route that keeps the "public name only" rule (the app has its own web search); left refused |
| 3 | Old AI reviewer and the old `claude_api` select-standards / read-datasheet routes | paid API | live, old method only | none: the general review (G1, G6) does this work on the app | RETIRED with the old method; left refused |
| 4 | Offline paid-only scripts and benches (`datasheet_bench.py`, `trial_chat_once.py`, `e14_contract_review.py`) | paid API | offline | none (measurement tools) | RETIRED; left refused |
| 5 | Offline local scripts (numeric limit naming, rule roles, document categories) | local model | offline | G4 (numeric limits and rule roles), G5 (document categories) | one app request and parse test each |
| 6 | A second model of another family for the label pass b and the rule approval step | paid API (a second Claude model) | offline | G4 (a rule "AI approved" by two different models) | the app answers with one model; a second family needs the owner's choice (the rule stays unlabelled meanwhile, never approved by one model) |
| 7 | Chat through the Claude API (`chat_claude_first`) | paid API | live only with the app lane off | none: chat runs on the app | left refused |

## Remaining, in more detail (refused in plain words, no Claude-app route yet) and why

1. **Old AI reviewer** (`agent_claude` loop with tools; the old method only). A multi-turn tool loop on the Claude API's message
   format; the general review replaced it and runs on the app. Refused in the plan before the start.
2. **`claude_api` select-standards and read-datasheet routes** (old screens). One-shot API routes; the general review chooses the
   rule books and reads the paper on the app. Refused, 409.
3. to 6. **Standards compiler, rule field naming, typed checks, material references, rule labels pass a, the standards
   converter, figure reading of rule books**: MOVED to the Claude app by the standards change (see REMAINING above). Label pass b,
   the second-model approval and its judge: refused on the app (remaining row 6).
7. **Online search for rule books not held** (`standards_web_search`). Uses the API's web-search tool, which the app lane does not
   offer as a tool; off by default.
8. **Chat through the Claude API** (`chat_claude_first`). Only reached when the app lane is off; chat on the app is the route.
9. **Offline local scripts** (numeric limit naming, rule roles, document categories, benches). Refused by the local chokepoint;
   each needs its own app request and parse test before it can run again.
