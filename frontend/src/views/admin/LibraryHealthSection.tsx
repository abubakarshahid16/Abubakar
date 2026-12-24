/**
 * The Administration page's Library health section (owner, 16 Dec 2026). Counts of the whole library from the server
 * (`GET /api/admin/library-health`); nothing is worked out on this side. Every count says its boundary ("of N documents"), a count
 * the server could not read renders as nothing (never 0), and no title or document name is ever shown.
 *
 * Two actions: queue the documents whose search vectors are out of date for the app's own embed step (the worker does them one at
 * a time when it is idle), and start one classification run (subjects, kind, equipment, tags, discipline), read by the Claude app
 * connected to this computer. Papers waiting for an engineer to name their kind stay waiting: they are counted here, never decided.
 */
import { useCallback, useEffect, useState } from "react";

import { request } from "../../api/core";
import { InfoFold } from "../../components/look/LookParts";
import { Button, Table } from "../../components/kit/Kit";

export interface LibraryHealth {
  /** True while the server works the counts out in the background: the counts below are then null and the page asks again. */
  counting?: boolean;
  /** The plain reason the last count failed and when it is tried again; the page stops asking by itself and offers Try again. */
  count_error?: string | null;
  of_documents: number | null;
  stale_vector_documents: number | null;
  stale_vectors: number | null;
  re_embed_queue: { queued: number; running: number; done: number; poisoned: number } | null;
  kind_not_routed: number | null;
  kind_needs_engineer: number | null;
  kind_suggested: number | null;
  kind_confirmed: number | null;
  no_subjects: number | null;
  no_equipment_type: number | null;
  no_equipment_tags: number | null;
  no_discipline: number | null;
  no_standard_family: number | null;
  classify: {
    running: boolean;
    done_this_run: number;
    last_reason: string | null;
    passes: { done: number; refused: number; not_eligible: number; not_read: number };
    waiting: number | null;
  };
}

const isHealth = (b: unknown): boolean =>
  typeof b === "object" && b !== null && typeof (b as LibraryHealth).classify === "object";

export const COUNTING_POLL_MS = 2000;

const post = { method: "POST", headers: { "Content-Type": "application/json" } };

export const libraryHealthApi = {
  load: () => request<LibraryHealth>("/admin/library-health", undefined, isHealth),
  reEmbed: () => request<{ stale_documents: number; queued: number; already_queued: number }>("/admin/library-health/re-embed", post),
  classify: (limit: number) =>
    request<{ started: boolean; words: string }>("/admin/library-health/classify", { ...post, body: JSON.stringify({ limit }) }),
};

/** "N of M documents"; null (not read) renders as nothing. */
const of = (n: number | null, total: number | null): string =>
  n == null || total == null ? "" : `${n.toLocaleString()} of ${total.toLocaleString()}`;

export function LibraryHealthSection({ api = libraryHealthApi }: { api?: typeof libraryHealthApi }) {
  const [health, setHealth] = useState<LibraryHealth | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await api.load();
    if (r.ok) { setHealth(r.data); setFailure(null); } else setFailure(r.error.message);
  }, [api]);
  useEffect(() => { void load(); }, [load]);
  // while the server is still counting, ask again every 2 seconds (the answer itself is immediate)
  const counting = health?.counting === true && !health?.count_error;
  useEffect(() => {
    if (!counting) return;
    const t = setTimeout(() => void load(), COUNTING_POLL_MS);
    return () => clearTimeout(t);
  }, [counting, health, load]);

  async function reEmbed() {
    setBusy(true);
    const r = await api.reEmbed();
    setBusy(false);
    if (r.ok) {
      setSaid(r.data.queued
        ? `${r.data.queued} document(s) queued; the app updates them one at a time when it is idle.`
        : r.data.already_queued ? `${r.data.already_queued} document(s) were already queued.` : "Nothing needs updating.");
      await load();
    } else setFailure(r.error.message);
  }

  async function classify() {
    setBusy(true);
    const r = await api.classify(50);
    setBusy(false);
    if (r.ok) { setSaid(r.data.words); await load(); } else setFailure(r.error.message);
  }

  const total = health?.of_documents ?? 0;
  const q = health?.re_embed_queue ?? null;
  const rows = health === null || health.of_documents == null ? [] : [
    { key: "stale", cells: ["Out of date for search by meaning (found by words only)", of(health.stale_vector_documents, total)] },
    { key: "queue", cells: ["Waiting to be updated", `${q ? q.queued + q.running : ""}`] },
    { key: "failed", cells: ["Could not be updated", q ? `${q.poisoned}` : ""] },
    { key: "not-routed", cells: ["No kind yet", of(health.kind_not_routed, total)] },
    { key: "engineer", cells: ["Kind waiting for an engineer", of(health.kind_needs_engineer, total)] },
    { key: "subjects", cells: ["No subject (system or facility)", of(health.no_subjects, total)] },
    { key: "equipment", cells: ["No equipment type", of(health.no_equipment_type, total)] },
    { key: "tags", cells: ["No equipment tags", of(health.no_equipment_tags, total)] },
    { key: "discipline", cells: ["No discipline", of(health.no_discipline, total)] },
    { key: "family", cells: ["No standard family", of(health.no_standard_family, total)] },
  ];
  const title = health === null || health.of_documents == null ? "Library health"
    : `Library health (${health.stale_vector_documents} out of date, ${health.kind_needs_engineer ?? 0} waiting for an engineer)`;

  return (
    <section aria-labelledby="admin-library-health-heading" data-testid="admin-library-health" className="space-y-3">
      <h2 id="admin-library-health-heading" className="text-sm font-semibold text-slateish-200">Library health</h2>
      <InfoFold title={title}>
        <p className="text-sm text-slateish-300">
          Counts of every file held, with the attached files of contractor questions, so they are higher than the papers in Documents. Values written by the Claude app are suggestions until an engineer confirms them.
        </p>
        {failure && <p role="alert" className="mt-2 text-xs text-warn-500">The library health could not be loaded: {failure}</p>}
        {health?.count_error && (
          <div role="alert" data-testid="library-health-count-error" className="mt-2 space-y-1 text-xs text-warn-500">
            <p>{health.count_error}</p>
            <Button size="sm" onClick={() => void load()}>Try again</Button>
          </div>
        )}
        {health !== null && health.of_documents == null && !health.count_error && (
          <p role="status" data-testid="library-health-counting" className="mt-2 text-xs text-slateish-300">
            Counting the library. This can take a few minutes; the numbers appear here by themselves.
          </p>
        )}
        {health !== null && health.of_documents != null && (
          <div className="mt-2 space-y-2">
            {counting && <p role="status" className="text-xs text-slateish-400">Counting again; these numbers may be a minute old.</p>}
            <Table caption="Library health counts" numeric={["Documents"]} columns={["What", "Documents"]} rows={rows} />
            <p className="text-xs text-slateish-400" data-testid="library-classify-progress">
              {health.classify.running
                ? `Classification running: ${health.classify.done_this_run} done in this run.`
                : `Classification: ${health.classify.passes.done} done, ${health.classify.passes.not_read} not read yet${health.classify.waiting === null ? "" : `, ${health.classify.waiting} waiting`}.`}
              {!health.classify.running && health.classify.last_reason ? ` Last run: ${health.classify.last_reason}.` : ""}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" disabled={busy} onClick={() => void reEmbed()}>Update out-of-date documents</Button>
              <Button size="sm" disabled={busy || health.classify.running} onClick={() => void classify()}>
                Classify 50 documents
              </Button>
            </div>
          </div>
        )}
        {said && <p role="status" className="mt-2 text-xs text-slateish-300">{said}</p>}
      </InfoFold>
    </section>
  );
}
