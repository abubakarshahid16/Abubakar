/** WP008: a combined file split into its documents, and a document split from one, in everyday words. */
import { describe, expect, it } from "vitest";

import type { DocumentRecord } from "../types/api";
import { mergedLine, mergedPageLabel, presentStatus } from "./documentStatus";

function doc(over: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    id: "doc_1", filename: "bundle.pdf", sha256: "abc", size_bytes: 1000, page_count: 40, pages_done: 0,
    chunk_count: 0, chunk_count_total: 0, disciplines: [], embedded_count: 0, status: "split_into_parts",
    needs_ocr_pages: 0, recognised_pages: 0, equation_pages: 0, error: null,
    uploaded_at: "2026-12-02T00:00:00Z", indexed_at: null, ...over,
  };
}

const split = { method: "outline" as const, parts_total: 12, parts_done: 12, parts_added: 10, parts_already_held: 2, finished: true };

describe("a combined file", () => {
  it("is never called ready or failed, and says how many documents it held", () => {
    expect(presentStatus(doc({ split }))).toEqual({ label: "split into 12 documents", tone: "neutral", answerable: false });
    expect(mergedLine(doc({ split }))).toBe("This file held 12 documents. 10 were added to the library; 2 were already there.");
  });

  it("shows its progress while it is being split", () => {
    const going = doc({ status: "queued", split: { ...split, parts_done: 3, finished: false } });
    expect(presentStatus(going).label).toBe("splitting into 12 documents (3 of 12 done)");
    expect(mergedLine(going)).toBe("This file holds 12 documents. 3 of 12 are split off so far.");
  });
});

describe("a combined file a person chose to split (it was read in whole first)", () => {
  it("is never shown as ready while it is being split, and says it still answers searches", () => {
    const going = doc({ status: "ready", chunk_count: 40, split: { ...split, parts_done: 3, finished: false } });
    expect(presentStatus(going)).toEqual({ label: "splitting into 12 documents (3 of 12 done)", tone: "progress", answerable: true });
    expect(mergedLine(going)).toBe(
      "This file holds 12 documents. 3 of 12 are split off so far. It still answers searches until they are ready.",
    );
  });
});

describe("a document split from a combined file", () => {
  const part = doc({
    status: "ready", filename: "letter.pdf",
    part_of: { parent_id: "doc_9", parent_filename: "bundle.pdf", first_page: 41, last_page: 45, method: "outline" },
  });

  it("says where it came from, and where each of its pages sits", () => {
    expect(mergedLine(part)).toBe("From the combined file bundle.pdf, its pages 41 to 45.");
    expect(mergedPageLabel(part, 3)).toBe("This is page 43 of the combined file bundle.pdf.");
  });

  it("says when some of its pages are missing", () => {
    const cut = doc({ part_of: { ...part.part_of!, incomplete_note: "1,586 of 3,486 pages present" } });
    expect(mergedLine(cut)).toBe("From the combined file bundle.pdf, its pages 41 to 45. Some pages are missing: 1,586 of 3,486 pages present.");
  });

  it("says nothing on an ordinary document", () => {
    expect(mergedLine(doc({ status: "ready" }))).toBeNull();
    expect(mergedPageLabel(doc({ status: "ready" }), 1)).toBeNull();
  });
});
