/** What is new since the reader was last here (owner, 25 Dec 2026). Invented times. */
import { expect, it } from "vitest";

import { newsLines, sinceVisit, visit } from "./lastVisit";

const keeper = () => { const kept = new Map<string, string>(); return { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => { kept.set(k, v); } }; };

it("the first visit has none before it, a page opened again soon is the same visit, a later one looks back to the last", () => {
  const store = keeper();
  expect(visit("2026-03-10T06:00:00Z", store)).toBeNull();
  expect(visit("2026-03-10T06:20:00Z", store)).toBeNull();
  expect(visit("2026-03-10T09:00:00Z", store)).toBe("2026-03-10T06:20:00Z");
  expect(visit("2026-03-10T09:10:00Z", store)).toBe("2026-03-10T06:20:00Z");
});

it("a browser that keeps nothing, or something unreadable, changes nothing on the page", () => {
  expect(visit("2026-03-10T06:00:00Z", { getItem: () => { throw new Error("no"); }, setItem: () => undefined })).toBeNull();
  const store = keeper();
  store.setItem("dashboard-last-visit", "{broken");
  expect(visit("2026-03-10T06:00:00Z", store)).toBeNull();
});

it("shows what came after the visit; an older visit, or none, says since yesterday", () => {
  const changes = [{ at: "2026-03-10T08:00:00Z" }, { at: "2026-03-09T08:00:00Z" }];
  expect(sinceVisit(changes, "2026-03-10T06:00:00Z", "2026-03-08T21:00:00.000Z")).toEqual({ rows: [changes[0]], since: "2026-03-10T06:00:00Z" });
  expect(sinceVisit(changes, "2026-03-01T06:00:00Z", "2026-03-08T21:00:00.000Z")).toEqual({ rows: changes, since: null });
  expect(sinceVisit(changes, null, "2026-03-08T21:00:00.000Z").since).toBeNull();
});

it("adds up the counts of both days, puts the loading of papers last, and says 'today' of a count that began before the visit", () => {
  const counted = (at: string, what: string, count: number) => ({ at, what, count, ref: null, query_id: null }) as never;
  const changes = [counted("2026-03-10T08:00:00Z", "papers_added", 5), counted("2026-03-09T08:00:00Z", "papers_added", 143), { at: "2026-03-09T07:00:00Z", what: "reply_approved", count: null, ref: "INV-TQ-0004", query_id: "4" } as never];
  expect(newsLines(changes, null, "2026-03-10").map((l) => l.words)).toEqual(["The reply to TQ-0004 was approved.", "148 papers were added to the library."]);
  expect(newsLines([changes[0]!], "2026-03-10T06:00:00Z", "2026-03-10").map((l) => l.words)).toEqual(["5 papers were added to the library today."]);
  expect(newsLines([changes[0]!], "2026-03-09T06:00:00Z", "2026-03-10").map((l) => l.words)).toEqual(["5 papers were added to the library."]);
  // one paper may be reviewed on both days: said day by day, never added up
  expect(newsLines([counted("2026-03-10T08:00:00Z", "papers_reviewed", 1), counted("2026-03-09T08:00:00Z", "papers_reviewed", 1)], null, "2026-03-10").map((l) => l.words))
    .toEqual(["1 paper was reviewed by the app today.", "1 paper was reviewed by the app yesterday."]);
});
