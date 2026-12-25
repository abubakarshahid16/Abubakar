import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

import { NAV } from "./components/Shell";

describe("the new look (owner, 26 Nov 2026): style only, the same app", () => {
  it("ships the letters it names: one family, its file in the app, and the kit takes every size from the one scale", () => {
    const read = (rel: string) => readFileSync(path.resolve(__dirname, rel), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const faces = read("index.css"), look = read("look.css");
    const named = [...look.matchAll(/(?:font-family|--font-heading):\s*"([^"]+)"/g)].map((m) => m[1]);
    expect(new Set(named).size).toBe(1); // headings and text: the same family
    const files = [...faces.matchAll(/@font-face\s*\{[^}]*?font-family:\s*"([^"]+)";\s*src:\s*url\("([^"]+)"\)/g)];
    expect(files.filter((m) => m[1] === named[0]).length).toBeGreaterThan(0);
    for (const [, , url] of files) {
      expect(url).toMatch(/^\/fonts\//); // never from another computer
      expect(readFileSync(path.resolve(__dirname, `../public${url}`)).length).toBeGreaterThan(10_000);
    }
    const sizes = ["components/kit/kit.css", "components/kit/kitInsight.css", "components/kit/kitVisual.css"].flatMap((f) => [...read(f).matchAll(/font-size:\s*(\d[^;]*)/g)].map((m) => m[1]));
    expect(sizes).toEqual(["12px"]); // the day bars on a phone, fourteen in a row
  });

  it("is on in every copy unless VITE_UI_NEW_LOOK is false, the page and the app agree, and every rule applies only under data-look=new", () => {
    // the switch has ONE home (look.ts, owner's Dashboard notes): App stamps data-look from it, the folded parts read it there
    const home = readFileSync(path.resolve(__dirname, "look.ts"), "utf8");
    expect(home).toMatch(/import\.meta\.env\.VITE_UI_NEW_LOOK !== "false"/);
    // index.html stamps the look before the first paint: the same rule, or a page flashes from one look to the other
    const page = readFileSync(path.resolve(__dirname, "../index.html"), "utf8");
    expect(page).toContain('"%VITE_UI_NEW_LOOK%" === "false" ? "classic" : "new"');
    const app = readFileSync(path.resolve(__dirname, "App.tsx"), "utf8");
    expect(app).toMatch(/import \{ NEW_LOOK \} from "\.\/look";/);
    expect(app).not.toMatch(/import\.meta\.env\.VITE_UI_NEW_LOOK/);
    const look = readFileSync(path.resolve(__dirname, "look.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/@media[^{]*\{/g, "");
    const selectors = look.split("}").map((block) => block.split("{")[0].trim()).filter(Boolean);
    expect(selectors.length).toBeGreaterThan(3);
    for (const selector of selectors) {
      for (const part of selector.split(",")) expect(part.trim()).toMatch(/^:root\[data-look="new"\]/);
    }
  });

  it("keeps all the menu items and their names (no structure change)", () => {
    expect(NAV.map((item) => item.label)).toEqual([
      "Dashboard", "AI Submittal Review", "Documents", "Standards Library", "Analysis Hub", "Chat", "CRS & Reports",
      "Deliverables", "Files being read", "Technical Queries and CFCs",
    ]);
  });
});
