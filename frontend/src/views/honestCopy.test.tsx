/**
 * Honest copy (CLAUDE.md rules 1 and 4): what a screen says about Claude and
 * about a failed load. Invented identifiers only.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LoginView } from "./LoginView";
import { ReportsScreen } from "./ReportsScreen";

// The new look also lists the review CRS sheets on arrival (its own requests, its own tests in ReviewCrsList.test.tsx); this file
// is about the answer reports, so that list is left out here in both looks.
vi.mock("./ReviewCrsList", () => ({ ReviewCrsList: () => null }));

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("login footer", () => {
  it("does not claim that nothing leaves the machine", () => {
    render(<LoginView onLogin={vi.fn()} connected />);
    expect(screen.queryByText(/nothing you type leaves this machine/i)).toBeNull();
    expect(screen.getByText(/The AI reads the parts of/)).toBeInTheDocument();
    expect(screen.queryByText(/stored on this machine|stays on this/)).toBeNull(); // never said while text goes out
  });
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const report = (n: number) => ({
  id: `rpt_${n}`, question: `question number ${n}`, resolved_question: null,
  created_at: "2026-09-05T17:00:00+00:00", page_count: 1, size_bytes: 1,
  report_sha256: "a".repeat(64), owner_username: null, documents: [],
  not_implemented_sections: [],
});

describe("ReportsScreen failed loads", () => {
  it("a failed first load is an error, not 'No reports yet'", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: { code: "internal", message: "list broke" } }, 500)));
    render(<ReportsScreen />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/i);
    expect(screen.queryByText("No reports yet")).toBeNull();
  });

  it("a failed 'Load next 100' keeps the rows already loaded", async () => {
    let calls = 0;
    vi.stubGlobal("fetch", vi.fn(async () => {
      calls += 1;
      if (calls === 1) return json({ reports: [report(1)], suppressed_count: 0, total_matching: 150 });
      return json({ detail: { code: "internal", message: "page two broke" } }, 500);
    }));
    render(<ReportsScreen />);
    expect(await screen.findByText(/question number 1/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Load next 100" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/More reports could not be loaded/);
    expect(screen.getByText(/question number 1/)).toBeInTheDocument();
  });
});
