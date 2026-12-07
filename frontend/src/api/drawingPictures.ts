/**
 * Drawing pages read as pictures by the connected Claude app (8 Dec 2026): how many of a document's drawing pages are read, and the
 * button that starts reading them. Kept out of the shared documents client: only the Details drawer of one document calls these.
 */
import { request } from "./core";

export interface DrawingPicturesStatus {
  document_id: string;
  /** False: the pages could not be counted (a Word file, or a file that does not open). */
  counted: boolean;
  drawing_pages_found: number | null;
  read: number;
  not_read: number;
  not_read_reasons: { reason: string; pages: number }[];
  pid_pages: number;
  pid_read: number;
  running: boolean;
  app_connected: boolean;
  can_start: boolean;
  words: string;
}

export interface DrawingPicturesStart {
  document_id: string;
  queued: boolean;
  words: string;
}

export const drawingPicturesStatus = (id: string) =>
  request<DrawingPicturesStatus>(`/library/drawing-pictures/${encodeURIComponent(id)}/status`);

export const startDrawingPictures = (id: string) =>
  request<DrawingPicturesStart>(`/library/drawing-pictures/${encodeURIComponent(id)}/start`, { method: "POST" });
