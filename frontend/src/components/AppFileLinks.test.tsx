import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as client from "../api/client";
import * as core from "../api/core";
import { AppFileLinks } from "./AppFileLinks";
import { fetchEvidencePage } from "../api/evidencePage";

vi.mock("../api/evidencePage", () => ({ fetchEvidencePage: vi.fn() }));

afterEach(() => vi.restoreAllMocks());

const page = (
  <>
    <a href="/api/documents/doc_1/original#page=49" title="Open Invented Book, page 49" target="_blank" rel="noreferrer">Open page 49</a>
    <a href="/api/technical-queries/q1/attachments/a1/original">form.docx</a>
    <a href="https://example.com/">outside</a>
    <AppFileLinks />
  </>
);

describe("a link to one of the app's own files", () => {
  it("opens the cited page inside the app, with the pages beside it", async () => {
    const asked: string[] = [];
    vi.spyOn(client, "fetchImageObjectUrl").mockImplementation(async (url: string) => { asked.push(url); return { url: `blob:${url}`, answerLocated: null, marksLocated: null, marksTotal: null }; });
    render(page);
    expect(fireEvent.click(screen.getByText("Open page 49"))).toBe(false); // the browser never follows it (it carries no sign-in)
    await waitFor(() => expect(screen.getByAltText("Page 49 of Invented Book")).toBeInTheDocument());
    expect(screen.getByRole("dialog", { name: "Invented Book, page 49" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(screen.getByAltText("Page 50 of Invented Book")).toBeInTheDocument());
    expect(asked).toEqual(["/api/documents/doc_1/pages/49/image", "/api/documents/doc_1/pages/50/image"]);
    fireEvent.click(screen.getByRole("button", { name: "Close (Esc)" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  const NONE = { url: null, located: null, box: null, page: null, scanned: false, refused: "failed" as const };
  const quoted = <><a href="/api/documents/doc_1/original#page=4" data-quote="The lid is round." title="Open Invented Book, page 4">Open page 4</a><AppFileLinks /></>;

  it("a link that knows the quoted words shows the page with them outlined; the words are never in an address", async () => {
    const asked: string[] = [];
    vi.spyOn(client, "fetchImageObjectUrl").mockImplementation(async (url: string) => { asked.push(url); return { url: `blob:${url}`, answerLocated: null, marksLocated: null, marksTotal: null }; });
    vi.mocked(fetchEvidencePage).mockResolvedValue({ ...NONE, url: "blob:marked", located: true, page: 4, refused: null });
    render(quoted);
    fireEvent.click(screen.getByText("Open page 4"));
    await waitFor(() => expect(screen.getByAltText("Page 4 of Invented Book")).toHaveAttribute("src", "blob:marked"));
    expect(fetchEvidencePage).toHaveBeenCalledWith({ documentId: "doc_1", page: 4, quote: "The lid is round.", findQuote: true });
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("outlined on the page");
    expect(asked).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(screen.getByAltText("Page 5 of Invented Book")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Back to page 4" }));
    await waitFor(() => expect(screen.getByAltText("Page 4 of Invented Book")).toHaveAttribute("src", "blob:marked"));
    expect(asked).toEqual(["/api/documents/doc_1/pages/5/image"]);
  });

  it("a file that takes long says it is being prepared, and a second press asks for no second one", async () => {
    let done: (v: Awaited<ReturnType<typeof core.downloadReport>>) => void = () => undefined;
    const ask = vi.spyOn(core, "downloadReport").mockImplementation(() => new Promise((resolve) => { done = resolve; }));
    render(page);
    fireEvent.click(screen.getByText("form.docx"));
    fireEvent.click(screen.getByText("form.docx"));
    expect(ask).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/^Preparing your file/, {}, { timeout: 2000 })).toBeInTheDocument();
    done({ ok: false, failure: { kind: "server" } } as never);
    expect(await screen.findByText(/The file could not be made/)).toBeInTheDocument();
    expect(screen.queryByText(/^Preparing your file/)).toBeNull();
    fireEvent.click(screen.getByText("form.docx"));
    expect(ask).toHaveBeenCalledTimes(2); // after a failure it can be asked for again
  });

  it("shows the plain page when the marked one cannot be had", async () => {
    vi.spyOn(client, "fetchImageObjectUrl").mockResolvedValue({ url: "blob:plain", answerLocated: null, marksLocated: null, marksTotal: null });
    vi.mocked(fetchEvidencePage).mockResolvedValue(NONE);
    render(quoted);
    fireEvent.click(screen.getByText("Open page 4"));
    await waitFor(() => expect(screen.getByAltText("Page 4 of Invented Book")).toHaveAttribute("src", "blob:plain"));
    expect(screen.getByTestId("drawing-location")).toHaveTextContent("Location not marked");
  });

  it("says so when the page cannot be shown, and offers the file", async () => {
    vi.spyOn(client, "fetchImageObjectUrl").mockResolvedValue({ url: null, answerLocated: null, marksLocated: null, marksTotal: null });
    render(page);
    fireEvent.click(screen.getByText("Open page 49"));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Page 49 cannot be shown here"));
    expect(screen.getByRole("button", { name: "Download the file" })).toBeEnabled();
  });

  it.each([["#page=12-13", 12], ["#page=0", null], ["", null], ["?download=true#page=7", 7]])("a page range, page 0 and a missing page (%s) still open the document", async (tail, page) => {
    vi.mocked(fetchEvidencePage).mockResolvedValue({ ...NONE, url: "blob:marked", located: true, page: 5, refused: null, note: "The quoted words are on page 5." });
    render(<><a href={`/api/documents/doc_1/original${tail}`} data-quote="The lid is round." title="Open Invented Book">source</a><AppFileLinks /></>);
    fireEvent.click(screen.getByText("source"));
    await waitFor(() => expect(screen.getByAltText("Page 5 of Invented Book")).toHaveAttribute("src", "blob:marked"));
    expect(vi.mocked(fetchEvidencePage).mock.lastCall![0].page).toBe(page);
    expect(screen.getByText("The quoted words are on page 5.")).toBeInTheDocument();
  });

  it("a refusal is said with its reason, once, with the quoted words and the file offered; never asked again", async () => {
    const plain = vi.spyOn(client, "fetchImageObjectUrl");
    vi.mocked(fetchEvidencePage).mockResolvedValue({ ...NONE, refused: "no_page", reason: "The file has 3 pages, so it has no page 4." });
    render(quoted);
    fireEvent.click(screen.getByText("Open page 4"));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Page 4 cannot be shown here. The file has 3 pages, so it has no page 4. Use Download the file."));
    expect(screen.getByTestId("quoted-words")).toHaveTextContent("The lid is round.");
    expect(screen.queryByTestId("drawing-unavailable")).toBeNull();
    expect(screen.getByRole("button", { name: "Download the file" })).toBeEnabled();
    expect(plain).not.toHaveBeenCalled();
  });

  it("an attached PDF or picture is shown in the app; a link that says download saves it", async () => {
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:file"), revokeObjectURL: vi.fn() }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    vi.spyOn(core, "downloadReport").mockResolvedValue({ ok: true, blob: new Blob(["x"], { type: "application/pdf" }), filename: "sketch.pdf", filenameFromServer: true });
    render(<><a href="/api/technical-queries/q1/attachments/a2/original">sketch.pdf</a><a href="/api/technical-queries/q1/returned" download>save it</a><AppFileLinks /></>);
    fireEvent.click(screen.getByText("save it"));
    await waitFor(() => expect(HTMLAnchorElement.prototype.click).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByText("sketch.pdf"));
    await waitFor(() => expect(screen.getByTestId("file-frame")).toHaveAttribute("src", "blob:file"));
    fireEvent.click(screen.getByRole("button", { name: "Close (Esc)" }));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:file");
  });

  it("an expired session is said in words", async () => {
    vi.spyOn(core, "downloadReport").mockResolvedValue({ ok: false, failure: { kind: "unauthenticated" } });
    render(page);
    fireEvent.click(screen.getByText("form.docx"));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("You are signed out"));
  });

  it("every refusal of the server is one plain sentence", () => {
    const say = core.pageRefusal;
    expect(say(404, "page 9 is out of range (document has 1)")).toBe("The file has 1 page, so it has no page 9.");
    expect(say(404, "no document with that id")).toBe(say(403, "")); // a hidden paper reads as one that is not there
    expect(say(404, "this kind of file has no printed pages to show")).toMatch(/no fixed pages/);
    expect(say(404, "the stored original is no longer on disk")).toMatch(/not on this computer/);
    expect(say(404, "this Word file's page cannot be drawn: it took too long")).toBe("This Word file's page cannot be drawn: it took too long.");
    expect(say(401, "x")).toMatch(/signed out/);
    expect(say(502, "x")).toMatch(/did not answer/);
    for (const [status, text] of [[500, "{\"detail\":1}"], [422, "x"]] as const) expect(say(status, text)).toBe("The page could not be drawn. Try again.");
  });

  it("fetches any other file with the sign-in and says in words what is refused", async () => {
    const get = vi.spyOn(core, "downloadReport").mockResolvedValue({ ok: false, failure: { kind: "unavailable" } });
    render(page);
    fireEvent.click(screen.getByText("form.docx"));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("This file cannot be opened"));
    expect(get).toHaveBeenCalledWith("/technical-queries/q1/attachments/a1/original", "form.docx");
  });

  it("leaves a link to another place alone", () => {
    render(page);
    const outside = screen.getByText("outside");
    outside.addEventListener("click", (e) => { expect(e.defaultPrevented).toBe(false); e.preventDefault(); });
    fireEvent.click(outside);
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
