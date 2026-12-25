import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../api/core", async (orig) => ({ ...(await orig<object>()), request }));

import { ContractPapersSection } from "./ContractPapersSection";

const paper = (id: string, over: object = {}) => ({ document_id: id, filename: `${id}.pdf`, why: "contract", suggested: true, disciplines: ["Mechanical"], people: 0, stay_open: 0, ...over });
const items = [paper("price"), paper("letter", { why: "letter", people: 1 }), paper("9999-RT-0001", { why: "unknown", suggested: false }), paper("mail", { why: "file", stay_open: 2 })];
const ok = (data: object) => ({ ok: true, status: 200, data });

describe("closing the contract papers", () => {
  beforeEach(() => { request.mockReset(); });

  it("shows every paper with a tick, and closes exactly the ticked ones after a question", async () => {
    request.mockResolvedValueOnce(ok({ items, last: null }));
    const changed = vi.fn();
    render(<ContractPapersSection onChanged={changed} />);
    await userEvent.click(await screen.findByRole("button", { name: "Close them to everyone but the administrator" }));
    expect(screen.getByRole("checkbox", { name: /9999-RT-0001/ })).not.toBeChecked();
    expect(screen.getByText(/2 papers inside stay open/)).toBeInTheDocument();
    expect(screen.getByText("Open to Mechanical, 1 person")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /price/ }));
    await userEvent.click(screen.getByRole("button", { name: "Close 2 papers" }));
    expect(request).toHaveBeenCalledTimes(1); // nothing is sent before the yes
    request.mockResolvedValueOnce(ok({ documents: 2, last: { closing: "c1", at: "2026-12-25T10:00:00Z", documents: 2 } }));
    request.mockResolvedValueOnce(ok({ items: [items[0]], last: { closing: "c1", at: "2026-12-25T10:00:00Z", documents: 2 } }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(request.mock.calls[1][0]).toBe("/admin/contract-papers/close");
    expect(JSON.parse(request.mock.calls[1][1].body)).toEqual({ document_ids: ["letter", "mail"] });
    expect(screen.getByRole("status")).toHaveTextContent("2 papers closed");
  });

  it("takes the last closing back after a question", async () => {
    const last = { closing: "c1", at: "2026-12-25T10:00:00Z", documents: 3 };
    request.mockResolvedValueOnce(ok({ items: [], last }));
    render(<ContractPapersSection onChanged={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /^Take back the closing of .*2026.* \(3 papers\)$/ }));
    request.mockResolvedValueOnce(ok({ documents: 3, last: null })).mockResolvedValueOnce(ok({ items, last: null }));
    await userEvent.click(screen.getByRole("button", { name: "Open again" }));
    expect(await screen.findByRole("status")).toHaveTextContent("3 papers open again");
    expect(request.mock.calls[1][0]).toBe("/admin/contract-papers/reopen");
    expect(JSON.parse(request.mock.calls[1][1].body)).toEqual({ closing: "c1" });
  });

  it("says when a closed paper can still be read inside a merged file", async () => {
    request.mockResolvedValueOnce(ok({ items, last: null }));
    render(<ContractPapersSection onChanged={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /Close them/ }));
    await userEvent.click(screen.getByRole("button", { name: "Close 3 papers" }));
    request.mockResolvedValueOnce(ok({ documents: 3, last: null, still_shown_in: ["mail.pdf"] })).mockResolvedValueOnce(ok({ items, last: null }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(await screen.findByRole("status")).toHaveTextContent("still be read inside a merged file that is open: mail.pdf");
    expect(screen.getByRole("status")).not.toHaveTextContent("Only an administrator");
  });

  it("says a refusal in words and keeps the list", async () => {
    request.mockResolvedValueOnce(ok({ items, last: null }));
    render(<ContractPapersSection onChanged={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /Close them/ }));
    await userEvent.click(screen.getByRole("button", { name: "Close 3 papers" }));
    request.mockResolvedValueOnce({ ok: false, status: 404, disconnected: false, error: { code: "unknown_document", message: "1 of the papers are not in the library" } });
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not in the library");
    expect(screen.getByRole("checkbox", { name: /price/ })).toBeChecked();
  });
});
