import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const search = vi.fn();
vi.mock("../api/client", () => ({
  api: { search: (...args: unknown[]) => search(...args) },
  structuredSearch: async () => ({ ok: true, data: { results: [] } }),
}));

import { CommandPalette } from "./CommandPalette";

const connection = { state: "online", health: { ok: true, embed_model_present: true, answer_model_configured: true, ingestion: { alive: true, stalled: false, busy: false } }, at: 1 } as const;
const auth = { required: true, user: { id: "u", email: "a", display_name: "A", roles: [] } };

beforeEach(() => {
  search.mockReset();
  search.mockResolvedValue({ ok: true, data: { hits: [], labelled_passages: [] } });
});

function openAndType(text: string) {
  render(<CommandPalette onNavigate={vi.fn()} auth={auth} connection={connection} />);
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
}

/** Invented values only. */
const hit = (n: number) => ({ chunk_id: `c${n}`, document_id: `doc-${n}`, filename: `Invented-${n}.pdf` });
const labelled = (doc: number, label: string) => ({
  chunk_id: `l${doc}-${label}`, document_id: `doc-${doc}`, filename: `Invented-${doc}.pdf`, page_start: 1, page_end: 1,
  label, text: "1 Scope ........ 3",
});

describe("CommandPalette", () => {
  it("opens with Ctrl+K and keeps administration commands admin-only", () => {
    const onNavigate = vi.fn();
    render(<CommandPalette onNavigate={onNavigate} auth={auth} connection={connection} />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(screen.getByRole("dialog", { name: "Command palette" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /open administration/i })).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "guided" } });
    fireEvent.click(screen.getByRole("button", { name: /open guided review/i }));
    expect(onNavigate).toHaveBeenCalledWith("review");
  });

  it("8 main-text hits never push out the passages found on a contents page or an index (live finding W31)", async () => {
    search.mockResolvedValue({ ok: true, data: {
      hits: [1, 2, 3, 4, 5, 6, 7, 8].map(hit),
      labelled_passages: [labelled(21, "contents page"), labelled(22, "index page"), labelled(23, "short fragment"),
        labelled(24, "contents page")],
    } });
    openAndType("table of contents");
    expect(await screen.findByRole("button", { name: "Invented-21.pdf (contents page)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invented-22.pdf (index page)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invented-23.pdf (short fragment)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Invented-24/ })).toBeNull();                         // at most 3
    expect(screen.getByRole("button", { name: "Invented-6.pdf" })).toBeInTheDocument();               // 6 main-text ones
    expect(screen.queryByRole("button", { name: "Invented-7.pdf" })).toBeNull();
  });

  it("a document already listed from its main text gets the label on its own line, not a second line", async () => {
    search.mockResolvedValue({ ok: true, data: {
      hits: [hit(1), hit(2)],
      labelled_passages: [labelled(1, "contents page"), labelled(1, "index page"), labelled(1, "contents page"),
        labelled(9, "page header or footer")],
    } });
    openAndType("gasket");
    expect(await screen.findByRole("button", { name: "Invented-1.pdf (also: contents page, index page)" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Invented-1\.pdf/ })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Invented-2.pdf" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invented-9.pdf (page header or footer)" })).toBeInTheDocument();
  });

  it("a found passage with no label is shown by the document's plain name, never dropped (the #2157 review)", async () => {
    search.mockResolvedValue({ ok: true, data: {
      hits: [hit(1)],
      labelled_passages: [{ ...labelled(31, "contents page"), label: null }, { ...labelled(1, "index page"), label: null }],
    } });
    openAndType("gasket");
    expect(await screen.findByRole("button", { name: "Invented-31.pdf" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invented-1.pdf" })).toBeInTheDocument();   // nothing added, no "(also: )"
  });
});
