/** The Documents desk (owner, 24 Dec 2026): a tile's figure is the length of the list it opens, the list is kept in the address, the record
 *  never says which of several files governs, and the earlier list stands when the server has no register. Invented papers only. */
import { useEffect, useState } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { REGISTER_NEEDS, type RegisterRow } from "../../api/register";
import { groups } from "./foldedRows";
import { RegisterDesk, searchOf, viewFrom, type RegisterDeskProps } from "./RegisterDesk";
import { decideTile, fromFileName, kindWords, listWords, readTile, standing, titleLine } from "./needWords";

const row = (id: string, over: Partial<RegisterRow> = {}): RegisterRow => ({
  document_id: id, name: `${id}.pdf`, uploaded_at: "2026-03-01T00:00:00Z", role: "CONTRACT_DOCUMENT", number: `INV-${id}`, title: `Title ${id}`, revision: "1",
  type: "contract", type_words: "Contract", discipline: null, originator: null, status: null, date: null, state: null, state_words: null, superseded_by: null,
  duplicate_of: [], same_number: [], needs: [], teams: [], button: "contract", flags: {}, where: { number: "file name" }, ...over,
});
const other = (id: string) => ({ document_id: id, name: `${id}.pdf`, revision: "2", date: null, uploaded_at: null });
const ROWS = [
  row("a", { number: "INV-1", same_number: [other("b")], needs: ["same_number"] }),
  row("b", { number: "INV-1", same_number: [other("a")], needs: ["same_number"], button: "drawing", type: "drawing", type_words: "Drawing" }),
  row("c", { role: null, needs: ["role"] }),
];
let calls: URL[] = [];
let status = 200;
let extra: RegisterRow[] | null = null;
let recordStatus = 200;
let hold: Promise<void> = Promise.resolve(); // a save that is still on its way

beforeEach(() => {
  calls = []; status = 200; extra = null; recordStatus = 200; hold = Promise.resolve();
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = new URL(String(input), "http://x");
    calls.push(url);
    const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
    if (status !== 200) return json({ detail: { code: "not_found", message: "Not found." } });
    if (recordStatus !== 200 && !url.searchParams.has("limit")) {
      return Promise.resolve(new Response(JSON.stringify({ detail: { code: recordStatus === 404 ? "not_found" : "internal", message: "Invented reason." } }), { status: recordStatus, headers: { "Content-Type": "application/json" } }));
    }
    if (url.pathname.endsWith("/bulk/role")) return hold.then(() => json({ updated: ["c"], unchanged: [], failed: [] }));
    const need = url.searchParams.get("needs"), button = url.searchParams.get("button") ?? "all";
    const base = ROWS.filter((r) => !need || r.needs!.includes(need as never));
    if (button === "nonsense") { status = 422; const refused = json({ detail: { code: "invalid_parameter", message: "No such type." } }); status = 200; return refused; }
    const all = extra ?? base.filter((r) => button === "all" || r.button === button);
    const from = Number(url.searchParams.get("offset") ?? 0);
    const rows = all.slice(from, from + Number(url.searchParams.get("limit") ?? 50));
    return json({
      enabled: true, button, total: all.length, offset: from, limit: 50, rows, teams: [], teams_on: [], types: [], boundary: "Invented boundary.",
      buttons: [["all", "All"], ["contract", "Contract"], ["drawing", "Drawing"]].map(([id, label]) => ({ id, label, hidden_by_team: 0, count: base.filter((r) => id === "all" || r.button === id).length })),
      needs: REGISTER_NEEDS.map((id) => ({ id, count: ROWS.filter((r) => r.needs!.includes(id)).length, of: 3, numbers: id === "same_number" ? 1 : null })),
    });
  });
});
afterEach(() => vi.restoreAllMocks());

function show(over: Partial<RegisterDeskProps> = {}) {
  const props: RegisterDeskProps = { isAdmin: true, onAvailable: vi.fn(), onOpen: vi.fn(), onDetails: vi.fn(), onReview: vi.fn(), onRole: vi.fn(), refreshKey: 0, adding: <p>adding</p>, onFile: vi.fn(), ...over };
  render(<RegisterDesk {...props} />);
  return props;
}
const listed = () => within(screen.getByRole("table")).getAllByRole("row").length - 1;

it("a tile opens a list of exactly its own figure, whatever type was chosen before", async () => {
  show();
  fireEvent.click(await screen.findByTestId("register-button-drawing"));
  await waitFor(() => expect(listed()).toBe(1));
  const tile = screen.getByTestId("need-same_number");
  expect(tile).toHaveTextContent(/^1 document number is used by more than one file 2 files to compare/);
  fireEvent.click(tile);
  await waitFor(() => expect(listed()).toBe(2));
  expect(tile).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByTestId("desk-list-words")).toHaveTextContent("2 files use a number that another file has too");
  expect(calls.at(-1)!.searchParams.get("sort")).toBe("number"); // the files of one number stand together
  fireEvent.click(screen.getByTestId("register-button-drawing"));
  await waitFor(() => expect(screen.getByTestId("desk-list-words")).toHaveTextContent("1 under Drawing, of the 2 files that share a document number"));
});

it("says that another list is loading while the old one is still on the page, and stops when it is here", async () => {
  show();
  await screen.findByTestId("register-button-drawing");
  expect(screen.queryByText("Loading the list you chose\u2026")).toBeNull();
  fireEvent.click(screen.getByTestId("register-button-drawing"));
  expect(screen.getByRole("status")).toHaveTextContent("Loading the list you chose");
  await waitFor(() => expect(listed()).toBe(1));
  expect(screen.queryByText("Loading the list you chose\u2026")).toBeNull();
});

it("words in the box bring the best match first, a server that does not know that order is asked again, and an empty box brings the usual order back", async () => {
  show();
  await screen.findByTestId("register-button-drawing");
  const inner = vi.mocked(globalThis.fetch).getMockImplementation()!;
  let old = false;
  vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
    const url = new URL(String(input), "http://x");
    if (url.searchParams.get("sort") !== "best") return inner(input, init);
    calls.push(url);
    if (old) return new Response(JSON.stringify({ detail: { code: "invalid_parameter", message: "Invented." } }), { status: 422, headers: { "Content-Type": "application/json" } });
    const body = await (await inner(input, init)).json();
    return new Response(JSON.stringify({ ...body, partial_match: true, read_as: [{ typed: "pmup", read: "pump" }] }), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  const box = screen.getByLabelText("Find a paper"), order = screen.getByLabelText("Order") as HTMLSelectElement;
  const only = "No paper has all of these words. These have all but one.";
  fireEvent.change(box, { target: { value: "invented pump sheet" } });
  expect(await screen.findByText(only)).toBeInTheDocument();
  expect(screen.getByText('"pmup" was read as "pump".')).toBeInTheDocument();
  expect(order.selectedOptions[0].textContent).toBe("Best match");
  old = true;
  fireEvent.change(box, { target: { value: "invented pump" } });
  await waitFor(() => expect(screen.queryByText(only)).toBeNull());
  expect(calls.at(-1)!.searchParams.get("sort")).toBe("uploaded_at");
  expect(screen.queryByText(/could not be read again/)).toBeNull();
  fireEvent.change(box, { target: { value: "" } });
  expect(within(order).queryByText("Best match")).toBeNull();
  expect(order.value).toBe("uploaded_at-desc");
});

it("opens on the list its address names, and the address says what is shown", async () => {
  show({ initialSearch: "?needs=role&open=c" });
  await waitFor(() => expect(listed()).toBe(1));
  expect(calls[0].searchParams.get("needs")).toBe("role");
  const v = { shown: "columns" as const, need: "role" as const, button: "drawing", q: "pump 1", open: "c" };
  expect(viewFrom(searchOf(v))).toEqual(v);
  expect(viewFrom("?needs=nonsense")).toMatchObject({ need: null, shown: "desk", button: "all" });
});

it("the record names the other files of a shared number and says that nobody has chosen between them", async () => {
  const props = show({ initialSearch: "?needs=same_number" });
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  expect(record).toHaveTextContent("1 other file has this number");
  expect(record).toHaveTextContent("The app does not say which one governs.");
  fireEvent.click(within(record).getByRole("button", { name: "b.pdf" }));
  await waitFor(() => expect(within(record).getByRole("heading", { level: 2, name: "Title b" })).toHaveFocus());
  fireEvent.click(within(record).getByRole("button", { name: "Open the paper" }));
  expect(props.onOpen).toHaveBeenCalledWith("b");
});

it("an administrator gives a paper its role from the record; nobody else is offered it", async () => {
  const props = show({ initialSearch: "?needs=role" });
  fireEvent.change(await screen.findByLabelText("Use it as"), { target: { value: "SPECIFICATION" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(props.onRole).toHaveBeenCalledWith("c", "SPECIFICATION"));
});
it("a reader who may not set a role sees no control for it", async () => {
  show({ isAdmin: false, initialSearch: "?needs=role" });
  await screen.findByRole("complementary", { name: "The chosen paper" });
  expect(screen.queryByLabelText("Use it as")).toBeNull();
});

it("tells the page when the server has no register", async () => {
  status = 404;
  const props = show();
  await waitFor(() => expect(props.onAvailable).toHaveBeenCalledWith(false));
});

it("marks a row only from what a person recorded or the server's own lists", () => {
  expect(standing(row("x", { state: "superseded", state_words: "Superseded by Rev 2", needs: ["same_number"] }))?.word).toBe("Superseded");
  expect(standing(row("x", { same_number: [other("y")], needs: [] }))).toBeNull(); // linked already: nothing to look at
  expect(standing(row("x", { role: null, needs: [] }))).toBeNull(); // a query needs no role
  expect(listWords({ total: 1, buttons: [] } as never, "all", null, "pump")).toBe("1 paper found for \u201cpump\u201d");
});

it("clearing the last page of a list goes back to the page before it, never to an empty list", async () => {
  extra = Array.from({ length: 51 }, (_, i) => row(`p${i}`));
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  const { rerender } = render(<RegisterDesk {...props} refreshKey={0} />);
  await waitFor(() => expect(listed()).toBe(50));
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(listed()).toBe(1));
  extra = extra.slice(0, 50); // the paper on the last page got its role
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  await waitFor(() => expect(listed()).toBe(50));
  expect(screen.queryByText("Nothing is left on this list.")).toBeNull();
});

it("a new visit to the page opens the list its address names", async () => {
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, refreshKey: 0, adding: null, onFile: () => undefined };
  const { rerender } = render(<RegisterDesk {...props} initialSearch="" visit={1} />);
  fireEvent.click(await screen.findByTestId("need-role"));
  await waitFor(() => expect(listed()).toBe(1));
  rerender(<RegisterDesk {...props} initialSearch="" visit={2} />);
  await waitFor(() => expect(listed()).toBe(3));
});

describe("the browser's Back", () => {
  /** The page as App draws it: every Back hands it the address and a new visit. */
  function Page() {
    const [at, setAt] = useState({ search: window.location.search, visit: 0 });
    useEffect(() => {
      const pop = () => setAt((x) => ({ search: window.location.search, visit: x.visit + 1 }));
      window.addEventListener("popstate", pop);
      return () => window.removeEventListener("popstate", pop);
    }, []);
    return <RegisterDesk initialSearch={at.search} visit={at.visit} isAdmin onAvailable={vi.fn()} onOpen={vi.fn()} onDetails={vi.fn()} onReview={vi.fn()} onRole={vi.fn()} refreshKey={0} adding={<p>adding</p>} onFile={vi.fn()} />;
  }
  const papers = () => within(screen.getByRole("table")).getAllByRole("button").filter((b) => b.className.includes("kit-record-open"));
  const chosen = () => papers().findIndex((b) => b.getAttribute("aria-current") === "true");
  const find = () => screen.getByLabelText("Find a paper") as HTMLInputElement;
  beforeEach(async () => {
    vi.stubEnv("MODE", "production");
    window.history.pushState({ __epcRoute: true }, "", "/before");
    window.history.pushState({ __epcRoute: true }, "", "/documents");
    render(<Page />);
    await waitFor(() => expect(papers()).toHaveLength(3));
  });
  afterEach(() => { vi.unstubAllEnvs(); window.history.replaceState(null, "", "/"); });
  const back = async (to: string) => { window.history.back(); await waitFor(() => expect(window.location.pathname + window.location.search).toBe(to)); };

  it("closes a paper and leaves the list as it stands, also what was typed since", async () => {
    const entries = window.history.length;
    fireEvent.click(papers()[1]!);
    fireEvent.click(papers()[2]!); // the next paper: no entry of its own
    await waitFor(() => expect(chosen()).toBe(2));
    expect(window.location.search).toMatch(/^\?open=/);
    expect(window.history.length).toBe(entries + 1);
    await back("/documents");
    await waitFor(() => expect(chosen()).not.toBe(2));
    fireEvent.click(papers()[2]!);
    fireEvent.change(find(), { target: { value: "a" } }); // closes the paper
    await waitFor(() => expect(papers().length).toBeGreaterThan(1));
    fireEvent.click(papers()[1]!);
    await waitFor(() => expect(window.location.search).toMatch(/find=a&open=|open=.*find=a/));
    await back("/documents?find=a");
    expect(find().value).toBe("a");
  });

  it("leaves the page in one press when the paper was closed already, and when only the paper shown was pressed", async () => {
    fireEvent.click(papers()[2]!);
    fireEvent.change(find(), { target: { value: "a" } });
    await waitFor(() => expect(window.location.search).toBe("?find=a"));
    await back("/before");
  });

  it("returns to All columns from a paper opened there", async () => {
    fireEvent.click(screen.getByRole("button", { name: "All columns" }));
    await waitFor(() => expect(window.location.search).toBe("?view=columns"));
    await waitFor(() => expect(papers()).toHaveLength(3));
    fireEvent.click(papers()[1]!);
    await waitFor(() => expect(window.location.search).toMatch(/^\?open=/));
    cleanup(); // a reload
    render(<Page />);
    await waitFor(() => expect(chosen()).toBe(1));
    await back("/documents?view=columns");
    await waitFor(() => expect(screen.getByRole("button", { name: "All columns" })).toHaveAttribute("aria-pressed", "true"));
  });

  it("saving the use of the paper that already stood beside the list leaves nothing to undo", async () => {
    act(() => { window.history.pushState({ __epcRoute: true }, "", "/documents?needs=role"); window.dispatchEvent(new PopStateEvent("popstate")); });
    fireEvent.change(await screen.findByLabelText("Use it as"), { target: { value: "SPECIFICATION" } });
    const entries = window.history.length;
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(window.location.search).toMatch(/open=/));
    expect(window.history.length).toBe(entries);
  });

  it("a link to one paper while the page is open makes no second entry", async () => {
    const entries = window.history.length;
    act(() => { window.history.pushState({ __epcRoute: true }, "", `/documents?open=${ROWS[2]!.document_id}`); window.dispatchEvent(new PopStateEvent("popstate")); });
    await waitFor(() => expect(chosen()).toBe(2));
    expect(window.history.length).toBe(entries + 1);
    await back("/documents");
    await waitFor(() => expect(chosen()).not.toBe(2));
  });
});

it("a read that fails leaves the old list under its own name", async () => {
  show();
  await waitFor(() => expect(listed()).toBe(3));
  status = 500;
  fireEvent.click(screen.getByTestId("need-role"));
  expect(await screen.findByText(/The list could not be read again/)).toBeInTheDocument();
  expect(screen.getByTestId("desk-list-words")).toHaveTextContent("3 papers");
});

it("an address naming an unknown type shows every paper, not the earlier page", async () => {
  const props = show({ initialSearch: "?kind=nonsense" });
  await waitFor(() => expect(listed()).toBe(3));
  expect(props.onAvailable).toHaveBeenCalledWith(true);
  expect(props.onAvailable).not.toHaveBeenCalledWith(false);
});

it("a role picked and not yet saved stays when a newer paper arrives, also after another type was pressed", async () => {
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  extra = [row("m", { role: null, needs: ["role"] })];
  const { rerender } = render(<RegisterDesk {...props} refreshKey={0} />);
  fireEvent.click(await screen.findByTestId("register-button-contract"));
  await waitFor(() => expect(calls.at(-1)!.searchParams.get("button")).toBe("contract"));
  fireEvent.change(await screen.findByLabelText("Use it as"), { target: { value: "SPECIFICATION" } });
  extra = [row("newer", { role: null, needs: ["role"] }), ...extra];
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  await waitFor(() => expect(listed()).toBe(2));
  expect(screen.getByLabelText("Use it as")).toHaveValue("SPECIFICATION");
});

it("an empty search never turns into \u201cnothing is left\u201d when the next list cannot be read", async () => {
  extra = [];
  show();
  expect(await screen.findByText("No paper matches these choices.")).toBeInTheDocument();
  status = 500;
  fireEvent.click(screen.getByTestId("need-role"));
  expect(await screen.findByText(/The list could not be read again/)).toBeInTheDocument();
  expect(screen.queryByText("Nothing is left on this list.")).toBeNull();
});

it("a first read that fails for another reason does not drop the type its address names", async () => {
  status = 500;
  const props = show({ initialSearch: "?kind=contract" });
  await waitFor(() => expect(props.onAvailable).toHaveBeenCalledWith(false));
  expect(calls.every((c) => c.searchParams.get("button") === "contract")).toBe(true);
});

it("\u201cAll columns\u201d goes back a page too when its last page is cleared", async () => {
  extra = Array.from({ length: 101 }, (_, i) => row(`p${i}`));
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  const { rerender } = render(<RegisterDesk {...props} initialSearch="?view=columns" refreshKey={0} />);
  fireEvent.click(await screen.findByRole("button", { name: /^Next/ }));
  await waitFor(() => expect(calls.at(-1)!.searchParams.get("offset")).toBe("100"));
  extra = Array.from({ length: 100 }, (_, i) => row(`p${i}`));
  rerender(<RegisterDesk {...props} initialSearch="?view=columns" refreshKey={1} />);
  await waitFor(() => expect(calls.at(-1)!.searchParams.get("offset") ?? "0").toBe("0"));
  expect(screen.queryByText(/No document matches/)).toBeNull();
});

it("a role picked for the last paper of the page stays when a newer paper pushes it to the next page", async () => {
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  extra = Array.from({ length: 50 }, (_, i) => row(`p${i}`, { role: null, needs: ["role"] }));
  const { rerender } = render(<RegisterDesk {...props} refreshKey={0} />);
  fireEvent.click(await screen.findByRole("button", { name: /INV-p49/ }));
  fireEvent.change(await screen.findByLabelText("Use it as"), { target: { value: "SPECIFICATION" } });
  extra = [row("newer"), ...extra];
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  await waitFor(() => expect(screen.queryByRole("button", { name: /INV-p49/ })).toBeNull());
  expect(screen.getByLabelText("Use it as")).toHaveValue("SPECIFICATION");
});

it.each([[404, false], [500, true]])("a chosen paper that left the list and cannot be read (%i) says so; its old record stays only when it may still exist", async (code, stays) => {
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  extra = [row("a"), row("b")];
  const { rerender } = render(<RegisterDesk {...props} refreshKey={0} />);
  fireEvent.click(await screen.findByRole("button", { name: /INV-b/ }));
  recordStatus = code;
  extra = [row("a")];
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  expect(await screen.findByText(/Invented reason/)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { level: 2, name: "Title b" }) !== null).toBe(stays);
});

it("one paper's problem is never said of the next: a role typed there stays", async () => {
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  extra = [row("a", { role: null }), row("b")];
  const { rerender } = render(<RegisterDesk {...props} refreshKey={0} />);
  fireEvent.click(await screen.findByRole("button", { name: /INV-b/ }));
  recordStatus = 404;
  extra = [row("a", { role: null })];
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  await screen.findByText(/Invented reason/);
  recordStatus = 500;
  fireEvent.click(screen.getByRole("button", { name: /INV-a/ }));
  fireEvent.change(await screen.findByLabelText("Use it as"), { target: { value: "SPECIFICATION" } });
  extra = [row("newer")];
  rerender(<RegisterDesk {...props} refreshKey={2} />);
  await waitFor(() => expect(screen.queryByRole("button", { name: /INV-a/ })).toBeNull());
  expect(screen.getByLabelText("Use it as")).toHaveValue("SPECIFICATION");
});

it("says what a figure means and who mends it: a person's choices apart from what the app reads by itself", async () => {
  show();
  const mine = await screen.findByRole("group", { name: "For you to settle" });
  const apps = screen.getByRole("group", { name: "What the app has read from the papers" });
  expect(within(mine).getAllByRole("button")).toHaveLength(2);
  expect(within(apps).getByTestId("need-revision")).toHaveTextContent("Revision or issue date: found on 3 of 3");
  expect(within(apps).getByTestId("need-revision")).toBeDisabled(); // nothing is left there to open
  expect(decideTile({ id: "same_number", count: 251, of: 900, numbers: 125 })).toMatchObject({ count: 125, words: "251 files to compare" }); // the Dashboard's own figure
  expect(readTile({ id: "title", count: 605, of: 2017, numbers: null })).toEqual({ what: "Title", words: "Found on 1,412 of 2,017", rest: "See the other 605" });
});

it("nothing to settle: no tile asks for it", async () => {
  extra = [];
  const kept = ROWS.map((r) => r.needs);
  ROWS.forEach((r) => { r.needs = []; });
  show();
  await screen.findByRole("group", { name: "What the app has read from the papers" });
  expect(screen.queryByRole("group", { name: "For you to settle" })).toBeNull();
  ROWS.forEach((r, i) => { r.needs = kept[i]; });
});

it("a row never repeats itself, and never names a kind that is not known", () => {
  const no = { title: null, number: "INV-0012-SP-7", revision: "00" };
  expect(titleLine(row("x", { ...no, name: "INV-0012-SP-7_00.pdf" }))).toBe("Title not found");
  expect(titleLine(row("x", { ...no, name: "INV-0012-SP-7 lid study.pdf" }))).toBe("Lid study"); // its number stands beside it already
  expect(fromFileName(row("x", { ...no, name: "INV-0012-SP-7 lid study.pdf" }))).toBe(true); // and the row says where the words come from
  expect(fromFileName(row("x"))).toBe(false);
  expect(fromFileName(row("x", { ...no, name: "INV-0012-SP-7_00.pdf" }))).toBe(false);
  expect(titleLine(row("x", { ...no, name: "INV-0012-SP-7_00.pdf", needs: ["not_read_yet"] }))).toBe("Not read yet");
  expect(titleLine(row("x", { ...no, number: null, name: "scan_1.pdf" }))).toBe("Scan 1");
  expect(kindWords(row("x", { needs: ["kind", "not_read_yet"] }), "Anything")).toBe("Not read yet");
  expect(kindWords(row("x", { needs: ["kind"] }), "Anything")).toBe("Type unclear");
  expect(kindWords(row("x"), "Datasheet (read from the paper)")).toBe("Datasheet");
});

it("the app's suggestion is one press, never a choice already made; what tells shared numbers apart is said", async () => {
  extra = [row("c", { role: null, needs: ["role", "same_number"], same_number: [other("t")], same_number_why: "two editions with different dates",
    role_suggestion: { role: "CONTRACT_DOCUMENT", label: "Contract document", reason: "its name says it is a schedule of the contract" } })];
  const props = show();
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  expect(record).toHaveTextContent("The app suggests \u201cContract document\u201d: its name says it is a schedule of the contract. Nothing is saved until you confirm.");
  expect(record).toHaveTextContent("Two editions with different dates. The app does not say which one governs.");
  expect(screen.getByLabelText("Or use it as")).toHaveValue("");
  expect(props.onRole).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Yes, use it as contract document" }));
  await waitFor(() => expect(props.onRole).toHaveBeenCalledWith("c", "CONTRACT_DOCUMENT"));
});

it("a paper held twice shows its copy, what differs, and still opens it", async () => {
  extra = [row("c", { copies: [{ id: "old", filename: "GATE-1 old.pdf", difference: "manager, coordinator", set_at: "2026-12-24T10:00:00+00:00" }] })];
  const props = show();
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  expect(record).toHaveTextContent("The same paper, held twice");
  expect(record).toHaveTextContent("Different words: manager, coordinator");
  fireEvent.click(screen.getByRole("button", { name: /GATE-1 old\.pdf/ }));
  expect(props.onOpen).toHaveBeenCalledWith("old");
});

it("the paper just settled stays in view, but a save that ends late never takes the place of the paper chosen since", async () => {
  const use = { role: "CONTRACT_DOCUMENT", label: "Contract document", reason: "an invented reason" };
  extra = [row("a", { role: null, needs: ["role"], role_suggestion: use }), row("b", { role: null, needs: ["role"], role_suggestion: use })];
  const props = show();
  const yes = () => screen.getByRole("button", { name: "Yes, use it as contract document" });
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  let done = () => {};
  hold = new Promise((resolve) => { done = resolve; });
  fireEvent.click(yes());
  fireEvent.click(screen.getByRole("button", { name: /Title b/ }));
  done();
  await waitFor(() => expect(props.onRole).toHaveBeenCalledWith("a", "CONTRACT_DOCUMENT"));
  expect(within(record).getByRole("heading", { level: 2 })).toHaveTextContent("Title b");
  extra = [row("a", { role: null, needs: ["role"], role_suggestion: use })]; // b leaves the list once its use is saved
  fireEvent.click(yes());
  await waitFor(() => expect(props.onRole).toHaveBeenLastCalledWith("b", "CONTRACT_DOCUMENT"));
  expect(within(record).getByRole("heading", { level: 2 })).toHaveTextContent("Title b");
});

it("saving the paper that the page showed by itself never pulls the reader up to its title", async () => {
  const use = { role: "CONTRACT_DOCUMENT", label: "Contract document", reason: "an invented reason" };
  extra = [row("a", { role: null, needs: ["role"], role_suggestion: use }), row("b", { role: null, needs: ["role"], role_suggestion: use })];
  const props = show();
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  const heading = () => within(record).getByRole("heading", { level: 2 });
  fireEvent.click(await screen.findByRole("button", { name: /Title b/ }));
  await waitFor(() => expect(heading()).toHaveFocus()); // a chosen paper is brought to the reader
  fireEvent.change(screen.getByLabelText("Find a paper"), { target: { value: "a" } });
  await waitFor(() => expect(heading()).toHaveTextContent("Title a"));
  fireEvent.click(screen.getByRole("button", { name: "Yes, use it as contract document" }));
  await waitFor(() => expect(props.onRole).toHaveBeenCalledWith("a", "CONTRACT_DOCUMENT"));
  expect(heading()).not.toHaveFocus();
});

it("a refresh that comes while a use is being saved does not move the page on to the next paper", async () => {
  const use = { role: "CONTRACT_DOCUMENT", label: "Contract document", reason: "an invented reason" };
  extra = [row("a", { role: null, needs: ["role"], role_suggestion: use }), row("b", { role: null, needs: ["role"], role_suggestion: use })];
  const props: RegisterDeskProps = { isAdmin: true, onAvailable: vi.fn(), onOpen: vi.fn(), onDetails: vi.fn(), onRole: vi.fn(), refreshKey: 0, adding: <p>adding</p>, onFile: vi.fn() };
  const { rerender } = render(<RegisterDesk {...props} />);
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  let done = () => {};
  hold = new Promise((resolve) => { done = resolve; });
  fireEvent.click(await screen.findByRole("button", { name: "Yes, use it as contract document" }));
  extra = extra.filter((r) => r.document_id === "b"); // the server has stored it, its answer is still on the way
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  await waitFor(() => expect(listed()).toBe(1));
  done();
  await waitFor(() => expect(props.onRole).toHaveBeenCalledWith("a", "CONTRACT_DOCUMENT"));
  expect(within(record).getByRole("heading", { level: 2 })).toHaveTextContent("Title a");
});

it("nothing stands chosen that is not saved: no use shows \u201cChoose one\u201d and no Save; a saved use is said in words and changed on purpose", async () => {
  extra = [row("a", { role: null, needs: ["role"] }), row("b", { role: "COMPANY_STANDARD" })];
  show();
  expect(await screen.findByLabelText("Use it as")).toHaveValue("");
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Title b/ }));
  expect(await screen.findByTestId("saved-use")).toHaveTextContent("Company standard");
  expect(screen.queryByLabelText("Use it as")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Change" }));
  expect(screen.getByLabelText("Use it as")).toHaveValue("COMPANY_STANDARD");
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull(); // nothing to save until another is picked
});

it("a row says its title first, then its number and what still asks for a look", async () => {
  extra = [row("a", { title: "Invented welding procedure", role: null, needs: ["role"], date: "2026-03-02", type_words: "Procedure", type: "procedure" })];
  show();
  const line = within(await screen.findByRole("table")).getAllByRole("row")[1];
  expect(line.textContent).toMatch(/^Invented welding procedure INV-a, revision 1 Say what it is forProcedure12 Mar 2026$/);
});

it("a choice not yet saved is never replaced by a suggestion that arrives in the background", async () => {
  const props = { isAdmin: true, onAvailable: () => undefined, onOpen: () => undefined, onDetails: () => undefined, onRole: () => undefined, adding: null, onFile: () => undefined };
  const suggest = (role: string) => row("s", { role: null, needs: ["role"], role_suggestion: { role, label: role, reason: "an invented reason" } });
  extra = [row("s", { role: null, needs: ["role"] })];
  const { rerender } = render(<RegisterDesk {...props} refreshKey={0} />);
  fireEvent.change(await screen.findByLabelText("Use it as"), { target: { value: "SPECIFICATION" } });
  extra = [suggest("SUPPORTING_DOCUMENT")];
  rerender(<RegisterDesk {...props} refreshKey={1} />);
  expect(await screen.findByText(/an invented reason/)).toBeInTheDocument();
  expect(screen.getByLabelText("Or use it as")).toHaveValue("SPECIFICATION");
});

it("a reader who cannot settle these is not told to", async () => {
  show({ isAdmin: false });
  expect(await screen.findByRole("group", { name: "For an administrator to settle" })).toBeInTheDocument();
});

it("\u201cAll columns\u201d: a row opens the paper's record, an empty value is said in words, a heading sorts, and an old address of the cards opens the list", async () => {
  extra = [row("a", { title: "Invented pump list", revision: null, flags: { revision: { state: "not_found", words: "not found", why: "invented" } } as never }), row("b")];
  const props = show({ initialSearch: "?view=columns" });
  expect(await screen.findByRole("button", { name: /Invented pump list/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Cards" })).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull(); // nothing to tick for who cannot use it
  const line = screen.getByRole("button", { name: /Invented pump list/ }).closest("tr")!;
  expect(line).toHaveTextContent("Not found");
  expect(within(line).getAllByRole("button")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: /^Issued/ }));
  await waitFor(() => expect(calls.at(-1)!.searchParams.get("sort")).toBe("date"));
  fireEvent.click(screen.getByRole("button", { name: /Invented pump list/ }));
  const record = await screen.findByRole("complementary", { name: "The chosen paper" });
  expect(within(record).getByRole("heading", { level: 2 })).toHaveTextContent("Invented pump list");
  fireEvent.click(within(record).getByRole("button", { name: "More for this file" }));
  expect(props.onFile).toHaveBeenCalledWith("a");
  cleanup();
  show({ initialSearch: "?view=cards" });
  expect(await screen.findByRole("complementary", { name: "The chosen paper" })).toBeInTheDocument();
});

it("an administrator ticks several papers in \u201cAll columns\u201d without opening them", async () => {
  const onToggle = vi.fn(), keep = vi.fn();
  show({ initialSearch: "?view=columns", pick: { ids: ["b"], onToggle, keep, bar: <p>1 selected</p> } });
  const boxes = await screen.findAllByRole("checkbox");
  expect(boxes).toHaveLength(3);
  expect(boxes.filter((b) => (b as HTMLInputElement).checked)).toHaveLength(1);
  expect(screen.getByText("1 selected")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: /Tick Title c/ }));
  expect(onToggle).toHaveBeenCalledWith("c");
  expect(screen.queryByRole("complementary", { name: "The chosen paper" })).toBeNull();
});

it("a tick stays only while its paper is shown, and the wide list is found again as it was left", async () => {
  const keep = vi.fn();
  show({ initialSearch: "?view=columns", pick: { ids: ["a"], onToggle: vi.fn(), keep, bar: null } });
  await screen.findAllByRole("checkbox");
  await waitFor(() => expect(keep).toHaveBeenLastCalledWith(["a", "b", "c"])); // said after the rows are drawn, not with them
  fireEvent.click(screen.getByTestId("register-button-drawing"));
  await waitFor(() => expect(keep).toHaveBeenLastCalledWith(["b"]));
  fireEvent.change(screen.getByLabelText("Order"), { target: { value: "date-desc" } }); // also where a phone shows no headings
  await waitFor(() => expect(calls.at(-1)!.searchParams.get("sort")).toBe("date"));
  fireEvent.click(screen.getByRole("button", { name: /Title b/ }));
  await screen.findByRole("complementary", { name: "The chosen paper" });
  await waitFor(() => expect(keep).toHaveBeenLastCalledWith([])); // the ticks go with the list
  fireEvent.click(screen.getByRole("button", { name: "All columns" }));
  expect(await screen.findByLabelText("Order")).toHaveValue("date-desc");
});

it("says so when \u201cAll columns\u201d cannot be read, and offers a file's tools to an administrator only", async () => {
  show({ isAdmin: false });
  await screen.findByRole("complementary", { name: "The chosen paper" });
  expect(screen.queryByRole("button", { name: "More for this file" })).toBeNull();
  status = 500;
  fireEvent.click(screen.getByRole("button", { name: "All columns" }));
  expect(await screen.findByText("Not found.")).toBeInTheDocument();
  expect(screen.queryByText("Loading your papers\u2026")).toBeNull();
  status = 200;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(listed()).toBe(3));
});

it("a value the app saw and did not take is never called not found: its record gives the reason", async () => {
  const flag = (state: string, why: string) => ({ state, words: "not read", why, seen: null });
  extra = [row("a", { revision: null, flags: { date: flag("not_read", "the first page shows more than one date: which one is current is not read"), revision: flag("not_read", "no revision in the file name or on the first page"), discipline: flag("not_yet", "") } as never })];
  show();
  expect(await screen.findByText("The first page shows more than one date: which one is current is not read.")).toBeInTheDocument();
  expect(screen.getAllByText("Not certain").length).toBeGreaterThan(0);
  expect(screen.getByText(/^Not seen in the file name or on the first pages: revision\./)).toBeInTheDocument();
  expect(screen.getByText(/^The app has not looked for these yet: /)).toHaveTextContent("discipline");
});

it("one contract paper stands once: its other files are folded under it, counted, and open with one press", async () => {
  const part = (id: string, also_held: string[], over: Partial<RegisterRow> = {}) => row(id, { part: "Schedule B", also_held, ...over });
  extra = [part("new1", ["new2"]), part("new2", ["new1"]), part("old", [], { older_than: { document_id: "new1", revision: "2" } }), row("alone")];
  show();
  const more = await screen.findByRole("button", { name: "1 more file of this part" });
  expect(listed()).toBe(3);
  expect(more).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByText("1 to 4 of 4, 1 of them folded under the same part")).toBeInTheDocument();
  expect(screen.getByText("Older revision")).toBeInTheDocument();
  fireEvent.click(more);
  expect(listed()).toBe(4);
  expect(screen.getByText("1 to 4 of 4")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Hide 1 more file of this part" }));
  expect(listed()).toBe(3);
  fireEvent.click(screen.getByRole("button", { name: "All columns" }));
  expect(await screen.findByText("Showing 1 to 4 of 4, 1 of them folded under the same part.")).toBeInTheDocument();
  expect(listed()).toBe(3);
});

it("a chosen file is never folded out of sight, and a list to settle shows every file", async () => {
  extra = [row("x", { also_held: ["y"], needs: ["same_number"] }), row("y", { also_held: ["x"], needs: ["same_number"] })];
  expect(groups(extra).map((g) => g.map((r) => r.document_id))).toEqual([["x", "y"]]);
  show({ initialSearch: "?open=y" });
  await screen.findByRole("button", { name: "Hide 1 more file of this part" });
  expect(listed()).toBe(2);
  fireEvent.click(screen.getByRole("button", { name: "Hide 1 more file of this part" })); // a press of a person is kept
  expect(listed()).toBe(1);
  fireEvent.click(screen.getByRole("button", { name: /Title x/ }));
  expect(listed()).toBe(1);
  fireEvent.click(screen.getByTestId("need-same_number"));
  await waitFor(() => expect(listed()).toBe(2));
  expect(screen.queryByRole("button", { name: /more file/ })).toBeNull();
});

it("an older revision leads to the newer one, and a contract part is not said to miss a number", async () => {
  extra = [row("old", { number: null, part: "Schedule B", older_than: { document_id: "new", revision: "07" } }), row("new", { number: null, part: "Schedule B", title: "The newer one", revision: "07" })];
  show();
  expect(await screen.findByText(/A newer revision \(07\) of Schedule B is in the library/)).toBeInTheDocument();
  expect(screen.queryByText(/No number found/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show the newer one" }));
  expect(await screen.findByRole("heading", { name: "The newer one" })).toBeInTheDocument();
});
