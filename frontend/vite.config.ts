import { execFileSync } from "node:child_process";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/** WHICH PAGES THESE ARE (owner, 25 Dec 2026: a tab left open over an install kept showing the old pages). The commit the pages come from stands
 *  in the page itself, and the same server says at /app-version which one it gives out now; `hooks/useFreshPages.ts` compares the two. Both are
 *  read anew each time, as this server gives out the files as they stand. Only here: a copy built by hand carries no mark and compares nothing (`npm run serve` puts its own mark in, `serve.mjs`). It is not
 *  on /api/health, which tells a stranger nothing of the version. Not a git checkout: nothing is said and nothing is compared. */
function pagesVersion(): Plugin {
  const id = () => {
    try { return execFileSync("git", ["rev-parse", "--short=12", "HEAD"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim(); } catch { return ""; }
  };
  const say = (server: { middlewares: { use: (path: string, answer: (q: unknown, r: { setHeader: (k: string, v: string) => void; end: (body: string) => void }) => void) => unknown } }) => {
    server.middlewares.use("/app-version", (_, r) => { r.setHeader("Content-Type", "text/plain"); r.setHeader("Cache-Control", "no-store"); r.end(id()); });
  };
  return { name: "pages-version", configureServer: say, apply: "serve", transformIndexHtml: () => { const now = id(); return now ? [{ tag: "meta", attrs: { name: "app-version", content: now }, injectTo: "head" as const }] : []; } };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), pagesVersion()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    // The dev proxy target is configurable so a second backend - one with
    // AUTH_MODE disabled, say, for a screenshot or a smoke run - can be
    // pointed at without editing this file. Defaults to the ordinary one.
    proxy: { "/api": process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000" },
    fs: { allow: [".."] },
  },
});
