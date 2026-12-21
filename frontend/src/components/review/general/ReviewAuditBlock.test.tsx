/** The Audit block of "How this review was made": asks only on the button, shows the server's counts and the failing checks. Invented values. */
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { generalReview, type ReviewAudit } from "../../../api/generalReview";
import { ReviewAuditBlock, auditChip, auditLine } from "./ReviewAuditBlock";

const audit: ReviewAudit = {
  run_id: "g1",
  counts: { PASS: 30, FAIL: 1, WARN: 1, "CANNOT CHECK": 2, INFO: 3 },
  checks: [
    { id: "second_look", group: "how", name: "The second look at faults", status: "FAIL", words: "2 findings without a record.", evidence: {} },
    { id: "duplicate_clause", group: "comments", name: "Possible duplicates (same clause)", status: "WARN", words: "1 clause twice.", evidence: {} },
  ],
  failing: [{ id: "second_look", name: "The second look at faults", words: "2 findings without a record." }],
  withheld: 1,
  summary: "x",
};

afterEach(() => vi.restoreAllMocks());

describe("Audit block", () => {
  it("asks nothing until the button is pressed, then shows the counts and the failing checks", async () => {
    const spy = vi.spyOn(generalReview, "audit").mockResolvedValue({ ok: true, data: audit });
    render(<ReviewAuditBlock runId="g1" />);
    expect(spy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Check this review" }));
    expect(await screen.findByTestId("how-audit-result")).toHaveTextContent("30 pass, 1 fail, 1 to look at, 2 cannot be checked");
    expect(spy).toHaveBeenCalledWith("g1");
    expect(screen.getByTestId("how-audit-failing")).toHaveTextContent("The second look at faults: 2 findings without a record.");
    expect(screen.getByTestId("how-audit-look")).toHaveTextContent("Possible duplicates");
    expect(screen.getByText(/1 document\(s\) you may not open are counted, not named/)).toBeInTheDocument();
  });

  it("says the server's words when the check cannot run", async () => {
    vi.spyOn(generalReview, "audit").mockResolvedValue({ ok: false, disconnected: false, error: { code: "not_found", message: "No such review." } } as never);
    render(<ReviewAuditBlock runId="g1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check this review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No such review.");
  });

  it("never shows Pass when a check could not run", async () => {
    const partly: ReviewAudit = {
      ...audit,
      counts: { PASS: 30, FAIL: 0, WARN: 0, "CANNOT CHECK": 2, INFO: 0 },
      checks: [{ id: "plan_kind", group: "name", name: "The plan names the same kind", status: "CANNOT CHECK", words: "No plan is stored.", evidence: {} }],
      failing: [],
    };
    expect(auditChip(partly)).toBe("Passed 30, could not check 2");
    expect(auditChip({ ...partly, counts: { ...partly.counts, "CANNOT CHECK": 0 } })).toBe("Pass");
    expect(auditChip(audit)).toBe("Fail");
    vi.spyOn(generalReview, "audit").mockResolvedValue({ ok: true, data: partly });
    render(<ReviewAuditBlock runId="g1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check this review" }));
    expect(await screen.findByTestId("how-audit-chip")).toHaveTextContent("Passed 30, could not check 2");
    expect(screen.getByTestId("how-audit-chip")).not.toHaveTextContent(/^Pass$/);
    expect(screen.getByTestId("how-audit-unknown")).toHaveTextContent("Could not check - The plan names the same kind: No plan is stored.");
  });

  it("counts in words", () => {
    expect(auditLine(audit)).toBe("30 pass, 1 fail, 1 to look at, 2 cannot be checked");
  });
});
