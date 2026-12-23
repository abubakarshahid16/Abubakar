/** The answer's text, a marked sentence and the printed page: 7 : 1 or more in both looks and both themes, measured from the style files. */
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const read = (name: string) => readFileSync(path.join(process.cwd(), "src", name), "utf8");
const index = read("index.css");
const look = read("look.css");
const tokens = (css: string, selector: string) => {
  const from = css.indexOf(selector);
  expect(from, selector).toBeGreaterThan(-1);
  return Object.fromEntries([...css.slice(from, css.indexOf("}", from)).matchAll(/--color-([\w-]+):\s*(#[0-9a-fA-F]{6})/g)].map((m) => [m[1], m[2]]));
};
const light = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => { const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };

/** The ground of <mark>: 35% of the border colour in the pale ground, as the style file mixes it. */
const markGround = (t: Record<string, string>) => "#" + [1, 3, 5].map((i) => Math.round(0.35 * parseInt(t["pill-review-border"].slice(i, i + 2), 16) + 0.65 * parseInt(t["pill-review-bg"].slice(i, i + 2), 16)).toString(16).padStart(2, "0")).join("");

const themes: Record<string, Record<string, string>> = {
  "light": tokens(index, ':root[data-theme="light"]'), "dark": tokens(index, ':root[data-theme="dark"]'),
  "new light": tokens(look, ':root[data-look="new"][data-theme="light"]'), "new dark": tokens(look, ':root[data-look="new"][data-theme="dark"]'),
  "print": tokens(index.slice(index.indexOf("@media print")), "[data-theme]"),
};

describe.each(Object.entries(themes))("%s", (_name, t) => {
  it("the answer and a marked sentence read at 7 : 1 or more", () => {
    for (const ground of ["ink-800", "ink-850", "ink-900"]) expect(contrast(t["slateish-100"], t[ground]), ground).toBeGreaterThanOrEqual(7);
    expect(contrast(t["slateish-100"], markGround(t)), "marked sentence").toBeGreaterThanOrEqual(7);
    for (const ground of ["ink-850", "ink-900"]) expect(contrast(t["signal-300"], t[ground]), `link on ${ground}`).toBeGreaterThanOrEqual(6.9);
  });
});

it("the answer's views set no colour of their own that could vanish on a white or a dark ground", () => {
  for (const file of ["TechnicalQueryLetter", "TechnicalQueryReadableParts", "TechnicalQueryHeldSentences", "TechnicalQueryPosition", "TechnicalQuerySourceLinks"]) {
    expect(read(`views/${file}.tsx`), file).not.toMatch(/text-(white|black|gray|slate)\b|style=\{\{[^}]*color/);
  }
  expect(index).toMatch(/\nmark \{[^}]*background-color: color-mix\(in srgb, var\(--color-pill-review-border\) 35%, var\(--color-pill-review-bg\)\);[^}]*color: var\(--color-slateish-100\)/);
});
