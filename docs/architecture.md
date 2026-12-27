# How the app is built

Written 27 Dec 2026 from `main` at `81351598`, in plain words. The September text that stood here is in the git history of this file.
Every single module with its one job: [`system-map.md`](system-map.md) (checked by CI). Reasons behind decisions: [`adr/`](adr).
Moving to another Mac: [`NEW-MACHINE-SETUP.md`](NEW-MACHINE-SETUP.md). Older notes on operation, partly for Windows: [`runbook.md`](runbook.md).

## The app in one minute

The app runs on one Mac. A person opens it in the browser. It holds the project's papers in one local database, finds the right page for a
question, and lets an AI write a draft from those pages. Code checks quotes and numbers. An engineer approves. Nothing goes to a contractor by itself.

```mermaid
flowchart LR
  P["Person in the browser"] --> F["Pages<br/>frontend/, port 5173"]
  F --> A["Server<br/>backend/app/main.py + api/, port 8000"]
  G["Mailbox<br/>(read by one Mac only)"] --> M["Mail reader<br/>gmail_*.py"]
  M --> D[("Database and files<br/>backend/data")]
  A --> S["Search<br/>search.py, fts_index.py, vector_store.py"]
  S --> D
  A --> W["Work in the background<br/>reading papers, replies, reviews"]
  W --> D
  W --> S
  W --> E["Send gate<br/>claude_approved.py"]
  E --> C["Claude, through the connected app<br/>claude_host.py"]
  W --> L["Page reading on this Mac<br/>ocr.py, embedder.py"]
  A --> X["Word and Excel files<br/>for the engineer"]
```

## The parts

| Part | What it does | Where it is in the code |
|---|---|---|
| Pages | Everything a person sees | `frontend/src/views` (one per page), `components`, `api` (calls to the server) |
| Server | Answers the pages, checks who is asking | `backend/app/main.py`, `backend/app/api/`, `auth.py` (who), `access.py` (which papers) |
| Reading papers | PDF, Word, Excel and scans become searchable text with page numbers | `upload.py`, `ingest.py`, `extract.py`, `ocr.py`, `chunker.py`, `embedder.py`; every PDF through `pdf_guard.py` |
| Search | Words and meaning together, then the best passages first; only papers the person may open | `search.py`, `fts_index.py`, `vector_store.py`, `reranker.py` |
| Technical queries and CFCs | From the mail to the prepared reply | `technical_query_*.py`, `technical_queries.py`, `gmail_*.py` |
| Letters | Which letter waits, and a draft reply | `letters.py`, `letter_*.py`, `correspondence*.py` |
| Review of a contractor paper | Checklist, points, comment sheet (CRS) | `aim_review/`, `aim_review_*.py`, `review_*.py`, `crs_*.py` |
| Standards | Rules read out of the standards, editions | `standards*.py`, `rule_*.py`, `rulebook_v2*.py` |
| Chat and assistant | Answers with page and quote, summaries, "decide today" | `chat*.py`, `answer*.py`, `assistant_*.py`, `synthesis.py` |
| Dashboard | What is late, what waits, money and risk | `dashboard_*.py`, `management_*.py`, `money_terms.py` |
| AI gate | Which paper may go to which AI, and the money limits | `claude_approved.py`, `claude_host.py`, `reader_transport.py`, `model_transport.py`, `claude_spend.py` |
| Database | One SQLite file, all tables | `db.py` and each feature's own `ensure_schema` |
| Tools | Backup, checks, always-on; not part of the running app | `scripts/`, `backend/tools/` |

## How a mail becomes a reply

```mermaid
flowchart TD
  1["1. Mail arrives<br/>gmail_sync, gmail_worker"] --> 2["2. Attachments are opened and read<br/>technical_query_zip, _files, _word_import"]
  2 --> 3["3. Kind, number and questions are found<br/>correspondence, technical_query_questions"]
  3 --> 4["4. Evidence is searched in contract and standards<br/>technical_query_jobs"]
  4 --> 5["5. The AI opens the papers, decides, then writes<br/>technical_query_direct, _decide"]
  5 --> 6["6. Code checks quotes, numbers and clauses<br/>technical_query_reply_checks"]
  6 --> 7["7. The Word form is filled<br/>technical_query_docx, _return"]
  7 --> 8["8. COMPANY's engineer gets it for a check<br/>technical_query_check_mail"]
  8 --> 9["9. A person approves in the app<br/>technical_query_approval"]
  9 --> 10["10. A person sends it to the contractor<br/>outside the app"]
```

A letter goes the same way with its own modules: `letter_reader`, `letter_reply`, `letter_reply_checks`, `letter_reply_docx`, `letter_check_mail`.

## Rules the structure protects

- **Who may read what** is decided in one place (`access.py`), before a search and never after it. A paper's kind may only narrow it.
- **Text leaves the Mac** only through the gates in `CLAUDE.md`, rule 1. A new way out needs the owner's word first.
- **One Mac reads the mailbox.** The sign-in is in that Mac's Keychain, not in the data folder.
- **The data folder is never in git**, and neither are `backend/.env` and the client's register.
- **A failed step is shown**, and never makes an answer look more certain.

## Size, and what is not tidy

Measured on 27 Dec 2026 with `git ls-files`: 901 Python files in the app (371,000 lines), 1,528 test files, 482 page files.

- 767 of the 901 app files lie side by side in one folder. The names carry the order (`technical_query_`, `letter_`, `chat_`), folders do not.
- Six files are over 3,000 lines, `main.py` among them. A few jobs are done twice; `system-map.md` lists them.
- There are many on/off switches ([`flags.md`](flags.md)). Most were meant to be temporary.
- About half of the papers in `docs/` are reports of a finished day, not guides.

The clean-up audit of 24 Dec 2026 found little unused code. The disorder is the flat folder, the switches and old copies outside git.

## Plan for tidying the code (nothing is moved yet)

Moving files does not make the app faster. It makes changes safer and quicker to write. So each step is small, changes no behaviour, and
is one pull request with the full tests. A step waits while another change is open on the same files.

| Step | What | Risk | When |
|---|---|---|---|
| 1 | Dead old ways: the local writer that `claude_only.py` refuses anyway (`agent_local*.py`, `agent_review_local*.py`, `aim_review/local_model.py`, the start of Ollama in `scripts/start-system.sh`), the retired switch `LOCAL_REASONING_ENABLED`, the package `pyarrow` that nothing imports | medium: many modules ask these files something, and the tests use the local writer as a stand-in for Claude. In 3 or 4 small changes | first |
| 2 | Finished reports in `docs/` go to `docs/history/`; links in code and tests are corrected with them | very low | any time |
| 3 | `scripts/`: folders for daily use, checks, one-time tools | low; start files and CI name some paths, these stay | after step 2 |
| 4 | Switches: decide each from its own written recommendation (make permanent, test, remove) | medium, the owner's approval per list | after the reply repairs are live |
| 5 | `main.py`: the remaining routes move to `api/`, one area at a time | low, no logic changes | after step 3 |
| 6 | Folders for `mail/`, `chat/`, `dashboard/`, `documents/`, `standards/` | medium; many imports, patched paths in tests | one folder per release |
| 7 | Review: folder, and one way for each job done twice, the old engine behind `REVIEW_OLD_ENGINE_ENABLED` included | high; needs the scored review papers before and after | later |
| 8 | `technical_queries/` and `letters/`, with what is left of the local writer in them | high while they are being repaired | last |

**What step 1 leaves alone.** The letter files do not touch the local writer. Six files of the technical queries do (`technical_query_auto`, `_jobs`,
`_questions`, `_app_draft`, `_redraft`, `api/technical_queries.py`): their dead branches wait for step 8.

For each step: name the files, check that no open change touches them, move, run the full tests, one fresh reviewer, combined install. The
target folders are at the end of `system-map.md`.
