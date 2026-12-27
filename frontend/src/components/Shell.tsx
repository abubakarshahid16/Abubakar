/**
 * Application shell: sidebar, Sunday POC navigation, and the connection banner.
 *
 * Documents, Chat and Dashboard are built. Ingestion is listed but visibly
 * marked, so the navigation never implies capability that does not exist.
 */
import { APP_LINE, APP_NAME } from "../brand";
import { useCallback, useEffect, useRef, useState } from "react";

import { api, type Health } from "../api/client";
import { claudeConnection, type ClaudeConnection } from "../api/claudeConnection";
import type { AuthStatus } from "../types/api";
import { NEW_LOOK } from "../look";
import { useSidebarLayout, SIDEBAR_MIN, SIDEBAR_MAX, clampWidth } from "../layout/layoutPrefs";
import { MenuAccount } from "./MenuAccount";
import { InfoFold, NavIcon } from "./look/LookParts";
import { RunningLine } from "./RunningState";
import { LettersOpen } from "./letters/LettersOpen";
import { asksLetters, LETTERS } from "../routing";

export type ViewId =
  | "documents"
  | "chat"
  | "analysis"
  | "ingestion"
  | "dashboard"
  | "reports"
  | "deliverables"
  | "admin"
  | "standards"
  | "review"
  | "technicalQueries";

export type ThemeMode = "dark" | "light";
export type DensityMode = "comfortable" | "compact";

interface NavItem {
  id: ViewId;
  label: string;
  hint: string;
  built: boolean;
  /** The list of the page this entry opens, where a page has an entry for one of its lists. */
  search?: string;
}

export const NAV: NavItem[] = [
  { id: "dashboard", label: "Dashboard", hint: "Overview of your work", built: true },
  { id: "review", label: "AI Submittal Review", hint: "Review a contractor document", built: true },
  { id: "documents", label: "Documents", hint: "Add and open documents", built: true },
  { id: "standards", label: "Standards Library", hint: "The standards we hold", built: true },
  { id: "analysis", label: "Analysis Hub", hint: "Compare and summarise documents", built: true },
  { id: "chat", label: "Chat", hint: "Ask anything, with sources", built: true },
  { id: "reports", label: "CRS & Reports", hint: "Comment sheets (CRS) and reports", built: true },
  { id: "deliverables", label: "Deliverables", hint: "Items due from contractors", built: true },
  { id: "ingestion", label: "Files being read", hint: "What the app is reading now, and what waits", built: true },
  { id: "technicalQueries", label: "Technical Queries and CFCs", hint: "Email questions and approvals", built: true },
];

/** THE LETTERS HAVE A LINE OF THEIR OWN (owner, 25 Dec 2026: "when I opened the app I can't see letters"). They stand on the page of the
 *  questions, where a small switch at the top was all that led to them. Not in NAV: the owner's menu items stay as they are. */
export const LETTERS_NAV: NavItem = { id: "technicalQueries", label: "Letters", hint: "Letters from and to the contractor, and which still need a reply", built: true, search: LETTERS };

/** The one role name that means "may administer". `admin` is a CAPABILITY and
 *  not a discipline: it is a row in `roles` like any other, which is why
 *  `Me.roles` can carry both `IT` and `admin` for the same person. The backend
 *  says the same thing in `backend/app/admin.py` (`ADMIN_ROLE`). */
export const ADMIN_CAPABILITY = "admin";

/** The admin entry, kept out of NAV so that the six entries every reader gets
 *  stay a plain constant and the conditional one is impossible to render by
 *  accident. */
export const ADMIN_NAV: NavItem = {
  id: "admin",
  label: "Administration",
  hint: "Users, disciplines, access",
  built: true,
};

/**
 * Whether the caller holds the admin capability, ACCORDING TO THE API.
 *
 * The only input is the body of `/api/auth/me` - `Me.roles`, which is the one
 * field in the identity contract that carries this. Nothing here is inferred
 * from an email address, a display name, or anything else the client could
 * decide for itself.
 *
 * `null` (the answer has not arrived, or the backend could not be reached) is
 * NOT admin. An unanswered question is not a yes.
 *
 * The `required: false` case is a yes, and deliberately so: under
 * `AUTH_MODE=disabled` the backend's own `admin.current_admin` lets an
 * unidentified caller through, because under that mode every caller already
 * reads every document. A UI stricter than the routes it fronts would hide a
 * screen that the server is willing to serve, which is the exact defect this
 * change exists to remove. It is still the API's answer, not a guess: the
 * deployment said authentication is off.
 */
export function hasAdminCapability(auth: AuthStatus | null | undefined): boolean {
  if (!auth) return false;
  if (!auth.required) return true;
  return (auth.user?.roles ?? []).includes(ADMIN_CAPABILITY);
}

/** The navigation this caller gets. The admin entry is APPENDED, never
 *  disabled and never hidden with a class - a non-admin's DOM does not
 *  contain it at all, so there is nothing to un-hide with a devtools edit. */
export function navFor(auth: AuthStatus | null | undefined): NavItem[] {
  // Technical Queries is switched off by default on the server (`/api/auth/me` says `technical_queries`): no entry in the DOM then.
  const base = auth?.technical_queries === true ? NAV.flatMap((item) => (item.id === "technicalQueries" ? [item, LETTERS_NAV] : [item])) : NAV.filter((item) => item.id !== "technicalQueries");
  return hasAdminCapability(auth) ? [...base, ADMIN_NAV] : base;
}

export type Connection =
  | { state: "connecting" }
  | { state: "online"; health: Health; at: number }
  | { state: "offline"; since: number; lastHealth: Health | null };

/** How soon a single failed poll is re-checked before anything is declared. */
export const CONFIRM_OFFLINE_MS = 1500;

/** The health check runs this often while the tab is visible (#654). It was
 *  5 s, and kept running in a hidden tab: 4 calls in 20 s, forever, against a
 *  PC with little spare memory and one server worker. #1070: 15 s was still
 *  16 calls in 4 minutes on an idle screen; once a minute is the pace now,
 *  and the moment the tab is shown again is always a fresh look. */
export const HEALTH_POLL_MS = 60000;

/** The interval in use. VITE_HEALTH_POLL_MS exists so tests need not wait out 15 s. */
function pollInterval(): number {
  const raw = Number(import.meta.env.VITE_HEALTH_POLL_MS);
  return Number.isFinite(raw) && raw > 0 ? raw : HEALTH_POLL_MS;
}

/** Consecutive failed polls double the wait, up to this. */
export const HEALTH_MAX_BACKOFF_MS = 60000;

/** The wait before the next poll after `failures` polls in a row failed. */
export function healthDelay(base: number, failures: number): number {
  return Math.min(base * 2 ** Math.max(0, failures), HEALTH_MAX_BACKOFF_MS);
}

function tabHidden(): boolean {
  return typeof document !== "undefined" && document.visibilityState === "hidden";
}

/** Polls health. Exposed so screens can react to the backend going away.
 *
 * ONE FAILED POLL IS NOT AN OUTAGE. Going offline hands the whole screen to
 * the disconnected banner (App.tsx), which unmounts the view - a chat lost its
 * transcript and every card replayed its entrance animation when the next poll
 * succeeded. A single dropped request (a proxy hiccup, a request that lost a
 * race with a busy server) therefore blinked the entire app. From online, a
 * failure is now re-checked after CONFIRM_OFFLINE_MS and the screen is handed
 * over only if that check fails too. From "connecting" nothing is on screen to
 * lose, so the first failure still reports offline at once.
 *
 * Only an unreachable backend (`disconnected`) counts. A health route that
 * ANSWERED with an error proves the server is running, and "The backend is not
 * running" would be false; the last good health is kept instead.
 *
 * Responses are applied in order of REQUEST: a slow poll that resolves after a
 * newer one must not overwrite it.
 *
 * THE POLLER IS ONE, AND IT IS POLITE (#654). It runs every HEALTH_POLL_MS
 * while the tab is visible, makes NO call while the tab is hidden (the Page
 * Visibility API), checks once the moment the tab is shown again, and backs
 * off (doubling, to HEALTH_MAX_BACKOFF_MS) while the backend does not answer;
 * the first good answer returns it to the normal pace. The badge, the screens
 * and the reconnect banner all read this one connection (App.tsx).
 */
export function useConnection(intervalMs = pollInterval()) {
  const [connection, setConnection] = useState<Connection>({ state: "connecting" });
  const lastHealth = useRef<Health | null>(null);
  const state = useRef<Connection["state"]>("connecting");
  const issued = useRef(0);
  const applied = useRef(0);
  const confirmTimer = useRef<number | null>(null);

  // Consecutive polls that could not reach the backend.
  const strikes = useRef(0);
  // Consecutive polls that did not succeed for any reason: the back-off.
  const failures = useRef(0);

  const check = useCallback(async (): Promise<void> => {
    const seq = ++issued.current;
    const result = await api.health();
    if (seq < applied.current) return; // a newer poll already answered
    applied.current = seq;
    failures.current = result.ok ? 0 : failures.current + 1;
    if (result.ok) {
      strikes.current = 0;
      if (confirmTimer.current !== null) {
        window.clearTimeout(confirmTimer.current);
        confirmTimer.current = null;
      }
      lastHealth.current = result.data;
      state.current = "online";
      setConnection({ state: "online", health: result.data, at: Date.now() });
      return;
    }
    if (state.current === "online") {
      if (!result.disconnected) return; // it answered: it is running
      strikes.current += 1;
      if (strikes.current < 2) {
        if (confirmTimer.current === null) {
          confirmTimer.current = window.setTimeout(() => {
            confirmTimer.current = null;
            void check();
          }, CONFIRM_OFFLINE_MS);
        }
        return;
      }
    }
    state.current = "offline";
    setConnection((prev) => ({
      state: "offline",
      since: prev.state === "offline" ? prev.since : Date.now(),
      lastHealth: lastHealth.current,
    }));
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: number | null = null;

    const stop = () => {
      if (timer !== null) {
        window.clearTimeout(timer);
        timer = null;
      }
    };
    // One timer at a time. A hidden tab schedules nothing at all; the
    // visibilitychange handler below starts the cycle again.
    const schedule = () => {
      stop();
      if (cancelled || tabHidden()) return;
      timer = window.setTimeout(() => {
        timer = null;
        void poll();
      }, healthDelay(intervalMs, failures.current));
    };
    const poll = async () => {
      if (cancelled || tabHidden()) return;
      await check();
      schedule();
    };
    const onVisibility = () => {
      if (tabHidden()) {
        stop();
      } else {
        stop();
        void poll();           // shown again: look at once, then keep the pace
      }
    };

    void poll();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
      if (confirmTimer.current !== null) window.clearTimeout(confirmTimer.current);
    };
  }, [check, intervalMs]);

  return { connection, recheck: check };
}

export function ConnectionBadge({ connection }: { connection: Connection }) {
  if (connection.state === "connecting") {
    return (
      <span className="flex items-center gap-2 text-xs text-slateish-400">
        <span aria-hidden className="h-2 w-2 rounded-full bg-slateish-400" />
        Connecting…
      </span>
    );
  }
  if (connection.state === "offline") {
    return (
      <span
        className="flex items-center gap-2 text-xs font-medium text-warn-500"
        role="status"
        aria-live="assertive"
      >
        <span aria-hidden className="h-2 w-2 rounded-full bg-warn-500" />
        Not answering
      </span>
    );
  }
  const worker = connection.health.ingestion;
  // Only when nothing is being worked on. A document mid-embed is work, not a
  // fault, and this badge claimed otherwise on a healthy 1,400-page ingest.
  //
  // `busy` is a BOOLEAN from health, where current_document used to be a
  // document id. Health is unauthenticated, so it may say that work is
  // happening and must never say which document it is.
  if (worker.stalled && !worker.busy) {
    return (
      <span
        className="flex items-center gap-2 text-xs font-medium text-danger-500"
        role="status"
        aria-live="assertive"
      >
        <span aria-hidden className="h-2 w-2 rounded-full bg-danger-500" />
        Queue not moving
      </span>
    );
  }
  return (
    <span className="flex items-center gap-2 text-xs text-signal-400">
      <span aria-hidden className="h-2 w-2 rounded-full bg-signal-500" />
      Connected
    </span>
  );
}

export function Shell({
  view,
  search = "",
  onNavigate,
  connection,
  identity,
  auth,
  theme,
  onThemeChange,
  navExtra,
  children,
}: {
  view: ViewId;
  /** The address's own list ("?kind=LETTER"): it says which of a page's two menu entries is the one open. */
  search?: string;
  onNavigate: (v: ViewId, recordId?: string, panel?: string, search?: string) => void;
  connection: Connection;
  /** Who is signed in, or a quiet note that authentication is off. Optional
   *  so every existing test that renders the Shell keeps working unchanged. */
  identity?: React.ReactNode;
  /** The body of `/api/auth/me`, verbatim. This is what decides whether the
   *  administration entry exists; see `hasAdminCapability`. Optional and
   *  defaulting to "not admin", so a caller that has not been taught about it
   *  gets the six-entry navigation rather than an accidental admin link. */
  auth?: AuthStatus | null;
  theme: ThemeMode;
  onThemeChange: (theme: ThemeMode) => void;
  /** Screen-specific navigation under the main list - the Chat screen's
   *  recent chats. Optional: every other screen has none. */
  navExtra?: React.ReactNode;
  children: React.ReactNode;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  // CHAT FILLS THE WINDOW (owner, W19): on the Chat screen the app is exactly one window tall, the page never scrolls, and the menu can be
  // folded away or dragged wider. Every other screen keeps the scrolling page.
  const fill = view === "chat";
  const side = useSidebarLayout();
  const sideShown = !fill || side.open;
  const online = connection.state === "online";
  // THE AI IN THE MENU (walk W2, 17 Dec 2026): every AI step runs on the Claude app, so the menu says whether the app is connected,
  // from the same status the chat and review screens show; the local model's name is technical detail for an administrator only
  const [claudeSeen, setClaudeSeen] = useState<ClaudeConnection | null>(null);
  useEffect(() => {
    if (!online) return;
    let live = true;
    const ask = () => void claudeConnection.get().then((r) => { if (live) setClaudeSeen(r.ok ? r.data : null); });
    ask();
    const t = setInterval(ask, 30_000);
    return () => { live = false; clearInterval(t); };
  }, [online]);
  const [density, setDensity] = useState<DensityMode>(() => {
    try { return localStorage.getItem("rag-intelligence-density") === "compact" ? "compact" : "comfortable"; }
    catch { return "comfortable"; }
  });
  const items = navFor(auth);
  useEffect(() => {
    document.documentElement.setAttribute("data-density", density);
    try { localStorage.setItem("rag-intelligence-density", density); } catch { /* memory-only fallback */ }
  }, [density]);

  const foot = (
    <>
      {/* Identity sits ABOVE the connection badge on purpose: "who am I"
          and "is the backend up" are different questions and a reader
          must not have to disentangle one from the other. */}
      {identity && <div className={NEW_LOOK ? "mb-2" : "mb-3"}>{identity}</div>}
      {/* THE FOOT IS SMALL (owner, 25 Dec 2026: the menu had its own scroll bar and the Dark/Light switch was cut): one line each */}
      <div className={NEW_LOOK ? "flex flex-wrap items-center gap-x-3 gap-y-0.5" : ""}>
      <ConnectionBadge connection={connection} />
      {/* The answer model's exact name and version used to sit here,
          read from /api/health - which is unauthenticated, so it was
          fingerprinting material available with no login. Health now says
          only WHETHER a model is configured. The name is on the Dashboard,
          which reads /api/metrics. That endpoint was described as
          "scoped" here and in four other places while it was not:
          it resolved an access scope and discarded it, so every
          caller saw the whole corpus. Scoped as of the commit that
          corrected this comment. */}
      {connection.state === "online" && (
        <p className={`${NEW_LOOK ? "" : "mt-1.5 "}text-xs text-slateish-500`} data-testid="menu-ai-status">
          {claudeSeen === null || !claudeSeen.enabled
            ? "AI: on"
            : claudeSeen.connected ? "AI: connected" : "AI: waiting for the AI"}
        </p>
      )}
      <RunningLine on={online && hasAdminCapability(auth)} />
      </div>
      <div className={NEW_LOOK ? "mt-2" : "mt-4"}>
        <ThemeToggle theme={theme} onChange={onThemeChange} />
      </div>
      {NEW_LOOK || fill ? (
        <InfoFold title="About this app" className={`${NEW_LOOK ? "mt-2" : "mt-4"} text-xs`}>
          <PrivacyLine />
          <dl className="mt-3 space-y-1 text-xs text-slateish-400">
            <div><dt className="inline font-semibold text-slateish-300">Documents: </dt><dd className="inline">kept on this computer.</dd></div>
            <div><dt className="inline font-semibold text-slateish-300">Market prices: </dt><dd className="inline">example figures only, until you search for real ones.</dd></div>
            <div><dt className="inline font-semibold text-slateish-300">Reports: </dt><dd className="inline">saved as a PDF that does not change later.</dd></div>
          </dl>
          <div className="mt-3 flex items-center gap-2 text-xs text-slateish-400" aria-label="Density">
            <span>Text spacing</span>
            <button type="button" aria-pressed={density === "comfortable"} onClick={() => setDensity("comfortable")} className="min-h-11 rounded-[var(--radius-xs)] border border-ink-600 px-2 py-1">Comfortable</button>
            <button type="button" aria-pressed={density === "compact"} onClick={() => setDensity("compact")} className="min-h-11 rounded-[var(--radius-xs)] border border-ink-600 px-2 py-1">Compact</button>
          </div>
        </InfoFold>
      ) : (
        <>
      <div className="mt-3 flex items-center gap-2 text-xs text-slateish-400" aria-label="Density">
        <span>Density</span>
        <button type="button" aria-pressed={density === "comfortable"} onClick={() => setDensity("comfortable")} className="min-h-11 rounded-[var(--radius-xs)] border border-ink-600 px-2 py-1">Comfortable</button>
        <button type="button" aria-pressed={density === "compact"} onClick={() => setDensity("compact")} className="min-h-11 rounded-[var(--radius-xs)] border border-ink-600 px-2 py-1">Compact</button>
      </div>
      {/* THREE STANDING FACTS ABOUT THE DEPLOYMENT, not live status - which
          is why they are quieter than the connection badge above and why
          the amber one is the only coloured word. They earn their place:
          each is a question a client asks in the first minute, and the
          middle one is the answer nobody volunteers unprompted. */}
      <dl className="mt-4 space-y-1 text-xs text-slateish-500">
        <div className="flex items-baseline justify-between gap-2">
          <dt>Documents</dt>
          <dd className="text-slateish-400">on this machine</dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt>Market data</dt>
          <dd className="text-warn-500">sample only until searched</dd>
        </div>
        <div className="flex items-baseline justify-between gap-2">
          <dt>Reports</dt>
          <dd className="text-slateish-400">frozen PDF</dd>
        </div>
      </dl>
        </>
      )}
    </>
  );

  return (
    <div className={`density-${density} flex flex-col bg-ink-900 min-[48rem]:flex-row ${fill ? "min-[48rem]:h-dvh min-[48rem]:overflow-hidden" : ""}`} data-fill={fill ? "true" : undefined}>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-[var(--radius-sm)] focus:bg-ink-700 focus:px-3 focus:py-2 focus:text-slateish-200 focus:shadow-[var(--shadow-floating)]"
      >
        Skip to content
      </a>

      <header className="flex items-center justify-between border-b border-ink-700 px-4 py-3 min-[48rem]:hidden">
        <span className="font-semibold tracking-wide text-slateish-200">{APP_NAME}</span>
        <div className="flex items-center gap-2">
          <ThemeToggle theme={theme} onChange={onThemeChange} compact />
          <button
            type="button"
            aria-expanded={menuOpen}
            aria-controls="sidebar-nav"
            onClick={() => setMenuOpen((o) => !o)}
            className="rounded-[var(--radius-sm)] border border-ink-600 px-3 py-1 text-sm text-slateish-300 motion-safe:transition-colors hover:border-signal-500/50"
          >
            {menuOpen ? "Close" : "Menu"}
          </button>
        </div>
      </header>

      <nav
        id="sidebar-nav"
        aria-label="Main"
        // THE MENU FILLS THE WINDOW'S HEIGHT (owner's 03:30 list, G: it stopped part way down and left a light strip under it); a long
        // menu (Chat's saved chats) scrolls inside it. The new look only; the classic look keeps its own.
        style={fill ? ({ "--side-w": `${side.width}px` } as React.CSSProperties) : undefined}
        className={`${menuOpen ? "flex" : "hidden"} w-full shrink-0 flex-col border-b border-ink-700 bg-ink-850 shadow-[var(--shadow-raised)] ${sideShown ? "min-[48rem]:flex" : "min-[48rem]:hidden"} ${fill ? "tight-targets-md min-[48rem]:relative min-[48rem]:w-[var(--side-w)] min-[48rem]:h-full min-[48rem]:min-h-0 min-[48rem]:overflow-y-auto" : NEW_LOOK ? "min-[48rem]:w-72 min-[48rem]:h-screen min-[48rem]:overflow-y-auto min-[48rem]:self-start min-[48rem]:sticky min-[48rem]:top-0" : "min-[48rem]:w-64 min-[48rem]:self-start min-[48rem]:sticky min-[48rem]:top-0"} min-[48rem]:shrink-0 min-[48rem]:border-b-0 min-[48rem]:border-r`}
      >
        {fill && (
          <>
            <button
              type="button"
              onClick={() => side.setOpen(false)}
              aria-label="Hide the menu"
              aria-expanded="true"
              aria-controls="sidebar-nav"
              className="absolute end-1 top-1 z-10 hidden min-w-6 rounded-[var(--radius-sm)] px-1.5 py-0.5 text-xs text-slateish-400 hover:bg-ink-800 hover:text-slateish-100 min-[48rem]:block"
            >
              «
            </button>
            <SidebarHandle width={side.width} onWidth={side.setWidth} />
          </>
        )}
        {/* THE HEADER PAYS FOR ITSELF IN NAV SPACE. At text-lg the product name
            wrapped to two lines in a 256px rail, and with the tagline and a
            bordered box beneath it the sidebar spent ~200px before the first
            nav item. Set on two deliberate lines at text-base it reads as a
            name rather than a wrap, and the privacy line - which is the
            product's single best argument and stays - is a sentence rather
            than a boxed callout. */}
        <div className="menu-name hidden px-4 pb-3 pt-5 min-[48rem]:block">
          {/* ONE TEXT NODE. A <br/> here set the name on two tidy lines and
              split it into two nodes, so `getByText("Sanad")`
              stopped finding it - and a screen reader stopped hearing one
              name. It wraps on its own at this size; the wrap is cosmetic and
              the string must stay whole. */}
          <span className="block text-xl font-semibold leading-tight tracking-tight text-slateish-100">
            {APP_NAME}
          </span>
          <span className="menu-name__line mt-1 block text-xs leading-snug text-slateish-400">
            {APP_LINE}
          </span>
          {!NEW_LOOK && !fill && <PrivacyLine />}
        </div>

        {/* ADMINISTRATION IS A DIFFERENT KIND OF THING and is separated by a
            rule. In one flat list "Users, disciplines, access" read as a
            seventh place to do work, when it is the place to decide who may do
            work anywhere else. A non-admin simply has no seventh entry, so
            there is no gap where something was removed. */}
        <ul className="menu-list space-y-0.5 px-3 pb-4">
          {items.map((item, i) => {
            const active = item.id === view && (item.id !== "technicalQueries" || (item.search === LETTERS) === asksLetters(search));
            const startsAdmin = item.id === "admin" && i > 0;
            // A RULE, NOT A HEADING. The first version put an "ADMINISTRATION"
            // label above an item already labelled "Administration", so the
            // word appeared twice in a row and read as a rendering fault. The
            // separator alone carries the meaning - this is a different kind
            // of destination - and the item names itself.
            return (
              <li key={item.label} className={startsAdmin ? "menu-rule mt-3 border-t border-ink-700 pt-3" : ""}>
                <button
                  type="button"
                  aria-current={active ? "page" : undefined}
                  aria-disabled={!item.built}
                  onClick={() => {
                    if (item.search) onNavigate(item.id, undefined, undefined, item.search); else onNavigate(item.id);
                    setMenuOpen(false);
                  }}
                  title={NEW_LOOK ? item.hint : undefined}
                  className={[
                    NEW_LOOK
                      ? "menu-item relative flex min-h-11 w-full items-center justify-between overflow-hidden rounded-[var(--radius-sm)] px-3 py-2 text-left text-[0.95rem] font-medium motion-safe:transition-colors"
                      : "relative flex w-full items-center justify-between overflow-hidden rounded-[var(--radius-sm)] px-3 py-1.5 text-left text-sm motion-safe:transition-colors",
                    active
                      ? "bg-signal-500/10 text-slateish-100 shadow-[var(--shadow-resting)] before:absolute before:inset-y-1 before:left-0 before:w-[3px] before:rounded-full before:bg-signal-500 before:content-['']"
                      : "text-slateish-300 hover:bg-ink-800",
                    item.built ? "" : "opacity-70",
                  ].join(" ")}
                >
                  {NEW_LOOK ? (
                    <span className="flex min-w-0 items-center gap-3">
                      <NavIcon id={item.search === LETTERS ? "letters" : item.id} />
                      <span className="leading-snug">{item.label}</span>
                    </span>
                  ) : (
                  <span className="min-w-0">
                    <span className="block leading-snug">{item.label}</span>
                    {/* The hint is orientation, not a label: it teaches the
                        screen once and is read past forever after. Dimmer and
                        a size down, so the seven destinations scan as seven
                        destinations rather than fourteen lines of equal
                        weight. */}
                    <span className={`${fill ? "min-[48rem]:hidden" : ""} block truncate text-xs leading-snug text-slateish-500`}>
                      {item.hint}
                    </span>
                  </span>
                  )}
                  {item.search === LETTERS && <LettersOpen />}
                  {!item.built && (
                    <span className="ms-2 shrink-0 rounded-[var(--radius-full)] border border-ink-500 px-1.5 py-0.5 text-xs uppercase tracking-wide text-slateish-300">
                      not built
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>

        {navExtra}

        <div className={`mt-auto border-t border-ink-700 px-4 ${NEW_LOOK ? "menu-foot py-3" : "py-4"}`}>
          {NEW_LOOK ? <MenuAccount me={auth?.user ?? null} connection={connection} ai={connection.state === "online" ? claudeSeen : null}>{foot}</MenuAccount> : foot}
        </div>
      </nav>

      {fill && !side.open && (
        <button
          type="button"
          onClick={() => side.setOpen(true)}
          aria-label="Show the menu"
          aria-expanded="false"
          aria-controls="sidebar-nav"
          className="hidden shrink-0 border-e border-ink-700 bg-ink-850 px-2 text-sm text-slateish-300 hover:bg-ink-800 min-[48rem]:block"
        >
          »
        </button>
      )}
      <main
        id="main"
        className={fill ? "app-page relative flex min-h-0 min-w-0 flex-1 flex-col px-4 py-2 min-[48rem]:h-full min-[48rem]:overflow-hidden min-[48rem]:px-6" : "app-page min-w-0 flex-1 px-4 py-6 min-[48rem]:px-8"}
      >
        {children}
      </main>
    </div>
  );
}

/** The drag handle on the menu's right edge: pointer drag and the arrow keys resize it between its minimum and maximum. */
function SidebarHandle({ width, onWidth }: { width: number; onWidth: (w: number) => void }) {
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize the menu"
      aria-valuemin={SIDEBAR_MIN}
      aria-valuemax={SIDEBAR_MAX}
      aria-valuenow={width}
      tabIndex={0}
      data-testid="sidebar-handle"
      className="group absolute inset-y-0 end-0 z-10 hidden w-3 cursor-col-resize min-[48rem]:block"
      onPointerDown={(e) => {
        e.preventDefault();
        const startX = e.clientX;
        const start = width;
        const move = (m: PointerEvent) => onWidth(clampWidth(start + m.clientX - startX));
        const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
        window.addEventListener("pointermove", move);
        window.addEventListener("pointerup", up);
      }}
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft") { e.preventDefault(); onWidth(width - 16); }
        else if (e.key === "ArrowRight") { e.preventDefault(); onWidth(width + 16); }
        else if (e.key === "Home") { e.preventDefault(); onWidth(SIDEBAR_MIN); }
        else if (e.key === "End") { e.preventDefault(); onWidth(SIDEBAR_MAX); }
      }}
    >
      <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 end-0 w-0.5 bg-transparent group-hover:bg-signal-400 group-focus-visible:bg-signal-400" />
    </div>
  );
}

/** Where answers come from, the same words in both looks (the new look folds them at the bottom). It never says that text stays here. */
function PrivacyLine() {
  return (
    <p className="mt-3 border-l-2 border-signal-500/40 ps-2.5 text-xs leading-relaxed text-slateish-400">
      Every answer names its document and page, so you can check it. The AI
      reads the parts of your documents that an answer needs.
    </p>
  );
}

function ThemeToggle({
  theme,
  onChange,
  compact = false,
}: {
  theme: ThemeMode;
  onChange: (theme: ThemeMode) => void;
  compact?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label="Theme mode"
      className={[
        "inline-grid grid-cols-2 rounded-[var(--radius-full)] border border-ink-600 bg-ink-900 p-0.5",
        compact ? "text-xs" : "w-full text-xs",
      ].join(" ")}
    >
      {(["dark", "light"] as const).map((mode) => {
        const active = theme === mode;
        return (
          <button
            key={mode}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(mode)}
            className={[
              "rounded-[var(--radius-full)] px-2 py-1 font-medium motion-safe:transition-colors",
              active
                ? "bg-signal-500 text-ink-950 shadow-[var(--shadow-resting)]"
                : "text-slateish-400 hover:bg-ink-800 hover:text-slateish-200",
            ].join(" ")}
          >
            {/* the word itself is capitalised, not only drawn so: a screen reader read "dark" / "light" (A's walk, 27 Nov 2026) */}
            {mode === "dark" ? "Dark" : "Light"}
          </button>
        );
      })}
    </div>
  );
}
