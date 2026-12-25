/** Corrected Word replies and the two e-mails of a reply (owner, 23 Dec 2026). Invented names; the server is mocked. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { ReturnedDocument } from "../api/technicalQueries";

const api = vi.hoisted(() => ({ loadWordReply: vi.fn(), reviewSent: vi.fn() }));
vi.mock("../api/technicalQueries", async (original) => ({ ...(await original<object>()), technicalQueriesApi: api }));
import { ContractorEmailPreview, InternalReviewEmail } from "./TechnicalQueryEmails";
import { TechnicalQueryWordReplies } from "./TechnicalQueryWordReplies";

const DOC = {
  kind: "word", approved: false, label: "Draft", filename: "form-DRAFT.docx", attachment_id: "a1", choices: [], email_to: "ann@contractor.test",
  email_subject: "Re: CFC-00901", email_body: "Dear Sir or Madam,\n\nThe lining is not required.", email_in_thread: true,
  review: { to: null, to_words: "No address is set.", subject: "Re: CFC-00901", body: "Draft for internal engineering review.", attachment: "form-DRAFT.docx",
    in_thread: true, permitted: true, locked: "The app does not send this e-mail.", draft_id: "d1", status: "Not prepared", sent_at: null },
} as unknown as ReturnedDocument;

beforeEach(() => { api.loadWordReply.mockReset(); api.reviewSent.mockReset(); });

it("loads the files one by one and says what became of each; a refused file never stops the others", async () => {
  api.loadWordReply.mockImplementation(async (file: File) => file.name === "b.docx"
    ? { ok: false, error: { message: "The server did not answer." } }
    : { ok: true, data: { filename: file.name, query_id: `q-${file.name}`, reference: "CFC-901", state: "loaded", words: "Loaded." } });
  const onLoaded = vi.fn();
  const onOpen = vi.fn();
  render(<TechnicalQueryWordReplies onLoaded={onLoaded} onOpen={onOpen} />);
  fireEvent.change(screen.getByTestId("word-replies-files"), { target: { files: ["a.docx", "b.docx", "c.docx"].map((n) => new File(["x"], n)) } });
  await waitFor(() => expect(screen.getByTestId("word-replies-status").textContent).toBe("2 of 3 files in place, 1 refused."));
  expect(onLoaded).toHaveBeenCalledWith(["q-a.docx", "q-c.docx"]);
  expect(screen.getByTestId("word-replies-results").textContent).toContain("b.docx: The server did not answer.");
  fireEvent.click(screen.getAllByText("Open")[0]);
  expect(onOpen).toHaveBeenCalledWith("q-a.docx");
});

it("shows the whole internal review e-mail for the own mail program, and records a sending only after a second yes", async () => {
  api.reviewSent.mockResolvedValue({ ok: true, data: {} });
  const onChanged = vi.fn();
  render(<InternalReviewEmail queryId="q1" doc={DOC} onChanged={onChanged} />);
  const mail = within(screen.getByTestId("internal-review-mail"));
  for (const words of ["No address is set.", "Re: CFC-00901", "form-DRAFT.docx", "Joins the original e-mail", "Draft for internal engineering review."]) expect(mail.getByText(words)).toBeTruthy();
  expect(screen.queryByText("Send for internal review")).toBeNull(); // the app sends the check itself (TechnicalQueryCheckMail)
  expect(screen.getByTestId("internal-review-file").getAttribute("href")).toBe("/api/technical-queries/q1/review-email.eml?attachment_id=a1");
  fireEvent.click(screen.getByTestId("internal-review-sent"));
  expect(api.reviewSent).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Yes, record it"));
  await waitFor(() => expect(onChanged).toHaveBeenCalled());
  expect(api.reviewSent).toHaveBeenCalledWith("q1", "d1");
});

it("does not offer to record a version twice, and offers nothing to a person who may not", () => {
  const { rerender } = render(<InternalReviewEmail queryId="q1" onChanged={vi.fn()} doc={{ ...DOC, review: { ...DOC.review!, sent_at: "2026-12-23T18:00:00Z", status: "Sent for internal review" } }} />);
  expect(screen.queryByTestId("internal-review-sent")).toBeNull();
  expect(screen.getByText(/Do not send it twice/)).toBeTruthy();
  rerender(<InternalReviewEmail queryId="q1" onChanged={vi.fn()} doc={{ ...DOC, review: { ...DOC.review!, permitted: false } }} />);
  expect(screen.queryByTestId("internal-review-file")).toBeNull();
});

it("shows the contractor's e-mail before the approval, with the file name it will have", () => {
  render(<ContractorEmailPreview doc={DOC} />);
  const mail = within(screen.getByTestId("contractor-mail"));
  for (const words of ["ann@contractor.test", "form.docx"]) expect(mail.getByText(words)).toBeTruthy();
  expect(mail.getByLabelText("E-mail text").textContent).toContain("The lining is not required.");
});
