import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as client from "../../api/client";
import type { ContractJobStatus } from "../../types/api";
import { ContractJobCard } from "./ContractJobCard";

afterEach(() => vi.restoreAllMocks());

const job = (over: Partial<ContractJobStatus>): ContractJobStatus => ({
  job_id: "j1", state: "running", batch: 3, batches: 16, documents_investigated: 18, documents_total: 91,
  label: "Contract documents: batch 3 of 16; documents investigated 18 of 91", error: null, ...over,
});

describe("a whole-contract investigation running in the background", () => {
  it("shows the stored progress from the job (so a refresh finds it where it is) and a Stop that cancels the job", async () => {
    vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: true, data: job({}) } as never);
    const stop = vi.spyOn(client.api, "cancelContractJob").mockResolvedValue({ ok: true, data: job({ label: "stopping" }) } as never);
    render(<ContractJobCard jobId="j1" />);
    await waitFor(() => expect(screen.getByTestId("contract-job-label")).toHaveTextContent("batch 3 of 16; documents investigated 18 of 91"));
    expect(screen.getByTestId("contract-job-count")).toHaveTextContent("18 of 91 contract documents investigated");
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(stop).toHaveBeenCalledWith("j1");
  });

  it("tells the chat to reload once when the job ends, so the finished answer takes this message's place", async () => {
    vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: true, data: job({ state: "done", label: "finished" }) } as never);
    const finished = vi.fn();
    render(<ContractJobCard jobId="j1" onFinished={finished} />);
    await waitFor(() => expect(finished).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("a message that only mirrors another request's job reloads the chat once too and says so when it ends", async () => {
    vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: true, data: job({ state: "cancelled" }) } as never);
    const finished = vi.fn();
    render(<ContractJobCard jobId="j1" mirror onFinished={finished} />);
    await waitFor(() => expect(screen.getByTestId("contract-job-label")).toHaveTextContent("That investigation was stopped."));
    expect(finished).toHaveBeenCalledTimes(1);
  });

  it("says stopped or failed, not Finished, after a cancelled or failed job", async () => {
    const spy = vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: true, data: job({ state: "failed" }) } as never);
    const { unmount } = render(<ContractJobCard jobId="j1" onFinished={() => {}} />);
    await waitFor(() => expect(screen.getByTestId("contract-job-label")).toHaveTextContent("The investigation failed."));
    unmount();
    spy.mockResolvedValue({ ok: true, data: job({ state: "cancelled" }) } as never);
    render(<ContractJobCard jobId="j1" onFinished={() => {}} />);
    await waitFor(() => expect(screen.getByTestId("contract-job-label")).toHaveTextContent("Stopped."));
  });

  it("a network drop, a 5xx or a 401 is not 'gone': it keeps polling with a reconnecting line and recovers", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const spy = vi.spyOn(client.api, "contractJob")
      .mockResolvedValueOnce({ ok: false, disconnected: true, error: { code: "internal", message: "x" } } as never)
      .mockResolvedValueOnce({ ok: false, disconnected: false, error: { code: "internal", message: "x" } } as never)
      .mockResolvedValue({ ok: true, data: job({}) } as never);
    render(<ContractJobCard jobId="j1" />);
    await waitFor(() => expect(screen.getByTestId("contract-job-reconnecting")).toBeInTheDocument());
    expect(screen.queryByText(/no longer on this computer/)).toBeNull();
    await vi.advanceTimersByTimeAsync(7000);
    await waitFor(() => expect(screen.getByTestId("contract-job-count")).toBeInTheDocument());
    expect(screen.queryByTestId("contract-job-reconnecting")).toBeNull();
    expect(spy.mock.calls.length).toBeGreaterThanOrEqual(3);
    vi.useRealTimers();
  });

  it("says plainly when the job is not found", async () => {
    vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: false, disconnected: false, error: { code: "not_found", message: "x" } } as never);
    render(<ContractJobCard jobId="gone" />);
    await waitFor(() => expect(screen.getByText(/no longer on this computer/)).toBeInTheDocument());
  });
});
