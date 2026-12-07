# System map: one module per job (#725 F8a, #736)

Every module in `backend/app` is listed here exactly once, with the one job it does.
`scripts/check_system_map.py` (CI) fails when a module is missing, a listed module does not exist,
or a job is done by more than one module without being listed under **Known duplicates**.
`scripts/check_unused_modules.py` (CI) fails when a module is not reached from the app.
Tools that only scripts and tests use live in `backend/tools/`, outside the app.

## Known duplicates (to merge in #725 F8c, #736)

These jobs are done by more than one module today. Each row is a debt, not a design: F8c keeps one.

| Job | Modules |
|---|---|
| Read a contractor datasheet into facts | `datasheets`, `datasheet_ai`, `claude_datasheet`, `vision_reader` |
| Choose the standards that apply to a submittal | `applicability`, `applicability_v2`, `applicability_reasoning`, `claude_selection`, `ai_applicability`, `clause_scope`, `division_claude`, `division_text`, `equipment_rule_books` |
| Answer a chat question from the documents | `answer`, `chat_claude_first` |

## Modules

| Module | Job |
|---|---|
| `agent_tools` | Agent reviewer tools: open page, search, get clause, compare number, record finding, ask engineer (#1690) |
| `agent_quote_refs` | Quote by reference: the model names page line ids and clause block ids, code writes the exact quote text (#1690) |
| `agent_bind` | GREEN and RED only for numbers decided by code: figures inside their quotes, topic overlap, clause quote rules; textual findings are YELLOW (#1690) |
| `agent_tool_schemas` | Model-facing JSON Schemas of the agent tools, tolerant argument coercion and refusal hints (#1690) |
| `agent_subject` | Subject check for compare_number: a figure is compared only with the same subject (#1690) |
| `absence` | ONE RULE FOR ABSENCE (#450, #451): not found is never a positive outcome |
| `access` | Request-scoped authorisation. Computed once, server-side, per request |
| `acronyms` | Acronym expansions harvested from the documents themselves |
| `admin` | Administration: users, disciplines and document grants |
| `admin_test_accounts` | Which accounts are test accounts (a reserved test e-mail domain or a name that is a test marker); moved out of `admin.py`. |
| `admin_explorer` | Read-only database explorer for the Administration page. Phase 8 |
| `ai_applicability` | Choose the standards that apply to a submittal |
| `clause_scope` | Choose the standards that apply to a submittal |
| `division_claude` | Choose the standards that apply to a submittal |
| `division_text` | Choose the standards that apply to a submittal |
| `power_units` | Power in watts (W, kW, MW, exact SI prefixes) for a power code computes in the value relations; `claims` still leaves power unconverted for every comparison |
| `same_value` | When two readings of a field are one value: the same number and unit with a plain note; a note that changes the meaning stays a second value |
| `label_match` | A split abbreviation ("tube o d") is joined before the roles table is read; a reading with no unit beside the same number with one is one value (switch `datasheet_label_join_enabled`) |
| `scope_type_words` | Does a part's construction already stand in the sheet's own equipment type or title (draft rule, off until the owner says yes) |
| `ai_engineering_check` | AI engineering check (kind C): observations a reviewer would raise, as DRAFTS |
| `ai_senior_review` | Step 3 of "the best CRS" (Part of #805), off by default: the AI senior review entry point (A's checks plus B's AI rows that A lacks); this part is the switch only |
| `figure_compare` | One document figure against one clause figure by code (comparison module's own readers; negations, decimal commas, ranges, placeholders, gauge/absolute refused or decided as stated) |
| `ai_review_pass` | The AI engineering review pass runner (off by default): one model call proposes, code verifies and stores; changes no row |
| `agent_loop` | The agent proof test loop (off by default, `AGENT_REVIEW_ENABLED`): a provider picks one tool per step, code runs it; ends in a finding checked for the honesty rules |
| `agent_trace` | Local-only trace, live log, LIVE.md and resume state for the agent proof test; never inside the repository |
| `agent_run` | The agent proof test runner (off by default, `AGENT_REVIEW_ENABLED`): runs a skill's items on a read-only COPY of the database, applies the second opinion, writes local RESULTS, examples and a workbook the answer-key scorer can read |
| `agent_review_gate` | The AI reviewer's ONE switch (`enabled`, `settings.agent_review_enabled`, default off), the kinds it accepts (`AGENT_REVIEW_KINDS`, datasheets only, owner 11 Nov 2026) and whether the Claude lane is open; off means no table, 404 on every route, no job claimed, no call |
| `agent_review_schema` | The AI reviewer's tables (run, rule, line, missing book), made only when the switch is on, never an ALTER; the line table itself refuses an unproven Pass or Fail |
| `agent_review_kind` | The paper's kind decided FIRST by code (unknown stays unknown, a guess is called a guess) and its equipment type by the app's own reader |
| `agent_review_request` | The AI reviewer's request side: prompts, page batches, the held texts, the answers, the step cap's admission and the silent-paper rule |
| `agent_review_decide` | The AI reviewer's per-item decision (mixin of the runner): evidence, gate, holds, absence proof, the context check; every guard only lowers confidence |
| `agent_review_run` | The AI reviewer's runner: one Claude call per page batch through the app's lane and caps, one exit that caps every line by its rule's CURRENT tier, split batches, resume without paying twice, a partial run on a stop |
| `agent_review_job_facts` | Small pure helpers of the AI reviewer job (the run's stop sentence, the equipment facts of the rule block), moved unchanged out of `agent_review_jobs` for file size |
| `startup_repairs` | Guarded repair of retained indexes (run by the ingestion worker); the legacy-history repair is a maintenance step started by hand after a verified backup, not run at start-up |
| `review_engine_ran` | What a review run really did, saved at its end (Claude steps from the ledger, the saved fact, the web-check note), moved unchanged out of `review_engine` for file size |
| `agent_review_excerpt` | Pure functions that fit an item's question to the local window: the label excerpt of a page (the label line, the lines around it, the notes block), coverage windows that between them hold every line of every page, the one clause around a requirement |
| `agent_review_local_run` | The runner's local first-reader step: one item a request, the windows of the excerpt module asked in turn, decided at the first that holds an answer; "not found" only when every window was asked |
| `agent_review_local` | The AI reviewer on the LOCAL model (behind `AGENT_REVIEW_LOCAL_ENGINE_ENABLED`, default off): the one seam where the runner's request goes to `model_transport` instead of `agent_claude._call`; reader A reads all items, the model is unloaded, reader B (another family) reads the candidate lines; USD 0, no spend row, a request that does not fit the window is not sent and is said |
| `agent_review_two_reader_run` | The AI reviewer's optional second-reader step (behind `AGENT_REVIEW_TWO_READER_VERDICT_ENABLED`, default off): candidate lines are put to a second model of another family in batches of at most 8, the request built from items, pages and held rule text only; a cap refusal or failure switches the step off for the rest of the run and leaves the lines as they were |
| `agent_review_two_reader_absence` | The absence word of the class ("AI verdict: not stated", own switch `AGENT_REVIEW_TWO_READER_ABSENCE_ENABLED`, default off): for a paper of at most 8 pages given whole to both readers, a plain binding rule or checklist item whose field the code itself searched (`prove_field` proven; a rule the code cannot search is not asked), a second model of another family reads every page whole, without the first answer, and finds no value; never a Fail, never in the contractor copy |
| `agent_review_two_reader_other` | The class "Not checked on this paper" (word "Needs a drawing or a calculation", own switch `AGENT_REVIEW_TWO_READER_OTHER_PAPER_ENABLED`, default off): a line whose first-reader closed reason code is `needs_drawing_or_calc` and which a second reader of another family, asked independently, also finds cannot be checked on this paper, both clause quotes verified, moves from the Queries to the parked sheet; never a decision, never in the contractor copy |
| `agent_review_jobs` | The AI reviewer as a job of the review worker (stage `agent_review`): enqueue, claim, preflight, run, resume after a restart, lines and rules into the tables, CRS xlsx and trace into the run's folder |
| `agent_review_page_record` | The page reading kept on an AI run's row and the requeue of a job switched off, moved unchanged out of `agent_review_jobs` |
| `agent_review_rule_rows` | The AI reviewer's stored rule rows (asked or left out, with words and tiers), moved unchanged out of `agent_review_jobs` |
| `aim_review.formulas` | The formula check library (reference/formula_checks.json): a limit a HELD standard states in numbers (design pressure covers operating pressure, design temperature covers operating temperature, relief set pressure against the MAWP, hydrostatic test against the MAWP) is checked, by code with the app's unit code, against two values read from the paper's own rows; fires only when both are verified quotes (not left open, each label once on the page, comparable units) and the clause's own sentence is on a page of a rule book the review carried; the line goes through the ordinary Met / Not met path ("Not met, proven by code"), never a new label (order 14, planner 25 Nov) |
| `aim_review.not_compared` | Why code did not compare a point (A10, 7 Dec 2026): one fixed reason per point code did not decide, in six groups, written as one code-note part `not compared by code (<group>): <reason>` and read back by `of_note`; counts only for the run (AIM_NUMERIC_CHECKS_ENABLED) |
| `aim_review.relations` | Calculations by code between values one paper states (A4, 7 Dec 2026; reference/value_relations.json): pressure from head and density, pressure rise, hydraulic and shaft power, velocity from flow, test/design ratio, every value of one calculation from ONE page; computed value, inputs with pages, stated value and difference, never a Pass or Fail without a held tolerance; one key per calculation on every point resting on it (A1) |
| `aim_review.quote_checks` | A code label on a quote (A5, 7 Dec 2026): "evidence contradicts the request, to be checked" (a point says its field is blank and its own verified quote gives the value); a label only, never a hold |
| `kind_list` | THE ONE LIST of document kinds (reference/kind_list.json), each kind in one review family (written document, study or calculation, drawing or diagram, list register or schedule, certificate or record, datasheet) with its label, noun and flags; the upload sorter, the engine table, the paper-kind reading, the title-block reader, the kind sentences and the picker read it and are checked against it; a family never makes a kind reviewable or scored (order 14, planner 25 Nov) |
| `document_groups` | The document groups (reference/document_groups.json, DATA): each kind of document in one family of the kind list; a paper keeps its listed kind, else is placed by its group's words or the nearest family (never refused), logged "new kind seen" and labelled "not yet scored for this kind"; a paper the method calls `other` is reviewed with its family's route kind (switch KIND_FAMILY_ROUTE_ENABLED, off by default) (order 14, L3) |
| `kind_words` | The paper's NAME in every review and CRS sentence (its decided kind: contract, procedure, transmittal, datasheet, "document" when unknown) and the one plain sentence that says what a review did NOT check and why; the CRS meta of a paper that is not a datasheet (quality export, the not-checked line, the count of findings held for an engineer with its boundary) |
| `kind_review_table` | What the AI reviewer does with each kind of paper, from ONE data file (`reference/kind_review_table.json`): which review runs, the label kinds whose rules are asked, the checklist slot (an empty slot says so), the equipment rule, the deterministic page split of a long paper and the CRS discipline words; the gate, the item builder and the general review read it and nothing else |
| `transmittal_check` | The completeness check of a transmittal, code only (no model, no network): documents listed on the sheet against documents the reader may read, revision stated against revision held (Pass, Fail by code; Query when it cannot be told); a CRS-style list through the one layout |
| `agent_general_review` | The GENERAL review mode of the AI reviewer (procedures and contracts, no rule book; #781): the mode decision (kind first, held books recorded), the ONE exit of its lines (four classes only, never Pass / Fail / AI thinks, never a rule item), the checklist of the kind, the project-paper checks, figures compared by code |
| `agent_general_prompts` | The prompts of the general review: text only, no logic, no document text, every one forbids a verdict |
| `agent_general_parts` | The general review run: parts 1 and 2 (rule books not held, the checklist), the one stored-reply call, and the exit of each line; calls only through the review runner |
| `agent_general_findings` | Parts 3 to 5 of the general review (paper against itself, against project papers, AI engineering comments) and the second model: quotes verified by code, a second model of another family keeps or drops |
| `agent_general_job` | The general review as a step of the AI reviewer's job: plan, declare the approved documents, run, store the lines as a set, write the files; refuses before any call when a project paper is not allowed |
| `agent_general_crs` | The files of a general review: the internal workbook in the one layout (nine company columns and Status, Not reviewed sheet, Evidence, Notes) and the contractor and comment-only copies (the datasheet review's header block, nine columns, no rows) |
| `agent_review_coverage` | Reads the rule-book coverage file under the data directory for the Rules used page; absent file or book: nothing, never a zero |
| `agent_review_book_table` | Reads which held rule books were candidates for an AI review and which were only considered, with asked and left-out counts per book, for the Rules used page; fixed words only, a book the viewer may not read is counted, never named |
| `api.agent_review` | Routes of the AI reviewer: start (a datasheet, or a procedure or contract for the general review; project papers named by the caller), status, summary, lines, trace, CRS copies, Rules used; 404 feature_off while the switch is off; scoped like the other review routes; a GET never writes |
| `agent_review_verdict` | The AI reviewer's gate (core): when a line may be called Pass or Fail, the holds F1 and F3, the cap of an unapproved rule, the tier of an item |
| `agent_review_pass_guards` | Two guards on a textual Pass (a rule without numbers): the verified paper quote must stand on, or next to, a page line that carries the words of the rule's own field, and a conditional rule needs a verified quote for its condition; a guard can only take a Pass away (the line becomes "AI thinks: met"), never touches a Fail or a number rule |
| `agent_review_context` | The AI reviewer's context check F4 (core): a Fail is proven only after one call with the rule-book page; it can only hold |
| `agent_review_rules` | The AI reviewer's rule choice (core): a rule is asked only when its label kind is the paper's and its tier is usable; every other rule counted with one reason |
| `agent_review_rule_choice` | Rule choice v2 of the AI reviewer (off by default): the partial-standard gate, rank and budget per review, the plain marker of a rule not yet approved, one grouped point per rule book |
| `agent_review_items` | The AI reviewer's item list (core): the right rules and approved checklist items for one paper, page hints, batches |
| `agent_review_pages` | Page pictures for the AI reviewer (core): rendering and the image block; not wired into the first job (text pages only) |
| `agent_review_text` | What the library holds for a paper to read: no text / not indexed (the AI review stops before any rule is chosen or any call is made, with one plain sentence) or partly readable (reviewed, pages with no text listed) |
| `agent_review_absence` | The AI reviewer's absence proof (core): an absence Fail only when code proves it; off by default in the job |
| `agent_review_reread` | The AI reviewer's page re-read (core): which lines are silent, the pages a second model reads (at most 3), the quote check, the line decided again by the same gate; off by default |
| `agent_review_reuse` | The AI reviewer's stored first-reader answers (behind `AGENT_REVIEW_REUSE_ANSWERS_ENABLED`, default off): a reader's raw complete answer is kept in the app database table `agent_review_answer` (local only) and used again, with no call and USD 0, when the whole request (pages, rule texts, items, model, token limit, prompt version) is byte-identical; the quote check, guards and second readers run again; a run can ask for fresh answers |
| `agent_review_steady` | The AI reviewer's steadiness number: lines whose class (before the optional steps) changed since the previous finished run of the same paper, and how many are decisions; read from the stored lines, no call |
| `agent_review_ai_answer` | The AI reviewer's own answer on a line code did not prove (owner, LP0): the label "Pass / Fail (AI, rule not approved, engineer to confirm)" and "Does not apply (AI, engineer to confirm)", and its line with standard, clause, page and quote; words only, never a decision |
| `agent_review_not_applicable` | Whether an AI reader's "does not apply" carries its proof (the rule's condition and the paper's fact, each found by code); without it the line is the engineer's question |
| `firm_clause` | LP1 (order 14 live proof): a firm "not met" that shows no clause (moved off as not checked or not confirmed, a book not held, or none named) is read as the engineer's question with its reason, at the one reading of stored lines (`crs_ai_words.read_now`) and in `agent_review_wording.classify` |
| `agent_review_wording` | The AI reviewer's words (core): Pass/Fail only when proven, else AI thinks met / not met; the one exit cap by current tier; counts per class |
| `agent_review_two_reader` | The class "AI verdict, two readers agree" (pure): which lines may be asked, the stored second answer, the one rule for "same evidence", and the check that both readers' quotes are verified and no guard objects; never a Pass or a Fail, internal copy only |
| `agent_review_pair` | The AI reviewer line's class and word in the contract's words, asked of the one table (`LINE_TABLE`); a refused pair is never stored |
| `agent_review_open_points` | How many lines of a run's AI review are open (not Pass, not "Not applicable"); the sign route refuses while any are open unless the engineer said they were read; none when the run has no AI review |
| `agent_review_crs` | The AI reviewer's CRS writers (core): internal and contractor xlsx in the app's one CRS layout (order 13: `sheet_of` still decides where a line goes); refuse an unproven Pass or Fail; contractor copy holds the proven Fail only |
| `crs_ai_workbook` | Order 13: what the cells of the AI reviewer's CRS say - item rows with Status, the sheet of lines that are not item rows, Evidence, Notes; three-part comments built from the stored line, no new AI call |
| `crs_copy_words` | V2: the copy words of every CRS route in one place (internal or company; contractor or issue); spelling only, no cell changes |
| `crs_ai_words` | Order 13: the fixed sentences and the ONE table of plain phrases of the AI reviewer's CRS, the banned code words, the Status words and the stated Priority rule |
| `crs_ai_actions` | What the AI reviewer's CRS comment asks of the contractor on a Query (confirm or justify / provide, it is deferred / state / the engineer checks: from what the line holds, by code) and the AI's own reasoning line, labelled as its view |
| `crs_ai_header` | Order 13: the CRS header block's facts (project, document number, title, revision, date, discipline) read from `document_classification`; blank when not held |
| `crs_one` | K4: the ONE CRS file per paper, drawn from the review page's own list of points (`review_points_service.export_listing`): the team workbook (every point the page counts, removed ones on their own sheet, the sheets for not applicable, rule books not held, what was not checked, how it was reviewed, a count line that must equal the page) and the contractor workbook (code-proven Fails the engineer kept, and points whose words are the engineer's own, edited or written by him; a kept point with no such words is withheld and counted; a plain sentence with counts when there is no row); the issued copy is the same builder, archived through `crs_issue.archive` |
| `crs_completeness` | Completeness is a hard rule (owner, 15 Nov 2026): the one comparison of the points on the page, the lines in the database and the rows of each CRS file as built (team N = N; contractor M in the file + K not issued = N, K split by reason); the statement on each file's first sheet; the cut-mark check; refuses a download (409) that differs and says what is missing; stores its result with the run |
| `crs_editions` | Order 14 lane G: the edition check shown in the one CRS team file, behind STANDARD_EDITIONS_ENABLED (off: byte-same): `standard_editions.book_verdict` for every held book the points cite, a sheet "Editions" (one row per cited held book) and the status in brackets after each book reference in a cell; an engineer note, never a Pass or a Fail; the contractor file never shows it |
| `crs_comments` | P2: ONE COMMENT PER FIELD. The one pure grouping function (field + tag set; else rule book + clause; else the point alone) used by the CRS file and the page's listing; strongest status wins, a Met-and-Not-met contradiction is a Query that says so, every clause and page listed, nothing dropped (every point stays on the sheet Evidence) |
| `agent_run_crs` | Scorer bridge workbook and local result files (RESULTS, examples) of the agent proof test runner; local files only |
| `agent_run_second` | The local second opinion's wrapper (heavy lock, unload), the model-family check that fails closed, and the fatal-stop words of the agent proof test runner; never reaches Claude |
| `agent_run_stats` | Honest counts (provider errors, failed tool calls, step-limit items), the 'run unreliable' words and the failure breaker of the agent proof test runner |
| `agent_run_sweep` | Repeat runner for sweep items of the agent proof test: one skill item run again and again, each run told the quotes already recorded, until nothing new; every finding keeps the normal quote verification and is YELLOW |
| `rule_finish` | The rule finishing line (steps a to g): limit and unit inside the quote, evidence source, fragments, testable conditions, quote found; may_decide and finish_status; proposals applied to a work copy only |
| `rule_finish_store` | The finishing line's store (copy only): the `rule_finish_step` table, reading rules from a rulebook copy, applying a proposal |
| `rule_finish_figures` | The numbers of a quote for step a, fail closed: figures before a unit of the unit table, and every number token (any script, words, fractions) after the repo's reference stripping; no English decides anything |
| `rule_finish_guard` | Where the finishing line may write: only a marked work copy, never the source, pages, app or live database |
| `rule_finish_record` | Recording the finishing line's steps bound to the rule version, quote and content: code steps recomputed from the work copy, inputs and sample sheets issued by code, the engineer check and owner sample from files that answer an issued input, stale checks never counting |
| `rule_finish_repair` | Applying an engineer's repair of a rule to a work copy, each part verified by code against the quote and the standard's page text |
| `rule_coverage` | Which numeric obligation sentences of a standard no compiled rule covers (counts per standard, local files only) |
| `rule_label_schema` | Owner decision 1 (11 Nov 2026): the tables `rule_label` and `rule_label_event` (an AI-approved tier beside the rule book's owner and engineer tiers, which stay untouched), their guards, made only when `agent_review_enabled` is on |
| `rule_labels` | Owner decision 1: a rule's paper kind, field and state, and `decide`, the one code decision (two different models, one prompt version, numbers and quote checked by code, no AI word); the read side that says whether the reviewer may use a rule (owner, engineer, AI approved, or one reason it may not) |
| `rule_label_job` | Owner decision 1: the label job, pass a and pass b with two different Claude models on a database COPY only, money through the app's lane and an injected order ledger, the label file export (no quote text); started by `scripts/run_rule_labels.py` |
| `rule_second_approval` | Planner, 25 Nov 2026: the second-model approval pass over `needs_human` rules (a third model family, code decides by `rule_labels.decide`), the blind sample judge, the measured gate the review's rule pool reads (`library.rule_pool`); a database COPY only, started by `scripts/run_rule_second.py` |
| `rule_second_import` | Planner, 25 Nov 2026: the second-model approval file into the server's database (built like `rule_label_import`): append-only, idempotent, each approval checked against the live book, counts by family, a dry run, refused while a review is queued or running; route `api/rule_second` (admin) |
| `standards_lane` | CLAUDE.md rule 1, the standards converter lane at the Claude gate: rule-book text of a held company standard (the converter's role check) of the SAES, ISO, API, ASME or NACE family passes the owner's per-file list by this named lane, never by the chat's per-request consent; blocks still win, the caps stay |
| `rule_label_prompt` | Owner decision 1: the label job's prompt (rule-book text only, the paper kinds, the app's fixed field list) and the reading of a model's answers, each tied to its own rule by an echo of the quote's first words |
| `rule_label_lane` | Owner decision 1: the label job's one call through the app's Claude lane, reserved and settled on an injected order ledger (a hard stop before anything is sent) |
| `rule_label_convert` | Converts the lab labeller's table into a product label file: every row decided again by `rule_labels.decide` from the lab's stored answers, the quote found again by the app's own check, the lab's prompt version accepted only here and marked `origin: lab-order12`; nothing promoted |
| `ocr_box_convert` | Order 12, N7: writes the lab's OCR boxes of rule-book pages (scores and box words, the document's sha256, the recogniser's engine, model and dpi) to a local box file; started by `scripts/run_rule_labels.py convert-boxes`, never by the server |
| `rule_label_quantity` | Owner decision 1: whether a rule's quote states a quantity (a number that is not a clause number, a name part or a reference), the strict rule that stops two empty readings approving a numeric rule |
| `rule_label_ocr` | Owner decision 1: the confidence of a rule's quote at quote level (the minimum score of the stored OCR boxes its words touch, exact inside the quote), read only; without stored boxes the strict page rule stays |
| `rule_label_import` | Owner decision 1: the server's import of a label file, every row re-checked by code against the stored rule, quote and page; counts only |
| `rule_equipment` | Order 16.2: the equipment label of a rule (family, type, part or general; two different models agreed) in its own table `rule_equipment_label`, append-only, made only when `agent_review_enabled` is on; the closed taxonomy and the app-name mapping as data files; the lab table converted to a label file and its import, every row checked again by code |
| `ocr_box_import` | Order 12, N7: stores the OCR boxes of a rule book's recognised pages in `ocr_box` / `ocr_box_page` (append-only), only for the same document sha256, an existing recognised page, scores in 0..1 and boxes that agree with the stored page text; the quote-level OCR check (`rule_label_ocr`) then judges a label's quote by its own boxes, the 0.70 line unchanged |
| `agent_review_equipment` | The AI reviewer's equipment filter: the paper's equipment (read by the app, mapped by data onto the closed taxonomy) against each rule's equipment label; it only ever removes rules and checklist items, each with its own true reason; a missing label means equipment not known (asked) |
| `agent_review_standards` | The held standards' text for the AI reviewer's items: clause bodies, table captions and placed clause headings read from the stored pages; read only |
| `agent_edition` | Which document is a standard at the contract's edition, with the printed page and line as evidence, or 'edition not confirmed'; shared by the agent tools and runner |
| `agent_claude` | Claude provider for the agent proof test (off by default): every call through `reader_transport` and `claude_spend.metered`, cached system and first block, a second opinion from a different model, a cost projector; errors are codes only |
| `agent_local` | Local second opinion for the agent proof test (off by default): the local Qwen 35B through `model_transport`, heavy lock and unload around a batch, errors are codes only |
| `agent_local_lead` | Local lead provider for the agent proof test (off by default): the loop on a local Ollama model through `model_transport` only, one tool call per turn, one JSON finding, think off, usd always 0, per-call speed numbers, heavy lock and unload in finally |
| `ai_review_proposals` | The review pass's proposal schema and code verifier: refuses any unverified value, page or clause; a Pass is never created |
| `project_specification` | Which specification a person (the owner) marked for a submittal; pinned to the run and reported in every review, or "none held" |
| `crs_ai_review_view` | What the INTERNAL CRS shows of the accepted AI review proposals: removed rows (restorable), added rows, rewordings, the understanding note, the AI review sheet |
| `ai_check_drafts` | The AI checks' drafts keep no status, are counted as "AI observations (draft, no verdict)", and an exact repeat is marked |
| `ai.json_reply` | ONE way to take a model's JSON answer out of a code fence (#455); the first module of the `ai/` folder (target structure) |
| `ai.output_limits` | ONE output cap per model-call route, and the named reply states `complete` / `truncated` / `unknown` (#456): a length-cut reply is never parsed as a whole answer |
| `ai_requirement_chunks` | #645 slice 3: the local model reads a held standard's chunks (tables too) and proposes single limits; code verifies quote, value, unit, comparator and condition; kept as DRAFTS (statement row + `clause_check_drafts`); off by default (`ai_requirement_extraction_enabled`) |
| `ai_requirement_tables` | #645 slice 2: a table row with no comparator in its words; the direction is read by code from the column header (or caption), the unit from the cell or header; the quote carries header + row, each taken from the chunk; same switch as `ai_requirement_chunks` |
| `ai_requirements` | AI clause to check (#645): proposes a check per undecided clause sentence, code verifies every part, kept as a DRAFT the engineer accepts (a versioned, confirmed limit) or rejects |
| `ai_numbers` | #845: a finished run's AI numbers (reader, matcher, AI check, wording) with their denominators, from stored data |
| `evidence_boxes` | #785: where each side of a finding sits and the box to draw on it (checklist clause page, value position, label) |
| `scan_quality` | #505: how well a scanned page was read (the recogniser's own confidence grouped clear / mixed / poor, or a named state), shown beside the citation on `/evidence` |
| `ai_task_runner` | The AI task runner (#644): small strict model tasks, run from a queue |
| `review_audit_rows` | #1525: reconciles, per CRS copy, the rows composed for a run with the rows the file prints and what was removed, for the audit report |
| `review_audit_detail` | #1525: the audit report's gates, rule-row limits and approval, standards' split and editions, clause review figures and CRS copy paths |
| `run_measures` | #1525: the headline counts of one review run, in one home: the CRS bench and the audit report both read it |
| `ai_call_ledger` | #1525: counts, per step and model, the AI answers a review job asked for fresh and the stored answers it reused, for the audit report; open only with REVIEW_AUDIT_REPORT_ENABLED on |
| `analysis` | The three engines joined to retrieval, the model and the access scope |
| `answer` | Answer a chat question from the documents |
| `answer_field_label` | Chat's answer gate, field questions: a passage holding the question's field label word for word passes the semantic half, and the passage that states the field's value is quoted instead of a note about it (measured on 20 datasheet field questions, lead-4, 26 Nov 2026) |
| `answer_model_choice` | The local answer model in use, ONE rule for every local call (general review default, Chat, technical-query drafts, Explain): ANSWER_MODEL unless proven unusable here (too large, a cloud name, not a model file), then the code's default with the reason (26 Nov 2026) |
| `answer_model_notice` | Order 238.2: the dashboard warning when the default 35B answer model is not installed, naming the earlier model |
| `answerability` | B8: the answer-level safety gate - does the evidence ANSWER the question? |
| `api.documents` | Routes: upload, list, read and delete documents, the ingest steps and the bulk role change (moved out of main.py, order 73) |
| `api.correspondence` | Admin routes: counts of recognised correspondence by kind, reply state and work-queue action (no text, no titles), and the numbers held out of search |
| `api.drawing_tags` | Routes: where a tag stands on the drawings the caller may read (document, page, rectangle, how read), and every tag read on one drawing (2 Dec 2026) |
| `api.register` | Routes: the document register (its buttons and one page of rows), one document's register record with its field history, and an engineer's correction of one field (library editor permission; audited by field name only) (2 Dec 2026) |
| `api.drawing_pictures` | Routes: an administrator's "read drawing pages now" for one document, and the progress of reading drawing pages as pictures (counts only) |
| `api.document_classification` | Routes: what a document is - classification, kind, the playbook review |
| `api.document_files` | Routes: a document's pages, page images, original file, workbook, chunks, excluded text and page ledger |
| `api.document_reading` | Route: how a document was read, page by page (the text as read with its method, tables found, each picture, equation and note with its reading); read-only, scoped like every document read |
| `api.technical_queries` | Routes: technical queries from contractor emails - the queue and filters, original email, attachments, evidence, the confirmed question, drafts, review decisions, the Word response, one explicit send, resolution, routing rules and reviewer grants; Gmail connection routes; mailbox webhooks stay disabled (503) |
| `technical_queries` | The technical-query records (queries, messages, attachments, evidence, drafts, decisions, sends, routing rules, events): import and follow-up linking, evidence with exact-quote and supersession checks, the reviewer capability and its gates, stale attachment evidence review |
| `technical_query_docx` | The Word response for a technical query: the email's question, attachment text and confirmed question apart, the answer, cited passages and verified evidence only, with document names rather than ids |
| `attachment_safety` | A static check of a contractor PDF for active content (scripts, launch actions, embedded files); not an antivirus scan, and labelled so |
| `technical_query_questions` | The questions a query's attachment asks, proposed one by one with their page by the LOCAL model for an engineer to tick; a question whose words are not on the page is dropped; no page is copied in bulk |
| `technical_query_match` | What an evidence passage of a technical query shows beside it, decided by code: its clause locator (the nearest heading above it, never a guess) and how many of the question's key terms it holds (information only: no "not covered" verdict is drawn from it); passages are ranked by the reranker's own score |
| `technical_query_contracts` | The evidence search of a technical query: every contract document the caller may read is searched in ONE search together (dense + keyword pool, one rerank; grouped per document, at most 3 a document by the search's own document cap; way back TQ_CONTRACTS_ONE_SEARCH_ENABLED=false: each contract on its own, dense + rerank, the cut to 8 passages AFTER the reranker), the best passages of each kept, and "Searched N of N contracts, hits in M" stored and shown; since 26 Nov 2026 (owner) also the held standards the caller may read (company and public rule books), searched together, and each evidence row names its source (contract document, company standard or standard, by number) |
| `technical_query_agent` | Before a Claude-app reply to a technical query, the connected app investigates in a bounded loop (search again, whole clauses with neighbours, documents by number, earlier approved replies, a challenge of its own points); every source kept as a proposed source of the query, every request declared and recorded first (2 Dec 2026) |
| `agentic_rag` | The shared agentic retrieval loop (2 Dec 2026), used by the technical-query investigation and by agentic chat: rounds of requests to the connected Claude app only, each answered on this computer within the person's access (search, whole clauses with neighbours, documents by number, whole pages), sources numbered S (citable) or C (context) and sent once per request, a challenge of its own points, bounded by rounds, time, a reading limit, two idle rounds and Stop; an id outside the person's access is answered "not found" and counted, never named |
| `technical_query_auto` | A technical query opens READY with no click in the middle (owner, 26 Nov 2026 21:29 and 21:36): the wording the system works from (confirmed, else the engineer's own, else the proposal), the LOCAL draft written right after the evidence job (kept passages first, else those found for this wording, each draft marked honestly), the refresh when the wording changes, approval confirming the wording it answers, the queries not ready queued at start; never Claude |
| `technical_query_cited` | What a technical query's FORM cites, looked up first (owner's fault 4; builders A and C): citations only from the form's reference lines (its references block and numbered REF entries); a cited part is the readable contract whose page-1 heading says so (the main of several), its clause found by its heading and listed first verbatim (a clause of a named part never looked up in another part); a clause with no part looked up in every readable part (best fits listed, the rest counted); what was looked up and found is said in the coverage; local only |
| `gmail_import_jobs` | The mailbox import as a BACKGROUND job (never inside a web request): activation saves the label and sets the mailbox active first; the label's existing mail is then imported one message at a time, each in its own transaction, with "imported N of M", the failed messages named by subject, and "last checked at"; "Check now" queues one poll; the poller leaves a mailbox alone while its job runs; a job left running by a stopped server goes back to the queue |
| `technical_query_subject` | Who a technical query is, read from the SUBJECT of its email by code: the TQ (technical query) or CFC (conflict finding clarification) reference, its running number (the query's identity: a forward or reply with the same number joins the same query), the discipline code and the short title; a subject with no number is kept and flagged "needs a person" |
| `technical_query_items` | A contractor's request of many numbered items, searched ONE ITEM AT A TIME (lead-4's blind test of the owner's approved answers, 27 Nov 2026): the items with their wrapped lines, the whole request searched once (citations, coverage), then each item's own best passages tagged with its number and listed first; local search only |
| `technical_query_jobs` | Preparing a technical query's evidence as a background job with progress (one at a time, waits while a review runs, interrupted ones marked at start), then the local draft (technical_query_auto); the request only queues it |
| `technical_query_claude` | The consent record of a technical query's Claude draft: the contract documents the engineer chose for that one query (query id, document ids, who, when; ids only), stored before anything is sent; its own lane, never chat's |
| `technical_query_refs` | Another query a contractor's request NAMES (a TQ / CFC number), found by code and looked up among the held queries with the caller's own visibility: listed with its status on the page (ready.cross_refs) and as a draft line "see it before replying"; a held one the caller may not see is said to be held, never named or linked; read only |
| `technical_query_position` | COMPANY's usual position on cost and schedule: one set sentence (an invented wording) OFFERED to the engineer beside the draft (ready.position), never put in by code or by the model; a money / time word check gives only a quiet hint above the action; local text only |
| `technical_query_reply_checks` | Checks on a query's draft reply before it is kept (owner's Queries page, 27 Nov 2026): first-person advice and an unsourced cost / schedule position go beside the reply for the engineer, never in it; a draft that still speaks as "I", names a source it was not given, stops mid-sentence or answers with a bare Yes / No is written again once, then stopped with a plain note; a COMPANY position, and an engineering conclusion whose point cites no source, are marked; local text only |
| `technical_query_source_fit` | Whether a query reply's cited source says what its sentence claims: below a word-overlap floor the local AI must copy the supporting words, checked by code; a source it cannot show is MARKED for the engineer (never stopped or changed); a judge that did not answer is said; the AI on this computer only, never Claude; reads only what the draft was given |
| `technical_query_unfinished` | A query reply written before its search had finished says so at its top, stored with the reply (owner, 2 Dec 2026): the evidence job queued, running (how far, from its own progress) or failed, or the Claude app's look-through stopped early (why, in plain words); read back above the reply on the page and in the team file; code words only, nothing sent |
| `technical_query_replies` | The company's own replies in a technical-query thread: kept with the query they answer (full TQ / CFC number in the same mailbox, else the Gmail thread), marked sent by us; never a new query, never counted as one; with no query of it held yet nothing is stored and the import counts it apart |
| `technical_query_mail` | One rule for a query mail: the message itself apart from its signature, legal notices and quoted earlier mail; the page folds the rest behind "show" and the question finder reads only the message itself; the stored text is unchanged |
| `technical_query_routing` | A technical query's contractor and department read by code from its document number through admin maps set once (contractor code -> contractor, discipline code -> department), the sender's domain or address rule as fallback; only blank fields are filled, now and for queries already held |
| `technical_query_status` | Technical queries by counts only, per mailbox id (messages, ours apart; queries TQ / CFC / needs a person; attachments read and not read by kind, signature pictures apart; evidence prepared): no subject, name, address, file name or body text |
| `verified_passages` | A technical query's draft from the passages its engineer verified: the answer lane gets exactly those passages (no search), its word-fit gate only flags a weak fit (never refuses before the model), and passages that do not hold the answer give a "Not found in the chosen papers" draft naming what was searched |
| `gmail_auth` | Gmail OAuth start and completion and short-lived access tokens; fixed Google hosts, no redirects, no ambient proxy |
| `gmail_client` | The minimal Gmail API client: list, fetch, history, send; injectable so tests use a fake, never logs tokens or message bodies |
| `gmail_credentials` | Gmail refresh tokens in the Mac Keychain, never in the application database |
| `gmail_sync` | Background polling of connected Gmail technical-query mailboxes |
| `gmail_worker` | Retry-safe Gmail work: label activation, history processing, idempotent import, and the approved send with one reservation per query and manual reconciliation of an uncertain result |
| `api.deliverables` | Routes: the deliverables register, expected deliverables, history, stakeholders, workspace and alerts; management reminders, summary and schedule, escalation rules and the report (moved out of main.py, order 79a) |
| `api.standards` | Routes: the standards library - list, inventory, missing and cited standards, provenance, OKF concepts, clauses, requirements and their extraction, tables, conflicts, the verification queue, clause checks, revisions and supersede (moved out of main.py, order 79a) |
| `api.admin` | Routes: users, disciplines, grants, the model unload, the read-only database explorer and the document-kind routing run (moved out of main.py, order 79a) |
| `api.crs_archive` | Routes: a run's CRS record - who decided what, when and why (order 95 piece 6a), and the issued contractor copies (moved out of main.py) |
| `api.run_summary` | Routes: GET /api/reviews/runs/{id}/summary - the CRS-first screen's tiers, counts and "How this was reviewed" (order 95); GET /api/reviews/runs/{id} - one run (order 109); GET /api/reviews/runs - every run or one page, with its total (order 117 item 5); GET /api/reviews/runs/counts - the tier counts of many runs in one call, the same as each run's summary counts (order 117 item 5) |
| `api.agent_review_schemas` | The AI reviewer's request and response shapes (#1690): status, summary, lines, trace and Rules used, with closed word lists; contract only, no route yet, no behaviour; read by the TypeScript generator |
| `api.run_standards` | Routes: GET /api/reviews/runs/{id}/standards - the standards a run compared against and why, one page with its total (order 117 item 5); POST /api/reviews/runs/{id}/standards/override - the engineer adds or removes a standard (P2). Moved out of main.py |
| `api.review_start` | Routes: GET /api/reviews/plan (what a Review would do, no side effect), POST /api/reviews/start (admin), POST and DELETE /api/reviews/contract-yes (admin): the ONE Review button's three choices (12 Nov 2026, #1584) |
| `api.paper_picker` | Route: GET /api/reviews/paper-picker, every paper the caller may read in six groups (Standards last) with their counts, no cap, read only (owner correction C.10, 6 Dec 2026) |
| `api.claude_connection` | Routes: GET /api/reviews/claude-connection (is Claude connected to this computer, one plain sentence; writes nothing), POST /api/reviews/claude-connection/connect and /disconnect (signed in; only the two request files the supervisor watches): `claude_connection` (owner, 30 Nov 2026) |
| `api.review_model` | Routes: GET and PUT /api/admin/review-model: the Administration page's Review model section (local default and one model per step; a signed-in administrator saves) (26 Nov 2026) |
| `api.aim_history` | Routes: a paper's review history (general and earlier version) and the saved checklists of the general review (order 14) |
| `api.aim_method` | Route: GET /api/reviews/method: which review method the Review button runs and the Local-only sentence (order 14) |
| `api.aim_review` | Routes: the general review's results page and its file, team copy only (order 14) |
| `api.upload_role_suggestion` | Route: GET /api/document-kinds/role-suggestion: whether the one-upload role suggestion is on and which roles the review page lists (order 14 lane E); read only |
| `api.uploads` | Routes: a large upload in parts (start, send a part, see what arrived, finish, cancel); the one-request upload's own checks and the one ingest path (owner order of 2 Dec 2026) |
| `api.review_templates` | Routes: GET /api/reviews/templates and GET /api/reviews/baseline-rules - the lists, each with an optional page and its total (order 117 item 5) |
| `api.rule_labels` | Route: POST /api/admin/rule-labels/import - admin only, 404 feature_off when `agent_review_enabled` is off; the server stores a label file after checking each row again |
| `api.rule_second` | Route: POST /api/admin/rule-second/import - admin only, 404 feature_off when `agent_review_enabled` is off; dry_run (default) counts only; 409 while a review is queued or running; the server adds a second-model approval file after checking each approval against the live book |
| `api.rule_equipment` | Route: POST /api/admin/rule-equipment/import - admin only, 404 feature_off when `agent_review_enabled` is off; the server stores an equipment label file after checking each row again |
| `api.ocr_boxes` | Route: POST /api/admin/ocr-boxes/import - admin only, 404 feature_off when `agent_review_enabled` is off; the server stores a box file after checking each page again |
| `api_tags` | The API description grouped by area (one tag per route) with every file response typed; documentation only (order 69) |
| `api_utils` | Shared API validation |
| `applicability` | Choose the standards that apply to a submittal |
| `applicability_reasoning` | Choose the standards that apply to a submittal |
| `applicability_v2` | Choose the standards that apply to a submittal |
| `assertions` | Compliance language a sentence asserts, and whether its evidence asserts it |
| `auth` | WHO a request is. `access.py` decides WHAT it may see |
| `auth_session` | The browser's sign-in (order 164.2): HttpOnly cookie, CSRF layers, where Secure is set, sign-out that ends the token on the server |
| `blank_markers` | ONE HOME for "this datasheet cell says the value is not provided yet" |
| `blank_form` | A blank form (label lines, no value): the document kind never comes from a label |
| `chat` | Conversations, messages, and follow-up resolution |
| `chat_actions` | What a reader does WITH a chat answer: rate it, and file a drafted comment |
| `chat_answers` | The chat's non-document answers: general knowledge, rewrites, actions, records |
| `chat_claude_first` | Answer a chat question from the documents |
| `chat_comparison` | Chat-side comparisons: "compare X and Y" retrieves for EACH named side separately (plan requirement C3, docs/c |
| `chat_model` | The chat's model lane: which engine answers, what it is told, what it costs |
| `register_type_split` | #1087: the documents with no register type, split into awaiting (no role) and not in the register (a role is set), scoped to the caller |
| `chat_presentation` | What an answer says about itself, in the words the Chat screen shows |
| `evidence_authority` | What each source IS (owner, 2 Dec 2026, corrective action 2): contract requirement, engineering standard, approved COMPANY position, contractor proposal, unapproved correspondence, AI reading or unknown, from recorded facts only (role, correspondence record, inbound query attachment, AI reading); the class words on chat sources, TQ evidence rows, model prompts and the CRS Source column; marks a sentence stating a requirement or COMPANY position that rests only on the contractor's proposal, unapproved correspondence or an AI reading; decides a conflict between two cited contract parts by the contract's order of precedence or says it is unresolved (`check_answer`); local, read-only |
| `chat_stream` | A streamed chat turn: its events, its Stop, and the sentence gate |
| `chat_visual_blocks` | Charts and diagrams in a chat answer: set aside while claims are checked, and the lines the Claude chat prompt carries |
| `chat_gantt` | Chat, W19: Gantt charts and timelines in a chat answer (```gantt / ```timeline JSON): the schema, the dates, float and critical path worked out by code, and the check of every stated date against the cited passages, stored with the block's server record; local code only; switch CHAT_GANTT_ENABLED |
| `chat_tools` | Claude-first chat (2026-09-27): the tools Claude may call |
| `chat_coverage` | Chat with several selected papers: each paper named to Claude with its status, a tool budget of one read each, the "read 8 of 10; 2 still processing" line and the offer of the real Review, all by code (25 Nov 2026) |
| `chat_agentic` | Chat with Claude chosen and the Claude app connected: a question that needs several documents (two or more picked, or words that compare or join documents) is investigated by the shared loop (`agentic_rag`) over the person's readable documents (only the picked ones when picked; blocked files, the register and unfiled query attachments left out), every quote checked by code with one correction request; never the Claude API (2 Dec 2026; switch CHAT_AGENTIC_ENABLED) |
| `chat_contract_jobs` | Chat, W18 PR 3: the whole-contract investigation runs as a background job (own table `chat_contract_jobs`, one job thread started with the app, restart recovery, one at a time per person); stored progress is polled by the screen (`GET /api/chat/contract-jobs/{id}`), Stop cancels it, the finished answer replaces the placeholder turn |
| `chat_contracts` | Chat, W18 PR 3: a question over the whole contract collection (nothing picked) is investigated in batches through the connected Claude app only (USD 0), every contract document the person may read, quote-checked per batch, coverage counted by code; Stop ends it between requests; switch CHAT_CONTRACT_SWEEP_ENABLED |
| `chat_original_pages` | Chat, W18 (e): a request to SEE a drawing, P&ID or figure is answered with the original pictures of exactly the pages the answer's verified claims cite, in citation order (the access-checked page-image route; only documents the person may read), each labelled as cited by the answer; code makes no claim about what a page shows; none cited = no picture and a plain sentence; local only; switch CHAT_ORIGINAL_PAGES_ENABLED |
| `chat_reference` | Chat, W18 (f): "that drawing", "the second one" resolved against the previous answer's items (page pictures or numbered sources: ids and pages only); an assumption is stated, an unclear reference asks one short line; only narrows a search, never a selection for Claude |
| `chat_counts` | Chat count questions (how many documents, standards, contracts, specifications, submittals, recorded kinds, TQs / CFCs, reviews, signed reviews, the total) answered by code from the app's own records before any model, on both engines: only what the person may read, every count with its boundary, the documents total equal to the Documents page's, technical-query attachments said apart; counts only, never a name or document text (owner's item 8, 2 Dec 2026) |
| `chat_documents_compare` | Chat compares 2 to 20 picked papers (package 009): what was read of each, values after the same label compared by code, revisions, and points quoting two papers checked on their pages |
| `chat_db_tools` | Chat's database tools in Claude mode (list documents, a paper's latest review, technical-query open items), behind CHAT_DATABASE_TOOLS_ENABLED (off): only documents the caller may read, never the register or a blocked file, never document text (owner, 25 Nov 2026, #1584) |
| `chat_records` | Chat answers questions about the app's own RECORDS by code on both engines, no model: signed reviews, a paper's face review (counts, engine, rough-draft label), technical queries waiting for their evidence (through the queries' own visibility), papers listed by kind; a records question it cannot answer says so; reviews and queries behind CHAT_DATABASE_TOOLS_ENABLED, the list by kind too (review of #1926; lead-4, 26 Nov 2026) |
| `chat_web` | The chat's web lane: ask first, send one phrase, cite what came back |
| `chunker` | Step 3 - structure-aware chunking |
| `pdf_headings` | Step 3 - a PDF's section headings read from font size and weight (#1522, off by default) |
| `data_page` | Step 3 - a body-text or measured-values page is never set aside as front matter |
| `figure_page` | Step 2b - a drawing page with only a running header goes to recognition |
| `answer_prompts` | Wording variants of the local answer prompt, off by default; measured by `eval/answer_quality/` (order 189) |
| `citations` | Shared [S#] citation-marker syntax, used by both answer.py and synthesis.py |
| `cited_edition` | R7 (#771): a note when the edition year a submittal prints after a standard differs from the held library copy's, never silently the same |
| `equipment_title_block` | Owner decision 1 Nov (#1478): only the title block sets the equipment type; none or two types there = empty, marked engineer to confirm, with a Review note. Switch `equipment_from_title_block_enabled`, off by default |
| `claims` | Mechanical claim extraction and comparison. No model, no database, no network |
| `classification` | What a document IS. Never who may read it |
| `claude_api` | The four places a reviewer may ask Claude for a second pair of eyes |
| `claude_answer_cache` | The stored answer of every Claude call: the same request is never bought twice |
| `claude_approved` | Which documents the owner approved for the cloud model, and the refusal for any other (#806 S3) |
| `claude_models` | What a Claude model id accepts, and the models a run record names |
| `claude_auto_approve` | #1584: a document uploaded for review, and a standard its review cites, join the approved list by themselves unless blocked; behind `claude_auto_approve_reviews_enabled` |
| `claude_budget` | The two numbers that keep a $20 API credit from vanishing in one run |
| `claude_datasheet` | Read a contractor datasheet into facts |
| `claude_recheck` | Recheck findings: the model gives a SECOND OPINION on an engine verdict, and Python decides what that opinion |
| `claude_selection` | Choose the standards that apply to a submittal |
| `claude_image_tokens` | How many input tokens an image block costs for the spend reservation: width x height / 750 after the long-edge scale-down, at most one image's maximum; the size from the PNG/JPEG header; an unreadable size counts the maximum |
| `claude_spend` | What the Claude API has cost, and the refusal before it costs more: per review run USD 5 per step, USD 10 for AI clause review and USD 15 in all; USD 25 per standard, USD 100 a day, the total |
| `claude_spend_report` | What the Claude lane really cost per step, from settled ledger lines, and the USD 100 a day |
| `company_standard_confirm` | Hold a non-admin's Company standard for an administrator's confirmation before reviews use it (#620) |
| `comparison` | Phase 5B: does this submittal meet the requirements that govern it |
| `comparators` | The one vocabulary of limit-direction words: which way does a sentence say a limit points (#915) |
| `condition_choice` | Which clause applies: conditions in a question and in a passage |
| `conditions` | B24 — can a requirement's condition be established from the submittal? |
| `condition_stated` | #899 (PF2): an UNKNOWN condition is settled by a trusted field that names the equipment and says the qualifier ("Valve type: Conventional" establishes "a conventional valve"), or by a field named for the thing that states none ("Internal lining: None" rules out "an internal lining is specified"); negation, placeholders, untrusted values and conflicts decide nothing |
| `config` | Settings from backend/.env and defaults |
| `context_budget` | Keep the evidence inside the model's context window, and say when it does not |
| `corpus` | Questions about the corpus itself, and counts that pretend to be about it |
| `coverage` | Which documents the question was about, and which of them the answer used |
| `presence_check` | #1638: a checklist `required` row only asks that a field is stated: with the switch on it counts for no approval and is no decided rule, and is named "stated, not checked" |
| `coverage_pair` | Plan change 6 B: one meaning of "checked": risk (wrong among decided) and coverage (decided of the rules the run states apply), checklist apart, for the bench, the board call and, behind ONE_CHECKED_DEFINITION_ENABLED, the CRS and the screen |
| `coverage_values` | #1592: the CRS footer's one count of values read: checklist fields read, and standard rules tied to a field, each rule once, beside `coverage_pair`; words only, behind ONE_CHECKED_DEFINITION_ENABLED |
| `clause_coverage` | PF4 (#884): the run's applicable rules in exactly one state (checked / sent to the engineer / not checked), checklist-covered apart, read from the scope ledger |
| `crs_export` | CRS (Comment Resolution Sheet) generator - client CRS format |
| `crs_normal` | Order 13: the normal reviewer's CRS in the one layout - the ten columns with Status, the header block, Evidence and Notes sheets; `crs_status` maps each row's kind and rank to Pass / Fail / AI opinion / Query; reads no database |
| `crs_layout` | Order 13: the one CRS layout's drawing code - header row, frozen panes and print setup for both reviewers, and the AI reviewer's whole workbook (`build_layout_crs`); styled by code |
| `crs_export_quality` | #1503: the CRS export's quality rules behind CRS_EXPORT_QUALITY_ENABLED - merge duplicate rows, drop empty ones, a page or "page not found" on every row, 350-character comments, the Internal sheet, trimmed standards sheet, Priority from a fixed list; export only |
| `part_name_roles` | Test B (part of #805): the strict rules by which a part printed alone (IMPELLER: material) or a seal in a sentence fills its material/type field, for the form reader's label gate and the stored-facts check, behind FORM_PART_NAME_ROLES_ENABLED |
| `section_index` | Test B / HAZOP (part of #805): headings of any kind (attachment/appendix/annex codes, table titles, item titles) indexed at review time in memory for the playbook review, and the generic-title-word rule, behind SECTION_INDEX_ENABLED |
| `crs_one_row` | #1503: one CRS row per problem, and "did not reference" rows nothing in scope requires, behind CRS_ONE_ROW_PER_PROBLEM_ENABLED |
| `contractor_scrub` | Item 14c (owner 3 Nov 11:40): the one scrub that keeps the contractor copy free of engineer wording (text we write only; the contractor's own file names, tags and titles stay verbatim), with the code check that counts what is left, behind CRS_CONTRACTOR_NO_ENGINEER_WORDS_ENABLED |
| `compliance_list` | Owner 3 Nov 11:40 (b): a value only a draft rule checks, with nothing found, is no CRS row; it is on the internal-only sheet "Compliance list", behind CRS_COMPLIANCE_LIST_ENABLED |
| `crs_machine_words` | Order 152.2: finds machine wording (code names, model/engine names, internal phrases) in the contractor copy's machine-written cells; the issue gate refuses it |
| `crs_issue` | PF5 (#885): the contractor-copy gate (unread pages, undecided findings), the engineer's recorded decisions, and the archive of each issued copy with its sha256 |
| `crs_ai_drafts` | Make the AI / web drafts of one field one CRS row; a placeholder draft is no row |
| `crs_item_series` | Make a series of items (N1 to N8) one CRS row |
| `crs_blank_fields` | Make the blank fields no clause asks about one CRS row, in full sentences |
| `run_record` | Record on a review run its rulebook, models and ticks imported, and make the internal CRS's Run record sheet with the could-not-check list |
| `crs_checklist` | Make a checklist item held for the engineer a CRS row, and say when it is a draft |
| `recommendations` | A "should" sentence of a standard is stored as a recommendation with no limit; no review reads it (order 288.2) |
| `crs_ai_cell` | Order 233: the internal CRS copy's AI Review Comments cell is never blank; says why when the AI wording is missing (internal copy only) |
| `run_finishing` | Order 236: a run whose job is still writing the AI comments, numbers and wording reads as running, not completed |
| `tag_cross` | The cross-document check by equipment tag: a tag index over the held papers and, for a review, Questions where another readable paper naming the same tag states a different value (code only; order 14 builder C) |
| `cross_doc` | The cross-document check, lane 1 (switch CROSS_DOC_FACTS_ENABLED, off): exact facts by code across the papers of one package (number plus unit for one tag, standard plus edition), a Question with both quotes found on their pages (order 14 builder H) |
| `cross_doc_meaning` | The cross-document check, lane 2 (switch CROSS_DOC_MEANING_ENABLED, off): meaning mismatches the local model finds, a Question to the engineer only, never sent, both quotes found by code (order 14 builder H) |
| `table_cells` | Order 271.4: a standards-table cell as requirement fields, a number, a number with a unit or a range (moved out of `standards`) or, behind a switch, a text cell with no value |
| `model_metrics` | #503: per-model latency and error counts of the local model calls a review run makes, stored per run and model with the date (counts and seconds only) |
| `checklist_scope` | Order 235.2: whether a review checklist REPLACES its standards' library requirements (the valve one does; the pump one, which only asks that fields are stated, does not) |
| `cover_page` | Order 235 item 3: the text check that marks a page with no fields as a cover/notes page (read, not unread) when the picture reader cannot be asked |
| `clause_review_claude` | The clause review on the Claude lane: every applicable requirement by Message Batch, behind `AI_CLAUSE_REVIEW_ENGINE`, off by default; submits and returns, the idle worker polls; never a verdict |
| `clause_review` | #1477: AI clause review of a procedure or specification: one requirement at a time against 4 small passages, this path the local model (Claude: `clause_review_claude`), every quote verified on the stored page text, never a verdict (engineer to confirm), cached, time-budgeted; off by default |
| `clause_review_status` | #1477: the words of the clause review's outcome (counts with denominators; whole-document note "N of M reviewed, K not reviewed, first not reviewed"); pure, no model, no storage |
| `settings_ext` | #1477, #1495: settings kept out of `config.py` (a base of `config.Settings`, so the big file does not grow) |
| `clause_check_rank` | Order 235 item 1: which clause sentences get the per-run clause-check budget (fields the sheet states, then a safety clause, then standards it cites, then figures) and each standard's share |
| `crash_log` | Order 252: a native crash (bus error, segfault) leaves the stack of every thread in `<data>/logs/native-crash.log` |
| `pdf_guard` | Order 252: one process-wide re-entrant lock around short PyMuPDF blocks (MuPDF is not thread-safe) |
| `crs_carry` | K1 (code audit 26 Oct): an issued CRS number carries the engineer's confirmation only for the words they confirmed; other words under the same number need a fresh tick (the number stays) |
| `crs_reference` | Order 227: what a CRS Standard Reference says after the standard's name: its edition (stored on the finding or printed in the standard's own name; "edition not recorded" when unknown, never guessed), the clause words and the page |
| `crs_draft_lanes` | #1477: the words of the CRS draft rows (waiting sentences of the AI / web drafts, and the clause review's lane); pure constants |
| `crs_decider` | #892: who decided a finding (the confirmer, else the engineer who accepted it) for the CRS byline |
| `crs_mapping` | Write the CRS comment text |
| `crs_no_field` | A library requirement no field on the sheet answers is one grouped engineer note per standard, never a contractor row (order 245) |
| `crs_page_words` | What the CRS Page/Section cell says: the datasheet page and field, or "Not found on pages 1-N" with at most three tags (order 228.4) |
| `crs_numbers` | Permanent CRS comment numbers and everything that happens to a comment after it is issued: the contractor's re |
| `crs_wording` | AI-worded CRS comments, with a code lock on every number, unit, clause, page and standard |
| `crs_reply` | Read a contractor's returned Comment Resolution Sheet |
| `datasheet_ai` | Read a contractor datasheet into facts |
| `form_reader` | Read the form of a datasheet page with a model and verify every answer in code |
| `form_reader_fields` | Build a datasheet type's field list, schema and prompt from reference data |
| `form_reader_run` | Run the form reader over a datasheet for extraction |
| `unit_tie` | A reader's unit must sit with its number in the quote ("10 bar and 5 MPa" is no 10 MPa, #1653) |
| `reread_for_standards` | Read the sheet once more when the standards a review chose ask for fields the first read never asked (order 211 R2) |
| `own_value_limit` | A reference that states its own value ("the vessel MAWP of 12 barg") is a plain limit of that value |
| `severity_rule` | One rule for a severity word: a failed requirement is never minor |
| `datasheet_roles` | Which role a datasheet field name states when it fits several: the one the sheet's equipment type checks (#900) |
| `datasheet_coverage` | The reader-coverage line of a datasheet review: checklist fields read, and on the sheet but not read |
| `datasheet_checks` | Datasheet self-checks (kind B): what a datasheet says against ITSELF |
| `datasheet_sum` | Order 14 lane A: the checklist rule kind sum_percent_of (two datasheet fields added and compared with a percent of a third, e.g. SAES-J-600 5.1.1 back pressures vs 10% of set); a missing or marked part stops the check, never 0; pure |
| `question_card` | Order 14 lane D (#1849 review): a checklist card whose limit no engineer confirmed (`limit_draft`) decides nothing on any switch (held, no kept Pass, never a draft pass); a condition value that rules nothing out (a placeholder, a `may_be_any` word) is asked, never "does not apply"; pure |
| `datasheet_inputs` | Datasheet INPUTS other than a PDF text layer: Excel, Word, scanned pages |
| `datasheets` | Read a contractor datasheet into facts |
| `dual_unit_form` | Reads "24.8 (109) m3/h (USGPM)" as its first system, "24.8 m3/h", when both halves are one quantity |
| `db` | SQLite storage. WAL mode, foreign keys on, one connection per thread |
| `degraded_read` | A degraded AI reading of a datasheet (mostly refused, timed out, stopped, unavailable) is recorded in counts and holds every checklist pass for the engineer (order 261.2) |
| `deferred_value` | A value the sheet defers to the contractor (By Contractor, TBA) is a query, never a verdict (owner decision D2, #1475) |
| `hold_reason` | Why a held datasheet check is held, as a code from a closed set written with its words; stored on the finding; no verdict reads it, only `crs_routing` (which sheet shows a held row, behind its switch) (#805 Cycle 2) |
| `crs_routing` | Owner order 10 Nov step 4 (#805 Cycle 2): which sheet shows a row, by stored hold reason and the standards check (R1-R4); never a verdict, behind CRS_ROUTING_BY_HOLD_REASON_ENABLED |
| `crs_tick_sheet` | Owner order 11 Nov step 1 (#805): the internal-only sheet "Passed by a tested rule: engineer to tick" holding the safety-tick rows (not CRS comments); which rows leave the CRS sheet is `crs_export._tick_section`; behind CRS_ROUTING_BY_HOLD_REASON_ENABLED |
| `crs_by_contractor` | Owner order 11 Nov, owner answer (#805): on the contractor (issue) copy only, the rows held because a value is marked deferred (hold reason `deferred_marker`) are one query row naming every field with its tag, page and number; `crs_mapping.build_crs_rows` marks the rows, `crs_export.build_crs_view` folds them; the internal copy keeps one row per field; behind CRS_BY_CONTRACTOR_ONE_ROW_ENABLED |
| `impossible_sign` | A value that should not be negative, printed negative, never gives a Pass; it becomes a Query (#1607) |
| `dashboard_pool` | The dashboard's heavy reads on their own few threads, single-flight (order 84-1) |
| `deliverables` | Revision-aware EPC deliverable and WBS records |
| `disciplines` | Raw discipline spellings, and the canonical value they collapse to |
| `doc_router` | The document-type router (W5b-02, #526) |
| `document_kind` | The kind of a document (datasheet, procedure, specification, contract...) from its title block and cover (#1474). `equipment_suggestion_allowed` (2 Dec 2026): a non-equipment kind takes an equipment type only when its own title names it; read at store time and at read time (`classification.equipment_type_used`); way-back switch `equipment_guess_by_kind_enabled` |
| `paper_kind` | Paper kind first (owner order 11 Nov step 2, #805): one kind of a closed list (datasheet, procedure, contract, drawing, test record, other) from the paper's cover and title; a procedure or contract keeps an equipment type only as a secondary label; behind PAPER_KIND_FIRST_ENABLED (off) |
| `paper_picker` | The review page's paper picker: each readable paper in one of Submittals, Contracts and Specifications, Drawings, Correspondence, Other, Standards, by its role, kind and register type; counts equal the lists (owner correction C.10, 6 Dec 2026) |
| `kind_rules` | The document kind chooses the rule set: a non-datasheet gets no equipment datasheet checklist and no equipment-type standards (#1474) |
| `kind_standards` | Standards by role and document kind: a procedure or study leaves out equipment design standards, counted in the run note; method standards still needed are named once (off by default) |
| `equipment_rule_books` | Choose the standards that apply to a submittal |
| `equipment_scope` | Rules written for another equipment type or document kind than the submittal's are left out of a review and counted; unknown scope stays in |
| `document_refs` | W1: the registry of everything that points at a document, and what a delete does |
| `docx_chunks` | Chunks for a Word document, built from its STRUCTURE (W5b-01, #525) |
| `intake` | One intake layer (#525, ONE_INTAKE_ENABLED): PDF, Word, Excel and image files read into one page shape; every unread page or refused file states its reason |
| `docx_pages` | A Word file's own page numbers from its saved markers, and its tables and pictures counted against what was read (WORD_PAGE_MARKERS_ENABLED) |
| `intake_blocks` | One block shape for every file (#525 slice 3, INTAKE_BLOCKS_ENABLED): numbered text and table blocks with a hash, and a scanned page's table grid from its line positions |
| `sheet_chunks` | Chunks for an Excel workbook (#525 slice 2, INTAKE_IMAGES_XLSX_ENABLED): each chunk cited by sheet and cell range |
| `docx_reader` | A structure-preserving reader for Word (.docx) documents (W5b-01, #525) |
| `docx_unread` | What a Word file holds that the reader does not read (pictures, shapes, text boxes, equations, note bodies), counted from the file alone for the review's not-read list |
| `drawing_tags` | Tags on a drawing read by code from a vector PDF's text layer with their rectangles: line numbers led by their size, instrument tags (an instrument circle's letters and number joined and said), equipment tags; kept per document and file, searched by tag within access, boxed on the page (2 Dec 2026) |
| `drawing_pictures` | Library pages that are mainly a drawing or sketch read as pictures by the connected Claude app at ingestion and in idle time (its own background line), through the app's send gate and a consent record; readings stored with their pages for chat, queries and reviews (2 Dec 2026) |
| `pid_graph` | P&ID understanding read by code from a vector drawing page's lines and tags: symbols (circle, bow-tie, vessel outline, box; kind guessed from shape and tag letters), runs of line joining them (a plain crossing is no joint; a grid or frame joins nothing), line numbers on them; a page with no lines is "not read for connections" (2 Dec 2026) |
| `pid_graph_store` | The kept readings of a drawing's lines per document page and file, and their cost bounds: read only by the idle backfill (a time budget a step, giving way to real work, resumed where it stopped); a review reads in memory within a page and time budget and writes nothing |
| `pid_reading` | A drawing page read as STRUCTURED ITEMS with page and box (equipment, valves, instruments, line numbers, connections, flow summary), labelled "AI reading of the drawing, to be checked": code's part from the text layer (`drawing_tags`) and lines (`pid_graph`), the picture's part through the connected Claude app only (library picture lane, consent record, the app's send gate) in overlapping zoomed parts merged by tag; code confirms tags against the text layer and keeps a connection with an unread end as "unsure". Stored per page and file (`pid_drawing_readings`); questions: on a line, upstream of a tag, a loop. Switch `PID_VISION_READING_ENABLED` |
| `pid_layout` | The drawing-lines reader's page-layout rules: a frame or ruled grid, table ruling (never a pipe: a line ending on a symbol, a line number or a word on a rule), a list of circles (an index) and form fields are never part of a drawing's connections or symbols |
| `document_parts` | The common store of what was read from a document's non-text parts (picture, equation, text box, note), each with its place and the method that read it |
| `omml_text` | An Office equation (Office Math) written as one line of plain text by code |
| `part_reading` | The common reading service: a file's equations, text boxes and notes read by code, its pictures given to a picture reader the caller supplies; every reading stored in `document_parts` |
| `part_search` | The second, separate search over what was read from pictures, equations, text boxes and notes (`document_parts`): each hit labelled author content read by code or AI interpretation, only documents the caller may read |
| `claude_app_lane` | Which of a technical query's own attachments, and which documents of an agentic chat answer, a request may carry: only while the request goes to the connected Claude app (set by `claude_host` around its gate check), never the Claude API; asked by `claude_approved` |
| `technical_query_pictures` | A technical query's attachment pictures read once by the connected Claude app in the query's background preparation (the review's own reader), stored labelled in `document_parts`; only the query's own attachments, never a blocked one, never the Claude API |
| `correspondence` | Pure reading: the kind (TQ, CFC, IQ, letter), the number (the identity a mailed query gets) and the form's reply state (approved, reply not signed, unanswered, unread scan, no form) of a document |
| `correspondence_store` | Every upload is checked for correspondence: by name at upload and by its pages when ready; the held-out list (`search_holdout`) and the three retrieval policies (`SEARCH_HOLDOUT_POLICY`: normal keeps everything searchable, operational takes out only the tested query's own answer, strict takes every held-out number out of every scope) |
| `correspondence_queue` | An open TQ / CFC found in the library joins the technical-query work queue once per number, its document filed as the paper; an approved reply closes only an untouched query this import opened |
| `correspondence_reopen` | "Reopen for review": an engineer's click puts back an item treated as answered under the earlier signed-reply rule (no query opened, or its untouched query closed); never automatic, idempotent |
| `answer_structure` | Which parts of an unquoted answer sentence are not facts about a source (item labels, contract role words, the question's own identifiers), so the page check does not drop a reply's structure |
| `answer_correction` | One bounded correction of a Claude query reply whose quotes all failed the page check: the model is told which quotes were not found; the same unchanged check decides |
| `technical_query_material` | A technical query's own e-mail and attachments (text, and what was read from their pictures) given to its Claude draft as context through the connected Claude app only: never a source, never another query's attachment, never one the caller may not read |
| `claude_host` | The shared Claude MCP adapter: any feature's request (a technical-query draft, a chat round with its tools) answered by the Claude app connected through MCP, through the app's own send gate; no socket, no API call |
| `embedder` | Step 4 - local ONNX int8 e5-small embeddings |
| `engineer_feedback` | Engineers' accept / edit / reject decisions as precision per standard and rule |
| `errors` | Error codes and safe error reporting |
| `export_status` | #633 items 6-7: what an export says about its run - run code and status, 'Run <status>: <reason>', unread pages, missing standards |
| `extract` | Step 2 - resumable page-batch extraction |
| `facet_memo` | The facet merge rule asked once per pair of facet versions (#615) |
| `family_search` | A question that names a FAMILY of standards in general words ("what do the welding standards say about post we |
| `field_copies` | One datasheet field read more than once: the same value (or all blank) is one field; different values, or a value beside a blank, stay the engineer's question (order 142 fix C, #1185) |
| `field_links` | Linking a datasheet field to a clause: synonyms, nozzle marks, and simple categorical values. CRS quick wins, |
| `field_vocabulary` | Order 259.5: the closed vocabulary of quantities (synonym canonicals + numeric checklist roles); a numeric limit is named against it once, offline (`scripts/name_numeric_limits.py`), a sheet fact by rule; names pair through `match_by_field_name` |
| `rule_cards` | Order 296: every checklist rule is a card tested with the real checking code (meets, breaks, unclear, and an at-the-limit case for a limit); `tested` or `draft` with the reason, a card may declare what it needs (a standard we do not hold) |
| `rule_roles` | Order 262.1: which field of an equipment type's own form each numeric rule of a held standard limits - proposed offline (`scripts/propose_rule_roles.py`), checked by `field_vocabulary`'s four gates, kept as a DRAFT file in `reference/rule_roles/` with no document text; a review reads it only while the rule text still hashes the same |
| `statement_roles` | Order 263.1: a STATEMENT rule ("the pump shall have X") mapped to a TEXT field of the type's own form plus the value the clause requires - proposed offline (`scripts/propose_rule_roles.py`), kept in the same DRAFT file as hashes only, paired at run time through `match_by_field_name` (always NEEDS_ENGINEER_REVIEW, both sides shown) |
| `standards_converter` | Order 270.3: the sentences of ONE standard (SAES, ISO only) turned into checks offline (`scripts/convert_standards.py`) - Claude Sonnet through `ClaudeProvider` answers applicability, one field of the type's own form, comparator, limit, unit and the exact clause words; code proves every answer against the stored clause, the rest is "unproven: engineer, please look"; drafts (JSON + CSV, clause quotes) are written outside the repo and a review reads only the verified "yes" rows, only when `standards_converter_dir` is set |
| `converter_review` | Orders 270.3 and 274.1: the READING side of the standards converter - the verified "yes" rows of its drafts as field mappings (`rule_roles`) and, for a clause sentence it proved, a rule in the sentence's place (`ai_requirements.auto_use_rules`' road, `rule_trust` decides the verdict); empty unless `standards_converter_dir` is set; code re-checks every row against the stored sentence |
| `converter_gates` | Orders 295.7 b and c: the standards converter's proof gates that read the SENTENCE's surroundings - `in_example` (a worked example illustrates, it is not a requirement) and `quote_unreadable` (a quote, or the sentence it was cut from, that is OCR noise); pure functions, called by `standards_converter.verify`; `fold` is the one way converter text is compared |
| `standards_compiler` | #1584: Claude turns a held standard's pages into version 2 rules on a database copy; code verifies every quote, limit and unit on the cited page; stored apart and held until the owner approves, changing no verdict; the version 1 beside version 2 report; each run records the rule version it used |
| `claude_batch_run` | #1584: Message Batches for several standards in one batch: batch ids and reservations stored, so a crash resumes the poll without paying again; failed requests re-queued once, then counted; an optional fallback cancels an overdue batch and, once it has ended, sends the rest at the normal price |
| `claude_batch_store` | #1584: the state a Message Batches run keeps in the database it writes: request rows, batches, every raw answer |
| `compile_budget` | #1584: what the standards compiler may still spend, read from the ledger; a hold nothing owns is released after the longest a batch can run |
| `compiled_rule_proof` | #1584: the proof of one compiled rule: its quote on the cited page, its limit and unit inside the quote, its comparator in the quote's words, a scope after the limit kept as its condition; pure functions |
| `compiled_rule_pages` | #1584: a standard's pages read into sentences, clause headings and chunks sized to the output room of the request; pure functions |
| `compiled_rule_context` | #1584: why a proven compiled rule may still not stand alone: a table row, scope in a heading, caption or next sentence; a flag an approval path can refuse on |
| `compiled_rule_field` | #1584: whether a compiled rule's field name belongs to its quote: strict with a figure, one word without |
| `compiled_rule_shape` | #1584: whether a compiled rule may store its figure: an allow-list of plain sentence shapes; anything else keeps the sentence and no limit |
| `compiled_rule_rescue` | #1584: the rules still readable in a paid answer that does not parse as a whole; says whether anything was lost |
| `compiled_rule_report` | #1584: a standard's page text as the app cites it, where each page's text came from, its table rows, and version 1 beside version 2 with how the version 2 run ended; reads only, counts only |
| `rulebook_v2` | #805 plan change 6, part A: the rulebook's version 2 tables on a database copy: stable rules, append-only versions, applicability and exceptions apart, provenance, a person's decisions, trigger-written events, a snapshot per compile, the snapshot a run used; off by default; no verdict reads them |
| `rulebook_v2_check` | #805 plan change 6, part A: one rule's requirement against one submitted value: meets, does not meet or cannot tell; pure; not mentioned is never compliant |
| `rulebook_v2_review` | #805 plan change 6: a review reads approved version 2 rules beside version 1: pairs each to a read value by field, decides through `comparison.compare`, a Query with a named reason when unsure; `pair_rule_to_document` is the pairing alone, read only; off by default |
| `rule_field_naming` | #805 plan change 6: a second call per compiled rule names its field from the equipment type's fixed list, code verifies it; a rule no field answers is kept, marked not on a datasheet; off by default |
| `rule_part_scope` | Which equipment a rule is for, from the scope clause of its Part or Appendix: reads the division gate's stored reading, verifies the sentence on its page, says in scope, outside (not paired) or not established (a Query); sends nothing; only with the review switch on |
| `rule_typed_check` | #805 plan change 6: a rule with a verified field role and no figure gets a typed check proposed from its quote; code verifies it and decides with the readers the project has; off by default |
| `material_reference` | #1584: specification grade to material family, proposed from general knowledge with no document text, signed by the owner's tick, read only with its switch on; a grade not in the signed table is a Query |
| `rulebook_v2_crs` | #805 plan change 6: the CRS's note on version 2 rules with their labels, and one internal row per tag for a Pass; off by default |
| `rulebook_v2_findings` | #805 plan change 6: a review's version 2 rows as findings of the run, each citing its rule, with the safety tier and open tick |
| `rulebook_v2_signed` | #805 plan change 6: a compiled rule's field role and typed check, and what a tick records of them |
| `rulebook_v2_book` | #805 STEP 5: the rulebook's numbered book versions, and restoring any one in one verified, logged step (a pin that makes `rulebook_v2` serve that book's versions), on a database copy |
| `standard_editions` | #805 STEP 5: every edition of a standard with its issue date (append-only, on a database copy), and the pure choice of the edition a contract's cutoff rule applies, strictest of FEED and contract when they differ |
| `rulebook_v2_stated` | #805 plan change 6: a run's version 2 rows as `coverage_pair` states them, apart, with their denominator |
| `run_parts` | what a review run states beside its three groups, and its door to the version 2 rulebook, shut with the switch off |
| `rulebook_v2_ingest` | #805 plan change 6, part A: a compile's verified rows become rows of the version 2 tables, each quote checked again and what fails counted by reason; counts for the version-1-beside-version-2 table |
| `rulebook_v2_schema` | #805 plan change 6, part A: the statements of the version 2 tables and their guards, and the words they allow |
| `field_naming` | Canonical field names for printed labels and numeric requirements (#193 plan B4, orders 5.2 and 5.3). Behind ` |
| `front_matter` | Front matter: passages that describe a document rather than answer from it |
| `geometry_reader` | Geometry reader: tables and forms read from PDF positions (#193 section 5.1) |
| `geometry_blank_cells` | An empty ruled cell beside a label is a blank only when the geometry proves it (order 228.9) |
| `geometry_index_cells` | A side-by-side numbered form is read as two lists; a lone index number is never an answer (order 228.9b) |
| `page_columns` | A header line of unit-bearing names over lines of numbers gives label/value rows; stacked label lines in a cell are never joined (#1478, off by default) |
| `glossary` | Engineering synonyms: the words people type -> the words documents print |
| `held_standards` | Marks and counts the standards a review held for the engineer (equipment type unsure), with the caller's boundary |
| `heavy_lock` | One lock for the heavy jobs on a machine (#680) |
| `agent_skills` | Loads the local playbook per document kind for the agent review (#1690); refuses files inside the repo |
| `highlight` | Locating a quoted answer on the rendered page |
| `hooks_check` | Say at boot when this checkout's git hooks are not switched on |
| `ingest` | Background ingestion worker |
| `local_model_gate` | One large local model at a time between the worker's upload lane and review lane: a lane's calls share the model, the other lane waits while one is in flight, a waiting lane goes next (update 7, #1913) |
| `worker_review` | Order 234: the worker's review-job drain; a running review is busy, and its progress counts as worker activity (no false "Queue not moving") |
| `intent` | What the reader actually typed |
| `job_progress` | "Page x of y" while a review job reads its datasheet; display only (order 95 piece 3b) |
| `job_queue` | Claim, retry, poison and priority on the EXISTING tables (issue #177) |
| `fts_index` | SQLite FTS5 keyword index |
| `lexical` | The lexical gate: is this passage plausibly about what was asked? |
| `ligatures` | Repairing ligatures that failed to extract |
| `live_guard` | The ONE way anything other than the server writes to a live database |
| `main` | The HTTP API (FastAPI routes) |
| `market` | Public market information: a fixture, labelled as one, that cannot pretend |
| `market_phrase` | The only text that may leave this machine, built by whitelist |
| `market_providers` | Three tiers of public information, one row shape, and no socket in sight |
| `market_transport` | The one place in this codebase that may open a socket to the public internet |
| `local_engine_bar` | A review on the Claude lane never loads the local engine, and says what it skipped |
| `match_claude` | The matcher's question through the one Claude lane |
| `match_rules` | Rules that decide WHICH containment hit a requirement may be paired with |
| `closing_noun` | Reads the quantity a sentence names LAST ("... of its travel") so a label that runs from it into the subject can be paired (#913) |
| `method_notes` | Order 159: marks the notes on HOW a pairing was made, so the engineer's copy keeps them and the contractor's copy leaves them off |
| `metrics` | Everything the dashboard shows, and nothing it does not measure |
| `model_evidence` | Verification of a local model's quoted evidence (B5 bounded model assistance, owner-approved 2026-09-25) |
| `model_memory` | Free the memory the local answer models hold (#666) |
| `model_transport` | The one place in this codebase that may open a socket to the answer model |
| `notifications` | Fail-closed email notifications for operational EPC events |
| `numparse` | The one place numbers, signs and exponents are read (W2, issue #445) |
| `word_fold` | How a reader reads a WORD whatever the spelling: styled, accented, circled, parenthesised, regional-indicator and look-alike letters to plain Latin, marks and invisible characters dropped (the verdict-word and number-word filters; not a number reader) |
| `ocr` | Step 2b - resumable page-batch recognition for scanned pages |
| `okf` | OKF v1 (#513): one cited concept per standard, clause, requirement and equipment type, from stored facts only; no link without a resolving citation (`docs/okf.md`) |
| `orphan_guard` | B38: stop NEW findings being orphaned. Record, then refuse by default |
| `pump_kit` | #1478 preparation: the pump kit's name, data file and public names over `kit_core`; box list and DRAFT pump cards from held standards, read only behind `pump_kit_draft_enabled` (off by default); never decide |
| `at_limit` | #1475 finding: compares a value with a worked-out limit (factor or percentage) with float noise removed, behind `at_limit_precision_enabled` (off by default); local only, no model or socket |
| `percent_kind` | #1512: a value printed under a % label with a fraction-sized number ("0.30 %") is not decided on a percent card, it goes to the engineer; behind `percent_kind_check_enabled` (off by default); local only, no model or socket |
| `draft_items` | Part of #805: a DRAFT checklist item never decides (fluid phase, sour service); read only behind `draft_process_items_enabled` (off by default); local only |
| `kit_core` | The shared mechanism of an equipment kit (#1478, #1480): data file, loader hook, tests, the held-for-the-engineer rule for every kit row; local only |
| `vessel_kit` | #1480 preparation (parked kit, milestone 58): box list and DRAFT vessel cards from held standards (SAES-D-001), read only behind `vessel_kit_draft_enabled` (off by default); every row held, never decide |
| `exchanger_kit` | #1481 preparation (parked kit, milestone 58): box list and DRAFT heat exchanger cards from the held standard SAES-E-004, read only behind `exchanger_kit_draft_enabled` (off by default); every row held, never decide |
| `nothing_read` | #1495: a review that read no value and no page text ends failed "nothing read" (switch off by default) |
| `page_reading` | The reading record of a run, moved unchanged out of `page_ledger`: what the AI page reader did not do (a step skipped on purpose is read from the page's own text, not unread; a thin page is not fully read), the run's one unread-pages definition (sign gate, Pass hold, page lines) |
| `page_ledger` | The page ledger (master order B3): every page accounted for, with a reason |
| `page_not_read` | Why a page has no reading in plain words, and the CRS note that names it (#1473) |
| `pairing_head` | A field is a clause's field only when the label stands in the subject's head, not in a complement (audit C5) |
| `pdf_flow` | #633 item 6: PDF text that wraps and continues on the next page, never dropped (layout only) |
| `pageimage` | On-demand page rendering |
| `passages` | Small-to-big: search small, show big |
| `playbooks` | Review a written procedure against a playbook (#679, W5b-04) |
| `spec_kit` | #1479 (preparation): a DRAFT must-contain list per discipline (`reference/spec_kit/`) looked up in a specification's own pages, no model; found = engineer row with verified quote, not found = ONE note; numeric limits cross-checked with a datasheet of the same number or tag; never a verdict; off by default. Also routes a parked KIND (`reference/kind_kits/`, drawing from SAES-A-202, #1484) behind `parked_kits_draft_enabled` |
| `transmittal_kit` | #1482: a transmittal's header fields, listed documents (revision, sheets) against the held documents' covers and page counts, and a required-submissions list named at run time (client data, local DB only); no model; engineer rows only, never a verdict; behind `transmittal_kit_enabled` (off by default) |
| `procedure_text` | A procedure submittal's own page text answers its requirements: engineer row with a verified quote, or missing; never compliant (#1476) |
| `procedure_crs` | Order 4c: the CRS fields of a procedure or other non-datasheet kind: no equipment type, the page from the verified quote, the suggested document number; behind `procedure_crs_fields_enabled` |
| `procedure_playbook_rows` | #1522 (b): a procedure's CRS rows from the matching review playbooks, as engineer rows (never compliant, no model), behind `procedure_playbook_rows_enabled` |
| `progress` | What the machine is doing right now, recorded when it actually happens |
| `provenance` | Which code read which input: provenance for extracted rows (issue #177) |
| `quality` | Content-quality gate |
| `unsupported_script` | A page written mostly in Arabic script is not searched and says so: "language not supported, engineer review" (#564) |
| `rates` | Throughput reporting |
| `reader_api` | Layer 1 for STANDARDS: the model READS one sentence, Python VERIFIES it |
| `reading_state` | What "ready" means: every page and picture read or listed as not read, from the ledger; one function for every kind of file (ONE_CHECKED_DEFINITION_ENABLED) |
| `reading_control` | "Stop reading this document" and "Read it again": a stop is recorded, then written as `stopped` by the worker at its next safe point or at once when nobody reads it; reading again resumes from the last checkpoint (owner order of 2 Dec 2026) |
| `reader_transport` | The one place in this codebase that may open a socket to the standards reader |
| `reasoning_provider` | One interface for "give this bounded packet to a model and tell me exactly what answered" |
| `reports` | Single-answer evidence reports, rendered from a frozen snapshot |
| `required_values` | A value the reader recorded as the purchaser's requirement is never the contractor's submitted value (#882, A-1246) |
| `requirement_quality` | Two gates on what becomes a requirement: definitions and unreadable text |
| `requirement_split` | Every requirement in a run's scope is in ONE of three honest groups (#678) |
| `requirements_3b` | Phase 3B: structured requirements - limits, units, conditions, exceptions |
| `reranker` | Cross-encoder reranking, local and CPU-only |
| `review_tiers` | Order 95: each finding of a run in ONE tier (comment / needs you / met or not applicable) with a reason word; rules from reference/review_tiers.json, the data the screen reads too (order 133); display only |
| `review_counts` | Order 152.2: the CRS sheet's counts in ROWS (comments, needs you, met), the findings behind the comment rows, Review notes and removed, from the run's findings and the file's grouping, each with its unit; the run summary sends it as `sheet`; display only |
| `held_findings` | A requirement the review held (service not stated, scope unsure) also becomes an engineer-review finding with its reason (order 210) |
| `held_reasons` | Order 161 C (163.4): a reason for EVERY finding held for the engineer (stored code, else the program's own leading code, else whether a datasheet field was paired), counted in the run summary; display and measurement only, no rationale, code or verdict changes |
| `paragraph_ids` | Order 161 C: the paragraph a CRS row cites, read from the standard's own numbering (the shape most of its headings share, plus the sub-paragraph in force) when its stored clause is a table number or missing; display only, never guessed, the stored clause is left as it was |
| `review` | Persistent workflow records for AI-assisted engineering reviews |
| `finding_query` | The one scope filter of the review-findings list and its count, so a page and its total agree (order 117 item 5) |
| `paging` | The fields every paged list response carries: `total` (the page's denominator), `limit`, `offset`; a bare-list route's page with its total in `X-Total-Count` (order 117 item 5) |
| `review_jobs` | P3: a review runs as a background job on the B11 queue, not inside the request |
| `review_points` | The merged list of POINTS of a paper's review (rule check and AI review): ranks worst first, pills, groups, tile counts, which quotes may be shown (12 Nov 2026, the redesigned page) |
| `review_points_service` | Reads one paper's points with their decisions, the counts and the proposed code; the AI sheets drawn again with the decisions; the AI contractor copy archived at signing |
| `review_points_content` | What a rule-check point holds, in words for the one CRS and the page: field, stored paper value and rule text (shown as stored, "not verified by code"), the AI's suggestion words, reason per kind, Checked by, page and rule reference; nothing invented |
| `review_point_decisions` | Keep / Edit / Remove on a point (a reason for a removal, the original kept), the engineer's own added points, and how the sheets hold them |
| `review_point_sync` | One decision on a rule-check point written to BOTH decision records and the findings behind it in one transaction; `disagreements` for the sign gate |
| `review_code_proposal` | The proposed review code from one stated rule, with its reason line and "So far" wording |
| `api.review_points` | Routes: GET /api/reviews/papers/{id}/points, POST .../points/decision, .../points/decisions, .../points/add (12 Nov 2026) |
| `agent_review_calculator` | The calculator of the one reviewer: a stored datasheet fact against a numeric rule (`comparison.compare`) and the approved checklist (`datasheet_checks.evaluate`) as lines of the AI review; Pass or Fail only with a compared value and both quotes found by code. Pure; wired by a later PR (ONE-REVIEWER.md) |
| `agent_review_checklist_books` | Order 14 lane A: the book behind a calculator checklist line: the held clause's stored text found by code in the book's pages (the line's quote), held with no text found, or "book missing" (no clause, no rule words, never a Pass or Fail); reads the caller's connection only |
| `agent_review_code_proof` | The proof behind a proven Pass or Fail of the one reviewer, recomputed from the line's own texts and values (the value inside the paper quote, the limit inside the clause quote, the comparison again, a real page); read by the calculator and by the exit |
| `agent_review_calculator_run` | The calculator STEP of the AI review job (setting `AI_REVIEW_CALCULATOR_ENABLED`, off): reads the stored datasheet facts, pairs them with numeric rules, makes and stores the code lines before the first reader call; says in words when it did not run |
| `agent_review_code_trace` | The trace of a code line (the calculator's): its stored proof in plain fields (the quotes found, the two numbers, the comparison, the decision); read by the trace route |
| `table_cell` | The one cell of a field label on the stored table rows of a page (`pages.tables_json`): the label's own row, a column crossing for a table with a column per tag, and the position split of a slash-compound row; a refusal in words when there is not exactly one cell |
| `agent_review_calculator_cells` | What the calculator step does with a sheet's structure: groups facts per tag, lifts a hold that is only other tags' values, settles two readings by the table cell, and picks each fact's cell |
| `untrusted_value` | A hold at the exit of `datasheet_checks.evaluate` (called first by `deferred_value.hold_results`): a COMPLIANT or NON_COMPLIANT check result that rests on a value in conflict, needing an engineer, or carrying two readings (the fact it is about, the one it is checked against, a calculation's inputs) becomes a question naming the field and the reason, in the classic path and the calculator alike, whatever the trust switches say |
| `review_points_notes` | The review's own notes as points of the one list (pages not read, rule books not held, ONE standards-not-cited question), added only for a paper with an AI review and no rule-check run; internal copy only, never a Fail |
| `agent_review_approved_code` | The approved checklist as an owner-tier item of the AI review's exit, only for an id that the approved file holds |
| `review_engine` | The one resolver of the Review button's choice (Automatic, Claude, Local only): which part runs on which engine and why, whether text leaves, the pre-start answer, the stored choice, and the run-wide bar that keeps a run on this computer (12 Nov 2026) |
| `review_engine_start` | Starting a review from the plan: queues the rule check, then the AI review the plan runs, checked again before it starts |
| `contract_yes` | The owner's yes to send ONE contract upload to Claude: recorded by checksum on the approved list with who and when, audited, withdrawable |
| `contract_checks` | Order 14 lane E: the contract checks code can decide on a contract's own text (CT-01 stages add to 100%, CT-02 every labelled attachment present, CT-03 one giver per guarantee) against the draft checklist `reference/contract_checks.json`; each result quoted and verified on its page, internal only; pure |
| `review_engine_general` | The ONE Review button's resolver and pre-start answer for the general review (order 14): every kind taken, the rule check never runs, a start that would run nothing refused with a code; cost at most the run's meter |
| `review_model_setting` | The Review model setting of Local only runs, stored in the app's database: a local model may be chosen only when approved, priced, installed and small enough; Claude stays the main engine and is never changed here (26 Nov 2026) |
| `review_leaving` | The documents a Claude review of one paper may send, worked out before the start for the caller's access (paper, cited rule books, cited specifications, chosen project papers) and what will not go, with reasons |
| `review_cost` | The cost lines of the Review plan: a paper's last measured AI review cost and the upper bound per part and in total (moved out of `review_engine`) |
| `aim_review_jobs` | The general review's job (stage `aim_review`): queued by the Review button's start with its list, run by the review worker with only the shown rule books, never retried by itself; nothing with the old engine on (order 14) |
| `aim_review_child` | The general review's own process and its hard time limit per step: the review worker runs the job in a child process, relays its beats and local model gate, stops it at a step's limit (a failed step with a plain sentence) or at once on Cancel; switched back, the job runs on the worker's thread (owner, 7 Dec 2026) |
| `aim_review_gate` | Which review method the ONE Review button runs (`REVIEW_OLD_ENGINE_ENABLED`, the one way back; default: the general review), the general review's run meter and models, and its fixed sentences (order 14) |
| `aim_review_completeness` | The hard completeness rule for the general review file: page = database = rows on "All points", comments = rows on "Comments", the mark on every sheet, the cut-mark check; refuses a download (409) that differs; stores its result with the run (order 14) |
| `aim_review_sheet` | The general review file (Summary, Comments, All points, How it was reviewed), team copy only, every sheet marked "AI, to be checked" (order 14) |
| `aim_review_book_why` | The reason each rule book was chosen, as a viewer may see it: withheld ("not shown: it names a book you may not read") when it names a book the viewer may not open, "the reason was not recorded" when none was stored; and how many of the documents listed before the start were used (order 14, rule 5) |
| `aim_review_merge` | The two merge passes of a general review's comments after the item and finding merges: the same field on the same page sent under several rules, and the editor's groups; lossless (every rule's words, page and quote), per kind (never a Not met / Fail with a Question), no chain; the concern first in a merged group (order 14) |
| `aim_review_editor_pass` | The CRS editor pass, the app's side: at the end of a finished general review answered by the connected Claude app, the draft client rows (never an engineer-decided one, never one on a rule book the starter may not open) go to it once; the accepted groupings are stored with the run and applied by card rule `crs_editor_pass` (rows rebuilt from their points, never a decided group); code writes every word from the rows' own words; a row decided as the pass made it keeps them; the team file says what the pass did; Local only or the Claude API: not run, said |
| `aim_review_decisions` | The engineer's decision on each comment of a general review: accept, edit (own text, original kept) or reject (one-line reason); append-only, the latest row of a comment counts, who and when are the caller and the clock; shown on the page and in the Excel "Engineer decision" column; the sign-off reads it (order 14) |
| `aim_review_signoff` | The engineer's sign-off of a general review: every comment and confirmation decided first ("accept the rest" writes one accept row each), the review code chosen by the engineer from the four labels, an append-only sign-off row (who, when, counts, digest of the decisions, team-file hash), "changed since sign-off" when a decision follows it, and the kept contractor copy; a stopped or incomplete run cannot be signed (order 14) |
| `aim_review_one_finding` | One comment per finding (the same field name as written, only case, runs of spaces and one trailing ":" or "." folded, never one name inside another; the same stated value, its case kept; the same page unless the value carries a number; the editor's same mark) that keeps every basis (held book and clause, engineering knowledge) with the strongest class leading, and one card listing every field the vendor left blank with its page (always one card per page, so a decision on one page's card never reshapes another; the card says edited text may cover fewer fields than the count, beside its Edit box too, and an edit that leaves out a listed field (whole names) is labelled on the page, in the decision's own answer and in the team file, never blocked); Questions stay Questions, code-compared Pass/Fail and Not met never join, every point stays a row on All points; card rules, so a review signed before them keeps its file byte for byte (an unsigned review's group decided before them keeps its lines and decision, but its words may change) (builder's read of a live datasheet review, 6 Dec 2026) |
| `aim_review_signed_groups` | A signed review keeps the comments it was signed with: each signed group rebuilt from its own lines after a later regrouping; unsigned reviews take today's grouping (26 Nov 2026) |
| `aim_review_contractor` | The contractor copy of a signed general review: accepted and edited comments (the engineer's text replaces "We ask"), accepted confirmations on their own sheet, no technical columns or model words, a first sheet that states points reviewed, in this file and not issued (M + K = N), and a scan of every cell that refuses the file when internal text is found (order 14) |
| `aim_review_client_crs` | The general review in the client's seven-column comment sheet (Item No 1..N, one decision per row, the review's own grouping; header block with number, title, revision, review date, reviewer and the counts line; honest classes: Must fix or Check a value only where code compared the value), read back and refused (409) when its counts differ; a draft until the sign-off, then the signed decisions; none for a paper the company issued (6 Dec 2026) |
| `aim_review_pages_no_point` | The pages of a reviewed paper that were read but carry no point of the review, named on the results page and on the Summary sheet ("Pages read with no point"), never silent; a review signed before this card rule keeps its file byte for byte (builder's live walk, 6 Dec 2026) |
| `aim_review_ai_first` | AI-first CRS output (owner decision of 7 Dec 2026), behind CRS_AI_FIRST_ENABLED (off by default, recorded at sign-off as card rule `ai_first_output`): each AI line's own label, words, severity and grouping reach the sheets unchanged; code's checks (quote, clause not confirmed, table-only clause, readers differ, asks nothing, support doubt) become flags in the team note and at sign-off, never edits or removals; a signed review keeps its bytes |
| `aim_review_to_confirm` | The points a general review used to hide, shown and labelled (owner, "goals first", 6 Dec 2026): a cited standard not held is listed on every file's first sheet ("Cited by the paper, not held, not checked"), not counted as a point, and checked with engineering knowledge instead; each point the AI alone read as not applying or as met (no value compared by code) is one confirmation for the engineer with the AI's reason, never in a contractor's or client's file until accepted; a review signed before this rule is unchanged |
| `aim_review_held_quality` | The CRS on held-rule points (owner order of 7 Dec 2026), code only at read time under one card rule: a finding about the paper's words whose quote stands on a page reading that may be garbled is labelled and held for the engineer (never issued until decided; counted with the points waiting), a garbled standard name is listed as "a standard name on page N is not readable", and a held-clause finding that shares no subject word with its checklist item is read as engineering judgment (the clause only in the team note); a review signed before it is unchanged |
| `aim_review_face` | The face of a file on the Reviews list and the dashboard: newest signed review, else newest on Claude, else newest; each row's engine words (26 Nov 2026) |
| `aim_review_learner` | The learner v1 (switch off): a comment an engineer rejected before on the same rule and kind of paper moves to the team-only Rejected before section with its note (26 Nov 2026) |
| `aim_review_dashboard` | The Review dashboard's counts with the general reviews in them: each paper's NEWEST review, whichever method made it, is the one counted; a general review is signed off, changed since sign-off or not signed (the sign-off record), a signed one is done, not awaiting; only for a paper the caller may read; read only (order 14) |
| `aim_review.unread` | Which pages of the paper were NOT read, said plainly (#1905): a page counts as read only when text or a picture reading came back; pages waiting for picture reading are read first with the app's own local recognition (a few at a time), a Word file's pictures with no stored reading are named; the run record keeps codes only, the page and the team file say it in words (order 14) |
| `aim_review.drawing_pages` | What of a DRAWING was read (update 13): for a paper recorded as a drawing before the review, a page with a text layer and a title block (or drawn over a quarter of the page) is reviewed on its text and named "picture part not read"; a page under 50 characters is picture only; any other kind is untouched (order 14) |
| `aim_review.roles` | The nine-role read record on the general review (with AIM_U13_ENABLED, off; no new switch; owner order 15 Nov 2026, built on the general method by lead-4 26 Nov): nine rows per run, one call row and per-document read rows written at the run's one way out from the request itself (the paper's pages by their marked text), a request holding the paper that does not declare it refused; each role's end state, calls, cost and counts (order 14) |
| `aim_review.missed` | Role 5 of the nine roles (with AIM_U13_ENABLED, off: the nine-role gate `updates.nine_roles`): after the judge, the checklist asks once more, under its own step `aim_checklist_missed` (its own USD 5 line), only the items the judge left not judged, through the judge's own step; an answered line takes the old line's place with a team-file code note; the checklist-before-the-judge order unchanged (lead-4, 26 Nov 2026) |
| `picture_stage` | Picture reading as an UPLOAD-WORKER stage, never inside a review (#1905): a page with no text after local recognition is transcribed once from its picture by Claude (through `reasoning_provider` -> `reader_transport`, its caps and the gate's approved list, behind the page-image reader's own engine setting) and stored as recognised text, so chunks, search and the page ledger follow; every page looked at has a record (read, no text, failed, refused, capped) and a failed reading is said, never counted as read |
| `aim_review_runs` | General reviews in the Review page's run list and batch counts: a general run is listed beside the earlier reviews, newest first, with its own numbers (points reviewed, comments sent, confirmations when counted), only for a paper the caller may read; it has no earlier-method tiers (order 14) |
| `aim_review_measured` | The measured score of a paper kind (found of 10 on planted test copies, target 7) worded for the results page and the file; reads `reference/general_review_measured.json`; a kind below target says "below target", an unmeasured kind says so (order 14) |
| `aim_review_local_view` | What the page and the file say about the model that made a general review: a local run names the model its own calls recorded and says "local model, not yet scored" in place of the Claude-measured score (planner 25 Nov 2026) |
| `aim_review_card` | The general review's comment card: class and basis decided by code (Must fix / Check a value / Missing information / Clarification question / Recommendation / Please confirm; a signed review keeps its four), a short title, and paper says / rule says / we ask / applies to as fields (order 14) |
| `aim_review_live` | The live review centre's one read, in any run state: the job's own steps, the run's record so far, how each page of the paper stands in the library, the documents shown before the start (unreadable ones counted, never named) and, once the run has ended, its findings by stage (read-only, no model, nothing simulated; W17) |
| `aim_review_pages` | Page by page for one general run: how each page was read, which comments came from it, and why a page was not understood (read-only, from the run record and the library; owner objective 7) |
| `aim_review_view` | The general review results page JSON, one assembly of a stored run that the page, the file and the check all read (order 14) |
| `aim_review_store` | The general review's storage: its runs, lines and saved checklists (`aim_runs`, `aim_lines`, `aim_checklists`), and `exclude`, which keeps a general run out of every old reader of `review_runs` (order 14) |
| `aim_round2` | CRS Round 2's link and plan: an earlier revision by superseded_by, by the same document number at an earlier revision, or the engineer's pick (read access checked); the plan's Round 2 sentence, the earlier paper on the list that leaves, its comments recorded at the start |
| `aim_round2_store` | CRS Round 2's stored record: one row per Round 2 run and one per earlier comment (pending at the start, its status at the end, never lost) |
| `aim_round2_sheet` | CRS Round 2 on the page, in the file (sheet "Round 2", the counts on the first sheet) and in the completeness check (page = database = rows = recorded at the start) |
| `aim_review_history` | A paper's review history, general and earlier, newest first (read only; earlier runs keep their own download routes; a paper outside the caller's scope has none) (order 14) |
| `aim_review.book_names` | A held book is never "not held": the AI's needed names resolved by the identifier in the name (the app's own lookup); the paper's own citations never cut; the last review's equipment type for the plan (order 14) |
| `aim_review.book_owner` | Which held company standards nobody cites: a held company-role book of a family that neither the paper nor its contract cites is said to the AI, the plan and the CRS basis line as reference practice only; nothing removed (7 Dec 2026) |
| `aim_review.book_judgement` | Does a held company standard govern this paper: in S1's own request the AI judges each held company standard on the run's list governing or reference practice only, with a quote of the paper; code checks the quote on the paper and that the book is held; a quote not found is "applicability to be confirmed"; marks only add to `book_owner`'s, per run, never saved (8 Dec 2026) |
| `aim_review.second_read` | The general review's second reader (S4c): a finding the AI alone decided is sent only when a blind second reader also finds a fault on a verified quote; else a Question with both readers' words (order 14) |
| `aim_review.round2` | CRS Round 2's step: after the general review of a new revision, each comment of the earlier revision's sheet is asked whether this revision addresses it; code decides closed (quote found by code; compared by code only on a code comparison, and only against a limit code itself read from a rule's verified words, `code_limit`, never the judge's numbers), still open or not checked with the reason |
| `aim_review.crs_editor` | The CRS editor pass, the model's side: the prompt (the rows only, no page of the paper; the model writes no words) and code's check of every grouping: a join only of rows with the identical set of fields that share a page (rows of different fields never; never a field 3 or more rows of the page hold, never rows with no field), within one class family, never a please-confirm row into a Recommendation, never a value compared by code; a move only out of a code-composed list of blank values into an asking row on its page of that exact field |
| `aim_review.host_model` | Claude through MCP: one more adapter of the model socket. A general review's steps are answered by a Claude app connected to this computer's MCP server instead of the Claude API; the app's own send gate is asked before a step's material is written; no socket, no API call, USD 0 (owner, 30 Nov 2026; `AIM_MCP_HOST_ENABLED`, off by default) |
| `aim_review.host_queue` | The file queue between a review run and the MCP server (`scripts/mcp_review_server.py`): standard library only, loaded by the server without the app's settings |
| `aim_review.places` | One line per place where a checklist item fails or is left open (at most six); a line held for the engineer as two different items never takes a real finding's place or slot |
| `claude_connection` | Is Claude connected to this computer: one plain sentence from the MCP switch, the queue's alive file and the status file of `scripts/mcp_host_supervisor.py` (which keeps one Claude host running, started by the launch agent of `scripts/mcp_host_launch_agent.py`); Connect / Disconnect only write or remove two files the supervisor watches (`GET /api/reviews/claude-connection`, `POST .../connect`, `POST .../disconnect`); being connected sends nothing; no socket, no database (owner, 30 Nov 2026) |
| `aim_review.items` | A value belongs to its equipment item: a line setting one item's value against another item's (both named items verified on their pages) is no finding, kept on All points, not sent (order 14) |
| `aim_review.always` | The general review's three always-on method items of every review: G1 cited standards, G2 internal consistency, G3 required entries (order 14) |
| `aim_review.scope_books` | Which rule books a contract may be checked against: only those its own verified scope names, or that it cites; a saved checklist resting on others is rebuilt (order 14) |
| `aim_review.answered` | The general review's whole-paper check (S4b, behind its switch, after the second reader): a comment whose claim (lacks, blank, only X) the paper contradicts on some page (a quote code finds there) stays a point, not sent (order 14) |
| `aim_review.answered_v0` | The way back of the whole-paper check: main 475adb91's S4b, used while AIM_U6B_ENABLED is off; its own-place rule is the shared one of `aim_review.answered` since 2 Dec 2026 (order 14) |
| `aim_review.support` | The general review's quote support reader (S4d, after the editor, on the connected Claude app lane only): does each sent line's quote show its claim; "not" is noted, retried once, and held for the engineer when the retry fails; it only marks or holds (2 Dec 2026) |
| `aim_review.updates` | The way back per live update: AIM_U6B_ENABLED, AIM_U7B_ENABLED, AIM_U8_ENABLED (default off); all three off, a review runs exactly as main 475adb91 (order 14) |
| `aim_review.disciplines` | Discipline reviewers of the judge (switch `AIM_DISCIPLINE_REVIEWERS_ENABLED`, off): mechanical and contract, routed in code by paper kind and equipment family from `reference/discipline_reviewers.json`; the same judge, the same whole paper and clause, with its own section and invented worked examples; the run records the reviewer (order 14) |
| `aim_review.code_numbers` | On the local model: code reads the numbers the judge did not give, only when the rule quote states one limit and the verified paper quote one value of the same quantity; the method's one comparison decides (order 14) |
| `aim_review.answer_schema` | The JSON answer shape of each model step, forced on the local engine (its `format`, set by `local_model._answer_shape`): the judge asks "numbers" on every item; code checks every answer as before (order 14) |
| `aim_review.retry` | The checklist retry on the local model: a cut answer is never used (asked again in halves; one item still cut is dropped); on Claude a cut is raised (order 14) |
| `aim_review.service_books` | Update 13 (switch off): the paper's declared SERVICE as a key for book choice, from reference/service_standards.json; the held books of that service join the review as required books on the shown list (order 14) |
| `aim_review.figure_pages` | A PDF paper's pages that hold a drawing, a diagram, a graph, a picture, equations or a scan: found locally, read as page pictures by the connected Claude app (MCP) |
| `aim_review.pid_pages` | In a review of a PDF paper: a drawing page's symbols and connections (`pid_graph`) given to the reviewer as a labelled code-made reading, never a verdict; a drawing's pages with no lines named "not read for connections"; a page's stored structured reading (`pid_reading`) given as a labelled reading with page and box |
| `aim_review.parts` | At a review's start: the paper's equations, text boxes and notes read by code, its pictures by the connected Claude app (MCP), added to their pages with a label; a quote from a picture read by AI is marked and never a verdict |
| `aim_review.pictures` | Page pictures in a review (owner, 26 Nov 2026, #1584 7188761254), behind its own switch, off: the paper's no-text pages read as pictures inside the run, under its gate and caps; the plan names those pages (order 14) |
| `aim_review.citing` | On the local model: a kept checklist item's clause must hold its rule quote (else cited to the one clause that does, or treated as a quote not found); why a quote was not found, counted on the page and the sheet (order 14) |
| `aim_review.attack_local` | On the local model: every checklist item attacked in small calls, one short bounded verdict each (keep, remove, fix), a cut answer asked again in halves; nothing lost, each item not attacked counted (order 14) |
| `aim_review.mcp_sizes` | The sizes of a review the connected Claude app (MCP, USD 0) answers: more of each rule book in more batches of the same size, the whole clause, every picture page, every place, more knowledge items; the Claude API and the local model keep theirs; every remaining cut stated in the run (restrictions inventory, 6 Dec 2026) |
| `aim_review.attack_parts` | On the MCP lane: a big checklist's attack asked once per material batch with that batch's items, the answers joined; a failed part counted (6 Dec 2026) |
| `aim_review.clause_text` | The clause text the judge is given with each held item: a window around the rule quote (Claude API, local model), the whole clause on the MCP lane (6 Dec 2026) |
| `aim_review.carried` | Which paper carries a knowledge item: an item another kind of paper states is set aside on the checklist as "for <kind> paper", not checked on this paper (order 14) |
| `aim_review.contract_code` | A contract's own code checks and the fixed contract checklist: precedence against the list of Schedules and the package, defined terms in another form, the line shapes ("Not met, proven by code" only from verified quotes) and the one hook into the general review (order 14, builder C) |
| `aim_review.calc_flags` | AI-first numbers (owner, 7 Dec 2026; AIM_AI_FIRST_NUMBERS_ENABLED): calculations code makes from values it read itself (formula rows, contract figures, relations, cross-document compare by tag, a value beside a label, a direction from a limit word) kept as flags for the checking engineer: stored lines of their own, labelled, never sent, never changing an AI line, counted as their own not-issued reason; a signed review keeps its classes |
| `aim_review.derived` | Derived figures (AIM_DERIVED_FIGURES_ENABLED, on): the AI lists the figures the paper derives (inputs with page and quote, an expression in a fixed form, the stated result); code checks each quote and value on its page and calculates; agree = run record "checked by code" only; disagree = a Question waiting on Please confirm with both figures, never sent by itself; else "not checked: <reason>"; never Pass or Fail |
| `aim_review.derived_calc` | The derived-figures calculator: a hand-written parser of the fixed expression form (no eval), units through `claims.normalise`, interval arithmetic in SI with each printed figure's rounding (a whole number with no unit is exact), `days(end, start)`, `hundredfold` from the expression's structure, unit letter case as printed |
| `aim_review.contract_precedence` | The order of precedence decides: a contract comment that finds two ranked parts in conflict gets one sentence saying which part governs, from the paper's own list; a ranking the list contradicts gets the list's correction; a conflict the contract does not resolve (no list, or a part not ranked) is said to be unresolved (behind AIM_CONTRACT_PRECEDENCE_ENABLED, on, or AIM_U13_ENABLED; order 14, builder C; owner 2 Dec 2026) |
| `aim_review.contract_numbers` | The contract checks that compare the paper's own numbers: amount in words against figures and currency, start, end and duration dates, percentage splits, two values of one cap or rate, delay rate times days against the cap (order 14, builder C) |
| `aim_review.material` | The clause material the checklist build reads (each chosen book's rules, or the pages of a book with no stored rules), budgeted with every cut counted, and the batches S3 reads them in (order 14) |
| `aim_review.citations` | How a cited name is matched to a held book and said once: a held rule book's identifier as a whole token in the paper's text; a cited name that begins with a book's identifier (edition words left out); one key per standard for the not-held list (order 14) |
| `aim_review.fail_words` | The words of a failed check from code's comparison only, and THE one decision "Not met, proven by code" (a held rule's limit broken on verified quotes; never an open, provisional or contractor-filled value) (order 14) |
| `aim_review.layout` | A page printed as a form in two halves side by side is shown to the model as its left half, then its right half, under one page number; the quote check reads the stored page (order 14) |
| `aim_review.checklist` | The general review's checklist of a paper TYPE: S2 chooses books among the listed ones, S3 writes items from their clauses only (no paper), the attack by a stronger model (order 14) |
| `aim_review.editor` | The general review's S5 editor: it may only take a sent comment off the sheet (a repeat of the same place, or a claim the paper answers), every move checked by code (order 14) |
| `aim_review.faults` | A failed step is reported (D2, 26 Nov 2026): a read or check step of the general review that catches a fault so the review goes on adds one row to the run's calls ("<what> not applied: <class>", no model, no cost); the page and the team file say it under "Steps that did not run" (order 14) |
| `aim_review.division_cites` | The design code's division, checked by code (update 14, behind the update switch): a paper that declares one DIVISION of a standard as its design code and cites a clause of another division of the same standard (and section) gets one Question per other division, both quotes lines of the paper; sections and parts are complementary and never compared; a division the paper says is not used is no citation (order 14, row 4) |
| `aim_review.asks` | The general review's last code step: a Question on a stated value whose comment asks the vendor nothing (no request, no named gap) is kept on All points with the note no_ask and never sent; it only marks, after every AI step, so nothing sent to Claude changes (order 14) |
| `aim_review.references` | Reference papers of a contract review: a Schedule the paper cites that exactly ONE held contract paper is (by the contract code's own part headings, never a name guess) is listed before the start and read, not as a rule book; the open questions that name it are checked against it instead of asked, every quote verified on the part's page; sent only through the same gates as any contract (order 14) |
| `aim_review.contract_package` | A contract paper's rule books by its SUBJECT and its own package as context (owner, 2 Dec 2026; CONTRACT_PACKAGE_CONTEXT_ENABLED, on, the way back): a commercial contract paper keeps only the books it cites, a technical one (equipment named, or an equipment-design book cited) loses the kind's pool; the general terms, the parts it names and the clarifications issued (an approved correspondence record, else an issued or answered title or first-page heading; never a request) of its package (same merged file, same recorded project) are listed before the start as reference papers (readable only, never blocked, at most 6; the rest counted with their boundary) and read for its open questions, never as rule books (order 14) |
| `aim_review.contract_reqs` | The project contract and its specifications as a requirement source of a CONTRACTOR paper's general review (owner's goal 1, 6 Dec 2026; CONTRACT_REQUIREMENTS_ENABLED, on, the way back): the contract-document or specification parts the paper cites, that name its recorded equipment tag, of that contract package (same merged file, same recorded project) that are technical and about its equipment type, are listed before the start (parts that apply by subject alone are not looked for yet, said once in the plan and the record) (readable only, never blocked; at most 6 on the Claude API and the local model, every part that applies within the lane's sizes, measured on the text the run reads, on the connected Claude app; every cut said as N of M; a run whose type differs from the plan's says so); the parts on the run's list are read by the checklist step (type facts only, quotes verified on the part's page), judged with the checklist, labelled "contract requirement" with part, page and clause, never saved with the type's checklist; a part not on the list is never sent and is counted |
| `aim_review.contract_subject` | Is a contract paper commercial or technical (review B of #2065): its title first, then its first heading lines, then its body; a commercial word in a title or heading wins over any equipment word; a technical word or an equipment type makes it technical; the body counts only when neither decides (order 14) |
| `aim_review.engine` | The general review's run and its model: Claude through the one lane (carrying -> metered -> transport, inside the run's spend and review context), the fake model for tests (order 14) |
| `aim_review.fake` | The general review's fake model (tests and the dry run): no network, fixed answers built from the prompt (order 14) |
| `aim_review.focused` | The focused general review (7 Dec 2026; AIM_FOCUSED_REVIEW_ENABLED): writer, checking engineer and resolution over the whole paper after the checklist; code only verifies quotes, clauses and numbers; lines in the existing shape |
| `aim_review.listed_papers` | The other papers on the list shown before the start (7 Dec 2026; AIM_LISTED_PAPERS_ENABLED): every non-rule-book document on the stored list read, asked of the unchanged send gate, its pages about the paper's tag or equipment type given to the focused writer and checking engineer; a comment resting on one cites it with a quote code finds; each recorded as used or "listed, not used: <reason>" |
| `aim_review.focused_prompts` | The three generic prompts of the focused general review (writer, checking engineer, resolution) |
| `aim_review.comment_bar` | The comment bar (7 Dec 2026; AIM_COMMENT_BAR_ENABLED): the AI's class of each focused-review comment; an observation (no defect found, owner's own setting, editorial, not raised) is labelled and kept on All points, never a Comments row, never deleted; a line with no verified quote is only labelled and stays sendable |
| `aim_review.focused_basis` | The focused review's basis and sweep checks: a reference-practice-only basis flagged and re-based on a governing clause; every generic check of the checking engineer reported or a failed step |
| `aim_review.clause_place` | A focused-review line's clause is shown only when the library's stored rule record (`standard_requirements`) confirms it: the rule words in one stored clause, cited as that clause or a parent of it; page text never proves a clause |
| `aim_review.local_model` | The general review on the LOCAL model (Local only): the same ask() contract through `model_transport` only (never the Claude lane), USD 0, a prompt that does not fit is never sent and a cut one never used; `readiness` refuses to start while another large local model is loaded, a heavy job holds the machine or memory is short (planner 25 Nov 2026) |
| `aim_review.model_socket` | The general review's ONE model socket: the ask() interface and its adapters (Claude, local, and a refused slot for an OpenAI-compatible endpoint, not approved by the owner, no network code); the guards that decide which model may be chosen (planner 25 Nov 2026) |
| `aim_review.budget` | The size profile of a general review run: a run on the local model reads smaller paper windows, clause batches and judge batches; a Claude run keeps the method's own sizes (planner 25 Nov 2026) |
| `aim_review.library` | The general review's library metadata (governing and method books, rule labels, citations) and the plan-time book list (`candidates`); reads only (order 14) |
| `aim_review.parallel` | The general review's judge calls side by side: at most N in flight, each counted on the run meter before it starts, results by position (order 14) |
| `aim_review.paper` | The paper the general review reads: its stored pages (text, else OCR) and its page windows (order 14) |
| `aim_review.prompts` | The general review's task texts and the request-shape check run before every send (order 14) |
| `aim_review.steps` | The general review's S1 identify and S4 judge by page windows; `_decide`: code verifies every quote and compares every number (order 14) |
| `aim_review.clause_flag` | The clause a line cites, checked by code: `keep_clause_if_found` (blanks it with the switch off, keeps and flags it with AI-first on) and `table_only` (a clause number found in the book only as a figure in a table; used only to flag) |
| `aim_review.verify` | The general review's quote check and number comparison, through `numparse` and the app's unit code (no second reader) (order 14) |
| `review_shown` | The list a review run was started with (the documents the screen showed would leave): a cited specification that is not the paper is sent only if the run's stored list names it; ids only |
| `review_progress` | #1494: the progress block of a running review (pages, elapsed, stall) from the jobs row; read-only, behind a switch |
| `review_recovery` | Put back, or cancel, the review jobs a dead process left running; at startup every claim of another process (order 231) |
| `review_audit` | One local AUDIT.md + AUDIT.json per finished review (pages, standards, rules, AI use, gates, CRS), behind REVIEW_AUDIT_REPORT_ENABLED (#1525) |
| `deferred_pass` | Step 6 - a Pass on a 'By Contractor'/TBA value (owner D2 = Query), one test for the bench and the audit |
| `review_trace` | Show what each step of a finished review produced (REVIEW_DEBUG console and per-run log, #791) |
| `risks` | Typed EPC risk register, kept separate from evidence-backed findings |
| `row_noise` | Page furniture and fragments that are not fields (#193 plan B4, item 3) |
| `page_reason_words` | Plain words for why a datasheet page gave no value (the stored page reason); the engine counts kept apart as detail (order 124 item 9) |
| `rule_trust` | Decide when an AI-compiled rule may be used: tier, family proof, second check, audit sample, trust labels |
| `rule_eval` | Table and formula rules, evaluated in code (owner order 2026-09-26, 2a + 2b) |
| `schemas` | Typed response models |
| `scope_ledger` | Every requirement in a review's scope ends in exactly ONE state, with a reason (#677) |
| `scope_quote` | A division's scope reading counts only when its quote is one real sentence (order 242.2) |
| `scores` | Scores that know which scale they are on |
| `search` | Hybrid retrieval: FTS5 + dense vectors, fused with RRF, then reranked |
| `clause_support` | Orders 180: a sentence that states no requirement is never a supporting clause; one naming a service the sheet does not state is held |
| `equipment_subtype` | Orders 180.1 item 5: a standard that governs one pump, compressor or exchanger type is required only when the sheet states that type; unstated is asked of the engineer, never "missing" |
| `standard_judgment` | Orders 180.1 item 6: a cited standard the run judged not applicable to the equipment is held for the engineer in the review run (not selected, so not compared or listed as support there) |
| `sentence_guard` | Where a sentence does NOT end |
| `service_scope` | Service-condition scope (#638, #677): a requirement that applies only in a service the submittal says it is NO |
| `sheet_page` | #967 item 5: the Sheet's datasheet page with every card's value underlined on it by the server (one router route; ids and states only in the URL) |
| `standard_clause_page` | The standard and page of the clause a checklist item cites, from the run's applicable standards; not located is said, never guessed (order 225) |
| `standard_labels` | How a review names its standards: library file name, recorded number and title |
| `slot_options` | #882: a heading over options that each have a drawn slot is filed as "<heading> - <option>", not as the heading's value and a fragment |
| `standard_ids` | ONE matcher for standard identifiers (W3, #452; audit A02, A03) |
| `standards` | The Standards Library: clause hierarchy, atomic requirements, revisions |
| `standards_acquisition` | Standards beyond the client's own: WHERE to get a missing one, and a record of getting it |
| `standards_inventory` | Standards inventory (B5 part 2): family, edition/revision, licence status, cover-page backfill, and which stan |
| `stated_value` | Order 124 item 9: a long stated value is quoted in a finding's text as a marked excerpt ending " …", never a raw table chunk; verdicts still use the whole value |
| `statement_asks` | Orders 180.1 item 2: a plain statement paired with a blank field supports the row only if it asks the sheet to state something |
| `subject_pairing` | Pairing rule 7: a requirement pairs with a datasheet field only when its subject is the same quantity (off by default) |
| `states` | Document lifecycle state machine |
| `stored_paths` | A stored file's path, relative to `data_dir`, resolved on read (order 121 C) |
| `structured_search` | Small, scope-aware search over EPC workflow records |
| `submittal_fill` | Order 206.1: a contractor datasheet's empty title and equipment type filled from its own heading (the line that says DATA SHEET), at READY and again when its review starts |
| `subject_scope` | What a requirement is ABOUT, and whether it applies to this submittal (#453) |
| `submittal_review` | Schema and scoped read paths for the AI submittal review workflow |
| `symbols` | Repair glyphs an old PDF's symbol font extracted as the wrong character |
| `synthesis` | Stage 3 and stage 4: the consolidated summary, and the advisory recommendation |
| `unit_case` | The units whose case is their meaning (mPa and MPa): the one home of that rule (#1618) |
| `time_units` | The time rows of the one unit table: hours, minutes, seconds, milliseconds, days (#896) |
| `rate_units` | The flow-rate rows of the one unit table: kg/s, t/h, l/min, m3/s and their kin, exact factors only (#1290) |
| `read_elsewhere` | A checklist row MISSING for one equipment tag, while the field was read for another tag, becomes an engineer check that says where the value was read, never "not read" (order 307.1) |
| `table_gate` | Which requirements a review may check (#598) |
| `tables` | Structured rows and columns for chunks already identified as tables |
| `table_consistency` | #531: a numeric table checked against itself (overlapping or gapped bands, a Total that is not the sum, a column that is not its own declared formula); findings are cited questions for the engineer, never "consistent" |
| `telemetry` | Measured rates and latencies, persisted |
| `understanding` | B6C: question understanding - structured, deterministic, retrieval-only |
| `upload` | Step 1 - streaming PDF upload |
| `upload_sessions` | A large upload's parts on disk under the upload folder (never the database): each part checked by its SHA-256, read in order as one stream into `upload.ingest`, removed when cancelled or untouched for 24 h (owner order of 2 Dec 2026) |
| `merged_detect` | Decides whether one stored PDF is several documents combined and plans its parts: file-name bookmarks from page 1 split by themselves; "Page N of M" restarts and other bookmarks are only an offer; "Sheet N of M" never counts; pure, no database (WP008) |
| `merged_dedupe` | Finds a part of a merged PDF the library already holds in other bytes: the same page count and every page with words the same; at least half the same is noted as a possible new revision and read in; picture-only pages never match (WP008) |
| `merged_split` | Splits a merged PDF into its documents in the ingest worker: automatically only for file-name bookmarks covering every page from page 1, otherwise an offer a person may accept; each part copied page for page and read in through the normal upload, linked with its parent's grants in the same transaction, with its parent's role; the merged file kept, not indexed; resumable (WP008) |
| `contract_part_names` | Finds a contract part's name from its first pages: schedule letter or number, attachment or appendix number, title, document number and revision, as printed; running headers and contents pages ignored, one-letter OCR slips tolerated, nothing printed gives nothing; dry-run and apply (through `document_names.rename`, history "the name finder", never over a hand-set name) for `scripts/contract_part_names.py`; the split uses it for new parts (action 4) |
| `paper_issuer` | THE one decision of who issued a paper: a contract part (confirmed kind, contract-document role, split from a contract file, stored contract kind, or a schedule / annexure label read by `contract_part_names`), read by the page header, the review's kind and the named-paper step; a company-issued paper (a contract part, a company standard or a specification) is answered as "Contract gap for <the company name the CRS prints>", never "Contractor to ...", and has no contractor copy (second reviewer, 2 Dec 2026) |
| `role_suggestion_guard` | A part of a contract is never suggested as a contractor submittal (owner's correction C.5, 6 Dec 2026): where a role is suggested (the evidence written after a file is read in, the evidence served to the screens, the one-click groups of role-less papers), a paper `paper_issuer` reads as a part of a contract, or whose decided kind is a contract, is suggested as a contract document with the reason; a confirmed kind or a recorded role is never overruled; nothing written |
| `merged_names` | Names each document split off a merged PDF from its own first page (document number, revision, title) with the app's general title-block readers; a file-name bookmark wins; otherwise "Part N - merged pages X-Y"; short, file-name safe, never twice the same (WP008) |
| `document_names` | The one home of a document's SHOWN name (WP011): `documents.display_name` (NULL = the automatic name), the resolver `shown`/`shown_sql`/`shown_by_ids`, validation, and `rename` with its append-only `document_name_history` (who, when, old name); display only, never identity, index, grants or citations |
| `document_register` | The document register's reader (owner, 2 Dec 2026): number (EPC and correspondence shapes, a Document No. line), title, revision, type (the client's groups read from the local file, the kind list, Contract, Standard, Correspondence, P&ID; Unknown allowed), discipline, originator, status and date from the file name and first page, each with where it was read or why not; never invented; the twelve type buttons |
| `document_register_store` | The document register's store: fills only empty fields a person has not set, `document_field_history` (append-only: old value, new value, who, when) for the reader's writes and an engineer's corrections, and the revision links of one number through `superseded_by` (`aim_round2` order; an unorderable code never linked; a person's or the standards screen's link never changed) |
| `document_register_list` | The document register's list and its type buttons from ONE set of rows (the person's readable documents, the column and team filters): a button's count is the number of rows its list holds, a team filter's hidden documents said on the button; sorted, filtered and paged on the server |
| `merged_state` | Where a merged PDF's split stands, in one place: which splits run now (switch on, no error, accepted or not yet read in), which files every count leaves out, when an offer is shown (five parts or more), accept, stop and give up (WP008) |
| `merged_view` | What the screens are told about a merged PDF and its parts: counts, and where a part's pages sit in the merged file; never names a document the caller may not read (WP008) |
| `vector_store` | The dense-search vector store: ONE interface, two EXACT backends |
| `vectorcache` | The exact numpy backend of the vector store: one memory-mapped matrix |
| `vision_reader` | Read a contractor datasheet into facts |
| `warmup` | Background warm-up at startup: models and acronym maps, off the request path |
| `fact_api` | POST /api/reviews/facts/{id}/confirm - an engineer confirms one datasheet value (#473) |
| `watch_api` | GET /api/watch/status - what the watched drop folder is doing |
| `watcher` | Watched-folder auto-ingest |
| `web_standards` | Owner order 2d-2: for a standard the submittal CITES but the library does NOT HOLD, an OPTIONAL check against |
| `standards_web_search` | Online search for rule books we do not hold (owner, 17 Nov 2026, #1584; off by default): after an AI review, the public name of each rule book not held (rebuilt by code) to Claude's web search through `agent_claude`, metered with the search fee; the answer stored per run and shown as "not verified" on the page and the CRS sheet "Rule books not held", never a rule or verdict input |
| `standards_web_search_money` | The online search's money: holds left open by an ended process closed, its cost added to the run's own |
| `work_budget` | A hard work budget for a request that can grow with the library (#606) |
| `workbook` | Read an xlsx into sheets for a read-only preview. Standard library only |
| `word_flow` | #1473: a Word file read as `docx_reader` pages for the datasheet fact reader (PAGE_READ_BY_READING_ENABLED) |
| `word_pages` | What a reviewer is told about a Word file's pages, tables and pictures: real page, partial, or the section heading (WORD_PAGE_MARKERS_ENABLED) |
| `word_pictures` | A Word file's pictures read by the local OCR engine, stored per file; no Claude lane, no reader model (WORD_PAGE_MARKERS_ENABLED) |
| `picture_sources` | A stored picture reading as numbered, citable sources (6 Dec 2026): cut at line ends into pieces, each opening with its label and "AI reading of the picture, to be checked", `ai_reading` set; one implementation for chat (`chat_tools`), the agentic loop (`agentic_rag`: chat's investigation cites it, a technical query holds it as labelled context), the attachment material and the comparison |
| `page_pictures` | The picture of a page, or of one part of a 2 x 2 or 3 x 3 grid drawn larger, for a chat answer: drawn locally under the PDF guard, sends nothing itself; used by the one-paper `look_at_page` (`chat_tools`) and the investigation's `look_at_page` (`agentic_rag`, the connected Claude app only, after the send gate); says "AI visual reading, not verified against text" |
| `word_render` | A Word file's pages drawn like a PDF's (6 Dec 2026): the .docx converted to PDF once per checksum (`vector_convert.docx_to_pdf`, local LibreOffice), cached in `word_pdf/`; the quote decides the page, else the stored page with a plain note. Way-back switch `word_page_pictures_enabled` |
| `vector_convert` | An EMF/WMF picture of a Word file turned into a PNG by the local LibreOffice program (one child process, private folder, time limit); none found or a failure says "not readable", never silent |
| `table_parts` | A document's tables read row by row with their header cells and page, and its formulas with the meaning of their variables, stored in `document_parts` at ingestion and searched by `part_search` as "table row, page N" / "formula, page N"; a scanned page's tables are listed as not read; never folded into the text index |

## Target structure (planner order 71c on #692; the design for #736)

The table above is where each job lives **today**. This is where it is going. It is reached step by step
on the Mac: each move is one PR with before/after proof (review moves need the T2 proof on the 7
invented sheets, order 64), never one big-bang move.

```
backend/app/
  api/          one router file per area: documents, review, crs, chat, analysis, auth, admin, watch
                (main.py keeps only app setup; today it holds most of the 168 operations)
  review/       reader, facts, applicability, comparison, crs   (_extract_facts and _run_comparison split here)
  knowledge/    standards library, clause index, reference graph (layer 4, the OKF idea)
  chat/         answer, summary, prompts
  ai/           model clients, Claude gate, spend guard, the one JSON parser (#455)
  core/         config, security, database, logging, jobs
  schemas/      request and response models
backend/tests/  same folders as app/, one test file per module
frontend/src/
  features/     one folder per screen area: review, documents, chat, analysis, admin
  shared/       buttons, layout, hooks
  api/          one client file per area (today api/client.ts is one file)
docs/           architecture (this map), decisions, security, runbooks
scripts/        dev and ops tools only; never scratch
```

PR #1065 (#1064) tags the API description by these same areas, plus `standards` and `management`,
which are areas of their own today.

**Rules.**
- No file over 800 lines and no function over 80 lines. `scripts/quality_ratchet.py check` (CI) fails a
  NEW backend file or function over the limit, and a listed one that grows. Today's long ones are
  listed in `eval/quality/long_code.json` (34 files, 99 functions on 17 Oct 2026) and may only shrink:
  after a split, `python scripts/quality_ratchet.py record-long-code` moves the bar down in the same PR.
- `ruff format`, file by file (order 79d): `scripts/quality_ratchet.py format-check` (CI, pull requests)
  fails a NEW Python file that is not formatted, and a changed one that moves further from the formatter.
  An untidy file is never reformatted whole; the lines a PR touches are. Code a split moves into a new module (80% or more
  of its lines deleted elsewhere in the same PR) keeps its formatting, so the move stays verbatim.
- One module per job, no copies (the known duplicates above are debts with a date).
- Tests mirror the app folders.
- Scratch and proof output never live inside the repo.

**Order on the Mac, week 1:** `api/` first (no logic change, lowest risk), then `core/` and `ai/`, then
`review/` (T2 proof per move), then the frontend `api/` and `features/`.
| `rule_equipment_scope` | Which equipment type a stored rule is written for, read from its own clause wording or heading chain with quote, page and method; unknown stays unknown |
