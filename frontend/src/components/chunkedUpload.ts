/**
 * A large file sent in parts, so it survives a dropped connection, a page reload and a restart of the app
 * (owner order of 2 Dec 2026: engineers upload 89 MB and 320 MB PDFs from the normal screen).
 *
 * 1. The whole file's check code (SHA-256) is worked out, one 8 MB slice at a time.
 * 2. The upload starts on the server with the same checks as a one-request upload (who may see it).
 * 3. Each part goes with its own check code. A dropped part is sent again, a few times, waiting longer each
 *    time. A part the server already has is skipped, so a continued upload sends only what is missing.
 * 4. The server checks the whole file against the code from step 1, then reads it as it reads any upload.
 *
 * The browser remembers the upload (file name + size + last change time) so choosing the same file after a
 * reload offers to continue it. Remembering is a convenience: if the browser refuses, the upload still works.
 */
import { uploadsApi, sendPart } from "../api/uploads";
import { sha256OfBlob, sha256OfFileAndParts } from "../api/sha256";
import type { UploadAccepted } from "../types/api";

export { LARGE_FILE_BYTES } from "./uploadOne";
const SLICE_BYTES = 8 * 1024 * 1024;
/** Waits before each new try of a dropped part, in milliseconds. */
export const RETRY_WAITS = [1000, 2000, 4000, 8000];
const STORE_KEY = "ragintel.unfinishedUploads.v1";

export interface Remembered {
  id: string;
  sha256: string;
  /** Who the upload was started for: a continued upload is only ever finished for the same choice. */
  disciplines: string[];
  uploadedFrom?: string;
}

/** The choice an upload is made with now (the disciplines ticked, the page it came in on). */
export interface Choice {
  disciplines: string[];
  uploadedFrom?: string;
}

const sameChoice = (r: Remembered, c: Choice) =>
  JSON.stringify([...(r.disciplines ?? [])].sort()) === JSON.stringify([...c.disciplines].sort())
  && (r.uploadedFrom ?? "") === (c.uploadedFrom ?? "");

export type ChunkedState =
  | { phase: "preparing"; percent: number }
  | { phase: "uploading"; percent: number; sentBytes: number; totalBytes: number; retrying: boolean }
  | { phase: "resumable"; remembered: Remembered; receivedBytes: number; totalBytes: number }
  | { phase: "finishing" }
  /** `cleared`: the server confirmed the parts are gone (or held none). Only then does the screen say "nothing was kept". */
  | { phase: "cancelled"; cleared: boolean }
  | { phase: "done"; documentId: string; duplicateOf: string | null; awaitingGrant: boolean }
  | { phase: "error"; code: string; message: string; canContinue: boolean };

export const fileKey = (file: File) => `${file.name}|${file.size}|${file.lastModified}`;

function readStore(): Record<string, Remembered> {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === "object" ? (parsed as Record<string, Remembered>) : {};
  } catch {
    return {};
  }
}

function writeStore(store: Record<string, Remembered>): void {
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify(store));
  } catch {
    /* a browser that keeps nothing: the upload works, it just cannot be continued after a reload */
  }
}

export function remembered(file: File): Remembered | null {
  const r = readStore()[fileKey(file)];
  return r && typeof r.id === "string" && typeof r.sha256 === "string" ? r : null;
}

function remember(file: File, r: Remembered): void {
  writeStore({ ...readStore(), [fileKey(file)]: r });
}

export function forget(file: File): void {
  const store = readStore();
  if (fileKey(file) in store) {
    delete store[fileKey(file)];
    writeStore(store);
  }
}

/** An unfinished upload of this same file, still held by the server, or null. One started for another choice
 *  (a discipline ticked or unticked since) is never continued: its parts are removed and the file goes again. */
export async function unfinished(
  file: File,
  choice: Choice,
): Promise<{ remembered: Remembered; receivedBytes: number } | null> {
  const r = remembered(file);
  if (!r) return null;
  if (!Array.isArray(r.disciplines) || !sameChoice(r, choice)) {
    forget(file);
    void uploadsApi.cancel(r.id);
    return null;
  }
  const seen = await uploadsApi.progress(r.id);
  if (!seen.ok) {
    if (!seen.disconnected) forget(file);
    return null;
  }
  if (seen.data.finished || seen.data.size !== file.size) return null;
  return { remembered: r, receivedBytes: seen.data.received_bytes };
}

const DROPPED =
  "The connection dropped. Choose the same file again to continue where it stopped.";
const NOT_FOUND = "This upload was not found. Choose the file again to start over.";

function doneOf(result: UploadAccepted | null): ChunkedState {
  return {
    phase: "done",
    documentId: result?.document?.id ?? "",
    duplicateOf: result?.duplicate_of ?? null,
    awaitingGrant: result?.awaiting_grant === true,
  };
}

export class ChunkedUpload {
  private stopped = false;
  /** True once the server is asked to put the parts together: from then on the document may be stored, so
   *  Cancel is no longer offered and never answers "nothing was kept". */
  private finishing = false;
  private cancelling: Promise<boolean> | null = null;
  private abortPart: (() => void) | null = null;
  private id: string | null = null;
  /** Each part's check code from the first read of the file (for parts of `SLICE_BYTES`). */
  private partShas: string[] = [];

  private readonly file: File;
  private readonly options: { disciplines: string[]; uploadedFrom?: string; sleep?: (ms: number) => Promise<void> };

  constructor(
    file: File,
    options: { disciplines: string[]; uploadedFrom?: string; sleep?: (ms: number) => Promise<void> },
  ) {
    this.file = file;
    this.options = options;
  }

  /** Stop sending and remove the parts the server holds. Resolves true when the server confirmed it (or held
   *  nothing yet), false when it could not (it is already finishing, or did not answer). Too late once
   *  finishing has started: then nothing is stopped and it resolves false. */
  cancel(): Promise<boolean> {
    if (this.finishing) return Promise.resolve(false);
    if (this.cancelling) return this.cancelling;
    this.stopped = true;
    this.abortPart?.();
    forget(this.file);
    const id = this.id;
    this.cancelling = id ? uploadsApi.cancel(id).then((r) => r.ok) : Promise.resolve(true);
    return this.cancelling;
  }

  get canCancel(): boolean {
    return !this.finishing && !this.stopped;
  }

  /** How a cancelled run ends: "nothing was kept" only when the server said so. */
  private async cancelled(): Promise<ChunkedState> {
    return { phase: "cancelled", cleared: this.cancelling ? await this.cancelling : true };
  }

  private sleep(ms: number): Promise<void> {
    return this.options.sleep ? this.options.sleep(ms) : new Promise((r) => setTimeout(r, ms));
  }

  async run(onState: (s: ChunkedState) => void, resume?: Remembered): Promise<ChunkedState> {
    const file = this.file;
    let sha = resume?.sha256 ?? null;
    this.id = resume?.id ?? null;

    if (!this.id || !sha) {
      onState({ phase: "preparing", percent: 0 });
      const hashed = await sha256OfFileAndParts(file, SLICE_BYTES,
        (done) => onState({ phase: "preparing", percent: Math.floor((done / file.size) * 100) }),
        () => this.stopped);
      if (hashed === null || this.stopped) return this.cancelled();
      sha = hashed.whole;
      this.partShas = hashed.parts;
      const started = await uploadsApi.start({
        name: file.name,
        size: file.size,
        sha256: sha,
        disciplines: this.options.disciplines,
        ...(this.options.uploadedFrom ? { uploaded_from: this.options.uploadedFrom } : {}),
      });
      if (!started.ok) {
        return { phase: "error", code: started.error.code, message: started.error.message, canContinue: false };
      }
      if (this.stopped) {
        // Cancel was pressed while the server was starting it: remove that new upload too, and remember nothing.
        const removed = await uploadsApi.cancel(started.data.id);
        return { phase: "cancelled", cleared: removed.ok };
      }
      this.id = started.data.id;
      remember(file, {
        id: this.id,
        sha256: sha,
        disciplines: this.options.disciplines,
        ...(this.options.uploadedFrom ? { uploadedFrom: this.options.uploadedFrom } : {}),
      });
    }
    if (this.stopped) return this.cancelled();

    for (let round = 0; round < 2; round += 1) {
      const sent = await this.sendMissing(onState);
      if (sent !== null) return sent;
      const finished = await this.finish(onState);
      if (finished !== "missing") return finished;
    }
    return { phase: "error", code: "upload_incomplete", message: DROPPED, canContinue: true };
  }

  /** Send every part the server does not have yet. Null when all arrived; otherwise how it ended. */
  private async sendMissing(onState: (s: ChunkedState) => void): Promise<ChunkedState | null> {
    const id = this.id as string;
    const seen = await uploadsApi.progress(id);
    if (!seen.ok) {
      if (seen.disconnected) return { phase: "error", code: "internal", message: DROPPED, canContinue: true };
      forget(this.file);
      return { phase: "error", code: seen.error.code, message: NOT_FOUND, canContinue: false };
    }
    const { chunk_bytes: partBytes, total_chunks: total } = seen.data;
    const have = new Set(seen.data.received);
    let sentBytes = seen.data.received_bytes;
    const size = this.file.size;
    const show = (extra: number, retrying: boolean) =>
      onState({
        phase: "uploading",
        sentBytes: sentBytes + extra,
        totalBytes: size,
        percent: Math.min(100, Math.floor(((sentBytes + extra) / size) * 100)),
        retrying,
      });
    show(0, false);

    for (let n = 0; n < total; n += 1) {
      if (have.has(n)) continue;
      const part = this.file.slice(n * partBytes, Math.min((n + 1) * partBytes, size));
      // the code from the first read when the parts are the size it was read in; read again only otherwise
      const partSha = partBytes === SLICE_BYTES && this.partShas[n] ? this.partShas[n] : await sha256OfBlob(part);
      for (let attempt = 0; ; attempt += 1) {
        if (this.stopped) return this.cancelled();
        const outcome = await sendPart(id, n, part, partSha, (b) => show(b, false), (abort) => {
          this.abortPart = abort;
        });
        this.abortPart = null;
        if (this.stopped) return this.cancelled();
        if (outcome.ok) break;
        if (outcome.status === 404) {
          forget(this.file);
          return { phase: "error", code: "not_found", message: NOT_FOUND, canContinue: false };
        }
        const worthAnotherTry = outcome.network || outcome.code === "upload_changed";
        if (!worthAnotherTry) {
          await this.cancel();
          return { phase: "error", code: outcome.code, message: outcome.message, canContinue: false };
        }
        if (attempt >= RETRY_WAITS.length) {
          return { phase: "error", code: "internal", message: DROPPED, canContinue: true };
        }
        show(0, true);
        await this.sleep(RETRY_WAITS[attempt]);
      }
      sentBytes += part.size;
      show(0, false);
    }
    return null;
  }

  /** Ask the server to put the parts together. `missing` when it says a part has not arrived. */
  private async finish(onState: (s: ChunkedState) => void): Promise<ChunkedState | "missing"> {
    const id = this.id as string;
    if (this.stopped) return this.cancelled();
    this.finishing = true;
    onState({ phase: "finishing" });
    for (let attempt = 0; ; attempt += 1) {
      // who the person wants it visible to NOW: the server refuses a choice that differs from the start
      const done = await uploadsApi.complete(id, {
        disciplines: this.options.disciplines,
        uploaded_from: this.options.uploadedFrom ?? null,
      });
      if (done.ok) {
        forget(this.file);
        return doneOf(done.data.result);
      }
      if (done.error.code === "upload_incomplete") {
        this.finishing = false;
        return "missing";
      }
      if (done.disconnected || done.error.code === "upload_busy") {
        if (attempt >= RETRY_WAITS.length) {
          return { phase: "error", code: "internal", message: DROPPED, canContinue: true };
        }
        await this.sleep(RETRY_WAITS[attempt]);
        continue;
      }
      forget(this.file);
      return { phase: "error", code: done.error.code, message: done.error.message, canContinue: false };
    }
  }
}
