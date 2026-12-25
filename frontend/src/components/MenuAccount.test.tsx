/** The foot of the menu: invented person. */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { ClaudeConnection } from "../api/claudeConnection";
import type { Me } from "../types/api";
import { MenuAccount, stateWords } from "./MenuAccount";
import type { Connection } from "./Shell";

const online = (ingestion = {}) => ({ state: "online", health: { ingestion: { stalled: false, busy: false, ...ingestion } } }) as unknown as Connection;
const ai = (more = {}) => ({ enabled: true, connected: true, ...more }) as unknown as ClaudeConnection;
const ME = { display_name: "Sam Example", roles: ["Mechanical", "Admin"] } as unknown as Me;

it("says in one line whether all works, and names what does not", () => {
  expect(stateWords(online(), ai())).toEqual({ words: "All working", bad: false });
  expect(stateWords({ state: "offline" } as unknown as Connection, ai())).toEqual({ words: "The app cannot be reached", bad: true });
  expect(stateWords(online({ stalled: true }), ai())).toEqual({ words: "Reading of papers has stopped", bad: true });
  expect(stateWords(online(), ai({ connected: false }))).toEqual({ words: "The AI is not connected", bad: true });
  for (const unknown of [null, ai({ enabled: false })]) expect(stateWords(online(), unknown)).toEqual({ words: "The app is working", bad: false });
});

it("shows the person with the main role; the menu shuts on Escape, which gives the focus back, and on a press elsewhere", () => {
  render(<MenuAccount me={ME} connection={online()} ai={ai()}><button>Sign out</button></MenuAccount>);
  const box = screen.getByTestId("menu-account") as HTMLDetailsElement;
  expect(box.querySelector("summary")).toHaveTextContent("Sam Example Administrator");
  expect(box.open).toBe(false);
  box.open = true;
  fireEvent.pointerDown(screen.getByRole("button", { name: "Sign out" }));
  expect(box.open).toBe(true);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(box.open).toBe(false);
  expect(box.querySelector("summary")).toHaveFocus();
  box.open = true;
  fireEvent.pointerDown(document.body);
  expect(box.open).toBe(false);
});
