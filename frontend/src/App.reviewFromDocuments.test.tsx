/**
 * Walk finding W18: "Review" on a document of the Documents page opens the review page for that document (`/review?document=<id>`),
 * where the first page opens that document's plan step (the list of what will be sent is shown before anything starts: nothing starts here).
 */
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { setToken } from "./api/client";

vi.mock("./views/DocumentsView", () => ({
  DocumentsView: ({ onReviewDocument }: { onReviewDocument?: (id: string) => void }) => (
    <button onClick={() => onReviewDocument?.("doc-7")}>Review doc-7</button>
  ),
}));
vi.mock("./views/SubmittalsLandingView", () => ({
  SubmittalsLandingView: ({ openDocumentId }: { openDocumentId?: string | null }) => <p>{`landing opens ${String(openDocumentId)}`}</p>,
}));
vi.mock("./components/review/workspace/FinishedReviewNotice", () => ({ FinishedReviewNotice: () => null }));

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
  window.history.pushState({}, "", "/");
});

describe("Review from the Documents page", () => {
  it("opens the review page with that document asked for", async () => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/auth/me")) return Promise.resolve(json({ required: false, user: null }));
      if (url.includes("/metrics")) return Promise.resolve(json({ refresh_seconds: 15 }));
      return Promise.resolve(json({ ok: true, embed_model_present: true, answer_model_configured: true, ingestion: { alive: true, stalled: false, busy: false } }));
    }));
    render(<App initialView="documents" />);
    await userEvent.click(await screen.findByRole("button", { name: "Review doc-7" }));
    expect(await screen.findByText("landing opens doc-7")).toBeInTheDocument();
    await act(async () => {});
  });
});
