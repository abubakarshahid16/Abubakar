> **Old text, set aside on 28 Dec 2026** when `CLAUDE.md` was shortened: the owner's orders in their full wording, for looking up.
> The current file is `CLAUDE.md`. The binding rules 1 to 5 stayed there word for word and are not repeated here.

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
