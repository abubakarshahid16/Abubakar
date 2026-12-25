/**
 * #620 (owner's option a): the Administration page lists the Company
 * standards waiting for confirmation, states the boundary, and confirms one.
 * Invented ids and file names only.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AdminClient, AdminResult, HeldCompanyStandardList } from "../../types/admin";
import { CompanyStandardsSection } from "./CompanyStandardsSection";

const page = (standards: HeldCompanyStandardList["standards"]): AdminResult<HeldCompanyStandardList> => ({
  ok: true,
  data: { standards, total: standards.length, limit: null, offset: 0, confirm_from: "2026-10-18T00:00:00" },
});

function client(over: Partial<AdminClient>): AdminClient {
  return { ...({} as AdminClient), ...over };
}

afterEach(() => { vi.restoreAllMocks(); });

describe("CompanyStandardsSection (#620)", () => {
  it("lists the waiting standards with their count and states the option-(a) boundary", async () => {
    const held = vi.fn().mockResolvedValue(page([
      { id: "std-1", filename: "sample-company-standard.pdf", uploaded_at: "2026-10-19T09:00:00Z" },
    ]));
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: held, confirmCompanyStandard: vi.fn() })} />);
    expect(await screen.findByTestId("admin-held-count")).toHaveTextContent("1 Company standard is waiting for confirmation.");
    expect(screen.getByTestId("admin-held-boundary")).toHaveTextContent(
      "Older ones count as confirmed and are not listed here.");
    const row = screen.getByTestId("admin-held-std-1");
    expect(row).toHaveTextContent("sample-company-standard.pdf");
    expect(row).toHaveTextContent("uploaded 19 Oct 2026, ");
  });

  it("a long list shows ten names, more on a press, and any of them by its name", async () => {
    const user = userEvent.setup();
    const held = vi.fn().mockResolvedValue(page(Array.from({ length: 25 }, (_, i) => ({ id: `std-${i}`, filename: `WIDGET-${100 + i}.pdf`, uploaded_at: null }))));
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: held })} />);
    expect(await screen.findByTestId("admin-held-count")).toHaveTextContent("25 Company standards are waiting for confirmation (showing 10).");
    expect(screen.getAllByRole("listitem")).toHaveLength(10);
    await user.click(screen.getByRole("button", { name: "Show 10 more" }));
    await user.click(screen.getByRole("button", { name: "Show 5 more" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(25);
    expect(screen.queryByRole("button", { name: /more$/ })).toBeNull();
    await user.type(screen.getByRole("searchbox", { name: "Search the waiting standards" }), "widget-124");
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByTestId("admin-held-count")).toHaveTextContent("25 Company standards are waiting for confirmation. 1 of them matches your search.");
  });

  it("the search stays while its words hide rows, also when the list grows short", async () => {
    const user = userEvent.setup();
    const all = Array.from({ length: 11 }, (_, i) => ({ id: `std-${i}`, filename: `WIDGET-${100 + i}.pdf`, uploaded_at: null }));
    const held = vi.fn().mockResolvedValueOnce(page(all)).mockResolvedValue(page(all.slice(1)));
    const confirmRoute = vi.fn().mockResolvedValue({ ok: true, data: { document_id: "std-0", confirmed: true } });
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: held, confirmCompanyStandard: confirmRoute })} />);
    await user.type(await screen.findByRole("searchbox"), "widget-100");
    await user.click(screen.getByRole("button", { name: "Confirm for reviews" }));
    await user.click(screen.getByRole("button", { name: "Yes, use it in reviews" }));
    expect(await screen.findByTestId("admin-held-count")).toHaveTextContent("10 Company standards are waiting for confirmation. 0 of them match your search.");
    await user.clear(screen.getByRole("searchbox"));
    expect(screen.getAllByRole("listitem")).toHaveLength(10);
  });

  it("an empty list says nothing is waiting, and still says which standards it does not cover", async () => {
    const held = vi.fn().mockResolvedValue(page([]));
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: held })} />);
    expect(await screen.findByTestId("admin-held-count")).toHaveTextContent("No Company standard is waiting for confirmation.");
    expect(screen.getByTestId("admin-held-boundary")).toHaveTextContent("Reviews use one only after an administrator confirms it. This applies to standards a non-administrator uploaded on or after 18 Oct 2026.");
  });

  it("confirm asks first on the page (never the browser's box), calls the route, then reads the list again", async () => {
    const user = userEvent.setup();
    const held = vi.fn()
      .mockResolvedValueOnce(page([{ id: "std-1", filename: "sample-company-standard.pdf", uploaded_at: null }]))
      .mockResolvedValueOnce(page([]));
    const confirmRoute = vi.fn().mockResolvedValue({ ok: true, data: { document_id: "std-1", confirmed: true } });
    const browserBox = vi.spyOn(window, "confirm");
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: held, confirmCompanyStandard: confirmRoute })} />);
    await user.click(within(await screen.findByTestId("admin-held-std-1")).getByRole("button", { name: "Confirm for reviews" }));
    const ask = screen.getByRole("alertdialog", { name: "Confirm this standard for reviews" });
    expect(ask).toHaveTextContent('Use "sample-company-standard.pdf" in reviews from the next run? This is recorded under your name.');
    expect(confirmRoute).not.toHaveBeenCalled();
    await user.click(within(ask).getByRole("button", { name: "Yes, use it in reviews" }));
    expect(browserBox).not.toHaveBeenCalled();
    expect(confirmRoute).toHaveBeenCalledWith("std-1");
    expect(await screen.findByRole("status")).toHaveTextContent('Confirmed: "sample-company-standard.pdf" is used from the next review.');
    expect(held).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("admin-held-count")).toHaveTextContent("No Company standard is waiting");
  });

  it("saying no to the question confirms nothing", async () => {
    const user = userEvent.setup();
    const held = vi.fn().mockResolvedValue(page([{ id: "std-1", filename: "s.pdf", uploaded_at: null }]));
    const confirmRoute = vi.fn();
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: held, confirmCompanyStandard: confirmRoute })} />);
    await user.click(await screen.findByRole("button", { name: "Confirm for reviews" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(confirmRoute).not.toHaveBeenCalled();
  });

  it("an unreachable backend and an unbuilt route are not 'nothing waiting'", async () => {
    const offline = vi.fn().mockResolvedValue({ ok: false, disconnected: true, error: { code: "internal", message: "x" } });
    const { unmount } = render(<CompanyStandardsSection client={client({ heldCompanyStandards: offline })} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The app's server is not running");
    expect(screen.queryByTestId("admin-held-count")).toBeNull();
    unmount();
    const missing = vi.fn().mockResolvedValue({ ok: false, disconnected: false, error: { code: "not_found", message: "x" } });
    render(<CompanyStandardsSection client={client({ heldCompanyStandards: missing })} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("has no Company standard confirmation list");
  });
});
