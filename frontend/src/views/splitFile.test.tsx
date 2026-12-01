/** WP008 review B: a combined file split into its documents is FINISHED everywhere a person looks, never "in progress",
 *  never re-read, and the Dashboard says it in everyday words. */
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Health } from "../api/client";
import { DocumentCard } from "../components/DocumentCard";
import type { CorpusMetrics, DocumentRecord, Metrics } from "../types/api";
import { DashboardTechnicalDetails } from "./DashboardTechnicalDetails";
import { IngestionView } from "./IngestionView";

const split = { method: "outline" as const, parts_total: 12, parts_done: 12, parts_added: 12, parts_already_held: 0, finished: true };

function makeDoc(over: Partial<DocumentRecord> = {}): DocumentRecord {
  return {
    id: "doc_split", filename: "bundle.pdf", sha256: "a".repeat(64), size_bytes: 1024, page_count: 40, pages_done: 0,
    chunk_count: 0, chunk_count_total: 0, disciplines: [], embedded_count: 0, status: "split_into_parts",
    needs_ocr_pages: 0, recognised_pages: 0, equation_pages: 0, error: null, uploaded_at: "2026-12-02T00:00:00Z",
    indexed_at: null, split, ...over,
  };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("the Documents card of a split file", () => {
  const actions = {
    onExtract: vi.fn(), onChunk: vi.fn(), onEmbed: vi.fn(), onDelete: vi.fn(), onInspect: vi.fn(), onExcluded: vi.fn(),
    onPreview: vi.fn(), onDetails: vi.fn(), onPages: vi.fn(),
  } as never;

  it("offers no way to read the merged file again", () => {
    render(<DocumentCard doc={makeDoc()} actions={actions} />);
    for (const label of ["Read it again", "Processing", "Read the text again", "Extract", "Pages", "Pages as read"]) {
      expect(screen.queryByRole("button", { name: label })).toBeNull();
    }
  });

  it("still offers it on an ordinary document", () => {
    render(<DocumentCard doc={makeDoc({ status: "ready", split: null })} actions={actions} />);
    expect(screen.queryByRole("button", { name: "Read it again" }) ?? screen.queryByRole("button", { name: "Processing" }))
      .not.toBeNull();
  });
});

describe("an offer to split", () => {
  const offer = { ...split, offer: true, may_split: true, parts_done: 0, parts_added: 0, finished: false };
  const onSplit = vi.fn();
  const actions = {
    onExtract: vi.fn(), onChunk: vi.fn(), onEmbed: vi.fn(), onDelete: vi.fn(), onInspect: vi.fn(), onExcluded: vi.fn(),
    onPreview: vi.fn(), onDetails: vi.fn(), onPages: vi.fn(), onSplit, busy: null,
  } as never;

  it("asks in everyday words and splits only on a click", () => {
    render(<DocumentCard doc={makeDoc({ status: "ready", split: offer })} actions={actions} />);
    expect(screen.getByTestId("merged-line"))
      .toHaveTextContent("This file looks like 12 documents put together. Split it into 12 documents?");
    expect(onSplit).not.toHaveBeenCalled();
    screen.getByRole("button", { name: "Split it into 12 documents" }).click();
    expect(onSplit).toHaveBeenCalledTimes(1);
  });

  it("says in everyday words that a split stopped, and offers it again", () => {
    const stopped = { ...offer, error: "1 of 12 documents could not be made" };
    render(<DocumentCard doc={makeDoc({ status: "ready", split: stopped })} actions={actions} />);
    expect(screen.getByTestId("merged-line")).toHaveTextContent(
      "The split stopped: 1 of 12 documents could not be made. The file is still searchable as one document.",
    );
    expect(screen.getByRole("button", { name: "Split it into 12 documents" })).toBeInTheDocument();
  });

  it("says which documents were already split off when a split was stopped", () => {
    const stopped = { ...offer, parts_added: 2, parts_done: 2 };
    render(<DocumentCard doc={makeDoc({ status: "ready", split: stopped })} actions={actions} />);
    expect(screen.getByTestId("merged-line")).toHaveTextContent(
      "2 of its documents were already split off and stay in the library. This file looks like 12 documents put together.",
    );
  });

  it("lets the person who accepted it stop a split under way", () => {
    const onWithdrawSplit = vi.fn();
    const running = { ...split, offer: false, may_withdraw: true, parts_done: 3, finished: false };
    render(<DocumentCard doc={makeDoc({ status: "ready", split: running })} actions={{ ...(actions as object), onWithdrawSplit } as never} />);
    screen.getByRole("button", { name: "Stop the split" }).click();
    expect(onWithdrawSplit).toHaveBeenCalledTimes(1);
  });

  it("shows no button to a reader who may not split it", () => {
    render(<DocumentCard doc={makeDoc({ status: "ready", split: { ...offer, may_split: false } })} actions={actions} />);
    expect(screen.queryByRole("button", { name: "Split it into 12 documents" })).toBeNull();
  });

  it("tells the uploader about parts held under other access, without naming them", () => {
    render(<DocumentCard doc={makeDoc({ split: { ...split, parts_added: 11, parts_already_held: 1, parts_held_other_access: 1 } })} actions={actions} />);
    expect(screen.getByTestId("merged-line")).toHaveTextContent("1 is already held under other access: ask an administrator.");
  });
});

describe("the reading screen", () => {
  const health: Health = { ok: true, embed_model_present: true, answer_model_configured: true,
    ingestion: { alive: true, stalled: false, busy: false } };
  const metrics = {
    at: "2026-12-02T12:00:00Z", refresh_seconds: 15, corpus_wide: false, corpus: {}, throughput: {},
    worker: { alive: true, current_document: null, seconds_since_heartbeat: 0, seconds_since_progress: 0,
      documents_completed: 0, pending_count: 0, oldest_pending_age_seconds: null, stalled: false,
      stalled_reasons: [], last_error: null },
  };
  const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });

  it("lists a split file as finished, with its documents counted, and never as in progress", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://x");
      if (url.pathname.endsWith("/documents")) return json([makeDoc()]);
      if (url.pathname.includes("/metrics")) return json(metrics);
      return json({ recent: [] });
    }));
    render(<IngestionView connection={{ state: "online", health, at: Date.now() }} onRetryConnection={() => {}} />);
    expect(await screen.findByTestId("split-line")).toHaveTextContent("Split into 12 documents");
    expect(screen.getByText("Split into separate documents")).toBeInTheDocument();
    expect(screen.getByText("Nothing is being processed")).toBeInTheDocument();
  });
});

describe("the Dashboard's technical detail", () => {
  it("names a split file in everyday words and says the merged file is kept as the original", () => {
    const corpus: CorpusMetrics = {
      documents: 12, merged_files_kept: 1, by_status: { ready: 12, split_into_parts: 1 }, pages_declared: 40,
      pages_extracted: 40, chunks_total: 20, chunks_retrievable: 20, chunks_excluded: 0, chunks_indexed_keyword: 20,
      chunks_embedded: 20,
    };
    const m = {
      corpus, throughput: {}, retrieval: null, warnings: [], exclusions: [], jobs: { by_state: {}, running: 0, failed_documents: 0, failures: [] },
      worker: { alive: true, current_document: null, seconds_since_heartbeat: 0, seconds_since_progress: 0, documents_completed: 0,
        pending_count: 0, oldest_pending_age_seconds: null, stalled: false, stalled_reasons: [], last_error: null },
      models: { embed_model: "e5-small", embed_model_present: true, reranker_model: "reranker", reranker_present: true,
        answer_model: "local", answer_model_reachable: true, answer_model_installed: true, answer_model_loaded: true, ollama_error: null },
      system: { cpu_percent_since_last_call: null, cpu_window_seconds: 15, cpu_logical_cores: 1, cpu_physical_cores: 1,
        ram_total_bytes: 1, ram_used_bytes: 1, ram_free_bytes: 0, ram_percent: 1, process_rss_bytes: 1, disk_total_bytes: 1,
        disk_used_bytes: 1, disk_free_bytes: 0, disk_percent: 1, data_dir_bytes: 1 },
    } as unknown as Metrics;
    render(<DashboardTechnicalDetails metrics={m} corpus={corpus} throughput={m.throughput} retrieval={m.retrieval}
      jobs={m.jobs} worker={m.worker} models={m.models} system={m.system} noSearchable={0} />);
    expect(screen.getByText(/split into separate documents 1/)).toBeInTheDocument();
    expect(screen.queryByText(/split_into_parts|split into parts 1/)).toBeNull();
    expect(screen.getByText(/1 combined file kept as the original/)).toBeInTheDocument();
  });
});
