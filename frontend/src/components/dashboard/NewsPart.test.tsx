/** Public news on the Dashboard: invented project, sites and reports. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { News } from "../../api/news";
import { NewsPart } from "./NewsPart";

const item = (n: number, more = {}) => ({ url: `https://news.example.com/${n}`, title: `Zorvo report ${n}`, site: "news.example.com", day: "2026-03-09", what: "A contract was signed.", means: "Work can begin.", first_seen: "2026-03-10T04:00:00Z", ...more });
const NEWS: News = { on: true, may_set: false, words: ["Zorvo"], items: [item(1), item(2, { day: "2026-02", means: null }), item(3, { day: null, what: null, means: null })], looked_at: "2026-03-10T04:00:00Z", fresh: 1, trouble: null, running: false };
const sent: Array<[string, string | undefined]> = [];
const serve = (...answers: Array<Partial<News> | number>) => vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
  sent.push([`${init?.method ?? "GET"} ${url}`, init?.body as string | undefined]);
  const a = answers.length > 1 ? answers.shift()! : answers[0]!;
  return new Response(JSON.stringify(typeof a === "number" ? { detail: "No numbers, please." } : { ...NEWS, ...a }), { status: typeof a === "number" ? a : 200, headers: { "Content-Type": "application/json" } });
}));
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); sent.length = 0; });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it("shows each report with its page, site and date, and says that it is the press", async () => {
  serve({}); render(<NewsPart />);
  const link = await screen.findByRole("link", { name: "Zorvo report 1" });
  expect(link).toHaveAttribute("href", "https://news.example.com/1");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(screen.getByText("9 Mar 2026")).toBeVisible();
  expect(screen.getByText("February 2026")).toBeVisible();
  expect(screen.getByText("Date not given")).toBeVisible();
  expect(link.closest("li")!.textContent).toMatch(/^What it could mean for us Work can begin\.Zorvo report 1A contract was signed\.news\.example\.com, 9 Mar 2026$/);
  expect(screen.getByText(/not project records.*Last looked for on .*07:00.*, 1 new\./)).toBeVisible();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("nobody but an administrator sees an empty part, and a server without it shows nothing", async () => {
  serve({ items: [], words: [] }); const one = render(<NewsPart />); await settle();
  expect(one.container).toBeEmptyDOMElement();
  serve(404); const two = render(<NewsPart />); await settle();
  expect(two.container).toBeEmptyDOMElement();
});

it("an administrator sets the names; a refused one is said; the page asks until the search is done", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  serve({ may_set: true, words: [], items: [], looked_at: null }, 422, { may_set: true, items: [], looked_at: null, running: true }, { may_set: true });
  render(<NewsPart />);
  fireEvent.change(await screen.findByLabelText("Public names of the project"), { target: { value: "Zorvo 7" } });
  fireEvent.click(screen.getByRole("button", { name: "Save and look now" }));
  expect(await screen.findByText("Not saved")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Public names of the project"), { target: { value: "Zorvo" } });
  fireEvent.click(screen.getByRole("button", { name: "Save and look now" }));
  expect(await screen.findByText("Looking for news now. This takes a few minutes.")).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(5_100); });
  expect(await screen.findByRole("link", { name: "Zorvo report 1" })).toBeInTheDocument();
  expect(sent[2]).toEqual([expect.stringContaining("PUT"), JSON.stringify({ words: "Zorvo" })]);
});
