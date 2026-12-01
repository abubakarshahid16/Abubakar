/**
 * Upload one file: the one-request upload, or for a file over 16 MB the upload in parts (`chunkedUpload.ts`,
 * loaded only when such a file is chosen). Shared by the Documents uploader, the review page and the
 * missing-standards panel. Kept small and apart from `Uploader.tsx` because those pages load first.
 */
import { authorize, reportResponseStatus } from "../api/client";
import { errorOf } from "../api/errorOf";
import type { ChunkedState } from "./chunkedUpload";

/** Files larger than this go in parts; smaller ones keep the one-request upload. */
export const LARGE_FILE_BYTES = 16 * 1024 * 1024;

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


/** Upload one file. A file over 16 MB goes in parts (continued by itself if this same file stopped part way
 *  before), so every page that uploads through here - the review page and the missing-standards panel too -
 *  gets the resumable path; a smaller one is one request. */
export async function uploadOne(
  file: File,
  disciplines: string[],
  /** `preparing`: the file's check code is being worked out, before any of it is sent (a large file only). */
  onProgress: (percent: number, preparing?: boolean) => void,
  uploadedFrom?: string,
): Promise<UploadState> {
  if (file.size <= LARGE_FILE_BYTES) return uploadInOneRequest(file, disciplines, onProgress, uploadedFrom);
  // Loaded only when a large file is chosen, so the first screen does not carry it.
  const { ChunkedUpload, unfinished } = await import("./chunkedUpload");
  const prior = await unfinished(file, { disciplines, uploadedFrom });
  const upload = new ChunkedUpload(file, { disciplines, ...(uploadedFrom ? { uploadedFrom } : {}) });
  const end = await upload.run((s) => {
    if (s.phase === "uploading" || s.phase === "preparing") onProgress(s.percent, s.phase === "preparing");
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
