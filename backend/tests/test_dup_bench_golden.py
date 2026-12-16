"""PINNED OUTPUT of the duplicate-comment benchmark (ARCHITECTURE-CONSOLIDATION step 3, first commit): what a user gets, saved.

For each of the 15 invented benchmark cases (`tests/fixtures/synthetic/duplicates/`) and each of its routes, one run as a user runs
it (`tests/dup_bench/harness.run_once`, not permuted): the results page's JSON and every cell value of every sheet of the team
workbook, the client CRS and (the signed case) the contractor copy. Times, dates, ids, hashes and the throwaway folder are masked
(`normalise`); everything else must equal the file saved under `tests/golden/dup_bench/` BYTE FOR BYTE of the JSON.

The golden files are written from the code, not from the code under test compared with itself at test time: a change that moves
any row, word, count or cell fails here until its PR rewrites the file on purpose (DUP_GOLDEN_WRITE=1) and lists each changed case
with why. Invented benchmark data only (the fixtures' own text; no document of the library is read).
"""

from __future__ import annotations

import datetime as _dt
import io
import json
import os
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

from tests.dup_bench import harness as H

GOLDEN = Path(__file__).resolve().parent / "golden" / "dup_bench"
WRITE = os.environ.get("DUP_GOLDEN_WRITE") == "1"

#: Text that differs at each run by design: masked in every string (order matters: the widest first).
_MASKS = (
    (
        re.compile(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I
        ),
        "<uuid>",
    ),
    (
        re.compile(
            r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
        ),
        "<time>",
    ),
    (re.compile(r"\d{4}-\d{2}-\d{2}"), "<date>"),
    (
        re.compile(
            r"\b\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{4}(?:,? \d{1,2}:\d{2}(?::\d{2})?)?"
        ),
        "<date>",
    ),
    (re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"), "<clock>"),
    (re.compile(r"\b[0-9a-f]{12,}\b", re.I), "<hex>"),
    (re.compile(r"\b(?:aim|run|job|iss|rr)[-_][0-9a-f]{8,}"), "<id>"),
)
#: Keys whose VALUE is a time, a duration or a per-run id, whatever its shape: masked whole.
_VOLATILE_KEYS = re.compile(
    r"(^|_)(at|time|seconds|secs|elapsed|duration|ms|started|finished|created|updated|when|stamp|run_id|job_id|id_token|token|"
    r"sha256|hash|version_id|made_at|signed_at|issued_at)$",
    re.I,
)


def _mask_text(s: str, tmp: str) -> str:
    if tmp:
        s = s.replace(tmp, "<tmp>")
    for rx, to in _MASKS:
        s = rx.sub(to, s)
    return s


def normalise(obj, tmp: str = ""):
    """The value with what changes per run masked; dict keys sorted by `json.dumps`."""
    if isinstance(obj, dict):
        return {
            str(k): (
                "<masked>"
                if _VOLATILE_KEYS.search(str(k)) and v not in (None, "", [], {})
                else normalise(v, tmp)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [normalise(v, tmp) for v in obj]
    if isinstance(obj, (_dt.datetime, _dt.date, _dt.time)):
        return "<time>"
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, str):
        return _mask_text(obj, tmp)
    return obj


#: A sheet row whose first cell is one of these labels holds a time or a duration in the cells after it: those are masked.
_VOLATILE_ROW_LABELS = frozenset(
    {"seconds", "started", "finished", "took", "time", "duration"}
)


def cells(xlsx: bytes) -> dict:
    """Every sheet's every row of cell values (trailing empty cells dropped), in sheet order; a labelled time/duration masked."""
    wb = load_workbook(io.BytesIO(xlsx), read_only=True)
    out = {}
    for ws in wb.worksheets:
        rows: list = []
        timed: set[int] = (
            set()
        )  # the columns a table's header names as a time or a duration, until the table's blank row
        for row in ws.iter_rows(values_only=True):
            vals = list(row)
            while vals and vals[-1] in (None, ""):
                vals.pop()
            if not vals:
                timed = set()
            elif str(vals[0] or "").strip().lower() in _VOLATILE_ROW_LABELS:
                vals = [vals[0], *("<masked>" for _ in vals[1:])]
            elif any(
                str(v or "").strip().lower() in _VOLATILE_ROW_LABELS for v in vals
            ):
                timed = {
                    i
                    for i, v in enumerate(vals)
                    if str(v or "").strip().lower() in _VOLATILE_ROW_LABELS
                }
            elif timed:
                vals = [
                    "<masked>" if i in timed and v not in (None, "") else v
                    for i, v in enumerate(vals)
                ]
            rows.append(vals)
        while rows and not rows[-1]:
            rows.pop()
        out[ws.title] = rows
    return out


def snapshot(tmp: Path, case: dict, route: str) -> dict:
    run = H.run_once(tmp, case, route, raw=True)
    t = str(tmp)
    snap = {
        "case": case["id"],
        "route": route,
        "page": normalise(run["raw_page"], t),
        "files": {},
    }
    for name, (status, content) in sorted(run["raw_files"].items()):
        snap["files"][name] = {
            "status": status,
            "cells": normalise(cells(content), t) if content else None,
        }
    return snap


def _dump(obj) -> str:
    return (
        json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False, default=str)
        + "\n"
    )


def _params():
    return [(c, r) for c in H.load_cases() for r in H.routes_of(c)]


@pytest.mark.parametrize(
    "case,route", _params(), ids=[f"case{c['id']:02d}-{r}" for c, r in _params()]
)
def test_the_output_equals_the_pinned_golden_file(tmp_path, case, route):
    path = GOLDEN / f"case_{case['id']:02d}_{route}.json"
    got = _dump(snapshot(tmp_path, case, route))
    if WRITE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(got, encoding="utf-8")
    assert path.exists(), (
        f"no golden file {path.name}: write it with DUP_GOLDEN_WRITE=1"
    )
    want = path.read_text(encoding="utf-8")
    seen = os.environ.get(
        "DUP_GOLDEN_SEEN"
    )  # a folder to keep what this run produced, to diff by hand
    if seen and got != want:
        Path(seen).mkdir(parents=True, exist_ok=True)
        (Path(seen) / path.name).write_text(got, encoding="utf-8")
    assert got == want, (
        f"{path.name} differs from the pinned output (DUP_GOLDEN_WRITE=1 rewrites it; list why in the PR)"
    )


#: sha256 of each golden file as pinned BEFORE the issue record joined anything (architecture step 3's first commit).
BEFORE_JOINS = GOLDEN / "before_joins.json"


@pytest.fixture
def no_joins(monkeypatch):
    """The issue record joins nothing (`aim_review_issue_join.plan` finds no group and no cross-page match; step 4 is asked about no
    pair, `pairs`) for the whole run, the editor pass after it included: the run as the code before step 3 made it."""
    from app import aim_review_issue_join

    monkeypatch.setattr(aim_review_issue_join, "plan", lambda lines: ([], []))
    monkeypatch.setattr(aim_review_issue_join, "pairs", lambda lines, groups: [])


@pytest.mark.parametrize(
    "case,route", _params(), ids=[f"case{c['id']:02d}-{r}" for c, r in _params()]
)
def test_without_the_joins_every_output_is_byte_identical_to_before(
    tmp_path, no_joins, case, route
):
    """Step 3 changes what a user gets ONLY through the joins it records: with them taken away, the page and every cell of every
    file equal the output pinned before step 3, byte for byte of the JSON (so a Claude review with nothing to join is unchanged)."""
    import hashlib

    name = f"case_{case['id']:02d}_{route}.json"
    pinned = json.loads(BEFORE_JOINS.read_text(encoding="utf-8"))
    want = pinned["files"][name]
    got = _dump(snapshot(tmp_path, case, route))
    have = hashlib.sha256(got.encode("utf-8")).hexdigest()
    if os.environ.get("DUP_GOLDEN_WRITE") == "1" and have != want:  # re-pin (list why in the PR)
        pinned["files"][name] = have
        BEFORE_JOINS.write_text(json.dumps(pinned, indent=1) + "\n", encoding="utf-8")
        return
    assert have == want, name


def _without_joins_line(rows: list) -> list:
    """A sheet's rows with the joins' statement cell blanked (it is there only when a row is joined)."""
    out = []
    for r in rows:
        r = [None if "lines joined into" in str(c) else c for c in r]
        while r and r[-1] is None:
            r = r[:-1]
        out.append(r)
    return out


BEFORE_JOINS_NOTE = (
    "sha256 of each golden file as pinned before the issue-record joins (the first commit of architecture step 3); the output"
    " with the joins removed must equal it byte for byte"
)


def test_before_joins_holds_only_sha256_values():
    """The file the secret scanner lets through (`.gitleaks.toml`) holds only its commit and one sha256 hex value per golden file,
    so nothing else can hide there."""
    data = json.loads(BEFORE_JOINS.read_text(encoding="utf-8"))
    assert set(data) == {"commit", "files", "note"}
    assert data["note"] == BEFORE_JOINS_NOTE
    assert re.fullmatch(r"[0-9a-f]{7,40}", data["commit"])
    assert data["files"] and all(
        re.fullmatch(r"case_\d{2}_(app|api|local)\.json", k)
        and re.fullmatch(r"[0-9a-f]{64}", v)
        for k, v in data["files"].items()
    )


def _rows_by_lines(snap: dict) -> dict[tuple, dict]:
    page = snap["page"]
    return {
        (part, tuple(r.get("lines") or [r["n"]])): r
        for part in ("comments", "confirmations")
        for r in page.get(part) or []
    }


@pytest.mark.parametrize(
    "case,route", _params(), ids=[f"case{c['id']:02d}-{r}" for c, r in _params()]
)
def test_only_the_rows_of_a_joined_or_flagged_issue_differ(
    tmp_path, no_joins, case, route
):
    """The pinned output (with the joins) against the same run with the joins taken away: every point and the sheet All points are
    the same; a row none of whose lines the record joined or flagged is the same, word for word; every joined row is the union of
    the rows it replaced (nothing dropped), carries the team flag (code's, or the AI's of step 4), and the first sheet says how many
    lines were joined."""
    from app.aim_review_issue_join import AI_JOINED, JOINED, POSSIBLE, TWO_BOOKS

    def was_joined(r: dict) -> bool:
        return bool({JOINED, AI_JOINED} & set(r.get("issue_flags") or []))

    marks = (POSSIBLE.split("{", 1)[0], TWO_BOOKS.split("{", 1)[0])

    joined = json.loads(
        (GOLDEN / f"case_{case['id']:02d}_{route}.json").read_text(encoding="utf-8")
    )
    before = json.loads(_dump(snapshot(tmp_path, case, route)))
    assert joined["page"]["points"] == before["page"]["points"]
    for copy, f in joined["files"].items():
        if f["cells"] and "All points" in f["cells"]:
            assert _without_joins_line(f["cells"]["All points"]) == _without_joins_line(
                before["files"][copy]["cells"]["All points"]
            ), copy
    now, then = _rows_by_lines(joined), _rows_by_lines(before)
    touched = {
        n
        for (_part, lines), r in now.items()
        if any(
            x in (JOINED, AI_JOINED) or x.startswith(marks)
            for x in r.get("issue_flags") or []
        )
        for n in lines
    }
    for key, row in then.items():
        if not touched & set(key[1]):
            assert now.get(key) == row, key  # an untouched row: word for word
    for (part, lines), row in now.items():
        if was_joined(row):
            parts = [k for k in then if k[0] == part and set(k[1]) <= set(lines)]
            assert sorted(n for k in parts for n in k[1]) == list(lines), (
                lines
            )  # the union, nothing dropped
            assert len(parts) > 1
    n_joined = sum(len(lines) for (_p, lines), r in now.items() if was_joined(r))
    if n_joined:
        assert joined["page"]["issue_joins"]["lines"] == n_joined
        n_ai = joined["page"]["issue_joins"].get("ai_lines") or 0
        assert n_ai == sum(
            len(lines)
            for (_p, lines), r in now.items()
            if AI_JOINED in (r.get("issue_flags") or [])
        )
        said = f"{n_ai or n_joined} lines joined into"
        cells = joined["files"]["team"]["cells"]
        assert said in json.dumps(cells["Summary"])
        # the first sheet of the points, beside "N points reviewed, N in this file"
        third = cells["All points"][2]
        assert "points reviewed" in str(third[0]) and said in str(third[1])
        crs = joined["files"]["crs"]["cells"]
        if crs:
            assert f"{n_joined} points were the same point" in json.dumps(crs)
    else:
        assert "issue_joins" not in joined["page"]


def test_the_masks_catch_each_volatile_shape_and_keep_the_rest():
    """Planted: each per-run shape is masked; an invented sentence with numbers and tokens is kept as it is."""
    s = ("run aim-3f2a9c1d77 at 2026-12-16T10:11:12.345Z on 16 Dec 2026, 10:11 id 1b4e28ba-2fa1-11d2-883f-0016d3cca427"
         " sha 9f86d081884c7d659a2feaa0 /tmp/xyz/file")  # fmt: skip
    got = normalise(
        {"text": s, "made_at": "anything", "seconds": 1.5, "count": 3}, "/tmp/xyz"
    )
    assert got == {"text": "run <id> at <time> on <date> id <uuid> sha <hex> <tmp>/file", "made_at": "<masked>",
                   "seconds": "<masked>", "count": 3}  # fmt: skip
    keep = "Tag ZQ-101 design pressure 12.5 barg per clause 4.1; 3 points reviewed, 3 in this file"
    assert normalise(keep) == keep


def test_the_golden_files_hold_invented_benchmark_data_only():
    """Every token and paper line in a golden file comes from the invented fixtures; no file holds a path of this machine."""
    files = sorted(GOLDEN.glob("case_*.json"))
    assert len(files) == len(_params())
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert (
            "/Users/" not in text
            and "/private/" not in text
            and "/var/folders" not in text
        ), f.name
        assert "doc_dupb" in text, f.name  # the invented benchmark's own ids
