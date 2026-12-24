/** WHEN THIS READER WAS LAST HERE (owner, 25 Dec 2026: a manager who opens the page every day must see at once what is new). Kept on this
 *  computer only, as one time and nothing else. A page opened again within half an hour is the same visit. */
const KEY = "dashboard-last-visit";
const SAME_VISIT = 30 * 60_000;

/** The time of the visit before this one, or null on the first; `now` is the server's clock. */
export function visit(now: string, store: Pick<Storage, "getItem" | "setItem"> = localStorage): string | null {
  try {
    const kept = JSON.parse(store.getItem(KEY) ?? "null") as { here?: string; before?: string | null } | null;
    const here = kept?.here && !Number.isNaN(Date.parse(kept.here)) ? kept.here : null;
    const before = here === null ? null : Date.parse(now) - Date.parse(here) > SAME_VISIT ? here : kept?.before ?? null;
    store.setItem(KEY, JSON.stringify({ here: now, before }));
    return before;
  } catch { return null; } // a browser that keeps nothing: the page then says what is new since yesterday
}

/** The happenings after the last visit. The server tells today's and yesterday's, so an older visit reads "since yesterday". */
export function sinceVisit<T extends { at: string }>(changes: readonly T[], before: string | null, yesterday: string): { rows: T[]; since: string | null } {
  if (before === null || before < yesterday) return { rows: [...changes], since: null };
  return { rows: changes.filter((c) => Date.parse(c.at) > Date.parse(before)), since: before };
}
