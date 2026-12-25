import { beforeEach, describe, expect, it } from "vitest";

import { inTurn, said, visit } from "./visit";

const T = Date.UTC(2026, 11, 25, 6, 0), MIN = 60_000;

describe("the last visit", () => {
  beforeEach(() => window.localStorage.clear());
  it("is the one before this, kept through closing and opening, apart for each person", () => {
    expect(visit("u1", false, T)).toEqual({ since: null, opened: 0 });
    expect(visit("u1", false, T + 10 * MIN)).toEqual({ since: null, opened: 1 });
    const back = visit("u1", false, T + 60 * MIN);
    expect(back).toEqual({ since: new Date(T + 10 * MIN).toISOString(), opened: 2 });
    expect(visit("u1", true, T + 61 * MIN)).toEqual(back); // counted anew while it stands open: the same opening
    expect(visit("u1", false, T + 70 * MIN).since).toBe(back.since);
    expect(visit("u2", false, T + 70 * MIN)).toEqual({ since: null, opened: 0 });
  });
  it("a computer that slept with the panel open starts no visit by itself, and what cannot be read is no visit", () => {
    visit("u1", false, T);
    expect(visit("u1", true, T + 600 * MIN).since).toBeNull();
    window.localStorage.setItem("assistant-visit.u1", "broken");
    expect(visit("u1", false, T).since).toBeNull();
  });
  it("is said as a person says it", () => {
    const now = new Date(2026, 11, 25, 16, 20);
    expect([new Date(2026, 11, 25, 11, 19), new Date(2026, 11, 24, 23, 5), new Date(2026, 11, 22, 9, 0)].map((d) => said(d.toISOString(), now))).toEqual(["11:19", "yesterday 23:05", "22 Dec 09:00"]);
  });
  it("gives each question its turn, the page's own first", () => {
    const asks = ["own", "a", "b", "c", "d", "e"];
    expect([0, 1, 2].map((n) => inTurn(asks, n))).toEqual([["own", "a", "b"], ["own", "c", "d"], ["own", "e", "a"]]);
    expect(inTurn(["a", "b"], 7)).toEqual(["a", "b"]);
  });
});
