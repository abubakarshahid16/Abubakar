/**
 * A large upload sent in parts (owner order of 2 Dec 2026): start, send a part, see what arrived, finish,
 * cancel. The plain calls go through `request` like every other call; a part goes through
 * XMLHttpRequest, because only it reports how much of a part has been sent, which is what moves the bar.
 */
import type { UploadCancelled, UploadPartStored, UploadProgress } from "../types/api";
import { BASE, authorize, reportResponseStatus, request } from "./core";

export interface StartUpload {
  name: string;
  size: number;
  sha256: string;
  disciplines?: string[];
  uploaded_from?: string;
}

const path = (id: string) => `/uploads/${encodeURIComponent(id)}`;

export const uploadsApi = {
  start: (body: StartUpload) =>
    request<UploadProgress>("/uploads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  progress: (id: string) => request<UploadProgress>(path(id), { method: "GET", cache: "no-store" }),
  complete: (id: string) => request<UploadProgress>(`${path(id)}/complete`, { method: "POST" }),
  cancel: (id: string) => request<UploadCancelled>(path(id), { method: "DELETE" }),
};

/** What sending one part came to. `network` is a dropped connection (worth another try). */
export type PartOutcome =
  | { ok: true; stored: UploadPartStored }
  | { ok: false; network: boolean; status: number; code: string; message: string };

/** Send one part. `onSent` gets the bytes of this part sent so far; `abort` is set so Cancel can stop it. */
export function sendPart(
  id: string,
  n: number,
  part: Blob,
  sha256: string,
  onSent: (bytes: number) => void,
  onAbortReady?: (abort: () => void) => void,
): Promise<PartOutcome> {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `${BASE}${path(id)}/chunks/${n}`);
    authorize((name, value) => xhr.setRequestHeader(name, value));
    xhr.setRequestHeader("x-chunk-sha256", sha256);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => onSent(e.loaded);
    xhr.onerror = () => resolve({ ok: false, network: true, status: 0, code: "internal", message: "" });
    xhr.onabort = () => resolve({ ok: false, network: false, status: 0, code: "cancelled", message: "" });
    xhr.onload = () => {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(xhr.responseText) as Record<string, unknown>;
      } catch {
        /* an answer that is not readable is treated as a failed send below */
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve({ ok: true, stored: body as unknown as UploadPartStored });
        return;
      }
      reportResponseStatus(xhr.status);
      const detail = errorOf(body);
      resolve({
        ok: false,
        network: xhr.status >= 500 || xhr.status === 0,
        status: xhr.status,
        code: detail.code ?? "internal",
        message: detail.message ?? "",
      });
    };
    onAbortReady?.(() => xhr.abort());
    xhr.send(part);
  });
}

/** The `{code, message}` of a refusal, whether the server put it under `detail` or at the top. */
export function errorOf(body: Record<string, unknown>): { code?: string; message?: string } {
  const detail = body.detail;
  if (detail && typeof detail === "object") return detail as { code?: string; message?: string };
  return body as { code?: string; message?: string };
}
