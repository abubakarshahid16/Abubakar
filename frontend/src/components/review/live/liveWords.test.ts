import { describe, expect, it } from "vitest";

import { notFinishedWords } from "../workspace/ReviewWorkspace";
import type { ReviewRunSummary } from "../../../types/api";
import { CANCEL_SENTENCE, GENERIC_STOP, plainReason } from "./liveWords";

const FAULT = "The review stopped on an unexpected fault in its own process (MemoryError) and was not retried (a retry would pay again); some of this review's material had already gone to Claude before it stopped. Start it again.";

describe("a stored reason is shown as written unless the whole string is a code", () => {
  it("keeps a sentence that holds a class name, with its disclosure", () => {
    expect(plainReason(FAULT)).toBe(FAULT);
    expect(plainReason(FAULT)).toContain("had already gone to Claude");
  });
  it("keeps the engine's own stop sentences (switched off, cancelled)", () => {
    const off = "the general review is switched off on this install (REVIEW_OLD_ENGINE_ENABLED)";
    expect(plainReason(off)).toBe(off);
    expect(plainReason("cancelled by an engineer before it finished")).toBe("cancelled by an engineer before it finished");
  });
  it("drops a leading code from a sentence, keeps the sentence", () => {
    expect(plainReason("mcp_not_available: this review was planned on the app and that route is not open now.")).toBe("this review was planned on the app and that route is not open now.");
  });
  it("replaces a bare code", () => {
    for (const code of ["StepTimeLimit", "review_process_ended"]) expect(plainReason(code)).toBe(GENERIC_STOP);
    expect(plainReason("")).toBeNull();
  });
  it("a bare cancelled token is the plain cancel sentence", () => {
    for (const t of ["cancelled", "Cancelled", "canceled"]) expect(plainReason(t)).toBe(CANCEL_SENTENCE);
  });
  it("the failed-run line keeps the disclosure", () => {
    const run = { status: "failed", failure_reason: FAULT } as unknown as ReviewRunSummary;
    expect(notFinishedWords(run)).toContain("had already gone to Claude");
    expect(notFinishedWords({ status: "failed", failure_reason: "StepTimeLimit" } as unknown as ReviewRunSummary)).toBe(`This review failed: ${GENERIC_STOP}`);
  });
});
