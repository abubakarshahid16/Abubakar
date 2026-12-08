/**
 * W19 P9-3: the evidence label of a section of a chat answer (owner decision of 8 Dec 2026, #1584).
 *
 * DRAWN ONLY FROM THE SERVER'S RECORD (`verification.evidence_labels.sections`, written by backend/app/answer_sections.py after
 * code checked the section's quotes, figures and clause numbers), never from the answer's text: a label-like line written by the
 * AI, a web page or the local model is shown as the characters it is (REVIEW.md, 7 Dec, #2194). Each record names the line it is
 * drawn above and that line's SHA-256; only the eight classes are drawn. Every word is a React text node, never HTML.
 */
import type { ChatEvidenceSection } from "../../types/api";
import { sha256Hex } from "./visual/visualSpec";

export const EVIDENCE_CLASSES = [
  "verified contract fact",
  "verified standard requirement",
  "source-supported AI interpretation",
  "general engineering knowledge",
  "AI recommendation/opinion",
  "calculated by code",
  "owner assumption",
  "unverified, needs confirmation",
] as const;

export type EvidenceClass = (typeof EVIDENCE_CLASSES)[number];
export type PlacedLabel = { label: EvidenceClass; why: string | null };

/** Which line each recorded label is drawn above: the recorded line when its hash matches, else the next line (in order) whose
 *  hash does, else the recorded line. A record naming no known class, or out of range, is not drawn. */
export function placeLabels(lines: readonly string[], sections: readonly ChatEvidenceSection[] | null | undefined): Map<number, PlacedLabel> {
  const placed = new Map<number, PlacedLabel>();
  if (!sections?.length) return placed;
  const hashes = new Map<number, string>();
  const hashOf = (i: number) => {
    if (!hashes.has(i)) hashes.set(i, sha256Hex(lines[i].trim()));
    return hashes.get(i)!;
  };
  let from = 0;
  for (const s of sections) {
    const label = EVIDENCE_CLASSES.find((c) => c === s.label);
    if (!label || !Number.isInteger(s.line) || s.line < 0 || s.line >= lines.length) continue;
    let at = s.line;
    if (hashOf(at) !== s.anchor) {
      let k = Math.max(from, 0);
      while (k < lines.length && hashOf(k) !== s.anchor) k++;
      if (k < lines.length) at = k;
    }
    if (!placed.has(at)) placed.set(at, { label, why: typeof s.why === "string" ? s.why : null });
    from = at + 1;
  }
  return placed;
}

function tone(label: EvidenceClass): string {
  if (label === "verified contract fact" || label === "verified standard requirement" || label === "calculated by code") {
    return "border-signal-500/40 text-signal-300";
  }
  if (label === "unverified, needs confirmation") return "border-warn-500/50 text-warn-500";
  return "border-info-500/40 text-info-500";
}

export function EvidenceLabel({ label, why }: PlacedLabel) {
  return (
    <p className="mt-1 text-xs" data-evidence={label}>
      <span className={`inline-block rounded-[var(--radius-sm)] border px-1.5 py-0.5 font-medium ${tone(label)}`}>
        Basis: {label}
      </span>
      {why ? <span className="ms-1.5 text-slateish-500">({why})</span> : null}
    </p>
  );
}
