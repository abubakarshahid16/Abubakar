"""Charts and diagrams in a chat answer (a fenced ```chart or ```diagram block of JSON) and how the answer checks pass them.

THE BLOCK IS NOT A DOCUMENT CLAIM. The claim checker (`answer.verify_claims`) removes an uncited sentence that states a figure; a
chart's JSON is all figures, so without this module every chart would be stripped before the reader saw it. The block is set
aside, the rest of the answer is checked exactly as before, and the block is put back in its place. Its numbers are checked on the
screen against the passages it names (`frontend/.../visual/visualSpec.ts`): a number not found there labels the block "AI-made, to
be checked" - labelled, never blocked. A table is NOT set aside: each of its rows is a sentence with its own [S1 "quote"], checked
as any sentence is.

ONLY THE CLAUDE CHAT LANE ASKS FOR THESE BLOCKS (`chat_claude_first`): the local model's prompt (`answer.SYSTEM_PROMPT`) and the
document comparison's prompt do not mention them. A block the local model writes anyway is still set aside and drawn.
"""

from __future__ import annotations

import re

#: The fenced blocks that are drawn.
_BLOCK = re.compile(r"^[ \t]*```[ \t]*(chart|diagram)[ \t]*\n(.*?)^[ \t]*```[ \t]*$", re.DOTALL | re.MULTILINE | re.IGNORECASE)
_OPENING = re.compile(r"^\s*```\s*(chart|diagram)\s*$", re.IGNORECASE)

#: What a block stands for while the text is checked: letters only, so it holds no figure.
def _marker(i: int) -> str:
    return "⟦visual block " + "".join(chr(ord("a") + int(d)) for d in str(i)) + "⟧"


def is_opening(piece: str) -> bool:
    return bool(_OPENING.match(piece))


def stash(text: str) -> tuple[str, list[str]]:
    """The text with each complete chart/diagram block replaced by a marker line, and the blocks themselves."""
    blocks: list[str] = []

    def take(m: re.Match) -> str:
        blocks.append(m.group(0).strip("\n"))
        return _marker(len(blocks) - 1)

    return _BLOCK.sub(take, text), blocks


def restore(text: str, blocks: list[str]) -> str:
    for i, block in enumerate(blocks):
        text = text.replace(_marker(i), block)
    return text


#: The lines the Claude chat prompt carries. Stated once, here, so a test can pin who gets them.
INSTRUCTIONS = """

TABLES, CHARTS AND DIAGRAMS: when the question asks for a comparison, a trend, a breakdown or a flow, show it, not only words.
- A comparison of several items on several values: a markdown table. Every row ends with its own citation [Sn "exact words"]; a
  row you cannot quote is not written.
- A chart ONLY when the numbers come from the sources: write a fenced block ```chart containing JSON:
  {"type": "bar" | "line" | "pie" | "scatter", "title": "...", "x_label": "...", "y_label": "...", "unit": "bar",
   "labels": ["A", "B"], "series": [{"name": "...", "values": [10, 12]}], "sources": [1, 2]}
  (scatter: "series": [{"name": "...", "points": [[x, y], ...]}]). Every number is copied from the source numbers listed in
  "sources", with its unit; a value you do not have is null, never 0. Label both axes. A pie states a whole (a total), so its
  shares add up to it; never give a percentage without what it is a percentage of.
- A flow or block diagram: a fenced block ```diagram containing JSON
  {"title": "...", "direction": "LR", "nodes": [{"id": "a", "label": "..."}], "edges": [{"from": "a", "to": "b", "label": "..."}],
   "sources": [1]} - only what the sources say is connected to what.
- Never a chart or diagram for a question that has a one-line answer. Write the sentences of your answer outside the block, with
  their citations as always."""
