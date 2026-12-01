/**
 * Drag-and-drop multi-file upload with per-file progress.
 *
 * XMLHttpRequest rather than fetch, because fetch cannot report upload
 * progress and a 100 MB specification uploading with no feedback looks
 * identical to a hung application.
 *
 * That makes this the one transport `api.request()` does not own, so the
 * bearer header has to be attached here explicitly - see `api.authorize`.
 * Without it every upload is a 401 under AUTH_MODE=demo_required, and the
 * screen reports "Cannot reach the backend" for a server that answered.
 *
 * WHO MAY SEE IT (#609). With sign-in on, every upload names at least one
 * discipline, defaulting to the uploader's own and changeable before the
 * file is chosen. The API refuses an upload with none, because a document no
 * discipline can see is invisible in every engineer's review and chat. With
 * sign-in off everyone reads everything, so nothing is asked.
 *
 * LARGE FILES (owner order of 2 Dec 2026). A file over 16 MB goes in parts (`chunkedUpload.ts`): real
 * progress in MB, a Cancel button, a dropped part sent again, and after a reload the same file chosen
 * again offers to continue where it stopped. Smaller files keep the one-request upload below.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, authorize, reportResponseStatus } from "../api/client";
import { roleSuggestionSwitch } from "../api/roleSuggestion";
import { errorOf, uploadsApi } from "../api/uploads";
import {
  ChunkedUpload,
  LARGE_FILE_BYTES,
  forget,
  unfinished,
  type ChunkedState,
  type Remembered,
} from "./chunkedUpload";
import { Button, LinkButton } from "./kit/Kit";

type Picker =
  | { s: "loading" }
  | { s: "off" }
  | { s: "ready"; choices: string[]; chosen: string[] }
  | { s: "error" };

export type UploadState =
  | { phase: "uploading"; percent: number; sentBytes?: number; totalBytes?: number; retrying?: boolean }
  | {
      phase: "done";
      documentId: string;
      duplicateOf: string | null;
      awaitingGrant: boolean;
    }
  | { phase: "error"; code: string; message: string; canContinue?: boolean }
  | Exclude<ChunkedState, { phase: "uploading" | "done" | "error" }>;

/** What a cancelled upload says: "nothing was kept" only when the server confirmed it. */
export function cancelledWords(cleared: boolean): string {
  return cleared
    ? "Upload cancelled. Nothing was kept."
    : "Upload cancelled here, but the server did not confirm it. Check the Documents list.";
}

/** "12.5 MB": one decimal, so the number moves while a large file is sent. */
export const mb = (bytes: number) => `${(bytes / (1024 * 1024)).toFixed(1)} MB`;

export interface UploadItem {
  id: string;
  name: string;
  size: number;
  state: UploadState;
}

/** Upload one file. A file over 16 MB goes in parts (continued by itself if this same file stopped part way
 *  before), so every page that uploads through here - the review page and the missing-standards panel too -
 *  gets the resumable path; a smaller one is one request. */
export async function uploadOne(
  file: File,
  disciplines: string[],
  onProgress: (percent: number) => void,
  uploadedFrom?: string,
): Promise<UploadState> {
  if (file.size <= LARGE_FILE_BYTES) return uploadInOneRequest(file, disciplines, onProgress, uploadedFrom);
  const prior = await unfinished(file);
  const upload = new ChunkedUpload(file, { disciplines, ...(uploadedFrom ? { uploadedFrom } : {}) });
  const end = await upload.run((s) => {
    if (s.phase === "uploading") onProgress(s.percent);
  }, prior?.remembered);
  if (end.phase === "done" || end.phase === "error") return end;
  return { phase: "error", code: "cancelled", message: cancelledWords(end.phase === "cancelled" && end.cleared) };
}

function uploadInOneRequest(
  file: File,
  disciplines: string[],
  onProgress: (percent: number) => void,
  uploadedFrom?: string,
): Promise<UploadState> {
  return new Promise((resolve) => {
    const form = new FormData();
    form.append("file", file);
    for (const name of disciplines) form.append("disciplines", name);
    // Order 14 lane E: the page the file came in on, only when the suggested role is on (the caller decides).
    if (uploadedFrom) form.append("uploaded_from", uploadedFrom);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents");
    // After open(), before send(): setRequestHeader throws outside that window.
    // The token goes in the header and nowhere else - never on the URL, which
    // is logged by every proxy and kept in browser history.
    authorize((name, value) => xhr.setRequestHeader(name, value));

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onerror = () =>
      resolve({
        phase: "error",
        code: "internal",
        message: "Cannot reach the app's server. Ask whoever runs the app to check it, then try again.",
      });
    xhr.onload = () => {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(xhr.responseText) as Record<string, unknown>;
      } catch {
        /* fall through to the generic error below */
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        const doc = body.document as { id: string } | undefined;
        resolve({
          phase: "done",
          documentId: doc?.id ?? "",
          duplicateOf: (body.duplicate_of as string | null) ?? null,
          awaitingGrant: body.awaiting_grant === true,
        });
      } else {
        // A 401 here signs the reader out exactly as it does on every other
        // request (audit 2026-09-30) - the upload cannot succeed on a dead
        // session, and "Upload failed" alone leaves them on a dead screen.
        reportResponseStatus(xhr.status);
        const detail = errorOf(body);
        resolve({
          phase: "error",
          code: detail?.code ?? "internal",
          message: detail?.message ?? `Upload failed (HTTP ${xhr.status}).`,
        });
      }
    };
    xhr.send(form);
  });
}

export function Uploader({ onUploaded }: { onUploaded: () => void }) {
  const [items, setItems] = useState<UploadItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const [picker, setPicker] = useState<Picker>({ s: "loading" });
  const inputRef = useRef<HTMLInputElement>(null);
  /** The large uploads under way (for Cancel) and the files waiting for "Continue" or "Start again". */
  const running = useRef(new Map<string, ChunkedUpload>());
  const waiting = useRef(new Map<string, File>());

  useEffect(() => {
    let live = true;
    void api.uploadDisciplines().then((r) => {
      if (!live) return;
      if (!r.ok) {
        setPicker({ s: "error" });
      } else if (!r.data.required) {
        setPicker({ s: "off" });
      } else {
        setPicker({ s: "ready", choices: r.data.choices, chosen: r.data.default });
      }
    });
    return () => {
      live = false;
    };
  }, []);

  const chosen = picker.s === "ready" ? picker.chosen : [];
  // Uploading waits for the answer: a file sent before it would carry no
  // discipline and be refused.
  const blocked = picker.s === "loading" || picker.s === "error"
    || (picker.s === "ready" && chosen.length === 0);

  const toggle = (name: string) =>
    setPicker((p) =>
      p.s !== "ready"
        ? p
        : {
            ...p,
            chosen: p.chosen.includes(name)
              ? p.chosen.filter((c) => c !== name)
              : [...p.chosen, name].sort(),
          },
    );

  const setState = useCallback(
    (id: string, state: UploadState) =>
      setItems((prev) => prev.map((it) => (it.id === id ? { ...it, state } : it))),
    [],
  );

  const sendInParts = useCallback(
    async (itemId: string, file: File, resume?: Remembered) => {
      const from = (await roleSuggestionSwitch()).enabled ? "documents" : undefined;
      const upload = new ChunkedUpload(file, { disciplines: chosen, ...(from ? { uploadedFrom: from } : {}) });
      running.current.set(itemId, upload);
      const state = await upload.run((s) => setState(itemId, s), resume);
      running.current.delete(itemId);
      setState(itemId, state);
      onUploaded();
    },
    [chosen, onUploaded, setState],
  );

  const cancel = useCallback(
    (itemId: string) => {
      // The run itself ends in "cancelled" and says whether the server confirmed it. Once the file is being
      // put together Cancel is not offered, and a late press changes nothing.
      const upload = running.current.get(itemId);
      if (upload) void upload.cancel();
    },
    [setState],
  );

  /** "Continue the upload where it stopped" (`fresh` false) or "Start again" (`fresh` true). */
  const continueWaiting = useCallback(
    (itemId: string, remembered: Remembered, fresh: boolean) => {
      const file = waiting.current.get(itemId);
      if (!file) return;
      waiting.current.delete(itemId);
      if (fresh) {
        // The parts held for the earlier try are removed; the file goes again from the start.
        forget(file);
        void uploadsApi.cancel(remembered.id);
      }
      void sendInParts(itemId, file, fresh ? undefined : remembered);
    },
    [sendInParts],
  );

  const start = useCallback(
    async (files: FileList | File[]) => {
      const list = Array.from(files);
      if (list.length === 0 || blocked) return;

      const queued: UploadItem[] = list.map((f, i) => ({
        id: `${Date.now()}-${i}-${f.name}`,
        name: f.name,
        size: f.size,
        state: { phase: "uploading", percent: 0 },
      }));
      setItems((prev) => [...queued, ...prev]);

      const from = (await roleSuggestionSwitch()).enabled ? "documents" : undefined;
      for (let i = 0; i < list.length; i += 1) {
        const item = queued[i];
        const progress = (percent: number) =>
          setItems((prev) =>
            prev.map((it) =>
              it.id === item.id ? { ...it, state: { phase: "uploading", percent } } : it,
            ),
          );
        if (list[i].size > LARGE_FILE_BYTES) {
          const prior = await unfinished(list[i]);
          if (prior) {
            // Chosen again after a reload or a dropped connection: the person decides.
            waiting.current.set(item.id, list[i]);
            setState(item.id, {
              phase: "resumable",
              remembered: prior.remembered,
              receivedBytes: prior.receivedBytes,
              totalBytes: list[i].size,
            });
            continue;
          }
          await sendInParts(item.id, list[i]);
          continue;
        }
        const state = from
          ? await uploadOne(list[i], chosen, progress, from)
          : await uploadOne(list[i], chosen, progress);
        setItems((prev) => prev.map((it) => (it.id === item.id ? { ...it, state } : it)));
        onUploaded();
      }
    },
    [onUploaded, blocked, chosen, sendInParts, setState],
  );

  return (
    <section aria-labelledby="upload-heading">
      <h2 id="upload-heading" className="sr-only">
        Upload documents
      </h2>

      {picker.s === "ready" && (
        <fieldset className="mb-3" data-testid="upload-disciplines">
          <legend className="text-xs text-slateish-300">Visible to</legend>
          {picker.choices.length === 0 ? (
            <p className="mt-1 text-xs text-warn-500">
              You are in no discipline, so an upload would be visible to nobody. Ask an
              administrator to add you to one.
            </p>
          ) : (
            <div className="mt-1 flex flex-wrap gap-3">
              {picker.choices.map((name) => (
                <label key={name} className="inline-flex items-center gap-1 text-xs text-slateish-300">
                  <input
                    type="checkbox"
                    checked={chosen.includes(name)}
                    onChange={() => toggle(name)}
                  />
                  {name}
                </label>
              ))}
            </div>
          )}
          {picker.choices.length > 0 && chosen.length === 0 && (
            <p className="mt-1 text-xs text-warn-500">
              Choose at least one discipline. A document no discipline can see is invisible
              in every search.
            </p>
          )}
        </fieldset>
      )}
      {picker.s === "error" && (
        // A status, not an alert, and no server text: the screen's own error
        // card already reports a backend failure, once.
        <p className="mb-3 text-xs text-warn-500" role="status">
          Could not load who an upload may be shared with, so uploading is paused.
        </p>
      )}

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (!blocked) void start(e.dataTransfer.files);
        }}
        className={[
          "rounded-lg border-2 border-dashed p-6 text-center motion-safe:transition-colors",
          dragging ? "border-signal-500 bg-signal-500/10" : "border-ink-600 bg-ink-850/50",
        ].join(" ")}
      >
        <p className="text-sm text-slateish-300">
          Drag PDF or Word (.docx) files here, or{" "}
          <LinkButton
            
            disabled={blocked}
            onClick={() => inputRef.current?.click()}
            
          >
            choose files
          </LinkButton>
        </p>
        <p className="mt-1 text-xs text-slateish-400">
          Files are stored on this machine. Multiple files are uploaded one after another.
        </p>
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,.docx"
          multiple
          aria-label="Choose PDF or Word files to upload"
          className="sr-only"
          onChange={(e) => {
            if (e.target.files) void start(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {items.length > 0 && (
        <ul className="mt-3 space-y-2">
          {items.map((item) => (
            <li
              key={item.id}
              className="rounded border border-ink-700 bg-ink-850 px-3 py-2 text-sm"
            >
              <div className="flex items-center justify-between gap-3">
                <span className="truncate text-slateish-300">{item.name}</span>
                <span className="shrink-0 text-xs">
                  {item.state.phase === "preparing" && (
                    <span className="text-slateish-400">getting it ready {item.state.percent}%</span>
                  )}
                  {item.state.phase === "uploading" && (
                    <span className="text-slateish-400" data-testid="upload-amount">
                      {item.state.totalBytes !== undefined && item.state.sentBytes !== undefined
                        ? `${mb(item.state.sentBytes)} of ${mb(item.state.totalBytes)} (${item.state.percent}%)`
                        : `${item.state.percent}%`}
                    </span>
                  )}
                  {item.state.phase === "resumable" && (
                    <span className="text-warn-500">stopped part way</span>
                  )}
                  {item.state.phase === "finishing" && (
                    <span className="text-slateish-400">putting it together</span>
                  )}
                  {item.state.phase === "cancelled" && (
                    <span className="text-slateish-400">cancelled</span>
                  )}
                  {item.state.phase === "done" && item.state.awaitingGrant && (
                    <span className="text-warn-500">waiting for an administrator to check it</span>
                  )}
                  {item.state.phase === "done" && !item.state.awaitingGrant && item.state.duplicateOf && (
                    <span className="text-warn-500">already uploaded</span>
                  )}
                  {item.state.phase === "done" && !item.state.awaitingGrant && !item.state.duplicateOf && (
                    <span className="text-signal-400">waiting to be read</span>
                  )}
                  {item.state.phase === "error" && (
                    <span className="text-danger-500">{item.state.code}</span>
                  )}
                </span>
              </div>

              {(item.state.phase === "uploading" || item.state.phase === "preparing") && (
                <div
                  className="mt-2 h-1 w-full overflow-hidden rounded bg-ink-700"
                  role="progressbar"
                  aria-label={item.state.phase === "preparing" ? `Getting ${item.name} ready` : `Uploading ${item.name}`}
                  aria-valuenow={item.state.percent}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className="h-full bg-signal-500 motion-safe:transition-all"
                    style={{ width: `${item.state.percent}%` }}
                  />
                </div>
              )}
              {item.state.phase === "uploading" && item.state.retrying && (
                <p className="mt-1 text-xs text-warn-500" role="status">
                  The connection dropped. Trying again.
                </p>
              )}
              {running.current.get(item.id)?.canCancel
                && (item.state.phase === "uploading" || item.state.phase === "preparing") && (
                <div className="mt-1">
                  <LinkButton size="xs" tone="danger" onClick={() => cancel(item.id)}>
                    Cancel
                  </LinkButton>
                </div>
              )}
              {item.state.phase === "resumable" && (
                <div className="mt-1 text-xs text-slateish-400" data-testid="upload-resume">
                  <p>
                    {mb(item.state.receivedBytes)} of {mb(item.state.totalBytes)} arrived before it stopped.
                  </p>
                  <div className="mt-1 flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => {
                        if (item.state.phase === "resumable") continueWaiting(item.id, item.state.remembered, false);
                      }}
                    >
                      Continue the upload where it stopped
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => {
                        if (item.state.phase === "resumable") continueWaiting(item.id, item.state.remembered, true);
                      }}
                    >
                      Start again
                    </Button>
                  </div>
                </div>
              )}
              {item.state.phase === "finishing" && (
                <p className="mt-1 text-xs text-slateish-400" role="status">
                  All of it arrived. The file is being put together and checked.
                </p>
              )}
              {item.state.phase === "cancelled" && (
                <p className="mt-1 text-xs text-slateish-400">{cancelledWords(item.state.cleared)}</p>
              )}
              {item.state.phase === "error" && (
                <p className="mt-1 text-xs text-slateish-400">{item.state.message}</p>
              )}
              {item.state.phase === "done" && item.state.awaitingGrant && (
                <p className="mt-1 text-xs text-slateish-400">
                  Uploaded securely. An administrator must grant access before it appears in Documents.
                </p>
              )}
              {item.state.phase === "done" && !item.state.awaitingGrant && item.state.duplicateOf && (
                <p className="mt-1 text-xs text-slateish-400">
                  Identical content already exists — no second copy was stored.
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
