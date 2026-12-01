/**
 * How a document's state is presented.
 *
 * Kept apart from the components so the rules can be tested directly, because
 * these are the rules that have been got wrong repeatedly on the backend:
 *
 *  - a document is never called "ready" until embedding has finished
 *  - `no_searchable_content` is a WARNING, never a success, and always carries
 *    its reason
 *  - a low retrievable ratio is surfaced loudly, because the quality gate
 *    over-rejecting an unfamiliar layout is otherwise silent
 */
import type { DocumentRecord } from "../types/api";
import { NEW_LOOK } from "../look";

export type Tone = "neutral" | "progress" | "success" | "warning" | "danger";

export interface StatusPresentation {
  label: string;
  tone: Tone;
  /** true when the document can already answer questions */
  answerable: boolean;
}

const nf = new Intl.NumberFormat("en-GB");

export function presentStatus(doc: DocumentRecord): StatusPresentation {
  // WP008: a combined file being split into its documents is never shown as "ready": it still answers searches
  // until its documents are read in, so search has no gap, and the screen says what is happening to it.
  const split = doc.split;
  if (split && !split.finished && !split.offer && doc.status !== "split_into_parts") {
    return {
      label: `splitting into ${nf.format(split.parts_total)} documents (${nf.format(split.parts_done)} of ${nf.format(split.parts_total)} done)`,
      tone: "progress",
      answerable: doc.status === "ready" || doc.status === "partially_searchable",
    };
  }
  switch (doc.status) {
    case "queued":
      return { label: "queued", tone: "neutral", answerable: false };
    case "extracting":
      return { label: "extracting pages", tone: "progress", answerable: false };
    case "chunking":
      return { label: "chunking", tone: "progress", answerable: false };
    case "indexing_keyword":
      return { label: "building keyword index", tone: "progress", answerable: false };
    case "partially_searchable":
      if (doc.reading && doc.reading.unaccounted > 0) {
        return { label: doc.reading.line, tone: "warning", answerable: true };
      }
      return { label: "partially searchable", tone: "progress", answerable: true };
    case "ready":
      // ONE status, and never "ready" beside "2 awaiting OCR". The README makes
      // this an invariant: a partially-processed document must never read as
      // ready. The backend can reach status='ready' with scanned pages still
      // unread - recognition runs after the keyword index - so the screen
      // resolves the contradiction rather than displaying both halves of it.
      if (doc.needs_ocr_pages > doc.recognised_pages) {
        // #611: THE LIST CANNOT SAY THE OCR WORKER IS BUSY, so the label must
        // not either. "reading scanned pages" claimed work in progress on
        // documents whose worker was idle. What the record does say: the
        // document is finished and N pages are still waiting for OCR.
        const waiting = doc.needs_ocr_pages - doc.recognised_pages;
        return {
          // everyday words in the new look (H's gate on #1968): "read as a picture", the Dashboard's own words, not "OCR"
          label: NEW_LOOK
            ? `finished, ${nf.format(waiting)} page${waiting === 1 ? "" : "s"} waiting to be read as ${waiting === 1 ? "a picture" : "pictures"}`
            : `finished, ${nf.format(waiting)} page${waiting === 1 ? "" : "s"} waiting for OCR`,
          tone: "neutral",
          answerable: true,
        };
      }
      if (doc.reading) {
        return {
          label: `ready: ${doc.reading.line}`,
          tone: doc.reading.fully_read ? "success" : "neutral",
          answerable: true,
        };
      }
      return { label: "ready", tone: "success", answerable: true };
    case "no_searchable_content":
      // Finished, but nothing can be searched. Calling this a success would
      // tell an operator the document is usable when it answers nothing.
      return { label: "no searchable content", tone: "warning", answerable: false };
    case "split_into_parts":
      // WP008: a combined file, split into its documents. Nothing went wrong; each document is read in on its own.
      return {
        label: doc.split ? `split into ${nf.format(doc.split.parts_total)} documents` : "split into documents",
        tone: "neutral",
        answerable: false,
      };
    case "failed":
      return { label: "failed", tone: "danger", answerable: false };
    default:
      return { label: String(doc.status), tone: "neutral", answerable: false };
  }
}

/**
 * The progress line, e.g.
 *   "1,204 pages · 2,831 passages · keyword search ready · 340/2831 embedded"
 */
export function progressLine(doc: DocumentRecord): string {
  const parts: string[] = [];
  if (doc.page_count != null) {
    parts.push(`${nf.format(doc.page_count)} pages`);
  } else if (doc.pages_done > 0) {
    parts.push(`${nf.format(doc.pages_done)} pages so far`);
  }

  if (doc.chunk_count_total > 0) {
    // "passages", the word the Dashboard defines. This line said
    // "sections" while the same object was "chunks" on a button and
    // "passages" on the Dashboard - three names, one thing.
    parts.push(`${nf.format(doc.chunk_count)} passages`);
  }

  if (doc.status === "no_searchable_content") {
    parts.push("nothing searchable");
    return parts.join(" · ");
  }

  if (doc.status === "partially_searchable" || doc.status === "ready") {
    parts.push("keyword search ready");
  }

  if (doc.chunk_count > 0) {
    parts.push(
      doc.embedded_count >= doc.chunk_count
        ? `${nf.format(doc.chunk_count)} embedded`
        : `${nf.format(doc.embedded_count)}/${nf.format(doc.chunk_count)} embedded`,
    );
  }
  return parts.join(" · ");
}

/** The progress line in everyday words for the new look (H's audit 17: "passages", "embedded", "keyword search ready" are our words,
 *  not a reader's). The classic look keeps progressLine. */
export function plainProgressLine(doc: DocumentRecord): string {
  const parts: string[] = [];
  if (doc.page_count != null) parts.push(`${nf.format(doc.page_count)} page${doc.page_count === 1 ? "" : "s"}`);
  else if (doc.pages_done > 0) parts.push(`${nf.format(doc.pages_done)} pages read so far`);
  if (doc.status === "no_searchable_content") { parts.push("no readable text"); return parts.join(" · "); }
  if (doc.status === "partially_searchable" || doc.status === "ready") {
    if (doc.chunk_count > 0 && doc.embedded_count < doc.chunk_count) {
      parts.push(`searchable by words; search by meaning ${Math.round(embedProgress(doc) * 100)}% ready`);
    } else {
      parts.push("searchable by words and by meaning");
    }
  } else if (doc.chunk_count_total > 0 || doc.pages_done > 0) {
    parts.push("being read");
  }
  return parts.join(" · ");
}

export function embedProgress(doc: DocumentRecord): number {
  if (doc.chunk_count <= 0) return 0;
  return Math.min(1, doc.embedded_count / doc.chunk_count);
}

/** Excluded chunk rows - what search cannot see. */
export function excludedCount(doc: DocumentRecord): number {
  return Math.max(0, doc.chunk_count_total - doc.chunk_count);
}

export function retrievableRatio(doc: DocumentRecord): number | null {
  if (doc.chunk_count_total <= 0) return null;
  return doc.chunk_count / doc.chunk_count_total;
}

/** Below this, the gate is probably mishandling an unfamiliar layout. */
export const LOW_RETRIEVABLE_THRESHOLD = 0.6;

export function hasLowRetrievableRatio(doc: DocumentRecord): boolean {
  const ratio = retrievableRatio(doc);
  return ratio !== null && ratio < LOW_RETRIEVABLE_THRESHOLD;
}

export function formatAge(seconds: number | null): string {
  if (seconds == null) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${(seconds / 3600).toFixed(1)}h`;
}

/** WP008: the line a combined file, or one document split from it, carries on the Documents screen. Null otherwise. */
export function mergedLine(doc: DocumentRecord): string | null {
  const split = doc.split;
  if (split?.offer) {
    const total = nf.format(split.parts_total);
    const stopped = split.error
      ? `The split stopped: ${split.error}. The file is still searchable as one document. `
      : "";
    // after a stopped or failed split, the documents already made stay in the library: say so
    const added = split.parts_added;
    const kept = added > 0
      ? `${nf.format(added)} of its documents ${added === 1 ? "was" : "were"} already split off and stay in the library. `
      : "";
    return `${stopped}${kept}This file looks like ${total} documents put together. Split it into ${total} documents?`;
  }
  if (split) {
    const total = nf.format(split.parts_total);
    if (!split.finished) {
      const still = doc.status === "ready" || doc.status === "partially_searchable"
        ? " It still answers searches until they are ready." : "";
      return `This file holds ${total} documents. ${nf.format(split.parts_done)} of ${total} are split off so far.${still}`;
    }
    const held = split.parts_already_held;
    const elsewhere = split.parts_held_other_access ?? 0;
    return `This file held ${total} documents. ${nf.format(split.parts_added)} were added to the library`
      + (held > 0 ? `; ${nf.format(held)} ${held === 1 ? "was" : "were"} already there.` : ".")
      + (elsewhere > 0 ? ` ${nf.format(elsewhere)} ${elsewhere === 1 ? "is" : "are"} already held under other access: ask an administrator.` : "");
  }
  const from = doc.part_of;
  if (!from) return null;
  const line = `From the combined file ${from.parent_filename}, its pages ${nf.format(from.first_page)} to ${nf.format(from.last_page)}.`;
  return from.incomplete_note ? `${line} Some pages are missing: ${from.incomplete_note}.` : line;
}

/** WP008: where page n of a document split from a combined file sits in that file. Null for any other document. */
export function mergedPageLabel(doc: DocumentRecord, page: number): string | null {
  const from = doc.part_of;
  if (!from) return null;
  return `This is page ${nf.format(from.first_page + page - 1)} of the combined file ${from.parent_filename}.`;
}

/** WP008: the finished line of a combined file split into its documents, e.g. "Split into 12 documents". */
export function splitLine(doc: DocumentRecord): string {
  const total = doc.split?.parts_total;
  return total != null ? `Split into ${nf.format(total)} document${total === 1 ? "" : "s"}` : "Split into separate documents";
}
