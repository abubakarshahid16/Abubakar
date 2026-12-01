// Kept apart from technicalQueryQuestion.ts (which the first page load carries): only the query page, loaded on demand, needs these.
import { currentSources } from "./technicalQueryQuestion";

/** Which engine wrote the reply, in plain sight beside it and never naming a model file (owner's second reviewer, 1 Dec 2026: the
 *  screen must say whether Claude or the AI on this computer answered; the model's own name stays in the "How this was made" fold). */
export function draftEngine(d: { system?: boolean | null; model?: string | null } | null | undefined): string | null {
  if (!d) return null;
  if (d.system === false) return "Written by an engineer.";
  if (d.system !== true) return null;
  if (/through mcp/i.test(d.model ?? "")) return "Written by Claude, through the Claude app connected to this computer (no API cost).";
  if (/claude/i.test(d.model ?? "")) return "Written by Claude (paid credit).";
  // no recorded model: nothing can be said about where it was written (never an unverified "nothing was sent")
  return (d.model ?? "").trim() ? "Written by the AI on this computer (free; nothing was sent)." : null;
}

/** Who wrote a draft, in plain words, and whether it used paid credit (owner, 26 Nov 2026: "say which one writes it"). */
export function draftAuthor(d: { system?: boolean | null; model?: string | null } | null | undefined): string | null {
  if (!d) return null;
  if (d.system === false) return "Written by an engineer.";
  if (d.system !== true) return null;
  // builder A: the automatic draft is always the local model and needs no credit; a Claude draft is only an engineer's own request
  // the connected Claude app (MCP) costs nothing; only the Claude API uses paid credit (package 007, 1 Dec 2026)
  if (/through mcp/i.test(d.model ?? "")) return "Written by Claude, through the Claude app connected to this computer, from the sources found (no API cost).";
  if (/claude/i.test(d.model ?? "")) return "Written by Claude from the sources found (uses paid credit).";
  return `Written by ${d.model ? `${d.model}, the AI on this computer,` : "the AI on this computer"} from the sources found (no credit needed).`;
}

export type StepState = "done" | "working" | "todo" | "stale" | "warn";
export interface Step { label: string; state: StepState }

/** Three steps and the approval, each with its own mark (owner: instead of the dense status sentence). */
export function querySteps(q: {
  status: string;
  drafts?: Array<{ citations_json?: string | null }> | null;
  evidence?: { for_current_question?: boolean | null }[] | null;
  ready?: { evidence?: string | null; draft?: string | null; draft_fresh?: boolean | null; draft_old?: boolean | null; marks?: string[] | null } | null;
}, askText: string): Step[] {
  const approved = ["approved", "send_pending", "sent", "awaiting_confirmation", "resolved"].includes(q.status);
  const sources = currentSources(q.evidence).length;
  return [
    { label: "Question found", state: askText.trim() ? "done" : "todo" },
    { label: "Sources found", state: q.ready?.evidence === "refreshing" ? "working" : sources ? "done" : "todo" },
    q.ready?.draft === "refreshing" ? { label: "Reply written", state: "working" }
      : !q.drafts?.length ? { label: "Reply written", state: "todo" }
      // the only reply is an old one whose rewrite was stopped (the server's draft_old): there is no valid current reply, never a tick
      : q.ready?.draft_old ? { label: "Reply written: only an old reply, not the one to send", state: "stale" }
      // ticked only when the reply answers the CURRENT question (H's review of the owner's file, Q4): a reply to an earlier wording is said so
      : q.ready?.draft_fresh === false ? { label: "Reply written", state: "stale" }
      // a reply that cites no source is written, but not ready: never a plain tick (F's walk, 27 Nov 2026)
      : citesNoSource(q.drafts[q.drafts.length - 1]) ? { label: "Reply written: uses no source yet", state: "warn" }
      // a reply that leaves numbered requests unanswered is written, but never ticked as done (the server's own mark says which)
      : (q.ready?.marks ?? []).some((m) => UNANSWERED.test(m)) ? { label: "Reply written: some requests have no answer", state: "warn" }
      : { label: "Reply written", state: "done" },
    { label: "Approved", state: approved ? "done" : "todo" },
  ];
}

/** The server's marks for a reply that leaves numbered requests unanswered (technical_query_auto.unanswered_mark). */
export const UNANSWERED = /^The reply does not (?:answer question|say which of the numbered)/;

/** The latest reply cites no source: its citations are empty (an unreadable record counts as none). */
function citesNoSource(draft: { citations_json?: string | null } | undefined): boolean {
  try {
    const cited = JSON.parse(draft?.citations_json || "[]");
    return !Array.isArray(cited) || cited.length === 0;
  } catch {
    return true;
  }
}
