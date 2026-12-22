/** The reply inside the contractor's own document (owner, 22 Dec 2026). Invented values only. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueryReturnedDocument } from "./TechnicalQueryReturnedDocument";

const api = vi.hoisted(() => ({ returnedDocument: vi.fn(), returnedDocumentView: vi.fn() }));
vi.mock("../api/client", async (orig) => ({ ...(await orig<typeof import("../api/client")>()), technicalQueriesApi: api }));

const DRAFT = {
  kind: "word", approved: false, label: "AI draft, to be checked by an engineer", filename: "TQ-90012 form-DRAFT.docx",
  sentence: "Written into: the contractor's Word form, table 1, row 4, the box beside 'Company response'.", placed: "in_form",
  fallback: null, attachment_id: "a1", choices: [{ attachment_id: "a1", filename: "TQ-90012 form.docx", kind: "word" }],
  email_enabled: true, email_caution: null as string | null, email_ready: false, email_why_not: "The reply email is made after an engineer approves the reply.",
  email_how: "Open the file in your mail program (Outlook, Apple Mail or Thunderbird), and check it.", reply_text: null,
  email_to: "ann@contractor.test", email_to_from: "the original sender of this query", email_cc: [] as string[],
};
const APPROVED = { ...DRAFT, approved: true, label: null, filename: "TQ-90012 form.docx", email_ready: true, email_why_not: null,
  reply_text: "Dear Sir or Madam,\n\nCOMPANY accepts plan 53B.\n\nPlease see the attached form.\n" };

describe("the reply inside the contractor's own document", () => {
  beforeEach(() => vi.clearAllMocks());

  it("before approval: the draft label, where the answer was written, open and download, and no email", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: DRAFT });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="awaiting_review" draftId="d1" />);
    expect(await screen.findByTestId("returned-label")).toHaveTextContent("AI draft, to be checked by an engineer. Not for sending");
    expect(screen.getByTestId("returned-sentence")).toHaveTextContent("table 1, row 4, the box beside 'Company response'");
    expect(screen.getByTestId("returned-download").getAttribute("href")).toBe("/api/technical-queries/q1/returned-document/file?attachment_id=a1");
    expect(screen.getByTestId("returned-download")).toHaveTextContent("Download the form with the reply (Word)");
    expect(screen.getByTestId("returned-download").className).not.toContain("kit-btn--primary");  // a draft is never the main action
    expect(screen.queryByTestId("reply-email-open")).toBeNull();
    expect(screen.getByTestId("reply-email-why")).toHaveTextContent("after an engineer approves");
    expect(screen.queryByTestId("returned-choice")).toBeNull();  // one form: nothing to choose
  });

  it("after approval: the one primary action downloads the form with the reply; the email file and the text are extras; nothing is sent", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: APPROVED });
    const write = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText: write } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    const email = await screen.findByTestId("reply-email-open");
    expect(email.getAttribute("href")).toBe("/api/technical-queries/q1/reply-email.eml?attachment_id=a1");
    expect(email.className).not.toContain("kit-btn--primary");
    expect(screen.getByTestId("returned-download").className).toContain("kit-btn--primary");
    expect(document.querySelectorAll(".kit-btn--primary")).toHaveLength(1);
    expect(screen.getByTestId("reply-email-to")).toHaveTextContent(
      "The file is addressed to ann@contractor.test, the original sender of this query, with no Cc and no Bcc.");
    expect(email).toHaveTextContent("Download the reply email file (.eml)");
    expect(screen.queryByTestId("reply-email-cc")).toBeNull();
    expect(screen.queryByTestId("returned-label")).toBeNull();
    expect(screen.getByTestId("reply-email")).toHaveTextContent("Not sent: the app sends no email");
    fireEvent.click(screen.getByTestId("reply-copy"));
    await waitFor(() => expect(write).toHaveBeenCalledWith(APPROVED.reply_text));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
  });

  it("names the people the original email was copied to, without putting them on the reply", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_cc: ["copy@contractor.test", "pm@contractor.test"] } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("reply-email-cc")).toHaveTextContent(
      "The latest email received was copied to copy@contractor.test, pm@contractor.test. Add them yourself if needed.");
  });

  it("says plainly when the sender's address cannot be used", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_to: null } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("reply-email-to")).toHaveTextContent("No email file can be made");
  });

  it("the reply-email switch off or the viewer not permitted: no download button, the reason or nothing", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_enabled: false, email_ready: false, email_why_not: "off" } });
    const { unmount } = render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("returned-download")).toBeInTheDocument();
    expect(screen.queryByTestId("reply-email")).toBeNull();
    unmount();
    const why = "Only a technical-query reviewer or the engineer assigned to this query may make the reply email file.";
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_ready: false, email_why_not: why } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("reply-email-why")).toHaveTextContent(why);
    expect(screen.queryByTestId("reply-email-open")).toBeNull();
  });

  it("shows the one-line caution about the address, and no download when the sender has no usable address", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_caution: "Check where the reply should go before you send it." } });
    const { unmount } = render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("reply-email-caution")).toHaveTextContent("Check where the reply should go");
    unmount();
    const none = "The original sender's address could not be read from the received email, so no reply email file is made. Write the reply in your mail program.";
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_ready: false, email_why_not: none, email_to: null } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("reply-email-why")).toHaveTextContent(none);
    expect(screen.queryByTestId("reply-email-open")).toBeNull();
  });

  it("tells the page which file it offers, and the letter fallback names itself", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, kind: "letter", placed: "letter" } });
    const onKind = vi.fn();
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" onKind={onKind} />);
    expect(await screen.findByTestId("returned-download")).toHaveTextContent("Download the reply letter (Word)");
    await waitFor(() => expect(onKind).toHaveBeenLastCalledWith("letter"));
  });

  it("opens the document's pages in the app", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: APPROVED });
    api.returnedDocumentView.mockResolvedValue({ ok: true, data: { pages: ["data:image/png;base64,AAAA", "data:image/png;base64,BBBB"], total_pages: 2, html: null, note: null } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    fireEvent.click(await screen.findByTestId("returned-open"));
    expect(await screen.findAllByTestId("returned-page")).toHaveLength(2);
    expect(screen.getByAltText("Page 1")).toBeInTheDocument();
    // a phone: the page keeps a readable width and the strip scrolls sideways
    expect(screen.getByTestId("returned-pages").className).toContain("overflow-x-auto");
    expect(screen.getByAltText("Page 1").className).toContain("min-w-[40rem]");
  });

  it("opens at the page the reply was written on, and says so", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: APPROVED });
    api.returnedDocumentView.mockResolvedValue({ ok: true, data: { pages: ["data:image/png;base64,AAAA", "data:image/png;base64,BBBB", "data:image/png;base64,CCCC"], total_pages: 3, html: null, note: null, reply_page: 3 } });
    const scrolled = vi.fn();
    window.HTMLElement.prototype.scrollIntoView = scrolled;
    const spy = vi.spyOn(window.HTMLElement.prototype, "scrollIntoView");
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    fireEvent.click(await screen.findByTestId("returned-open"));
    expect(await screen.findByTestId("returned-viewer-at")).toHaveTextContent("Opened at page 3");
    await waitFor(() => expect(spy).toHaveBeenCalled());
    expect(spy.mock.contexts.at(-1)).toBe(screen.getByAltText("Page 3"));
  });

  it("several forms: the engineer picks one", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...DRAFT, choices: [...DRAFT.choices, { attachment_id: "a2", filename: "drawing.pdf", kind: "pdf" }] } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="awaiting_review" draftId="d1" />);
    fireEvent.change(await screen.findByTestId("returned-choice"), { target: { value: "a2" } });
    await waitFor(() => expect(api.returnedDocument).toHaveBeenLastCalledWith("q1", "a2"));
  });

  it("the way-back switch off: nothing is shown", async () => {
    api.returnedDocument.mockResolvedValue({ ok: false, error: { message: "the reply in the contractor's own form is switched off on this computer; use the reply letter" } });
    const { container } = render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    await waitFor(() => expect(container.querySelector("[data-testid=returned-document]")).toBeNull());
  });

  it("a refusal is said in words", async () => {
    api.returnedDocument.mockResolvedValue({ ok: false, error: { message: "the response quotes an attachment you may not read" } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("you may not read");
  });
});
