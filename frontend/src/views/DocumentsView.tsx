import { InfoFold } from "../components/look/LookParts";
import { NEW_LOOK } from "../look";
import { useCallback, useEffect, useState, useRef, useMemo } from "react";

import { usePoll } from "../hooks/usePoll";

import { api, classification, type Result } from "../api/client";
import { splitDocument, withdrawSplit } from "../api/mergedSplit";
import { ChunkInspector } from "../components/ChunkInspector";
import { DocumentCard, type DocumentActions } from "../components/DocumentCard";
import { Drawer } from "../components/Drawer";
import { DocumentPreview } from "../components/DocumentPreview";
import { DocumentTechnicalDetails } from "../components/DocumentTechnicalDetails";
import { DrawingPicturesPanel } from "../components/DrawingPicturesPanel";
import { RenameDocument } from "../components/RenameDocument";
import { MetadataEditor, ROLE_OPTIONS } from "../components/classification/MetadataEditor";
import { DocumentFilters, EMPTY_FILTERS, type DocumentFilterState } from "../components/classification/DocumentFilters";
import { ExcludedViewer } from "../components/ExcludedViewer";
import { PageImageViewer } from "../components/PageImageViewer";
import type { Connection } from "../components/Shell";
import { PendingRoleOffers } from "../components/PendingRoleOffers";
import { Uploader } from "../components/Uploader";
import { WorkerPanel } from "../components/WorkerPanel";
import { useDocumentClassifications } from "../components/classification/useDocumentClassifications";
import { useTypeVocabularyLoad } from "../components/classification/TypeFilter";
import { EmptyState, ErrorState, Spinner } from "../components/states";
import { keepScroll } from "../keepScroll";
import type {
  ApiError, DocumentClassification, DocumentKindOption, DocumentRecord, DocumentRole, ReadingControl, WorkerStatus,
} from "../types/api";
import {
  AWAITING_TYPE,
  AWAITING_TYPE_LABEL,
  NOT_IN_REGISTER,
  groupByType,
  typeOf,
} from "./documentTypeGroups";
import { NOT_IN_REGISTER_LABEL } from "../components/classification/registerLabels";
import { Button, LinkButton, SelectField, TextField } from "../components/kit/Kit";
import { RegisterDesk } from "../components/register/RegisterDesk";
import { RegisterTable } from "../components/register/RegisterTable";
import { RegisterRecordPanel } from "../components/register/RegisterRecord";

type Load =
  | { state: "loading" }
  | { state: "error"; error: ApiError; disconnected: boolean }
  | { state: "ready"; documents: DocumentRecord[] };

type Drawer =
  | { kind: "none" }
  | { kind: "chunks"; doc: DocumentRecord }
  | { kind: "excluded"; doc: DocumentRecord }
  | { kind: "pages"; doc: DocumentRecord }
  | { kind: "preview"; doc: DocumentRecord }
  | { kind: "details"; doc: DocumentRecord }
  /** One file with everything that can be done with it, opened from its record in the register. */
  | { kind: "file"; doc: DocumentRecord };

/** A document in any of these is finished; the row will not change again.
 *
 *  `stored_not_indexed` belongs here: a workbook is stored deliberately and
 *  never processed, so polling it for progress would poll forever. */
const SETTLED = new Set([
  "ready", "failed", "no_searchable_content", "stored_not_indexed", "stopped", "split_into_parts",
]);

/** What a document held by no discipline is called on screen.
 *
 *  It is a REAL group, not a leftovers bin: no discipline holds these, so only
 *  an administrator can read them. The same words as the badge on the card,
 *  deliberately - two names for one state is how a reader ends up believing
 *  they are two states.
 *
 *  This screen no longer GROUPS by discipline - see `groupByType` below,
 *  which is what the render uses now - but `groupByDiscipline` stays exported
 *  because it is still exercised on its own in
 *  `DocumentsView.grouping.test.tsx`, a file outside this change's ownership.
 *  Removing it would break that file's build for no behavioural gain: the
 *  discipline axis itself is unchanged, only which axis this screen groups
 *  the list by. */
export const UNCATEGORISED_GROUP = "Admin only";

export type DocumentGroup = { name: string; documents: DocumentRecord[] };

/**
 * The documents, grouped by the discipline that holds them.
 *
 * ONE DOCUMENT CAN APPEAR IN MORE THAN ONE GROUP, and that is correct rather
 * than a duplicate: `disciplines` is many-to-many because a grant is, and a
 * document granted to Civil and Mechanical genuinely belongs to both. Showing
 * it once - under whichever discipline happened to sort first - would tell a
 * Mechanical reader it was not theirs.
 *
 * Group order is alphabetical, with `Admin only` pinned last: it is the group
 * a reader is least likely to be looking for, and pinning it stops it moving
 * as disciplines are added. Within a group the API's order is preserved, which
 * is most-recent-upload-first.
 */
export function groupByDiscipline(documents: DocumentRecord[]): DocumentGroup[] {
  const byName = new Map<string, DocumentRecord[]>();
  for (const doc of documents) {
    const names = doc.disciplines.length > 0 ? doc.disciplines : [UNCATEGORISED_GROUP];
    for (const name of names) {
      const bucket = byName.get(name);
      if (bucket) bucket.push(doc);
      else byName.set(name, [doc]);
    }
  }
  return [...byName.entries()]
    .map(([name, docs]) => ({ name, documents: docs }))
    .sort((a, b) => {
      if (a.name === UNCATEGORISED_GROUP) return 1;
      if (b.name === UNCATEGORISED_GROUP) return -1;
      return a.name.localeCompare(b.name);
    });
}

export function DocumentsView({
  connection,
  onRetryConnection,
  isAdmin = false,
  polling = true,
  initialDocumentId,
  initialSearch,
  visit,
  onReviewDocument,
}: {
  /** The address's query: which list the register opens on ("?needs=role"). */
  initialSearch?: string;
  /** Changes with every visit to the page (the route), so the menu opens the whole list again. */
  visit?: unknown;
  /** Walk finding W18: "Review" on a row or card opens the review page for that document (`/review?document=<id>`). Absent: no button. */
  onReviewDocument?: (documentId: string) => void;
  connection: Connection;
  onRetryConnection: () => void;
  /** Whether the confirm control may render at all. Defaults to "not admin",
   *  the safe default: `classification.confirm` 404s anyone else, so a
   *  caller this prop has not been taught about must never see the button.
   *  Comes from `hasAdminCapability(auth)` in `Shell.tsx`. */
  isAdmin?: boolean;
  /** Tests and static previews may request one initial read without intervals. */
  polling?: boolean;
  initialDocumentId?: string;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  // Worker DETAIL from the scoped metrics route, never from health.
  const [worker, setWorker] = useState<WorkerStatus | null>(null);
  const [drawer, setDrawer] = useState<Drawer>({ kind: "none" });
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useEffect(() => {
    if (!initialDocumentId) return;
    let cancelled = false;
    void api.document(initialDocumentId).then((result) => {
      if (cancelled) return;
      if (result.ok) setDrawer({ kind: "preview", doc: result.data });
      else setNotice(result.error.message);
    });
    return () => { cancelled = true; };
  }, [initialDocumentId]);
  // THE DOCUMENT REGISTER (owner, 2 Dec 2026): the page is a register table with plain type buttons whose counts are the lists'
  // own (`/api/register`). "unknown" until the server answers; "off" (switched off, or an older server): the earlier list below.
  const [register, setRegister] = useState<"unknown" | "on" | "off">("unknown");
  const [view, setView] = useState<"register" | "cards">("register");
  const [registerDetails, setRegisterDetails] = useState<string | null>(null);
  const [registerRefresh, setRegisterRefresh] = useState(0);
  const onRegisterAvailable = useCallback((available: boolean) => setRegister(available ? "on" : "off"), []);
  const openFromRegister = useCallback((id: string) => {
    void api.document(id).then((result) => {
      if (result.ok) setDrawer({ kind: "preview", doc: result.data });
      else setNotice(result.error.message);
    });
  }, []);
  const openFile = useCallback((id: string) => {
    void api.document(id).then((result) => {
      if (result.ok) setDrawer({ kind: "file", doc: result.data });
      else setNotice(result.error.message);
    });
  }, []);
  const showCards = register === "off" || (register === "on" && view === "cards");
  const [selectedTypes, setSelectedTypes] = useState<string[]>([]);
  const [listQuery, setListQuery] = useState("");
  const [sort, setSort] = useState("uploaded_at");
  const [direction, setDirection] = useState<"asc" | "desc">("desc");
  const [totalMatching, setTotalMatching] = useState<number | null>(null);
  // THE METADATA FILTERS. Passed to the server on every read; never applied to
  // the returned array. See DocumentFilters for why that distinction matters.
  const [filters, setFilters] = useState<DocumentFilterState>(EMPTY_FILTERS);
  // the new look folds these filters behind one "Filters" button, as the Queries page does (C's walk, 27 Nov 2026: three filter
  // groups stood above the list); its label says how many are on ("Filters (2 active)"), so a narrowed list never hides why
  const [filtersOpen, setFiltersOpen] = useState(false);
  const activeFilters = [filters.document_role, filters.discipline, filters.equipment_type, filters.project].filter((axis) => axis.length > 0).length;

  const { vocabulary, settled: vocabularySettled } = useTypeVocabularyLoad();

  // Values actually PRESENT in the rows on screen, offered as filter choices.
  // Derived from the list rather than from a vocabulary endpoint: there is no
  // registry of projects or equipment types, and offering a value that matches
  // nothing teaches the reader that the filter is broken. The reader can still
  // pick one that the current page does not show, and gets an empty list -
  // which is the honest answer, not a bug.
  const observed = (() => {
    const rows = load.state === "ready" ? load.documents : [];
    const uniq = (get: (d: DocumentRecord) => string | null | undefined) =>
      [...new Set(rows.map(get).filter((v): v is string => !!v))].sort();
    return {
      disciplines: [...new Set(rows.flatMap((d) => d.disciplines))].sort(),
      equipmentTypes: uniq((d) => d.equipment_type),
      projects: uniq((d) => d.project),
    };
  })();

  // How many rows the operator has loaded for the CURRENT query, read by
  // `refresh` without depending on it. Reset when the query changes, so a new
  // search starts at the first page instead of re-reading the old depth.
  const loadedCount = useRef(0);
  const loadedKey = useRef("");
  // REQUEST SEQUENCE. A search, sort or filter change starts a read while an
  // earlier one (a poll, the previous keystroke) may still be in flight; only
  // the newest read is allowed to write to the screen, so a slow older answer
  // can never overwrite a newer one.
  const readSeq = useRef(0);
  const queryKey = useRef("");
  queryKey.current = JSON.stringify([listQuery, sort, direction, filters]);

  const refresh = useCallback(async () => {
    const seq = ++readSeq.current;
    // These reads are independent. Start both before yielding so a slow
    // metrics snapshot never delays the document list (and teardown cannot
    // leave a later document request behind after the view is gone).
    const [m, result] = await Promise.all([
      api.metrics(),
      api.documents({ limit: 100, q: listQuery, sort, direction, ...filters }),
    ]);
    if (seq !== readSeq.current) return;
    setWorker(m.ok ? m.data.worker : null);
    if (result.ok) {
      const total = Number(result.response?.headers?.get?.("X-Total-Count") ?? result.data.length);
      // KEEP WHAT THE OPERATOR ALREADY LOADED. The poll used to replace the
      // list with the first page, so "Load next 100" was undone every few
      // seconds. The endpoint caps one page, so re-read the further pages
      // one at a time until the list is as long as it was (or the server
      // has no more). A failed further page keeps what was read so far.
      const key = JSON.stringify([listQuery, sort, direction, filters]);
      if (key !== loadedKey.current) {
        loadedKey.current = key;
        loadedCount.current = 0;
      }
      let documents = result.data;
      while (
        documents.length < loadedCount.current &&
        documents.length < total &&
        result.data.length > 0
      ) {
        const next = await api.documents({
          limit: 100, offset: documents.length, q: listQuery, sort, direction,
          ...filters,
        });
        if (seq !== readSeq.current) return;
        if (!next.ok || next.data.length === 0) break;
        documents = [...documents, ...next.data];
      }
      loadedCount.current = documents.length;
      setLoad({ state: "ready", documents });
      setTotalMatching(total);
    } else {
      setLoad({
        state: "error",
        error: result.error,
        disconnected: result.disconnected,
      });
    }
  }, [direction, filters, listQuery, sort]);

  // Search, sort and filter changes read at once instead of waiting for the
  // next poll (30 s when idle). Skipped on mount: the poll makes that read.
  // Debounced briefly so typing does not send one request per keystroke.
  const firstRun = useRef(true);
  useEffect(() => {
    if (firstRun.current) { firstRun.current = false; return; }
    const timer = window.setTimeout(() => { void refresh(); }, 200);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  const loadMore = useCallback(async () => {
    if (load.state !== "ready") return;
    const askedKey = queryKey.current;
    const result = await api.documents({
      limit: 100, offset: load.documents.length, q: listQuery, sort, direction,
      ...filters,
    });
    // The query changed while this page was loading: it belongs to a list
    // that is no longer on screen.
    if (askedKey !== queryKey.current) return;
    if (result.ok) {
      loadedCount.current = load.documents.length + result.data.length;
      setLoad({ state: "ready", documents: [...load.documents, ...result.data] });
      setTotalMatching(Number(result.response?.headers?.get?.("X-Total-Count") ?? load.documents.length + result.data.length));
    }
  }, [direction, filters, listQuery, load, sort]);

  // Poll so ingestion progress is live without the operator refreshing - but
  // only FAST while there is progress to be live about. On an idle corpus the
  // old fixed 3 s was 20 requests a minute, forever, against a 15 W CPU that
  // is also answering questions.
  //
  // The signal is the list this screen already has: a document that is not
  // settled is still being worked on. That needs no extra request, and it
  // cannot disagree with the rows on screen the way a separate worker flag
  // could. `busy` - an upload or a retry in flight - forces fast immediately
  // so an action does not wait out the idle interval.
  const working =
    busy !== null ||
    (load.state === "ready" && load.documents.some((d) => !SETTLED.has(d.status)));

  usePoll(refresh, working, polling);

  // The classifications come WITH the list (one request per page load), so the
  // hook reads them from the documents instead of fetching one by one.
  const listedDocuments = useMemo(
    () => (load.state === "ready" ? load.documents : []),
    [load],
  );
  // the file open in the drawer is often not among the rows loaded here: its type is read with it, and it is read again with the list
  const openedFile = drawer.kind === "file" ? drawer.doc : null;
  const classifiedDocuments = useMemo(
    () => (openedFile && !listedDocuments.some((d) => d.id === openedFile.id) ? [...listedDocuments, openedFile] : listedDocuments),
    [listedDocuments, openedFile],
  );
  const openedId = openedFile?.id;
  useEffect(() => {
    if (!openedId) return;
    let cancelled = false;
    void api.document(openedId).then((result) => {
      if (!cancelled && result.ok) setDrawer((d) => (d.kind === "file" && d.doc.id === openedId ? { kind: "file", doc: result.data } : d));
    });
    return () => { cancelled = true; };
  }, [openedId, load]);
  const {
    byId: classifications,
    setOne: setOneClassification,
    settled: classificationsSettled,
  } =
    useDocumentClassifications(classifiedDocuments);
  const classificationsReady = vocabularySettled && classificationsSettled;
  // READ THROUGH A REF in `confirmType`. Depending on `classifications`
  // directly would rebuild the callback on every confirm - the same reason the
  // hook keeps its own ref - and a stale closure here would carry forward a
  // classification from before the last edit.
  const classificationsRef = useRef(classifications);
  classificationsRef.current = classifications;

  // ---------------------------------------------------- the bulk selection
  //
  // Ids, not rows. The list is re-fetched every few seconds by `usePoll`, so
  // holding DocumentRecord objects would pin a stale copy of each one; an id
  // survives a refresh and is also exactly what the endpoint takes.
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkRole, setBulkRole] = useState<DocumentRole | "">("");
  const [bulkBusy, setBulkBusy] = useState(false);

  const toggleSelected = useCallback((id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]);
  }, []);

  const keepSelected = useCallback((shown: readonly string[]) => {
    setSelectedIds((prev) => (prev.every((id) => shown.includes(id)) ? prev : prev.filter((id) => shown.includes(id))));
  }, []);

  const applyBulkRole = useCallback(async () => {
    if (!bulkRole || selectedIds.length === 0) return;
    setBulkBusy(true);
    const result = await classification.setRoleBulk({
      document_ids: selectedIds,
      document_role: bulkRole,
    });
    setBulkBusy(false);
    if (!result.ok) {
      setNotice(result.error.message);
      return;
    }
    const { updated, unchanged, failed } = result.data;
    const label =
      ROLE_OPTIONS.find((o) => o.value === bulkRole)?.label ?? bulkRole;
    // EVERY NUMBER STATES WHAT IT COUNTS, and a partial write says so first.
    // "40 documents updated" after a request naming 42 is the message this
    // whole endpoint was shaped to avoid: it reads as complete success and
    // the two that failed are never mentioned again.
    setNotice(
      [
        `${updated.length} set to ${label}`,
        unchanged.length ? `${unchanged.length} already were` : null,
        failed.length
          ? `${failed.length} could not be updated and were left unchanged`
          : null,
      ].filter(Boolean).join("; ") + ".",
    );
    // Only the ones that actually changed leave the selection. A document that
    // failed stays selected, so the person can see which and try again rather
    // than reconstructing a selection the screen just discarded.
    const written = new Set([...updated, ...unchanged]);
    setSelectedIds((prev) => prev.filter((id) => !written.has(id)));
    // The classification cache only fetches ids it has not resolved, so a
    // plain refresh would leave every card showing its old role. Patched per
    // document from what the server actually reported writing.
    for (const id of written) {
      const current = classificationsRef.current[id];
      if (current) setOneClassification(id, { ...current, document_role: bulkRole });
    }
    setRegisterRefresh((n) => n + 1);
    void refresh();
  }, [bulkRole, refresh, selectedIds, setOneClassification]);

  const toggleType = useCallback((type: string) => {
    setSelectedTypes((prev) =>
      prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type],
    );
  }, []);
  const clearTypes = useCallback(() => setSelectedTypes([]), []);

  const confirmType = useCallback(
    async (doc: DocumentRecord, docType: string) => {
      // THE ROUTE IS A FULL REPLACE, NOT A PATCH. `classification_mod.confirm`
      // writes all four fields, so any field this call omits is written NULL
      // and an empty `subject_ids` DELETES the document_subjects rows. Sending
      // `{doc_type}` alone therefore destroyed the discipline, the class and
      // every subject the register had matched - on a routine Confirm click,
      // and the card reported success. Every field is now carried forward
      // explicitly; only `doc_type` changes.
      const current = classificationsRef.current[doc.id];
      if (!current) {
        // REFUSE RATHER THAN GUESS. Without the current row there is nothing
        // to carry forward, and writing nulls would be the same data loss by
        // another route. A classification we cannot preserve is one we must
        // not overwrite.
        setNotice(
          `Wait a moment, then try again: the type of ${doc.filename} is still loading.`,
        );
        return;
      }
      const result = await classification.confirm(doc.id, {
        doc_type: docType,
        discipline: current.discipline,
        doc_class: current.doc_class,
        subject_ids: current.subjects.map((subject) => subject.id),
      });
      if (result.ok) {
        setOneClassification(doc.id, result.data);
        setRegisterRefresh((n) => n + 1);
        setNotice(`Confirmed ${doc.filename} as ${docType}`);
      } else if (!result.disconnected && result.error.code === "not_found") {
        // The backend answers a non-admin with 404 rather than 403, so it
        // says nothing about whether the document exists. This is the ONE
        // sentence in the app that treats a 404 here as "you may not do
        // this" rather than "gone" - see `classification.confirm`.
        setNotice("Your role cannot confirm this document's type.");
      } else {
        setNotice(`Could not confirm the type for ${doc.filename}. Try again.`);
      }
    },
    [setOneClassification],
  );

  // The document kinds the router knows (W5b-02). A failed load simply means
  // no picker is offered; the chips still show what the router stored.
  const [kinds, setKinds] = useState<DocumentKindOption[]>([]);
  useEffect(() => {
    let cancelled = false;
    void classification.kinds().then((r) => {
      if (!cancelled && r.ok && Array.isArray(r.data.kinds)) setKinds(r.data.kinds);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const confirmKind = useCallback(
    async (doc: DocumentRecord, kind: string): Promise<string | null> => {
      const result = await classification.confirmKind(doc.id, kind);
      if (result.ok) {
        setOneClassification(doc.id, result.data);
        setRegisterRefresh((n) => n + 1);
        setNotice(`Confirmed ${doc.filename} as ${kinds.find((k) => k.id === kind)?.label ?? kind}`);
        return null;
      }
      // The problem is returned to the card (shown beside the picker, where the reader is looking) AND kept as the page notice.
      const problem = !result.disconnected && result.error.code === "not_found"
        ? "Your role cannot confirm this document's type."
        : `Could not save the type for ${doc.filename}${result.error?.message ? `: ${result.error.message}` : ""}. Try again.`;
      setNotice(problem);
      return problem;
    },
    [setOneClassification, kinds],
  );

  const run = useCallback(
    async (doc: DocumentRecord, label: string, call: () => Promise<{ ok: boolean; error?: { message?: string } }>) => {
      setBusy(doc.id);
      setNotice(`${label} ${doc.filename}…`);
      const result = await call();
      setBusy(null);
      // a refusal's own sentence (e.g. why a delete was refused and what to do) is the notice, not a bare "failed"
      const why = !result.ok ? result.error?.message?.trim() : "";
      setNotice(result.ok ? `${label} finished for ${doc.filename}` : why ? `${label} refused: ${why}` : `${label} failed`);
      setRegisterRefresh((n) => n + 1); // a file removed or read again: the register's rows and counts follow
      void refresh();
    },
    [refresh],
  );

  /** Stop reading, or read again: the server's own sentence is the notice, including a refusal's. */
  const control = useCallback(
    async (doc: DocumentRecord, call: () => Promise<Result<ReadingControl>>) => {
      setBusy(doc.id);
      const result = await call();
      setBusy(null);
      setNotice(result.ok ? `${doc.filename}: ${result.data.message}` : result.error.message);
      setRegisterRefresh((n) => n + 1); // a file removed or read again: the register's rows and counts follow
      void refresh();
    },
    [refresh],
  );

  const actions: DocumentActions = {
    busy,
    // Opening a drawer keeps the reader's place on a long list (G2).
    onInspect: (doc) => keepScroll(document.activeElement, () => setDrawer({ kind: "chunks", doc })),
    onExcluded: (doc) => keepScroll(document.activeElement, () => setDrawer({ kind: "excluded", doc })),
    onPages: (doc) => keepScroll(document.activeElement, () => setDrawer({ kind: "pages", doc })),
    onPreview: (doc) => keepScroll(document.activeElement, () => setDrawer({ kind: "preview", doc })),
    onDetails: (doc) => keepScroll(document.activeElement, () => setDrawer({ kind: "details", doc })),
    onReview: onReviewDocument ? (doc) => onReviewDocument(doc.id) : undefined,
    onExtract: (doc) => void run(doc, "Extract", () => api.extract(doc.id)),
    onChunk: (doc) => void run(doc, "Split into parts", () => api.chunk(doc.id)),
    onEmbed: (doc) => void run(doc, "Embed", () => api.embed(doc.id)),
    onStopReading: (doc) => void control(doc, () => api.stopReading(doc.id)),
    onReadAgain: (doc) => void control(doc, () => api.readAgain(doc.id)),
    onSplit: (doc) => void run(doc, "Splitting into separate documents", () => splitDocument(doc.id)),
    onWithdrawSplit: (doc) => void run(doc, "Stopping the split", () => withdrawSplit(doc.id)),
    onDelete: (doc) =>
      void run(doc, "Delete", async () => {
        const r = await api.remove(doc.id);
        if (r.ok) setDrawer({ kind: "none" });
        return r;
      }),
    onDeletePreview: (doc) => api.deletePreview(doc.id),
  };

  // Nothing ticked = no filter = show everything. Ticking narrows what is on
  // screen ALREADY LOADED - no new request, because the corpus this filter
  // narrows is the one `load.documents` already holds.
  const passesFilter = useCallback(
    (doc: DocumentRecord) => {
      if (selectedTypes.length === 0) return true;
      const t = typeOf(doc, classifications);
      if (t !== null) return selectedTypes.includes(t);
      return selectedTypes.includes(
        classifications[doc.id]?.document_role ? NOT_IN_REGISTER : AWAITING_TYPE,
      );
    },
    [selectedTypes, classifications],
  );

  // ONE SORT CONTROL (H's audit 14: a "Sort" select and an "Order: Newest" button said the same thing twice): the kit's search field
  // and one kit select whose choices carry the order too.
  const sortChoice = `${sort}:${direction}`;
  const finder = (
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-56 flex-1">
          <TextField id="documents-find" label="Find documents" value={listQuery} onChange={(e) => setListQuery(e.target.value)} placeholder="Filename contains…" />
        </div>
        <SelectField id="documents-sort" label="Sort" value={sortChoice}
          onChange={(e) => { const [field, dir] = e.target.value.split(":"); setSort(field); setDirection(dir === "asc" ? "asc" : "desc"); }}>
          <option value="uploaded_at:desc">Newest first</option>
          <option value="uploaded_at:asc">Oldest first</option>
          <option value="filename:asc">Filename A–Z</option>
          <option value="filename:desc">Filename Z–A</option>
          <option value="status:asc">Status</option>
        </SelectField>
      </div>
  );
  const workerPanel = (
    <>
      {/* The worker DETAIL comes from /api/metrics, scoped as of the commit
          that corrected this comment - it previously discarded the scope it
          resolved, so this sentence was a belief rather than a fact. Health
          is unauthenticated and now carries only alive/busy/stalled, so this
          panel names the document being processed only to a reader entitled
          to see it. */}
      <WorkerPanel
        connection={connection}
        documents={load.state === "ready" ? load.documents : []}
        worker={worker}
      />
    </>
  );
  const uploader = <Uploader onUploaded={() => { setRegisterRefresh((n) => n + 1); void refresh(); }} />;
  // THE DESK (owner, 24 Dec 2026): the new look's page while the server has a register; without one, the earlier list below
  const desk = NEW_LOOK && register !== "off";
  const roleSet = (ids: string[], role: DocumentRole) => {
    // a role set here moves every count at once: the cards, the list and the register's buttons and Type column
    for (const id of ids) {
      const current = classificationsRef.current[id];
      if (current) setOneClassification(id, { ...current, document_role: role });
    }
    setRegisterRefresh((n) => n + 1);
    void refresh();
  };
  const offers = <PendingRoleOffers onDone={roleSet} />;

  const noticeLine = notice && (
        <p role="status" aria-live="polite" className="text-xs text-slateish-400">
          {notice}
        </p>
      );
  /* THE BULK ROLE BAR. Only for an administrator, and only once something
          is selected - the endpoint 404s everyone else, and a control that
          always fails is worse than no control. The count is always on screen
          beside the button, because "Set role" with a selection the reader has
          scrolled away from is an action whose size they cannot see. */
  const bulkBar = isAdmin && selectedIds.length > 0 && (
        <div className="flex flex-wrap items-end gap-3 rounded-[var(--radius-md)] border border-ink-700 bg-ink-850 p-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-slateish-400">
            {selectedIds.length} selected
          </p>
          <label className="text-xs font-semibold uppercase tracking-wide text-slateish-400">
            Use them as
            <select
              value={bulkRole}
              aria-label="Use them as"
              onChange={(e) => setBulkRole(e.target.value as DocumentRole | "")}
              className="mt-1 block rounded-[var(--radius-sm)] border border-ink-600 bg-ink-900 px-3 py-2 text-sm font-normal text-slateish-200"
            >
              <option value="">Choose one</option>
              {ROLE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
          <Button variant="secondary"
           
            // Disabled until a role is chosen. The empty option is not a role
            // and must not be sendable: an "apply" that clears forty roles
            // because the select was left alone is not a mistake anybody
            // should be able to make in one click.
            disabled={!bulkRole || bulkBusy}
            onClick={() => void applyBulkRole()}
          >
            {bulkBusy ? "Applying..." : `Apply to ${selectedIds.length}`}
          </Button>
          <Button variant="secondary"
           
            onClick={() => setSelectedIds([])}
          >
            Clear selection
          </Button>
        </div>
      );
  const cards = (<>
      {/* THE METADATA FILTERS, and note the difference from the type filter
          below: these are sent to the SERVER, which intersects them with the
          caller's grants and returns a narrower list. The type filter under it
          never leaves the browser and only hides rows already fetched. Two
          filters on one screen with different reach, so each says which it is. */}
      {NEW_LOOK && (
        <div>
          <Button size="sm" variant="secondary" aria-expanded={filtersOpen} aria-controls="document-filters"
            onClick={() => setFiltersOpen((open) => !open)}>
            {activeFilters > 0 ? `Filters (${activeFilters} active)` : "Filters"}
          </Button>
        </div>
      )}
      {(!NEW_LOOK || filtersOpen) && (
      <div id="document-filters">
      <DocumentFilters
        value={filters}
        onChange={setFilters}
        disciplines={observed.disciplines}
        equipmentTypes={observed.equipmentTypes}
        projects={observed.projects}
      />
      </div>
      )}

      {/* THE TYPE FILTER. Built here rather than with <TypeFilter> because
          that component's "documents in scope" count is the SERVER'S echo of
          a search it just ran - it does not apply to a list already sitting
          on screen. This filter never leaves the browser. */}
      {register === "off" && vocabulary && vocabulary.types.length > 0 && load.state === "ready" && (
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="me-1 text-xs font-semibold uppercase tracking-wide text-slateish-400">
              Type
            </span>
            <FilterChip
              label="All"
              on={selectedTypes.length === 0}
              onClick={clearTypes}
            />
            {vocabulary.types.map((type) => (
              <FilterChip
                key={type}
                label={type}
                count={vocabulary.countByType[type]}
                on={selectedTypes.includes(type)}
                onClick={() => toggleType(type)}
              />
            ))}
            <FilterChip
              label={AWAITING_TYPE_LABEL}
              count={vocabulary.awaitingType}
              on={selectedTypes.includes(AWAITING_TYPE)}
              onClick={() => toggleType(AWAITING_TYPE)}
              amber
            />
            <FilterChip
              label={NOT_IN_REGISTER_LABEL}
              count={vocabulary.notInRegister}
              on={selectedTypes.includes(NOT_IN_REGISTER)}
              onClick={() => toggleType(NOT_IN_REGISTER)}
            />
          </div>
          {/* A count with no stated boundary reads as total. `corpus_wide` is
              true only for an admin - everyone else's counts above are their
              own grants, and this line is the one place that says so. */}
          <p className="text-xs text-slateish-500">
            {vocabulary.corpusWide
              ? "Counts cover every document in the library."
              : "Counts cover the documents you can open."}
          </p>
        </div>
      )}

      <section aria-labelledby="documents-heading">
        <h2 id="documents-heading" className="sr-only">
          Document list
        </h2>

        {load.state === "loading" && <Spinner label="Loading documents" />}

        {load.state === "error" &&
          (load.disconnected ? (
            // The shell already shows the full disconnected explanation once.
            // Repeating it here would be noise, so this is a short pointer.
            <p className="text-sm text-warn-500">
              Document list unavailable while the backend is unreachable.{" "}
              <LinkButton onClick={onRetryConnection}>
                Retry
              </LinkButton>
            </p>
          ) : (
            <ErrorState error={load.error} onRetry={refresh} />
          ))}

        {load.state === "ready" && load.documents.length === 0 && (
          <EmptyState
            title="No documents yet"
            hint="Drag a PDF or Word file onto the box above to start."
          />
        )}

        {load.state === "ready" &&
          load.documents.length > 0 &&
          !classificationsReady && <Spinner label="Loading document types" />}

        {load.state === "ready" && load.documents.length > 0 && classificationsReady && (
          <div className="space-y-6">
            {(() => {
              const filtered = load.documents.filter(passesFilter);
              const types = vocabulary?.types ?? [];
              const { groups, awaiting, notInRegister } = groupByType(filtered, types, classifications);
              const showType = (name: string) =>
                selectedTypes.length === 0 || selectedTypes.includes(name);
              const showAwaiting = selectedTypes.length === 0 || selectedTypes.includes(AWAITING_TYPE);
              const showNotInRegister =
                selectedTypes.length === 0 || selectedTypes.includes(NOT_IN_REGISTER);
              // SAID ONCE, NOT ON EVERY ROW (owner, 27 Nov 2026 10:25): when every listed document has the same one discipline, the list
              // says it once above and the cards skip that tag. Two or more listed, never guessed for one.
              const firstDisc = filtered[0]?.disciplines;
              const sharedDiscipline = !NEW_LOOK || filtered.length < 2 ? undefined
                : firstDisc?.length === 1 && filtered.every((d) => d.disciplines.length === 1 && d.disciplines[0] === firstDisc[0]) ? firstDisc[0]
                : filtered.every((d) => d.disciplines.length === 0) ? "" : undefined;
              // One card per document, the same wherever its group is.
              const card = (doc: DocumentRecord) => (
                <DocumentCard
                  key={doc.id}
                  doc={doc}
                  actions={actions}
                  classification={classifications[doc.id]}
                  types={types}
                  isAdmin={isAdmin}
                  onConfirmType={confirmType}
                  kinds={kinds}
                  onConfirmKind={confirmKind}
                  selected={isAdmin ? selectedIds.includes(doc.id) : undefined}
                  onToggleSelected={isAdmin ? toggleSelected : undefined}
                  sharedDiscipline={sharedDiscipline}
                />
              );

              return (
                <>
                  {sharedDiscipline !== undefined && (
                    <p className="text-sm text-slateish-300" data-testid="shared-discipline">
                      {sharedDiscipline
                        ? `All ${filtered.length.toLocaleString("en-US")} documents listed here belong to ${sharedDiscipline}.`
                        : `No team can open these ${filtered.length.toLocaleString("en-US")} documents yet. Only an administrator can.`}
                    </p>
                  )}
                  {groups
                    .filter((g) => showType(g.name))
                    .map((group) => (
                      <div key={group.name}>
                        <h3
                          className={NEW_LOOK ? "kit-group-title" : "mb-2 flex items-baseline gap-2 text-xs font-semibold uppercase tracking-wider text-slateish-400"}
                          aria-label={`${group.name}, ${group.documents.length} document(s)`}
                        >
                          {group.name}
                          <span className={NEW_LOOK ? "kit-group-title__count" : "font-mono text-slateish-500"}>
                            {group.documents.length}
                          </span>
                        </h3>
                        {group.documents.length === 0 ? (
                          // RULE: a type that exists in the register but has
                          // no document this caller can read gets an honest
                          // line, not a vanished heading. Only an admin's
                          // corpus-wide counts license the stronger claim
                          // that none exist at all.
                          <p className="text-sm text-slateish-500">
                            {vocabulary?.corpusWide
                              ? `There are no ${group.name} documents.`
                              : `None of the documents you can open is a ${group.name}.`}
                          </p>
                        ) : (
                          <ul className="virtual-list space-y-3">
                            {group.documents.map(card)}
                          </ul>
                        )}
                      </div>
                    ))}

                  {showAwaiting && awaiting.documents.length > 0 && (
                    <div key={awaiting.name}>
                      <h3
                        className={NEW_LOOK ? "kit-group-title kit-check" : "mb-2 flex items-baseline gap-2 text-xs font-semibold uppercase tracking-wider text-warn-500"}
                        aria-label={`${awaiting.name}, ${awaiting.documents.length} document(s)`}
                      >
                        {awaiting.name}
                        <span className={NEW_LOOK ? "kit-group-title__count" : "font-mono text-warn-500"}>
                          {awaiting.documents.length}
                        </span>
                      </h3>
                      <ul className="virtual-list space-y-3">
                        {awaiting.documents.map(card)}
                      </ul>
                    </div>
                  )}
                  {showNotInRegister && notInRegister.documents.length > 0 && (
                    <div key={notInRegister.name}>
                      <h3
                        className={NEW_LOOK ? "kit-group-title" : "mb-2 flex items-baseline gap-2 text-xs font-semibold uppercase tracking-wider text-slateish-400"}
                        aria-label={`${notInRegister.name}, ${notInRegister.documents.length} of the ${filtered.length} document(s) listed here`}
                      >
                        {notInRegister.name}
                        <span className={NEW_LOOK ? "kit-group-title__count" : "font-mono text-slateish-500"}>
                          {notInRegister.documents.length} of {filtered.length} listed
                        </span>
                      </h3>
                      <ul className="virtual-list space-y-3">
                        {notInRegister.documents.map(card)}
                      </ul>
                    </div>
                  )}
                  {totalMatching !== null && totalMatching > load.documents.length && (
                    <div className="flex items-center justify-between border-t border-ink-700 pt-4">
                      <p className="text-sm text-slateish-400">Showing {load.documents.length} of {totalMatching} documents.</p>
                      <Button variant="secondary" onClick={() => void loadMore()}>Load next 100</Button>
                    </div>
                  )}
                </>
              );
            })()}
          </div>
        )}
      </section>
  </>);

  return (
    <div className="aurora-field space-y-6">
      <div aria-hidden className="aurora-a" />
      <div aria-hidden className="aurora-b" />
      {desk ? null : <>
      <header>
        <h1 className="text-xl font-semibold text-slateish-200">Documents</h1>
        {/* ONE LEAD LINE in the new look (owner, 22 Dec 2026: two stacked sentences said the same job twice) */}
        {NEW_LOOK ? (
          <p data-testid="documents-summary" className="mt-1 text-base text-slateish-300">
            Upload contractor documents, standards and contracts. Each one is read so it can be searched and reviewed.
          </p>
        ) : (
          <p className="mt-1 text-sm text-slateish-400">
            Add documents to the library and check that each one was read.
          </p>
        )}
      </header>

      {NEW_LOOK ? (
        <>
          {uploader}
          {showCards && finder}
          <InfoFold title="What is being read now">{workerPanel}</InfoFold>
        </>
      ) : (
        <>
          {showCards && finder}
          {workerPanel}
          {uploader}
        </>
      )}

      {offers}
      </>}

      {!desk && noticeLine}
      {!desk && bulkBar}

      {desk && (
        <RegisterDesk initialSearch={initialSearch} visit={visit} isAdmin={isAdmin} onAvailable={onRegisterAvailable} onOpen={openFromRegister}
          onDetails={setRegisterDetails} onReview={onReviewDocument} onRole={(id, role) => roleSet([id], role)} refreshKey={registerRefresh}
          notice={noticeLine} adding={<>{uploader}<InfoFold title="What is being read now">{workerPanel}</InfoFold></>}
          onFile={openFile} pick={isAdmin ? { ids: selectedIds, onToggle: toggleSelected, keep: keepSelected, bar: bulkBar } : undefined} />
      )}
      {!desk && register !== "off" && (
        <section aria-label="Document register" className="space-y-3">
          {/* SAID ONCE (walk of 22 Dec 2026: "Document register / Register / Document cards" read as three headings): one small choice of
              how the same documents are shown; the section is named to a screen reader by its own label */}
          {register === "on" && (
            <div role="group" aria-label="Show the documents as" className="flex flex-wrap items-center gap-2" data-testid="documents-view-choice">
              <span className="text-sm text-slateish-300" aria-hidden="true">Show as</span>
              <Button size="sm" aria-pressed={view === "register"} onClick={() => setView("register")}>Table</Button>
              <Button size="sm" aria-pressed={view === "cards"} onClick={() => setView("cards")}>Cards</Button>
            </div>
          )}
          {view === "register" && (
            <RegisterTable
              onAvailable={onRegisterAvailable}
              onOpen={openFromRegister}
              onDetails={setRegisterDetails}
              onReview={onReviewDocument}
              refreshKey={registerRefresh}
            />
          )}
        </section>
      )}
      {registerDetails && (
        <Drawer title="Register record" onClose={() => setRegisterDetails(null)}>
          <RegisterRecordPanel documentId={registerDetails} onChanged={() => setRegisterRefresh((n) => n + 1)} />
        </Drawer>
      )}

      {showCards && cards}

      {drawer.kind === "chunks" && (
        <ChunkInspector doc={drawer.doc} onClose={() => setDrawer({ kind: "none" })} />
      )}
      {drawer.kind === "excluded" && (
        <ExcludedViewer doc={drawer.doc} onClose={() => setDrawer({ kind: "none" })} />
      )}
      {drawer.kind === "pages" && (
        <PageImageViewer doc={drawer.doc} onClose={() => setDrawer({ kind: "none" })} />
      )}
      {drawer.kind === "preview" && (
        // `wide` and `flush`: a PDF is rendered by the browser's own viewer,
        // which reflows to whatever width it is given, so the reading-width
        // panel the other drawers use made an A4 page postcard-sized. `flush`
        // hands the height to the preview, which fills it.
        <Drawer
          title={`Preview - ${drawer.doc.filename}`}
          size="wide"
          flush
          onClose={() => setDrawer({ kind: "none" })}
        >
          <DocumentPreview doc={drawer.doc} />
        </Drawer>
      )}
      {drawer.kind === "file" && (
        <Drawer title="This file" onClose={() => setDrawer({ kind: "none" })}>
          {noticeLine}
          <ul className="list-none p-0">
            <DocumentCard doc={drawer.doc} actions={actions} classification={classifications[drawer.doc.id]} types={vocabulary?.types ?? []}
              isAdmin={isAdmin} onConfirmType={confirmType} kinds={kinds} onConfirmKind={confirmKind} />
          </ul>
        </Drawer>
      )}
      {drawer.kind === "details" && (
        <Drawer title={`Details - ${drawer.doc.filename}`} onClose={() => setDrawer({ kind: "none" })}>
          <div className="flex flex-col gap-6">
            <DocumentTechnicalDetails doc={drawer.doc} />
            <DrawingPicturesPanel key={drawer.doc.id} doc={drawer.doc} isAdmin={isAdmin} />
            {isAdmin && (
              <RenameDocument
                key={drawer.doc.id}
                doc={drawer.doc}
                onRenamed={(name) => {
                  setDrawer((d) => (d.kind === "details" ? { ...d, doc: { ...d.doc, filename: name, display_name: name } } : d));
                  setRegisterRefresh((n) => n + 1);
                  void refresh();
                }}
              />
            )}
            <section aria-label="Edit details">
              <h4 className="mb-3 text-base font-semibold text-slateish-100">Edit details</h4>
              <MetadataEditorForDocument
                documentId={drawer.doc.id}
                canEdit={isAdmin}
                onSaved={() => { setRegisterRefresh((n) => n + 1); void refresh(); }}
              />
            </section>
          </div>
        </Drawer>
      )}
    </div>
  );
}

/** Load one document's classification, then let an administrator edit it.
 *
 *  Fetched here rather than carried on the list row: the list returns the few
 *  fields the cards show, and the editor needs the whole record so that a save
 *  - which REPLACES the record - does not clear the fields the list never
 *  carried. Saving a partial record would silently wipe `service`,
 *  `effective_date` and the rest.
 */
function MetadataEditorForDocument({
  documentId, canEdit, onSaved,
}: { documentId: string; canEdit: boolean; onSaved: () => void }) {
  const [record, setRecord] = useState<DocumentClassification | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoaded(false);
    void classification.ofDocument(documentId).then((result) => {
      if (cancelled) return;
      if (result.ok) setRecord(result.data);
      setLoaded(true);
    });
    return () => { cancelled = true; };
  }, [documentId]);

  if (!loaded) return <p className="text-sm text-slateish-300">Loading details…</p>;
  return (
    <MetadataEditor
      documentId={documentId}
      record={record}
      canEdit={canEdit}
      onSaved={(next) => { setRecord(next); onSaved(); }}
    />
  );
}

function FilterChip({
  label,
  count,
  on,
  onClick,
  amber,
}: {
  label: string;
  count?: number;
  on: boolean;
  onClick: () => void;
  amber?: boolean;
}) {
  return (
    // the shared kit's small button; its checked state is the kit's "on" look (owner, 27 Nov 2026: boxed and pill filters side by side)
    <Button
      size="sm"
      variant="secondary"
      role="checkbox"
      aria-checked={on}
      data-tone={amber ? "check" : undefined}
      onClick={onClick}
    >
      {label}
      {/* A COUNT ONLY WHEN COVERAGE ANSWERED. See TypeFilter.tsx: rendering 0
          for "we do not know" reads as "there are none of these". */}
      {count != null && <span className={NEW_LOOK ? "text-xs" : "font-mono text-xs text-slateish-300"}>{count}</span>}
    </Button>
  );
}
