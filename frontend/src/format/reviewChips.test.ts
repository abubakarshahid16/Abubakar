import { describe, expect, it } from "vitest";

import { reviewChips } from "./reviewChips";

describe("reviewChips: one definition for every review list", () => {
  it("uses what the file holds when the server states it", () => {
    const c = reviewChips({ points: 112, comments: 50, confirmations: 39, issued: { rows: 85, comments: 50, confirmations: 35, waiting: 4 } });
    expect(c.text).toBe("50 comments · 35 to confirm");
    expect(c.detail).toContain("112 points reviewed");
    expect(c.detail).toContain("4 points waiting");
  });
  it("the same review gives the same words on every page, whatever page asks", () => {
    const g = { points: 9, comments: 3, confirmations: 2, issued: { comments: 3, confirmations: 2 } };
    expect(reviewChips(g).text).toBe(reviewChips({ ...g }).text);
  });
  it("falls back to the review's own counts for a review signed before the one-count rule", () => {
    expect(reviewChips({ points: 12, comments: 1, confirmations: 2 }).text).toBe("1 comment · 2 to confirm");
  });
  it("never draws a count it does not have as 0, and never says who the file is for", () => {
    const c = reviewChips({ comments: 4 });
    expect(c.text).toBe("4 comments");
    expect(c.toConfirm).toBeNull();
    expect(c.text + c.detail).not.toMatch(/contractor|company/i);
  });
  it("says a stopped review stopped", () => {
    expect(reviewChips({ comments: 1, stopped: true }).stopped).toBe(true);
    expect(reviewChips({ comments: 1, stopped: true }).detail).toContain("stopped early");
  });
});
