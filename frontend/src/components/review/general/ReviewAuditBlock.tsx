/**
 * The "Audit" block of "How this review was made" (owner, 16 Dec 2026): what CODE can check about this finished review - pages read,
 * the paper's name, the rule books, each point, the comments, how it was made, the counts and the CRS file. It asks the server only
 * when the button is pressed (the audit builds the file in memory, so it is not run on every page open). Nothing is computed here:
 * the counts and the sentences are the server's. What only a reader can judge (KEEP / WEAK / WRONG per point) is not here.
 */
import { useState } from "react";

import { type ReviewAudit, generalReview } from "../../../api/generalReview";
import { LinkButton, StatusChip } from "../../kit/Kit";

export function auditLine(a: ReviewAudit): string {
  const c = a.counts;
  return `${c.PASS} pass, ${c.FAIL} fail, ${c.WARN} to look at, ${c["CANNOT CHECK"]} cannot be checked`;
}

/** The chip: "Pass" only when every check ran; a check that could not run is never hidden under a Pass. */
export function auditChip(a: ReviewAudit): string {
  const c = a.counts;
  if (c.FAIL > 0) return "Fail";
  if (c["CANNOT CHECK"] > 0) return `Passed ${c.PASS}, could not check ${c["CANNOT CHECK"]}`;
  return "Pass";
}

export function ReviewAuditBlock({ runId }: { runId: string }) {
  const [audit, setAudit] = useState<ReviewAudit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    setError(null);
    const res = await generalReview.audit(runId);
    setBusy(false);
    if (res.ok) setAudit(res.data);
    else setError(res.error.message || "The check could not run.");
  };
  const looks = audit ? audit.checks.filter((c) => c.status === "WARN") : [];
  const unknown = audit ? audit.checks.filter((c) => c.status === "CANNOT CHECK") : [];
  return (
    <section aria-label="Audit" data-testid="how-audit" className="kit-card space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-slateish-100">Audit</h3>
        <LinkButton tone="action" onClick={() => void run()} disabled={busy}>{busy ? "Checking..." : audit ? "Check again" : "Check this review"}</LinkButton>
      </div>
      {!audit && !error && <p className="text-xs text-slateish-300">Code checks the pages read, the paper's name, the rule books, every point, the comments, the steps, the counts and the file.</p>}
      {error && <p role="alert" className="text-sm text-slateish-200">{error}</p>}
      {audit && (
        <div data-testid="how-audit-result" className="space-y-2">
          <p className="text-sm text-slateish-100">
            <StatusChip word={auditChip(audit)} testId="how-audit-chip" /> {auditLine(audit)}.
          </p>
          {audit.failing.length > 0 && (
            <ul data-testid="how-audit-failing" className="list-disc space-y-1 pl-5 text-sm text-slateish-200">
              {audit.failing.map((f) => <li key={f.id}><span className="font-semibold">{f.name}:</span> {f.words}</li>)}
            </ul>
          )}
          {looks.length > 0 && (
            <ul data-testid="how-audit-look" className="list-disc space-y-1 pl-5 text-xs text-slateish-300">
              {looks.map((f) => <li key={f.id}>To look at - {f.name}: {f.words}</li>)}
            </ul>
          )}
          {unknown.length > 0 && (
            <ul data-testid="how-audit-unknown" className="list-disc space-y-1 pl-5 text-xs text-slateish-300">
              {unknown.map((f) => <li key={f.id}>Could not check - {f.name}: {f.words}</li>)}
            </ul>
          )}
          {audit.withheld > 0 && <p className="text-xs text-slateish-300">{audit.withheld} document(s) you may not open are counted, not named.</p>}
          <p className="text-xs text-slateish-300">Whether each point is right is for an engineer or an independent reviewer to say, not this check.</p>
        </div>
      )}
    </section>
  );
}
