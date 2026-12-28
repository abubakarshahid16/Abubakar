# Parts taken from ECC

Asked for by the owner on 27 Dec 2026. Source: github.com/affaan-m/ECC, version 2.2.3,
commit `88e768f5966094ce7ee163d205ce61c0a566ae31` (23 Dec 2026), MIT licence (below).
Eight files of that one commit, chosen one by one. Nothing here is part of the running app.

| File | What it does for us |
|---|---|
| `agents/python-reviewer.md` | second look at a finished Python change |
| `agents/react-reviewer.md` | second look at a finished change to the pages |
| `agents/security-reviewer.md` | checks sign-in, access rights, uploads and outside connections |
| `agents/silent-failure-hunter.md` | finds errors that the code hides |
| `agents/tdd-guide.md` | writes the failing test before the repair |
| `agents/refactor-cleaner.md` | finds and removes unused and double code |
| `skills/click-path-audit/` | follows a button that does nothing or the wrong thing, step by step |
| `skills/agent-introspection-debugging/` | after two failures: stop and find the cause |

Changed by us: the description (the originals say "use proactively" and "must be used", which would start
them on every change and cost allowance), one source line, and the section "In this project".
Everything below that section is the original text, unchanged.

## Learning and guards: one development folder, off until switched on

The owner asked for these on 27 Dec 2026 as well. `python3 scripts/ecc_dev/ecc_dev.py on` (way back: `off`)
switches them on for the one folder it is run in, through `.claude/settings.local.json`, which is not in git.
It uses ECC's own installer, in a tools folder outside the repository, at the fixed commit above.

| Program | When it runs | What it does | AI used |
|---|---|---|---|
| `block-no-verify.js` | before a command | stops a commit or push that skips our checks | none |
| `config-protection.js` | before an edit | stops loosening the rules of ruff and other checkers to get green | none |
| `cost-tracker.js` | after an answer | writes the tokens of the session into a list on that computer | none |
| learning, recorder | around each step | notes tool, command and result of code work, through `observe_filter.py` | none |
| learning, reader | at most every 4 hours | finds patterns seen 3 times or more and writes a short lesson | one short Haiku reading |
| `session-start.js` | start of a session | gives the session at most 6 lessons, 1,500 characters | their length only |

Never on in a folder with the app's papers or database (the switch refuses it), nor on the live app's folder.
The filter drops every step that names a paper, a database, a data folder or a place outside the folder, and
never passes on the content of a file, an edit, a search or a connector. What is learned stays on that computer.

**Where our work really happens, ECC's recorder can never start** (seen 28 Dec 2026: 4 steps, 0 lessons): the project's threads
run in the cloud without the programs of a settings file. So the same idea, watch, count, give the lesson back, is built from what
does run there, git and GitHub, in `scripts/lessons.py`: it reads our red test runs by itself, the push check runs the tests that
sent three branches back before, says when a file is changed again and again, and keeps one list of all other mistakes that every
session writes to and reads.

ECC's installer is not run on our own folder: its `hooks-runtime` module writes its own `.claude/settings.json`
there and switches on all 30 programs. Left out of those: `gateguard` (refuses the first edit of every file and asks
questions, which costs allowance), format and type check after every answer (up to 5 minutes), saving of whole
session summaries (holds the text of our messages), reminders, notifications and what we have no use for.

## Three steps of ECC's way of building, in our own short form (owner, 28 Dec 2026)

| ECC | Ours | When |
|---|---|---|
| `plan-prd`: questions before a plan | skill `careful-build`, part 1 | big feature |
| `santa-method`: two fresh reviewers, both must agree, three rounds at most | skill `careful-build`, part 2 | risky change |
| `hookify`: a repeated mistake becomes a block | `scripts/repeat_blocks.py`, run by the push check | each push of tests or answer files |

Left out: `gateguard` for every file (cost), `skill-comply` and `ui-demo` (later, if needed).

## Taking more

Before taking another file: read it whole,
take it from one fixed commit, add it to this table, and keep the start of a session small.

To take a newer version, compare the original with the new one first; never copy over "In this project".

## Licence of these files

MIT License

Copyright (c) 2026 Affaan Mustafa

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
