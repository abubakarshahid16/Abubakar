# Review audit

A standing check of one finished general review, for every kind of paper (owner, 16 Dec 2026). Run it after every live
update and whenever a review's quality is in doubt.

## Part 1: what code decides

- Screen: the review page, "How this review was made", button "Check this review" (`GET /api/reviews/runs/<run>/audit`,
  read-only; the run's own readers; a held document the caller may not open is counted, never named).
- Command line, read-only (the database is opened `file:...?mode=ro` with `PRAGMA query_only`; the live database may be read
  this way while the server runs; never copy a running database):

      python scripts/review_audit.py <run> [--xlsx <downloaded CRS>] [--db <database file>] [--out <folder>]

  Prints one line per check (no document text) and writes `audit.json` and `assessor-pack.json` to the folder (default: a new
  private temporary folder, never beside the live database). Both files open with a LOCAL ONLY line: `audit.json` carries names
  the paper cites, the pack its words. Exit 1 when a check failed. Without `--xlsx` the team file is built in
  memory and checked; with it, the downloaded team file or client seven-column sheet is checked.

Each check is PASS, FAIL, WARN (worth a look, code cannot be sure), CANNOT CHECK (the record it needs is not stored, or a
lookup it needs failed: never PASS; a group whose lookup raises says CANNOT CHECK and the audit runs on) or INFO (a count,
or a wording difference only). The screen's chip says "Pass" only when
every check ran; otherwise "Passed N, could not check M", with the checks that could not run listed. Groups and checks:

| Group | Checks |
|---|---|
| Pages | pages read vs not read vs not listed; a paper on the list shown before the start given 0 pages, or only part of its pages; comments from unread pages; point pages inside the paper; pages points come from; the Pages screen saying "no comment" on a page that holds an issued please-confirm row |
| Name | the kind is named; one kind across the review, the run record, the role, the contract decision, the library's class and the library's kind (an empty or undecided kind fails); the plan shown before the start names the same kind |
| Rule books | books used were on the list shown; each book's reason; not-held names are real names (no possessive, no bare family word); a "not held" name that matches a held document or a paper given in the run; an issued row citing a book called not held; books recorded for another equipment type; books found only during the review; the paper listed as a book it lacks; books picked by kind with no subject match and no point (FAIL when most of the books are such); a description with no number or a repeated name among the not-held names; every name the paper cites accounted for on some list; the held documents the paper cites offered on the plan; the plan and the result counting the same rule books (a different count FAILs; the same count under another word is INFO);
a not-held name that is a project document number, a name cut short, letters and a number run together, a name the scan did
not read, or a repeat (across a slash, or with and without its family word). A "held" match is a rule book, a specification
or a contract paper, never a technical query, a CFC, a letter or a submittal; a name answered only by a contract paper is
a WARN (the match does not know the project); a material grade among the not-held names fails; a held rule book used that
gave no point is a WARN whatever its recorded reason; an issued row asking for the paper under review as not held (by its
name or its short name, "Schedule B") fails; a library class of scope of work is no kind of its own, and a library kind
waiting for an engineer is INFO; a match the caller may not open is counted,
its name not written |
| Points | page (or why not); rule book or labelled knowledge; quote found word for word on its page; quotes code did not find; result class; class counts add up; severity stored = shown, and a defect stored as "must fix" or "should fix" never shown as advice; every checklist item answered (the run's own account, or each item's line; a stored checklist that no line carries
is a WARN); one checklist size everywhere; items set aside say why; a point the checking engineer removed or merged never counted as "no comment raised"; findings kept off the comments say why; quote support per point (partial / none / corrected); a must-check item covered only by a point not issued; items said raised with no comment (counted); an item left as outside a page range that was read |
| Comments | every row's points on All points; N reviewed = M in file + K not issued, reasons add up; no vendor or contractor word on a COMPANY paper that is not a contract (a contract names its parties); possible duplicates (same clause); an issued row saying there is no defect; an issued row the checking reader marked "no defect stated" or whose quote check
says "the quote does not show the claim"; the same finding issued twice (the same quote of the same page with the same title or
asks sharing a fifth of their words: FAIL; the same quote for different findings, or the same clause and subject: WARN; one
title on two rows is only counted); contract-gap wording on a paper that is not a contract; "engineering knowledge" on a row resting on a code-verified quote of a listed paper |
| How it was made | every step recorded; a failed step is shown as not run; the second look: the checking steps that ran (second reader, checking engineer, quote support), and the page's own sentence about it; items left for the engineer not shown as a step that did not run; which model ran each step (Claude only: no local reasoning, no paid API); the run record (model, Claude steps, points) agrees with the steps and the lines |
| Counts and CRS | page = database = file rows; first sheet states the counts, and its lines about THIS file agree
with each other (the contractor's file is another file); rows per tab; blank class, ask, page, the paper's words, comment or standard (an ask that holds only the contract-gap heading is blank) (a row saying "engineering knowledge, no held rule book" may leave the standard blank); All points page and quote = the database; no cut on All points; a completed review says what it did not do; the To-confirm header does not ask a vendor on a COMPANY paper; 0 input tokens on the Claude app lane (the app reports none) said as "not reported by the app", else WARN; client sheet rows, numbering and filled columns; issued rows: tile = sentence = sheet; the counts the run stored when it ended (page, comments, to confirm) = the counts
built today |

## Part 2: what only a reader judges (the assessor brief)

Give a FRESH assessor (a different model or session from the one that built or ran the review) `assessor-pack.json` and this
brief. The pack holds document text: keep it on the Mac; never paste it into GitHub, a PR, a log or an outside report.

> You are a senior engineer of the client checking an AI-written comment sheet before it is signed. You get the paper's kind
> and subject, the rule books used and those not held, every point (page, field, class, rule book, clause, quote, comment),
> every issued row, and the text of each page a point cites.
>
> 1. For EVERY point, mark KEEP (right and worth sending), WEAK (right but vague, mis-classed, or the wrong rule book) or
>    WRONG (the paper does not say it, the rule does not require it, or it misreads the page). One line of reason each,
>    naming the page.
> 2. List issues the review MISSED on the pages you were given: page, what is wrong, the rule book if one is held.
> 3. Judge the CRS wording of every issued row: does it say what is wrong, where, against which requirement, and what the
>    author must do? Mark CLEAR / UNCLEAR, with the fix for each unclear row.
> 4. Count: KEEP, WEAK, WRONG (with the total), missed issues, unclear rows. Never call the sheet good if WRONG > KEEP.
>
> Do not trust the review's own labels; read the page text. A value the paper leaves to the vendor is a Question, never a
> Pass or a Fail. An unread page is never the author's omission.

Record the assessor's counts beside the code audit's PASS/FAIL counts for the run.
