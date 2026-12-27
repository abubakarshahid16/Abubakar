"""#806 S2: the AI register (`docs/security/ai-register.md`) must match the
AI switches in `backend/app/config.py`, by name and by default, and every
control file of the security pack must exist.

An AI switch is a setting whose name names an AI step (`AI_WORDS`) and that
is either a `*_enabled` flag or a `*_provider` / `*_reader` / `*_engine`
selector (which engine answers: local model or Claude API). A new
switch, a removed one or a changed default fails this check until the
register says so - "every AI service is added to the register before use".

Run: python scripts/check_ai_register.py   (exit 1 with the differences)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "security"
REGISTER = DOCS / "ai-register.md"
#: S1-S12, one file each, plus the index.
CONTROL_FILES = ("README.md", "responsibilities.md", "ai-register.md", "data-classification.md",
                 "least-privilege.md", "logging.md", "approvals.md", "kill-switch.md",
                 "incident-response.md", "severity-and-roles.md", "exercises.md", "evidence.md",
                 "threat-levels.md")
CONTROL_FILES += ("drill-pack.md",)
AI_WORDS = re.compile(r"(^|_)(ai|reasoning|judge|match|model|reader|wording|vision|llm|reuse)(_|$)")
_ROW = re.compile(r"^\|\s*`([a-z0-9_]+)`\s*\|\s*`([^`]*)`\s*\|")
SWITCH_HEADING = "## AI switches"
#: AI switches whose name does not carry one of `AI_WORDS` but that turn an AI step on or off (listed by name, never by guess).
NAMED_SWITCHES = frozenset(
    {
        "technical_query_two_second_readers_enabled",  # two second readings of a TQ / CFC reply side by side (27 Dec 2026)
        "technical_query_changes_only_enabled",  # its second writing gives only its changes (28 Dec 2026)
        "technical_query_four_second_readers_enabled",  # four of them (28 Dec 2026)
        "technical_query_whole_clauses_enabled",  # whole clauses and the bid answers that name a drawing join the TQ / CFC sessions (27 Dec 2026)
        "aim_focused_review_enabled",  # writer, checking engineer, resolution (7 Dec 2026)
        "aim_derived_figures_enabled",  # the figures a paper derives: one added AI step
        "aim_listed_papers_enabled",  # the other listed papers given to the focused review's writer and checking engineer (7 Dec 2026)
        "pid_tag_cross_enabled",  # code's drawing facts given to the focused review's writer and checking engineer (8 Dec 2026)
        "aim_question_set_answers_enabled",  # a question set's questions answered (7 Dec 2026)
        "chat_continuation_enabled",  # W19: chat's intent step (continuation or new question, which form) (7 Dec 2026)
        "chat_project_facts_enabled",  # W19 F2: project facts join chat's prompt (app and local only) (8 Dec 2026)
        "chat_calc_check_enabled",  # goal 6: the calculation instruction joins every chat lane's prompt (16 Dec 2026)
        "aim_contract_drafting_enabled",  # #2315: the contract checklist and the comment bar's conflict sentence (16 Dec 2026)
        "chat_answer_shape_enabled",  # W19 P9-2: one visual instruction, visuals as data, history lines, question-led synthesis (8 Dec 2026)
        "chat_evidence_labels_enabled",  # W19 P9-3: chat answers labelled per section, unchecked reasoning kept (8 Dec 2026)
        "technical_query_sheet_enabled",  # what is asked, the whole rule and what changes it, collected before a reply is decided (27 Dec 2026)
        "technical_query_chooser_enabled",  # a fresh session picks between two readings by the clause, not told which one the reply uses (27 Dec 2026)
        "aim_picture_reading_first_enabled",  # what the AI reviewer is given first on a scanned page (8 Dec 2026)
    }
)


def is_switch(name: str, kind: type) -> bool:
    """A setting is an AI switch when its name names an AI step and it turns
    the step on or off, or chooses the engine that answers it."""
    if name in NAMED_SWITCHES:
        return kind is bool
    if not AI_WORDS.search(name):
        return False
    return (kind is bool and name.endswith("_enabled")) or (
        kind is str and name.endswith(("_provider", "_reader", "_engine")))


def config_switches() -> dict[str, str]:
    """{name: default as text} for every AI switch in the code."""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.config import Settings
    return {name: str(field.default) for name, field in Settings.model_fields.items()
            if is_switch(name, field.annotation)}


def register_switches(text: str) -> dict[str, str]:
    """{name: default} from the register's switch table (rows under the
    switch heading whose first two cells are code-quoted)."""
    _, _, section = text.partition(SWITCH_HEADING)
    out = {}
    for line in section.splitlines():
        if line.startswith("## "):
            break
        match = _ROW.match(line)
        if match:
            out[match.group(1)] = match.group(2)
    return out


def problems() -> list[str]:
    found = [f"missing control file: docs/security/{name}"
             for name in CONTROL_FILES if not (DOCS / name).is_file()]
    if not REGISTER.is_file():
        return found
    listed = register_switches(REGISTER.read_text(encoding="utf-8"))
    actual = config_switches()
    for name in sorted(set(actual) - set(listed)):
        found.append(f"AI switch not in the register: {name} (default {actual[name]})")
    for name in sorted(set(listed) - set(actual)):
        found.append(f"register lists a switch config.py does not have: {name}")
    for name in sorted(set(actual) & set(listed)):
        if actual[name] != listed[name]:
            found.append(f"default differs for {name}: config.py {actual[name]}, register {listed[name]}")
    return found


def main() -> int:
    found = problems()
    for line in found:
        print(f"FAIL: {line}")
    if not found:
        print(f"OK: docs/security has all {len(CONTROL_FILES)} files and the AI register "
              f"matches the {len(config_switches())} AI switches in config.py")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
