/** Which row of a list is open, kept with the browser's own history (walk of 28 Dec 2026: Back from an opened paper or letter left the page and lost
 *  the search). Opening a row makes ONE entry on top of the list's own; other rows, closing it and changing the list rewrite that entry. So Back
 *  goes from an open row to the list, and from a row already closed straight on, never to a press that does nothing. */
export interface OpenMark { list: string; open: string | null; pair?: string; top?: boolean; /** How the list was shown when the row was opened. */ from?: string }

export function markOf(list: string): OpenMark | null {
  const mark = (window.history.state as { openRow?: OpenMark } | null)?.openRow;
  return mark?.list === list ? mark : null;
}

const stateWith = (openRow: OpenMark) => ({ ...(window.history.state ?? {}), openRow });

/** Writes what is open into the history; `arrived`: the page was opened for this row, so Back goes to where the reader came from. */
export function writeOpen(list: string, open: string | null, { arrived = false, url, from }: { arrived?: boolean; url?: string; from?: string } = {}): OpenMark {
  const here = markOf(list) ?? { list, open: null };
  if (open === null || here.top || arrived || open === here.open) {
    const mark = { ...here, open, ...(from ? { from } : {}) };
    window.history.replaceState(stateWith(mark), "", url);
    return mark;
  }
  const pair = `${Date.now()}-${Math.random()}`;
  window.history.replaceState(stateWith({ ...here, pair, top: false }), "");
  const mark = { list, open, pair, top: true, ...(from ? { from } : {}) };
  window.history.pushState(stateWith(mark), "", url);
  return mark;
}

/** What a Back or Forward did, seen from the entry left: "same" list with another row (or none) open, or an "other" visit. A row that was
 *  closed already leaves nothing to undo, so Back goes on by itself. */
export function cameTo(list: string, left: OpenMark | null): { mark: OpenMark; same: boolean } | null {
  const mark = markOf(list);
  if (!mark) return null; // not this list's entry: the page itself decides
  const same = !!mark.pair && mark.pair === left?.pair;
  if (same && left.top && !mark.top && left.open === mark.open) window.history.back();
  return { mark, same };
}
