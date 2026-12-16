"""The duplicate-comment benchmark (ARCHITECTURE-CONSOLIDATION step 1): prints the metrics; exit 1 while the bar is not met.

    python scripts/dup_bench.py [--json FILE] [--write-baseline]

Runs `backend/tests/test_dup_bench.py` under the test suite's own isolation (`tests/conftest.py`: no `.env`, no network, a
throwaway database per run; the live database and ports are never touched), then prints per case and route: rows naming a
planted issue, extra rows (one issue on more than one row) / expected issues, false-merge rows (two issues on one row) / rows
naming an issue, silent loss (an issue on no row and not on All points), completeness and repeatability. Invented text only;
the output is counts.

--write-baseline replaces `backend/tests/dup_bench/baseline.json` with this run's counts (do it only in the PR that moves the
baseline, and say why). Exit: 0 the bar met, 1 the bar not met, 3 the benchmark itself failed (a hard check, not a result).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
ZERO_EXTRA, LABELLED_EXTRA = (1, 3, 6, 10, 14), (2, 7)


def _rate(n: int, d: int) -> str:
    return f"{n}/{d}" + (f" ({100 * n / d:.0f}%)" if d else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="also write the measured results here (counts only)")
    ap.add_argument(
        "--write-baseline",
        action="store_true",
        help="replace the recorded baseline with this run's counts",
    )
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(args.json or Path(tmp) / "dup_bench.json").resolve()
        env = {**os.environ, "DUP_BENCH_REPORT": str(report), "RAGINTEL_MIN_TESTS": "1"}
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_dup_bench.py"],
                              cwd=BACKEND, env=env, capture_output=True, text=True)  # fmt: skip
        if done.returncode != 0 or not report.exists():
            print(done.stdout[-3000:], done.stderr[-2000:], sep="\n")
            print("the benchmark itself failed (a hard check, not a result)")
            return 3
        got = json.loads(report.read_text(encoding="utf-8"))
    results = got["results"]
    print(
        f"{'case':>4} {'route':5} {'out':4} {'rows':>4} {'extra / expected':>17} {'false merge / rows':>19} {'loss':>4} complete repeat"
    )
    bar_fail = []
    for cid, res in sorted(results.items(), key=lambda kv: int(kv[0])):
        for route, r in res.items():
            s = r["score"]
            for out in ("team", "crs", "contractor"):
                if out not in s:
                    continue
                m = s[out]
                print(f"{cid:>4} {route:5} {out[:4]:4} {m['rows_naming']:>4} {_rate(m['extra_rows'], m['expected']):>17} "
                      f"{_rate(m['false_merge_rows'], m['rows_naming']):>19} {m['silent_loss']:>4} flagged {m.get('flagged_repeat', 0)} "
                      f"{'yes' if s['completeness_ok'] else 'NO':8} {'yes' if r['repeatable'] else 'NO'}")  # fmt: skip
                extra = m["extra_rows"]  # silent extra rows; a flagged repeat ("possibly the same as row") is reported apart
                if (
                    m["false_merge_rows"]
                    or m["silent_loss"]
                    or (int(cid) in (*ZERO_EXTRA, *LABELLED_EXTRA) and extra)
                ):
                    bar_fail.append(f"{cid}/{route}/{out}")
            if not (s["completeness_ok"] and r["repeatable"]):
                bar_fail.append(f"{cid}/{route}")
    print("\nper route (team rows):")
    for route, t in sorted(got["totals"].items()):
        print(f"  {route:5} cases {t['cases']}: extra rows {_rate(t['extra_rows'], t['expected'])} of expected issues (flagged repeats apart:"
              f" {t.get('flagged_repeat', 0)}); false merge "
              f"{_rate(t['false_merge_rows'], t['rows_naming'])} of rows naming an issue; silent loss {t['silent_loss']}; "
              f"complete {t['completeness_ok']}/{t['cases']}; repeatable {t['repeatable']}/{t['cases']}")  # fmt: skip
    if args.write_baseline:
        sys.path.insert(0, str(BACKEND))
        from tests.dup_bench import harness

        harness.BASELINE.write_text(
            json.dumps(harness.baseline_of(results), indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"baseline written: {harness.BASELINE.relative_to(REPO)}")
    print(
        f"\nbar: {'MET' if not bar_fail else 'NOT MET (' + ', '.join(sorted(set(bar_fail))) + ')'}"
    )
    return 0 if not bar_fail else 1


if __name__ == "__main__":
    sys.exit(main())
