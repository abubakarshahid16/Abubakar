import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as client from "../../../api/client";
import { clearPageImages, loadPageImage, usePageImage } from "../pageImageCache";
import { DrawingViewer } from "./DrawingViewer";
import { highlightsOnPage, toBox } from "./highlights";
import { FIT, MAX_SCALE, clampPan, clampScale, zoomAt } from "./panZoom";

const ready = { src: "blob:page", loading: false, failed: false, answerLocated: null };

describe("zoom and pan arithmetic", () => {
  it("keeps the point under the pointer where it is", () => {
    const v = zoomAt(FIT, 2, 100, 50);
    expect(v.scale).toBe(2);
    expect((100 - v.x) / v.scale).toBe(100); // the page point under the pointer is the same before and after
    expect((50 - v.y) / v.scale).toBe(50);
  });
  it("never goes below fit width or above the maximum", () => {
    expect(clampScale(0.2)).toBe(1);
    expect(clampScale(99)).toBe(MAX_SCALE);
    expect(clampScale(NaN)).toBe(1);
  });
  it("keeps the page inside the frame and a small page at the start", () => {
    const frame = { w: 400, h: 300 };
    const page = { w: 400, h: 600 };
    expect(clampPan({ scale: 2, x: 50, y: 50 }, frame, page)).toEqual({ scale: 2, x: 0, y: 0 });
    expect(clampPan({ scale: 2, x: -999, y: -999 }, frame, page)).toEqual({ scale: 2, x: -400, y: -900 });
    expect(clampPan({ scale: 1, x: -20, y: -20 }, frame, { w: 400, h: 200 })).toEqual({ scale: 1, x: 0, y: 0 });
    expect(clampPan({ scale: 2, x: -5, y: -5 }, { w: 0, h: 0 }, page).x).toBe(-5); // not measured: left alone
  });
});

describe("evidence boxes from any source", () => {
  const h = (bbox: [number, number, number, number], extra = {}) => ({ page: 3, bbox, label: "Valve V-1", ...extra });
  it("reads a box as shares of the page, of its stated size, or of the picture", () => {
    const b = toBox(h([0.1, 0.2, 0.5, 0.4]), null)!;
    expect([b.left, b.top, b.width, b.height].map((n) => Math.round(n * 1000) / 1000)).toEqual([0.1, 0.2, 0.4, 0.2]);
    expect(toBox(h([100, 50, 300, 150], { pageWidth: 600, pageHeight: 400 }), null)).toMatchObject({ left: 100 / 600, top: 0.125, height: 0.25 });
    const c = toBox(h([100, 50, 300, 150]), { w: 1000, h: 500 })!;
    expect([c.left, c.top, c.width, c.height].map((n) => Math.round(n * 1000) / 1000)).toEqual([0.1, 0.1, 0.2, 0.2]);
  });
  it("drops a box it cannot place instead of guessing", () => {
    expect(toBox(h([100, 50, 300, 150]), null)).toBeNull();
    expect(toBox(h([5, 5, 5, 9]), { w: 10, h: 10 })).toBeNull();
    expect(toBox(h([NaN, 0, 1, 1]), { w: 10, h: 10 })).toBeNull();
    expect(toBox(h([2000, 2000, 3000, 3000]), { w: 1000, h: 500 })).toBeNull();
  });
  it("keeps the boxes of one page", () => {
    expect(highlightsOnPage([h([0, 0, 1, 1]), { ...h([0, 0, 1, 1]), page: 4 }], 3)).toHaveLength(1);
    expect(highlightsOnPage(undefined, 3)).toEqual([]);
  });
});

describe("the viewer", () => {
  it("zooms with the buttons, fits the width and says the percentage", async () => {
    render(<DrawingViewer image={ready} alt="Page 3" page={3} />);
    const zoom = screen.getByTestId("drawing-zoom");
    expect(zoom).toHaveTextContent("100%");
    expect(screen.getByRole("button", { name: "Zoom out" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(zoom).toHaveTextContent("125%");
    await userEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(screen.getByTestId("drawing-content")).toHaveAttribute("data-scale", "1.5625");
    await userEvent.click(screen.getByRole("button", { name: "Fit width" }));
    expect(zoom).toHaveTextContent("100%");
  });
  it("zooms with the wheel (and the pinch gesture, which arrives as a ctrl-wheel) and with the keys", () => {
    render(<DrawingViewer image={ready} alt="Page 3" page={3} />);
    const frame = screen.getByTestId("drawing-frame");
    fireEvent.wheel(frame, { deltaY: -200, clientX: 10, clientY: 10 });
    expect(Number(screen.getByTestId("drawing-content").getAttribute("data-scale"))).toBeGreaterThan(1);
    fireEvent.wheel(frame, { deltaY: 100000 });
    expect(screen.getByTestId("drawing-zoom")).toHaveTextContent("100%");
    fireEvent.keyDown(frame, { key: "+" });
    expect(screen.getByTestId("drawing-zoom")).toHaveTextContent("125%");
    fireEvent.keyDown(frame, { key: "0" });
    expect(screen.getByTestId("drawing-zoom")).toHaveTextContent("100%");
  });
  it("is reachable and explained to a keyboard user", () => {
    render(<DrawingViewer image={ready} alt="Page 3" page={3} />);
    const frame = screen.getByTestId("drawing-frame");
    expect(frame).toHaveAttribute("tabindex", "0");
    expect(frame).toHaveAccessibleName(/arrow keys move/);
  });
  it("draws the boxes of this page over the picture, and names them", () => {
    render(<DrawingViewer image={ready} alt="Page 3" page={3} highlights={[
      { page: 3, bbox: [0.1, 0.1, 0.3, 0.2], label: "Relief valve PSV-1" },
      { page: 9, bbox: [0.5, 0.5, 0.6, 0.6], label: "Another page" },
    ]} />);
    const boxes = screen.getAllByTestId("evidence-box");
    expect(boxes).toHaveLength(1);
    expect(boxes[0]).toHaveStyle({ left: "10%", width: "20%" });
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("Marked on the page: Relief valve PSV-1");
  });
  it("says the location is not marked when there is no box, and never invents one", () => {
    render(<DrawingViewer image={ready} alt="Page 3" page={3} />);
    expect(screen.queryByTestId("evidence-box")).toBeNull();
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("Location not marked");
  });
  it("says so when the server could not place the words, and when it did", () => {
    const { rerender } = render(<DrawingViewer image={ready} alt="x" page={3} serverBoxed={false} />);
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("Location not marked");
    rerender(<DrawingViewer image={ready} alt="x" page={3} serverBoxed />);
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("outlined on the page");
  });
  it("a box that cannot be placed leaves the page unmarked and says so", () => {
    render(<DrawingViewer image={ready} alt="x" page={3} highlights={[{ page: 3, bbox: [400, 400, 500, 500], label: "x" }]} />);
    expect(screen.queryByTestId("evidence-box")).toBeNull();
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("Location not marked");
  });
  it("shows no picture for a page that failed (a page the person may not open)", () => {
    render(<DrawingViewer image={{ src: null, loading: false, failed: true, answerLocated: null }} alt="Page 3" page={3} />);
    expect(screen.getByTestId("drawing-unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });
  it("a loaded picture reports its own size so a pixel box can be placed", () => {
    render(<DrawingViewer image={ready} alt="Page 3" page={3} highlights={[{ page: 3, bbox: [100, 100, 200, 200], label: "Pump" }]} />);
    const img = screen.getByAltText("Page 3");
    Object.defineProperty(img, "naturalWidth", { value: 1000 });
    Object.defineProperty(img, "naturalHeight", { value: 1000 });
    fireEvent.load(img);
    expect(screen.getByTestId("evidence-box")).toHaveStyle({ left: "10%", top: "10%" });
  });
});

describe("one fetch per page, and a refused page stays refused", () => {
  beforeEach(() => clearPageImages());
  afterEach(() => { vi.restoreAllMocks(); clearPageImages(); });

  it("fetches a page once however many times it is asked for", async () => {
    const spy = vi.spyOn(client, "fetchImageObjectUrl").mockResolvedValue({ url: "blob:one", answerLocated: null, marksLocated: null, marksTotal: null });
    await Promise.all([loadPageImage("/api/documents/d1/pages/2/image"), loadPageImage("/api/documents/d1/pages/2/image")]);
    await loadPageImage("/api/documents/d1/pages/2/image");
    expect(spy).toHaveBeenCalledTimes(1);
  });
  it("shows no picture for a refused page and does not ask again", async () => {
    const spy = vi.spyOn(client, "fetchImageObjectUrl").mockResolvedValue({ url: null, answerLocated: null, marksLocated: null, marksTotal: null });
    function Probe({ n }: { n: number }) {
      const img = usePageImage("/api/documents/secret/pages/1/image");
      return <p data-n={n}>{img.failed ? "refused" : img.src ? "picture" : "waiting"}</p>;
    }
    const { rerender } = render(<Probe n={1} />);
    await waitFor(() => expect(screen.getByText("refused")).toBeInTheDocument());
    rerender(<Probe n={2} />);
    render(<Probe n={3} />);
    await act(async () => { await Promise.resolve(); });
    expect(screen.queryByText("picture")).toBeNull();
    expect(spy).toHaveBeenCalledTimes(1);
  });
  it("frees the pictures when the viewer closes", async () => {
    vi.spyOn(client, "fetchImageObjectUrl").mockResolvedValue({ url: "blob:x", answerLocated: null, marksLocated: null, marksTotal: null });
    const revoke = vi.fn();
    vi.stubGlobal("URL", Object.assign(URL, { revokeObjectURL: revoke }));
    await loadPageImage("/api/documents/d1/pages/1/image");
    clearPageImages();
    await waitFor(() => expect(revoke).toHaveBeenCalledWith("blob:x"));
    vi.unstubAllGlobals();
  });
});
