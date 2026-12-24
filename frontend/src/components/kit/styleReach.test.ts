/**
 * A PAGE'S STYLE NEVER REACHES THE SHARED PARTS (24 Dec 2026). A height meant for the Dashboard's weekly bars was written for `.kit-stack`, a
 * class every page is built with: on the contractor questions the list was cut short and lines lay across its rows. So a style file of one
 * group of parts may style a part of kit.css only together with a class of its own.
 *
 * MUTATION PROOF: write `& .kit-stack { max-height: 340px; }` into kitWork.css and "names no shared part alone" fails.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, it } from "vitest";

const read = (name: string) => readFileSync(join(process.cwd(), "src/components/kit", name), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const classesOf = (css: string) => css.match(/\.kit-[\w-]+/g) ?? [];
const SHARED = new Set(classesOf(read("kit.css")));

/** The selectors of a style file that name shared parts and nothing of the file's own. */
export function reaching(css: string): string[] {
  return [...css.matchAll(/([^{};]+)\{/g)]
    .flatMap((m) => m[1]!.replace(/:(?:is|not|where|has)\([^()]*\)/g, "").split(","))
    .map((one) => one.replace(/&/g, "").trim())
    .filter((one) => { const names = classesOf(one); return names.length > 0 && names.every((c) => SHARED.has(c)); });
}

it("finds a rule that would reach every page", () => {
  expect(reaching(":root main { & .kit-stack { max-height: 340px; } & .kit-bars.kit-stack { gap: 2px; } }")).toEqual([".kit-stack"]);
});

it.each(["kitWork.css", "kitInsight.css", "kitVisual.css", "kitManager.css", "../assistant/dock.css", "../assistant/assistant.css"])("%s names no shared part alone", (name) => {
  expect(reaching(read(name))).toEqual([]);
});
