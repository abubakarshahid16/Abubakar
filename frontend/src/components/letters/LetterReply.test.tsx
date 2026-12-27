/** The reply the app writes to a letter, and its check of ours (owner, 25 Dec 2026). Invented letters; the server is mocked. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Letter, LetterDraft, Letters, LetterText } from "../../api/letters";

const api = vi.hoisted(() => ({ list: vi.fn(), draft: vi.fn(), write: vi.fn(), stopDraft: vi.fn(), edit: vi.fn(), approve: vi.fn(), writeAll: vi.fn(), sendForCheck: vi.fn() }));
vi.mock("../../api/letters", async (original) => ({ ...(await original<object>()), lettersApi: api }));
import { LetterReplyPart, WriteTheLetters } from "./LetterReply";

const letter = (more: Partial<Letter> = {}) => ({ letter: "99001-ABCDE-XYZ-L-15", side: "in", state: "No reply yet", document_id: "d15", unread: false, draft: null, replies: [], ...more }) as Letter;
const TEXT: LetterText = {
  version: 2, subject: "Site access", references: ["Letter 9"], letter: "COMPANY agrees to the visit [S1].\n\n1. The list is missing [S2].", result: null, verdict: null, findings: [], decide: [], choices: [], notes: ["Ask the gate [S1]."],
  sources: [{ n: 1, document_id: "c1", name: "Invented Terms", page: 12, clause: "7.1", quote: "visits need a list", found: "yes", clause_seen: true }, { n: 2, document_id: null, name: "", page: 3, clause: "", quote: "x", found: "no", clause_seen: false }],
  faults: [], blanks: [], by_person: false, made_at: "2031-12-20T08:00:00Z", made_by: null, seconds: 120, pages: 14, papers: 3, approved_at: null, approved_by: null,
};
const draft = (more: Partial<LetterDraft> = {}, text: Partial<LetterText> | null = {}): LetterDraft => ({ letter: "99001-ABCDE-XYZ-L-15", kind: "reply", step: null, pages_read: null, failed: null, check_mails: [], text: text ? { ...TEXT, ...text } : null, ...more });
const ok = (data: unknown) => Promise.resolve({ ok: true, data });
const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));
afterEach(() => { vi.useRealTimers(); });

it("one press writes the reply, says how far it is, and can be stopped", async () => {
  api.draft.mockImplementation(() => ok(draft({}, null)));
  api.write.mockImplementation(() => ok(draft({ step: "writing", pages_read: 9 }, null)));
  api.stopDraft.mockImplementation(() => ok(draft({}, null)));
  render(<LetterReplyPart letter={letter()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Write the reply" }));
  expect(await screen.findByText(/9 pages read/)).toBeTruthy();
  fireEvent.click(button("Stop"));
  expect(await screen.findByRole("button", { name: "Write the reply" })).toBeTruthy();
  expect(api.write).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-15", undefined);
});

it("asks again while the AI writes, and shows the text when it is there", async () => {
  vi.useFakeTimers();
  api.draft.mockImplementationOnce(() => ok(draft({ step: "waiting" }, null))).mockImplementation(() => ok(draft()));
  render(<LetterReplyPart letter={letter()} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(screen.getByText(/replies to TQs and CFCs go first/)).toBeTruthy();
  await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
  expect(screen.getByRole("article", { name: "The reply" }).textContent).toContain("COMPANY agrees to the visit");
  const calls = api.draft.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
  expect(api.draft.mock.calls.length).toBe(calls);
});

it("the list is read again when the letter moved on, and the letter when the list did, without going round", async () => {
  const onMoved = vi.fn();
  api.draft.mockImplementationOnce(() => ok(draft({}, null))).mockImplementation(() => ok(draft()));
  const { rerender } = render(<LetterReplyPart letter={letter()} onMoved={onMoved} />);
  await screen.findByRole("button", { name: "Write the reply" });
  expect(onMoved).not.toHaveBeenCalled();
  rerender(<LetterReplyPart letter={letter({ draft: "written" })} onMoved={onMoved} />);
  expect((await screen.findByRole("article", { name: "The reply" })).textContent).toContain("Reference: Letter 9");
  await waitFor(() => expect(onMoved).toHaveBeenCalledTimes(1));
  expect(api.draft).toHaveBeenCalledTimes(2);
});

it("a source opens its page; one that was not found is said, never a link", async () => {
  api.draft.mockImplementation(() => ok(draft()));
  render(<LetterReplyPart letter={letter()} />);
  const text = await screen.findByRole("article", { name: "The reply" });
  expect(within(text).queryByRole("link")).toBeNull(); // first the letter as the contractor reads it
  expect(text.textContent).toContain("COMPANY agrees to the visit.");
  expect(text.textContent).toContain("(source 2 not found)");
  fireEvent.click(screen.getByLabelText("Show the source of each sentence"));
  expect(within(text).getByRole("link").getAttribute("href")).toBe("/api/documents/c1/original#page=12");
  expect(text.textContent).toContain("(source 2 not found)");
});

it("open points hold the approval until a person says they are settled; a blank holds it for good", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { decide: ["Accept the date?"], faults: ["Source 2 was not found."] })));
  api.approve.mockImplementation(() => ok(draft({}, { approved_at: "2031-12-20T09:00:00Z", approved_by: "AB" })));
  const { unmount } = render(<LetterReplyPart letter={letter()} />);
  expect((await screen.findByRole("button", { name: "Approve the words" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByLabelText("I have settled the 2 points above"));
  fireEvent.click(button("Approve the words"));
  expect(await screen.findByText(/Words approved by AB/)).toBeTruthy();
  expect(api.approve).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-15", 2, true, undefined);
  unmount();
  api.draft.mockImplementation(() => ok(draft({}, { decide: ["Accept the date?"], blanks: ["[COMPANY to fill in: the name]"] })));
  render(<LetterReplyPart letter={letter()} />);
  expect(await screen.findByText("Fill in (1)")).toBeTruthy();
  expect(screen.getByText("the name")).toBeTruthy();
  expect(screen.queryByRole("checkbox", { name: /I have settled/ })).toBeNull();
  expect(button("Approve the words").disabled).toBe(true);
});

it("a person's own words are saved on the text they read, and a refusal keeps them", async () => {
  api.draft.mockImplementation(() => ok(draft()));
  api.edit.mockImplementation(() => Promise.resolve({ ok: false, error: { message: "A newer text of this letter was written meanwhile." } }));
  render(<LetterReplyPart letter={letter()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Change the text" }));
  fireEvent.change(screen.getByLabelText("The letter"), { target: { value: "COMPANY agrees." } });
  fireEvent.change(screen.getByLabelText("Reference, one line each"), { target: { value: "Letter 9\n\nLetter 10 " } });
  expect(screen.queryByText("Ask the AI to change it")).toBeNull();
  fireEvent.click(button("Save the text"));
  expect(await screen.findByText(/A newer text/)).toBeTruthy();
  expect(api.edit).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-15", 2, "Site access", ["Letter 9", "Letter 10"], "COMPANY agrees.");
  expect((screen.getByLabelText("The letter") as HTMLTextAreaElement).value).toBe("COMPANY agrees.");
  fireEvent.click(button("Cancel"));
});

it("a newer text that arrives while a person types takes none of their words", async () => {
  api.draft.mockImplementationOnce(() => ok(draft())).mockImplementation(() => ok(draft({}, { version: 3, letter: "A newer letter." })));
  const { rerender } = render(<LetterReplyPart letter={letter()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Change the text" }));
  fireEvent.change(screen.getByLabelText("The letter"), { target: { value: "My words." } });
  rerender(<LetterReplyPart letter={letter({ draft: "written" })} />);
  expect(await screen.findByText("A newer text was written meanwhile")).toBeTruthy();
  expect((screen.getByLabelText("The letter") as HTMLTextAreaElement).value).toBe("My words.");
  fireEvent.click(button("Cancel"));
  expect(screen.getByRole("article", { name: "The reply" }).textContent).toContain("A newer letter.");
});

it("words not saved are still there after another letter was looked at, and gone after Cancel", async () => {
  api.draft.mockImplementation(() => ok(draft()));
  const first = render(<LetterReplyPart letter={letter()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Change the text" }));
  fireEvent.change(screen.getByLabelText("The letter"), { target: { value: "My words." } });
  first.unmount();
  const other = render(<LetterReplyPart letter={letter({ letter: "b" })} />);
  expect((await screen.findByRole("article", { name: "The reply" })).textContent).toContain("COMPANY agrees");
  other.unmount();
  render(<LetterReplyPart letter={letter()} />);
  expect((await screen.findByLabelText("The letter") as HTMLTextAreaElement).value).toBe("My words.");
  fireEvent.click(button("Cancel"));
  expect(screen.getByRole("article", { name: "The reply" }).textContent).toContain("COMPANY agrees");
});

it("a wish to the AI stays until a newer text has come", async () => {
  api.draft.mockImplementation(() => ok(draft()));
  api.write.mockImplementation(() => ok(draft({ step: "writing" })));
  const first = render(<LetterReplyPart letter={letter()} />);
  fireEvent.change(await screen.findByLabelText("What should be different?"), { target: { value: "Shorter." } });
  fireEvent.click(button("Write it again"));
  await screen.findByText("The AI is writing the reply");
  first.unmount();
  api.draft.mockImplementation(() => ok(draft({ step: "writing" })));
  const second = render(<LetterReplyPart letter={letter()} />);
  expect((await screen.findByLabelText("What should be different?") as HTMLTextAreaElement).value).toBe("Shorter.");
  second.unmount();
  api.draft.mockImplementation(() => ok(draft({}, { version: 3 })));
  render(<LetterReplyPart letter={letter()} />);
  expect((await screen.findByLabelText("What should be different?") as HTMLTextAreaElement).value).toBe("");
});

it("a text is written afresh with one press and no wish, and the page says that the old one stays stored", async () => {
  api.draft.mockImplementation(() => ok(draft()));
  api.write.mockImplementation(() => ok(draft({ step: "waiting" })));
  render(<LetterReplyPart letter={letter()} />);
  const afresh = await screen.findByRole("button", { name: "Write it afresh from the papers" });
  expect(screen.getByText(/Text 2 stays stored/)).toBeTruthy();
  fireEvent.click(afresh);
  await screen.findByText("Waits for the AI");
  expect(api.write).toHaveBeenCalledTimes(1);
  expect(api.write).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-15", undefined);
  expect(screen.queryByRole("button", { name: /afresh/ })).toBeNull();
  expect(screen.getByRole("article", { name: "The reply" }).textContent).toContain("COMPANY agrees to the visit");
});

it("writing afresh is not offered for approved words, beside a reply on record, while the AI writes or while a person types", async () => {
  const cases: [LetterDraft, Letter][] = [
    [draft({}, { approved_at: "2031-12-20T09:00:00Z", approved_by: "AB" }), letter()],
    [draft(), letter({ replies: [{ link: "confirmed" }] as unknown as Letter["replies"] })],
    [draft({ step: "writing" }), letter()],
  ];
  for (const [d, x] of cases) {
    api.draft.mockImplementation(() => ok(d));
    const { unmount } = render(<LetterReplyPart letter={x} />);
    await screen.findByRole("article", { name: "The reply" });
    expect(screen.queryByRole("button", { name: /afresh/ })).toBeNull();
    unmount();
  }
  api.draft.mockImplementation(() => ok(draft()));
  render(<LetterReplyPart letter={letter()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Change the text" }));
  expect(screen.queryByRole("button", { name: /afresh/ })).toBeNull();
  fireEvent.click(button("Cancel"));
  expect(button("Write it afresh from the papers").disabled).toBe(false);
});

it("our own letter is checked afresh, not written", async () => {
  api.draft.mockImplementation(() => ok(draft({ kind: "check" }, { result: "right", verdict: "Right." })));
  render(<LetterReplyPart letter={letter({ side: "out" })} />);
  expect(await screen.findByRole("button", { name: "Check it afresh from the papers" })).toBeTruthy();
});

it("a check of our own letter says its verdict first, with the corrected letter", async () => {
  api.draft.mockImplementation(() => ok(draft({ kind: "check" }, { result: "wrong", verdict: "Wrong: it turns the duty round.", findings: ["COMPANY provides the list [S1]."] })));
  render(<LetterReplyPart letter={letter({ side: "out", state: null })} />);
  expect(await screen.findByText("Wrong: it turns the duty round.")).toBeTruthy();
  expect(screen.getByRole("article", { name: "The letter, corrected" })).toBeTruthy();
});

it("writes to every open letter that has none, and counts only those with a readable file", async () => {
  const rows = [letter(), letter({ letter: "b", document_id: null }), letter({ letter: "c", draft: "written" }), letter({ letter: "d", side: "out", state: null })];
  const onRead = vi.fn();
  api.writeAll.mockImplementation(() => ok({ rows }));
  const { rerender } = render(<WriteTheLetters letters={{ rows } as unknown as Letters} ours={false} onRead={onRead} />);
  fireEvent.click(button("Write 1 reply"));
  await waitFor(() => expect(onRead).toHaveBeenCalled());
  expect(api.writeAll).toHaveBeenCalledWith("open");
  rerender(<WriteTheLetters letters={{ rows: [letter({ draft: "writing" })] } as unknown as Letters} ours={false} onRead={onRead} />);
  expect(screen.getByText("The AI is working on 1 letter")).toBeTruthy();
  rerender(<WriteTheLetters letters={{ rows: [letter({ side: "out", draft: "wrong" })] } as unknown as Letters} ours onRead={onRead} />);
  expect(screen.getByRole("link", { name: "All checks in one Word file" })).toBeTruthy();
});

it("a date the AI proposes stands open and is taken with one press", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { references: ["Letter 9 of [COMPANY to confirm: 9 December 2031]"], letter: "Send it by [COMPANY to confirm: 9\nDecember 2031]. [S1] Ask [COMPANY to fill in: name].", blanks: ["[COMPANY to confirm: 9 December 2031]", "[COMPANY to confirm: whether the papers were approved]"] })));
  api.edit.mockImplementation(() => ok(draft({}, { version: 3 })));
  render(<LetterReplyPart letter={letter()} />);
  expect(await screen.findByText("Fill in (2)")).toBeTruthy();
  expect(screen.getAllByRole("button", { name: /^Use / })).toHaveLength(1);
  fireEvent.click(button("Use 9 December 2031"));
  await waitFor(() => expect(api.edit).toHaveBeenCalledWith("99001-ABCDE-XYZ-L-15", 2, "Site access", ["Letter 9 of 9 December 2031"], "Send it by 9 December 2031. [S1] Ask [COMPANY to fill in: name]."));
});

it("a wish the AI did not finish is still there after a person saved another text", async () => {
  const other = "99001-ABCDE-XYZ-L-77";
  api.draft.mockImplementation(() => ok(draft()));
  api.write.mockImplementation(() => ok(draft({ failed: "The AI did not finish this letter." })));
  const { unmount } = render(<LetterReplyPart letter={letter({ letter: other })} />);
  fireEvent.change(await screen.findByLabelText("What should be different?"), { target: { value: "Shorter, please" } });
  fireEvent.click(button("Write it again"));
  await screen.findByText("The AI did not finish this letter.");
  unmount();
  api.draft.mockImplementation(() => ok(draft({}, { version: 3, by_person: true })));
  render(<LetterReplyPart letter={letter({ letter: other })} />);
  expect((await screen.findByLabelText("What should be different?") as HTMLTextAreaElement).value).toBe("Shorter, please");
});

it("says when the reply went out for a check, for which text, and what came back", async () => {
  api.draft.mockImplementation(() => ok(draft({ check_mails: [{ at: "2031-12-09T08:00:00Z", state: "sent", kind: "decide", version: 2, to: "me@own.example", answers: [{ words: "Ask for the older sheet too.", at: "2031-12-09T09:00:00Z" }] }, { at: "2031-12-08T08:00:00Z", state: "uncertain", kind: "ready", version: 1, answers: [] }] })));
  render(<LetterReplyPart letter={letter()} />);
  expect(await screen.findByText(/Sent for a check to me@own\.example on 9 Dec 2031, 11:00 Saudi time, this text\. It asks for a decision\.$/)).toBeTruthy();
  expect(screen.getByText("Ask for the older sheet too.")).toBeTruthy();
  expect(screen.getByText(/It is not known whether .*text 1/)).toBeTruthy();
});

it("a point for KJO is a question with a line for yes and for no; the reasons stand behind a press", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { decide: ["x"], choices: [{ question: "Give the training?", yes: "the letter names a day.", no: null, more: [["For", "it was asked twice [S1]."]] }] })));
  render(<LetterReplyPart letter={letter()} />);
  const part = (await screen.findByRole("heading", { name: "What KJO decides (1)" })).closest("section")!;
  const point = within(part).getByRole("listitem");
  expect(point.textContent).toContain("Give the training?Yes: the letter names a day.");
  expect(point.textContent).not.toContain("No:");
  const behind = within(part).getByText("Reasons and exact words").closest("details")!;
  expect(behind.open).toBe(false);
  expect(behind.textContent).toContain("For: it was asked twice 1.");
});

it("the steps say what comes next, and a press sends the reply to our own engineer; again only as again", async () => {
  api.draft.mockImplementation(() => ok(draft({ check_send: { can: true, why: null, to: "me@own.example" } }, { blanks: ["[COMPANY to fill in: date]"], decide: ["x"], choices: [{ question: "Give it?", yes: null, no: null, more: [] }] })));
  api.sendForCheck.mockImplementation(() => ok(draft({ check_send: { can: true, why: null, to: "me@own.example" }, check_mails: [{ at: "2031-12-09T08:00:00Z", state: "sent", kind: "decide", version: TEXT.version, answers: [] }] }, { blanks: ["[COMPANY to fill in: date]"], decide: ["x"], choices: [{ question: "Give it?", yes: null, no: null, more: [] }] })));
  render(<LetterReplyPart letter={letter()} />);
  const now = async () => (await screen.findByRole("list", { name: "From this text to the letter" })).querySelector("[aria-current]")!.textContent;
  expect(await now()).toBe("1. Check it by e-mail");
  expect(screen.getByText("The app never sends a letter to the contractor.")).toBeTruthy();
  expect(screen.getAllByText("It goes to me@own.example, the one review address set in the app.")).toHaveLength(2);
  const send = screen.getAllByRole("button", { name: "Send to me for checking" });
  expect(send).toHaveLength(2); // on top, and under the letter where the reader ends
  fireEvent.click(send[1]);
  const again = (await screen.findAllByRole("button", { name: "Send it to me again" }))[1];
  expect(api.sendForCheck).toHaveBeenLastCalledWith(expect.any(String), TEXT.version, false);
  expect(await now()).toBe("2. KJO decides");
  expect(screen.getByText(/Not yet: 1 place in the letter is still open/)).toBeTruthy();
  fireEvent.click(again);
  await waitFor(() => expect(api.sendForCheck).toHaveBeenLastCalledWith(expect.any(String), TEXT.version, true));
});

it("a mail that cannot go says why and holds no other step", async () => {
  api.draft.mockImplementation(() => ok(draft({ check_send: { can: false, why: "The e-mail to your engineer is not set up yet." } }, { blanks: [], decide: [], choices: [], faults: [] })));
  render(<LetterReplyPart letter={letter()} />);
  expect((await screen.findAllByRole<HTMLButtonElement>("button", { name: "Send to me for checking" })).map((b) => b.disabled)).toEqual([true, true]);
  expect(screen.getAllByText("The e-mail to your engineer is not set up yet.")).toHaveLength(2);
  expect(screen.getByRole("list", { name: "From this text to the letter" }).querySelector("[aria-current]")!.textContent).toBe("4. Approve the words");
});

it("a check by e-mail that never went is not called done, and a text beside a reply on record is only to compare", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { blanks: [], decide: [], choices: [], faults: [] })));
  const first = render(<LetterReplyPart letter={letter()} />);
  const steps = await screen.findByRole("list", { name: "From this text to the letter" });
  expect(within(steps).getByText(/Check it by e-mail/).textContent).toBe("1. Check it by e-mail");
  expect(within(steps).getByText(/KJO decides/).textContent).toBe("2. KJO decides (done)");
  first.unmount();
  api.draft.mockImplementation(() => ok(draft({ check_send: { can: false, why: "It has a reply already." } }, { approved_at: "2031-12-09T08:00:00Z", blanks: [] })));
  render(<LetterReplyPart letter={letter({ replies: [{ letter: "XYZ-ABCDE-99001-L-0031", link: "confirmed" }] as unknown as Letter["replies"] })} />);
  expect(await screen.findByText(/Do not send this text as well/)).toBeTruthy();
  expect(screen.queryByText(/sign it and send it yourself/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Send to me for checking" })).toBeNull();
});

it("our own letter that the contractor answered keeps its corrected text to use", async () => {
  api.draft.mockImplementation(() => ok(draft({ kind: "check" }, { result: "wrong", verdict: "One number is wrong.", blanks: [], decide: [], choices: [], faults: [] })));
  render(<LetterReplyPart letter={letter({ side: "out", replies: [{ letter: "99001-ABCDE-XYZ-L-15", link: "confirmed" }] as unknown as Letter["replies"] })} />);
  expect(await screen.findByRole("heading", { name: "Is this letter right?" })).toBeTruthy();
  expect(await screen.findByRole("button", { name: "Approve the words" })).toBeTruthy();
  expect(screen.queryByText(/Do not send this text as well/)).toBeNull();
});

it("a point that the letter already answers says so and keeps its place among the decisions", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { blanks: [], decide: ["x", "y"], choices: [{ question: "Give it?", yes: null, no: null, more: [] }, { question: "Does the list stay?", yes: null, no: null, more: [], agree: true }] })));
  render(<LetterReplyPart letter={letter()} />);
  const part = (await screen.findByRole("heading", { name: "What KJO decides (2)" })).closest("section")!;
  const [first, second] = within(part).getAllByRole("listitem");
  expect(first!.textContent).not.toContain("already says so");
  expect(second!.textContent).toContain("Does the list stay? The letter already says so: nothing to do if you agree.");
});

it("the first writing can be read when the reply was written a second time", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { first_letter: "COMPANY refused.\nThe first reason." })));
  render(<LetterReplyPart letter={letter()} />);
  const fold = (await screen.findByText("The first writing, before the second AI reader")).closest("details")!;
  expect(fold.open).toBe(false);
  expect(fold.textContent).toContain("The first reason.");
});

it("points the AI worked on stand apart and ask for no tick", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { blanks: [], decide: [], choices: [], faults: [], sent_back: ["The reply may be wrong. Matter: the visit."] })));
  render(<LetterReplyPart letter={letter()} />);
  const fold = (await screen.findByText("A second AI reader sent 1 point back, and the letter was written again")).closest("details")!;
  expect(fold.open).toBe(false);
  expect(fold.textContent).toContain("Matter: the visit.");
  expect(screen.queryByText("Check before you use it")).toBeNull();
  expect(screen.queryByRole("checkbox", { name: /I have settled/ })).toBeNull();
});

it("a tick given for other points is gone when a new one comes in", async () => {
  api.draft.mockImplementation(() => ok(draft({}, { blanks: [], faults: ["One."], points_key: "a" })));
  api.approve.mockImplementation(() => { api.draft.mockImplementation(() => ok(draft({}, { blanks: [], faults: ["Two."], points_key: "b" }))); return ok(draft({}, { blanks: [], faults: ["Two."], points_key: "b" })); });
  render(<LetterReplyPart letter={letter()} />);
  const box = (await screen.findByRole("checkbox", { name: /I have settled/ })) as HTMLInputElement;
  fireEvent.click(box);
  expect(box.checked).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Approve the words" }));
  await screen.findByText("Two.");
  expect((screen.getByRole("checkbox", { name: /I have settled/ }) as HTMLInputElement).checked).toBe(false);
});
