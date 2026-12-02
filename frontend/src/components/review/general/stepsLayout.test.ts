/**
 * "How this review was made" at narrow widths (2 Dec 2026: at 800 px the step panel was squeezed into a column about 70 px wide,
 * because the page beside the menu is far narrower than the screen). The steps list and the open panel sit side by side only from
 * `xl`; below it they stack at full width, and the page view's two columns (original page / stored text) stack the same way.
 * Read from the source, as gridWidths.test.ts does: no `md:` side-by-side class may come back on these two layouts.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const read = (name: string) => readFileSync(join(__dirname, name), "utf8");

describe("steps tab layout at narrow widths", () => {
  const how = read("HowReviewMade.tsx");
  const reading = read("ReadingEvidence.tsx");

  it("the steps list and the open panel are side by side only from xl, with no md or lg column classes", () => {
    const ol = how.split("\n").find((l) => l.includes('data-testid="how-steps"')) ?? "";
    expect(ol).toContain("xl:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]");
    expect(ol).not.toMatch(/\b(?:sm|md|lg):(?:grid|col-|row-)/);
    const panel = how.split("\n").find((l) => l.includes("-panel`")) ?? "";
    expect(panel).toContain("min-w-0");
    expect(panel).toContain("xl:col-start-2");
    expect(panel).not.toMatch(/\b(?:sm|md|lg):/);
  });

  it("the page view stacks below xl, in a column that may shrink", () => {
    const grid = reading.split("\n").find((l) => l.includes("grid gap-4") || l.includes("grid grid-cols-1")) ?? "";
    expect(grid).toContain("grid-cols-1");
    expect(grid).toContain("xl:grid-cols-2");
    expect(grid).not.toMatch(/\b(?:sm|md|lg):grid-cols/);
  });
});
