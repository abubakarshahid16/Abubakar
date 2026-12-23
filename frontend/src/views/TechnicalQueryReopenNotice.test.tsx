import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueryReopenNotice } from "./TechnicalQueryReopenNotice";

const api = vi.hoisted(() => ({ reopenOffers: vi.fn(), reopenForReview: vi.fn() }));
vi.mock("../api/client", () => ({ technicalQueriesApi: api }));

const offers = [
  { document_id: "d1", reference: "PRJ-CTR-CMP-CFC-90001", subject: "invented layout finding", what_happened: "no_query_opened", document_ids: ["d1", "d1b"] },
  { document_id: "d2", reference: "PRJ-CTR-CMP-CFC-90002", subject: null, what_happened: "query_closed" },
];

describe("Reopen for review notice", () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it("says how many queries were treated as answered, what happened to each, and reopens one by a click", async () => {
    api.reopenOffers.mockResolvedValue({ ok: true, data: { items: offers, boundary: "" } });
    api.reopenForReview.mockResolvedValue({ ok: true, data: { result: "reopened", query_id: "q1" } });
    const onReopened = vi.fn();
    render(<TechnicalQueryReopenNotice canReview onReopened={onReopened} />);
    expect(await screen.findByText(/2 queries may still need a reply/)).toBeTruthy();
    expect(screen.getByText("PRJ-CTR-CMP-CFC-90001")).toBeTruthy();
    expect(screen.queryByText(/No query was opened for it/)).toBeNull();  // said once at the top, not on every row
    expect(screen.getByText(/Its query was closed as answered/)).toBeTruthy();
    expect(api.reopenForReview).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "Reopen for review" })[0]);
    await waitFor(() => expect(api.reopenForReview).toHaveBeenCalledWith("d1"));
    await waitFor(() => expect(screen.queryByText("PRJ-CTR-CMP-CFC-90001")).toBeNull());
    expect(onReopened).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/1 query may still need a reply/)).toBeTruthy();
  });

  it("shows nothing when there is nothing to offer or the person may not reopen", async () => {
    api.reopenOffers.mockResolvedValue({ ok: true, data: { items: [], boundary: "" } });
    const { container, unmount } = render(<TechnicalQueryReopenNotice canReview />);
    await waitFor(() => expect(api.reopenOffers).toHaveBeenCalled());
    expect(container.textContent).toBe("");
    unmount();
    api.reopenOffers.mockResolvedValue({ ok: false, error: { message: "a reviewer is required" } });
    const second = render(<TechnicalQueryReopenNotice canReview />);
    await waitFor(() => expect(api.reopenOffers).toHaveBeenCalledTimes(2));
    expect(second.container.textContent).toBe("");
  });

  it("never asks when the person is not a reviewer", async () => {
    render(<TechnicalQueryReopenNotice canReview={false} />);
    await new Promise((r) => setTimeout(r, 20));
    expect(api.reopenOffers).not.toHaveBeenCalled();
  });

  it("keeps the row and says why when the reopen is refused", async () => {
    api.reopenOffers.mockResolvedValue({ ok: true, data: { items: offers, boundary: "" } });
    api.reopenForReview.mockResolvedValue({ ok: false, error: { message: "this document is not readable by you" } });
    render(<TechnicalQueryReopenNotice canReview />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Reopen for review" }))[0]);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText("PRJ-CTR-CMP-CFC-90001")).toBeTruthy();
  });
});
