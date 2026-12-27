/**
 * NO SCREEN NAMES THE ENGINE (owner, 25 Dec 2026: "wherever there is Claude written, use the word AI"; the exact name is for the system
 * owner only). Reads every source file with a real parser and refuses the name in text a person sees. The server does the same for what
 * it sends (backend/app/ai_words.py). Allowed: the engine setting itself, for an administrator.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { parseAst } from "rolldown/parseAst";
import { expect, it } from "vitest";

const SRC = resolve(__dirname);
const ALLOWED = new Set(["views/admin/ReviewModelSection.tsx"]);
const NAME = /\b(?:Claude|Anthropic)\b|claude-(?:opus|sonnet|haiku|fable)/;
type Node = { type?: string; value?: unknown; [k: string]: unknown };

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) ? [p] : [];
  });
}

/** The texts of a source file that name the engine. */
export function named(source: string, tsx: boolean): string[] {
  const found: string[] = [];
  const visit = (x: unknown): void => {
    if (Array.isArray(x)) { x.forEach(visit); return; }
    if (!x || typeof x !== "object") return;
    const n = x as Node;
    if (n.type === "ImportDeclaration") return;
    const text = n.type === "TemplateElement" ? (n.value as { raw: string }).raw
      : (n.type === "JSXText" || n.type === "Literal") && typeof n.value === "string" ? n.value : "";
    if (NAME.test(text)) found.push(text.trim());
    for (const k in n) if (k !== "type") visit(n[k]);
  };
  visit(parseAst(source, { lang: tsx ? "tsx" : "ts" }));
  return found;
}

it("finds the name in every kind of text, and leaves codes and comments alone", () => {
  expect(named('const a = "Claude reads"; const b = `by ${a} Claude`; const c = <p title="Anthropic">Ask Claude</p>; // Claude', true)).toHaveLength(4);
  expect(named('import { C } from "./ClaudeX"; const engine = "claude"; if (/claude/i.test(engine)) C();', true)).toEqual([]);
});

it("no screen text names the engine", () => {
  const hits = files(SRC).filter((f) => !ALLOWED.has(relative(SRC, f)))
    .flatMap((f) => named(readFileSync(f, "utf8"), f.endsWith("x")).map((t) => `${relative(SRC, f)}: ${t}`));
  expect(hits).toEqual([]);
});
