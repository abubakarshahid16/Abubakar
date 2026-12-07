/**
 * W19 P9-3: the evidence label of a section of a chat answer (owner decision of 8 Dec 2026, #1584).
 *
 * The SERVER writes it (`backend/app/answer_sections.py`, `chip`) as a line of its own, in brackets the AI is never told
 * (U+27E6 / U+27E7), after code checked the section's quotes, figures and clause numbers. The screen draws only the eight
 * classes; any other text in those brackets stays as the characters it is. Every word is a React text node, never HTML.
 */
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

const LINE = /^⟦evidence: ([^;⟧\n]{1,60})(?:; ([^⟧\n]{1,400}))?⟧$/;

/** The label a line carries, or null when the line is not a code-written evidence label. */
export function evidenceLine(line: string): { label: EvidenceClass; why: string | null } | null {
  const m = LINE.exec(line.trim());
  if (!m) return null;
  const label = EVIDENCE_CLASSES.find((c) => c === m[1]);
  return label ? { label, why: m[2] ?? null } : null;
}

function tone(label: EvidenceClass): string {
  if (label === "verified contract fact" || label === "verified standard requirement" || label === "calculated by code") {
    return "border-signal-500/40 text-signal-300";
  }
  if (label === "unverified, needs confirmation") return "border-warn-500/50 text-warn-500";
  return "border-info-500/40 text-info-500";
}

export function EvidenceLabel({ label, why }: { label: EvidenceClass; why: string | null }) {
  return (
    <p className="mt-1 text-xs" data-evidence={label}>
      <span className={`inline-block rounded-[var(--radius-sm)] border px-1.5 py-0.5 font-medium ${tone(label)}`}>
        Basis: {label}
      </span>
      {why ? <span className="ms-1.5 text-slateish-500">({why})</span> : null}
    </p>
  );
}
