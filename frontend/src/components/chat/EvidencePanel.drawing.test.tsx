import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as client from "../../api/client";
import type { AnswerPassage } from "../../types/api";
import { EvidencePanel } from "./EvidencePanel";

// A cited drawing page opens as the real picture in the side panel; a page the person may not open is never drawn and never asked for twice.
const page = (id: string, n: number): AnswerPassage => ({
  chunk_id: `c-${id}-${n}`, document_id: id, filename: `${id}.pdf`, page_start: n, page_end: n, section: null, text: "Invented text.",
  highlight: null, match_span: null, chunks_joined: 1, text_source: "extracted", ocr_min_conf: null, ocr_alphabet_violations: 0,
  ocr_alphabet_sample: null, kind: "prose", score: 1, identifier_hits: [],
} as unknown as AnswerPassage);
const passages = [page("doc_ok", 3), page("doc_secret", 1), page("doc_ok", 5)];

function Harness({ highlights }: { highlights?: Parameters<typeof EvidencePanel>[0]["highlights"] }) {
  const [i, setI] = useState(0);
  return <EvidencePanel passages={passages} selected={i} onSelect={setI} onClose={() => {}} highlights={highlights} />;
}

afterEach(() => vi.restoreAllMocks());

describe("the evidence panel's drawing viewer", () => {
  it("shows the page picture with zoom, thumbnails for the other cited pages, and a refused page as unavailable", async () => {
    const spy = vi.spyOn(client, "fetchImageObjectUrl").mockImplementation(async (url: string) =>
      url.includes("doc_secret") ? { url: null, answerLocated: null, marksLocated: null, marksTotal: null } : { url: `blob:${url}`, answerLocated: null, marksLocated: null, marksTotal: null });
    render(<Harness highlights={[{ page: 3, bbox: [0.1, 0.1, 0.4, 0.2], label: "Pump P-101" }]} />);
    await waitFor(() => expect(screen.getByAltText("Page 3 of doc_ok.pdf")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Zoom in" })).toBeInTheDocument();
    expect(screen.getByTestId("evidence-box")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByTestId("page-thumb").length).toBe(3));

    await userEvent.click(screen.getByRole("button", { name: "2" }));
    await waitFor(() => expect(screen.getByTestId("drawing-unavailable")).toBeInTheDocument());
    expect(screen.queryByAltText("Page 1 of doc_secret.pdf")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "3" }));
    await userEvent.click(screen.getByRole("button", { name: "2" }));
    await userEvent.click(screen.getByRole("button", { name: "1" }));
    await waitFor(() => expect(screen.getByAltText("Page 3 of doc_ok.pdf")).toBeInTheDocument());
    const asked = spy.mock.calls.map((c) => c[0]);
    expect(asked.filter((u) => u.includes("doc_secret"))).toHaveLength(1); // the refused page, asked once
    expect(new Set(asked).size).toBe(asked.length); // no page fetched twice
  });
});
