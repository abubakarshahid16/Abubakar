/** ONE SET OF CASES FOR THE PAGE AND THE PAPER (owner, 24 Dec 2026). `needsCases.json` holds invented figures with the sentences they give.
 *  This test holds the Dashboard to them; `backend/tests/test_management_report.py` holds the PDF report to the same file, so the two
 *  cannot say different things. After a wanted change of words: `UPDATE_CASES=1 npx vitest run needsCases`, then read the difference. */
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";

import { headline, missingFigures, needs, type Figures } from "./needsYou";

const FILE = resolve(__dirname, "needsCases.json");
const cases = JSON.parse(readFileSync(FILE, "utf8")) as Array<{ name: string; figures: Figures; says?: unknown }>;

const says = (f: Figures) => {
  const list = needs(f);
  return {
    headline: headline(f, list),
    missing: missingFigures(f),
    needs: list.map((x) => ({
      id: x.id, count: x.count, what: x.what, title: x.title, why: x.why, decide: x.decide ?? null, foot: x.foot ?? null,
      // the report names no single system check: those are for the person who keeps the app
      rows: x.id === "system" ? [] : x.rows.map((r) => ({ name: r.name ?? "", text: r.text, note: r.note ?? "" })),
    })),
  };
};

if (process.env.UPDATE_CASES) writeFileSync(FILE, `${JSON.stringify(cases.map((c) => ({ ...c, says: says(c.figures) })), null, 1)}\n`);

it.each(cases.map((c) => [c.name, c] as const))("%s", (_name, c) => {
  expect(says(c.figures)).toEqual(process.env.UPDATE_CASES ? says(c.figures) : c.says);
});
