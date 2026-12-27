/** What corrected replies teach the app: invented replies. */
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { CompanyLesson, CompanyLessons } from "../../api/companyLessons";
import { CompanyLessonsSection } from "./CompanyLessonsSection";

const lesson = (more: Partial<CompanyLesson> = {}): CompanyLesson => ({ source: "query", source_id: "q1", version: 2, name: "CFC-501", asks: "Which plan?", ours: "Plan 52.", theirs: "Plan 53B.", reason: null, at: "2031-03-10T04:00:00Z", state: "waits", why: null, settled: false, clauses: [], own_case: null, ...more });
const sent: Array<[string, unknown]> = [];
const serve = (...answers: Array<Partial<CompanyLessons> | number>) => {
  let n = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    sent.push([`${init?.method ?? "GET"} ${url}`, init?.body ? JSON.parse(init.body as string) : undefined]);
    const a = answers[Math.min(n++, answers.length - 1)]!;
    return new Response(JSON.stringify(typeof a === "number" ? { detail: { code: "conflict", message: "Another answer is being checked just now." } } : { on: true, missing: null, kept_out: 2, unchanged: 0, hidden: 0, lessons: [], ...a }), { status: typeof a === "number" ? a : 200, headers: { "Content-Type": "application/json" } });
  }));
};
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); sent.length = 0; });

it("shows both texts and uses a correction only after a press", async () => {
  serve({ lessons: [lesson({ reason: "The clause asks for 53B." })], unchanged: 2 }, { lessons: [lesson({ state: "in use", clauses: [{ document_id: "d", page: 1, paper: "Invented spec, page 1", quote: "shall be Plan 53B" }] })] });
  render(<CompanyLessonsSection />);
  fireEvent.click(await screen.findByText("CFC-501: Not used yet"));
  expect(screen.getByText("Plan 53B.")).toBeVisible();
  expect(screen.getByText("The clause asks for 53B.")).toBeVisible();
  expect(screen.getByText(/2 approved replies were not changed/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Use as example" }));
  expect(await screen.findByText("CFC-501: Used as an example")).toBeVisible();
  expect(screen.getByText(/shall be Plan 53B/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Take it back" })).toBeInTheDocument();
  expect(sent[1]).toEqual(["PUT /api/company-lessons", { source: "query", source_id: "q1", version: 2, wish: "use" }]);
});

it("warns about an engineer's answer the clause may not support, and leaves the decision to the person", async () => {
  serve({ lessons: [lesson({ state: "to check", why: "Page 4 asks for more." })] }, 409);
  render(<CompanyLessonsSection />);
  fireEvent.click(await screen.findByText("CFC-501: Engineer's answer to check"));
  expect(screen.getByText(/Page 4 asks for more/)).toHaveTextContent("The approval stays as it is.");
  fireEvent.click(screen.getByRole("button", { name: "I read the clause: use it" }));
  expect(await screen.findByText("Another answer is being checked just now.")).toBeVisible();
  expect(sent[1]![1]).toMatchObject({ wish: "settle" });
});

it("reads the list again while an answer is checked", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  serve({ lessons: [lesson({ state: "checking" })] }, { lessons: [lesson({ state: "in use" })] });
  render(<CompanyLessonsSection />);
  await screen.findByText("CFC-501: The AI is reading the clause");
  await vi.advanceTimersByTimeAsync(5100);
  expect(await screen.findByText("CFC-501: Used as an example")).toBeInTheDocument();
});

it("says why learning waits, and is not there when switched off", async () => {
  serve({ missing: "The list of the test questions is missing." });
  const { unmount } = render(<CompanyLessonsSection />);
  expect(await screen.findByText("Learning waits")).toBeVisible();
  unmount();
  serve({ on: false });
  const { container } = render(<CompanyLessonsSection />);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});
