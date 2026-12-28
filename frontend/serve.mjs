/**
 * THE PAGES OF THE LIVE APP, READY MADE (28 Dec 2026). `npm run dev` hands out the source file by file and asks the app everything twice (React's
 * StrictMode, development only): right for building, slow for daily work. `npm run serve` makes the finished pages once for the commit it starts
 * from and hands those out, on the same address, with nothing installed beside Node.
 *
 *   npm run serve -- --port 5173     makes the pages if this commit has none yet, then answers. Exit 1: they could not be made, or the port is taken.
 *   npm run serve -- --make          only makes them; a server already running hands the new ones out from the next page on, without a stop.
 *
 * What it answers: the pages; `/app-version` (`hooks/useFreshPages.ts`); and `/api`, passed on to the app as it comes, in both directions, a closed
 * tab included. Stored in the browser: parts with a fingerprint in their name for good, the page itself never without asking. What the app says
 * about storing its own answers is passed on untouched. The way back is `npm run dev`.
 */
import { spawnSync, execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STAMP = "made.json";
const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript; charset=utf-8", css: "text/css; charset=utf-8", svg: "image/svg+xml", json: "application/json", txt: "text/plain; charset=utf-8", woff2: "font/woff2", png: "image/png", jpg: "image/jpeg", ico: "image/x-icon" };
const SQUEEZED = /\.(?:html|js|css|svg|json|txt)$/;
const LEAST = 1400; // an answer that fits in one network packet gains nothing
const CONNECTION_ONLY = ["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade"];

const git = (...args) => { try { return execFileSync("git", ["-C", HERE, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim(); } catch { return ""; } };

/** What the finished pages depend on: the commit, changes not committed, and the build settings (by fingerprint: a setting is never written down). */
export function wanted(env = process.env) {
  const commit = git("rev-parse", "--short=12", "HEAD");
  const settings = Object.entries(env).filter(([k]) => k.startsWith("VITE_") && k !== "VITE_API_TARGET").sort();
  const files = fs.readdirSync(HERE).filter((f) => f.startsWith(".env")).sort().map((f) => [f, fs.statSync(path.join(HERE, f)).mtimeMs]);
  const changed = commit === "" || git("status", "--porcelain", "--", ".") !== "";
  return { commit, settings: createHash("sha256").update(JSON.stringify([settings, files])).digest("hex"), changed };
}

const readStamp = (folder) => { try { return JSON.parse(fs.readFileSync(path.join(folder, STAMP), "utf8")); } catch { return null; } };

/** Makes the pages beside the ones in use and puts them in place only when they are complete. False: they could not be made; nothing has changed. */
export function make(root, want, build = viteBuild) {
  const next = path.join(root, `next-${process.pid}`), now = path.join(root, "now"), before = path.join(root, "before");
  fs.rmSync(next, { recursive: true, force: true });
  fs.mkdirSync(root, { recursive: true });
  if (!build(next) || !fs.existsSync(path.join(next, "index.html"))) { fs.rmSync(next, { recursive: true, force: true }); return false; }
  for (const file of fs.readdirSync(next, { recursive: true })) {
    const whole = path.join(next, file);
    if (!SQUEEZED.test(file) || !fs.statSync(whole).isFile()) continue;
    const data = fs.readFileSync(whole);
    fs.writeFileSync(`${whole}.br`, zlib.brotliCompressSync(data));
    fs.writeFileSync(`${whole}.gz`, zlib.gzipSync(data, { level: 9 }));
  }
  fs.writeFileSync(path.join(next, STAMP), JSON.stringify({ ...want, made: new Date().toISOString() }));
  // the pages of before stay: a tab opened then still finds its own parts
  if (fs.existsSync(now)) { fs.rmSync(before, { recursive: true, force: true }); fs.renameSync(now, before); }
  fs.renameSync(next, now);
  return true;
}

function viteBuild(folder) {
  const vite = path.join(HERE, "node_modules/vite/bin/vite.js");
  return spawnSync(process.execPath, [vite, "build", "--outDir", folder, "--emptyOutDir", "--logLevel", "warn"], { cwd: HERE, stdio: "inherit" }).status === 0;
}

/** Every file by its address, held in memory: an address that is not in the list does not exist, so no path can lead out of the folder. */
function load(root) {
  const now = path.join(root, "now"), stamp = readStamp(now);
  if (!stamp) return null;
  const files = new Map();
  const add = (folder, only) => {
    if (!fs.existsSync(folder)) return;
    for (const file of fs.readdirSync(folder, { recursive: true })) {
      const whole = path.join(folder, file), address = `/${file.split(path.sep).join("/")}`;
      if (file === STAMP || /\.(?:br|gz)$/.test(file) || files.has(address) || !address.startsWith(only) || !fs.statSync(whole).isFile()) continue;
      let data = fs.readFileSync(whole);
      const squeezed = (end) => (fs.existsSync(`${whole}.${end}`) ? fs.readFileSync(`${whole}.${end}`) : undefined);
      let br = squeezed("br"), gzip = squeezed("gz");
      if (address === "/index.html" && /^[0-9a-f]{7,40}$/.test(stamp.commit)) { // the mark `useFreshPages` compares
        data = Buffer.from(data.toString("utf8").replace("</head>", `  <meta name="app-version" content="${stamp.commit}">\n  </head>`));
        br = zlib.brotliCompressSync(data); gzip = zlib.gzipSync(data);
      }
      files.set(address, { data, br, gzip, type: TYPES[path.extname(file).slice(1)] ?? "application/octet-stream", tag: `W/"${createHash("sha256").update(data).digest("hex").slice(0, 20)}"` });
    }
  };
  add(now, "/");
  add(path.join(root, "before"), "/assets/");
  return { stamp, files };
}

const takes = (header, name) => String(header ?? "").split(",").some((part) => { const [n, ...p] = part.trim().toLowerCase().split(/\s*;\s*/); return n === name && !p.some((q) => /^q=0(?:\.0*)?$/.test(q)); });
const words = (res, status, text, more = {}) => { res.writeHead(status, { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", ...more }); res.end(text); };

/** Only by the names of this computer, or one given in SANAD_PAGES_HOSTS: a strange name that leads here is another site's page asking. */
function known(host, names) {
  const name = String(host ?? "").toLowerCase().replace(/:\d+$/, "");
  return name === "localhost" || name.endsWith(".localhost") || name === "[::1]" || net.isIPv4(name) || names.includes(name);
}

/** May this answer of the app be made smaller on its way? Never a stream, a part of a file, a download, or an answer about a sign-in. */
function squeezeAnswer(req, answer) {
  const h = answer.headers;
  if (req.method !== "GET" || answer.statusCode !== 200 || h["content-encoding"] || h["content-disposition"] || req.url.startsWith("/api/auth/")) return null;
  if (/no-transform/.test(h["cache-control"] ?? "") || !/^application\/json\b/.test(h["content-type"] ?? "")) return null;
  if (h["content-length"] !== undefined && Number(h["content-length"]) < LEAST) return null;
  if (takes(req.headers["accept-encoding"], "br")) return ["br", zlib.createBrotliCompress({ params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 4, [zlib.constants.BROTLI_PARAM_SIZE_HINT]: Number(h["content-length"] ?? 0) } })];
  return takes(req.headers["accept-encoding"], "gzip") ? ["gzip", zlib.createGzip({ level: 5 })] : null;
}

function passOn(req, res, target) {
  const without = (headers) => Object.fromEntries(Object.entries(headers).filter(([k]) => !CONNECTION_ONLY.includes(k)));
  const sent = { ...without(req.headers), host: target.host, ...(req.headers["transfer-encoding"] ? { "transfer-encoding": "chunked" } : {}) }; // a body of unknown length says so
  // a new connection each time: a kept one can be closed by the app at the very moment it is used again
  const asked = http.request({ host: target.hostname, port: target.port, method: req.method, path: req.url, headers: sent, agent: false }, (answer) => {
    const headers = without(answer.headers), small = squeezeAnswer(req, answer);
    if (/^application\/json\b/.test(headers["content-type"] ?? "")) headers.vary = headers.vary ? `${headers.vary}, Accept-Encoding` : "Accept-Encoding";
    if (small) {
      delete headers["content-length"];
      headers["content-encoding"] = small[0];
      if (headers.etag && !headers.etag.startsWith("W/")) headers.etag = `W/${headers.etag}`;
    }
    res.writeHead(answer.statusCode, headers);
    res.flushHeaders();
    answer.on("error", () => res.destroy()); // broken off: the browser must not take a half answer for a whole one
    answer.on("aborted", () => res.destroy());
    if (small) { small[1].on("error", () => res.destroy()); answer.pipe(small[1]).pipe(res); } else answer.pipe(res);
  });
  asked.on("error", () => { if (res.headersSent) res.destroy(); else words(res, 502, "The app does not answer."); });
  res.on("close", () => asked.destroy()); // the tab was closed or Stop was pressed: the app hears it
  req.pipe(asked);
}

export function pageServer(root, { target = "http://127.0.0.1:8000", hosts = [] } = {}) {
  const app = new URL(target), stampFile = path.join(root, "now", STAMP);
  const age = () => { try { return fs.statSync(stampFile).mtimeMs; } catch { return 0; } };
  let read = age(), pages = load(root);
  if (!pages) throw new Error("there are no finished pages");
  /** New pages put beside a running server are taken over as a whole, or not at all. */
  const refresh = () => {
    const found = age();
    if (!found || found === read) return;
    try { const fresh = load(root); if (fresh?.files.has("/index.html")) { pages = fresh; read = found; } } catch { /* the ones in memory stay */ }
  };
  const server = http.createServer((req, res) => {
    if (!known(req.headers.host, hosts)) return words(res, 403, "This address is not known here.");
    const address = req.url.split("?")[0];
    if (address === "/api" || address.startsWith("/api/")) return passOn(req, res, app);
    if (req.method !== "GET" && req.method !== "HEAD") return words(res, 405, "Not here.", { Allow: "GET, HEAD" });
    if (address === "/app-version") { refresh(); return words(res, 200, pages.stamp.commit); }
    let file = address === "/" ? undefined : pages.files.get(address);
    let page = address === "/index.html" || !file;
    if (page) {
      // a part that is not there must not come back as a page: the browser would keep it, or run it
      if (address !== "/" && address !== "/index.html" && (path.extname(address) || address.startsWith("/assets/"))) return words(res, 404, "Not found.");
      refresh();
      file = pages.files.get("/index.html");
    }
    const headers = {
      "Content-Type": file.type, ETag: file.tag, Vary: "Accept-Encoding", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
      "Cache-Control": page ? "no-cache" : address.startsWith("/assets/") ? "public, max-age=31536000, immutable" : "public, max-age=3600",
      ...(page ? { "X-Frame-Options": "SAMEORIGIN" } : {}),
    };
    if (String(req.headers["if-none-match"] ?? "").split(/\s*,\s*/).includes(file.tag)) { res.writeHead(304, headers); return res.end(); }
    let body = file.data;
    if (file.br && takes(req.headers["accept-encoding"], "br")) { body = file.br; headers["Content-Encoding"] = "br"; }
    else if (file.gzip && takes(req.headers["accept-encoding"], "gzip")) { body = file.gzip; headers["Content-Encoding"] = "gzip"; }
    headers["Content-Length"] = body.length;
    res.writeHead(200, headers);
    return res.end(req.method === "HEAD" ? undefined : body);
  });
  server.requestTimeout = 30 * 60 * 1000; // a large paper over a slow line
  return server;
}

const listening = (port) => new Promise((done) => { const s = net.connect(port, "127.0.0.1"); s.once("connect", () => { s.destroy(); done(true); }); s.once("error", () => done(false)); });

async function main(args) {
  const say = (line) => console.log(`${new Date().toISOString()} ${line}`);
  const at = args.indexOf("--port"), port = at < 0 ? 5173 : Number(args[at + 1]), onlyMake = args.includes("--make");
  const strange = args.filter((a, i) => a !== "--make" && !(at >= 0 && (i === at || i === at + 1)));
  if (strange.length) { console.error("Only --port <number> and --make are known here."); return 1; }
  const root = path.join(HERE, ".served");
  if (!Number.isInteger(port) || port < 1 || port > 65535) { console.error("--port wants a number"); return 1; }
  if (!onlyMake && (await listening(port))) { console.error(`Port ${port} is taken. Nothing was changed.`); return 1; }
  const want = wanted(), have = readStamp(path.join(root, "now"));
  if (want.changed || !have || have.changed || have.commit !== want.commit || have.settings !== want.settings) {
    const start = Date.now();
    if (!make(root, want)) { console.error("The pages could not be made. Nothing was changed."); return 1; }
    say(`pages made for ${want.commit || "an unnamed version"} in ${((Date.now() - start) / 1000).toFixed(1)} s`);
  }
  if (onlyMake) return 0;
  const server = pageServer(root, { target: process.env.VITE_API_TARGET, hosts: (process.env.SANAD_PAGES_HOSTS ?? "").toLowerCase().split(",").map((h) => h.trim()).filter(Boolean) });
  server.on("error", (e) => { console.error(`The pages cannot be handed out: ${e.code}`); process.exit(1); });
  server.listen(port, "127.0.0.1", () => say(`finished pages on http://127.0.0.1:${port}/`));
  for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, () => { server.close(); server.closeAllConnections(); process.exit(0); });
  return null;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main(process.argv.slice(2)).then((code) => { if (code !== null) process.exitCode = code; });
