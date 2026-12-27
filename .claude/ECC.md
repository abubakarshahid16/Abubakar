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

Left out on purpose: the installer, all hooks, the automatic learning (it stores the content of our steps),
and everything that loads itself at the start of a session. Before taking another file: read it whole,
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
