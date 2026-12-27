import { APP_NAME } from "./brand";
import type { ViewId } from "./components/Shell";

/** Order 95 piece 3 / order 104: the review inbox (/review/inbox) stays off
 *  the landing page until the owner's click-through says yes. Flipping this
 *  to true makes the inbox what /review opens. */
export const INBOX_IS_DEFAULT = false;

/** The record segment that opens the inbox under /review. */
export const INBOX_RECORD = "inbox";

export type AppRoute =
  | { kind: "view"; view: ViewId; recordId?: string; panel?: string }
  | { kind: "forbidden"; path: string };

/** #967 PR 3: the pages a record of a view keeps behind links, as a third
 *  path segment (`/review/<run>/findings`). Only a view listed here takes
 *  one, and only the panels it names: any other three-part path stays
 *  "forbidden", as every over-deep path always was. */
export const PANELS: Partial<Record<ViewId, readonly string[]>> = {
  // Order 95 piece 2: "cards" is the card view (its own address now that the
  // new comment sheet is the default) and "crs-sheet" the new comment sheet
  // (an alias while it is the default); see CRS_SHEET_IS_DEFAULT.
  // "crs" was already taken: it is the card view's Comment Resolution Sheet
  // page behind the scenes (#967 PR 3), so the new sheet cannot share it.
  // "how" (order 95 piece 5): the audit page "How this was reviewed" - a
  // page of its own (`HowReviewedView`), not a Behind-the-scenes panel.
  // "workspace" (workspace v2): the one-screen review workspace. Its own
  // address always opens it, whichever value WORKSPACE_IS_DEFAULT has.
  review: ["cards", "crs-sheet", "findings", "standards", "steps", "numbers", "crs", "how", "workspace", "rules", "agent"],
};

/**
 * THE OWNER'S SWITCH (order 95 piece 2, Part of #967). Which screen
 * `/review/<run>` opens:
 *   false - the current card view (the review screen people use today);
 *           the new comment sheet is at `/review/<run>/crs-sheet`.
 *   true  - the new comment sheet; the card view stays at `/review/<run>/cards`.
 * Both explicit addresses always work, whichever value this has. Every link
 * between the two screens reads it through `reviewScreenFor` /
 * `panelForReviewScreen`, so this one line is the whole switch.
 *
 * Now true: the owner clicked through the new sheet and approved making it
 * the default review screen on 18 Oct 2026 (order 115). `/review/<run>/cards`
 * keeps the old card view (and its behind-the-scenes pages, the old "crs"
 * page among them, keep their addresses). Set it back to false only on the
 * owner's word.
 *
 * Since 19 Oct 2026 (WORKSPACE_IS_DEFAULT below) the App no longer shows
 * either old screen: their addresses open the workspace. Old pieces still
 * build their links through this pair until the clean-up removes them.
 */
export const CRS_SHEET_IS_DEFAULT = true;

/**
 * THE WORKSPACE (workspace v2, planner team). True: the owner replaced the
 * old review design permanently on 19 Oct 2026 (written order, 19:50 PKT).
 * Every review address opens the one-screen review workspace
 * (`components/review/workspace`); there is no "Try new design" switch any
 * more, and the old screens' addresses (`/review/<run>/cards`,
 * `/crs-sheet`, `/findings`, ..., and `/review/inbox`) lead into the
 * workspace through `workspaceRoute.reviewPageFor`, so old bookmarks still
 * work. `/review/<run>/workspace` keeps working too. The old components stay
 * in the tree, unreachable, until a later clean-up removes them.
 */
export const WORKSPACE_IS_DEFAULT = true;

/** The third path segment that always opens each review screen. */
export const REVIEW_SCREEN_PANELS = { cards: "cards", crsSheet: "crs-sheet" } as const;

export type ReviewScreen = keyof typeof REVIEW_SCREEN_PANELS;

/** What `/review/<run>[/<panel>]` shows: one of the two screens, and for the
 *  card view the behind-the-scenes page, if any. `panel` must already be
 *  one `parseRoute` accepted. */
export function reviewScreenFor(
  panel: string | undefined, crsSheetIsDefault: boolean = CRS_SHEET_IS_DEFAULT,
): { screen: "cards"; panel?: string } | { screen: "crsSheet" } {
  if (!panel) return crsSheetIsDefault ? { screen: "crsSheet" } : { screen: "cards" };
  if (panel === REVIEW_SCREEN_PANELS.crsSheet) return { screen: "crsSheet" };
  if (panel === REVIEW_SCREEN_PANELS.cards) return { screen: "cards" };
  return { screen: "cards", panel };
}

/** The panel to link to for a screen: none (plain `/review/<run>`) for the
 *  default one, its own segment for the other. */
export function panelForReviewScreen(
  screen: ReviewScreen, crsSheetIsDefault: boolean = CRS_SHEET_IS_DEFAULT,
): string | undefined {
  const isDefault = (screen === "crsSheet") === crsSheetIsDefault;
  return isDefault ? undefined : REVIEW_SCREEN_PANELS[screen];
}

const titles: Record<ViewId, string> = {
  dashboard: "Dashboard",
  documents: "Documents",
  chat: "Chat",
  analysis: "Analysis Hub",
  reports: "CRS & Reports",
  deliverables: "Deliverables and timeline",
  ingestion: "Files being read",
  admin: "Administration",
  standards: "Standards Library",
  review: "AI Submittal Review",
  technicalQueries: "Technical Queries and CFCs",
};

/** Every view the app can open, derived from `titles` - a `Record<ViewId, ...>`,
 *  so the compiler refuses a ViewId without an entry. A hand-kept second list
 *  once omitted "standards", and a refresh on /standards said "This address
 *  cannot be opened" (audit 2026-09-30). */
const ROUTABLE_VIEWS: ReadonlySet<string> = new Set(Object.keys(titles));

export function isRoutableView(view: string): view is ViewId {
  return ROUTABLE_VIEWS.has(view);
}

/** The letters' list on the page of the questions (owner, 25 Dec 2026: a third type there). */
export const LETTERS = "?kind=LETTER";
/** One letter, opened in that list. */
export const letterSearch = (letter: string): string => `${LETTERS}&letter=${encodeURIComponent(letter)}`;
export const letterAsked = (search: string): string | null => new URLSearchParams(search).get("letter");
/** The late ones first, as the Dashboard counts them. */
export const asksLate = (search: string): boolean => new URLSearchParams(search).get("show") === "overdue";
export const asksLetters = (search: string): boolean => new URLSearchParams(search).get("kind")?.toUpperCase() === "LETTER";

/** The project in 3D, a page of its own under the Dashboard: `/dashboard/3d`. */
export const VIEW_3D = "3d";

export function titleForView(view: ViewId, search = ""): string {
  return `${view === "technicalQueries" && asksLetters(search) ? "Letters" : titles[view]} · ${APP_NAME}`;
}

export function parseRoute(pathname: string): AppRoute {
  const parts = pathname.split("/").filter(Boolean).map((part) => {
    try {
      return decodeURIComponent(part);
    } catch {
      return part;
    }
  });
  if (parts.length === 0) return { kind: "view", view: "dashboard" }; // the bare address: a manager begins with how the project stands
  const view = parts[0] as ViewId;
  if (!isRoutableView(view)) {
    return { kind: "forbidden", path: pathname };
  }
  if (parts.length > 3 || (parts.length >= 2 && !parts[1])) {
    return { kind: "forbidden", path: pathname };
  }
  if (parts.length === 3 && !(PANELS[view] ?? []).includes(parts[2])) {
    return { kind: "forbidden", path: pathname };
  }
  return { kind: "view", view, recordId: parts[1], ...(parts[2] ? { panel: parts[2] } : {}) };
}

export function pathForView(view: ViewId, recordId?: string, panel?: string): string {
  if (!recordId) return `/${view}`;
  const base = `/${view}/${encodeURIComponent(recordId)}`;
  return panel ? `${base}/${encodeURIComponent(panel)}` : base;
}
