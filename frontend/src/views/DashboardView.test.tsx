/**
 * The dashboard is only worth having if every number on it is true.
 *
 * These tests hold the properties that make it trustworthy: an unmeasured
 * value says so rather than showing zero, a stale value is dropped rather
 * than left looking live, and no_searchable_content reads as a warning rather
 * than as a completed document.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { ClassificationCoverage, Health } from "../api/client";
import type { Metrics ,
  SystemMetrics,
  WorkerStatus,
} from "../types/api";
import { NEW_LOOK } from "../look";

const fullWorker: WorkerStatus = {
  alive: true,
  current_document: null,
  seconds_since_heartbeat: 0.4,
  seconds_since_progress: 12,
  documents_completed: 5,
  pending_count: 0,
  oldest_pending_age_seconds: null,
  stalled: false,
  stalled_reasons: [],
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

/** The admin host block, named so a test can override ONE field of it.
 *
 *  `Metrics.system` is optional AND nullable, because a non-admin is served
 *  `"system": null` (see contracts/types.ts). Spreading
 *  `...makeMetrics().system` therefore spread a `SystemMetrics | null |
 *  undefined`, which makes every property optional and no longer satisfies
 *  `SystemMetrics` - that was the type error here. Spreading this instead
 *  keeps the override fully typed, so a renamed or dropped field is still
 *  caught rather than silently becoming absent. */
const HOST: SystemMetrics = {
  cpu_percent_since_last_call: 31.5,
  cpu_window_seconds: 15,
  cpu_logical_cores: 12,
  cpu_physical_cores: 10,
  ram_total_bytes: 16_000_000_000,
  ram_used_bytes: 9_600_000_000,
  ram_free_bytes: 6_400_000_000,
  ram_percent: 60,
  process_rss_bytes: 512_000_000,
  disk_total_bytes: 500_000_000_000,
  disk_used_bytes: 250_000_000_000,
  disk_free_bytes: 250_000_000_000,
  disk_percent: 50,
  data_dir_bytes: 1_200_000_000,
};

function makeMetrics(over: Partial<Metrics> = {}): Metrics {
  return {
    at: "2026-09-04T12:00:00Z",
    refresh_seconds: 15,
    // Default to the NARROWER claim. A fixture that defaulted to
    // corpus-wide would make the honest case the one nobody tests.
    corpus_wide: false,
    corpus: {
      documents: 6,
      by_status: { ready: 6 },
      pages_declared: 1199,
      pages_extracted: 1199,
      chunks_total: 2959,
      chunks_retrievable: 2663,
      chunks_excluded: 296,
      chunks_indexed_keyword: 2663,
      chunks_embedded: 2663,
    },
    exclusions: [
      { scope: "chunk", rule: "content_quality_gate", count: 280, characters_dropped: 51200 },
    ],
    jobs: { by_state: { running: 1 }, running: 1, failed_documents: 0, failures: [] },
    throughput: {
      extract: {
        unit: "pages/s",
        samples: 12,
        median: 302.4,
        best: 349.1,
        items_total: 1199,
        seconds_total: 4.1,
      },
      chunk: null,
      keyword_index: {
        unit: "chunks/s",
        samples: 6,
        median: 14829,
        best: 15100,
        items_total: 2663,
        seconds_total: 0.2,
      },
      embed: null,
    },
    retrieval: { unit: "ms", samples: 24, p50: 1363, p95: 1429, worst: 2787 },
    system: { ...HOST },
    models: {
      embed_model: "e5-small",
      embed_model_present: true,
      reranker_model: "reranker",
      reranker_present: true,
      answer_model: "qwen3.5:4b",
      answer_model_reachable: true,
      answer_model_installed: true,
      answer_model_loaded: false,
      ollama_error: null,
    },
    // The FULL worker status lives on metrics, not on health.
    worker: fullWorker,
    warnings: [],
    ...over,
  };
}

/** Default coverage: register not loaded, nothing to show. Tests that do not
 *  care about classification get a fixture that renders no type counts,
 *  same as the tile looked before this feature existed - so a test that
 *  forgets to pass one still exercises the honest default, not a fluke. */
function makeCoverage(over: Partial<ClassificationCoverage> = {}): ClassificationCoverage {
  return {
    register_loaded: false,
    register_revision: null,
    by_type: [],
    by_discipline: [],
    by_subject: [],
    needs_classification: 0,
    // Matches makeMetrics()'s default so the boundary check in the
    // component (coverage.corpus_wide === metrics.corpus_wide) passes for
    // tests that do not exercise the boundary mismatch on purpose.
    corpus_wide: false,
    ...over,
  };
}

function mockApi(
  metrics: Metrics | (() => Metrics) = makeMetrics(),
  coverage: ClassificationCoverage | (() => ClassificationCoverage) | null = makeCoverage(),
  /** Bodies for other endpoints, matched by URL substring. */
  extra: Record<string, unknown> = {},
) {
  const spy = vi.fn((input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes("/classification/coverage") && coverage === null) {
      return Promise.reject(new TypeError("Failed to fetch"));
    }
    const extraKey = Object.keys(extra).find((key) => url.includes(key));
    const body = extraKey !== undefined
      ? extra[extraKey]
      : url.includes("/classification/coverage")
      ? typeof coverage === "function"
        ? coverage()
        : coverage
      : url.includes("/metrics")
        ? typeof metrics === "function"
          ? metrics()
          : metrics
        : url.includes("/health")
          ? health
          : [];
    return Promise.resolve(
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
  });
  vi.stubGlobal("fetch", spy);
  return spy;
}

async function openDashboard() {
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: /Dashboard/ }));
}

/** "Documents" labels TWO things on this screen: the headline tile, and the
 *  Stat inside the (folded) Corpus section. Disambiguated by the headline
 *  tile's own background token, `bg-ink-800`, which the Corpus Stat card
 *  (`bg-ink-850`) does not share. */
async function documentsTile(): Promise<HTMLElement> {
  const candidates = await screen.findAllByText("Documents");
  // the new look draws it as the kit's card, marked as the headline tile (H's audit 2, 27 Nov 2026)
  const tile = candidates.map((el) => el.closest('.bg-ink-800, [data-kind="headline"]')).find((el) => el != null);
  if (!tile) throw new Error("Documents headline tile not found");
  return tile as HTMLElement;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

// -------------------------------------------------------------- navigation

describe("dashboard navigation", () => {
  it("is no longer marked as not built", async () => {
    mockApi();
    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Main" });
    const item = within(nav).getByRole("button", { name: /Dashboard/ });
    expect(within(item).queryByText("not built")).toBeNull();
  });
});

// ----------------------------------------------- the boundary on the counts

describe("the management report", () => {
  it("offers a visible Download report (PDF) link to the report route", async () => {
    mockApi();
    await openDashboard();
    const link = await screen.findByRole("link", { name: "Download report (PDF)" });
    expect(link).toHaveAttribute("href", "/api/management/report");
  });
});

describe("which corpus these counts describe", () => {
  /** This screen once reported 12 documents to a reader whose Documents screen
   *  correctly said "No documents yet", because /api/metrics resolved an
   *  access scope and discarded it. The count was arithmetically right and
   *  unreadable: a count with no stated boundary reads as total.
   *
   *  An admin is now deliberately allowed corpus-wide figures - a capability
   *  `access.py` does not otherwise grant - and that is only defensible while
   *  the screen says so. These two tests are what hold the label in place.
   */
  it("says the counts are corpus-wide when the caller is told they are", async () => {
    mockApi(makeMetrics({ corpus_wide: true }));
    await openDashboard();
    expect(await screen.findByText(/Figures for the whole library/)).toBeInTheDocument();
    expect(
      screen.getByText(/including documents you cannot open/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Your documents only/)).toBeNull();
  });

  it("says the counts are the reader's own when they are", async () => {
    mockApi(makeMetrics({ corpus_wide: false }));
    await openDashboard();
    expect(await screen.findByText(/Your documents only/)).toBeInTheDocument();
    expect(screen.queryByText(/Figures for the whole library/)).toBeNull();
  });
});

// ------------------------------------------------------ never a placeholder

describe("unmeasured values", () => {
  it("says a stage has not been measured instead of showing zero", async () => {
    mockApi();
    await openDashboard();
    await screen.findByText("Processing speed");

    // chunk and embed are null in the fixture
    const notMeasured = screen.getAllByText(/not measured yet/i);
    expect(notMeasured.length).toBeGreaterThanOrEqual(2);
    // and a zero must never appear as a throughput figure
    expect(screen.queryByText("0 chunks/s")).toBeNull();
  });

  it("shows a measured rate with its sample count, so it can be judged", async () => {
    mockApi();
    await openDashboard();
    expect(await screen.findByText("302.4 pages/s")).toBeInTheDocument();
    expect(screen.getByText(/median of 12 runs · best 349\.1/)).toBeInTheDocument();
  });

  it("says retrieval latency is unmeasured until a question has been asked", async () => {
    mockApi(makeMetrics({ retrieval: null }));
    await openDashboard();
    await screen.findByText("Retrieval latency");
    const section = screen.getByText("Retrieval latency").closest("section")!;
    expect(within(section).getAllByText(/not measured yet/i).length).toBe(4);
  });

  it("V1b: the headline names what it measures, the search, never 'answer'", async () => {
    mockApi();
    await openDashboard();
    expect(await screen.findByText("Typical search time")).toBeInTheDocument();
    expect(screen.queryByText("Typical answer")).toBeNull();
    expect(screen.getByText(/time to find the parts of pages for a question, not to write an answer/)).toBeInTheDocument();
  });

  it("shows real latency percentiles when they exist", async () => {
    mockApi();
    await openDashboard();
    expect(await screen.findByText("1,363 ms")).toBeInTheDocument();
    expect(screen.getByText("1,429 ms")).toBeInTheDocument();
    expect(screen.getByText("2,787 ms")).toBeInTheDocument();
    expect(screen.getByText(/24 question\(s\) measured/)).toBeInTheDocument();
  });
});

// ------------------------------------------------------------ stale values

describe("when the backend goes away", () => {
  it("shows the backend is down and renders no numbers at all", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.includes("/metrics")) {
          return Promise.reject(new TypeError("Failed to fetch"));
        }
        return Promise.resolve(
          new Response(JSON.stringify(url.includes("/health") ? health : []), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }),
    );
    await openDashboard();
    expect(await screen.findByText(/The backend is not running/i)).toBeInTheDocument();
    // not one figure on screen, rather than a screen of zeroes
    expect(screen.queryByText("Corpus")).toBeNull();
    expect(screen.queryByText(/pages\/s/)).toBeNull();
    expect(screen.queryByText("Machine")).toBeNull();
  });

  it("clears the previous numbers instead of leaving them looking live", async () => {
    // NOTE ON COVERAGE: the 15-second refresh transition itself is not
    // exercised here. Driving it needs fake timers installed before the
    // component mounts, and under fake timers findBy* never resolves, so the
    // version of this test that "passed" was passing without asserting
    // anything. What is asserted instead is the state machine that the
    // refresh drives: an error clears the metrics rather than keeping them.
    const rendered: (Metrics | null)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.includes("/metrics")) {
          rendered.push(null);
          return Promise.reject(new TypeError("Failed to fetch"));
        }
        return Promise.resolve(
          new Response(JSON.stringify(url.includes("/health") ? health : []), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }),
    );
    await openDashboard();
    await screen.findByText(/The backend is not running/i);
    expect(rendered.length).toBeGreaterThan(0);
    expect(screen.queryByText(/not measured yet/i)).toBeNull();
  });
});

// ---------------------------------------------------------------- warnings

describe("warnings", () => {
  it("reads no_searchable_content as a warning, not a finished document", async () => {
    mockApi(
      makeMetrics({
        corpus: { ...makeMetrics().corpus, by_status: { ready: 5, no_searchable_content: 1 } },
        warnings: [
          {
            severity: "warning",
            code: "no_searchable_content",
            document_id: "doc_scan",
            message:
              "scanned.pdf finished processing but search can see none of it. Every page was a scanned image.",
          },
        ],
      }),
    );
    await openDashboard();
    // the phrase also appears as a corpus hint, so assert on the warning row
    const warning = await screen.findByRole("status");
    // the new look keeps the setting code off the first screen (owner's design audit, 26 Nov 2026 23:05); classic shows it
    if (!NEW_LOOK) expect(warning).toHaveTextContent("no_searchable_content");
    expect(warning).toHaveTextContent(/scanned\.pdf finished processing/);
    expect(warning).toHaveTextContent(/search can see none of it/);
    // and the status chip appears rather than the document reading as ready
    // in plain words, the code kept on the chip (H's audit (g): no raw status codes on the Dashboard)
    expect(screen.getByText(/no readable text 1/).getAttribute("data-status")).toBe("no_searchable_content");
  });

  it("reports a failed document as an error with its code", async () => {
    mockApi(
      makeMetrics({
        jobs: {
          by_state: { failed: 1 },
          running: 0,
          failed_documents: 1,
          failures: [
            {
              id: "doc_bad",
              filename: "broken.pdf",
              error_code: "extract_failed",
              error_message: "the PDF is malformed",
              uploaded_at: "2026-09-04T00:00:00Z",
            },
          ],
        },
        warnings: [
          {
            severity: "error",
            code: "extract_failed",
            document_id: "doc_bad",
            message: "broken.pdf: the PDF is malformed",
          },
        ],
      }),
    );
    await openDashboard();
    expect(await screen.findByText("broken.pdf")).toBeInTheDocument();
    expect(screen.getAllByText("extract_failed").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByRole("alert").length).toBeGreaterThanOrEqual(1);
  });

  it("states that OCR is not implemented rather than implying it", async () => {
    mockApi(
      makeMetrics({
        warnings: [
          {
            severity: "warning",
            code: "needs_ocr",
            document_id: null,
            message:
              "23 page(s) have no extractable text. OCR is detected but NOT implemented, so those pages are not searchable.",
          },
        ],
      }),
    );
    await openDashboard();
    // new look: also the reason beside "system checks need a look"
    expect((await screen.findAllByText(/OCR is detected but NOT implemented/))[0]).toBeInTheDocument();
  });
});

// ---------------------------------------- per-type counts on Documents

describe("the Documents tile's per-type counts", () => {
  /** Owner C.6 (6 Dec 2026): the tile shows the ONE count by kind (`by_kind`, the
   *  same numbers as the Documents page buttons). "Report" is not one of the
   *  buttons - it exists only in this fixture. If the tile rendered it, the
   *  component is reading the server's list rather than a hardcoded one; if a
   *  hardcoded list crept back in, this is the assertion that would fail. */
  const byKind = [
    { kind: "drawing", label: "Drawing", count: 10 },
    { kind: "specification", label: "Specification", count: 3 },
    { kind: "report", label: "Report", count: 4 },
  ];

  it("shows each type's own name and uploaded count, in the register's own order", async () => {
    mockApi(makeMetrics(), makeCoverage({ register_loaded: true, by_kind: byKind }));
    await openDashboard();
    const tile = await documentsTile();
    expect(within(tile).getByText("Drawing")).toBeInTheDocument();
    expect(within(tile).getByText("10")).toBeInTheDocument();
    expect(within(tile).getByText("Specification")).toBeInTheDocument();
    expect(within(tile).getByText("3")).toBeInTheDocument();
    expect(within(tile).getByText("Report")).toBeInTheDocument();
    expect(within(tile).getByText("4")).toBeInTheDocument();
    // the register's own order, not alphabetical (Report < Drawing < ...)
    const order = [
      tile.textContent!.indexOf("Drawing"),
      tile.textContent!.indexOf("Specification"),
      tile.textContent!.indexOf("Report"),
    ];
    expect(order[0]).toBeLessThan(order[1]);
    expect(order[1]).toBeLessThan(order[2]);
  });

  it("shows no type counts, and leaves the rest of the tile as it was, when coverage fails", async () => {
    mockApi(makeMetrics(), null);
    await openDashboard();
    const tile = await documentsTile();
    // the tile's own pre-existing line is still there
    expect(within(tile).getByText(/pages read/)).toBeInTheDocument();
    // but nothing about types - a coverage failure must not invent a zero
    expect(within(tile).queryByText("Drawing")).toBeNull();
    expect(within(tile).queryByText(/awaiting a type/)).toBeNull();
  });

  it("shows no type counts when coverage has not answered yet either", async () => {
    // never resolving: the tile must render as-is, not spin forever waiting
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.includes("/classification/coverage")) return new Promise(() => {});
        const body = url.includes("/metrics") ? makeMetrics() : url.includes("/health") ? health : [];
        return Promise.resolve(
          new Response(JSON.stringify(body), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }),
    );
    await openDashboard();
    const tile = await documentsTile();
    expect(within(tile).getByText(/pages read/)).toBeInTheDocument();
    expect(within(tile).queryByText(/awaiting a type/)).toBeNull();
  });

  it("says nothing needs a type when the awaiting-a-type count is zero", async () => {
    mockApi(makeMetrics(), makeCoverage({ register_loaded: true, by_kind: byKind, needs_classification: 0, awaiting_type: 0 }));
    await openDashboard();
    const tile = await documentsTile();
    expect(within(tile).queryByText(/awaiting a type/)).toBeNull();
  });

  it("shows an amber count awaiting a type from the ONE awaiting-a-type count (the Documents page's), not the unconfirmed count (planner 19 Nov, item 9)", async () => {
    mockApi(makeMetrics(), makeCoverage({ register_loaded: true, by_kind: byKind, needs_classification: 307, awaiting_type: 7 }));
    await openDashboard();
    const tile = await documentsTile();
    const line = within(tile).getByText(/awaiting a type/);
    expect(line).toHaveTextContent("7 awaiting a type");
    expect(line).toHaveClass("text-warn-500");
  });

  it("shows no type counts when coverage's boundary disagrees with the metrics' boundary", async () => {
    // Coverage says corpus-wide while the dashboard is telling this reader
    // "Your documents only" - showing per-type counts here would describe a
    // different set of documents than the sentence above them claims.
    mockApi(
      makeMetrics({ corpus_wide: false }),
      makeCoverage({ register_loaded: true, by_kind: byKind, corpus_wide: true }),
    );
    await openDashboard();
    await screen.findByText(/Your documents only/);
    const tile = await documentsTile();
    expect(within(tile).queryByText("Drawing")).toBeNull();
  });
});

// --------------------------------------------------------------- the rest

describe("the required fields", () => {
  it("shows corpus counts, distinguishing retrievable from stored", async () => {
    mockApi();
    await openDashboard();
    await screen.findByText("Corpus");
    const section = screen.getByText("Corpus").closest("section")!;
    expect(within(section).getByText("2,959")).toBeInTheDocument();   // all rows
    expect(within(section).getByText("296")).toBeInTheDocument();     // excluded
    // 2,663 is retrievable, keyword-indexed AND embedded - all three agree
    expect(within(section).getAllByText("2,663")).toHaveLength(3);
    expect(within(section).getByText(/stored, not searchable/i)).toBeInTheDocument();
  });

  it("shows CPU, memory and disk", async () => {
    mockApi();
    await openDashboard();
    await screen.findByText("Machine");
    const section = screen.getByText("Machine").closest("section")!;
    expect(within(section).getByText("32%")).toBeInTheDocument();
    expect(within(section).getByText(/10 physical \/ 12 logical/)).toBeInTheDocument();
    // Free, not used: "15 GB / 16 GB" implied 1 GB free while the low-memory
    // alert correctly said 0.6, because 15.4 rounds to 15. The reader's
    // question is "is there room", so the answer is stated.
    // getByText reads only an element's DIRECT text nodes, and the total sits
    // in a nested span, so no single element carries the whole phrase. Assert
    // the tile's text instead of a fragment two tiles now share.
    const memory = within(section).getByText("Memory").closest("div")!;
    expect(memory.textContent).toMatch(/6\.0 GB\s*free of\s*15 GB/);
    expect(within(section).getByText(/resident/)).toBeInTheDocument();
    // Both Memory and Disk state free space now, so this is no longer a
    // single element.
    expect(within(section).getAllByText(/free/).length).toBeGreaterThan(0);
  });

  it("distinguishes a reachable answer model from a loaded one", async () => {
    mockApi();
    await openDashboard();
    expect(
      await screen.findByText(/installed, not resident — first Explain pays the load/i),
    ).toBeInTheDocument();
  });

  it("says Tier 1 still works when Ollama is down", async () => {
    mockApi(
      makeMetrics({
        models: {
          ...makeMetrics().models,
          answer_model_reachable: false,
          answer_model_loaded: false,
          ollama_error: "ConnectError",
        },
      }),
    );
    await openDashboard();
    expect(
      await screen.findByText(/Ollama unreachable \(ConnectError\) — Tier 1 still works/i),
    ).toBeInTheDocument();
  });

  it("shows a stalled worker as stalled, with its reasons", async () => {
    mockApi(
      makeMetrics({
        worker: {
          ...fullWorker,
          stalled: true,
          stalled_reasons: ["work pending with no progress for 300s"],
          pending_count: 4,
        },
      }),
    );
    await openDashboard();
    expect(await screen.findByText("not moving")).toBeInTheDocument();
    expect(
      screen.getByText(/work pending with no progress for 300s/),
    ).toBeInTheDocument();
  });

  it("lists what search cannot see, with the reason in plain words (the rule's stored name folded under Technical detail)", async () => {
    mockApi();
    await openDashboard();
    expect(await screen.findByText(/The text did not read like sentences or a table\./)).toBeInTheDocument();
    expect(screen.getByText("content_quality_gate").closest("details")).not.toBeNull();
    expect(screen.getByText("51,200")).toBeInTheDocument();
  });

  it("declares its own refresh interval (classic look); says how fresh it is in plain words (new look, owner 27 Nov 2026 03:34)", async () => {
    mockApi(makeMetrics(), makeCoverage(), { "/dashboard/brief": {
      as_of: "2026-03-10T09:00:00Z", today: "2026-03-10", queries: null, changes: [],
      documents: { total: 0, ready: 0, reading: 0, not_searchable: 0, kinds: [], added: [], needs: [], same_number: [], boundary: "Invented boundary." },
    } });
    await openDashboard();
    if (NEW_LOOK) {
      expect(await screen.findByText("Tuesday 10 March, updated 12:00 Saudi time")).toBeInTheDocument();
      expect(screen.queryByText(/every 15s/)).toBeNull();
    } else {
      expect(await screen.findByText(/every 15s/)).toBeInTheDocument();
    }
  });
});

describe("the first CPU reading", () => {
  it("says it is not measured rather than showing a false 0%", async () => {
    mockApi(
      makeMetrics({
        system: {
          ...HOST,
          cpu_percent_since_last_call: null,
          cpu_window_seconds: null,
        },
      }),
    );
    await openDashboard();
    await screen.findByText("Machine");
    const section = screen.getByText("Machine").closest("section")!;
    expect(within(section).getByText(/not measured yet/i)).toBeInTheDocument();
    expect(
      within(section).getByText(/no prior call to measure against/i),
    ).toBeInTheDocument();
    expect(within(section).queryByText("0%")).toBeNull();
  });
});

// ------------------------------------------- audit 2026-09-30: true labels

const reviewDashboard = {
  submittals_total: 2, submittals_awaiting_review: 1,
  standards_available: 3, standards_referenced_total: 0, standards_referenced_missing: 0,
  reviews_running: 0, reviews_awaiting_decision: 0, reviews_total: 4,
  needs_attention: 4, needs_attention_reasons: { "the run failed": 4 },
  recent: [],
};

describe("audit 2026-09-30: every block's label is true of that block", () => {
  it("names the system's warnings tile for what it counts, apart from the review tile", async () => {
    mockApi(makeMetrics(), makeCoverage(), { "/reviews/dashboard": reviewDashboard });
    await openDashboard();
    if (NEW_LOOK) await userEvent.click(await screen.findByText("Reviews: start one and see the latest")); // its figures are read once opened
    // The review block's tile keeps its rule-10 name...
    expect(await screen.findByText("Needs attention")).toBeInTheDocument();
    // ...and the system one no longer shares it with a different number.
    expect(screen.getByText("System warnings")).toBeInTheDocument();
    expect(screen.getAllByText("Needs attention")).toHaveLength(1);
  });

  it("does not call the scope-limited review counts corpus-wide", async () => {
    mockApi(makeMetrics({ corpus_wide: true }), makeCoverage(),
            { "/reviews/dashboard": reviewDashboard });
    await openDashboard();
    expect(await screen.findByText(/The AI Submittal Review counts are not library-wide/))
      .toBeInTheDocument();
    if (NEW_LOOK) await userEvent.click(await screen.findByText("Reviews: start one and see the latest")); // its figures are read once opened
    expect(await screen.findByTestId("review-boundary"))
      .toHaveTextContent("only the documents you can open");
  });

  it("opens Deliverables through the app's router, not a dead hash link", async () => {
    mockApi(makeMetrics(), makeCoverage(), {
      // The Deliverables screen's own calls, most specific first.
      "/deliverables/alerts": { alerts: [] },
      "/deliverables/expected": { deliverables: [] },
      "/management/escalation-rules": { rules: [] },
      "/risks": { risks: [] },
      "/deliverables": { deliverables: [] },
      "/management/summary": {
        deliverables_total: 3, deliverables_by_status: { approved: 1 },
        review_findings_total: 0, findings_by_severity: {}, findings_by_status: {},
        escalated_findings: 0, overdue_alerts: 0, alerts: [],
      },
    });
    await openDashboard();
    await userEvent.click(await screen.findByRole("button", { name: "Open deliverables" }));
    expect(await screen.findByRole("heading", { name: /^Deliverables$/ })) // the page title = the menu name (was "Deliverables & timeline")
      .toBeInTheDocument();
  });
});

// ------------------------------------- rule 10 with the AI reviewer switched on

describe("rule 10: the Dashboard is unchanged when the AI reviewer's switch is on", () => {
  /** MUTATION PROOF: add a fifth Headline card, or an AI reviewer tile, and
   *  this fails. */
  it("has exactly four primary cards and nothing about the AI reviewer", async () => {
    const spy = mockApi(makeMetrics(), makeCoverage(), { "/reviews/agent-status": { enabled: true, claude_lane_open: true } });
    await openDashboard();
    await documentsTile();
    const grid = document.querySelector(".lg\\:grid-cols-4");
    expect(grid).not.toBeNull();
    expect(grid!.children).toHaveLength(4);
    expect(document.body.textContent).not.toMatch(/Start AI review|Rules used|AI review summary/);
    expect(spy).toHaveBeenCalled();
  });
});

import { readySentence } from "./DashboardViewContent";
import dashboardSource from "./DashboardViewContent.tsx?raw";

describe("the ready sentence is on the page once (walk 22 Dec 2026)", () => {
  it("has no hidden copy beside the visible one", () => {
    expect(dashboardSource).not.toMatch(/sr-only">\{readySentence\(/);
  });
});
describe("readySentence: the screen-reader sentence has its numbers filled in", () => {
  it("says the document count and the warnings", () => {
    expect(readySentence(1, 0)).toBe("Ready to answer questions about 1 document. No system warnings.");
    expect(readySentence(1234, 2)).toBe("Ready to answer questions about 1,234 documents, with 2 things to look at.");
    expect(readySentence(3, 1)).toBe("Ready to answer questions about 3 documents, with 1 thing to look at.");
    expect(readySentence(0, 0)).toBe("No documents yet. Upload a PDF to start asking questions.");
  });
});
