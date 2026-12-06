/**
 * The review page's paper picker (owner correction C.10, 6 Dec 2026): `GET /api/reviews/paper-picker` answers every paper the caller
 * may read, in six groups, with each group's count. No cap; the server applies the caller's access.
 */
import { request, type Result } from "./core";

const isObject = (b: unknown): b is Record<string, unknown> => typeof b === "object" && b !== null;

export interface PickerItem {
  id: string;
  name: string;
  /** The automatic file name, which a person's rename never changes. */
  file_name?: string | null;
  number: string | null;
  title: string | null;
  role: string | null;
}

export interface PickerGroup {
  name: string;
  count: number;
  items: PickerItem[];
}

export interface PaperPickerList {
  groups: PickerGroup[];
  total: number;
  /** Whose documents the total counts, in the server's words. */
  boundary: string;
}

export const paperPicker = {
  load: (): Promise<Result<PaperPickerList>> =>
    request<PaperPickerList>("/reviews/paper-picker", undefined, (b) => isObject(b) && Array.isArray(b.groups) && typeof b.total === "number"),
};
