/** What the assistant learned: invented corrections. */
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Learned, Lesson } from "../../api/learned";
import { CorrectionBox, LearnedList } from "./Learned";

const lesson = (more: Partial<Lesson> = {}): Lesson => ({ id: 1, question: "What hurts us?", said: "The header is steel.", state: "waits", by: "An engineer", mine: false, at: "2026-03-10T04:00:00Z", changed_at: null, ...more });
const sent: Array<[string, unknown]> = [];
const serve = (first: Partial<Learned>, then: Partial<Learned> | number = first) => {
  let n = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    sent.push([`${init?.method ?? "GET"} ${url}`, init?.body ? JSON.parse(init.body as string) : undefined]);
    const a = n++ === 0 ? first : then;
    return new Response(JSON.stringify(typeof a === "number" ? { detail: "Please keep it short." } : { on: true, may_approve: false, way: "", lessons: [], ...a }), { status: typeof a === "number" ? a : 200, headers: { "Content-Type": "application/json" } });
  }));
};
afterEach(() => { vi.unstubAllGlobals(); sent.length = 0; });

it("keeps what is right about an answer and says when it is used", async () => {
  serve({ lessons: [lesson({ mine: true })] });
  render(<CorrectionBox messageId="m7" />);
  expect(screen.getByRole("button", { name: "Remember this" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: /What is right/ }), { target: { value: "The header is steel." } });
  fireEvent.click(screen.getByRole("button", { name: "Remember this" }));
  expect(await screen.findByText(/once an administrator approves it/)).toBeVisible();
  expect(sent).toEqual([["POST /api/assistant/lessons", { message_id: "m7", said: "The header is steel." }]]);
});

it("says why a correction was not kept, and keeps the words", async () => {
  serve({}, {}); vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Please keep it short." }), { status: 422, headers: { "Content-Type": "application/json" } })));
  render(<CorrectionBox messageId="m7" />);
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Words" } });
  fireEvent.click(screen.getByRole("button", { name: "Remember this" }));
  expect(await screen.findByText("Not saved")).toBeVisible();
  expect(screen.getByRole("textbox")).toHaveValue("Words");
});

it("lets an administrator approve a waiting one, and take back one in use", async () => {
  serve({ may_approve: true, lessons: [lesson()] }, { may_approve: true, lessons: [lesson({ state: "in use" })] });
  render(<LearnedList />);
  fireEvent.click(await screen.findByText("What I learned (1 to approve)"));
  fireEvent.click(screen.getByRole("button", { name: "Approve and use" }));
  fireEvent.click(await screen.findByRole("button", { name: "Take it back" }));
  await vi.waitFor(() => expect(sent.slice(1)).toEqual([["PUT /api/assistant/lessons/1", { state: "in use" }], ["PUT /api/assistant/lessons/1", { state: "taken back" }]]));
});

it("offers no approval to others, and is not there when switched off", async () => {
  serve({ lessons: [lesson({ mine: true })] });
  const { unmount } = render(<LearnedList />);
  fireEvent.click(await screen.findByText("What I learned"));
  expect(screen.queryByRole("button", { name: "Approve and use" })).toBeNull();
  expect(screen.getByText(/Written by you/)).toBeVisible();
  unmount();
  serve({ on: false });
  const { container } = render(<LearnedList />);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});
