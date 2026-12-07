/**
 * W17: the words of the live review centre. Pure: a stored code in, plain words out. Nothing is worked out here.
 */
import type { LiveCapabilityState, LiveFinding, LivePageState, LiveStepState } from "../../../api/documents";

export const NOT_YET = "Not yet available";

/** The page states the stored records support (Pending, Text read, Picture read, Text and picture read, Partially understood,
 *  Requires confirmation, Failed to read). */
export const PAGE_STATE_WORDS: Record<LivePageState, string> = {
  pending: "Pending",
  text_read: "Text read",
  picture_read: "Picture read",
  text_and_picture_read: "Text and picture read",
  partly_understood: "Partially understood",
  requires_confirmation: "Requires confirmation",
  failed: "Failed to read",
};

export const PAGE_STATE_WHY: Record<LivePageState, string> = {
  pending: "Nothing is stored for this page yet.",
  text_read: "Its text was read (text layer or local recognition). No picture reading is stored for it.",
  picture_read: "A picture reading of this page is stored. It is an AI reading, to be checked.",
  text_and_picture_read: "Both its text and a picture reading are stored. The picture reading is an AI reading, to be checked.",
  partly_understood: "Part of this page was read; another part (for example a picture on it) was not.",
  requires_confirmation: "The review asks a question about this page that a person must answer.",
  failed: "Neither text nor a picture reading came back for this page.",
};

export const CAPABILITY_WORDS: Record<LiveCapabilityState, string> = {
  pending: "Pending",
  active: "In progress",
  completed: "Completed",
  not_required: "Not required",
  requires_confirmation: "Requires confirmation",
  stopped: "Stopped here",
  failed: "Failed here",
};

export const STEP_WORDS: Record<LiveStepState, string> = {
  pending: "Pending", active: "In progress", completed: "Completed", stopped: "Stopped here", failed: "Failed here",
};

/** A stored reason that is only a technical code (a class name, a snake_case code) is never shown: a plain sentence stands in. */
export const GENERIC_STOP = "The review stopped on an error and was not retried; start it again.";
export const CANCEL_SENTENCE = "This review was cancelled before it finished.";
export function plainReason(reason: string | null | undefined): string | null {
  const said = (reason ?? "").trim();
  if (!said) return null;
  if (/^cancell?ed$/i.test(said)) return CANCEL_SENTENCE;
  // a reason is a CODE only when the whole string is one token ("StepTimeLimit", "review_process_ended"); any sentence is shown as written
  if (!/\s/.test(said)) return GENERIC_STOP;
  return said.replace(/^[A-Za-z_.]+:\s+(?=\S+\s)/, "");
}

/** A finding's stage: kept apart, never "approved". */
export function stageWords(f: Pick<LiveFinding, "stage" | "independent_check">): { stage: string; check: string } {
  const stage = f.stage === "draft_sheet" ? "Draft comment sheet (AI, to be checked)" : "Preliminary (kept off the sheet)";
  const check = f.independent_check === "agree" ? "Second reader agreed"
    : f.independent_check === "readers_differ" ? "Readers differ: needs a person"
    : f.independent_check === "second_reader" ? "Second reader's record stored"
    : "No second reader recorded";
  return { stage, check };
}

/** "3 of 10 pages" style; a total that is not stored renders as nothing (never 0). */
export function ofWords(n: number, total: number | null | undefined, what: string): string {
  return total == null ? `${n} ${what}` : `${n} of ${total} ${what}`;
}
