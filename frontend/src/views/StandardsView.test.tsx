/**
 * The Standards Library screen.
 *
 * What these assert is what the screen REFUSES to say, because that is where
 * this product's value is:
 *
 *  - a standard with nothing extracted says so, and never "0 requirements",
 *    which reads as "this standard requires nothing";
 *  - a requirement whose clause could not be identified says "clause not
 *    identified" and never a guessed number;
 *  - a superseded standard is labelled and still openable;
 *  - an extracted-but-unconfirmed requirement is labelled a guess.
 *
 * Mutations: M35-M38 in `scripts/mutation_check.py`; the phase-3B
 * structured reading, M1620-M1639 in `scripts/mutations/standards_structured.py`.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { StandardsView } from "./StandardsView";
import type { StandardRequirement, StandardSearch, StandardSummary } from "../types/api";
import { NEW_LOOK } from "../look";

const base: StandardSummary = {
  id: "doc_std", filename: "SAES-A-105.pdf", status: "ready", page_count: 20,
  uploaded_at: "2026-09-18T00:00:00Z", title: "Coating systems",
  document_number: "SAES-A-105", revision: "2021", effective_date: "2021-03-01",
  discipline: "Mechanical", superseded_by: null, superseded: false,
  requirement_count: 0, awaiting_verification: 0,
};

const requirement: StandardRequirement = {
  id: "r1", standard_document_id: "doc_std", clause: "5.3.3", page: 9,
  chunk_id: "c1", requirement_text: "The coating shall be applied in three coats.",
  source_text: "The coating shall be applied in three coats.", category: null,
  extraction_method: "extracted", confidence: 0.9, confirmed_by: null,
  confirmed_at: null, needs_verification: false, citation_resolves: true,
  created_at: "2026-09-18T00:00:00Z", updated_at: "2026-09-18T00:00:00Z",
  // Phase 3B: every structured field null, which is what a statement with no
  // recognised limit - and every pre-3B row - looks like.
  requirement_type: null, field: null, operator: null, value: null, unit: null,
  raw_value: null, raw_unit: null, condition: null, exceptions: [],
  discipline: null, table_row: null,
};

function mockApi(opts: {
  standards?: StandardSummary[];
  requirements?: StandardRequirement[];
  revisions?: StandardSummary[];
  onPost?: (url: string, body: unknown) => void;
  /** Answer this list with a server error instead of a body. */
  failing?: "requirements" | "revisions";
  /** What the server's word search answers; without it the server does not know the search. */
  search?: StandardSearch;
} = {}) {
  const json = (body: unknown) =>
    new Response(JSON.stringify(body), {
      status: 200, headers: { "Content-Type": "application/json" },
    });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const href = String(url);
    if (init?.method === "POST") {
      opts.onPost?.(href, init.body ? JSON.parse(String(init.body)) : null);
      if (href.includes("/extract")) {
        return json({ document_id: "doc_std", chunks_read: 3, requirements: 1,
                      awaiting_verification: 0 });
      }
      return json({ superseded_by: null });
    }
    if (href.includes("/standards/missing")) return json([]);
    if (href.includes("/standards/search")) return opts.search ? json(opts.search) : new Response("{}", { status: 404 });
    if (opts.failing && href.includes(`/${opts.failing}`)) {
      return new Response(JSON.stringify({ error: { code: "internal_error", message: "the list broke" } }), {
        status: 500, headers: { "Content-Type": "application/json" },
      });
    }
    if (href.includes("/requirements")) return json(opts.requirements ?? []);
    if (href.includes("/revisions")) return json(opts.revisions ?? [base]);
    if (href.includes("/clauses")) return json([]);
    return json(opts.standards ?? [base]);
  }));
}

beforeEach(() => { vi.restoreAllMocks(); });

describe("the library list: search and families", () => {
  const many = (n: number): StandardSummary[] =>
    Array.from({ length: n }, (_, i) => ({
      ...base, id: `s${i}`, filename: `SAES-Z-${i}.pdf`, document_number: `SAES-Z-${i}`, title: null,
    }));

  it("groups by family with the count of that family", async () => {
    mockApi({ standards: [...many(3), { ...base, id: "api1", filename: "API 610.pdf", document_number: null, title: null }] });
    render(<StandardsView />);
    expect(await screen.findByRole("region", { name: "SAES standards" })).toBeTruthy();
    expect(screen.getByRole("region", { name: "API standards" })).toBeTruthy();
    expect(screen.getByTestId("standards-shown").textContent).toBe("4 in your library");
  });

  it("filters by the search and says how many of how many match", async () => {
    mockApi({ standards: [...many(3), { ...base, id: "api1", filename: "API 610.pdf", document_number: null, title: null }] });
    render(<StandardsView />);
    await screen.findByRole("region", { name: "SAES standards" });
    fireEvent.change(screen.getByLabelText("Search the standards library"), { target: { value: "610" } });
    expect(screen.queryByRole("region", { name: "SAES standards" })).toBeNull();
    // a first part of the answer is never counted as if it were all
    expect(screen.getByTestId("standards-shown").textContent).toBe("Searching");
    expect(screen.getByText("Still searching. More can follow, and the order can change.")).toBeTruthy();
    expect(screen.getByRole("region", { name: "API standards" })).not.toHaveTextContent("match");
    await waitFor(() => expect(screen.queryByText(/Still searching/)).toBeNull());
    expect(screen.getByTestId("standards-shown").textContent).toBe("1 of 4 in your library match");
    expect(screen.getByRole("region", { name: "API standards" })).toHaveTextContent("API, oil and gas equipment (1 of 1 match)");
  });

  it("finds a subject with the server's word search, best match first, and says what it read", async () => {
    const rows = [
      ...many(2), { ...base, id: "n20", filename: "NFPA 20.pdf", document_number: null, title: null, shown_title: "Invented fire pump rules" },
      { ...base, id: "far", filename: "API 610.pdf", document_number: null, title: null },
    ];
    mockApi({ standards: rows, search: { ids: ["n20", "s1"], partial_match: false, read_as: [{ typed: "fier", read: "fire" }] } });
    render(<StandardsView />);
    await screen.findByRole("region", { name: "SAES standards" });
    expect(screen.getByRole("button", { name: /NFPA 20/ })).toHaveTextContent("Invented fire pump rules");
    fireEvent.change(screen.getByLabelText("Search the standards library"), { target: { value: "fier water pumps" } });
    expect(screen.getByText("Searching.")).toBeTruthy(); // never "nothing found" before the server has answered
    expect(await screen.findByText('"fier" was read as "fire".')).toBeTruthy();
    expect(screen.getAllByRole("region").map((r) => r.getAttribute("aria-label")).filter((n) => n?.endsWith("standards"))).toEqual(["NFPA standards", "SAES standards"]);
    expect(screen.getByTestId("standards-shown").textContent).toBe("2 of 4 in your library match");
    expect(screen.queryByRole("button", { name: /API 610/ })).toBeNull();
  });

  it("names the equal word that was looked for too", async () => {
    mockApi({ standards: [...many(2), { ...base, id: "coat", filename: "SAES-Z-9.pdf", title: null, shown_title: "Invented coatings" }],
      search: { ids: ["coat"], partial_match: false, read_as: [], also: [{ typed: "painting", read: "coating" }] } });
    render(<StandardsView />);
    await screen.findByRole("region", { name: "SAES standards" });
    fireEvent.change(screen.getByLabelText("Search the standards library"), { target: { value: "painting" } });
    expect(await screen.findByText('Also looked for "coating": engineers use it for the same thing.')).toBeTruthy();
  });

  it("says nothing was found when the server cannot search, never Searching for ever", async () => {
    mockApi({ standards: many(3) });
    render(<StandardsView />);
    await screen.findByRole("region", { name: "SAES standards" });
    fireEvent.change(screen.getByLabelText("Search the standards library"), { target: { value: "zzzz" } });
    expect(await screen.findByText("No standard matches your search.")).toBeTruthy();
    expect(screen.queryByText("Searching.")).toBeNull();
    expect(screen.getByText(/What each standard covers could not be searched now/)).toBeTruthy();
  });

  it("draws a long family in part and shows the rest on request", async () => {
    mockApi({ standards: many(60) });
    render(<StandardsView />);
    await screen.findByRole("region", { name: "SAES standards" });
    expect(screen.getAllByRole("button", { name: /SAES-Z-/ })).toHaveLength(6);
    // 25 more at a time (H's audit 27: a family of 272 drew all of them at once): 6 -> 31 -> 56 -> 60, and the count says so
    expect(screen.getByText("Showing 6 of 60.")).toBeTruthy(); // the kit's ShowMore; the family is named by its section
    fireEvent.click(screen.getByRole("button", { name: "Show 25 more" }));
    expect(screen.getAllByRole("button", { name: /SAES-Z-/ })).toHaveLength(31);
    fireEvent.click(screen.getByRole("button", { name: "Show 25 more" }));
    fireEvent.click(screen.getByRole("button", { name: "Show 4 more" }));
    expect(screen.getAllByRole("button", { name: /SAES-Z-/ })).toHaveLength(60);
    expect(screen.queryByText(/Showing \d+ of 60/)).toBeNull();
  });

  it.runIf(NEW_LOOK)("with many families it opens with one door each; a door lists its own and a search looks through all of them", async () => {
    const one = (id: string) => ({ ...base, id, filename: `${id}.pdf`, document_number: id, title: null });
    mockApi({ standards: [...many(8), one("API 610"), one("ISO 9001"), one("NFPA 20"), one("IEC 60079")] });
    render(<StandardsView isAdmin />);
    const door = await screen.findByRole("button", { name: /^SAES\s*8\s*engineering standards/ });
    expect(screen.queryByRole("button", { name: /SAES-Z-/ })).toBeNull(); // no list nobody asked for
    expect(screen.getByRole("button", { name: "Show superseded" })).toBeTruthy(); // what is left out can be brought back from here
    fireEvent.click(door);
    expect(document.activeElement?.textContent).toContain("SAES, engineering standards"); // the keyboard goes on at the list
    expect(screen.getAllByRole("button", { name: /SAES-Z-/ })).toHaveLength(8);
    expect(screen.queryByRole("button", { name: /^API/ })).toBeNull();
    fireEvent.change(screen.getByLabelText("Search the standards library"), { target: { value: "20" } });
    expect(screen.getByRole("button", { name: /^NFPA 20/ })).toBeTruthy(); // not only in the opened family
    fireEvent.change(screen.getByLabelText("Search the standards library"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "All families" }));
    expect(document.activeElement?.textContent).toBe("Which standards do you look for?");
    fireEvent.click(screen.getByRole("button", { name: "Show superseded" }));
    await waitFor(() => expect(screen.getByTestId("standards-shown")).toHaveTextContent("Superseded ones are left out"));
    expect(screen.getByRole("button", { name: /^API\s*1/ })).toBeTruthy();
    // notes stand folded under the list, never above it
    expect(screen.getByTestId("standards-notes").closest("details")?.open ?? false).toBe(false);
  });

  it("two rows that read the same keep their file names, and one that reviews leave out says so", async () => {
    mockApi({ standards: [{ ...base, id: "a", filename: "old copy.pdf" }, { ...base, id: "b", filename: "new copy.pdf", held_for_confirmation: true }, { ...base, id: "c", document_number: "SAES-A-900", filename: "nine.pdf" }] });
    render(<StandardsView />);
    expect(await screen.findByRole("button", { name: /old copy\.pdf/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /new copy\.pdf/ })).toHaveTextContent(NEW_LOOK ? "Reviews do not use it yet" : "new copy");
    if (NEW_LOOK) expect(screen.getByRole("button", { name: /SAES-A-900/ }).textContent).not.toContain("nine.pdf");
  });

  it("names a book by its title when it has no number, and by the file name when it has neither", async () => {
    mockApi({ standards: [
      { ...base, id: "t", filename: "f1.pdf", document_number: null, title: "Pump rules" },
      { ...base, id: "f", filename: "5521.pdf", document_number: null, title: null },
    ] });
    render(<StandardsView />);
    expect(await screen.findByRole("button", { name: /Pump rules/ })).toBeTruthy();
    // named by its file name; the "File: 5521.pdf" line under the title "5521" said the same again, so it is gone (C's walk)
    const byFile = screen.getByRole("button", { name: /5521/ });
    expect(byFile.textContent).not.toMatch(/File:/);
  });
});

describe("the library list", () => {
  it("says no requirements have been extracted, not '0 requirements'", async () => {
    mockApi({ standards: [{ ...base, requirement_count: 0 }] });
    render(<StandardsView />);
    expect(await screen.findByText(/no requirements read yet/i)).toBeTruthy();
    // "0 requirements" would read as "this standard requires nothing".
    expect(screen.queryByText(/^0 requirements/)).toBeNull();
  });

  it("counts requirements when there are some", async () => {
    mockApi({ standards: [{ ...base, requirement_count: 12, awaiting_verification: 3 }] });
    render(<StandardsView />);
    expect(await screen.findByText(/12 requirements/)).toBeTruthy();
    // said once at the top, a small badge per standard (owner, 7 Dec 2026)
    expect(screen.getByTestId("to-confirm-badge").textContent).toMatch(/awaiting an engineer/);
    expect(screen.getByTestId("to-confirm-badge")).toHaveAttribute("title", "Not yet confirmed by an engineer");
    // the new look explains "To confirm" once, above the list; never in words on each row
    expect(screen.queryAllByText(/not yet confirmed by an engineer\b/).map((e) => e.dataset.testid)).toEqual(NEW_LOOK ? ["standards-to-confirm-note"] : []);
  });

  it("labels a superseded standard and still lets it be opened", async () => {
    mockApi({ standards: [{ ...base, superseded: true, superseded_by: "doc_new" }] });
    render(<StandardsView />);
    expect(await screen.findByText("Superseded")).toBeTruthy();
    // Still openable: readable and citable is a different question from
    // selectable.
    fireEvent.click(screen.getByRole("button", { name: /SAES-A-105/ }));
    expect(await screen.findByRole("tablist", { name: "Standard detail" })).toBeTruthy();
  });

  it.runIf(NEW_LOOK)("says how many standards wait for an administrator, and sends an administrator there; nothing is said when none waits", async () => {
    mockApi({ standards: [{ ...base, held_for_confirmation: true }, { ...base, id: "doc_b", held_for_confirmation: true, set_kind: "Standard drawing" }, { ...base, id: "doc_c", held_for_confirmation: false }] });
    const { unmount } = render(<StandardsView isAdmin />);
    expect(await screen.findByTestId("standards-waiting")).toHaveTextContent("2 of these wait for an administrator, 1 of them drawings and forms. Everyone can read and search them; a review uses one only after it is confirmed.");
    expect(screen.getByRole("heading", { name: /^Standard drawings, how a detail is built/ })).toBeInTheDocument();
    expect(screen.getByTestId("standards-shown")).toHaveTextContent("3 in your library: 2 standards, 1 drawings and forms");
    expect(screen.getByRole("link", { name: /Open Administration/ })).toHaveAttribute("href", "/admin");
    expect(screen.getAllByText("Reviews do not use it yet")).toHaveLength(2);
    unmount();
    mockApi();
    render(<StandardsView isAdmin />);
    await screen.findByTestId("standards-in-force");
    expect(screen.queryByTestId("standards-waiting")).toBeNull();
  });

  it("shows an active standard as active", async () => {
    mockApi();
    render(<StandardsView />);
    if (NEW_LOOK) {
      // said once above the list, not on every row (owner, 27 Nov 2026): no "Active" chip, and the in-force line is there
      expect(await screen.findByTestId("standards-in-force")).toHaveTextContent("the app does not say which one governs");
      expect(screen.queryByText("Active")).toBeNull();
    } else {
      expect(await screen.findByText("Active")).toBeTruthy();
    }
  });

  it("renders nothing for a field that was never recorded", async () => {
    mockApi({ standards: [{ ...base, discipline: null, revision: null,
                            effective_date: null, title: null }] });
    render(<StandardsView />);
    await screen.findByText(/no requirements read yet/i);
    expect(screen.queryByText("Unknown")).toBeNull();
    expect(screen.queryByText(/^Rev /)).toBeNull();
  });
});

describe("the requirements tab", () => {
  it("says a clause could not be identified rather than guessing one", async () => {
    mockApi({
      requirements: [{ ...requirement, clause: null, confidence: 0.6,
                       needs_verification: true }],
    });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    // in the list, and a moment later in the panel beside it, too: how many there are depends on who is faster
    expect((await screen.findAllByText("Clause number not found")).length).toBeGreaterThan(0);
    expect(screen.getByText("To confirm")).toHaveAttribute("title", "Waiting for an engineer to check");
  });

  it("shows text_quality as the reason a row awaits verification, and labels a definition", async () => {
    mockApi({
      requirements: [
        { ...requirement, id: "q1", confidence: 0.1, needs_verification: true,
          needs_verification_reason: "text_quality" },
        { ...requirement, id: "d1", requirement_type: "definition" },
      ],
    });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    expect(await screen.findByText(/The text looks garbled or mirrored/)).toBeTruthy();
    expect(screen.getByText("Definition, not a requirement")).toBeTruthy();
  });

  it("labels an extracted requirement as not yet confirmed", async () => {
    mockApi({ requirements: [requirement] });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    expect(await screen.findByText("To confirm")).toHaveAttribute("title", "Not yet confirmed by an engineer");
    expect(screen.getByText("5.3.3")).toBeTruthy();
    expect(screen.getByText(/page 9/)).toBeTruthy();
  });

  it("warns when a citation no longer resolves", async () => {
    mockApi({ requirements: [{ ...requirement, citation_resolves: false }] });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    expect(await screen.findByText(/the clause it points to has moved/i)).toBeTruthy();
  });

  it("says the standard has not been read, not that it has no requirements", async () => {
    mockApi({ requirements: [] });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    expect(
      await screen.findByText(/the requirements of this standard have not been read yet/i),
    ).toBeTruthy();
  });

  it("offers extraction only to an administrator", async () => {
    mockApi({ requirements: [] });
    const { unmount } = render(<StandardsView isAdmin={false} />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    await screen.findByText(/have not been read yet/i);
    expect(screen.queryByRole("button", { name: /read the requirements/i })).toBeNull();
    unmount();

    mockApi({ requirements: [] });
    render(<StandardsView isAdmin />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    expect(await screen.findByRole("button", { name: /read the requirements/i })).toBeTruthy();
  });
});

describe("the revision history tab", () => {
  it("lists the other revisions of the same standard number", async () => {
    mockApi({
      revisions: [
        { ...base, id: "doc_old", revision: "2019", superseded: true,
          superseded_by: "doc_std" },
        base,
      ],
    });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    fireEvent.click(screen.getByRole("tab", { name: "Revisions" }));
    expect(await screen.findByText("2019")).toBeTruthy();
    expect(screen.getByText("superseded")).toBeTruthy();
  });

  it("sends the supersede decision to the server", async () => {
    const posts: Array<{ url: string; body: unknown }> = [];
    mockApi({
      revisions: [{ ...base, id: "doc_new", revision: "2024" }, base],
      onPost: (url, body) => posts.push({ url, body }),
    });
    render(<StandardsView isAdmin />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    fireEvent.click(screen.getByRole("tab", { name: "Revisions" }));
    const select = await screen.findByLabelText("Superseded by");
    fireEvent.change(select, { target: { value: "doc_new" } });
    await waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0].url).toContain("/standards/doc_std/supersede");
    expect(posts[0].body).toEqual({ superseded_by: "doc_new" });
  });

  it("shows a replacement the admin cannot open read-only, never as 'Not superseded'", async () => {
    // rule 5: the server hides the id; a select would show "Not superseded" and a save could clear the link
    const hidden = { ...base, superseded: true, superseded_by: null, superseded_by_unreadable: true };
    mockApi({ revisions: [hidden], standards: [hidden] });
    render(<StandardsView isAdmin />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    fireEvent.click(screen.getByRole("tab", { name: "Revisions" }));
    expect(await screen.findByTestId("superseded-by-hidden")).toBeTruthy();
    expect(screen.getByText(/a document you cannot open/)).toBeTruthy();
    expect(screen.queryByLabelText("Superseded by")).toBeNull();
  });

  it("does not offer the supersede control to a non-admin", async () => {
    mockApi({ revisions: [base] });
    render(<StandardsView isAdmin={false} />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    fireEvent.click(screen.getByRole("tab", { name: "Revisions" }));

    // WAIT FOR THE TAB TO HAVE LOADED BEFORE ASSERTING AN ABSENCE.
    //
    // The first version of this test went straight to
    // `waitFor(() => expect(queryByLabelText(...)).toBeNull())`, which passes
    // on its FIRST tick - and on that tick the tab is still a spinner, so
    // nothing is on screen to find. It passed with the permission check
    // deleted (mutation M38 reported NOT DETECTED), because it was asserting
    // that a control had not rendered YET rather than that it never would.
    //
    // A positive assertion first is what makes the negative one mean
    // something: the revision list is on screen, so the form would be too.
    expect(await screen.findByText("2021")).toBeTruthy();
    expect(screen.queryByLabelText("Superseded by")).toBeNull();
  });
});

describe("the tab strip", () => {
  it("has no Applicability tab - that is phase 3B and is not half-built", async () => {
    mockApi();
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    const tabs = (await screen.findAllByRole("tab")).map((t) => t.textContent);
    expect(tabs).toEqual([
      "Original document", "Requirements", "Revisions", "Details",
    ]);
  });
});

describe("the Details tab (H's read of #1986)", () => {
  it("says the status in plain words and keeps the stored value folded under Technical detail", async () => {
    mockApi();
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    fireEvent.click(await screen.findByRole("tab", { name: "Details" }));
    expect(await screen.findByText("Ready")).toBeTruthy();
    expect(screen.getByText("ready").closest("details")).not.toBeNull();
  });
});

describe("audit 2026-09-30: a tab whose list failed says so, to everyone", () => {
  it("shows a requirements load failure to a non-admin instead of spinning", async () => {
    mockApi({ failing: "requirements" });
    render(<StandardsView isAdmin={false} />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    expect(await screen.findByText(/The requirements of this standard did not load/))
      .toBeTruthy();
    expect(screen.queryByText(/have not been read yet/i)).toBeNull();
  });

  it("shows a revisions load failure instead of spinning", async () => {
    mockApi({ failing: "revisions" });
    render(<StandardsView isAdmin={false} />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    fireEvent.click(screen.getByRole("tab", { name: "Revisions" }));
    expect(await screen.findByText(/The revisions of this standard did not load/))
      .toBeTruthy();
    expect(screen.queryByText(/No other revisions/)).toBeNull();
  });
});

describe("the structured reading of a requirement (phase 3B)", () => {
  const limitRow: StandardRequirement = {
    ...requirement, id: "r_limit", clause: "6.1.2",
    requirement_text: "For pipes larger than 2 inch, the wall thickness shall be at least 3 mm, except for pressure relief valves, which shall not exceed 115 dB(A).",
    requirement_type: "numeric_limit", operator: ">=", value: 3, unit: "mm",
    raw_value: "3", raw_unit: "mm", condition: "pipes larger than 2 inch",
    exceptions: [{ applies_to: "pressure relief valves", operator: "<=",
                   raw_value: "115", raw_unit: "dB(A)", value: 115, unit: "dB(A)" }],
  };

  async function openRequirements(rows: StandardRequirement[]) {
    mockApi({ requirements: rows });
    render(<StandardsView />);
    fireEvent.click(await screen.findByRole("button", { name: /SAES-A-105/ }));
    await screen.findByText(rows[0].requirement_text);
  }

  it("shows the limit, condition and exception beside the quoted clause", async () => {
    await openRequirements([limitRow]);
    const reading = screen.getByRole("region", { name: /how the app reads the quoted clause/i });
    // The quoted clause stays the primary content, outside the reading.
    expect(reading.textContent).not.toContain(limitRow.requirement_text);
    const pairs = [...reading.querySelectorAll("dt")].map((dt) =>
      [dt.textContent, dt.nextElementSibling?.textContent]);
    expect(pairs).toContainEqual(["Limit", "≥ 3 mm"]);
    expect(pairs).toContainEqual(["Applies to", "pipes larger than 2 inch"]);
    expect(pairs).toContainEqual(["Except", "pressure relief valves (≤ 115 dB(A))"]);
  });

  it("labels the reading a machine guess until an engineer confirms the row", async () => {
    await openRequirements([limitRow]);
    expect(screen.getByRole("region", {
      name: "How the app reads the quoted clause: not confirmed by an engineer yet",
    })).toBeTruthy();
    cleanup();
    await openRequirements([{ ...limitRow, confirmed_by: "u_eng", extraction_method: "human",
                              confirmed_at: "2026-09-20T00:00:00Z" }]);
    expect(screen.getByRole("region", { name: /confirmed by an engineer$/ })).toBeTruthy();
    expect(screen.queryByText(/not confirmed by an engineer/)).toBeNull();
  });

  it("renders nothing for a row whose structured fields are all null", async () => {
    await openRequirements([requirement]);
    expect(screen.queryByRole("region", { name: /how the app reads the quoted clause/i })).toBeNull();
    expect(screen.queryByText("Limit")).toBeNull();
    expect(screen.queryByText("Applies to")).toBeNull();
    expect(screen.queryByText("Except")).toBeNull();
    // Null is never rendered as a limit of zero.
    const item = screen.getByText(requirement.requirement_text).closest("li");
    expect(item?.textContent).not.toMatch(/\b0\b/);
  });

  it("omits each null field on its own and never shows a bare operator", async () => {
    await openRequirements([{ ...limitRow, condition: null, exceptions: [],
                              raw_value: null, value: null }]);
    // Only the type remains, and a type alone does not earn a box.
    expect(screen.queryByRole("region", { name: /how the app reads the quoted clause/i })).toBeNull();
    expect(screen.queryByText("≥")).toBeNull();
  });

  it("falls back to the normalised value when the raw one was not kept", async () => {
    await openRequirements([{ ...limitRow, raw_value: null, raw_unit: null,
                              operator: "<=", value: 600, unit: "psi" }]);
    const reading = screen.getByRole("region", { name: /how the app reads the quoted clause/i });
    expect(reading.textContent).toContain("≤ 600 psi");
  });

  it("quotes the value as the document wrote it, not the normalised one", async () => {
    await openRequirements([{ ...limitRow, raw_value: "1/2", raw_unit: "in",
                              value: 12.7, unit: "mm" }]);
    const reading = screen.getByRole("region", { name: /how the app reads the quoted clause/i });
    expect(reading.textContent).toContain("≥ 1/2 in");
    expect(reading.textContent).not.toContain("12.7");
  });

  it("calls a table value's condition a ROW LABEL, never 'applies to'", async () => {
    await openRequirements([{
      ...requirement, id: "r_table", requirement_text: "Arsenic - Max (mg/kg): 20",
      requirement_type: "table_value", field: "Max", operator: null,
      raw_value: "20", raw_unit: "mg/kg", value: 20, unit: "mg/kg",
      condition: "Arsenic", table_row: 3,
    }]);
    const reading = screen.getByRole("region", { name: /how the app reads the quoted clause/i });
    const pairs = [...reading.querySelectorAll("dt")].map((dt) =>
      [dt.textContent, dt.nextElementSibling?.textContent]);
    expect(pairs).toContainEqual(["Table row", "Arsenic"]);
    expect(pairs).toContainEqual(["Table column", "Max"]);
    expect(pairs).toContainEqual(["Cell value", "20 mg/kg"]);
    expect(screen.queryByText("Applies to")).toBeNull();
    expect(screen.queryByText("Limit")).toBeNull();
  });

  it("drops a malformed exception entry instead of rendering an empty line", async () => {
    await openRequirements([{ ...limitRow,
      exceptions: [{ applies_to: "" }, { applies_to: "flare tips" }] }]);
    const reading = screen.getByRole("region", { name: /how the app reads the quoted clause/i });
    const items = [...reading.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toEqual(["flare tips"]);
  });
});
