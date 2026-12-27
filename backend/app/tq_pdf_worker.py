"""The PDF worker (reviewer A of #2325, round 4): ONE job on a contractor PDF (fill it, draw its pages, measure or read its layout) in a short-lived process
of its own, started by `technical_query_return._in_worker`. It reads a JSON line and the PDF's bytes on standard input and writes a
JSON line and the result's bytes on standard output. It sets its own memory and processor-time limits first, and imports no
settings, database or secrets: only `technical_query_return` and `tq_word_copy`, which loads those only where they are used, never here."""

from __future__ import annotations

import contextlib
import json
import os
import sys


def _limit() -> None:
    import resource

    memory = int(os.environ.get("TQ_PDF_WORKER_MEMORY", "0") or 0)
    seconds = int(os.environ.get("TQ_PDF_WORKER_SECONDS", "0") or 0)
    for name, value in (("RLIMIT_AS", memory), ("RLIMIT_DATA", memory), ("RLIMIT_CPU", seconds)):
        if value and hasattr(resource, name):
            # a system that does not enforce a limit (macOS for memory) refuses it: the wall-clock stop remains
            with contextlib.suppress(ValueError, OSError):
                resource.setrlimit(getattr(resource, name), (value, value))


def main() -> int:
    _limit()
    answer = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # anything the PDF library prints goes to the discarded error stream, never into the answer
    job = json.loads(sys.stdin.buffer.readline())
    data = sys.stdin.buffer.read()
    from app import technical_query_return as R

    body = b""
    try:
        if job.get("op") == "fill":
            paras = [R.Para(runs=[(str(t), bool(b), bool(h)) for t, b, h in p["runs"]], prefix=str(p["prefix"])) for p in job["paras"]]
            body, done = R._fill_pdf_here(data, paras, bool(job.get("draft")))
            reply = {"ok": True, "done": done}
        elif job.get("op") == "pages":
            pages, total = R._pdf_pages_here(data)
            reply = {"ok": True, "pages": pages, "total": total}
        elif job.get("op") == "overlap":
            from app import pdf_guard, tq_form_overlap

            first = int(job["own"])  # the contractor's own PDF stands before the filled one; 0: none
            theirs = None
            if first:
                with contextlib.suppress(Exception), pdf_guard.open_pdf(stream=data[:first], filetype="pdf") as own:
                    theirs = tq_form_overlap.known(own, R.MAX_VIEW_PAGES)  # one that cannot be read takes nothing off
            with pdf_guard.open_pdf(stream=data[first:], filetype="pdf") as filled:
                found = tq_form_overlap.pages(filled, theirs or set(), R.MAX_VIEW_PAGES)
                cut = bool(job.get("reply")) and tq_form_overlap.cut_off(filled, [str(x) for x in job["reply"]], R.MAX_PDF_PAGES)
            reply = {"ok": True, "overlap": found, "cut": cut}
        elif job.get("op") == "word":
            from app import tq_word_copy

            reply = {"ok": True, "form": tq_word_copy.read_form_here(data)}
        else:
            reply = {"ok": False}
    except R.FormError as exc:
        reply, body = {"ok": False, "form_error": str(exc)}, b""
    answer.write(json.dumps(reply).encode() + b"\n" + body)
    answer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
