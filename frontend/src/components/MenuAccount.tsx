/**
 * THE FOOT OF THE MENU (owner, 25 Dec 2026: "this can be improved"): one line with the person and one line that says whether all works. The rest
 * (every role, Dark or Light, About this app, Sign out) stands in a small menu above it, opened by a press on the person.
 */
import { useEffect, useRef, type ReactNode } from "react";

import type { ClaudeConnection } from "../api/claudeConnection";
import type { Me } from "../types/api";
import { roleWords } from "../views/LoginView";
import type { Connection } from "./Shell";

/** Whether all works, in one plain line; `bad` says that a person should know. */
export function stateWords(connection: Connection, ai: ClaudeConnection | null): { words: string; bad: boolean } {
  if (connection.state === "connecting") return { words: "Connecting…", bad: false };
  if (connection.state === "offline") return { words: "The app cannot be reached", bad: true };
  const reading = connection.health.ingestion;
  if (reading.stalled && !reading.busy) return { words: "Reading of papers has stopped", bad: true };
  if (ai?.enabled && !ai.connected) return { words: "The AI is not connected", bad: true };
  // The AI switched off, or not known to be on: only what is known is said.
  return { words: ai?.enabled && ai.connected ? "All working" : "The app is working", bad: false };
}

const mainRole = (roles: string[]) => (roles.some((r) => r.toLowerCase() === "admin") ? "admin" : roles[0]);

export function MenuAccount({ me, connection, ai, children }: { me: Me | null; connection: Connection; ai: ClaudeConnection | null; children: ReactNode }) {
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const shut = (back: boolean) => { const d = box.current; if (!d?.open) return; d.open = false; if (back) d.querySelector("summary")?.focus(); };
    const press = (e: Event) => { if (!box.current?.contains(e.target as Node)) shut(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") shut(true); };
    document.addEventListener("pointerdown", press);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", press); document.removeEventListener("keydown", key); };
  }, []);
  const state = stateWords(connection, ai), name = me?.display_name?.trim() || "Settings", role = me ? mainRole(me.roles) : undefined;
  return (
    <>
      <details ref={box} className="menu-account" data-testid="menu-account">
        <summary className="menu-account__line">
          <span aria-hidden="true" className="menu-account__initial">{me ? name.charAt(0).toUpperCase() : "\u2022"}</span>
          <span className="menu-account__who"><strong>{name}</strong>{role ? <> <span>{roleWords(role)}</span></> : null}</span>
          <svg aria-hidden="true" viewBox="0 0 16 16" width="14" height="14" className="menu-account__sign"><path d="M4 10l4-4 4 4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </summary>
        <div className="menu-account__more">{children}</div>
      </details>
      <p role={state.bad ? "status" : undefined} data-testid="menu-state" className={`menu-state${state.bad ? " menu-state--bad" : ""}`}><span aria-hidden="true" />{state.words}</p>
    </>
  );
}
