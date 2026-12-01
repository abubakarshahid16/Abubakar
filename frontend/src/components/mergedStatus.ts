/**
 * WP008: what a combined file (several documents put together), or a document split from one, says on screen.
 *
 * Kept out of documentStatus.ts on purpose: that module is in the first load, and these lines are needed only on
 * the Documents and Ingestion screens, which load when opened (the first-load budget). The page viewer says its
 * one line itself (`PageImageViewer`).
 */
import type { DocumentRecord } from "../types/api";

const nf = new Intl.NumberFormat("en-GB");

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

/** WP008: the finished line of a combined file split into its documents, e.g. "Split into 12 documents". */
export function splitLine(doc: DocumentRecord): string {
  const total = doc.split?.parts_total;
  return total != null ? `Split into ${nf.format(total)} document${total === 1 ? "" : "s"}` : "Split into separate documents";
}
