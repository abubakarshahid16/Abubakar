/**
 * AFTER AN INSTALL AN OPEN TAB SHOWS THE NEW PAGES (owner, 25 Dec 2026: "why am I seeing old"). The page knows its own version, the server says
 * the one it gives out now. They differ: the page loads itself again, but only when nobody is looking at it (the tab is behind another) or nobody
 * is signed in, or has just signed in; before a reader's eyes a line offers it instead. Once something was typed or chosen in this tab it never
 * loads by itself: what of it is still unsaved cannot be known here, so the person decides.
 */
import { useCallback, useEffect, useRef, useState } from "react";

export const ASK_VERSION_MS = 60_000;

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
const signInUntouched = () => [...document.querySelectorAll<HTMLInputElement>("main.sign-in input")].every((i) => i.value === "");

/** `signedOut`: the sign-in page is on screen. `holds`: something would be lost by loading again (unsaved decisions, a sign-in kept in memory). */
export function useFreshPages(signedOut: boolean, holds: () => boolean, load: () => void = () => window.location.reload()) {
  const [newer, setNewer] = useState(false);
  const touched = useRef(false), was = useRef(signedOut);
  const kept = useRef({ holds, load });
  useEffect(() => { kept.current = { holds, load }; });

  useEffect(() => {
    const touch = (e: Event) => { if (!inSignIn(e.target)) touched.current = true; };
    for (const what of ["input", "change", "drop"]) document.addEventListener(what, touch, true);
    return () => { for (const what of ["input", "change", "drop"]) document.removeEventListener(what, touch, true); };
  }, []);

  const loadIfSafe = useCallback(() => { if (!touched.current && !kept.current.holds()) kept.current.load(); }, []);

  useEffect(() => {
    const mine = own();
    if (!mine || newer) return undefined;
    let here = true;
    const ask = () => void served().then((now) => { if (here && now && now !== mine) setNewer(true); });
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
    if (justSignedIn || document.hidden || (signedOut && signInUntouched())) loadIfSafe();
    const away = () => { if (document.hidden) loadIfSafe(); };
    document.addEventListener("visibilitychange", away);
    return () => document.removeEventListener("visibilitychange", away);
  }, [newer, signedOut, loadIfSafe]);

  return newer;
}
