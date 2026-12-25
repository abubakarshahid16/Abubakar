/** The letters in the menu (owner, 25 Dec 2026: "when I opened the app I can't see letters"). */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { lettersApi } from "../../api/letters";
import { titleForView } from "../../routing";
import { Shell } from "../Shell";

const answer = { rows: [{ letter: "L-7" }] as unknown[], counts: { "No reply yet": 3, "Reply written, not sent": 9 } as Record<string, number> };
const serve = () => vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("/letters") ? answer : {}), { status: 200 })));
const menu = async (more: { search?: string; on?: boolean; view?: "dashboard" | "technicalQueries" } = {}) => {
  const onNavigate = vi.fn();
  render(<Shell view={more.view ?? "dashboard"} search={more.search} onNavigate={onNavigate} connection={{ state: "connecting" }} theme="light" onThemeChange={() => {}}
    auth={{ required: false, user: null, technical_queries: more.on ?? true }}><p>page</p></Shell>);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return { onNavigate, nav: within(screen.getByRole("navigation", { name: "Main" })) };
};
afterEach(() => { vi.unstubAllGlobals(); Object.assign(answer, { rows: [{ letter: "L-7" }], counts: { "No reply yet": 3, "Reply written, not sent": 9 } }); });

it("stands under the questions, says how many need a reply, and opens the letters", async () => {
  serve();
  const { nav, onNavigate } = await menu();
  const names = nav.getAllByRole("button").map((b) => b.textContent ?? "");
  const at = names.findIndex((n) => n.startsWith("Technical Queries and CFCs"));
  expect(names[at + 1]).toMatch(/^Letters/);
  fireEvent.click(nav.getByRole("button", { name: /^Letters\s*, 3 need a reply$/ }));
  expect(onNavigate).toHaveBeenCalledWith("technicalQueries", undefined, undefined, "?kind=LETTER");
});

it("marks one line only: the letters or the questions", async () => {
  serve();
  const { nav } = await menu({ view: "technicalQueries", search: "?kind=LETTER" });
  const marked = nav.getAllByRole("button").filter((b) => b.getAttribute("aria-current") === "page");
  expect(marked.map((b) => b.textContent)).toEqual([expect.stringMatching(/^Letters/)]);
});

it("marks the questions for every other list of that page", async () => {
  serve();
  const { nav } = await menu({ view: "technicalQueries", search: "?show=overdue" });
  expect(nav.getAllByRole("button").filter((b) => b.getAttribute("aria-current") === "page").map((b) => b.textContent)).toEqual(["Technical Queries and CFCs"]);
});

it("follows the page's own list at once, and shows no number where nothing waits", async () => {
  serve();
  await menu();
  answer.counts = { "No reply yet": 1 };
  await act(async () => { await lettersApi.list(); });
  expect(screen.getByTestId("menu-letters-open").textContent).toBe("1 to answer, 1 needs a reply");
  answer.counts = {};
  await act(async () => { await lettersApi.list(); });
  expect(screen.queryByTestId("menu-letters-open")).toBeNull();
});

it("is not there, and asks nothing, where the questions are switched off", async () => {
  serve();
  const { nav } = await menu({ on: false });
  expect(nav.queryByText("Letters")).toBeNull();
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("/letters"))).toBe(false);
});

it("names the browser tab after the list shown", () => {
  expect(titleForView("technicalQueries", "?kind=LETTER")).toBe("Letters · RAG Intelligence System");
  expect(titleForView("technicalQueries", "?show=overdue")).toBe("Technical Queries and CFCs · RAG Intelligence System");
});
