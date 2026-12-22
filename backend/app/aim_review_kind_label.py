"""ONE KIND OF PAPER ON THE REVIEW PAGE (16 Dec 2026). The library stores several labels for one paper that can disagree (its role,
guessed by file pattern; its class, guessed by pattern; its type, often empty). The review page shows ONE kind: the review's own
decided kind (`identity.kind`), with its status, and when a stored label disagrees a small note "library labels differ: ...". Read
only: no stored label is read back into the review or rewritten."""

from __future__ import annotations

import logging

DECIDED = "decided by the review's AI, to be checked"


def _fold(text) -> str:
    return " ".join(str(text or "").replace("_", " ").lower().split())


def _agrees(kind: str, label: str) -> bool:
    # whole words only (review A2 of #2315: "contract" is not "subcontract")
    return kind == label or f" {kind} " in f" {label} " or f" {label} " in f" {kind} "


def of(conn, paper_id: str, identity: dict) -> dict:
    """{"kind_status", "library_labels_note"} for the page; each None when there is nothing to say (null renders as nothing).
    `kind_status`: "decided by the review's AI, to be checked", or "confirmed by <who>" when a person confirmed the stored type."""
    kind = _fold((identity or {}).get("kind"))
    out = {"kind_status": None, "library_labels_note": None}
    if not kind:
        return out
    try:
        row = conn.execute(
            "SELECT document_role, doc_class, confirmed_by FROM document_classification WHERE document_id = ?",
            (paper_id,),
        ).fetchone()
    except Exception as exc:  # noqa: BLE001 - a note on the page never stops it
        logging.getLogger(__name__).info(
            "kind labels not read (%s)", type(exc).__name__
        )
        row = None
    who = str((row["confirmed_by"] if row else "") or "").strip()
    # "confirmed" only when the type the person confirmed IS the review's kind (review A of #2315: else the AI's guess reads as human)
    same = row is not None and any(
        _agrees(kind, _fold(row[col]))
        for col in ("document_role", "doc_class")
        if row[col]
    )
    out["kind_status"] = f"confirmed by {who}" if who and same else DECIDED
    if row is None:
        return out
    shown = [
        (name, str(row[col]).strip())
        for name, col in (("role", "document_role"), ("class", "doc_class"))
        if row[col] and str(row[col]).strip()
    ]
    if any(not _agrees(kind, _fold(v)) for _n, v in shown):
        words = ", ".join(f"{n} {v}" for n, v in shown)
        out["library_labels_note"] = (
            f"library labels differ: {words}{'' if who else ' (guessed)'}"
        )
    return out
