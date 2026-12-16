import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { Health } from "../api/client";
import type { Connection } from "../components/Shell";
import { DocumentsView } from "./DocumentsView";
import { NEW_LOOK } from "../look";
import type {
  ChunkRecord,
  ClassificationCoverage,
  ClassificationVocabulary,
  DocumentClassification,
  DocumentRecord,
  ExclusionsResponse,
} from "../types/api";

const fullWorker = {
  alive: true,
  current_document: null,
  seconds_since_heartbeat: 0.4,
  seconds_since_progress: 12,
  documents_completed: 5,
  pending_count: 0,
  oldest_pending_age_seconds: null,
  stalled: false,
  stalled_reasons: [] as string[],
  last_error: null,
};

const health: Health = {
  ok: true,
  embed_model_present: true,
  answer_model_configured: true,
  ingestion: {
    // /api/health is unauthenticated and carries only
    // these three. The full worker status is on /api/metrics.
    alive: true,
    stalled: false,
    busy: false,
  },
};

function makeDoc(over: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    id: "doc_book1",
    filename: "book1-professionalpractices.pdf",
    sha256: "b02fb622b193",
    size_bytes: 11482200,
    page_count: 546,
    pages_done: 546,
    chunk_count: 1096,
    chunk_count_total: 1110,
    disciplines: [],
    embedded_count: 1096,
    status: "ready",
    needs_ocr_pages: 12,
    recognised_pages: 0,
    equation_pages: 0,
    error: null,
    uploaded_at: "2026-09-04T00:00:00Z",
    indexed_at: "2026-09-04T00:10:00Z",
    ...over,
  };
}

const chunk: ChunkRecord = {
  id: "b02fb622b193:p00024:c00030:01e60cd0",
  ordinal: 30,
  page_start: 24,
  page_end: 24,
  section: "1.1 The Pace of Change",
  kind: "prose",
  token_count: 297,
  content_hash: "01e60cd0fac74a6d",
  retrievable: true,
  quality_flags: null,
  text: "experimental cars drive themselves. Computer programs beat human experts at chess.",
};

const excludedChunk: ChunkRecord = {
  ...chunk,
  id: "b02fb622b193:p00570:c01402:7f29a168",
  ordinal: 1402,
  page_start: 570,
  page_end: 570,
  section: null,
  retrievable: false,
  quality_flags: "no_clause(longest=1<6)",
  text: "eabeb2terfcb 1t a 2 1t ea1s",
};

const exclusions: ExclusionsResponse = {
  total: 423,
  summary: [
    { scope: "chunk", rule: "content_quality_gate", count: 400, characters_dropped: 72882 },
    { scope: "page", rule: "page_classified_toc", count: 8, characters_dropped: 7866 },
  ],
  limit: 25,
  offset: 0,
  excluded: [
    {
      scope: "chunk",
      page_start: 570,
      page_end: 570,
      chunk_id: "c1",
      rule: "content_quality_gate",
      reason: "no_clause(longest=1<6)",
      text_length: 480,
      text_sample: "eabeb2terfcb 1t a 2 1t ea1s 1s(1s b)",
    },
  ],
};

// -------------------------------------------------------- classification

/** The vocabulary every test gets unless it overrides one. One type is
 *  enough for the pre-existing tests, which never look at grouping. */
const defaultVocabulary: ClassificationVocabulary = {
  register_revision: "r1",
  types: ["Document"],
  disciplines: ["Civil"],
  subjects: [],
  needs_classification: 0,
  awaiting_type: 0,
  not_in_register: 0,
};

const defaultCoverage: ClassificationCoverage = {
  register_loaded: true,
  register_revision: "r1",
  by_type: [{ type: "Document", in_register: 1, uploaded: 1, unconfirmed: 0 }],
  by_discipline: [],
  by_subject: [],
  needs_classification: 0,
  corpus_wide: false,
};

/** What `/documents/{id}/classification` answers when a test does not care:
 *  a confirmed "Document", so the default corpus renders one plain chip
 *  rather than every test having to think about classification at all. */
function defaultClassification(id: string): DocumentClassification {
  return {
    document_id: id,
    doc_type: "Document",
    discipline: null,
    doc_class: null,
    register_id: null,
    suggested_by: "register",
    confirmed_by: "admin@example.com",
    confirmed_at: "2026-09-01T00:00:00Z",
    confirmed: true,
    subjects: [],
  };
}

function jsonResponse(body: unknown, status = 200) {
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function mockApi(docs: DocumentRecord[], over: Record<string, unknown> = {}) {
  const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = init?.method ?? "GET";

    if (url.includes("/auth/me")) {
      return jsonResponse({ required: false, user: null });
    }
    if (url.includes("/health")) return jsonResponse(over.health ?? health);
    // The worker DETAIL now comes from the scoped metrics route, not from
    // health - so a test about the worker has to mock metrics.
    if (url.includes("/metrics")) return jsonResponse(over.metrics ?? { worker: fullWorker });
    if (url.includes("/excluded")) return jsonResponse(over.excluded ?? exclusions);
    if (url.includes("/chunks")) {
      const wantExcluded = url.includes("retrievable=false");
      return jsonResponse({
        total_matching: 1,
        limit: 25,
        offset: 0,
        chunks: [wantExcluded ? excludedChunk : chunk],
      });
    }
    if (url.includes("/pages")) {
      return jsonResponse({
        total: 1,
        limit: 100,
        offset: 0,
        pages: [
          {
            page_no: 1,
            char_count: 1200,
            needs_ocr: false,
            equation_heavy: false,
            batch_no: 0,
            preview: "…",
          },
        ],
      });
    }

    if (method === "DELETE" && url.includes("confirm=true") && over.deleteRefusal) {
      return jsonResponse({ detail: { code: "orphaning_refused", message: over.deleteRefusal } }, 409);
    }
    if (url.includes("/classification/vocabulary")) {
      return jsonResponse(over.vocabulary ?? defaultVocabulary);
    }
    if (url.includes("/classification/coverage")) {
      return jsonResponse(over.coverage ?? defaultCoverage);
    }
    const perDocMatch = url.match(/\/documents\/([^/]+)\/classification/);
    if (perDocMatch) {
      const id = decodeURIComponent(perDocMatch[1]);
      const byId = over.classificationById as Record<string, DocumentClassification> | undefined;
      if (method === "PUT") {
        // over.confirmStatus, when set, forces the write to fail with that
        // status - used to test the "you may not do this" 404 path.
        const forcedStatus = over.confirmStatus as number | undefined;
        if (forcedStatus && forcedStatus !== 200) {
          return jsonResponse(
            { detail: { code: "not_found", message: "Not found." } },
            forcedStatus,
          );
        }
        const posted = init?.body ? JSON.parse(init.body as string) : {};
        const base = byId?.[id] ?? defaultClassification(id);
        return jsonResponse({
          ...base,
          doc_type: posted.doc_type ?? base.doc_type,
          confirmed: true,
          confirmed_by: "tester@example.com",
          confirmed_at: "2026-09-07T00:00:00Z",
        } satisfies DocumentClassification);
      }
      return jsonResponse(byId?.[id] ?? defaultClassification(id));
    }

    // The list carries each document's classification (one request per page
    // load), exactly as the server now answers it.
    const classifications = over.classificationById as Record<string, DocumentClassification> | undefined;
    if (!Array.isArray(docs)) return jsonResponse(docs);
    return jsonResponse(docs.map((d) => ({
      ...d, classification: d.classification ?? classifications?.[d.id] ?? defaultClassification(d.id),
    })));
  });
  return spy;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("#W7 one request for the documents page", () => {
  it("loads the list once and never asks for a classification per document", async () => {
    const spy = mockApi([
      makeDoc({ id: "d1", filename: "a.pdf" }),
      makeDoc({ id: "d2", filename: "b.pdf" }),
      makeDoc({ id: "d3", filename: "c.pdf" }),
    ]);
    renderDocuments();
    await screen.findByText("a.pdf");

    const urls = spy.mock.calls.map(([input]) =>
      typeof input === "string" ? input : input.toString());
    expect(urls.filter((u) => /\/documents\/[^/?]+\/classification/.test(u))).toEqual([]);
    expect(urls.filter((u) => /\/documents(\?|$)/.test(u)).length).toBeGreaterThan(0);
    // The chip still renders, from the classification the list carried.
    expect(screen.getAllByText("Document").length).toBeGreaterThan(0);
  });
});

describe("the filters, one place (C's walk, 27 Nov 2026: three filter groups stood above the list)", () => {
  it("new look: the role and metadata filters sit behind one 'Filters' button, with the kit's bordered selects", async () => {
    mockApi([makeDoc({ id: "d1", filename: "a.pdf" })]);
    renderDocuments();
    await screen.findByText("a.pdf");
    if (!NEW_LOOK) {
      expect(screen.getByRole("region", { name: "Document filters" })).toBeInTheDocument();
      return;
    }
    expect(screen.queryByRole("region", { name: "Document filters" })).toBeNull();
    const button = screen.getByRole("button", { name: "Filters" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    const filters = screen.getByRole("region", { name: "Document filters" });
    expect(within(filters).getByRole("combobox", { name: "Discipline" }).className).toBe("kit-select");
    fireEvent.click(within(filters).getAllByRole("button")[0]);
    expect(screen.getByRole("button", { name: "Filters (1 active)" })).toBeInTheDocument();
  });
});

describe("B2 documents list", () => {
  it("shows the live ingestion progress line and does not say ready mid-embed", async () => {
    mockApi([
      makeDoc({
        filename: "big-spec.pdf",
        page_count: 1204,
        chunk_count: 2831,
        chunk_count_total: 2900,
        disciplines: [],
        embedded_count: 340,
        status: "partially_searchable",
        indexed_at: null,
      }),
    ]);
    renderDocuments();

    const line = await screen.findByText(/1,204 pages/);
    if (NEW_LOOK) {
      // everyday words (H's audit 17): the same facts, not "passages" or "embedded"; 340 of 2,831 is 12%
      expect(line).toHaveTextContent("searchable by words; search by meaning 12% ready");
      expect(line.textContent).not.toMatch(/passages|embedded/);
    } else {
      expect(line).toHaveTextContent("2,831 passages");
      expect(line).toHaveTextContent("keyword search ready");
      expect(line).toHaveTextContent("340/2,831 embedded");
    }

    expect(screen.getByText("partially searchable")).toBeInTheDocument();
    expect(screen.queryByText(/^ready$/)).not.toBeInTheDocument();
  });

  it("renders no_searchable_content as a warning with its reason", async () => {
    mockApi([
      makeDoc({
        filename: "scanned-spec.pdf",
        page_count: 3,
        needs_ocr_pages: 3,
        chunk_count: 0,
        chunk_count_total: 0,
        disciplines: [],
        embedded_count: 0,
        status: "no_searchable_content",
        error: {
          code: "no_searchable_content",
          message: "all 3 pages are scanned images with no extractable text; OCR is not implemented",
        },
      }),
    ]);
    renderDocuments();

    expect(await screen.findByText("no searchable content")).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText(/Nothing on this document is searchable/i)).toBeInTheDocument();
    expect(within(alert).getByText(/scanned images/i)).toBeInTheDocument();
  });

  it("warns prominently when the retrievable ratio is under 60%", async () => {
    mockApi([makeDoc({ chunk_count: 400, chunk_count_total: 1000, embedded_count: 400 })]);
    renderDocuments();

    expect(await screen.findByText(/Only 40% of this document is searchable/i)).toBeInTheDocument();
    // the new look says what was left out in everyday words, not the gate's terms (H's audit 17/20)
    expect(screen.getByText(NEW_LOOK ? /600 of 1,000 parts of pages could not be read well enough to search/i : /quality gate may be over-rejecting/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /see what was excluded/i })).toBeInTheDocument();
  });

  it("does not warn when the ratio is healthy", async () => {
    mockApi([makeDoc()]);
    renderDocuments();
    await screen.findByText(/book1-professionalpractices/);
    expect(screen.queryByText(/of this document is searchable/i)).not.toBeInTheDocument();
  });

  it("warns only about scanned pages recognition has NOT yet read", async () => {
    mockApi([makeDoc({ needs_ocr_pages: 12, recognised_pages: 0, equation_pages: 11 })]);
    renderDocuments();
    // new look: a "ready" document's status already says it, so it is said ONCE there, not again as a chip (C's walk, 27 Nov 2026)
    expect(await screen.findByText(NEW_LOOK ? "finished, 12 pages waiting to be read as pictures" : "12 awaiting OCR")).toBeInTheDocument();
    if (NEW_LOOK) expect(screen.queryByText("12 waiting to be read")).toBeNull();
    // the equations fact sits in the facts line in the new look, not as one more chip
    expect(screen.getByText(NEW_LOOK ? /11 pages mostly equations/ : /^11 equation-heavy$/)).toBeInTheDocument(); // everyday words in the new look
  });

  it("states the OCR fraction as a fact once pages have been read", async () => {
    // A document being partly OCR'd is a capability working, not a problem, so
    // this belongs with the per-document facts and NOT in an amber pill. The
    // fraction matters: a bare "12" invites reading a 546-page document as an
    // OCR'd one.
    mockApi([
      makeDoc({ page_count: 546, needs_ocr_pages: 12, recognised_pages: 12 }),
    ]);
    renderDocuments();
    expect(
      await screen.findByText((NEW_LOOK ? /12 of 546 pages were scanned and read as pictures/ : /12 of 546 pages\s+read from a scan/)),
    ).toBeInTheDocument();
    // Nothing is outstanding, so the warning must be GONE - asserting the
    // absence, because a stale amber badge is a false alarm.
    expect(screen.queryByText(NEW_LOOK ? /waiting to be read$/ : /awaiting OCR/)).toBeNull();
  });

  it("keeps the waiting chip when the status does not say it (a document still being read)", async () => {
    mockApi([makeDoc({ status: "partially_searchable", needs_ocr_pages: 4, recognised_pages: 1 })]);
    renderDocuments();
    expect(await screen.findByText(NEW_LOOK ? "3 waiting to be read" : "3 awaiting OCR")).toBeInTheDocument();
  });

  it("shows both when recognition is only part-way through", async () => {
    mockApi([
      makeDoc({ page_count: 546, needs_ocr_pages: 12, recognised_pages: 5 }),
    ]);
    renderDocuments();
    expect(await screen.findByText(NEW_LOOK ? "finished, 7 pages waiting to be read as pictures" : "7 awaiting OCR")).toBeInTheDocument();
    expect(screen.getByText((NEW_LOOK ? /5 of 546 pages were scanned and read as pictures/ : /5 of 546 pages\s+read from a scan/))).toBeInTheDocument();
  });

  it("requires a second click to delete", async () => {
    mockApi([makeDoc()]);
    renderDocuments();

    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(screen.getByRole("button", { name: /confirm delete/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(screen.queryByRole("button", { name: /confirm delete/i })).not.toBeInTheDocument();
  });

  it("shows the server's sentence when a delete is refused, not a bare 'failed'", async () => {
    const words = "This rule book cannot be deleted: 2 approved rule(s) rest on it. An administrator must retire those rules first; nothing was removed.";
    mockApi([makeDoc()], { deleteRefusal: words });
    renderDocuments();
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: /confirm delete/i }));
    expect(await screen.findByText(`Delete refused: ${words}`)).toBeInTheDocument();
  });

  it("shows an empty state rather than a blank screen", async () => {
    mockApi([]);
    renderDocuments();
    expect(await screen.findByText(/No documents yet/i)).toBeInTheDocument();
  });
});

describe("worker panel", () => {
  it("shows a stalled worker with its reasons", async () => {
    const stalledHealth: Health = {
      ...health,
      ingestion: { ...health.ingestion, stalled: true },
    };
    mockApi([makeDoc()], {
      health: stalledHealth,
      metrics: {
        worker: {
          ...fullWorker,
          stalled: true,
          pending_count: 6,
          oldest_pending_age_seconds: 900,
          stalled_reasons: ["6_pending_but_no_progress_for_240s"],
        },
      },
    });
    renderDocuments({ health: stalledHealth });

    // The reason code is now a sentence, and the alarm names the situation
    // rather than shouting an internal flag.
    expect(await screen.findByText("not moving")).toBeInTheDocument();
    expect(
      screen.getByText(/6 documents are waiting, and nothing has moved/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/6_pending_but_no_progress_for_240s/)).toBeNull();
  });

  it("shows the backlog even when not stalled", async () => {
    mockApi([makeDoc()], {
      metrics: {
        worker: { ...fullWorker, pending_count: 3, oldest_pending_age_seconds: 42 },
      },
    });
    renderDocuments();
    await screen.findByText(/Background reader/);
    expect(screen.getByText("3")).toBeInTheDocument();
  });
});

describe("B3 chunk inspector", () => {
  it("opens, shows full chunk detail, and can filter to excluded chunks", async () => {
    mockApi([makeDoc()]);
    renderDocuments();

    fireEvent.click(await screen.findByRole("button", { name: NEW_LOOK ? "What was read" : /page parts/i })); // the card's More menu in the new look (owner, 27 Nov 2026)
    const dialog = await screen.findByRole("dialog");

    expect(within(dialog).getByText("1.1 The Pace of Change")).toBeInTheDocument();
    expect(within(dialog).queryByText(/tokens/)).toBeNull(); // a word count of the AI's, not a reader's (H, 27 Nov 2026)
    expect(within(dialog).getByText(/page 24/)).toBeInTheDocument();
    expect(within(dialog).getByText(/experimental cars drive themselves/)).toBeInTheDocument();
    expect(within(dialog).getByText(chunk.id)).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Excluded" }));
    await waitFor(() =>
      expect(within(dialog).getByText(/no_clause\(longest=1<6\)/)).toBeInTheDocument(),
    );
    expect(
      within(dialog).getByText(/^not found$/i),
    ).toBeInTheDocument();
  });
});

describe("B4 excluded viewer", () => {
  it("groups by rule so a bulk exclusion is visible at a glance", async () => {
    mockApi([makeDoc()]);
    renderDocuments();

    fireEvent.click(await screen.findByRole("button", { name: NEW_LOOK ? "Left out" : "Excluded" }));
    const dialog = await screen.findByRole("dialog");

    // grouped by rule, each group led by its plain sentence; the rule's stored name is only in the folded technical detail
    expect(within(dialog).getByText("The text did not read like sentences or a table.")).toBeInTheDocument();
    expect(within(dialog).getByText("400 pieces of text")).toBeInTheDocument();
    expect(within(dialog).getByText(/A contents page/)).toBeInTheDocument();
    expect(within(dialog).getAllByText(/content_quality_gate/).every((el) => el.closest("details"))).toBe(true);
    expect(within(dialog).getByText(/eabeb2terfcb/)).toBeInTheDocument();
  });

  it("is reachable in one click from the low-ratio warning", async () => {
    mockApi([makeDoc({ chunk_count: 400, chunk_count_total: 1000 })]);
    renderDocuments();

    fireEvent.click(await screen.findByRole("button", { name: /see what was excluded/i }));
    expect(await screen.findByRole("dialog")).toHaveAccessibleName(/Left out of search/i);
  });
});

describe("B5 page image viewer", () => {
  it("shows the rendered page and offers zoom", async () => {
    const fetchSpy = mockApi([makeDoc()]);
    renderDocuments();

    fireEvent.click(await screen.findByRole("button", { name: NEW_LOOK ? "Pages as read" : "Pages" }));
    const dialog = await screen.findByRole("dialog");

    const img = within(dialog).getByRole("img", { name: /Page 1 of/i });
    // Authenticated images are fetched with the session headers and rendered
    // through an object URL; a raw API URL in <img src> would omit auth.
    expect(img.getAttribute("src")).toMatch(/^blob:/);
    expect(
      fetchSpy.mock.calls.some(([input]) =>
        input.toString().includes("/api/documents/doc_book1/pages/1/image"),
      ),
    ).toBe(true);
    expect(within(dialog).getByRole("group", { name: /zoom/i })).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "200%" }));
    expect(within(dialog).getByRole("button", { name: "200%" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("closes on Escape", async () => {
    mockApi([makeDoc()]);
    renderDocuments();
    fireEvent.click(await screen.findByRole("button", { name: NEW_LOOK ? "Pages as read" : "Pages" }));
    await screen.findByRole("dialog");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

// ------------------------------------------------- excluded pages (FIX 1b)

describe("excluded pages are impossible to miss", () => {
  it("states excluded pages in words, with a way to see which, rather than a quiet count", async () => {
    // Routine exclusions - contents pages, front matter - are stated plainly
    // and QUIETLY. They used to be wrapped in the same amber block as a
    // dropped clause, on twelve of thirteen cards, so the one card that
    // actually mattered looked like all the others. Visible, not alarming;
    // the alarm is reserved for the test below.
    mockApi([
      makeDoc({
        pages_excluded: 3,
        pages_excluded_characters: 9585,
        pages_excluded_with_clause_headings: 0,
      }),
    ]);
    renderDocuments();
    expect(await screen.findByText(/3 pages left out of search/i)).toBeInTheDocument();
    expect(screen.getByText(/No numbered clause was among them/i)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /See which pages, and why/i }),
    ).toBeInTheDocument();
    // And it is NOT an alert: that role is reserved for a dropped clause.
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("escalates to an ALERT when a dropped page carried clause headings", async () => {
    mockApi([
      makeDoc({
        pages_excluded: 1,
        pages_excluded_characters: 3195,
        pages_excluded_with_clause_headings: 1,
      }),
    ]);
    renderDocuments();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/contains? numbered clause headings/i);
    expect(alert).toHaveTextContent(/Real content has almost certainly been dropped/i);
    // and it is not softened into the ordinary warning wording
    expect(screen.queryByText(/excluded on purpose/i)).toBeNull();
  });

  it("says nothing when no page was excluded", async () => {
    mockApi([makeDoc({ pages_excluded: 0, pages_excluded_with_clause_headings: 0 })]);
    renderDocuments();
    await screen.findByText("book1-professionalpractices.pdf");
    expect(screen.queryByText(/excluded from search/i)).toBeNull();
  });
});

// --------------------------------------------------- malformed API responses

describe("a malformed response is an error card, never a white screen", () => {
  it("does not crash when /documents returns a non-array", async () => {
    // DocumentsView did setLoad({documents: result.data}) with no shape check,
    // then .length, .map, and handed the same value to WorkerPanel, which
    // calls .find. IngestionView already guarded against exactly this and the
    // other three call sites did not, which is why the guard now lives once at
    // the client boundary instead of four times in the views.
    mockApi({ error: "not a list" } as never);
    render(<App />);
    expect(
      await screen.findByText(/could not read|That did not work/i),
    ).toBeInTheDocument();
  });
});

// -------------------------------------------------- classification grouping
//
// App.tsx passes `isAdmin` through to DocumentsView; the admin-only assertions
// render DocumentsView directly so they can explicitly select that capability.

const onlineConnection: Connection = { state: "online", health, at: Date.now() };

/** `connection.health` is a PROP, not something DocumentsView fetches for
 *  itself - WorkerPanel reads `connection.health.ingestion` straight off it.
 *  A test that only overrides `over.health` in `mockApi` and calls
 *  `renderDocuments()` with no argument changes nothing WorkerPanel can see;
 *  the override has to reach here too. */
function renderDocuments(opts: boolean | { isAdmin?: boolean; health?: Health } = {}) {
  const { isAdmin = false, health: healthOverride } = typeof opts === "boolean" ? { isAdmin: opts } : opts;
  render(
    <DocumentsView
      connection={
        healthOverride
          ? { state: "online", health: healthOverride, at: Date.now() }
          : onlineConnection
      }
      onRetryConnection={() => {}}
      isAdmin={isAdmin}
      polling={false}
    />,
  );
}

const threeTypeVocabulary: ClassificationVocabulary = {
  register_revision: "r1",
  types: ["Document", "Drawing", "Licensor BEP"],
  disciplines: ["Civil"],
  subjects: [],
  needs_classification: 1,
  awaiting_type: 1,
  not_in_register: 0,
};

function threeTypeCoverage(over: Partial<Record<string, number>> = {}): ClassificationCoverage {
  return {
    register_loaded: true,
    register_revision: "r1",
    by_type: [
      { type: "Document", in_register: 10, uploaded: over.Document ?? 1, unconfirmed: 0 },
      { type: "Drawing", in_register: 5, uploaded: over.Drawing ?? 1, unconfirmed: 1 },
      { type: "Licensor BEP", in_register: 2, uploaded: over["Licensor BEP"] ?? 0, unconfirmed: 0 },
    ],
    by_discipline: [],
    by_subject: [],
    needs_classification: over.needs_classification ?? 1,
    corpus_wide: false,
  };
}

function classificationFor(over: Partial<DocumentClassification>): DocumentClassification {
  return { ...defaultClassification(over.document_id ?? "doc"), ...over };
}

describe("documents grouped by classification type", () => {
  it("groups documents under a heading per register type", async () => {
    mockApi(
      [
        makeDoc({ id: "d1", filename: "spec-one.pdf" }),
        makeDoc({ id: "d2", filename: "drawing-one.pdf" }),
      ],
      {
        vocabulary: threeTypeVocabulary,
        coverage: threeTypeCoverage({ needs_classification: 0 }),
        classificationById: {
          d1: classificationFor({ document_id: "d1", doc_type: "Document" }),
          d2: classificationFor({ document_id: "d2", doc_type: "Drawing" }),
        },
      },
    );
    renderDocuments();

    // NOT /^Document\s/ - the sr-only "Document list" section heading
    // matches that too ("Document" + a space), and screen.findByRole
    // returns whichever heading it hits first. The group heading's
    // aria-label is "Document, N document(s)" - a comma, not a space.
    // The heading itself renders as soon as the vocabulary answers; its
    // count comes from the per-document classification fetch, which answers
    // separately and later. findByRole only waits for the heading to exist,
    // so the count needs its own wait rather than a synchronous getByText
    // right after - otherwise this reads the "0" it renders with initially.
    const documentHeading = await screen.findByRole("heading", { name: /^Document,/ });
    expect(await within(documentHeading).findByText("1")).toBeInTheDocument();
    const drawingHeading = await screen.findByRole("heading", { name: /^Drawing,/ });
    expect(await within(drawingHeading).findByText("1")).toBeInTheDocument();

    expect(screen.getByText("spec-one.pdf")).toBeInTheDocument();
    expect(screen.getByText("drawing-one.pdf")).toBeInTheDocument();
  });

  it("renders a type the register lists but this caller has none of as an honest empty line", async () => {
    mockApi([makeDoc({ id: "d1", filename: "spec-one.pdf" })], {
      vocabulary: threeTypeVocabulary,
      coverage: threeTypeCoverage({ needs_classification: 0 }),
      classificationById: { d1: classificationFor({ document_id: "d1", doc_type: "Document" }) },
    });
    renderDocuments();

    await screen.findByText("spec-one.pdf");
    // A group that vanished for having no documents would be indistinguishable
    // from a group nobody built - this line is the proof the empty group was
    // still generated.
    expect(
      screen.getByText(/None of the documents you can open is a Licensor BEP\./i),
    ).toBeInTheDocument();
  });

  it("puts a document with no classification yet in its own awaiting group, never as a guessed type", async () => {
    mockApi([makeDoc({ id: "d1", filename: "unclassified.pdf" })], {
      vocabulary: threeTypeVocabulary,
      coverage: threeTypeCoverage(),
      classificationById: {
        d1: classificationFor({ document_id: "d1", doc_type: null, confirmed: false, suggested_by: "none" }),
      },
    });
    renderDocuments();

    const heading = await screen.findByRole("heading", { name: /Awaiting a type/i });
    expect(within(heading).getByText("1")).toBeInTheDocument();
    expect(screen.getByText("unclassified.pdf")).toBeInTheDocument();
    // Never a guessed type, never "Unknown", never a blank chip. "Awaiting a
    // type" is not unique on the page - the group heading and its filter
    // chip say it too - so this checks the card's OWN chip, by testid.
    expect(screen.queryByText(/^unknown$/i)).toBeNull();
    expect(await screen.findByTestId("type-chip")).toHaveTextContent(/Awaiting a type/i);
  });

  it("a document with a role but no register type is 'Not in the register', counted apart from 'Awaiting a type' (#1087)", async () => {
    mockApi(
      [
        makeDoc({ id: "d1", filename: "company-standard.pdf" }),
        makeDoc({ id: "d2", filename: "no-role-yet.pdf" }),
      ],
      {
        vocabulary: { ...threeTypeVocabulary, awaiting_type: 3, not_in_register: 7 },
        coverage: threeTypeCoverage(),
        classificationById: {
          d1: classificationFor({ document_id: "d1", doc_type: null, confirmed: false, suggested_by: "none", document_role: "COMPANY_STANDARD" }),
          d2: classificationFor({ document_id: "d2", doc_type: null, confirmed: false, suggested_by: "none", document_role: null }),
        },
      },
    );
    renderDocuments();

    await screen.findByText("company-standard.pdf");
    // Two groups, each with its own count; the boundary says "of the N listed here".
    const notIn = screen.getByRole("heading", { name: /Not in the register/i });
    expect(notIn).toHaveTextContent("1 of 2 listed");
    const awaiting = screen.getByRole("heading", { name: /Awaiting a type/i });
    expect(within(awaiting).getByText("1")).toBeInTheDocument();
    // The cards' own chips: the role-bearing one is not promised a type; the unknown one still waits.
    const chips = screen.getAllByTestId("type-chip").map((c) => c.textContent);
    expect(chips).toContain("Not in the register");
    expect(chips).toContain("Awaiting a type");
    // The filter chips carry the SERVER's split (documents in the caller's scope), not a count made here.
    expect(screen.getByRole("checkbox", { name: /Not in the register/ })).toHaveTextContent("7");
    expect(screen.getByRole("checkbox", { name: /Awaiting a type/ })).toHaveTextContent("3");
    fireEvent.click(screen.getByRole("checkbox", { name: /Not in the register/ }));
    expect(screen.getByText("company-standard.pdf")).toBeInTheDocument();
    expect(screen.queryByText("no-role-yet.pdf")).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: /^All/ }));
    expect(screen.getByText("Not in the register", { selector: "[data-testid=type-chip]" })).toHaveAttribute(
      "title",
      expect.stringMatching(/not waiting for one/i),
    );
  });

  it("renders an unconfirmed guess in amber, distinct from a confirmed type", async () => {
    mockApi(
      [
        makeDoc({ id: "d1", filename: "guessed.pdf" }),
        makeDoc({ id: "d2", filename: "confirmed.pdf" }),
      ],
      {
        vocabulary: threeTypeVocabulary,
        coverage: threeTypeCoverage(),
        classificationById: {
          d1: classificationFor({
            document_id: "d1",
            doc_type: "Drawing",
            confirmed: false,
            suggested_by: "pattern",
          }),
          d2: classificationFor({ document_id: "d2", doc_type: "Document", confirmed: true }),
        },
      },
    );
    renderDocuments();

    await screen.findByText("guessed.pdf");
    const guessChip = screen.getByText("Drawing? \u00b7 guessed from the filename and content");
    expect(guessChip).toBeInTheDocument();
    expect(guessChip.className).toMatch(/warn-500/);

    // The confirmed document's chip carries NEITHER the amber classes nor a
    // question mark - the two things that mark a guess.
    const plainChip = screen.getByText("Document", { selector: "[data-testid=type-chip]" });
    expect(plainChip.className).not.toMatch(/warn-500/);
    expect(plainChip.textContent).not.toMatch(/\?/);
  });

  it("shows no confirm control for a non-admin, only a note that an administrator must act", async () => {
    mockApi([makeDoc({ id: "d1", filename: "guessed.pdf" })], {
      vocabulary: threeTypeVocabulary,
      coverage: threeTypeCoverage(),
      classificationById: {
        d1: classificationFor({
          document_id: "d1",
          doc_type: "Drawing",
          confirmed: false,
          suggested_by: "pattern",
        }),
      },
    });
    renderDocuments(false);

    await screen.findByText("guessed.pdf");
    expect(
      screen.getByText(/Waiting for an administrator to confirm it/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Confirm$/ })).toBeNull();
  });

  it("lets an admin confirm a guessed type, updating the card in place", async () => {
    mockApi([makeDoc({ id: "d1", filename: "guessed.pdf" })], {
      vocabulary: threeTypeVocabulary,
      coverage: threeTypeCoverage(),
      classificationById: {
        d1: classificationFor({
          document_id: "d1",
          doc_type: "Drawing",
          confirmed: false,
          suggested_by: "pattern",
        }),
      },
    });
    renderDocuments(true);

    await screen.findByText("guessed.pdf");
    expect(screen.getByRole("button", { name: /^Confirm$/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Confirm$/ }));

    // The strip disappears and the chip goes plain once confirmed is true.
    await waitFor(() =>
      expect(screen.queryByText(/guessed from the filename and content/i)).not.toBeInTheDocument(),
    );
    expect(screen.getByText("Drawing", { selector: "[data-testid=type-chip]" })).toBeInTheDocument();
  });

  it("treats a 404 on confirm as a permission refusal, never as the document being gone", async () => {
    mockApi([makeDoc({ id: "d1", filename: "guessed.pdf" })], {
      vocabulary: threeTypeVocabulary,
      coverage: threeTypeCoverage(),
      classificationById: {
        d1: classificationFor({
          document_id: "d1",
          doc_type: "Drawing",
          confirmed: false,
          suggested_by: "pattern",
        }),
      },
      confirmStatus: 404,
    });
    renderDocuments(true);

    await screen.findByText("guessed.pdf");
    fireEvent.click(screen.getByRole("button", { name: /^Confirm$/ }));

    expect(
      await screen.findByText(/Your role cannot confirm/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/does not exist|not found|gone/i)).toBeNull();
  });

  it("narrows the list to the ticked type and clears back to everything", async () => {
    mockApi(
      [
        makeDoc({ id: "d1", filename: "spec-one.pdf" }),
        makeDoc({ id: "d2", filename: "drawing-one.pdf" }),
      ],
      {
        vocabulary: threeTypeVocabulary,
        coverage: threeTypeCoverage({ needs_classification: 0 }),
        classificationById: {
          d1: classificationFor({ document_id: "d1", doc_type: "Document" }),
          d2: classificationFor({ document_id: "d2", doc_type: "Drawing" }),
        },
      },
    );
    renderDocuments();

    await screen.findByText("spec-one.pdf");
    expect(screen.getByText("drawing-one.pdf")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /^Drawing/ }));
    expect(screen.queryByText("spec-one.pdf")).toBeNull();
    expect(screen.getByText("drawing-one.pdf")).toBeInTheDocument();

    // Nothing ticked = no filter = show everything again.
    fireEvent.click(screen.getByRole("checkbox", { name: /^All$/ }));
    expect(screen.getByText("spec-one.pdf")).toBeInTheDocument();
    expect(screen.getByText("drawing-one.pdf")).toBeInTheDocument();
  });

  it("shows the coverage endpoint's own counts on the filter chips, not a locally counted total", async () => {
    // ONE document of type Drawing is loaded, but coverage claims 37 - a
    // number that could only have come from the server. If this component
    // ever starts counting the documents it fetched instead of trusting
    // coverage, this assertion is the one that catches it.
    mockApi([makeDoc({ id: "d1", filename: "drawing-one.pdf" })], {
      vocabulary: threeTypeVocabulary,
      coverage: threeTypeCoverage({ Drawing: 37, needs_classification: 0 }),
      classificationById: {
        d1: classificationFor({ document_id: "d1", doc_type: "Drawing" }),
      },
    });
    renderDocuments();

    const drawingChip = await screen.findByRole("checkbox", { name: /^Drawing/ });
    expect(within(drawingChip).getByText("37")).toBeInTheDocument();
    expect(within(drawingChip).queryByText("1")).toBeNull();
  });
});
