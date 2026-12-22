import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import * as drawing from "../api/drawingPictures";
import type { DocumentRecord } from "../types/api";
import { DrawingPicturesPanel } from "./DrawingPicturesPanel";

const doc = { id: "doc_1", filename: "invented.pdf" } as DocumentRecord;
const status = (over: Partial<drawing.DrawingPicturesStatus> = {}): drawing.DrawingPicturesStatus => ({
  document_id: "doc_1", counted: true, drawing_pages_found: 3, read: 1, not_read: 2,
  not_read_reasons: [{ reason: "past the automatic limit", pages: 2 }], pid_pages: 1, pid_read: 0,
  running: false, app_connected: true, can_start: true, words: "1 of 3 drawing pages are read as pictures", ...over,
});
const ok = <T,>(data: T) => ({ ok: true as const, data });

describe("DrawingPicturesPanel", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows pages read out of pages found, why the rest are not read, and starts the reading", async () => {
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status()));
    const start = vi.spyOn(drawing, "startDrawingPictures").mockResolvedValue(ok({ document_id: "doc_1", queued: true, words: "started: invented" }));
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    expect(await screen.findByText("1 of 3 drawing pages are read as pictures")).toBeTruthy();
    expect(screen.getByText("Read: 1. Not read: 2. Drawing pages found: 3.")).toBeTruthy();
    expect(screen.getByText("2 not read: past the automatic limit")).toBeTruthy();
    expect(screen.getByText(/^1 page is a piping drawing \(P&ID\)\. \d+ of them read with their items and connections\.$/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Read drawings as pictures" }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("doc_1"));
    expect(await screen.findByText("started: invented")).toBeTruthy();
  });

  it("offers no button to someone who may not start it, and none while it runs", async () => {
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status({ can_start: false })));
    const { unmount } = render(<DrawingPicturesPanel doc={doc} isAdmin={false} />);
    await screen.findByText("1 of 3 drawing pages are read as pictures");
    expect(screen.queryByRole("button", { name: "Read drawings as pictures" })).toBeNull();
    unmount();
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status({ running: true })));
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    expect(await screen.findByText(/Reading now, one page at a time/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Read drawings as pictures" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says so when the pages could not be counted, never a zero", async () => {
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(
      ok(status({ counted: false, drawing_pages_found: null, read: 0, not_read: 0, not_read_reasons: [], pid_pages: 0,
        words: "the drawing pages of this file could not be counted" })));
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    expect(await screen.findByText("the drawing pages of this file could not be counted")).toBeTruthy();
    expect(screen.queryByText(/Drawing pages found/)).toBeNull();
  });

  it("tells the person when the Claude app is not connected", async () => {
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status({ app_connected: false })));
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    expect(await screen.findByText(/The Claude app is not connected/)).toBeTruthy();
  });

  it("shows a plain sentence when the server refuses to start", async () => {
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status()));
    vi.spyOn(drawing, "startDrawingPictures").mockResolvedValue({ ok: false, disconnected: false, error: { code: "x", message: "administrators only" } as never });
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    fireEvent.click(await screen.findByRole("button", { name: "Read drawings as pictures" }));
    expect(await screen.findByText("administrators only")).toBeTruthy();
  });
});

describe("DrawingPicturesPanel refresh", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  it("says it is waiting for the Claude app, not reading, while the app is not connected", async () => {
    vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status({ running: true, app_connected: false })));
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByText(/Waiting for the Claude app/)).toBeTruthy();
    expect(screen.queryByText(/Reading now/)).toBeNull();
    expect((screen.getByRole("button", { name: "Read drawings as pictures" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("asks again every few seconds only while reading, and stops after unmount", async () => {
    const load = vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status({ running: true })));
    const { unmount } = render(<DrawingPicturesPanel doc={doc} isAdmin />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(load).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(8000);
    });
    expect(load).toHaveBeenCalledTimes(2);
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(40000);
    });
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("does not ask again when nothing is running", async () => {
    const load = vi.spyOn(drawing, "drawingPicturesStatus").mockResolvedValue(ok(status()));
    render(<DrawingPicturesPanel doc={doc} isAdmin />);
    await vi.advanceTimersByTimeAsync(40000);
    expect(load).toHaveBeenCalledTimes(1);
  });
});
