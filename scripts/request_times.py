"""Which page is slow: the wait of each route, slowest first, from the server's own log (`backend/app/request_times.py`).

    python scripts/request_times.py [--hours 24] [--data-dir PATH] [--least 1]

p95 is the time that 95 of 100 requests stayed under. It only reads, and prints routes and numbers: no document, no person.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import request_times


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--hours", type=float, default=24)
    p.add_argument(
        "--data-dir", type=Path, help="the data folder; default: this app's own"
    )
    p.add_argument(
        "--least", type=int, default=1, help="leave out routes asked fewer times"
    )
    args = p.parse_args(argv)
    where = args.data_dir / "logs" if args.data_dir else None
    rows = [
        r for r in request_times.summary(args.hours, where) if r["count"] >= args.least
    ]
    if not rows:
        print(f"no request is written down for the last {args.hours:g} hours")
        return 1
    print(f"last {args.hours:g} hours, seconds until the answer began")
    print(f"{'p95':>8}{'middle':>8}{'worst':>8}{'asked':>8}{'failed':>8}  route")
    for r in rows:
        times = "".join(f"{r[k] / 1000:8.2f}" for k in ("p95_ms", "p50_ms", "worst_ms"))
        print(f"{times}{r['count']:8}{r['failed']:8}  {r['route']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
