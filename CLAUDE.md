# CLAUDE.md: Sanad, Highly Intelligent System

Read first, every session. **Which rule wins:** 1. the five binding privacy and safety rules below (they change only with the
owner's written approval on #692 and #1584); 2. the owner's newest decision; 3. this file and Project Rules Version 4;
4. `REVIEW.md` (read it before a review or a push); 5. everything else (`~/project/mirror/proof/order14/STANDING-ORDER.md` on the
owner's Mac, PLAN ONE, older texts). This file was shortened on 28 Dec 2026; the full wording of the owner's orders behind each
line is in `docs/claude-md-28dec.md`, and older history in `docs/claude-md-old.md`. Neither is an instruction by itself.
Keep it short: a new rule replaces an old line; a procedure goes into a skill, a rule without exceptions into the push check.

## The goal
The app reviews any contractor document against the standards and contracts we hold and writes a comment sheet (CRS) a senior
engineer of the client would sign; answers TQ and CFC e-mails; has a chat over project papers; prepares new standards by itself.
All 11 menus stay, easy for a manager who is a layman. One common method for every AI engine. TQ and CFC come first, new e-mails before old
ones, and a usable feature is finished before the next is started.
The owner is not a coder: write to the owner in plain everyday words. Product name everywhere: Sanad, "Highly Intelligent System".

## Who does what
- Owner: product, objectives, money. Ask the owner only for: a new kind of client document going outside the Mac, raising a money
  cap, deleting real data, sending to a contractor, anything irreversible. Decide every other technical matter yourself.
- One lead builder joins the work. At most three temporary helpers, only for truly independent jobs, each with its own files and
  its own copy. No planners, no whole-app audits, no second session on the same thing. One local AI model at a time on the Mac.
- Smallest model that fits: Haiku for mechanical work, Sonnet for routine code, Opus for engineering logic, verdicts, security, root
  causes and hard reviews. Code instead of AI where code can decide. App reviews use the smartest allowed engine. Report the real
  model from the run record. No paid usage, ever; say in one line before a job over 10% of the week's allowance.

## How a review works (the only design; the old engine and the 35B model are not used)
1. Read every page. A page counts as read only if text or a picture reading came back; an unread page is never the contractor's omission.
2. The AI names the paper (kind, equipment or subject) and picks standards by subject and equipment tag, never by shared words.
3. It writes the checklist from those standards; a second model attacks it. A checklist is saved and reused for the same type.
4. Each item is judged by opening its clause and the paper. Code checks quotes, clauses, numbers and units.
5. Every comment carries standard, clause, page and quote, and "AI, to be checked" until an engineer signs.
6. Standard not held: say so, use engineering knowledge, labelled; it never blocks the draft. A value missing or left to the vendor is a
   Question, never Pass or Fail.
- Pass or Fail only when code compared a value; any other finding is labelled AI reading, AI opinion or Question. Rules label a
  result, never block it, except privacy, money, data deletion and engineer sign-off. A rule not yet approved may be used, and says so.
- A failed AI step is shown in the run and on the sheet and never raises confidence.
- An engineer's sign-off is mandatory before anything goes to the contractor; until then every file is the team copy.
- An engineer approves every reply. No unauthorized e-mail. Say what is missing instead of guessing a decision.

## How we build (one order of work)
1. **Look first.** `python3 scripts/lessons.py show` once per job. Research the cause and how others solved it before a fix. Reuse what
   exists. Repair the shared engine, never one document, query or wording.
2. **Say when it is right**: a check somebody can run (failing test, count, screenshot), written before the code; the planner's
   acceptance criteria where there are any. Big feature or
   risky change: skill `careful-build`. Before calling an answer change better: skill `prove-better`.
3. **Small parts.** One finished item per pull request, about 400 new lines of app code at most. The push check says it above 400
   and stops above 1,000 unless a commit says why.
4. **Test near**: only the touched tests, only failed ones again; a shaky test is repaired at its cause, never weakened.
5. **Fresh reviewer who did not write it**, a different model where possible, for the exact commit:

   | Risk | Examples | Reviewers |
   |---|---|---|
   | Low | words, colours, docs, tests | one light pass |
   | Normal | a page, a button, ordinary code | one |
   | High | answers, verdicts, live data, privacy, money, sending | two, both must agree |

   After a repair only the repair and what it touches is read again. At most three rounds; then change the approach.
6. **Push once.** `bash scripts/session_hooks.sh` in every clone before its first push: the repository is public and these hooks are the
   only check until a pull request is open. Push a branch without a pull request while working; open it when finished and reviewed;
   no push while its tests run unless they are red. The whole suite once per release, not per part.
7. **Twice the same failure: stop**, find the cause, change the way. Write down every mistake, the first too:
   `python3 scripts/lessons.py mistake <kind> "<what>" --rule "<what prevents it>"` (general words, never client text).
8. **Install when the tests of the joined parts, review and safety checks pass**, with a verified way back; no needless full database
   copy. Then health check; walk the live app as a user (all 11 pages, http://127.0.0.1:5173), after every install and daily, and fix
   what you find; record the live commit, time and evidence and update the status file. Finished work is seen before that in the
   preview, http://localhost:5175: marked PREVIEW, practice data only, mail and sending off.
9. **Measure**: `python3 scripts/dev_numbers.py` for changes, size and rework; beside it the minutes of development, AI, review,
   tests, GitHub and install, and strict accuracy. Report before and after. Targets, never a reason to
   skip a check: feedback in 10 minutes, install 2 to 5, one reply under 5, 90% strict accuracy with no wrong decision.
- Real data decides, in a protected copy on the Mac; invented data only for faults, security and automated tests. Signed COMPANY
  answers stay hidden from the AI that writes. A reply is decided once and written once; a failed step is repeated alone.
- Targeted reads, small context; start fresh with an updated handoff before it gets confused. No reports nobody asked for. Go on to
  the next independent job without waiting. Do not rework hooks or settings unless something is broken.
- No new switch except a way-back switch.

## Done
Done = live in the app and scored on a real item: the planted-mistake score and a KEEP / WEAK / WRONG read of the real exported sheet
(`~/project/mirror/proof/order14/BUILD/DONE-MEANS.md`), or the reply against the signed answer, shown with screenshots or files from
the live app. Passing tests or a branch is not done. Progress is never misstated to meet a date.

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
Like "0 wrong". After every review and at every download code compares points on the page, lines in the database and rows in each CRS
file (`backend/app/crs_completeness.py`; the general review: `backend/app/aim_review_completeness.py`). A difference refuses the
download (409) and names what is missing. Every CRS states on its first sheet "N points reviewed, N in this file"; the contractor
file "N points reviewed, M in this file, K not issued: <reasons with counts>" with M + K = N. No text is cut without a visible mark and
the full text beside it. After a live update download the valve and the pump CRS and count the rows (`scripts/crs_count_check.py <run>`).

## Other safety (never skipped)
- Never touch `backend/.env`; never read or print a credential file.
- A verified backup before any live data change, restore on failure. The live database is read-only for helpers; only the server writes it.
- No document text or client identifier in code, tests, commits, PRs, branch names, briefs or outside reports. Use invented values.
- All PDF work goes through pdf_guard (the PDF reader is not thread-safe).
- Nobody deletes: unneeded files go to a `_to_delete` folder. Nobody switches branches in the live checkout.

## Facts
- Backend: Python 3.12 FastAPI, port 8000 (`python run.py`). Frontend: React, port 5173. Database: SQLite (WAL: copy all
  three files) in backend/data. Local models: Ollama. Master plan: #805. Owner decisions: #1584.
- The push check needs the app's packages: `PRE_PUSH_PYTHON=<venv with backend/requirements.txt and ruff 0.16.6>/bin/python`.
