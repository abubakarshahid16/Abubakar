/**
 * "How replies are approved" (owner, 22 Dec 2026): the client of `/api/technical-query-approval/*`
 * (backend/app/api/technical_query_approval.py). The SERVER enforces every rule (who may approve, which mode allows what, the bulk
 * cap, rows with warnings, rows a person may not open); these screens only mirror what it answers and show its refusals in its words.
 */
import { BASE, filenameFromContentDisposition, hasArrayField, markSession, request, signOutOn401, type Result } from "./core";

export type ApprovalMode = "individual" | "bulk" | "optional";

export interface ModeSetting {
  enabled: boolean;
  mode: ApprovalMode;
  changed_by: string | null;
  changed_at: string | null;
  modes: { mode: ApprovalMode; title: string; words: string }[];
  bulk_cap: number;
  can_change: boolean;
  can_approve: boolean;
}

export interface WaitingRow {
  query_id: string;
  ref: string;
  title: string | null;
  draft_id: string;
  version: number;
  ai_written: boolean;
  problem: string | null;
  warnings: string[];
}

export interface Waiting {
  mode: ApprovalMode;
  enabled: boolean;
  can_approve: boolean;
  cap: number;
  rows: WaitingRow[];
  not_shown: number;
  more: boolean;
}

export type Outcome = "approved" | "checked" | "left_out" | "refused" | "failed";

export interface BulkResult {
  batch_id: string;
  approved: number;
  checked: number;
  left_out: number;
  refused: number;
  failed: number;
  may_not_open: number;
  rows: { query_id: string; ref: string; outcome: Outcome; reason: string | null }[];
}

export interface ReplyApproval {
  query_id: string;
  draft_id: string | null;
  mode: ApprovalMode;
  enabled: boolean;
  state: "approved" | "approved_unrecorded" | "approval_unrecorded" | "changed_since_approval" | "not_approved" | "draft" | "no_reply";
  words: string;
  ai_written: boolean;
  version: number | null;
  checks: { by: string | null; role: string | null; at: string; mode: string }[];
  released_without_approval: number;
  can_approve: boolean;
  can_check: boolean;
  can_release: boolean;
  problem: string | null;
}

const isModeSetting = (b: unknown) => hasArrayField("modes")(b) && typeof (b as { mode?: unknown }).mode === "string";
const isReply = (b: unknown) => !!b && typeof b === "object" && typeof (b as { words?: unknown }).words === "string";

export const replyApproval = {
  mode: () => request<ModeSetting>("/technical-query-approval/mode", undefined, isModeSetting),
  setMode: (mode: ApprovalMode) =>
    request<ModeSetting>("/technical-query-approval/mode", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode }) }, isModeSetting),
  waiting: () => request<Waiting>("/technical-query-approval/waiting", undefined, hasArrayField("rows")),
  bulk: (items: { query_id: string; draft_id: string }[], includeWarnings: boolean) =>
    request<BulkResult>("/technical-query-approval/bulk", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items, include_warnings: includeWarnings }),
    }, hasArrayField("rows")),
  reply: (queryId: string) => request<ReplyApproval>(`/technical-query-approval/${encodeURIComponent(queryId)}`, undefined, isReply),
  check: (queryId: string, draftId: string) =>
    request<ReplyApproval>(`/technical-query-approval/${encodeURIComponent(queryId)}/check`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ draft_id: draftId }),
    }, isReply),
};

/** Optional mode: the reply file before approval (a POST: the server records each file produced). Returns null when the browser got the
 *  file, or the reason in words. */
export async function downloadDraftReply(queryId: string): Promise<string | null> {
  const headers = new Headers();
  markSession(headers);
  let response: Response;
  try {
    response = await fetch(`${BASE}/technical-query-approval/${encodeURIComponent(queryId)}/release.docx`, { method: "POST", headers });
  } catch {
    return "The server could not be reached. Nothing was downloaded.";
  }
  if (!response.ok) {
    signOutOn401(response.status);
    let words = "The draft reply could not be downloaded.";
    try {
      const body = (await response.json()) as { detail?: { message?: string } | string };
      const said = typeof body.detail === "string" ? body.detail : body.detail?.message;
      if (said) words = `${words} ${said}`;
    } catch { /* the plain sentence stands */ }
    return words;
  }
  const blob = await response.blob();
  const name = filenameFromContentDisposition(response.headers.get("Content-Disposition")) ?? "draft-reply-not-approved.docx";
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
  return null;
}

/** The status chip's words for a query on the list: in Optional mode a reply waiting for approval reads "Draft (not approved)" (it may
 *  be downloaded, marked a draft, before anyone approves it), never "Approved"; otherwise the list's own words stand (`fallback`, which
 *  keeps "needs a person" and the rest). */
export function approvalChipWords(status: string, mode: ApprovalMode | null, fallback: string): string {
  if (mode === "optional" && status === "awaiting_review" && fallback === "Waiting for approval") return "Draft (not approved)";
  return fallback;
}

export type { Result };
