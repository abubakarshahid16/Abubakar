/**
 * AFTER AN INSTALL AN OPEN TAB SHOWS THE NEW PAGES (owner, 25 Dec 2026: "why am I seeing old"). The page knows its own version, the server says
 * the one it gives out now. They differ: the page loads itself again, but only when nobody is looking at it (the tab is behind another) or nobody
 * is signed in, or has just signed in; before a reader's eyes a line offers it instead. Once something was typed, chosen or
 * pressed in this tab (an answer or a download may still be on its way) it never loads by itself: the person decides. The same holds for the page
 * server's own habit of loading every open tab again when it starts anew.
 */
import { useCallback, useEffect, useRef, useState } from "react";

export const ASK_VERSION_MS = 60_000;
const WORK = ["input", "change", "drop", "click"];

const own = () => document.querySelector('meta[name="app-version"]')?.getAttribute("content") ?? "";
/** The version the server gives out now; null when it does not say. */
async function served(): Promise<string | null> {
  try {
    const r = await fetch("/app-version", { cache: "no-store" });
    const said = r.ok ? (await r.text()).trim() : "";
    return /^[0-9a-f]{7,40}$/.test(said) ? said : null;
  } catch { return null; }
}
const inSignIn = (e: EventTarget | null) => e instanceof Element && e.closest("main.sign-in") !== null;
/** A press on the menu only turns the page; any other button may have begun something. */
const began = (e: Event) => e.type !== "click" || (e.target instanceof Element && e.target.closest('button, a[download], a[href*="/api/"]') !== null && e.target.closest("#sidebar-nav, .new-version") === null);
const TRIED = "app-version-loaded";
const signInUntouched = () => [...document.querySelectorAll<HTMLInputElement>("main.sign-in input")].every((i) => i.value === "");

/** `signedOut`: the sign-in page is on screen. `holds`: something would be lost by loading again (unsaved decisions, a sign-in kept in memory). */
export function useFreshPages(signedOut: boolean, holds: () => boolean, load: () => void = () => window.location.reload(), hot: Pick<NonNullable<ImportMeta["hot"]>, "on" | "off"> | undefined = import.meta.hot) {
  const [newer, setNewer] = useState<string | null>(null);
  const touched = useRef(false), was = useRef(signedOut);
  const kept = useRef({ holds, load });
  useEffect(() => { kept.current = { holds, load }; });

  useEffect(() => {
    const touch = (e: Event) => { if (!inSignIn(e.target) && began(e)) touched.current = true; };
    for (const what of WORK) document.addEventListener(what, touch, true);
    return () => { for (const what of WORK) document.removeEventListener(what, touch, true); };
  }, []);

  const held = useCallback(() => touched.current || kept.current.holds() || !signInUntouched(), []);
  /** At most once for each version: if loading does not bring it, the line stays and nothing goes round in circles. */
  const loadIfSafe = useCallback((version: string) => {
    if (held()) return;
    try {
      if (window.sessionStorage.getItem(TRIED) === version) return;
      window.sessionStorage.setItem(TRIED, version);
    } catch { return; }
    kept.current.load();
  }, [held]);

  useEffect(() => {
    if (!hot) return undefined;
    // The page server's client waits for its listeners before it loads the page again: one that never ends keeps the person's work.
    let here = true;
    const wait = () => (here && held() ? new Promise<void>(() => undefined) : undefined);
    // Asked only once the server is back: what was typed while it was away counts too.
    const back = async () => { while (here && (await served()) === null) await new Promise((r) => setTimeout(r, 1000)); await wait(); };
    hot.on("vite:ws:disconnect", back); hot.on("vite:beforeFullReload", wait);
    hot.on("vite:beforeUpdate", wait); // an update of the pages alone (the fast lane) changes parts in place: begun work holds that back too
    return () => { here = false; hot.off?.("vite:ws:disconnect", back); hot.off?.("vite:beforeFullReload", wait); hot.off?.("vite:beforeUpdate", wait); };
  }, [held, hot]);

  useEffect(() => {
    const mine = own();
    if (!mine || newer) return undefined;
    let here = true;
    const ask = () => void served().then((now) => { if (here && now && now !== mine) setNewer(now); });
    const back = () => { if (document.visibilityState === "visible") ask(); };
    ask();
    const timer = window.setInterval(ask, ASK_VERSION_MS);
    document.addEventListener("visibilitychange", back);
    return () => { here = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", back); };
  }, [newer, signedOut]);

  useEffect(() => {
    const justSignedIn = was.current && !signedOut;
    was.current = signedOut;
    if (!newer) return undefined;
    if (justSignedIn || document.hidden || signedOut) loadIfSafe(newer);
    const away = () => { if (document.hidden) loadIfSafe(newer); };
    document.addEventListener("visibilitychange", away);
    return () => document.removeEventListener("visibilitychange", away);
  }, [newer, signedOut, loadIfSafe]);

  return newer !== null;
}
