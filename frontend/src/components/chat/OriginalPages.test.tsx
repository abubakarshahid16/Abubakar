import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as client from "../../api/client";
import { OriginalPages } from "./OriginalPages";

afterEach(() => vi.restoreAllMocks());

describe("the original page of a drawing", () => {
  it("shows the document's own page picture and names the document and page, never a sketch", async () => {
    vi.spyOn(client, "fetchImageObjectUrl").mockImplementation(async (url: string) => ({ url: `blob:${url}`, answerLocated: null, marksLocated: null, marksTotal: null }));
    render(<OriginalPages pages={[{ document_id: "ctr_orig", page: 4, name: "INV-CTR-100.pdf", why: "a page read as a picture" }]} />);
    expect(screen.getByTestId("original-page")).toHaveTextContent("INV-CTR-100.pdf, page 4");
    expect(screen.getByTestId("original-page")).toHaveTextContent("not a sketch");
    await waitFor(() => expect(screen.getByAltText("Page 4 of INV-CTR-100.pdf")).toBeInTheDocument());
  });
  it("shows a refused page as unavailable and never draws it", async () => {
    vi.spyOn(client, "fetchImageObjectUrl").mockResolvedValue({ url: null, answerLocated: null, marksLocated: null, marksTotal: null });
    render(<OriginalPages pages={[{ document_id: "ctr_denied", page: 1, name: "INV-X.pdf" }]} />);
    await waitFor(() => expect(screen.getByTestId("drawing-unavailable")).toBeInTheDocument());
    expect(screen.queryByAltText("Page 1 of INV-X.pdf")).toBeNull();
  });
  it("renders nothing when there are no pages", () => {
    const { container } = render(<OriginalPages pages={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
