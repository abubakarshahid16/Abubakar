// @vitest-environment node
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";
import { afterEach, beforeEach, expect, test } from "vitest";
import { make, pageServer } from "../serve.mjs";

const PART = "console.log('part');".repeat(200);
let root, app, seen, answer, open;

/** The finished pages of an invented version: what the page tool would have written. */
const build = (part, body = "") => (folder) => {
  fs.mkdirSync(path.join(folder, "assets"), { recursive: true });
  fs.writeFileSync(path.join(folder, "index.html"), `<html><head><title>x</title></head><body>${body}<script src="/assets/${part}"></script></body></html>`);
  fs.writeFileSync(path.join(folder, "assets", part), PART);
  fs.writeFileSync(path.join(folder, "favicon.svg"), "<svg/>");
  return true;
};
const listen = (server) => new Promise((done) => { open.push(server); server.listen(0, "127.0.0.1", () => done(server.address().port)); });
const ask = (port, url, { method = "GET", headers = {}, body } = {}) => new Promise((done, fail) => {
  const q = http.request({ host: "127.0.0.1", port, path: url, method, headers, agent: false }, (r) => {
    const parts = [];
    r.on("data", (d) => parts.push(d)); r.on("error", fail);
    r.on("end", () => done({ status: r.statusCode, headers: r.headers, body: Buffer.concat(parts) }));
  });
  q.on("error", fail); q.end(body);
});

beforeEach(async () => {
  open = []; seen = [];
  root = fs.mkdtempSync(path.join(os.tmpdir(), "served-"));
  make(root, { commit: "aaaaaaaaaaaa" }, build("one-1.js"));
  answer = (q, r) => { r.setHeader("Content-Type", "application/json"); r.end("{}"); };
  app = await listen(http.createServer((q, r) => {
    const parts = [];
    q.on("data", (d) => parts.push(d));
    q.on("end", () => { seen.push({ method: q.method, url: q.url, headers: q.headers, body: Buffer.concat(parts).toString() }); answer(q, r); });
  }));
});
afterEach(() => { for (const s of open) { s.closeAllConnections(); s.close(); } fs.rmSync(root, { recursive: true, force: true }); });
const pages = (more = {}) => listen(pageServer(root, { target: `http://127.0.0.1:${app}`, ...more }));

test("the page is asked for each time, its parts are kept for good, and both come squeezed", async () => {
  const port = await pages();
  const page = await ask(port, "/");
  expect(page.headers["cache-control"]).toBe("no-cache");
  expect(page.body.toString()).toContain('<meta name="app-version" content="aaaaaaaaaaaa">');
  expect((await ask(port, "/app-version")).body.toString()).toBe("aaaaaaaaaaaa");
  expect((await ask(port, "/", { headers: { "If-None-Match": page.headers.etag } })).status).toBe(304);
  const part = await ask(port, "/assets/one-1.js", { headers: { "Accept-Encoding": "gzip, br" } });
  expect(part.headers["cache-control"]).toContain("immutable");
  expect(part.headers["content-encoding"]).toBe("br");
  expect(zlib.brotliDecompressSync(part.body).toString()).toBe(PART);
  const gz = await ask(port, "/assets/one-1.js", { headers: { "Accept-Encoding": "gzip, br;q=0" } });
  expect(zlib.gunzipSync(gz.body).toString()).toBe(PART);
  expect((await ask(port, "/assets/one-1.js")).body.toString()).toBe(PART);
  const squeezedPage = await ask(port, "/", { headers: { "Accept-Encoding": "br" } });
  expect(zlib.brotliDecompressSync(squeezedPage.body).toString()).toBe(page.body.toString());
});

test("a part that is missing is a plain 404, and no path leads out of the folder", async () => {
  const port = await pages();
  for (const url of ["/assets/gone.js", "/made.json", "/src/main.tsx", "/../../etc/passwd.txt", "/%2e%2e/package.json"]) {
    const r = await ask(port, url);
    expect([url, r.status, r.headers["cache-control"]]).toEqual([url, 404, "no-store"]);
  }
  expect((await ask(port, "/letters")).body.toString()).toContain("<title>x</title>");
  expect((await ask(port, "/", { method: "POST" })).status).toBe(405);
});

test("a strange name that leads to this computer gets neither the pages nor the app", async () => {
  const port = await pages({ hosts: ["sanad.example"] });
  for (const url of ["/", "/api/health"]) expect((await ask(port, url, { headers: { Host: "evil.example" } })).status).toBe(403);
  expect(seen).toEqual([]);
  for (const Host of ["localhost:5173", "127.0.0.1:5173", "sanad.example"]) expect((await ask(port, "/", { headers: { Host } })).status).toBe(200);
});

test("new pages are handed out without a stop, and an open tab still finds its old parts", async () => {
  const port = await pages();
  make(root, { commit: "bbbbbbbbbbbb" }, build("two-2.js", "new"));
  fs.utimesSync(path.join(root, "now/made.json"), new Date(), new Date(Date.now() + 5000));
  expect((await ask(port, "/app-version")).body.toString()).toBe("bbbbbbbbbbbb");
  expect((await ask(port, "/")).body.toString()).toContain("new");
  expect((await ask(port, "/assets/two-2.js")).status).toBe(200);
  expect((await ask(port, "/assets/one-1.js")).status).toBe(200);
});

test("pages that could not be made change nothing", async () => {
  const port = await pages();
  expect(make(root, { commit: "cccccccccccc" }, () => false)).toBe(false);
  expect(make(root, { commit: "cccccccccccc" }, (folder) => { fs.mkdirSync(folder); return true; })).toBe(false);
  expect((await ask(port, "/app-version")).body.toString()).toBe("aaaaaaaaaaaa");
  expect(fs.readdirSync(root)).toEqual(["now"]);
});

test("a question goes to the app as it came, and its answer comes back smaller but the same", async () => {
  const text = JSON.stringify({ rows: Array.from({ length: 400 }, (_, i) => ({ i, name: `row ${i}` })) });
  answer = (q, r) => { r.setHeader("Content-Type", "application/json"); r.setHeader("Cache-Control", "private, no-store"); r.setHeader("Content-Length", text.length); r.setHeader("X-Request-ID", "r1"); r.end(text); };
  const port = await pages();
  const r = await ask(port, "/api/things?a=1&b=%20", { headers: { "Accept-Encoding": "br", Authorization: "Bearer t", Cookie: "c=1" } });
  expect(JSON.parse(zlib.brotliDecompressSync(r.body))).toEqual(JSON.parse(text));
  expect(r.body.length).toBeLessThan(text.length / 4);
  expect([r.headers["cache-control"], r.headers["x-request-id"], r.headers["content-length"], r.headers.vary]).toEqual(["private, no-store", "r1", undefined, "Accept-Encoding"]);
  expect(seen[0]).toMatchObject({ url: "/api/things?a=1&b=%20", headers: { authorization: "Bearer t", cookie: "c=1", host: `127.0.0.1:${app}` } });
  await ask(port, "/api/up", { method: "PUT", body: "x".repeat(300_000), headers: { "Content-Length": 300_000 } });
  expect([seen[1].method, seen[1].body.length]).toEqual(["PUT", 300_000]);
  await ask(port, "/api/gone", { method: "DELETE", body: "unknown length", headers: { "Transfer-Encoding": "chunked" } });
  expect([seen[2].method, seen[2].body]).toEqual(["DELETE", "unknown length"]);
});

test("a stream, a download, a part of a film, a refusal and a sign-in are passed on untouched", async () => {
  const long = "y".repeat(5000);
  const port = await pages();
  for (const [url, status, headers] of [
    ["/api/chat", 200, { "Content-Type": "text/event-stream" }],
    ["/api/file", 200, { "Content-Type": "application/json", "Content-Disposition": "attachment" }],
    ["/api/film", 206, { "Content-Type": "video/mp4", "Content-Range": "bytes 0-4999/9000" }],
    ["/api/no", 422, { "Content-Type": "application/json" }],
    ["/api/auth/login", 200, { "Content-Type": "application/json" }],
  ]) {
    answer = (q, r) => { r.writeHead(status, headers); r.end(long); };
    const r = await ask(port, url, { headers: { "Accept-Encoding": "br", Range: "bytes=0-4999" } });
    expect([url, r.status, r.headers["content-encoding"], r.body.toString() === long]).toEqual([url, status, undefined, true]);
  }
  expect(seen[2].headers.range).toBe("bytes=0-4999");
});

test("the words of an answer arrive one by one, and closing the tab reaches the app", async () => {
  let gone;
  const closed = new Promise((done) => { gone = done; });
  answer = (q, r) => { r.writeHead(200, { "Content-Type": "text/event-stream" }); r.write("data: one\n\n"); r.on("close", gone); };
  const port = await pages();
  await new Promise((done, fail) => {
    const q = http.get({ host: "127.0.0.1", port, path: "/api/chat", agent: false }, (r) => { r.once("data", (d) => { expect(d.toString()).toBe("data: one\n\n"); q.destroy(); done(); }); r.on("error", () => undefined); });
    q.on("error", fail);
  });
  await closed;
});

test("an app that is away is a 502, and an answer that breaks off is no whole answer", async () => {
  const port = await pages();
  for (const kind of ["application/json", "text/plain"]) {
    answer = (q, r) => { r.writeHead(200, { "Content-Type": kind }); r.write("z".repeat(100_000)); setTimeout(() => r.destroy(), 20); };
    await expect(ask(port, "/api/half", { headers: { "Accept-Encoding": "br" } })).rejects.toThrow();
  }
  const away = await listen(pageServer(root, { target: "http://127.0.0.1:1" }));
  expect((await ask(away, "/api/health")).status).toBe(502);
});
