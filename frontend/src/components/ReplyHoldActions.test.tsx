/** The reply's held points with their one-click choices: a reason before any choice but Remove; the choice posted for that point of
 *  that reply version; the answer handed back. Invented values. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ReplyHoldActions, type ReplyHolds } from "./ReplyHoldActions";

afterEach(() => vi.unstubAllGlobals());

const HOLDS: ReplyHolds = { draft_id: "d-2", points: [
  { n: 1, kind: "position", sentence: "COMPANY confirms the invented spacing.", actions: [
    { action: "confirmed_with_source", words: "Confirmed with this source" }, { action: "remove_sentence", words: "Remove sentence" },
    { action: "is_request", words: "This is a request, not a COMPANY position" }] },
  { n: 2, kind: "unsupported", sentence: "The invented ring is fitted.", actions: [
    { action: "confirmed_with_source", words: "Confirmed with this source" }, { action: "remove_sentence", words: "Remove sentence" }] }] };

describe("ReplyHoldActions", () => {
  it("lists each held sentence with only the choices that fit it", () => {
    render(<ReplyHoldActions queryId="q-1" holds={HOLDS} onChanged={() => {}} />);
    expect(screen.getByTestId("reply-holds").textContent).toContain("2 points hold this reply's approval");
    expect(screen.getByTestId("reply-hold-1").textContent).toContain("This is a request, not a COMPANY position");
    expect(screen.getByTestId("reply-hold-2").textContent).not.toContain("This is a request");
    const confirm = screen.getAllByRole("button", { name: "Confirmed with this source" })[0] as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);  // a reason first
    expect((screen.getAllByRole("button", { name: "Remove sentence" })[0] as HTMLButtonElement).disabled).toBe(false);
  });

  it("posts the choice with its reason for that point of that version and hands back the query", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: "q-1", reply_holds: { draft_id: "d-3", points: [] } }),
      { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    const changed = vi.fn();
    render(<ReplyHoldActions queryId="q-1" holds={HOLDS} onChanged={changed} />);
    fireEvent.change(screen.getByTestId("reply-hold-1").querySelector("input")!, { target: { value: "invented clause 7.1" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Confirmed with this source" })[0]);
    await waitFor(() => expect(changed).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toContain("/technical-queries/q-1/drafts/d-2/holds/1");
    expect(JSON.parse(String(init.body))).toEqual({ action: "confirmed_with_source", reason: "invented clause 7.1" });
  });

  it("shows nothing when no point holds the reply", () => {
    const { container } = render(<ReplyHoldActions queryId="q-1" holds={{ draft_id: "d-2", points: [] }} onChanged={() => {}} />);
    expect(container.textContent).toBe("");
  });
});
