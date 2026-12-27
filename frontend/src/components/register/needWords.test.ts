import { expect, it } from "vitest";

import type { RegisterPage, RegisterRow } from "../../api/register";
import { firstSort, missingWords, standing } from "./needWords";


it("a contract part says when a higher revision, or the same one, is held too", () => {
  const row = { document_id: "x", part: "Schedule B", state: null, needs: [], duplicate_of: [], older_than: null, also_held: [] } as unknown as RegisterRow;
  expect(standing(row)).toBeNull();
  expect(standing({ ...row, older_than: { document_id: "y", revision: "07" } })).toEqual({ word: "Older revision", why: "Revision 07 of Schedule B is in the library too" });
  expect(standing({ ...row, also_held: ["y"] })).toEqual({ word: "Same part", why: "1 other file is also Schedule B, in the same revision" });
  expect(standing({ ...row, state: "current", older_than: { document_id: "y", revision: "07" } })?.word).toBe("Current"); // a person's word first
});

it("the contract opens in its own order, every other type newest first", () => {
  expect(firstSort(null, "contract")).toEqual({ sort: "title", direction: "asc" });
  expect(firstSort(null, "standard").sort).toBe("uploaded_at");
});

it("a search that no paper fits whole names the missing word", () => {
  const page = (missing_words: RegisterPage["missing_words"], total = 3) => ({ total, missing_words } as RegisterPage);
  expect(missingWords(page([{ word: "fire", papers: 3 }]))).toBe('No paper has all of these words. In all of these, "fire" is missing.');
  expect(missingWords(page([{ word: "fire", papers: 2 }, { word: "pid", papers: 1 }]))).toBe('No paper has all of these words. Missing: "fire" in 2, "pid" in 1.');
  expect(missingWords(page(undefined))).toBe("No paper has all of these words. These have all but one.");
});
