---
name: careful-build
description: Use before planning a big feature, and when a risky change is finished (answers, verdicts, live data, privacy, money, sending): questions first, then two fresh reviewers who must both agree. Not for pages, texts or other work without risk.
---

# Careful build

Two parts, each used alone: part 1 for a big feature, part 2 for a risky change, however small that change is.
Everything else keeps its one reviewer and its one round.

## 1. Questions first (big feature: several pull requests, or a new way of working for the engineer)

Answer these in at most ten lines before any plan or code, from the owner's messages, project memory and the code:

1. **Who** uses it, and at which moment of the work?
2. **What goes wrong today?** Name the evidence (a count, a marked test, the owner's words) or write "assumption".
3. **What must be true** when it is done? Three to six points, each one a yes or no that somebody can check on the real output.
4. **What exists already** that does part of it?
5. **What is not built** now?
6. **What is still unknown** and could change the way?

Never invent an answer: write "unknown" and how it will be found out. Ask the owner only what changes the goal, all in one
message, with your recommendation. The rest you decide. The points of 3 become the tests, and the list of part 2.
Then build one small part at a time: its failing test, then its code.

## 2. Two fresh reviewers (risky: answers, verdicts, live data, privacy, money, sending)

1. Give both the same: the commit, the request in the owner's words, and one list of yes or no points (part 1, point 3, with
   the checks of `REVIEW.md` that apply). For a change to answers one is `answer-path-reviewer`; for sign-in, rights, uploads
   or e-mail one is `security-reviewer`; the other does the full review of `.claude/commands/review.md`.
2. Start both at the same time. Neither is told of the other, of what you expect, or of an earlier round.
3. It passes only when both say yes to the same commit. One proven fault of one reviewer is enough to stop it. A finding
   without a file, an input and a wrong result does not count; wishes about style do not either.
4. Repair only what was found, but every place with the same kind of fault, not only the one named. Then two new reviewers (not the old
   ones) get the owner's request, the same yes or no list, what was found, and the repair commits (`git show` each; not a merge of main), and
   read the whole functions these touch. They do not read the unchanged rest again, unless the repair changed the way itself.
5. At most three rounds. Still a no after the third: the way is wrong. Stop, write it down
   (`python3 scripts/lessons.py mistake failed-repair ...`), and choose another way.

They are the two reviewers a risky change needs anyway, not extra ones. In the pull request: rounds, commit read, both answers.

<!-- Ideas from ECC (github.com/affaan-m/ECC, MIT): plan-prd, santa-method. -->
