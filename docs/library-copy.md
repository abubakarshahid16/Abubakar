# Reading many papers without disturbing the app

Thousands of new papers are read in a separate copy of the library. The live app keeps its searches and its speed until all of them come in at once.
(Hiding half-read papers inside the live library does not work: the word scores of its search count every paper, hidden or not.)

1. **Copy.** Clone the data folder of the last verified backup to a folder outside the app: database, vector index, `uploads`, `page_images`,
   `vector_cache`, `word_pdf`. Leave out mail, replies, reviews and Claude's folders. On this Mac `cp -c` takes seconds and no extra disk.
2. **Mark.** `python scripts/library_transfer.py --mark COPY` writes down which papers the copy began with.
3. **Read.** `scripts/library_copy/read.sh CLONE/backend COPY LIST [how many]`, from a clone at the live version, without a settings file.
   `COPY_OWNER_ID` must hold the id of the user who uploads the papers: their access rights follow from it.
   macOS refuses the reader all network, all writing in the app's folder, and all reading of the live data (`fence.sb`); it proves this first.
   It runs at the lowest priority and ends before the disk gets tight, or when ten papers in a row could not be read.
   - `touch COPY/PAUSE`: it rests before the next step; the file `PAUSED` says that it really rests. `rm COPY/PAUSE`: it goes on.
   - `touch COPY/STOP`: it ends after the paper it is on. Remove the file and start the same line again to go on; papers already there are skipped.
4. **Bring in.** `python scripts/library_transfer.py --from COPY` shows what would move, and why the rest stays behind. With `--write`, and the
   app stopped, everything moves in one step after a verified backup, or nothing does. Papers the library got, changed or deleted meanwhile
   stay as they are. The app must have run once at the same version before (its keyword index is then up to date).
   Waiting work comes over too: a company standard's rules are taken out by the app after its next start, one paper at a time.
   A contract paper, a price or a letter comes in closed: only the administrator opens it, whatever the copy let a team or a person open.
   The other papers keep the rights they had in the copy.
