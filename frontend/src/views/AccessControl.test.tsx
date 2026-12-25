import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { AdminGrantDocument, AdminUser } from "../types/admin";
import { kindsOf, ManyPapers, RightsEditor, TeamsEditor } from "./AccessControl";

const person = (over: Partial<AdminUser>): AdminUser => ({ user_id: "usr_1", email: "eng@example.com", disciplines: ["Mechanical"], is_admin: false, active: true, created_at: "2026-09-05T18:12:04Z", last_login_at: null, warning: null, ...over });
const paper = (id: string, over: Partial<AdminGrantDocument> = {}): AdminGrantDocument => ({ document_id: id, filename: `${id}.pdf`, disciplines: [], people: [], kind: "Contract", warning: null, ...over });
const matches = [paper("a", { disciplines: ["Mechanical"] }), paper("b"), paper("c", { people: ["usr_1"], kind: "Letter" })];

function show(over: Partial<Parameters<typeof ManyPapers>[0]> = {}) {
  const onChange = vi.fn();
  render(<ManyPapers matches={matches} chosen teams={["Mechanical", "IT"]} users={[person({}), person({ user_id: "usr_2", email: "boss@example.com", is_admin: true }), person({ user_id: "usr_3", email: "gone@example.com", active: false })]} busy={false} done={null} onChange={onChange} {...over} />);
  return onChange;
}

describe("many papers at once", () => {
  it("closes only the papers that are open to the team, after a question that names their number", async () => {
    const onChange = show();
    await userEvent.selectOptions(screen.getByLabelText("Open or close these papers for"), "team:Mechanical");
    await userEvent.click(screen.getByRole("button", { name: "Close 1 paper" }));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText("Close 1 paper to the Mechanical team?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onChange).toHaveBeenCalledWith({ document_ids: ["a"], discipline: "Mechanical", open: false });
  });

  it("opens papers for one person", async () => {
    const onChange = show();
    await userEvent.selectOptions(screen.getByLabelText("Open or close these papers for"), "person:usr_1");
    // "a" is open to this person through the team already, and the page says so
    expect(screen.getByTestId("admin-stays-open")).toHaveTextContent("1 of these papers is open to eng@example.com through the Mechanical team.");
    await userEvent.click(screen.getByRole("button", { name: "Open 1 paper" }));
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(onChange).toHaveBeenCalledWith({ document_ids: ["b"], user_id: "usr_1", open: true });
  });

  it("says nothing about teams for a team, or for a person whose team opens none of the papers", async () => {
    show({ matches: [paper("b")] });
    await userEvent.selectOptions(screen.getByLabelText("Open or close these papers for"), "person:usr_1");
    expect(screen.queryByTestId("admin-stays-open")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Open or close these papers for"), "team:Mechanical");
    expect(screen.queryByTestId("admin-stays-open")).toBeNull();
  });

  it("says which merged file still shows closed papers, and closes it too", async () => {
    const close = vi.fn();
    show({ still: { document_ids: ["whole"], words: 'Still inside: 59 in "whole.pdf".', name: "the IT team", close } });
    expect(screen.getByTestId("admin-still-shown")).toHaveTextContent('59 in "whole.pdf"');
    await userEvent.click(screen.getByRole("button", { name: "Close that file too" }));
    expect(close).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(close).toHaveBeenCalledOnce();
  });

  it("does not offer an administrator or a closed account", () => {
    show();
    const list = within(screen.getByLabelText("Open or close these papers for"));
    expect(list.getByText("eng@example.com")).toBeInTheDocument();
    expect(list.queryByText("boss@example.com")).toBeNull();
    expect(list.queryByText("gone@example.com")).toBeNull();
  });

  it("offers nothing on the whole library: a kind or a search comes first", async () => {
    show({ chosen: false });
    await userEvent.selectOptions(screen.getByLabelText("Open or close these papers for"), "team:IT");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Choose a type of paper or search first");
  });

  it("counts the kinds, most papers first", () => {
    expect(kindsOf(matches)).toEqual([{ kind: "Contract", count: 2 }, { kind: "Letter", count: 1 }]);
  });
});

describe("the teams of one person", () => {
  it("saves the whole list", async () => {
    const onSave = vi.fn();
    render(<TeamsEditor user={person({})} teams={["Mechanical", "IT"]} busy={false} onSave={onSave} />);
    await userEvent.click(screen.getByRole("button", { name: "Change team" }));
    await userEvent.click(screen.getByLabelText("Mechanical"));
    await userEvent.click(screen.getByLabelText("IT"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith(["IT"]);
  });
});

describe("the rights of one person", () => {
  it("shows what each level may do, and saves only a change", async () => {
    const onSave = vi.fn();
    render(<RightsEditor user={person({})} busy={false} onSave={onSave} />);
    await userEvent.click(screen.getByRole("button", { name: "Change rights" }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.click(screen.getByRole("radio", { name: /^Administrator/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith({ is_admin: true, is_system_owner: false });
  });
});
