/** The live review centre's cancel button. Invented identifiers only. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ReviewRunSummary } from "../../../types/api";
import { ReviewJobControl } from "./ReviewJobControl";

const cancelJob = vi.fn();
vi.mock("../../../api/client", () => ({ reviews: { cancelJob: (...a: unknown[]) => cancelJob(...a) } }));

const run = (status: string, cancel_requested = false) =>
  ({ review_run_id: "run-1", status, job: { id: "job-1", cancel_requested } }) as unknown as ReviewRunSummary;

beforeEach(() => { cancelJob.mockReset(); });

describe("ReviewJobControl", () => {
  it("offers cancel on a running review and cancels it on request", async () => {
    cancelJob.mockResolvedValue({ ok: true, data: {} });
    const onChanged = vi.fn();
    render(<ReviewJobControl run={run("running")} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel this review" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(cancelJob).toHaveBeenCalledWith("job-1");
  });

  it("shows the server's answer when the cancel is refused", async () => {
    cancelJob.mockResolvedValue({ ok: false, error: { message: "invented refusal" } });
    const onChanged = vi.fn();
    render(<ReviewJobControl run={run("queued")} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel this review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("invented refusal");
    expect(onChanged).not.toHaveBeenCalled();
  });

  it("offers nothing once finished, or while a cancellation is pending", () => {
    const { container, rerender } = render(<ReviewJobControl run={run("completed")} onChanged={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ReviewJobControl run={run("running", true)} onChanged={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});
