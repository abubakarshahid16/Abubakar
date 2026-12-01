/**
 * WP008: accept, or stop, the split of a file that looks like several documents put together. Kept out of the shared
 * documents client (in the first load): only the Documents screen calls these, and it loads when opened.
 */
import { request } from "./core";

export const splitDocument = (id: string) =>
  request<unknown>(`/documents/${encodeURIComponent(id)}/split`, { method: "POST" });

/** The file stays one searchable document; the documents already split off stay in the library. */
export const withdrawSplit = (id: string) =>
  request<unknown>(`/documents/${encodeURIComponent(id)}/split/withdraw`, { method: "POST" });
