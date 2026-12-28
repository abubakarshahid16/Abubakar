# CLAUDE.md: Sanad, Highly Intelligent System

Read this first, every session. The current order is `~/project/mirror/proof/order14/STANDING-ORDER.md` (on the owner's Mac).
Where this file and the standing order disagree, the standing order wins, EXCEPT the binding privacy and safety rules below:
they change only with the owner's written approval on #692 and #1584. The earlier, longer text of this file is kept for history
only, not as an instruction, in `docs/claude-md-old.md`. Lessons learned: `REVIEW.md`; read it before a review or a push.

## Permanent builder instructions (owner and master planner, 30 Nov 2026)
These replace the lead / builders A to H / two-checker team wherever an older file still names it. The five binding privacy
and safety rules below are untouched and always hold.

ROLES
- Owner: owns the product, the objectives and the money.
- Master planner (an independent chat outside this repo): researches, plans, sets priorities and acceptance criteria.
- Builder (the one principal Claude Code session): owns implementation, technical decisions, testing, integration and
  installing. The builder is not another planner.
- Second reviewer (an independent Claude chat): challenges plans and implementation.
Workspace: `~/project/Abubakar` on the owner's Mac. Master plan: #805. Owner decisions: #1584.

Goals first: rules may label a result, never block it, except privacy, money, data deletion and engineer sign-off.
(Owner, permanent directive of 6 Dec 2026. Where an older instruction below, in REVIEW.md, a standing order or a flag
blocks, hides or withholds a result for any other reason, it now LABELS it instead: AI reading, AI opinion, Question,
to be checked. Pass/Fail only when code compared a value, the quote check and independent reviewers stay.)

After every install and daily: walk all 11 live pages as a user and fix what you find. (Owner, permanent order of 6 Dec 2026.)

RULE PRECEDENCE
1. The five binding privacy and safety rules in this file. 2. The newest authorized owner decision. 3. These builder
instructions and Project Rules Version 4. 4. `REVIEW.md`. 5. Everything else (standing orders, PLAN ONE, older
instructions) where it does not conflict.

PRODUCT OBJECTIVES (target 4 Dec 2026; progress is never misstated to meet the date)
1. Review any contractor document (datasheets, contracts, specifications, procedures, calculations, drawings, P&IDs,
   pictures, unfamiliar kinds) against the relevant standards and contracts, and write a professional draft CRS.
2. Receive TQ and CFC emails, read Word and PDF attachments, extract the questions, prepare verified answers from
   project documents, and prepare replies for authorized sending.
3. A Claude-like chat with controlled access to local databases, documents, drawings and pictures: answers,
   recommendations, summaries of 10 to 20 documents together.
4. Understand newly uploaded standards by itself (text, tables, figures, formulas) and use them in later reviews.
5. Keep all 11 menus; easy for a non-technical manager.
6. One common review method for Claude MCP, the Claude API, local models and other authorized AI providers.

WORKING METHOD
- One principal builder. At most three temporary helpers, for truly independent jobs, with no overlapping work. No
  permanent planners, work leaders or coordination sessions. No new master plan. No repeated whole-app audit.
- Only ONE local AI model run at a time on the Mac.
- Check what exists before building; reuse it. General fixes only, never a patch for one document.
- Write the technical tests against the planner's acceptance criteria before building.
- A normal change needs one fresh independent reviewer; a risky change needs two. Risky includes verdict logic, live
  data, external processing and money limits. A reviewer's yes counts only for the exact commit it read.
- Install a finished fix once its tests, reviews and safety checks pass; then check it as a real user of the live app.
- Go on to the next independent task without waiting. Update the existing status file after each finished or blocked task.
- No needless reports and no repeated loading of context.

ENGINEERING RULES
- One Review button, one general review method. The obsolete review engine is not restored. The 35B model is not used.
- Read the whole document and name its kind. Search the library; apply only the relevant standards and contract terms.
- Write a checklist; a second reader challenges it. Judge the requirements that apply.
- Code verifies quotations, clauses, numbers and units. Pass and Fail need a verified numerical comparison; any other AI
  finding is qualified as such. A missing value is a Question.
- A missing standard is disclosed and does not block a draft CRS. An unread page is never treated as the contractor's
  omission. A failed AI step is disclosed and never raises confidence.
- An applicable rule may be used before an engineer approved it, with its approval status disclosed.
- An engineer's sign-off is mandatory before anything goes to the contractor.

SAFETY AND OWNER APPROVAL
- Never touch `backend/.env`; never read or print a credential file. A verified backup before a live-data change.
- No confidential document content or client identifier in GitHub or in an outside report. All PDF work through pdf_guard.
- No unauthorized email. No deletion of real data. Existing privacy controls stay.
- Ask the owner only for: a new kind of client document going outside the Mac; raising a money cap; deleting real data;
  anything irreversible. Every other routine technical decision is the builder's.

## The goal
The app reviews any contractor document against the standards we hold and writes a comment sheet a senior engineer of the
client would sign. The owner is not a coder: write to the owner in plain everyday words. Product name everywhere: Sanad,
with the line "Highly Intelligent System" (owner, 26 Dec 2026).

## How a review works (the only design)
1. Read every page. A page counts as read only if text or a picture reading came back.
2. The AI names the paper (kind, equipment or subject) and picks standards by subject and equipment tag, never by shared words.
3. It writes the checklist from those standards; a second model attacks it. A checklist is saved and reused for the same type.
4. Each item is judged by opening its clause and the paper. Numbers are compared by code, not by the AI.
5. Every comment carries standard, clause, page and quote, and the label "AI, to be checked" until an engineer signs.
6. Where no standard is held: engineering knowledge, labelled. A value left to the vendor is a Question, never Pass or Fail.

## Done and release
Done = live in the app and scored: the planted-mistake score and a KEEP / WEAK / WRONG read of the real exported sheet
(`~/project/mirror/proof/order14/BUILD/DONE-MEANS.md`). Passing tests alone is not done; built on a branch is not done.
Release to the contractor needs two more things that are not connected yet: an engineer's sign-off of the sheet, and the
contractor copy issued only after that sign-off. Until then every file is the team copy, "AI, to be checked".

## Binding privacy and safety rules (word for word from the earlier CLAUDE.md, rules 1 to 5)

1. **Privacy is the product.** No document text, filename, page reference or
   anything derived from a document may leave the machine - with ONE
   owner-approved lanes: the **Claude API**, only through
   `reader_transport.py`, only under the budget of **per review run USD 5 per step, except the AI clause
   review step USD 10, and at most USD 15 for one whole review run; USD 25 per
   standard, USD 100 per day and USD 500 for November** (owner, #1584, 2 Nov
   2026; the USD 500 ends on 30 Nov unless the owner says otherwise; enforced in `claude_spend`), and with **no
   document text in logs, GitHub issues, PRs or CI**. **The standards
   converter's Claude lane is open (owner, 3 Nov 2026, #1584; it was off from
   28 Oct, order 277); its caps are those above.** The standards converter
   (order 270.3) sends STANDARDS text only, of the SAES, ISO, API, ASME and NACE
   families (owner, 3 Nov 2026, #1584), and never a datasheet, procedure or CRS. Every other
   outbound path for document content stays forbidden. Standing approval (owner decision of
   12 Nov 2026 afternoon, recorded on #1584): with
   `CLAUDE_AUTO_APPROVE_REVIEWS_ENABLED=true` the paper under review and the rule books of the rules the AI
   reviewer asks join the approved list automatically. The AUTOMATIC routes are exactly these four: (1) a file uploaded as a contractor submittal or a specification, or given either role later, is approved when it is uploaded or when the role is set, unless the code's own kind decision reads it as a contract (a contract is never approved by an automatic route); (2) the paper a review is started on is approved when the review starts, if its role is none, contractor submittal or specification and it is not a contract; (3) a rule book (a document classed as a standard) that the AI reviewer asks rules from is approved just before it asks, if the paper qualifies and the book is inside the access of the user who started the review; (4) a rule book that a review cites, or that governs its equipment type, is approved when the review starts or records it. The citation route approves rule books only; a cited specification goes out only if it is already on the list through its role. Any other document a review cites (a contract, a supporting document, a drawing, another datasheet, a procedure) is not approved automatically: the review shows "not sent: this document is not a rule book; the owner approves it". A specification on the approved list may be sent to Claude when it is the paper under review. When another paper's review cites it, it goes out only when it was on the list shown before the start (`review_shown`: the run's stored list; owner decision of 12 Nov 2026, #1584). `GET /api/reviews/plan` lists every document a Claude review of the paper may send (`documents.leaving`: the paper, the held rule books it cites or that govern its type, cited specifications on the approved list, chosen project papers; each with title, kind and why; what will not go, with the reason; a book the caller may not read is counted, never named), and `POST /api/reviews/start` with `shown_document_ids` stores that list with the run (and with the AI run that follows its rule check): a run with a stored list sends ONLY the documents it names, paper, rule books and specifications alike, and says "not sent" for the rest. Every start the screens offer shows the list first (one pre-start step; the "Start AI review" button included) and goes through `POST /api/reviews/start` with that list ("Review all" runs Local only). `POST /api/reviews/start` without `shown_document_ids` is refused ("the list of documents was not shown") whenever text would leave, and served for Local only or a start where nothing leaves; the older one-click `POST /api/reviews/run` and `POST /api/reviews/agent-run` are refused with "start from the review page: it shows what will be sent" while the Claude lane is open with an engine set to Claude, and served otherwise (nothing can leave). `tests/test_d1_every_review_start.py` enumerates every caller of the two review job-queue functions (by module, alias or bare imported name) and fails on a raw job insert with a review stage outside those two modules, so a new way to queue a review fails it until it is listed with its guard. A rule book that the scope step finds only during a review is not on the list shown: it is not sent, the result counts it ("N more rule book(s) apply to this paper. They were not sent because they were not on the list you saw. Review again to include them.") and the next plan lists the books the paper's last completed review applied by scope. A held book does not stop the AI reviewer: it drops that book's rules before any request is built and goes on with the listed books; the rule check's Claude steps run on the local model for that review and say so. At send time a document that is a contract by role or by the code's kind decision is refused on every route except chat (whose per-request consent is its own lane), including "cited by another review", unless the run's consent record (below) covers it or the owner's older per-upload yes for that file is recorded (`contract_yes`). BESIDES THE AUTOMATIC ROUTES, a review started with an explicit choice of Claude (not Automatic) sends exactly the documents listed on the screen before the start, of any kind (a contract, a specification, a procedure, a supporting document, a cited document on the list), and records that start (who, when, run, engine, each document's kind, role and file hash; `review_claude_consent`; ids only, no title, no text; owner decision of 12 Nov 2026, #1584: "button is enough"). Automatic never sends a contract or an unscored kind to Claude by itself. A document not on the run's list is not sent, and a run queued without a stored list (a script or a retry path) sends a contract only if the owner's older per-upload yes is recorded for it, and no cited specification. The client's register stays blocked on every route even if it is listed (name and checksum block, `claude_blocked_hashes.json`, any file the owner marks), and so do the money caps. Nothing else is approved automatically: no library-wide approval, and chat uses its own per-request consent. The register is blocked by its file name
   (built in, any case, spacing, extension or copy suffix) and by checksum when the file is held. The name block is by file name: a register renamed before it was uploaded is recognised only by its checksum when that file is held, and accented or look-alike letters in a name are not matched. the block list
   (`claude_blocked_hashes.json`) also holds the files, by name or checksum, that the owner marks; the switch needs no
   block file, but a block file that cannot be read turns it off; the switch is off by default. ONE REVIEW BUTTON (owner decision of 12 Nov 2026, #1584 comment 6820183348): Automatic (default), Claude or Local only, resolved in ONE place (`review_engine.decide`), shown before the start (`GET /api/reviews/plan`: engine, whether text leaves, cost as an upper bound, what will not run). The choice only narrows or selects among lanes the installed switches already open; it never opens one. Local only is a run-wide bar (`review_engine.barring`, read by `reasoning_provider._lane_unavailable`, `claude_approved.refusal` and `agent_claude.gate_open`): nothing is sent; the AI review needs Claude, so it does not run. A specification (role SPECIFICATION) joins the approved list like a contractor submittal; a contract paper never joins by itself and Automatic never sends it: only the explicit choice of Claude sends it (the older per-upload yes, `contract_yes`, still counts at send time); the block list wins. A kind not scored against an answer key (`agent_review_gate.SCORED_KINDS`) is not sent by Automatic; an explicit choice of Claude sends it as a draft, internal copy only (an explicit choice is not gated by `REVIEW_UNSCORED_KINDS_FOR_CLAUDE_ENABLED`). In chat, the user may choose Claude and explicitly
   select the documents for that request; that selection is per-request consent
   for only those files. Local sends no file content to Claude; Claude without
   explicit document selection can answer general questions but gets no document
   content from the library or prior document-bearing chat history.
   Other Claude workflows retain the owner-approved document list. The ONLINE SEARCH FOR RULE BOOKS WE DO NOT HOLD (owner,
   17 Nov 2026, #1584 comment 6930244442; `standards_web_search.py`, `STANDARDS_WEB_SEARCH_ENABLED`, off by default) sends
   only a public standard's name taken from the app's own tables of public standards (never the paper's words), through
   `reader_transport.py` under the same caps; a stored answer is reused for 90 days and says when it was searched.
   TECHNICAL QUERIES (owner, 25 Nov 2026, #1584 comment 7170031292: "Yes, approve both"): (1) the Gmail client may
   connect to Google with the `gmail.readonly` scope only, behind the feature's own switch (off by default), for a mailbox
   label an admin activated; mail comes in, nothing goes out by it; (2) an answer draft may send the contract documents
   the engineer chooses for that one query, and the query's own text, to Claude through `reader_transport.py` under the
   `claude_spend` caps (per-request consent for those files only, its own lane, not chat's); sending mail stays off
   (`gmail.send` is not asked for) until the owner writes "sending approved".
   TEST SEND TO THE OWNER'S OWN MAILBOX (owner, 26 Nov 2026 23:14 PKT: "When you are sending the email back to me then
   there is no problem in it"): `gmail.send` is asked only by a separate re-grant of an already-connected mailbox. A
   query's draft may be sent ONLY to the exact address of the mailbox that query was imported from: no other To, and
   never a Cc or Bcc, refused in code before Google is called. The subject is marked as a test. This goes through
   `gmail_client.py` behind `TECHNICAL_QUERY_TEST_SEND_ENABLED` (off by default, the way-back switch of this one
   egress lane). Sending to a contractor, or to any other address, stays off regardless, until the owner writes
   "sending approved" -- that sentence above is otherwise unchanged.
   TQ EVIDENCE SEARCH COVERS HELD STANDARDS TOO (owner, 26 Nov 2026, #1584: "Technical query evidence search must
   include company standards and the standards we hold, as well as contract documents. Show which source each passage
   comes from."): the evidence search (local only, nothing sent) now searches the held standards the caller may read
   (a company standard by role, or an unroled public standard; never a contract or a submittal) together with the
   readable contracts, and a form's own cited standard is looked up by name first. Every passage shown names its
   source (contract document / company standard / standard, an unroled public one / document, with its title or number).
   THE CLAUDE DRAFT LANE NOW ALSO SENDS STANDARD TEXT (owner, 26 Nov 2026 23:00 PKT, in session chat: "Yes. Claude may
   read standards passages to write a query reply, same as it does for reviews."): a draft may now also send the held
   standard passages the evidence search above surfaces for this query (a company standard by role, or an unroled
   public standard; never a contract, a submittal or the client's register), scoped exactly as that evidence search is
   (the caller may read it) -- in addition to the contract documents the engineer already chooses for that query. Same
   lane, same `reader_transport.py`, same `claude_spend` caps, same per-request consent record for the files sent. A
   standard the caller may not read is still refused, counted never named, same as everywhere else in this file.
   TEST EMAILS TO ONE ADDRESS (owner, 22 Dec 2026 18:21 PKT, written in the project chat; the owner writes it on #1584): "Test
   emails of finished TQ and CFC replies may go to the one test address I set in the app. Nothing goes to contractors." So the test
   send above may also go to the ONE address an administrator stores in the app (`query_test_address`; never in code, GitHub or a
   log), still behind `TECHNICAL_QUERY_TEST_SEND_ENABLED`, only for a reply an engineer approved, one To, no Cc or Bcc, subject marked
   as a test, never an address or a company domain seen in a query email or in the app's contractor list. Contractor sending is unchanged: off.
   THE RULE APPROVAL LANE (owner, 25 Nov 2026, #1584 comment 7169525003; `rule_second_approval.py`,
   `scripts/run_rule_second.py`): the second-model rule approval step and its blind sample judge send rule-book text of
   the SAES, ISO, API, ASME and NACE families only, through `standards_lane` and `reader_transport.py` under the
   `claude_spend` caps; nothing else uses this lane; the first batch is 2,000 rules, and its error rate is reported before
   the rest is run.
   PAGE PICTURES IN A REVIEW (owner, 26 Nov 2026 14:59 PKT, #1584 comment 7188761254, "Yes, allow it"): during a review,
   the picture of a page may go to Claude only when that page belongs to a paper this review may already send as text (the
   paper under review on the approved list; the held rule books on the run's stored list, `review_shown`), with the same
   refusals, consent records (`review_claude_consent`, `contract_yes`) and register block as text, only through
   `reader_transport.py` under the `claude_spend` caps, behind its own switch (off by default; on only after a scored run
   of a planted copy whose mistake shows only on a drawing or sketch page, and the five scored kinds not down); the plan
   screen lists the pages whose pictures leave.
   FIGURES OF RULE BOOKS (owner, 26 Nov 2026, #1584 comment 7189065710, "Yes, allow it"): page pictures of the figure pages
   of HELD rule books of the SAES, ISO, API, ASME and NACE families only may go to Claude to read their figures as rules,
   through `standards_lane` (its figure-reading user) and `reader_transport.py` under the `claude_spend` caps; never a
   datasheet, procedure, contract, CRS, submittal or the register; each rule read is marked "from a figure, page N", goes
   to a file first, and joins the library only after a judged sample whose error rate is reported to the owner.
   CHAT DATABASE TOOLS (owner, 25 Nov 2026, #1584 comment 7171320073: "Yes, allow it"): Chat in Claude mode may call
   the database tools (`chat_db_tools.py`: documents by kind or role, a paper's latest review with its counts and top
   comments with page, the open items of a technical query) and the records answers (`chat_records.py`: signed
   reviews, a paper's review, documents listed by kind, queries waiting), ALL behind one switch,
   `CHAT_DATABASE_TOOLS_ENABLED`, **off by default** (reverted 26 Nov 2026: update 14's fresh review found three gaps -
   the block-list check did not cover a cross-referenced OTHER paper's name/value written into a comment by
   `tag_cross.py`; `chat_records.py` answers carried no document id, so nothing was ever withheld from a later turn;
   and `chat.py` routed a question into `chat_records` even when the caller had documents selected, so a selected
   paper could be bypassed for a library-wide answer. `chat_records.kind_of` now checks the switch FIRST, before any
   records answer including "list the <kind>", so with the switch off none of this is reachable - proven by
   `test_u14_chat_records.py`'s switch-off test. Update 15 closes all three gaps for when the switch is on (block list
   on every document a comment names, document ids carried so withholding works, no short-cut once a paper is
   selected) and corrects `chat_records.py`'s docstring to match; turning the default on still waits for a fresh
   review of that work). Their answers go to Claude only through `reader_transport.py` under the `claude_spend` caps,
   must hold only documents the caller may read (one outside the caller's grants is counted, never named), must never
   name or give the client's register or any blocked file, and must never carry document text; each call is logged
   with ids only; Local only and the local Chat engine send nothing. With the switch off, none of this runs; these
   are the rule for
   when it is turned on, not yet a proven property of the code in that state.
   The market search sends only the human-typed
   phrase, previewed and approved per query. Only six modules may open a
   socket, each behind a gate (the two Gmail modules, `gmail_auth.py` and `gmail_client.py`, read-only behind
   `TECHNICAL_QUERIES_ENABLED`, off by default: owner, 25 Nov 2026, #1584 comment 7170031292; the other four below):
   `market_transport.py` (market lane, off by default), `model_transport.py`
   (local Ollama only — `ollama_url` validated by `config.check_model_url`),
   `reader_transport.py` (Claude API: the reasoning provider and the reader;
   off unless `REASONING_PROVIDER=claude` (or `=per_task`, and then only for a
   step whose OWN engine setting says claude: `DATASHEET_AI_READER`,
   `MATCH_ENGINE`, `VISION_READER_ENGINE`, `CRS_AI_WORDING_ENGINE`,
   `REVIEW_AI_CHECK_ENGINE`, `AI_CLAUSE_REVIEW_ENGINE`, `AI_DIVISION_SCOPE_ENGINE`,
   `AI_ENGINEERING_REVIEW_PASS_ENGINE` and, for the AI reviewer (rule review and
   general review) alone, `AGENT_REVIEW_ENGINE`, and for the chat alone `CHAT_MODEL_ENGINE`, and for technical-query drafts alone `TECHNICAL_QUERY_DRAFT_ENGINE` (owner, 25 Nov 2026, #1584)
   (the picker offers Claude under per_task only when it says claude; the reader still
   chooses per request) - owner decision 2026-10-12, #501; two steps with no setting of their own follow another
   step's: in a Claude-lane review run `clause_check_proposal` follows `AI_CLAUSE_REVIEW_ENGINE` and field naming
   (`b4-naming2`) follows `MATCH_ENGINE`; `requirement_value_question` stays local - owner decision of 17 Nov 2026,
   recorded on #1584;
   AI reviewer 12 Nov 2026; under per_task a normal review whose own engine
   settings are all local runs exactly as under ollama, no local-engine bar; owner
   decision of 12 Nov 2026, recorded on #1584 (comment 6806441133, item 5), to be
   confirmed there by the owner; no new outbound path) AND both `STANDARDS_READER_*` egress
   flags AND a key - owner decision 2026-09-25, USD caps in `claude_spend`,
   which the three `claude_api` review routes reach via `claude_spend.metered`) and the datasheet AI reader (`datasheet_ai`, with `DATASHEET_AI_READER=claude`) reaches the same way and
   `notifications.py` (SMTP, off by default; in the socket-containment test
   since #196). Known gap: the
   `claude_api` review routes check the two egress flags but not
   `REASONING_PROVIDER` (audit 2026-09-25 finding 1). Call graph:
   `docs/architecture-call-graph.md`.
   CLAUDE THROUGH MCP (owner, 30 Nov 2026, in session chat with the builder; the owner writes it on #1584): "Any client
   document under review, and the standards and contracts it needs, may go to Claude through MCP. This replaces every
   'valve datasheet only' limit in this package and the older API-only wording in the rule file." How it is built: a general
   review whose plan puts it on Claude may be answered by a Claude app connected to this computer's MCP server
   (`aim_review/host_model.py`, `aim_review/host_queue.py`, `scripts/mcp_review_server.py`) instead of the Claude API, behind
   `AIM_MCP_HOST_ENABLED` (off by default, the way-back switch of this one lane). It opens no socket (files in the data folder
   and the server's own standard input and output) and makes no Claude API call (USD 0). The review is still started with the
   one Review button: the list of documents is shown first and stored with the run, and a step's material is written only after
   `claude_approved.refusal` says yes for the documents it carries (the block list, the list shown, contracts). The client's
   register and every blocked file stay blocked on this route too (rule 3). Only a run whose stored plan puts the AI review on
   Claude, and that nothing has barred, takes this route. The server's read and check tools give text only of documents on the
   stored list of such a review while it is running, only with the switch on, and never for a Local only review (not even its
   paper). A step's material is removed from disk as soon as the step is answered, failed or timed out; a waiting step of a
   review that is no longer running is removed by the server and never handed over. Chat, technical queries and every other workflow keep their own lanes: MCP is not opened for
   them until the engineering review trial has passed (REPLACED for the five purposes of the WORK PACKAGE 007 AUTHORIZATION
   below).
   PICTURES THROUGH MCP (owner, 1 Dec 2026, in session chat with the builder; the owner writes it on #1584): "Extend the existing
   Claude MCP connection to support actual image content through the authorized subscription, with no paid API usage. Do not
   weaken any privacy, security, verification or approval rules. The deliverables register remains blocked." How it is built: in
   a review the connected Claude app answers, the pictures stored in the PAPER UNDER REVIEW (a Word file) and its pages that hold
   a drawing, a diagram, a graph, a picture, equations or a scan (a PDF) are handed to it as images with a review step
   (`aim_review/parts.py`, `aim_review/figure_pages.py`, `part_reading.py`), after `claude_approved.refusal` says yes for that
   paper exactly as for its text; the plan shown before the start lists them. No other document's picture goes in a review (a technical query's own attachment pictures: the WORK PACKAGE 007
   AUTHORIZATION below), nothing goes in
   a Local only run, and no Claude API call is made. A picture file is removed from disk with its step. The readings are kept
   locally (`document_parts`: place and method) and labelled "AI, to be checked"; a quote from one is never a verdict. The way
   back is `AIM_PART_READING_ENABLED=false`.
   WORK PACKAGE 007 AUTHORIZATION (owner, 1 Dec 2026 16:45 PKT, written in session chat with the builder; the owner writes it
   on #1584): Claude through the existing subscription-based MCP connection may be used for (1) engineering document review,
   with the applicable contracts, standards and authorized document pictures; (2) technical query and CFC analysis, with
   authorized incoming email content, Word and PDF attachments, tables, formulas, drawings and pictures; (3) processing the
   seven approved technical answers for controlled accuracy benchmarking and validation; (4) integrated engineering chat, with
   authorized project documents, contracts, standards, drawings, visual interpretations and permitted project information;
   (5) reusing authorized engineering information across review, technical queries and CFCs, chat, standards intelligence and
   multi-document comparison. It is subject to the organization's data-processing permissions and does not override the
   organization's information-security policy. Every restriction stays: the register is blocked on every route; document-level
   access is enforced (a document the person may not read never goes, counted never named); nothing unauthorized or restricted
   is sent; no paid API use or extra paid usage (this lane makes no Claude API call, USD 0); no contractor correspondence
   without a person's approval (sending to a contractor, or to any address but the owner's own-mailbox test, stays off until the owner writes "sending approved",
   unchanged); no irreversible production change or deletion of real data without approval; verification,
   privacy, security and audit rules unchanged. How it is built: one shared adapter, `claude_host.py` (`HostProvider`, request
   lane "task" in the same queue), whose every request passes `claude_spend._refuse_unapproved` / `claude_approved.refusal`
   exactly as a Claude API request would (the technical-query consent record, chat's per-request selection, the register and
   block list, Local only); usage is logged with counts only (`logs/mcp-usage.jsonl`). It needs `AIM_MCP_HOST_ENABLED` and the
   feature's own way-back switch: `TECHNICAL_QUERY_MCP_ENABLED` and `CHAT_MCP_ENABLED` (chat and the Analysis Hub summary of several
   documents, whose Stop ends a waiting request), both on by default from this decision. Purposes (2) attachments' pictures and (3) are built and switched on only
   after their own tests and review; the approved answers are read for scoring only and never shown to the drafting model. Built for purpose (2): a query's Claude-app
   reply also reads the query's inbound e-mails and its OWN attachments as context, never a source (`technical_query_material`),
   and those attachments' pictures are read once by the app on a background line and stored labelled (`technical_query_pictures`,
   way back TECHNICAL_QUERY_PICTURES_ENABLED=false); never another query's attachment, a blocked one, or one the person may not
   read; the gate lets them through only inside the app's own check (`claude_app_lane`), never on the Claude API.
   OWNER DECISIONS OF 1 DEC 2026 21:43 AND 21:45 PKT (written on #1584, comments 7318115722 and 7318178982, from the owner's account:
   "For technical query and CFC replies, chat and reviews, Claude through MCP on my subscription may use every project document held in
   the library ... Not only contracts and standards." and "All documents in the library may be used by Claude through MCP on my
   subscription, including the deliverables register. The register block is lifted."): THROUGH THE CONNECTED CLAUDE APP (MCP) ONLY,
   every library document the person may open may go, including the deliverables register; the Claude API keeps every earlier limit and
   the register block. Still blocked on every route: any document the person using the app is not allowed to open, and any file the owner
   marks in the block file. Unchanged: the consent record of every file sent, the quote check with its one correction retry, engineer
   approval before anything is sent to a contractor, no Claude API credit or extra paid usage, no document text on GitHub. Built: the
   built-in register name block is lifted only inside a request to the app (`claude_app_lane.register_allowed`, way back
   CLAUDE_APP_REGISTER_ALLOWED=false); a query reply by the app with nothing ticked uses the best sources found for its question, any
   library document the person may read (`technical_query_auto.app_passages`, an adaptive budget), held to the app alone; the register's
   AUTOMATIC block rows on the approved list (blocked_by "auto: ...") are lifted for the app too, never a hash the owner wrote. Not yet
   built: the review plan and chat's document lists still leave the register out, so a review or a chat does not send it yet (the safe
   side: nothing goes that the screen did not list). Where an older
   sentence above says the register is blocked on every route, or that a query draft sends only the documents the engineer chooses, this
   decision replaces it for the connected Claude app.
   FINISHED REPLIES BY E-MAIL TO COMPANY'S OWN ENGINEER (owner, 25 Dec 2026 02:19 PKT, in the project chat: "YES", to the question
   "may the app send finished TQ and CFC replies by itself to your ... email, and only there?"; the owner writes it on #1584): a finished
   reply goes by itself, once per version, to the ONE address an administrator stored (`technical_query_check_mail.py`): the question, the
   reply, the points to decide and the filled form. One To, never a Cc or Bcc, read from the database at every step and checked again on the
   finished bytes in `gmail_client.send_check`. A contractor's address or company domain is refused; an address that stands in a query
   e-mail (COMPANY's engineer sends queries on from it) only with the administrator's word that it is COMPANY's own engineer. A reply
   with an open point says NEEDS YOUR DECISION. The answer is read only in the conversations the app itself began, only when Google
   confirms the sender, and is shown beside the reply; it approves nothing. Off until an administrator switches it on; way back
   TECHNICAL_QUERY_CHECK_MAIL_ENABLED=false. Sending to a contractor stays off until the owner writes "sending approved", unchanged.
   The same goes for the app's reply to a contractor's LETTER (owner, 25 Dec 2026: "I told you to do same thing for letter" and, 19:05 PKT,
   "but why didn't you automated it"; the owner writes it on #1584): the same one address, mailbox, switch and proof of who answered
   (`letter_check_mail.py`); a letter on contract, money or law says that COMPANY's Representative decides it; a reply that rests on the
   register is never mailed. Way back LETTER_CHECK_MAIL_ENABLED=false.
   PUBLIC NEWS SEARCH (owner, 25 Dec 2026 13:04 PKT, in the project chat: "YES"; the owner writes it on #1584): "The app may search the
   public web each day for the public names an administrator typed. No document text goes with it." How it is built: `project_news.py`,
   through the connected Claude program with no paper given (USD 0); a name holds letters only; without names nothing is searched; way
   back PROJECT_NEWS_ENABLED=false.
2. **Never** commit `backend/.env`. Never print, log, paste or commit a secret.
   Never put a token in a URL. Keys live only in `backend/.env`.
3. **The client's register PDF (`Engineering Deliverables.pdf`) is confidential.**
   It may live in the local DB. It never enters git, is never copied into the
   repo, and no test depends on it.
4. **Honesty invariants, enforced in code:** no document claim (a contractual
   obligation, a clause number, a standard requirement, a document-specific
   fact, a quoted number) is shown as verified without a resolving citation;
   other AI reasoning is kept, never deleted for being uncited, and labelled per
   section as verified contract fact, verified standard requirement,
   source-supported AI interpretation, general engineering knowledge, AI
   recommendation/opinion, calculated by code, owner assumption, or unverified,
   needs confirmation; code checks the verified classes and relabels a failing
   section "unverified, needs confirmation"; no invented quote or reference is
   ever shown; unverified text never becomes a contractor-facing CRS comment, a
   final TQ/CFC decision or a critical verdict without evidence and human
   approval (owner, 8 Dec 2026, #1584 comment 7495368291); null renders as nothing (never 0); confidence is never "high";
   every count states its boundary (whose documents); "not mentioned" is never
   "compliant"; a guess is shown as a guess until a human confirms it; samples
   are labelled samples; no percentage without a denominator.
5. **Classification is NOT access control.** `document_classification` says what
   a document is about; the grant tables say who may read it. A filter may only
   NARROW what a caller may already read — intersection, never union.

## Completeness is a hard rule (owner, 15 Nov 2026)

"Completeness is now a hard rule, like "0 wrong".
1. After every review, code compares three counts: points on the page, lines in the database, rows in each CRS file. If they differ, the download is refused and the page says what is missing.
2. Every CRS file states on its first sheet: "N points reviewed, N in this file".
3. No text is ever cut without a visible mark and the full text beside it.
4. After every live update you download the CRS for the valve and the pump and count the rows yourself, before you say "live"."

How it is built: `backend/app/crs_completeness.py` is the one home of the comparison (it runs after every review ends, the result is stored with the run, and it runs again at every download: a difference answers 409 with a plain sentence naming the missing points). The contractor file holds fewer rows by design, so it states "N points reviewed, M in this file, K not issued: <reasons with counts>" and code checks M + K = N. `scripts/crs_count_check.py <run>` prints the counts and exits 1 on any difference. The general review's file has its own home,
`backend/app/aim_review_completeness.py` (page = database = rows on "All points", comments = rows on "Comments"; same 409).

## Other safety (never skipped)
- A verified backup before any live data change, restore on failure. The live database is read-only for helpers; only the
  server writes it.
- No document text or client identifier in code, tests, commits, PRs, branch names or briefs. Use invented values.
- All PDF work goes through pdf_guard (the PDF reader is not thread-safe). One large local model at a time on the Mac.
- A failed AI step is shown in the run and on the sheet, and never makes a comment more confident.
- Nobody deletes. Unneeded files are moved to a `_to_delete` folder. Nobody switches branches in the live checkout.

## Speed
**One full test run per change** (measured 24 Dec 2026: 31 merged changes used about 125 runs, two thirds of the machine time avoidable):
1. Run `bash scripts/session_hooks.sh` once in every clone, before the first push. The repository is public, and until a pull request is open these hooks are the ONLY check for secrets and client data. They also find in about 15 seconds what broke 13 of 17 red runs.
2. Then push a branch as often as needed WITHOUT a pull request: that starts no tests. Open it only when the change is finished and the reviewer has said yes.
3. After that, push once (delivery rule 5): no push while its tests run, unless they are already red. Collect all fixes into one push.
4. The same fault red twice: stop and find the cause.

- **Lessons**: at the start of a job run `python3 scripts/lessons.py show` (a few lines). When something went wrong (a wrong answer, a failed repair, an unfair test, a time that did not hold), write it down with `python3 scripts/lessons.py mistake <kind> "<what>" --rule "<what prevents it>"`, in general words, never with client text. If it answers NOT THE FIRST TIME, change the method. The push check runs the learned tests; a clone needs `PRE_PUSH_PYTHON` with the app's packages for that.
- Per change: tests of the touched files only. Full suite and the full GitHub checks once, before a live update.
- One review round, by a different model in a fresh session, for the PR that goes live.
- One PR per live update. No new switch except a way-back switch. General fixes only, never for one sheet or one wording.

## Delivery rules (owner, 23 Dec 2026, permanent; the binding privacy and safety rules above are untouched)
1. TQ and CFC first, as one complete workflow, and new e-mails before old ones. Finish a usable feature before starting another; the same for all 22 goals.
2. Independent jobs run side by side, each with its own files and its own copy; one session joins them. No two sessions study the same thing. No idle waiting.
3. Real data decides: a feature is accepted on real papers on the Mac, in a protected copy. Invented data only for faults, security and automated tests. Real
   papers never go to GitHub. Signed COMPANY answers stay hidden from the AI that writes.
4. Test small and near: the touched tests on the Mac in minutes, only failed ones again, a shaky test repaired at its cause. The whole suite once per release.
5. GitHub is the source of the code. Push once when a change is ready, never over a running release test. Record the live commit, the time and the evidence.
6. Sonnet for routine work, Opus for engineering reasoning, root causes and critical reviews. Code instead of AI where code can decide.
7. Repair the shared engine, never one query. A reply is decided once and written once; one failed step is repeated alone and valid work is kept. Say what is
   missing instead of guessing a decision. An engineer approves every reply.
8. Release: targeted test, independent review, joined test, one verified way back, install, health check, a walk as a user. No needless full database copy.
9. Measure (development, AI, review, test, GitHub, install and rework minutes; strict accuracy) and report before and after. Targets, never a reason to skip
   a check: feedback within 10 minutes, install 2 to 5 minutes, one reply under 5 minutes, 90% strict accuracy with no wrong decision.
10. LIVE PREVIEW: the branch runs beside the live app on http://localhost:5175, marked PREVIEW, on existing practice data, with mail and sending off. Finished
   work is visible there within minutes; the live app changes only after the required checks.

## Standing order (owner, 6 Dec 2026)
1. Model per task: Haiku for mechanical work, Sonnet for routine coding, Opus for engineering logic, verdicts, security and hard bugs. App reviews always use the smartest allowed engine. Report the real model used; never claim a switch that did not happen.
2. Two similar failures = stop, find the root cause, change approach. No retry loops, no repeated identical AI runs.
3. Keep context small: targeted reads; compact or start fresh before it gets confused, after updating the handoff.
4. One reviewer for normal changes, two for risky ones; no re-review of unchanged work. Before a big feature and for a risky change: skill `careful-build` (owner, 28 Dec 2026).
5. Before a job over 10% of the week's allowance, say so in one line. No paid usage ever.
6. Do not spend time reworking hooks or settings unless something is broken.
- Every fix and every acceptance test is proven on the LIVE app (127.0.0.1:5173) as a user would use it, with screenshots or downloaded files; built or tested elsewhere is not accepted (owner, 6 Dec 2026).

## Facts
- Backend: Python 3.12 FastAPI, port 8000 (`python run.py`). Frontend: React, port 5173. Database: SQLite (WAL: copy all
  three files) in backend/data. Local models: Ollama. Verify the model from the run record, not from the config.
