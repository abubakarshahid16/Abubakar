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
  of_documents: number;
  stale_vector_documents: number;
  stale_vectors: number;
  re_embed_queue: { queued: number; running: number; done: number; poisoned: number };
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
    waiting: number;
  };
}

const isHealth = (b: unknown): boolean =>
  typeof b === "object" && b !== null && typeof (b as LibraryHealth).of_documents === "number"
  && typeof (b as LibraryHealth).re_embed_queue === "object" && typeof (b as LibraryHealth).classify === "object";

const post = { method: "POST", headers: { "Content-Type": "application/json" } };

export const libraryHealthApi = {
  load: () => request<LibraryHealth>("/admin/library-health", undefined, isHealth),
  reEmbed: () => request<{ stale_documents: number; queued: number; already_queued: number }>("/admin/library-health/re-embed", post),
  classify: (limit: number) =>
    request<{ started: boolean; words: string }>("/admin/library-health/classify", { ...post, body: JSON.stringify({ limit }) }),
};

/** "N of M documents"; null (not read) renders as nothing. */
const of = (n: number | null, total: number): string => (n === null ? "" : `${n.toLocaleString()} of ${total.toLocaleString()}`);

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
  const rows = health === null ? [] : [
    { key: "stale", cells: ["Out of date for search by meaning (found by words only)", of(health.stale_vector_documents, total)] },
    { key: "queue", cells: ["Waiting to be updated", `${health.re_embed_queue.queued + health.re_embed_queue.running}`] },
    { key: "failed", cells: ["Could not be updated", `${health.re_embed_queue.poisoned}`] },
    { key: "not-routed", cells: ["No kind yet", of(health.kind_not_routed, total)] },
    { key: "engineer", cells: ["Kind waiting for an engineer", of(health.kind_needs_engineer, total)] },
    { key: "subjects", cells: ["No subject (system or facility)", of(health.no_subjects, total)] },
    { key: "equipment", cells: ["No equipment type", of(health.no_equipment_type, total)] },
    { key: "tags", cells: ["No equipment tags", of(health.no_equipment_tags, total)] },
    { key: "discipline", cells: ["No discipline", of(health.no_discipline, total)] },
    { key: "family", cells: ["No standard family", of(health.no_standard_family, total)] },
  ];
  const title = health === null ? "Library health"
    : `Library health (${health.stale_vector_documents} out of date, ${health.kind_needs_engineer ?? 0} waiting for an engineer)`;

  return (
    <section aria-labelledby="admin-library-health-heading" data-testid="admin-library-health" className="space-y-3">
      <h2 id="admin-library-health-heading" className="text-sm font-semibold text-slateish-200">Library health</h2>
      <InfoFold title={title}>
        <p className="text-sm text-slateish-300">
          Counts of every document held. Values written by the Claude app are suggestions until an engineer confirms them.
        </p>
        {failure && <p role="alert" className="mt-2 text-xs text-warn-500">The library health could not be loaded: {failure}</p>}
        {health !== null && (
          <div className="mt-2 space-y-2">
            <Table caption="Library health counts" numeric={["Documents"]} columns={["What", "Documents"]} rows={rows} />
            <p className="text-xs text-slateish-400" data-testid="library-classify-progress">
              {health.classify.running
                ? `Classification running: ${health.classify.done_this_run} done in this run.`
                : `Classification: ${health.classify.passes.done} done, ${health.classify.passes.not_read} not read yet, ${health.classify.waiting} waiting.`}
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
