/** When this person last looked at the assistant: kept in their own browser, a time and nothing else. A look within half an hour of the one before
 *  belongs to the same visit, so "new since" does not empty itself each time the panel is closed and opened. */
const SAME_VISIT = 30 * 60_000;

interface Kept { seen: number; since: number | null; opened: number }

/** `since`: the visit before this one, null when none is known here; `opened`: how often it was opened, so the questions shown change.
 *  `again`: the same opening, counted anew. */
export function visit(person: string, again = false, now = Date.now()): { since: string | null; opened: number } {
  const key = `assistant-visit.${person || "anyone"}`;
  try {
    const kept = JSON.parse(window.localStorage.getItem(key) ?? "null") as Kept | null;
    const known = kept && Number.isFinite(kept.seen) && kept.seen <= now ? kept : null;
    const next: Kept = { seen: now, since: known ? (now - known.seen > SAME_VISIT && !again ? known.seen : known.since) : null, opened: (known?.opened ?? -1) + (again ? 0 : 1) };
    window.localStorage.setItem(key, JSON.stringify(next));
    return { since: next.since === null ? null : new Date(next.since).toISOString(), opened: Math.max(0, next.opened) };
  } catch {
    return { since: null, opened: 0 }; // a browser that keeps nothing: the opening goes without this line
  }
}

/** "11:19", "yesterday 16:20", "22 Dec 16:20": as the person's own clock says it. */
export function said(since: string, now = new Date()): string {
  const at = new Date(since), time = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() - new Date(at.getFullYear(), at.getMonth(), at.getDate()).getTime()) / 86_400_000);
  return days === 0 ? time : days === 1 ? `yesterday ${time}` : `${at.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${time}`;
}

/** Three of the questions that fit: the page's first one stays, the others take turns from one opening to the next. */
export function inTurn(asks: readonly string[], opened: number, most = 3): string[] {
  const [head, ...rest] = asks;
  if (asks.length <= most) return [...asks];
  return [head, ...Array.from({ length: most - 1 }, (_, i) => rest[(opened * (most - 1) + i) % rest.length])];
}
