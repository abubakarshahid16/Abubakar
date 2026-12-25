/** The reply inside the contractor's own document (owner, 22 Dec 2026). Invented values only. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TechnicalQueryReturnedDocument } from "./TechnicalQueryReturnedDocument";

const api = vi.hoisted(() => ({ returnedDocument: vi.fn(), lookedAtRecord: vi.fn(), returnedDocumentView: vi.fn(), sendTest: vi.fn(), startGmailSend: vi.fn(), testAddress: vi.fn(), setTestAddress: vi.fn() }));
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
    expect(screen.getByTestId("returned-download")).toHaveTextContent(/^Download Word$/);
    expect(screen.getByTestId("returned-download").className).not.toContain("kit-btn--primary");  // a draft is never the main action
    expect(screen.queryByTestId("reply-email-open")).toBeNull();
    expect(screen.queryByTestId("prepare-email")).toBeNull();
    expect(screen.getByTestId("contractor-later")).toHaveTextContent("After the approval: the e-mail to the contractor");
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
    expect(email).toHaveTextContent("Prepare email");
    expect(screen.queryByTestId("reply-email-cc")).toBeNull();
    expect(screen.queryByTestId("returned-label")).toBeNull();
    expect(screen.getByTestId("reply-email")).toHaveTextContent("Not sent: the app sends no email");
    fireEvent.click(screen.getByTestId("reply-copy"));
    await waitFor(() => expect(write).toHaveBeenCalledWith(APPROVED.reply_text));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
  });

  it("a PDF form can also be downloaded as Word, with its layout limit said; the PDF stays the main download", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, kind: "pdf", choices: [{ attachment_id: "a1", filename: "form.pdf", kind: "pdf" }] } });
    const { unmount } = render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    const word = await screen.findByTestId("returned-word");
    expect(word.getAttribute("href")).toBe("/api/technical-queries/q1/returned-document/word?attachment_id=a1");
    expect(word.className).not.toContain("kit-btn--primary");
    expect(screen.getByTestId("returned-download")).toHaveTextContent("Download PDF");
    expect(screen.getByTestId("returned-word-note")).toHaveTextContent("its layout can differ");
    expect(screen.getByTestId("returned-word-note")).not.toHaveTextContent("also brought a Word file");
    unmount();
    api.returnedDocument.mockResolvedValue({ ok: true, data: APPROVED });  // a Word form is given back as Word already
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    await screen.findByTestId("returned-download");
    expect(screen.queryByTestId("returned-word")).toBeNull();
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

  it("a reply already on record holds the e-mail until the person says they looked at it", async () => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, email_ready: false, email_why_not: "A reply is on record.", email_on_record: true } });
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
    expect(await screen.findByTestId("reply-email-why")).toHaveTextContent("A reply is on record.");
    api.lookedAtRecord.mockResolvedValue({ ok: true, data: {} });
    api.returnedDocument.mockResolvedValue({ ok: true, data: APPROVED });
    fireEvent.click(screen.getByTestId("looked-at-record"));
    expect(await screen.findByTestId("reply-email-open")).toBeInTheDocument();
    expect(api.lookedAtRecord).toHaveBeenCalledWith("q1");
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
    expect(await screen.findByTestId("returned-download")).toHaveTextContent("Download Word (reply letter)");
    await waitFor(() => expect(onKind).toHaveBeenLastCalledWith("letter"));
  });

  it("offers no reply letter while the form is still being made", async () => {
    let done: (value: unknown) => void = () => {};
    api.returnedDocument.mockReturnValue(new Promise((resolve) => { done = resolve; }));
    render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" letter={<a href="#letter">Plain letter</a>} />);
    expect(await screen.findByText("Making the document\u2026", { selector: "p.mt-2" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Plain letter" })).toBeNull();
    done({ ok: true, data: APPROVED });
    expect(await screen.findByRole("link", { name: "Plain letter" })).toHaveAttribute("href", "#letter");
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

const TEST_SEND = {
  ready: true, why_not: null as string | null, to: "tq.desk@example.com", subject: "[TEST] Re: QN-0903 pump seal", attachment: "QN-0903 form.docx",
  mailbox_id: "mb", draft_id: "d1", needs_permission: false, can_grant: false, last: null as { state: string; words: string; at: string | null } | null,
  test_to: null as string | null, test_last: null as { state: string; words: string; at: string | null } | null, can_set_test_address: false,
};

describe("a test copy of the approved reply to the engineer's own mailbox", () => {
  beforeEach(() => vi.clearAllMocks());
  const show = (test_send: typeof TEST_SEND | null, over = {}) => {
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, ...over, test_send } });
    return render(<TechnicalQueryReturnedDocument queryId="q1" status="approved" draftId="d1" />);
  };

  it("the switch off or the reply not approved: nothing of it is shown", async () => {
    const { unmount } = show(null);
    expect(await screen.findByTestId("reply-email")).toHaveTextContent("the app sends no email");
    expect(screen.queryByTestId("test-send")).toBeNull();
    unmount();
    show({ ...TEST_SEND, ready: false }, { approved: false, label: DRAFT.label });
    await screen.findByTestId("returned-download");
    expect(screen.queryByTestId("test-send")).toBeNull();
  });

  it("shows the exact address, confirms To, subject and file, sends once and shows the result with its time", async () => {
    show(TEST_SEND);
    expect(await screen.findByTestId("test-send-to")).toHaveTextContent("To tq.desk@example.com only. The contractor is not emailed.");
    expect(document.querySelectorAll(".kit-btn--primary")).toHaveLength(1);  // the download stays the one main action
    fireEvent.click(screen.getByTestId("test-send-open"));
    expect(api.sendTest).not.toHaveBeenCalled();
    const confirm = screen.getByTestId("test-send-confirm");
    for (const words of [TEST_SEND.to, TEST_SEND.subject, TEST_SEND.attachment]) expect(confirm).toHaveTextContent(words);
    api.sendTest.mockResolvedValue({ ok: true, data: { sent: true, state: "sent", words: "Sent to your mailbox as a test.", at: "2026-12-22T09:00:00Z" } });
    fireEvent.click(screen.getByTestId("test-send-yes"));
    fireEvent.click(screen.getByTestId("test-send-yes"));  // a double press
    expect(await screen.findByTestId("test-send-result")).toHaveTextContent(/Sent to your mailbox as a test\. 22 Dec 2026, \d\d:00\./);
    expect(api.sendTest).toHaveBeenCalledTimes(1);
    expect(api.sendTest).toHaveBeenCalledWith("q1", { draft_id: "d1", mailbox_id: "mb", to: TEST_SEND.to, idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/), attachment_id: "a1", send_again: false });
    expect(screen.queryByTestId("test-send-confirm")).toBeNull();
    expect(screen.getByTestId("test-send-open")).toHaveTextContent("again");
  });

  it("no answer: the box stays open and the next press uses the same key", async () => {
    show(TEST_SEND);
    fireEvent.click(await screen.findByTestId("test-send-open"));
    api.sendTest.mockResolvedValue({ ok: false, error: { message: "The server did not answer." } });
    fireEvent.click(screen.getByTestId("test-send-yes"));
    expect(await screen.findByTestId("test-send-error")).toHaveTextContent("did not answer");
    fireEvent.click(screen.getByTestId("test-send-yes"));
    await waitFor(() => expect(api.sendTest).toHaveBeenCalledTimes(2));
    expect(api.sendTest.mock.calls[1][1].idempotency_key).toBe(api.sendTest.mock.calls[0][1].idempotency_key);
    await waitFor(() => expect(screen.getByTestId("test-send-no")).toBeEnabled());
    fireEvent.click(screen.getByTestId("test-send-no"));
    expect(screen.queryByTestId("test-send-confirm")).toBeNull();
  });

  it("already sent: says so before sending again, and tells the server the person confirmed", async () => {
    show({ ...TEST_SEND, last: { state: "sent", words: "Sent to your mailbox as a test.", at: "2026-12-22T09:00:00Z" } });
    fireEvent.click(await screen.findByTestId("test-send-open"));
    expect(screen.getByTestId("test-send-confirm")).toHaveTextContent("already sent to this address");
    api.sendTest.mockResolvedValue({ ok: true, data: { sent: false, state: "uncertain", words: "It is not known whether the test copy was sent.", at: null } });
    fireEvent.click(screen.getByTestId("test-send-yes"));
    expect(await screen.findByText(/It is not known/)).toBeInTheDocument();
    expect(api.sendTest.mock.calls[0][1].send_again).toBe(true);
  });

  it("no permission yet: one line and a button for the person who can give it", async () => {
    const why = "Google has not yet given the app permission to send from this mailbox.";
    const { unmount } = show({ ...TEST_SEND, ready: false, why_not: why, needs_permission: true, can_grant: true });
    expect(await screen.findByTestId("test-send-why")).toHaveTextContent(why);
    expect(screen.queryByTestId("test-send-open")).toBeNull();
    api.startGmailSend.mockResolvedValue({ ok: false, error: { message: "not now" } });
    fireEvent.click(screen.getByTestId("test-send-allow"));
    expect(await screen.findByTestId("test-send-error")).toHaveTextContent("not now");
    expect(api.startGmailSend).toHaveBeenCalledWith("mb");
    unmount();
    show({ ...TEST_SEND, ready: false, why_not: why, needs_permission: true, can_grant: false });
    expect(await screen.findByTestId("test-send-why")).toHaveTextContent("The administrator who connected the mailbox can give it.");
    expect(screen.queryByTestId("test-send-allow")).toBeNull();
  });

  it("with a test address set: it is the default, the confirm step shows it, and my mailbox can be chosen with its own last result", async () => {
    show({ ...TEST_SEND, test_to: "tester@example.org", last: { state: "sent", words: "Sent as a test.", at: null } });
    const choice = await screen.findByTestId("test-send-choice");
    expect(choice).toHaveValue("test");
    expect(screen.getByTestId("test-send-to")).toHaveTextContent("To tester@example.org only. The contractor is not emailed.");
    expect(screen.queryByTestId("test-send-result")).toBeNull();
    expect(screen.queryByTestId("test-address")).toBeNull();  // not an administrator
    fireEvent.click(screen.getByTestId("test-send-open"));
    expect(screen.getByTestId("test-send-confirm")).toHaveTextContent("To: tester@example.org");
    expect(screen.queryByTestId("test-send-choice")).toBeNull();
    api.sendTest.mockResolvedValue({ ok: true, data: { sent: true, state: "sent", words: "Sent as a test.", at: null } });
    fireEvent.click(screen.getByTestId("test-send-yes"));
    await screen.findByTestId("test-send-result");
    expect(api.sendTest.mock.calls[0][1]).toMatchObject({ to: "tester@example.org", mailbox_id: "mb", send_again: false });
    fireEvent.change(screen.getByTestId("test-send-choice"), { target: { value: "own" } });
    fireEvent.click(screen.getByTestId("test-send-open"));
    expect(screen.getByTestId("test-send-confirm")).toHaveTextContent("To: tq.desk@example.com");
    fireEvent.click(screen.getByTestId("test-send-yes"));
    await waitFor(() => expect(api.sendTest).toHaveBeenCalledTimes(2));
    expect(api.sendTest.mock.calls[1][1]).toMatchObject({ to: "tq.desk@example.com", send_again: true });
  });

  it("an administrator sets and clears the test address; a refusal is shown in the server's words", async () => {
    api.testAddress.mockResolvedValue({ ok: true, data: { address: null, set_by: null, set_at: null, problem: null } });
    show({ ...TEST_SEND, can_set_test_address: true });
    const field = await screen.findByLabelText("Test address");
    expect(screen.queryByTestId("test-send-choice")).toBeNull();
    expect(screen.queryByTestId("test-address-clear")).toBeNull();
    fireEvent.change(field, { target: { value: "ann@example.com" } });
    api.setTestAddress.mockResolvedValueOnce({ ok: false, error: { message: "This address cannot be the test address." } });
    fireEvent.click(screen.getByTestId("test-address-not-contractor"));
    fireEvent.click(screen.getByTestId("test-address-save"));
    expect(await screen.findByTestId("test-address-problem")).toHaveTextContent("cannot be the test address");
    fireEvent.change(field, { target: { value: "tester@example.org" } });
    const stored = { address: "tester@example.org", set_by: "u1", set_at: "x", problem: null };
    api.setTestAddress.mockResolvedValue({ ok: true, data: stored });
    api.testAddress.mockResolvedValue({ ok: true, data: stored });
    api.returnedDocument.mockResolvedValue({ ok: true, data: { ...APPROVED, test_send: { ...TEST_SEND, can_set_test_address: true, test_to: "tester@example.org" } } });
    fireEvent.click(screen.getByTestId("test-address-not-contractor"));
    fireEvent.click(screen.getByTestId("test-address-save"));
    expect(await screen.findByTestId("test-send-choice")).toHaveValue("test");  // the page was loaded again
    expect(api.setTestAddress).toHaveBeenLastCalledWith("tester@example.org", true);
    fireEvent.click(await screen.findByTestId("test-address-clear"));
    await waitFor(() => expect(api.setTestAddress).toHaveBeenLastCalledWith(null, false));
  });
});
