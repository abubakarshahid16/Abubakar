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
    return "text-signal-300";
  }
  if (label === "unverified, needs confirmation") return "text-warn-500";
  return "text-slateish-400";
}

/** Each class in a manager's words (owner, 25 Dec 2026: the boxed "Basis: ..." lines stood before every answer). */
export const PLAIN_BASIS: Record<EvidenceClass, string> = {
  "verified contract fact": "From the contract, words found on the page",
  "verified standard requirement": "From the standard, words found on the page",
  "source-supported AI interpretation": "AI reading of the papers, to be checked",
  "general engineering knowledge": "General engineering knowledge, not from your papers",
  "AI recommendation/opinion": "AI advice",
  "calculated by code": "Worked out by the app",
  "owner assumption": "Your assumption",
  "unverified, needs confirmation": "Not confirmed: check before using",
};

/** One small quiet line for the part it belongs to; the full class and the reason stand in the closed "How I got this". */
export function EvidenceLabel({ label, why }: PlacedLabel) {
  return (
    <p className={`answer-basis ${tone(label)}`} data-evidence={label} title={why ?? undefined}>
      {PLAIN_BASIS[label]}
    </p>
  );
}

const SUMMARY = { kind: "summary" };

export const UNCONFIRMED: EvidenceClass = "unverified, needs confirmation";

/** The labels where they are read: after the part they speak of, every one of them, so no label is read as the next part's; one that repeats is
 *  said once, at the end of its last part. An opening nobody labelled, with labelled parts after it, is the AI's own summing-up and says so.
 *  `blocks` in the order they are drawn. */
export function quietLabels<B extends { kind: string }>(blocks: readonly B[]): B[] {
  type Evidence = B & PlacedLabel;
  const parts: { label: Evidence | null; body: B[] }[] = [{ label: null, body: [] }];
  for (const b of blocks) {
    if (b.kind === "evidence") parts.push({ label: b as Evidence, body: [] });
    else parts[parts.length - 1].body.push(b);
  }
  return parts.flatMap(({ label, body }, i) => {
    if (!label) return parts.length > 1 && body.some((b) => b.kind !== "heading") ? [...body, SUMMARY as unknown as B] : body;
    // the server labels the first line under a heading, so the next part's own heading still stands at the end of this one: the label goes before it
    let read = false;
    const at = body.findIndex((b) => (b.kind === "heading" || b.kind === "rule" ? read : ((read = true), false)));
    const own = at < 0 ? body : body.slice(0, at);
    // a repeated doubt is said each time; any other once, at the end of the last of its lines
    if (at < 0 && label.label !== UNCONFIRMED && parts[i + 1]?.label?.label === label.label) return body;
    return [...own, label, ...body.slice(own.length)];
  });
}
