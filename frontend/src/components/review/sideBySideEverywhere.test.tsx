/**
 * R21 side by side from EVERY page reference (owner, 2 Dec 2026). Each surface of the general review's page has a clickable page
 * reference that opens the side-by-side view with the right document and page; a reference with a rule book clause opens both
 * sides, one without opens the paper alone and the right pane says why; a quote not found draws no box and says so; a document
 * the reader may not open is said, never named; the old finding-based view is untouched. Invented values only.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { GeneralLine, GeneralReview } from "../../api/generalReview";
import type { DocumentRecord, ReviewFinding } from "../../types/api";
import { CommentCards } from "./general/CommentCards";
import { HowReviewMade } from "./general/HowReviewMade";
import { PagesUnderstoodPanel } from "./general/PagesUnderstood";
import { SideBySideEvidence } from "./SideBySideEvidence";
import { OpenSides, useSideBySide } from "./sides";

const evidencePage = vi.fn();
const pagesOf = vi.fn();
const findingEvidence = vi.fn();

vi.mock("../../api/evidencePage", () => ({ fetchEvidencePage: (...a: unknown[]) => evidencePage(...a) }));
vi.mock("../../api/documents", async (orig) => ({
  ...(await orig<typeof import("../../api/documents")>()),
  pagesOf: (...a: unknown[]) => pagesOf(...a),
}));
vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  reviews: {
    findingEvidence: (...a: unknown[]) => findingEvidence(...a),
    evidenceImageUrl: (id: string, side: string) => `/api/reviews/findings/${id}/evidence-image?side=${side}`,
  },
}));
vi.mock("../useAuthedImage", () => ({
  useAuthedImage: (url: string | null) => ({ src: url ? "blob:finding" : null, loading: false, failed: false, answerLocated: url ? true : null, marksLocated: null, marksTotal: null }),
}));

const PAPER = "doc-paper";
const BOOK = "doc-book";
const shown = (page: number, located = true, box: string | null = "quote") =>
  ({ url: `blob:p${page}`, located, box: located ? box : null, page, scanned: false, refused: null });

/** The review page: it owns the viewer and hands its parts the opener, as ReviewPageV2 does. */
function Host({ children }: { children: ReactNode }) {
  const sides = useSideBySide();
  return <OpenSides.Provider value={{ paperId: PAPER, open: sides.open }}>{children}{sides.viewer}</OpenSides.Provider>;
}

const line = (n: number, over: Partial<GeneralLine> = {}): GeneralLine => ({
  n, field: `Invented field ${n}`, page: n + 3, label: "Not met", shown_label: "Fail, compared by code", comment: `invented comment ${n}`,
  quote: `invented quote ${n}`, item_id: `C0${n}`, standard: "STD-INV", clause: `6.${n}`, source: "held standard", book_document_id: BOOK,
  severity: "Must fix", title: `Invented title ${n}`, applies_to: [{ page: n + 3, field: `Invented field ${n}`, quote: `invented quote ${n}` }],
  ...over,
});

function review(comments: GeneralLine[], confirmations: GeneralLine[] = []): GeneralReview {
  return {
    paper_document_id: PAPER, run_id: "g1", method: "aim-1", mark: "AI, to be checked", status: "completed",
    identity: { kind: "datasheet", equipment_type: null, subject: "invented" },
    counts: { points: comments.length, comments: comments.length, by_label: {}, boundary: "this paper, this review", confirmations: confirmations.length },
    comments, confirmations, points: [...comments, ...confirmations], books: [], not_held: [], unlisted_books: { count: 0, sentence: null },
    checklist: { key: null, items: null, reused: null, built_from: null }, cost: { usd: null },
    completeness: { ok: true, page: 1, database: 1, file_rows: 1, sentence: null },
  } as GeneralReview;
}

const viewer = async () => screen.findByTestId("side-by-side");
const pane = (name: RegExp) => within(screen.getByRole("group", { name }));

beforeEach(() => {
  evidencePage.mockReset();
  pagesOf.mockReset();
  findingEvidence.mockReset();
  // as the server answers: a box only when words were given (a quote, or a clause whose sentence is boxed)
  evidencePage.mockImplementation(async (ask: { page: number | null; quote: string | null; clause: string | null }) =>
    shown(ask.page ?? 12, Boolean(ask.quote || ask.clause), ask.page == null ? "clause_text" : "quote"));
});

describe("1. the comments on the review page", () => {
  it("a comment's page chip opens the paper's page with its quote AND the rule book's clause", async () => {
    render(<Host><CommentCards review={review([line(1)])} mark="AI, to be checked" onViewPage={vi.fn()} renderPlain={() => null} /></Host>);
    fireEvent.click(screen.getByRole("button", { name: "page 4" }));
    await viewer();
    await waitFor(() => expect(evidencePage).toHaveBeenCalledTimes(2));
    expect(evidencePage).toHaveBeenCalledWith({ documentId: PAPER, page: 4, quote: "invented quote 1", clause: null });
    expect(evidencePage).toHaveBeenCalledWith({ documentId: BOOK, page: null, quote: null, clause: "6.1" });
    expect(pane(/The paper/).getByText("The paper, page 4")).toBeInTheDocument();
    expect(pane(/The rule book/).getByText("STD-INV, clause 6.1")).toBeInTheDocument();
    expect(await pane(/The rule book/).findByText("The cited clause is boxed on the page.")).toBeInTheDocument();
    expect(pane(/The paper/).getByRole("img", { name: "The paper page 4" })).toHaveAttribute("src", "blob:p4");
  });

  it("drawn on its own (no viewer above), the chip keeps its older page link", () => {
    const onViewPage = vi.fn();
    render(<CommentCards review={review([line(1)])} mark="AI, to be checked" onViewPage={onViewPage} renderPlain={() => null} />);
    fireEvent.click(screen.getByRole("button", { name: "page 4" }));
    expect(onViewPage).toHaveBeenCalledWith(4);
    expect(screen.queryByTestId("side-by-side")).toBeNull();
  });
});

describe("2. the step proofs of How this review was made", () => {
  it("a point's page in the proof table opens that page beside its clause", async () => {
    const r = review([line(1), line(2)]);
    render(<Host><HowReviewMade review={r} /></Host>);
    fireEvent.click(screen.getByRole("button", { name: /Checked each point/ }));
    fireEvent.click(within(screen.getByTestId("how-checks")).getByRole("button", { name: "page 5" }));
    await viewer();
    await waitFor(() => expect(evidencePage).toHaveBeenCalledWith({ documentId: PAPER, page: 5, quote: "invented quote 2", clause: null }));
    expect(evidencePage).toHaveBeenCalledWith({ documentId: BOOK, page: null, quote: null, clause: "6.2" });
  });
});

describe("3. the page-by-page list", () => {
  it("a row opens the paper's page alone, and the right pane says why there is no rule book page", async () => {
    pagesOf.mockResolvedValue({ ok: true, data: {
      run_id: "g1", record: "listed", record_words: null, other_parts_not_read: [],
      totals: { pages: 2, read: 2, not_read: 0, picture_part_not_read: 0, comments_on_pages: 1, comments_sent: 1, comments_without_page: 0 },
      pages: [
        { page: 1, how: "text", why: null, part_not_read: null, comments: 0, tags: 0, not_recorded_by_run: false, sentence: "Page 1: read from its text" },
        { page: 2, how: "text", why: null, part_not_read: null, comments: 1, tags: 0, not_recorded_by_run: false, sentence: "Page 2: read from its text; 1 comment comes from it" },
      ],
    } });
    render(<Host><PagesUnderstoodPanel runId="g1" /></Host>);
    fireEvent.click(await screen.findByRole("button", { name: "page 2" }));
    await viewer();
    await waitFor(() => expect(evidencePage).toHaveBeenCalledTimes(1));
    expect(evidencePage).toHaveBeenCalledWith({ documentId: PAPER, page: 2, quote: null, clause: null });
    expect(await pane(/The paper/).findByText("No words were given to box, so the page is shown as it is.")).toBeInTheDocument();
    expect(pane(/The rule book/).getByTestId("side-missing")).toHaveTextContent("no rule book applies to it, so only the paper's page is shown");
    expect(pane(/The rule book/).queryByRole("img")).toBeNull(); // never the other side's page
  });
});

describe("4. the points to confirm", () => {
  it("a point to confirm opens its page; one with no rule book shows the paper alone and says why", async () => {
    const confirm = line(7, { severity: "Please confirm", book_document_id: null, source: "engineering knowledge", standard: "", clause: "" });
    render(<Host><CommentCards part="confirmations" review={review([], [confirm])} mark="AI, to be checked" onViewPage={vi.fn()} renderPlain={() => null} /></Host>);
    fireEvent.click(screen.getByRole("button", { name: "page 10" }));
    await viewer();
    await waitFor(() => expect(evidencePage).toHaveBeenCalledTimes(1));
    expect(evidencePage).toHaveBeenCalledWith({ documentId: PAPER, page: 10, quote: "invented quote 7", clause: null });
    expect(pane(/The rule book/).getByTestId("side-missing")).toHaveTextContent("does not rest on a rule book we hold, so only the paper's page is shown");
  });
});

describe("the view itself", () => {
  const refs = { left: { documentId: PAPER, page: 3, quote: "invented words not on the page", label: "The paper, page 3" },
    right: { documentId: BOOK, page: null, clause: "9.9", label: "STD-INV, clause 9.9" } };

  it("a quote not found on the page draws no box and says so in a plain sentence", async () => {
    evidencePage.mockImplementation(async (ask: { page: number | null }) => (ask.page === 3 ? shown(3, false) : shown(12, true, "clause_text")));
    render(<SideBySideEvidence refs={refs} />);
    expect(await pane(/The paper/).findByTestId("evidence-located"))
      .toHaveTextContent("The cited text could not be placed on this page, so no box is drawn - read the page itself.");
    expect(pane(/The paper/).getByRole("img")).toBeInTheDocument(); // the page is still shown, unboxed
  });

  it("a rule book the reader may not open is said in its own pane, never named, and the paper still shows", async () => {
    evidencePage.mockImplementation(async (ask: { documentId: string }) =>
      (ask.documentId === BOOK ? { url: null, located: null, box: null, page: null, scanned: false, refused: "hidden" } : shown(3)));
    render(<SideBySideEvidence refs={refs} />);
    expect(await pane(/The rule book/).findByRole("alert")).toHaveTextContent("This page is in a document you may not open here");
    expect(pane(/The rule book/).queryByText(/doc-book/)).toBeNull();
    expect(await pane(/The paper/).findByRole("img")).toHaveAttribute("src", "blob:p3");
  });

  it("a Word paper's page shows the server's plain note, and a Word page that cannot be drawn says why (never blank)", async () => {
    const note = "the page as printed may differ from the Word file's page 4: the text was not found on it, so the page with the same number is shown";
    evidencePage.mockImplementation(async (ask: { documentId: string }) =>
      (ask.documentId === BOOK
        ? { url: null, located: null, box: null, page: null, scanned: false, refused: "no_page", why: "this Word file's page cannot be drawn: LibreOffice is not installed on this computer" }
        : { ...shown(4, false), note }));
    render(<SideBySideEvidence refs={refs} />);
    expect(await pane(/The paper/).findByTestId("word-page-note")).toHaveTextContent("The page as printed may differ from the Word file's page 4");
    expect(await pane(/The rule book/).findByRole("alert")).toHaveTextContent("LibreOffice is not installed on this computer");
  });

  it("a clause not in the rule book says so", async () => {
    evidencePage.mockImplementation(async (ask: { documentId: string }) =>
      (ask.documentId === BOOK ? { url: null, located: null, box: null, page: null, scanned: false, refused: "no_clause" } : shown(3)));
    render(<SideBySideEvidence refs={refs} />);
    expect(await pane(/The rule book/).findByRole("alert")).toHaveTextContent("That clause was not found in this rule book");
  });

  it("the old finding-based view still asks the finding's own route, never the page reference route", async () => {
    findingEvidence.mockResolvedValue({ ok: true, data: {
      finding_id: "f-1",
      submittal: { document_id: "d-s", filename: "s.pdf", page: 2, box: "quote", reason: null, scan: null },
      standard: { document_id: "d-t", filename: "t.pdf", page: 12, box: "clause_text", reason: null, scan: null },
    } });
    const finding = { id: "f-1", contractor_page: 2, standard_page: 12, contractor_evidence_text: "95 dB(A)",
      requirement_source_text: "Noise shall not exceed 90 dB(A)." } as unknown as ReviewFinding;
    render(<SideBySideEvidence finding={finding} submittal={{ id: "d-s", filename: "s.pdf" } as DocumentRecord}
      standard={{ id: "d-t", filename: "t.pdf" } as DocumentRecord} onClose={vi.fn()} />);
    expect(screen.getByRole("region", { name: "Submittal and standard side by side" })).toBeInTheDocument();
    expect(await within(screen.getByRole("group", { name: "Standard" })).findByRole("img", { name: "Standard page 12" })).toBeInTheDocument();
    expect(findingEvidence).toHaveBeenCalledWith("f-1");
    expect(evidencePage).not.toHaveBeenCalled();
  });
});
