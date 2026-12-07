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

  it("a message that only mirrors another request's job never reloads and says so when it ends", async () => {
    vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: true, data: job({ state: "cancelled" }) } as never);
    const finished = vi.fn();
    render(<ContractJobCard jobId="j1" mirror onFinished={finished} />);
    await waitFor(() => expect(screen.getByTestId("contract-job-label")).toHaveTextContent("That investigation has finished."));
    expect(finished).not.toHaveBeenCalled();
  });

  it("says plainly when the job is not found", async () => {
    vi.spyOn(client.api, "contractJob").mockResolvedValue({ ok: false, error: { code: "not_found", message: "x" } } as never);
    render(<ContractJobCard jobId="gone" />);
    await waitFor(() => expect(screen.getByText(/no longer on this computer/)).toBeInTheDocument());
  });
});
