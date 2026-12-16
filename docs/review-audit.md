# Review audit

A standing check of one finished general review, for every kind of paper (owner, 16 Dec 2026). Run it after every live
update and whenever a review's quality is in doubt.

## Part 1: what code decides

- Screen: the review page, "How this review was made", button "Check this review" (`GET /api/reviews/runs/<run>/audit`,
  read-only; the run's own readers; a held document the caller may not open is counted, never named).
- Command line, on a copy of the database:

      python scripts/review_audit.py <run> [--xlsx <downloaded CRS>] [--db <copy>] [--out <folder>]

  Prints one line per check (no document text) and writes `audit.json` and `assessor-pack.json` to the folder (default
  `backend/data/review_audit/<run>`, git-ignored). Exit 1 when a check failed. Without `--xlsx` the team file is built in
  memory and checked; with it, the downloaded team file or client seven-column sheet is checked.

Each check is PASS, FAIL, WARN (worth a look, code cannot be sure), CANNOT CHECK (the record it needs is not stored) or INFO
(a count). Groups and checks:

| Group | Checks |
|---|---|
| Pages | pages read vs not read vs not listed; a paper on the list shown before the start given 0 pages; comments from unread pages; point pages inside the paper; pages points come from; pages given of other papers |
| Name | the kind is named; one kind across the review, the run record, the role, the contract decision and the library's kind |
| Rule books | books used were on the list shown; each book's reason; not-held names are real names (no possessive, no bare family word); a "not held" name that matches a held document or a paper given in the run; an issued row citing a book called not held; books recorded for another equipment type; books found only during the review; the paper listed as a book it lacks; books picked by kind with no subject match and no point |
| Points | page (or why not); rule book or labelled knowledge; quote found word for word on its page; quotes code did not find; result class; class counts add up; severity stored = shown; every checklist item judged; items set aside say why; findings kept off the comments say why; quote support per point (partial / none / corrected); a must-check item covered only by a point not issued; items said raised with no comment (counted); an item left as outside a page range that was read |
| Comments | every row's points on All points; N reviewed = M in file + K not issued, reasons add up; no vendor or contractor word on a COMPANY paper; possible duplicates (same clause); an issued row saying there is no defect; the same finding issued twice (same clause and subject); contract-gap wording on a paper that is not a contract |
| How it was made | every step recorded; a failed step is shown as not run; the second look at faults has its record; which model ran each step (Claude only: no local reasoning, no paid API) |
| Counts and CRS | page = database = file rows; first sheet states the counts; rows per tab; blank class, ask, page, standard or equipment type; All points page and quote = the database; no cut on All points; a completed review says what it did not do; 0 tokens on the Claude app lane said as "not reported by the app"; client sheet rows, numbering and filled columns; issued rows: tile = sentence = sheet |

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
