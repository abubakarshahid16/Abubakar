// Kept apart from technicalQueryQuestion.ts (which the first page load carries): only the query page, loaded on demand, needs these.
import { currentSources } from "./technicalQueryQuestion";

/** The model name the connected Claude app reported, after the server's `claude_host.MODEL_PREFIX` ("claude (through MCP) <name>"). */
const MCP_PREFIX = /^claude \(through mcp\)\s*/i;
/** A record without a model name (an older draft, or an app that reported none): the words reviews and chat use (`model_words`). */
export const NOT_RECORDED = "model not recorded";
const SAFE_NAME = /^[A-Za-z0-9._:-]+(?: [A-Za-z0-9._:-]+)*$/;

/** The model name as shown, by the server's `model_words.safe_name` rule; anything else is "model not recorded". */
function safeName(name: string | null | undefined): string {
  const n = (name ?? "").trim();
  return !n || n.length > 60 || !SAFE_NAME.test(n) || "=+-@".includes(n[0]) || /not (?:reported|recorded)/i.test(n) ? NOT_RECORDED : n;
}

/** WHICH MODEL WROTE IT, from the draft's own run record, never from a setting (owner, 16 Dec 2026: "every answer must show which
 *  model generated it"). The server's sentence (`written_by`, `technical_query_writer` through `model_words`: the same words reviews
 *  and chat use) is shown when it is sent; this mirror reads the stored `model` the same way for a draft without it. */
export function draftEngine(d: { system?: boolean | null; model?: string | null; written_by?: string | null } | null | undefined): string | null {
  if (!d) return null;
  if (d.written_by) return d.written_by;
  if (d.system === false) return "Written by an engineer.";
  if (d.system !== true) return null;
  const model = (d.model ?? "").trim();
  if (!model) return `Written by an AI (${NOT_RECORDED}).`;
  if (/\(through mcp/i.test(model)) {
    const name = MCP_PREFIX.test(model) ? model.replace(MCP_PREFIX, "").trim() : "";
    return `Written by Claude (${safeName(name)}) through the Claude app.`;
  }
  if (/claude/i.test(model)) return `Written by Claude (${safeName(model)}) through the Claude API.`;
  return `Written by the AI on this computer (earlier version, ${safeName(model)}).`;
}

/** Who wrote a draft, for the "How this was made" fold: the same run-record words as `draftEngine`. */
export function draftAuthor(d: { system?: boolean | null; model?: string | null } | null | undefined): string | null {
  return draftEngine(d);
}

/** Was this reply written by the local model (a recorded model that is not Claude)? The page then offers the Claude app's reply. */
export function writtenLocally(d: { system?: boolean | null; model?: string | null } | null | undefined): boolean {
  const model = (d?.model ?? "").trim();
  return d?.system === true && Boolean(model) && !/claude/i.test(model);
}


/** How many sources the reply cites are shown open by default; the rest are folded with their count (owner, 16 Dec 2026). */
export const TOP_SOURCES = 5;

/** One line saying WHY a source is there, from what the server recorded about it (never a judgement of its content). */
export function sourceWhy(e: { named_number?: string | null; item_no?: number | null; match_count?: number | null; match_terms?: number | null; source_kind?: string | null } | null | undefined): string | null {
  if (!e) return null;
  if (e.named_number) return `Why: the query names this document (${e.named_number}).`;
  const kind = e.source_kind ? ` (${e.source_kind})` : "";
  const words = e.match_terms ? `; it holds ${e.match_count ?? 0} of the question's ${e.match_terms} key words` : "";
  return `Why: found by the search${kind}${e.item_no ? ` for request ${e.item_no}` : ""}${words}.`;
}

/** Said in plain words when the Claude app is not there to write the reply (never a silent fall back to the local model). */
export const APP_AWAY = "Waiting for the Claude app. Open the Claude app on this computer and try again.";

type Engines = { claude?: { available?: boolean | null; via?: string | null; connected?: boolean | null } | null; local?: { available?: boolean | null } | null; claude_only?: boolean | null } | null | undefined;

/** The Claude app lane is on but the app is not connected now: a press waits for it. */
export function appAway(engines: Engines): boolean {
  return engines?.claude?.connected === false || (engines?.claude?.via !== "mcp" && engines?.claude?.available === false);
}

export type StepState = "done" | "working" | "todo" | "stale" | "warn";
export interface Step { label: string; state: StepState }

/** The server's reason when a question is marked as answered after its reply was approved (`confirm-resolution`). */
export const AFTER_APPROVAL = "contractor or authorised internal confirmation";

/** Three steps and the approval, each with its own mark (owner: instead of the dense status sentence). */
export function querySteps(q: {
  status: string;
  resolution_reason?: string | null;
  drafts?: Array<{ citations_json?: string | null }> | null;
  evidence?: { for_current_question?: boolean | null }[] | null;
  ready?: { evidence?: string | null; draft?: string | null; draft_fresh?: boolean | null; draft_old?: boolean | null; marks?: string[] | null } | null;
}, askText: string): Step[] {
  const approved = ["approved", "send_pending", "sent", "awaiting_confirmation"].includes(q.status);
  // closed by a person after its approved reply went out, or because a reply existed elsewhere: only the first was approved here
  const closed = q.status === "resolved", closedApproved = closed && q.resolution_reason === AFTER_APPROVAL;
  const sources = currentSources(q.evidence).length;
  return [
    { label: "Question found", state: askText.trim() ? "done" : "todo" },
    { label: "Sources found", state: q.ready?.evidence === "refreshing" ? "working" : sources ? "done" : "todo" },
    q.ready?.draft === "refreshing" || q.ready?.draft === "waiting_app" ? { label: "Reply written", state: "working" }
      : !q.drafts?.length ? { label: "Reply written", state: "todo" }
      // the only reply is an old one whose rewrite was stopped (the server's draft_old): there is no valid current reply, never a tick
      : q.ready?.draft_old ? { label: "Reply written: only an old reply, not the one to send", state: "stale" }
      // ticked only when the reply answers the CURRENT question (H's review of the owner's file, Q4): a reply to an earlier wording is said so
      : q.ready?.draft_fresh === false ? { label: "Reply written", state: "stale" }
      // a reply that cites no source is written, but not ready: never a plain tick (F's walk, 27 Nov 2026)
      : citesNoSource(q.drafts[q.drafts.length - 1]) ? { label: "Reply written: uses no source yet", state: "warn" }
      // a reply that leaves numbered requests unanswered is written, but never ticked as done (the server's own mark says which), until a person approved it
      : !approved && !closedApproved && (q.ready?.marks ?? []).some((m) => UNANSWERED.test(m)) ? { label: "Reply written: check by hand that every request is answered", state: "warn" }
      : { label: "Reply written", state: "done" },
    closed && !closedApproved ? { label: /^(a reply is on record|an approved COMPANY reply)/.test(q.resolution_reason ?? "") ? "Answered outside the app" : "Closed without an approval here", state: "done" } : { label: "Approved", state: approved || closedApproved ? "done" : "todo" },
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

/** Claude's sign-in on the computer that runs the app is about to end (its latest day is known; it may end up to three days earlier). */
export function signInNote(ends: string | null | undefined, today: string | null | undefined): string | null {
  if (!ends) return null;
  if (ends === "signed out") return "Claude is not signed in on the app\u2019s computer";
  const left = Math.round((Date.parse(ends) - Date.parse(today || new Date().toISOString().slice(0, 10))) / 86400000);
  if (!(left <= 7)) return null;
  const day = new Date(ends).toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });
  return left < 0 ? "Claude\u2019s sign-in on the app\u2019s computer has ended" : `Claude\u2019s sign-in on the app\u2019s computer ends by ${day}, perhaps up to three days earlier`;
}
