/** The assistant beside every page. Invented queries only; the server is a stand-in. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { api, askStream, registerPage } = vi.hoisted(() => ({
  api: { assistantBrief: vi.fn(), assistantFindings: vi.fn(), assistantQuery: vi.fn(), chatModels: vi.fn(), newConversation: vi.fn(), ask: vi.fn(), cancelTurn: vi.fn(), chatFeedback: vi.fn(), document: vi.fn() },
  askStream: vi.fn(),
  registerPage: vi.fn(),
}));
vi.mock("../../api/client", async (original) => ({ ...(await original<object>()), api, askStream }));
vi.mock("../../api/register", () => ({ registerPage }));

import { AssistantDock } from "./AssistantDock";

const ok = (data: unknown) => Promise.resolve({ ok: true, data });
const row = (n: number, why?: string) => ({ id: `q${n}`, ref: `CFC-${n}`, title: `Invented ${n}`, received: null, status: "Awaiting approval", deadline: null, late: false, next_action: "Read it", ...(why ? { why } : {}) });
const answer = (rows: object[], start = 0) => ({
  kind: "done", result: {
    conversation: { id: "c1", title: "t" }, user_message: { id: `u${Math.random()}`, role: "user", text: "asked", carried_terms: [] },
    assistant_message: { id: `a${Math.random()}`, role: "assistant", text: "", answer_type: "metadata", query_records: { summary: "Counted.", rows, more: 0, view: null, view_count: null, start } },
  },
});
const onOpen = vi.fn();
const onOpenChat = vi.fn();
const dock = (props: object = {}) => <AssistantDock view="dashboard" technicalQueries onOpen={onOpen} onOpenChat={onOpenChat} {...props} />;
const openIt = () => fireEvent.click(screen.getByRole("button", { name: "Ask the assistant" }));
const type = (text: string) => { fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } }); fireEvent.click(screen.getByRole("button", { name: "Ask" })); };

beforeEach(() => {
  vi.resetAllMocks();
  api.assistantBrief.mockReturnValue(ok({ on: true, figures: [{ key: "overdue", name: "Overdue", count: 3, detail: "3 CFCs", ask: "What is overdue?" }], first: null, first_ask: null, note: "4 open ones have no confirmed deadline.", boundary: "Counted today." }));
  api.assistantFindings.mockReturnValue(ok({ boundary: "Counted today.", findings: [{ key: "unsent", title: "2 replies approved, no sending recorded", means: "They wait.", decide: "Send them.", ask: "Which queries are approved but not sent?", queries: [{ id: "q9", ref: "CFC-9", title: "Invented 9" }], more: 1 }] }));
  api.assistantQuery.mockReturnValue(ok({ id: "q7", ref: "CFC-7", title: "Invented 7", status: "Draft", deadline: "2 days overdue", late: true, asks: "May the pipe be thinner?", asks_cut: false, reply: null, reply_cut: false, missing: ["No reply has been written yet."], next: "Write the reply" }));
  api.chatModels.mockReturnValue(ok({ default: "claude", models: [{ id: "claude", available: true }] }));
  api.newConversation.mockReturnValue(ok({ id: "c1", title: null }));
  askStream.mockResolvedValue(answer([]));
});

describe("the assistant beside every page", () => {
  it("asks the server nothing until it is opened, and is not drawn on Chat", () => {
    const { rerender } = render(dock());
    expect(api.assistantBrief).not.toHaveBeenCalled();
    rerender(dock({ view: "chat" }));
    expect(screen.queryByRole("button", { name: "Ask the assistant" })).toBeNull();
  });

  it("opens with the figures and the findings; each finding opens its records", async () => {
    render(dock());
    openIt();
    expect(document.documentElement).toHaveAttribute("data-assistant", "open");
    expect(await screen.findByRole("button", { name: "3 Overdue 3 CFCs" })).toBeInTheDocument();
    expect(screen.getByText("4 open ones have no confirmed deadline.")).toBeInTheDocument();
    fireEvent.click(await screen.findByText("2 replies approved, no sending recorded"));
    fireEvent.click(screen.getByRole("link", { name: "CFC-9", hidden: true }));
    expect(onOpen).toHaveBeenCalledWith("/technicalQueries/q9");
    fireEvent.click(screen.getByRole("button", { name: "Show all 2", hidden: true }));
    await waitFor(() => expect(askStream.mock.calls[0][1]).toMatchObject({ question: "Which queries are approved but not sent?", model: "claude" }));
  });

  it("opens with the state of the page it stands beside, what is overdue in one line, and the ready questions in the part that scrolls", async () => {
    api.assistantBrief.mockReturnValue(ok({ on: true, figures: [{ key: "overdue", name: "Overdue", count: 7, detail: "", ask: "What is overdue?" }], first: "7 contractor questions are overdue. Start there, and check first.", first_ask: "What is overdue?", note: null, boundary: null, here: { title: "Reviews now", head: "3 reviews wait for a signature.", points: [{ text: "They are listed on AI Submittal Review.", to: "/review?show=unsigned" }] }, also: [{ text: "36 letters need our reply, 5 past the reply date", late: true, ask: "Which letters need a reply?" }] }));
    render(dock({ view: "review" }));
    openIt();
    expect(await screen.findByRole("heading", { name: "3 reviews wait for a signature." })).toBeInTheDocument();
    expect(api.assistantBrief).toHaveBeenCalledWith(expect.objectContaining({ page: "review" }));
    expect(screen.queryByRole("group", { name: "Contractor questions now" })).toBeNull();
    expect(screen.queryByText("2 replies approved, no sending recorded")).toBeNull();
    const ready = screen.getByRole("group", { name: "Ready questions" });
    expect(ready.closest(".assistant-dock__body")).not.toBeNull();
    expect(within(ready).getAllByRole("button").every((b) => /review/.test(b.textContent ?? ""))).toBe(true);
    expect(screen.getByRole("button", { name: "36 letters need our reply, 5 past the reply date Show" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "7 contractor questions are overdue Show" }));
    await waitFor(() => expect(askStream.mock.calls[0][1]).toMatchObject({ question: "What is overdue?" }));
  });

  it("on the Letters list it stands beside Letters, not beside the questions", async () => {
    window.history.replaceState(null, "", "/technicalQueries?kind=LETTER");
    render(dock({ view: "technicalQueries" }));
    openIt();
    expect(await screen.findByText("Beside Letters")).toBeInTheDocument();
    expect(api.assistantBrief).toHaveBeenCalledWith(expect.objectContaining({ page: "letters" }));
    window.history.replaceState(null, "", "/");
  });

  it("closes when the page behind it is pressed, on a window where it lies over the page", () => {
    render(dock());
    openIt();
    fireEvent.click(screen.getByTestId("assistant-behind"));
    expect(screen.queryByTestId("assistant-behind")).toBeNull();
    expect(screen.getByRole("button", { name: "Ask the assistant" })).toBeInTheDocument();
  });

  it("shows three to start with and why, the others behind one press", async () => {
    askStream.mockResolvedValue(answer([row(1, "4 days overdue."), row(2, "Due today."), row(3, "Due in 2 days."), row(4), row(5)], 3));
    render(dock());
    openIt();
    type("What needs my approval today?");
    const first = await screen.findByRole("list", { name: "Start with" });
    expect(within(first).getAllByRole("listitem")).toHaveLength(3);
    expect(first).toHaveTextContent("4 days overdue.");
    expect(screen.getByText("Show 2 more")).toBeInTheDocument();
  });

  it("explains the open query without asking anything, and says which query a question means", async () => {
    render(dock({ view: "technicalQueries", recordId: "q7" }));
    openIt();
    const card = await screen.findByRole("region", { name: "About CFC-7" });
    expect(card).toHaveTextContent("May the pipe be thinner?");
    expect(card).toHaveTextContent("No reply has been written yet.");
    expect(api.assistantBrief).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "What does the contract say about this?" }));
    await waitFor(() => expect(askStream.mock.calls[0][1]).toMatchObject({ question: "What does the contract say about this?", query_id: "q7" }));
    expect(screen.getByText(/mean CFC-7/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("region", { name: "About CFC-7" })).toBeNull());
    type("what is missing here?");
    expect(await screen.findByRole("region", { name: "About CFC-7" })).toBeInTheDocument();
    expect(askStream).toHaveBeenCalledTimes(1);
  });

  it("keeps every answer in its place, each under its own question", async () => {
    const seen = vi.fn();
    Element.prototype.scrollIntoView = seen;
    const { container } = render(dock({ view: "technicalQueries", recordId: "q7" }));
    openIt();
    await screen.findByRole("region", { name: "About CFC-7" });
    type("what is this about?");
    expect(await screen.findByText("what is this about?")).toBeInTheDocument();
    type("Latest CFC");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    await screen.findByText("Counted.");
    seen.mockClear();
    type("what is missing here?");
    await waitFor(() => expect(screen.getAllByRole("region", { name: "About CFC-7" })).toHaveLength(2));
    const said = container.textContent ?? "";
    const places = ["what is this about?", "Counted.", "what is missing here?"].map((t) => said.indexOf(t));
    expect(places[0]).toBeGreaterThan(-1);
    expect(places).toEqual([...places].sort((a, b) => a - b));
    await waitFor(() => expect(seen.mock.contexts[seen.mock.contexts.length - 1]).toHaveTextContent(/^.*what is missing here\?/)); // the scroll follows the drawing
    fireEvent.click(screen.getByRole("button", { name: "New" }));
    expect(screen.queryByText("what is missing here?")).toBeNull();
  });

  it("rolls to a follow-up question while it is being answered, so its steps and Stop are in sight", async () => {
    const { container } = render(dock({ view: "dashboard" }));
    openIt();
    type("Latest CFC");
    await screen.findByText("Counted.");
    const body = container.querySelector(".assistant-dock__body")!;
    Object.defineProperty(body, "scrollHeight", { configurable: true, value: 2400 });
    askStream.mockImplementationOnce(() => new Promise(() => undefined));
    type("Why?");
    expect(await screen.findByRole("button", { name: /Stop/ })).toBeInTheDocument();
    await waitFor(() => expect(body.scrollTop).toBe(2400));
  });

  it("finds a paper with the Documents search, asks no engine, and looks inside only when told to", async () => {
    registerPage.mockReturnValue(ok({ total: 7, partial_match: true, rows: [{ document_id: "d1", name: "x.pdf", title: "Invented pump datasheet", number: "INV-1", revision: "B", type_words: "Datasheet" }] }));
    render(dock());
    openIt();
    type("find the fire water pump datasheet");
    expect(await screen.findByRole("link", { name: "Invented pump datasheet" })).toHaveAttribute("href", "/documents/d1");
    expect(registerPage).toHaveBeenCalledWith({ q: "fire water pump datasheet", sort: "best", limit: 5 });
    expect(screen.getByRole("link", { name: "See all 7 in Documents" })).toHaveAttribute("href", "/documents?find=fire%20water%20pump%20datasheet");
    expect(screen.getByText(/These have all but one/)).toBeInTheDocument();
    expect(askStream).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Look inside the papers instead" }));
    await waitFor(() => expect(askStream.mock.calls[0][1]).toMatchObject({ question: "find the fire water pump datasheet" }));
  });

  it("goes inside again after a failure, and shows no old failure under a new answer", async () => {
    registerPage.mockReturnValue(ok({ total: 1, rows: [{ document_id: "d1", name: "x.pdf", title: "Invented pump datasheet", number: null, revision: null, type_words: "Datasheet" }] }));
    askStream.mockResolvedValue({ kind: "failed", disconnected: true, error: { code: "internal", message: "Network request failed." } });
    render(dock());
    openIt();
    type("find the pump datasheet");
    fireEvent.click(await screen.findByRole("button", { name: "Look inside the papers instead" }));
    await waitFor(() => expect(screen.getByLabelText("Your question")).toHaveValue("find the pump datasheet"));
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(2));
    expect(registerPage).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/Network request failed/)).toBeInTheDocument();
    type("find the valve datasheet");
    await waitFor(() => expect(screen.getAllByRole("region", { name: "Papers found" })).toHaveLength(2));
    expect(screen.queryByText(/Network request failed/)).toBeNull();
  });

  it("asks the engine when the Documents search finds nothing or does not answer", async () => {
    registerPage.mockReturnValueOnce(ok({ total: 0, rows: [] })).mockRejectedValueOnce(new Error("the file is gone"));
    render(dock());
    openIt();
    type("find the invented hazop report");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "New" })).toBeEnabled());
    type("find the invented hazop report");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(2));
  });

  it("reads the open query's record again before it is shown again, and waits for it when asked at once", async () => {
    render(dock({ view: "technicalQueries", recordId: "q7" }));
    openIt();
    type("Latest CFC");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    api.assistantQuery.mockReturnValue(ok({ id: "q7", ref: "CFC-7", title: "Invented 7", status: "Approved", deadline: null, late: false, asks: null, reply: null, missing: [], next: "Send the reply" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "New" })).toBeEnabled());
    type("what is missing?");
    expect(await screen.findByText("Nothing that the record shows.")).toBeInTheDocument();
    expect(askStream).toHaveBeenCalledTimes(1);
  });

  it("reads only the open paper when that is asked for by name, says so, and lets go of it", async () => {
    api.document.mockReturnValue(ok({ id: "d1", filename: "Invented Schedule Q.pdf" }));
    const { rerender } = render(dock({ view: "documents", recordId: "d1" }));
    openIt();
    type("How many TQs are overdue?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    expect(askStream.mock.calls[0][1]).not.toHaveProperty("document_ids");
    fireEvent.click(await screen.findByRole("button", { name: "New" }));
    fireEvent.click(await screen.findByRole("button", { name: "Summarise Invented Schedule Q" }));
    await waitFor(() => expect(askStream.mock.calls[1][1]).toMatchObject({ question: "Summarise this document", document_ids: ["d1"] }));
    expect(screen.getByText("Invented Schedule Q")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "New" })).toBeEnabled());
    type("what is its pressure");
    await waitFor(() => expect(askStream.mock.calls[2][1]).toMatchObject({ document_ids: ["d1"] }));
    rerender(dock({ view: "documents", recordId: undefined }));
    await waitFor(() => expect(screen.queryByText("Invented Schedule Q")).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: "New" })).toBeEnabled());
    type("and the temperature");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(4));
    expect(askStream.mock.calls[3][1]).not.toHaveProperty("document_ids");
  });

  it("takes the next question while one is answered, and asks it by itself afterwards", async () => {
    let finish: (v: unknown) => void = () => undefined;
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    render(dock());
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    for (const q of ["Which one is second?", "Not this one"]) {
      fireEvent.change(screen.getByLabelText("Your question"), { target: { value: q } });
      fireEvent.click(screen.getByRole("button", { name: "Ask next" }));
    }
    expect(screen.getByText("Which one is second?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Do not ask: Not this one" }));
    expect(askStream).toHaveBeenCalledTimes(1);
    finish(answer([]));
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(2));
    expect(askStream.mock.calls[1][1]).toMatchObject({ question: "Which one is second?" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toBeInTheDocument());
    expect(askStream).toHaveBeenCalledTimes(2);
  });

  it("asks a waiting question about the record that was open when it was typed, and opens a page at once meanwhile", async () => {
    let finish: (v: unknown) => void = () => undefined;
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    const { rerender } = render(dock({ view: "technicalQueries", recordId: "q7" }));
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    const next = (q: string) => { fireEvent.change(screen.getByLabelText("Your question"), { target: { value: q } }); fireEvent.click(screen.getByRole("button", { name: "Ask next" })); };
    next("Which invented standard applies to this?");
    next("open the documents page");
    expect(onOpen).toHaveBeenLastCalledWith("/documents");
    rerender(dock({ view: "documents" }));
    finish(answer([]));
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(2));
    expect(askStream.mock.calls[1][1]).toMatchObject({ question: "Which invented standard applies to this?", query_id: "q7" });
  });

  it("after a failure the waiting questions wait for the person, and nothing typed or asked is lost", async () => {
    let finish: (v: unknown) => void = () => undefined;
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    render(dock());
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Which one is second?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask next" }));
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "half a thou" } });
    finish({ kind: "failed", disconnected: true, error: { code: "internal", message: "Network request failed." } });
    const again = await screen.findByRole("button", { name: "Ask now: Which invented clause is first?" });
    expect(screen.getByLabelText("Your question")).toHaveValue("half a thou");
    expect(screen.getByText("Which one is second?")).toBeInTheDocument();
    expect(askStream).toHaveBeenCalledTimes(1);
    fireEvent.click(again);
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(3)); // it worked, so the next follows by itself
    expect(askStream.mock.calls.slice(1).map((c) => c[1].question)).toEqual(["Which invented clause is first?", "Which one is second?"]);
    expect(screen.getByLabelText("Your question")).toHaveValue("half a thou");
  });

  it("after Stop the waiting question waits; a failed one asked again is still about its own record", async () => {
    let finish: (v: unknown) => void = () => undefined;
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    const { rerender } = render(dock({ view: "technicalQueries", recordId: "q7" }));
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Which one is second?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask next" }));
    const stopped = answer([]);
    Object.assign(stopped.result.assistant_message, { answer_type: "cancelled", query_records: undefined });
    finish(stopped);
    askStream.mockResolvedValueOnce({ kind: "failed", disconnected: true, error: { code: "internal", message: "Network request failed." } });
    const now = await screen.findByRole("button", { name: "Ask now: Which one is second?" });
    expect(askStream).toHaveBeenCalledTimes(1);
    rerender(dock({ view: "technicalQueries", recordId: "q8" }));
    fireEvent.click(now);
    await waitFor(() => expect(screen.getByLabelText("Your question")).toHaveValue("Which one is second?"));
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(3));
    expect(askStream.mock.calls[2][1]).toMatchObject({ query_id: "q7" });
    fireEvent.click(await screen.findByRole("button", { name: "Try again" })); // the stopped answer's own, about its own record
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(4));
    expect(askStream.mock.calls[3][1]).toMatchObject({ question: "asked", query_id: "q7" });
  });

  it("stays on the answer being read while the next question is asked by itself, and says when that one is ready", async () => {
    let finish: (v: unknown) => void = () => undefined;
    const seen = vi.fn();
    Element.prototype.scrollIntoView = seen;
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    const { container } = render(dock());
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Which one is second?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask next" }));
    const body = container.querySelector(".assistant-dock__body")!;
    Object.defineProperty(body, "scrollHeight", { configurable: true, value: 2400 });
    body.scrollTop = 300;
    seen.mockClear();
    finish(answer([]));
    const next = await screen.findByRole("button", { name: /Your next answer is ready below/ });
    expect(askStream).toHaveBeenCalledTimes(2);
    expect(body.scrollTop).toBe(300);
    expect(seen).toHaveBeenCalledTimes(1); // to the first answer's own beginning, not to the second
    fireEvent.click(next);
    expect(seen).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("button", { name: /Your next answer/ })).toBeNull();
  });

  it("goes on at the first unread answer when several came by themselves", async () => {
    let finish: (v: unknown) => void = () => undefined;
    const seen: Element[] = [];
    Element.prototype.scrollIntoView = function (this: Element) { seen.push(this); };
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    const { container } = render(dock());
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    for (const value of ["Which one is second?", "Which one is third?"]) {
      fireEvent.change(screen.getByLabelText("Your question"), { target: { value } });
      fireEvent.click(screen.getByRole("button", { name: "Ask next" }));
    }
    Object.defineProperty(container.querySelector(".assistant-dock__body")!, "scrollHeight", { configurable: true, value: 2400 });
    finish(answer([]));
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Stop" })).toBeNull());
    fireEvent.click(await screen.findByRole("button", { name: /Your next answer is ready below/ }));
    expect(seen.at(-1)).toBeInTheDocument();
    const turns = [...seen.at(-1)!.parentElement!.children];
    expect(turns.indexOf(seen.at(-1)!)).toBe(turns.indexOf(seen.at(-2)!) + 2); // the second question, one answer below the first
  });

  it("a closed panel asks nothing by itself", async () => {
    let finish: (v: unknown) => void = () => undefined;
    askStream.mockReturnValueOnce(new Promise((r) => { finish = r; }));
    render(dock());
    openIt();
    type("Which invented clause is first?");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Which one is second?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask next" }));
    fireEvent.click(screen.getByRole("button", { name: "Close the assistant" }));
    finish(answer([]));
    await waitFor(() => expect(screen.getByText("The answer is ready.")).toBeInTheDocument());
    expect(askStream).toHaveBeenCalledTimes(1);
    openIt();
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(2));
  });

  it("goes on writing while the person is on Chat, and opens nothing for a person who has moved on", async () => {
    let finish: (v: unknown) => void = () => undefined;
    askStream.mockReturnValue(new Promise((done) => { finish = done; }));
    const { rerender } = render(dock());
    openIt();
    type("open CFC-7");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(1));
    expect(screen.getByText("The assistant is answering.")).toHaveAttribute("role", "status");
    expect(screen.getByRole("button", { name: "Open in Chat" })).toBeDisabled();
    rerender(dock({ view: "chat" }));
    expect(askStream.mock.calls[0][2].signal.aborted).toBe(false);
    finish(answer([row(7)]));
    rerender(dock({ view: "documents" }));
    expect(await screen.findByText("CFC-7")).toBeInTheDocument();
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("opens what is meant in any spelling, shows two pages as links, and Administration only to an administrator", async () => {
    askStream.mockResolvedValue(answer([row(7)]));
    const { rerender } = render(dock());
    openIt();
    type("oepn the application tq and cfc fearure");
    expect(onOpen).toHaveBeenLastCalledWith("/technicalQueries");
    type("open leters");
    expect(onOpen).toHaveBeenLastCalledWith("/technicalQueries?kind=LETTER");
    onOpen.mockClear();
    type("open administration");
    expect(screen.getByText("Administration opens only for an administrator.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Administration" })).toBeNull();
    type("open library");
    expect(onOpen).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Documents" })).toHaveAttribute("href", "/documents");
    fireEvent.click(screen.getByRole("link", { name: "Standards Library" }));
    expect(onOpen).toHaveBeenLastCalledWith("/standards");
    rerender(dock({ isAdmin: true }));
    type("open administration");
    expect(onOpen).toHaveBeenLastCalledWith("/admin");
    expect(askStream).not.toHaveBeenCalled();
    type("show me cfc 7");
    await waitFor(() => expect(onOpen).toHaveBeenLastCalledWith("/technicalQueries/q7"));
    expect(askStream.mock.calls[0][1]).toMatchObject({ question: "open CFC-7" });
  });

  it("where the panel lies over the page, it makes room for the page it opens", () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("1199"), addEventListener: () => undefined, removeEventListener: () => undefined }));
    render(dock());
    openIt();
    type("open reports");
    expect(onOpen).toHaveBeenLastCalledWith("/reports");
    expect(screen.getByRole("button", { name: "Ask the assistant" })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("opens a page, and one query found, when asked to", async () => {
    askStream.mockResolvedValue(answer([row(7)]));
    render(dock());
    openIt();
    type("open the documents page");
    expect(onOpen).toHaveBeenLastCalledWith("/documents");
    type("open CFC-7");
    await waitFor(() => expect(onOpen).toHaveBeenLastCalledWith("/technicalQueries/q7"));
    onOpen.mockClear();
    type("where does CFC-7 stand");
    await waitFor(() => expect(askStream).toHaveBeenCalledTimes(2));
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("gives the question back when no answer came, and says what still works with no engine", async () => {
    api.chatModels.mockReturnValue(ok({ default: "claude", models: [{ id: "claude", available: false }] }));
    askStream.mockResolvedValue({ kind: "failed", disconnected: true, error: { code: "internal", message: "Network request failed." } });
    render(dock());
    openIt();
    expect(await screen.findByText(/Counts and lists work now/)).toBeInTheDocument();
    type("What is overdue?");
    await waitFor(() => expect(screen.getByLabelText("Your question")).toHaveValue("What is overdue?"));
    expect(screen.getByText(/Network request failed/)).toBeInTheDocument();
    askStream.mockResolvedValue({ kind: "failed", disconnected: false, error: { code: "internal", message: "the answer could not be completed" } });
    type("tq cnt");
    expect(await screen.findByText(/Try a full sentence/)).toBeInTheDocument();
  });

  it("keeps the conversation while closed, goes on in Chat, and offers nothing that approves or sends", async () => {
    askStream.mockResolvedValue(answer([row(7)]));
    render(dock());
    openIt();
    type("Latest CFC");
    await screen.findByText("CFC-7");
    expect(screen.queryByRole("button", { name: /approve|send|delete/i })).toBeNull();
    fireEvent.keyDown(screen.getByRole("complementary", { name: "Assistant" }), { key: "Escape" });
    expect(document.documentElement).not.toHaveAttribute("data-assistant");
    openIt();
    expect(screen.getByText("CFC-7")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Open in Chat" }));
    expect(onOpenChat).toHaveBeenCalledWith("c1");
  });
});
