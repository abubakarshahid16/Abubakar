/**
 * A file over 16 MB goes in parts (owner order of 2 Dec 2026): real progress in MB, a dropped part sent
 * again, Cancel, and after a reload the same file offers to continue where it stopped. INVENTED bytes only.
 */
import { createHash } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { Uploader, uploadOne } from "./Uploader";
import { RETRY_WAITS, fileKey } from "./chunkedUpload";
import { resetRoleSuggestionSwitch } from "../api/roleSuggestion";

const MB = 1024 * 1024;
const PART = 8 * MB;
const ID = "a".repeat(32);
const STORE_KEY = "ragintel.unfinishedUploads.v1";

interface Server {
  size: number;
  received: Set<number>;
  gone: boolean;
  startBody: Record<string, unknown> | null;
  completes: number;
  cancels: number;
}
let server: Server;

type Plan = "ok" | "drop" | "hang";
/** How the next try of part n goes; default "ok". */
let plan: (n: number, attempt: number) => Plan;
const puts: { n: number; sha: string; size: number }[] = [];
const hung: FakeXHR[] = [];
/** Hold the server's answer to start, finish or cancel until the test lets it go. */
let gates: { start?: Promise<void>; complete?: Promise<void>; cancelStatus?: number } = {};
/** What the upload form's "Visible to" answers; sign-in off unless a test says otherwise. */
let picker: { required: boolean; choices: string[]; default: string[] } = { required: false, choices: [], default: [] };
let completeBodies: unknown[] = [];

const total = () => Math.ceil(server.size / PART);
const progress = () => ({
  id: ID, name: "invented.pdf", size: server.size, chunk_bytes: PART, total_chunks: total(),
  received: [...server.received].sort((a, b) => a - b),
  received_bytes: [...server.received].reduce((s, n) => s + Math.min(PART, server.size - n * PART), 0),
  finished: false, result: null,
});
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

class FakeXHR {
  url = "";
  headers: Record<string, string> = {};
  status = 0;
  responseText = "";
  upload = { onprogress: null as ((e: { loaded: number }) => void) | null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  open(_m: string, url: string) { this.url = url; }
  setRequestHeader(name: string, value: string) { this.headers[name.toLowerCase()] = value; }
  abort() { this.onabort?.(); }
  send(body: Blob) {
    const n = Number(this.url.split("/").pop());
    const attempt = puts.filter((p) => p.n === n).length;
    puts.push({ n, sha: this.headers["x-chunk-sha256"], size: body.size });
    const how = plan(n, attempt);
    if (how === "hang") { hung.push(this); return; }
    setTimeout(() => {
      if (how === "drop") { this.onerror?.(); return; }
      server.received.add(n);
      this.upload.onprogress?.({ loaded: body.size });
      this.status = 200;
      this.responseText = JSON.stringify({ part: n, already_had: false, received_count: server.received.size });
      this.onload?.();
    }, 0);
  }
}

beforeEach(() => {
  resetRoleSuggestionSwitch();
  server = { size: 0, received: new Set(), gone: false, startBody: null, completes: 0, cancels: 0 };
  plan = () => "ok";
  puts.length = 0;
  hung.length = 0;
  gates = {};
  picker = { required: false, choices: [], default: [] };
  completeBodies = [];
  RETRY_WAITS.splice(0, RETRY_WAITS.length, 1, 1, 1, 1);
  window.localStorage.clear();
  vi.stubGlobal("XMLHttpRequest", FakeXHR as unknown as typeof XMLHttpRequest);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.endsWith("/documents/upload-disciplines")) return json(picker);
    if (url.endsWith("/document-kinds/role-suggestion")) return json({ enabled: false, review_roles: [], exclude_roles: [] });
    if (url === "/api/uploads" && method === "POST") {
      if (gates.start) await gates.start;
      server.startBody = JSON.parse(String(init?.body)) as Record<string, unknown>;
      server.size = Number(server.startBody.size);
      server.gone = false; // a new upload (the same invented id, for short)
      server.received = new Set();
      return json(progress());
    }
    if (url === `/api/uploads/${ID}` && method === "GET") {
      return server.gone ? json({ detail: { code: "not_found", message: "gone" } }, 404) : json(progress());
    }
    if (url === `/api/uploads/${ID}/complete`) {
      server.completes += 1;
      completeBodies.push(JSON.parse(String(init?.body ?? "null")));
      if (gates.complete) await gates.complete;
      if (server.received.size < total()) {
        return json({ detail: { code: "upload_incomplete", message: "missing" } }, 409);
      }
      return json({ ...progress(), finished: true, result: {
        document: { id: "doc_invented" }, job_id: "job_1", duplicate_of: null, awaiting_grant: false } });
    }
    if (url === `/api/uploads/${ID}` && method === "DELETE") {
      server.cancels += 1;
      if (gates.cancelStatus) {
        return json({ detail: { code: "upload_busy", message: "being finished" } }, gates.cancelStatus);
      }
      server.gone = true;
      return json({ cancelled: true });
    }
    return json({ detail: { code: "not_found", message: "unknown" } }, 404);
  }));
});

afterEach(() => vi.unstubAllGlobals());

/** An invented 17 MB file: three parts of 8, 8 and 1 MB. */
function bigFile(): File {
  const bytes = new Uint8Array(17 * MB);
  for (let i = 0; i < bytes.length; i += 4096) bytes[i] = (i / 4096) & 0xff;
  return new File([bytes], "invented.pdf", { type: "application/pdf", lastModified: 1_700_000_000_000 });
}
const sha = async (b: Blob) => createHash("sha256").update(new Uint8Array(await b.arrayBuffer())).digest("hex");

async function choose(file: File) {
  const view = render(<Uploader onUploaded={() => {}} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "choose files" })).not.toBeDisabled());
  const input = view.container.querySelector('input[type="file"]');
  if (!input) throw new Error("no file input");
  fireEvent.change(input, { target: { files: [file] } });
  return view;
}

describe("a large file goes in parts", () => {
  it("sends each part with its check code, shows MB of MB, and ends like any upload", async () => {
    const file = bigFile();
    await choose(file);
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(server.startBody?.sha256).toBe(await sha(file));
    expect(server.startBody?.size).toBe(file.size);
    expect(puts.map((p) => p.n)).toEqual([0, 1, 2]);
    for (const p of puts) expect(p.sha).toBe(await sha(file.slice(p.n * PART, (p.n + 1) * PART)));
    expect(server.completes).toBe(1);
    // finished: nothing is left to continue
    expect(window.localStorage.getItem(STORE_KEY)).toBe("{}");
  }, 20_000);

  it("shows the amount sent in MB and a Cancel button while it goes", async () => {
    plan = (n) => (n === 1 ? "hang" : "ok");
    await choose(bigFile());
    await waitFor(() => expect(screen.getByTestId("upload-amount")).toHaveTextContent("8.0 MB of 17.0 MB (47%)"),
      { timeout: 10_000 });
    expect(screen.getByRole("progressbar", { name: "Uploading invented.pdf" })).toHaveAttribute("aria-valuenow", "47");
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  }, 20_000);

  it("sends a dropped part again and still finishes", async () => {
    plan = (n, attempt) => (n === 1 && attempt < 2 ? "drop" : "ok");
    await choose(bigFile());
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(puts.filter((p) => p.n === 1)).toHaveLength(3);
    expect(server.received.size).toBe(3);
  }, 20_000);

  it("after a connection that stays down, says how to continue and remembers the upload", async () => {
    plan = (n) => (n === 2 ? "drop" : "ok");
    const file = bigFile();
    await choose(file);
    await waitFor(() => expect(screen.getByText(/Choose the same file again to continue where it stopped/))
      .toBeInTheDocument(), { timeout: 10_000 });
    expect(puts.filter((p) => p.n === 2)).toHaveLength(RETRY_WAITS.length + 1);
    expect(JSON.parse(window.localStorage.getItem(STORE_KEY) ?? "{}")[fileKey(file)]?.id).toBe(ID);
  }, 20_000);

  it("Cancel stops the part being sent and removes what the server held", async () => {
    plan = (n) => (n === 1 ? "hang" : "ok");
    const file = bigFile();
    await choose(file);
    await waitFor(() => expect(hung).toHaveLength(1), { timeout: 10_000 });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByText("Upload cancelled. Nothing was kept.")).toBeInTheDocument());
    await waitFor(() => expect(server.cancels).toBe(1));
    expect(server.completes).toBe(0);
    expect(JSON.parse(window.localStorage.getItem(STORE_KEY) ?? "{}")[fileKey(file)]).toBeUndefined();
  }, 20_000);

  it("after a reload, the same file offers to continue and sends only the missing parts", async () => {
    const file = bigFile();
    server.size = file.size;
    server.received = new Set([0]);
    window.localStorage.setItem(STORE_KEY, JSON.stringify({ [fileKey(file)]: { id: ID, sha256: await sha(file), disciplines: [] } }));
    await choose(file);
    await waitFor(() => expect(screen.getByTestId("upload-resume")).toHaveTextContent(
      "8.0 MB of 17.0 MB arrived before it stopped."));
    fireEvent.click(screen.getByRole("button", { name: "Continue the upload where it stopped" }));
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(puts.map((p) => p.n)).toEqual([1, 2]);
    expect(server.startBody).toBeNull(); // no new upload was started
  }, 20_000);

  it("Start again removes the old parts and sends the whole file", async () => {
    const file = bigFile();
    server.size = file.size;
    server.received = new Set([0]);
    window.localStorage.setItem(STORE_KEY, JSON.stringify({ [fileKey(file)]: { id: ID, sha256: await sha(file), disciplines: [] } }));
    await choose(file);
    await waitFor(() => expect(screen.getByRole("button", { name: "Start again" })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Start again" }));
    await waitFor(() => expect(server.cancels).toBe(1));
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(server.startBody?.sha256).toBe(await sha(file));
    expect(puts.map((p) => p.n)).toEqual([0, 1, 2]);
  }, 20_000);

  it("works when the browser keeps nothing", async () => {
    const throwing = {
      getItem: () => { throw new Error("blocked"); },
      setItem: () => { throw new Error("blocked"); },
      removeItem: () => { throw new Error("blocked"); },
      clear: () => {},
    };
    vi.stubGlobal("localStorage", throwing);
    Object.defineProperty(window, "localStorage", { value: throwing, configurable: true });
    await choose(bigFile());
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
  }, 20_000);

  it("uploadOne, used by the review page and the missing-standards panel, sends a large file in parts too", async () => {
    const file = bigFile();
    const seen: number[] = [];
    const end = await uploadOne(file, ["Civil"], (p) => seen.push(p), "review");
    expect(end).toEqual({ phase: "done", documentId: "doc_invented", duplicateOf: null, awaitingGrant: false });
    expect(puts.map((p) => p.n)).toEqual([0, 1, 2]);
    expect(server.startBody).toMatchObject({ disciplines: ["Civil"], uploaded_from: "review" });
    expect(seen.at(-1)).toBe(100);
  }, 20_000);

  it("uploadOne continues by itself an upload of the same file that stopped part way", async () => {
    const file = bigFile();
    server.size = file.size;
    server.received = new Set([0, 1]);
    window.localStorage.setItem(STORE_KEY, JSON.stringify({ [fileKey(file)]: { id: ID, sha256: await sha(file), disciplines: [] } }));
    const end = await uploadOne(file, [], () => {});
    expect(end.phase).toBe("done");
    expect(puts.map((p) => p.n)).toEqual([2]);
    expect(server.startBody).toBeNull();
  }, 20_000);

  it("Cancel pressed while the server starts the upload removes that new upload and remembers nothing", async () => {
    let letStart = () => {};
    gates.start = new Promise<void>((r) => { letStart = r; });
    const file = bigFile();
    await choose(file);
    await waitFor(() => expect(screen.getByText(/getting it ready 100%/)).toBeInTheDocument(), { timeout: 10_000 });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    letStart();
    await waitFor(() => expect(screen.getByText("Upload cancelled. Nothing was kept.")).toBeInTheDocument());
    expect(server.cancels).toBe(1);
    expect(puts).toHaveLength(0);
    expect(JSON.parse(window.localStorage.getItem(STORE_KEY) ?? "{}")[fileKey(file)]).toBeUndefined();
  }, 20_000);

  it("offers no Cancel once the file is being put together, and ends stored", async () => {
    let letFinish = () => {};
    gates.complete = new Promise<void>((r) => { letFinish = r; });
    await choose(bigFile());
    await waitFor(() => expect(screen.getByText("putting it together")).toBeInTheDocument(), { timeout: 10_000 });
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    letFinish();
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument());
    expect(screen.queryByText(/Nothing was kept/)).toBeNull();
  }, 20_000);

  it("never says nothing was kept when the server refuses the cancel", async () => {
    plan = (n) => (n === 1 ? "hang" : "ok");
    gates.cancelStatus = 409;
    await choose(bigFile());
    await waitFor(() => expect(hung).toHaveLength(1), { timeout: 10_000 });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByText(/the server did not confirm it/)).toBeInTheDocument());
    expect(screen.queryByText(/Nothing was kept/)).toBeNull();
  }, 20_000);

  it("reads each part of the file once: its check code comes from the first read", async () => {
    const reads = vi.spyOn(Blob.prototype, "arrayBuffer");
    await choose(bigFile());
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(reads).toHaveBeenCalledTimes(3); // three parts, each read once
    reads.mockRestore();
  }, 20_000);

  it("finishes only for the disciplines ticked now, and says them before continuing", async () => {
    picker = { required: true, choices: ["Civil", "Mechanical"], default: ["Civil"] };
    const file = bigFile();
    server.size = file.size;
    server.received = new Set([0]);
    window.localStorage.setItem(STORE_KEY, JSON.stringify({
      [fileKey(file)]: { id: ID, sha256: await sha(file), disciplines: ["Civil"] } }));
    await choose(file);
    await waitFor(() => expect(screen.getByTestId("upload-resume-visible")).toHaveTextContent("It will be visible to: Civil."));
    fireEvent.click(screen.getByRole("button", { name: "Continue the upload where it stopped" }));
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(completeBodies).toEqual([{ disciplines: ["Civil"], uploaded_from: null }]);
  }, 20_000);

  it("never continues an upload started for other disciplines: its parts go and the file starts again", async () => {
    picker = { required: true, choices: ["Civil", "Mechanical"], default: ["Civil"] };
    const file = bigFile();
    server.size = file.size;
    server.received = new Set([0]);
    window.localStorage.setItem(STORE_KEY, JSON.stringify({
      [fileKey(file)]: { id: ID, sha256: await sha(file), disciplines: ["Civil", "Mechanical"] } }));
    await choose(file);
    await waitFor(() => expect(screen.getByText("waiting to be read")).toBeInTheDocument(), { timeout: 10_000 });
    expect(screen.queryByRole("button", { name: "Continue the upload where it stopped" })).toBeNull();
    expect(server.cancels).toBe(1); // the old upload's parts were removed
    expect(server.startBody).toMatchObject({ disciplines: ["Civil"] });
    expect(puts.map((p) => p.n)).toEqual([0, 1, 2]);
  }, 20_000);

  it("uploadOne tells the review page and the missing-standards panel while the file is being got ready", async () => {
    const seen: Array<[number, boolean | undefined]> = [];
    await uploadOne(bigFile(), [], (p, preparing) => seen.push([p, preparing]));
    expect(seen.some(([, preparing]) => preparing === true)).toBe(true);
    expect(seen.at(-1)).toEqual([100, false]);
  }, 20_000);
});
