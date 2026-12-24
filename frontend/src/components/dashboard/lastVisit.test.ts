/** What is new since the reader was last here (owner, 25 Dec 2026). Invented times. */
import { expect, it } from "vitest";

import { sinceVisit, visit } from "./lastVisit";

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
