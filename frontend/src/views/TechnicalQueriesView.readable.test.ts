/** READABLE DETAIL PAGE (owner, 22 Dec 2026): "body text 16px ... no text-xs anywhere on this page"; grey only for true metadata and
 *  then >= 14px and >= 7:1 in dark and light. slateish-300 is the one grey that holds 7:1 in every look (classic dark #a7b6c6 on
 *  #0b1118, new-look dark #C3CBD2, light #374151); 400 and 500 do not in the classic dark look. A source guard over the query page's
 *  detail files and the detail part of TechnicalQueriesView.tsx (the query LIST beside it is another page's work). */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const HERE = join(process.cwd(), "src", "views");
const DETAIL_FILES = ["TechnicalQueryLetter.tsx", "TechnicalQueryReadableParts.tsx", "TechnicalQueryPosition.tsx", "TechnicalQueryCrossRefs.tsx",
  "TechnicalQueryLookThrough.tsx", "TechnicalQueryReopenNotice.tsx", "TechnicalQueryReturnedDocument.tsx"];
const SMALL = /(?<![:\w-])text-xs\b/g;
const FAINT = /(?<![:\w-])text-slateish-(?:400|500)\b/g;

function detailOfView(): string {
  const s = readFileSync(join(HERE, "TechnicalQueriesView.tsx"), "utf8");
  const start = s.indexOf('      <section className="min-w-0 [overflow-wrap:anywhere]">');
  const end = s.indexOf("      </section>", start);
  expect(start).toBeGreaterThan(0); // the list section is still where the guard expects it
  return s.slice(0, start) + s.slice(end);
}

describe("the query detail page is readable", () => {
  it("has no text-xs and no grey fainter than slateish-300 in any detail file", () => {
    const found: string[] = [];
    for (const [name, text] of [["TechnicalQueriesView.tsx (detail)", detailOfView()], ...DETAIL_FILES.map((f) => [f, readFileSync(join(HERE, f), "utf8")])]) {
      const n = (text.match(SMALL)?.length ?? 0) + (text.match(FAINT)?.length ?? 0);
      if (n) found.push(`${name}: ${n}`);
    }
    expect(found).toEqual([]);
  });

  it("the guard catches a planted small or faint class (and not a hover or placeholder colour)", () => {
    expect('<p className="mt-1 text-xs">'.match(SMALL)).toHaveLength(1);
    expect('<p className="text-slateish-500">'.match(FAINT)).toHaveLength(1);
    expect('<p className="placeholder:text-slateish-500 hover:text-slateish-400">'.match(FAINT)).toBeNull();
  });
});
