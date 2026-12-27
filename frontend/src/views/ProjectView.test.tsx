/** The project in 3D: the card on the Dashboard and its page, with an invented visual. */
import { readFileSync } from "node:fs";

import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ProjectViewCard, useProjectCard } from "../components/dashboard/ProjectViewCard";
import type { Target } from "../components/dashboard/needsYou";
import { parseRoute, pathForView, VIEW_3D } from "../routing";
import { ProjectView } from "./ProjectView";

const Card = ({ onOpen }: { onOpen: (to: Target) => void }) => <ProjectViewCard card={useProjectCard()} onOpen={onOpen} />;
const PAGE = "<!doctype html><p>Zorvo</p>";
const sent: string[] = [];
let named: string | null = null, pictured = false;
const serve = (state: object | number, page = 200) => vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
  sent.push(`${init?.method ?? "GET"} ${url} ${String(init?.body ?? "")}`.trim());
  if (url.endsWith("/card-picture")) return new Response(pictured ? "jpeg" : "{}", { status: pictured ? 200 : 404 });
  if (url.endsWith("/name")) return new Response(JSON.stringify({ name: named }), { status: 200, headers: { "Content-Type": "application/json" } });
  if (url.endsWith("/page")) return new Response(page === 200 ? PAGE : JSON.stringify({ detail: { code: "not_found", message: "none" } }), { status: page });
  if (init?.method === "PUT" && state && (state as { refuse?: boolean }).refuse) return new Response(JSON.stringify({ detail: { code: "not_found", message: "There is no such account." } }), { status: 404 });
  return typeof state === "number" ? new Response("{}", { status: state }) : new Response(JSON.stringify({ open: true, may_set: false, people: [], ...state }), { status: 200, headers: { "Content-Type": "application/json" } });
}));
afterEach(() => { vi.unstubAllGlobals(); sent.length = 0; named = null; pictured = false; });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

it("the card leads to the view, and is not there for who may not open it", async () => {
  const onOpen = vi.fn();
  serve({}); render(<Card onOpen={onOpen} />);
  fireEvent.click(await screen.findByRole("button", { name: "Open the 3D view" }));
  expect(onOpen).toHaveBeenCalledWith({ view: "dashboard", id: VIEW_3D });
  expect(parseRoute(pathForView("dashboard", VIEW_3D))).toEqual({ kind: "view", view: "dashboard", recordId: VIEW_3D });
  await settle();
  expect(sent.sort()).toEqual(["GET /api/project-view", "GET /api/project-view/card-picture", "GET /api/project-view/name"]); // the visual itself is not loaded with the Dashboard
  for (const answer of [{ open: false }, 404] as const) {
    serve(answer); const none = render(<Card onOpen={onOpen} />); await settle();
    expect(none.container).toBeEmptyDOMElement();
  }
});

it("the card is the picture where there is one, and a plain card where there is none; it holds only the name and the way in", async () => {
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:one", revokeObjectURL: () => undefined }));
  for (const has of [true, false]) {
    pictured = has; serve({}); const one = render(<Card onOpen={() => undefined} />);
    expect(await screen.findByRole("button", { name: "Open the 3D view" })).toBeVisible(); await settle();
    expect(screen.queryByText(/approved layout/)).toBeNull(); // the visual's own guide says it (owner, 27 Dec 2026)
    expect(one.container.querySelector("img")?.getAttribute("src") ?? null).toBe(has ? "blob:one" : null);
    one.unmount();
  }
});

it("shows the visual in a closed frame", async () => {
  const back = vi.fn();
  serve({}); render(<ProjectView onBack={back} />);
  const frame = await screen.findByTitle(/^The project in 3D/);
  expect(frame).toHaveAttribute("sandbox", "allow-scripts"); // nothing more: with allow-same-origin it could act as the person
  expect(frame).toHaveAttribute("srcdoc", PAGE);
  expect(frame).not.toHaveAttribute("src");
  expect(screen.queryByText(/approved layout/)).toBeNull(); // the visual's own guide says it (owner, 27 Dec 2026)
  expect(screen.queryByTestId("project-3d-people")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Back to the Dashboard" }));
  expect(back).toHaveBeenCalled();
});

it("the card and the page say the project's name where this computer holds one", async () => {
  named = "Zorvo Field"; serve({});
  render(<><Card onOpen={() => undefined} /><ProjectView onBack={() => undefined} /></>);
  expect(await screen.findByRole("region", { name: "Zorvo Field" })).toBeVisible();
  expect(await screen.findByRole("heading", { name: "Zorvo Field in 3D" })).toBeVisible();
});

it("says plainly when it cannot be opened", async () => {
  serve({ open: false }, 404); render(<ProjectView onBack={() => undefined} />);
  expect(await screen.findByText("The 3D view could not be opened")).toBeVisible();
  expect(document.querySelector("iframe")).toBeNull();
});

it("an administrator ticks who may open it; a refusal is said", async () => {
  serve({ may_set: true, people: [{ id: "u/1", name: "Bina", allowed: false }] }); const one = render(<ProjectView onBack={() => undefined} />);
  fireEvent.click(await screen.findByLabelText("Bina"));
  await settle();
  expect(sent).toContain('PUT /api/project-view/people/u%2F1 {"allowed":true}');
  one.unmount();
  serve({ may_set: true, refuse: true, people: [{ id: "u1", name: "Bina", allowed: false }] }); render(<ProjectView onBack={() => undefined} />);
  fireEvent.click(await screen.findByLabelText("Bina"));
  expect(await screen.findByText("There is no such account.")).toBeInTheDocument();
});

it("the app's page lets no frame go to another address", () => {
  expect(readFileSync("index.html", "utf8")).toContain(`<meta http-equiv="Content-Security-Policy" content="frame-src 'self' blob: data:" />`);
});
