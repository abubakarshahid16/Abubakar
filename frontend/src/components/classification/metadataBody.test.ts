/**
 * "Save metadata" and "Confirm source document" send the WHOLE record (a PUT): a field left out is cleared. The form has no field for
 * the revision link, so the body must carry the recorded `superseded_by` unchanged, or every save would silently clear the link
 * (review A of #2094). Invented values only.
 */
import { describe, expect, it } from "vitest";

import type { DocumentClassification } from "../../types/api";
import { confirmBody, editsOf } from "./metadataBody";

const record = {
  document_id: "doc-a",
  doc_type: null,
  discipline: null,
  doc_class: null,
  subjects: [],
  document_role: "CONTRACTOR_SUBMITTAL",
  document_number: "999999X-1234-DW-0001-0001-001",
  revision: "01",
  superseded_by: "doc-b",
} as unknown as DocumentClassification;

describe("confirmBody", () => {
  it("carries the recorded revision link unchanged", () => {
    expect(confirmBody(record).superseded_by).toBe("doc-b");
    const edits = editsOf(record);
    edits.text.title = "An engineer's new title";
    expect(confirmBody(record, edits).superseded_by).toBe("doc-b");
  });

  it("sends null, never a guess, when no link is recorded", () => {
    expect(confirmBody({ ...record, superseded_by: null } as DocumentClassification).superseded_by).toBeNull();
    expect(confirmBody(null).superseded_by).toBeNull();
  });
});
