/**
 * Container tests: what the screen does with each kind of result.
 *
 * The routes do not exist yet, so the case that matters most is the one the
 * app is in today - every read 404s - and the screen must say the route is
 * missing rather than render three empty tables.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AdminClient, AdminResult } from "../types/admin";
import { AdminScreen } from "./AdminScreen";

function ok<T>(data: T): AdminResult<T> {
  return { ok: true, data };
}
// AdminResult<never> so an override slots into any of the seven methods:
// the failure arms carry no data, so `never` is assignable everywhere.
function fail(code: string, message = "no"): AdminResult<never> {
  return { ok: false, disconnected: false, error: { code, message } };
}
function offline(): AdminResult<never> {
  return { ok: false, disconnected: true, error: { code: "internal", message: "Cannot reach the app's server." } };
}

function client(over: Partial<AdminClient> = {}): AdminClient {
  return {
    users: vi.fn(async () =>
      ok({
        users: [
          {
            user_id: "usr_a1b2c3d4",
            email: "ali@example.com",
            disciplines: [],
            is_admin: false,
            active: true,
            created_at: "2026-09-05T18:12:04Z",
            last_login_at: null,
            warning: "no_discipline" as const,
          },
        ],
      }),
    ),
    disciplines: vi.fn(async () =>
      ok({ disciplines: [{ name: "IT", user_count: 1, document_count: 0, warning: "no_documents" as const }] }),
    ),
    grants: vi.fn(async () =>
      ok({
        documents: [
          {
            document_id: "doc_1",
            filename: "spec.pdf",
            disciplines: ["IT"],
            warning: null,
          },
        ],
      }),
    ),
    createUser: vi.fn(async () =>
      ok({
        user_id: "usr_new",
        email: "new@example.com",
        setup_token: "one-time-value",
        setup_token_expires_at: "2026-09-06T21:40:00Z",
        shown_once: true,
      }),
    ),
    deactivateUser: vi.fn(async () => ok({ user_id: "usr_a1b2c3d4", active: false })),
    grant: vi.fn(async () => ok({ document_id: "doc_1", discipline: "IT", granted: true })),
    revoke: vi.fn(async () => ok({ document_id: "doc_1", discipline: "IT", granted: false })),
    ...over,
  } as AdminClient;
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("unbuilt routes", () => {
  it("reports a 404 as a missing route, never as an empty list", async () => {
    render(
      <AdminScreen
        client={client({
          users: vi.fn(async () => fail("not_found")),
          disciplines: vi.fn(async () => fail("not_found")),
          grants: vi.fn(async () => fail("not_found")),
        })}
      />,
    );
    await waitFor(() => expect(screen.getAllByText(/not built yet/i).length).toBe(3));
    expect(screen.queryByText("No users")).not.toBeInTheDocument();
    expect(screen.queryByText("No documents")).not.toBeInTheDocument();
  });

  it("keeps a live section live when another route is missing", async () => {
    render(<AdminScreen client={client({ grants: vi.fn(async () => fail("not_found")) })} />);
    await waitFor(() => expect(screen.getByRole("cell", { name: "ali@example.com" })).toBeInTheDocument());
    expect(screen.getAllByText(/not built yet/i)).toHaveLength(1);
  });
});

describe("offline is not a failed request", () => {
  it("#620: shows the Company standards waiting for confirmation when the client serves them", async () => {
    render(<AdminScreen client={client({
      heldCompanyStandards: vi.fn(async () => ok({
        standards: [{ id: "std-1", filename: "sample-company-standard.pdf", uploaded_at: null }],
        total: 1, limit: null, offset: 0, confirm_from: "2026-10-18T00:00:00",
      })),
    })} />);
    expect(await screen.findByRole("heading", { name: "Company standards waiting for confirmation" })).toBeInTheDocument();
    expect(await screen.findByTestId("admin-held-std-1")).toHaveTextContent("sample-company-standard.pdf");
  });

  it("renders the disconnected state, not an error card", async () => {
    render(<AdminScreen client={client({ users: vi.fn(async () => offline()) })} />);
    await waitFor(() =>
      expect(screen.getByText("The app is not answering at the moment")).toBeInTheDocument(),
    );
  });
});

describe("creating a user", () => {
  it("sends the form and shows the token once, and never re-reads it", async () => {
    const c = client();
    render(<AdminScreen client={c} />);
    await waitFor(() => expect(screen.getByRole("cell", { name: "ali@example.com" })).toBeInTheDocument());

    await userEvent.type(screen.getByLabelText("Email"), "new@example.com");
    await userEvent.selectOptions(screen.getByLabelText("Discipline"), "IT");
    await userEvent.click(screen.getByRole("button", { name: "Create user" }));

    await waitFor(() => expect(screen.getByText("one-time-value")).toBeInTheDocument());
    expect(c.createUser).toHaveBeenCalledWith({
      email: "new@example.com",
      disciplines: ["IT"],
      is_admin: false,
    });
    // The list was re-read after the create; the token came only from the
    // create response and no list read can return it again.
    expect(c.users).toHaveBeenCalledTimes(2);
    expect(screen.getAllByText("one-time-value")).toHaveLength(1);

    await userEvent.click(screen.getByRole("button", { name: /hide it/i }));
    expect(screen.queryByText("one-time-value")).not.toBeInTheDocument();
  });

  it("names the conflict when the email is in use", async () => {
    render(
      <AdminScreen
        client={client({ createUser: vi.fn(async () => fail("email_in_use", "ignored")) })}
      />,
    );
    await waitFor(() => expect(screen.getByRole("cell", { name: "ali@example.com" })).toBeInTheDocument());
    await userEvent.type(screen.getByLabelText("Email"), "dup@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Create user" }));
    await waitFor(() =>
      expect(screen.getByText(/already has an account/i)).toBeInTheDocument(),
    );
  });
});

describe("grants", () => {
  it("revokes only after confirmation and then re-reads", async () => {
    const c = client();
    render(<AdminScreen client={c} />);
    await waitFor(() => expect(screen.getByText("spec.pdf")).toBeInTheDocument());

    await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
    expect(c.revoke).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() =>
      expect(c.revoke).toHaveBeenCalledWith({ document_id: "doc_1", discipline: "IT" }),
    );
    await waitFor(() => expect(c.grants).toHaveBeenCalledTimes(2));
  });
});

describe("the network layer", () => {
  it("never logs a setup token", async () => {
    const spy = vi.spyOn(console, "log").mockImplementation(() => {});
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    render(<AdminScreen client={client()} />);
    await waitFor(() => expect(screen.getByRole("cell", { name: "ali@example.com" })).toBeInTheDocument());
    await userEvent.type(screen.getByLabelText("Email"), "new@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Create user" }));
    await waitFor(() => expect(screen.getByText("one-time-value")).toBeInTheDocument());
    const logged = [...spy.mock.calls, ...errorSpy.mock.calls].flat().join(" ");
    expect(logged).not.toContain("one-time-value");
  });
});

describe("closing papers that a merged file still shows", () => {
  it("names the file, and closes the file itself on a second press", async () => {
    const said = { documents: 1, changed: 1, open: false, discipline: "IT", user_id: null };
    const changeAccess = vi.fn()
      .mockResolvedValueOnce(ok({ ...said, still_shown_in: [{ document_id: "doc_whole", filename: "whole.pdf", papers: 1 }] }))
      .mockResolvedValue(ok({ ...said, still_shown_in: [] }));
    const users = vi.fn(async () => ok({ users: [{ user_id: "usr_1", email: "eng@example.com", disciplines: [], is_admin: false, active: true, created_at: "2026-09-05T18:12:04Z", last_login_at: null, warning: "no_discipline" as const }] }));
    const grants = vi.fn(async () => ok({ documents: [{ document_id: "doc_1", filename: "spec.pdf", disciplines: ["IT"], people: ["usr_1"], kind: "Letter", warning: null }] }));
    render(<AdminScreen client={client({ changeAccess, users, grants })} />);
    await userEvent.selectOptions(await screen.findByLabelText("Kind of paper"), "Letter");
    expect(screen.getByText("No discipline - sees only the papers opened by name")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Open or close these papers for"), "team:IT");
    await userEvent.click(screen.getByRole("button", { name: "Close 1 paper" }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(await screen.findByTestId("admin-still-shown")).toHaveTextContent('1 in "whole.pdf"');
    await userEvent.click(screen.getByRole("button", { name: "Close that file too" }));
    expect(screen.getByText("Close it to the IT team, with all papers inside?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(changeAccess).toHaveBeenLastCalledWith({ document_ids: ["doc_whole"], discipline: "IT", open: false }));
    await waitFor(() => expect(screen.queryByTestId("admin-still-shown")).toBeNull());
  });
});

describe("the system owner's own parts", () => {
  const people = (owner: boolean) => ({
    users: vi.fn(async () => ok({
      you_are_system_owner: owner,
      users: [
        { user_id: "usr_1", email: "boss@example.com", disciplines: ["IT"], is_admin: true, is_system_owner: true, active: true, created_at: "2026-09-05T18:12:04Z", last_login_at: null, warning: null },
        { user_id: "usr_2", email: "eng@example.com", disciplines: ["IT"], is_admin: false, active: true, created_at: "2026-09-05T18:12:04Z", last_login_at: null, warning: null },
      ],
    })),
  });

  it("an administrator sees no database, no choice of rights, and cannot touch an administrator's account", async () => {
    render(<AdminScreen client={client(people(false))} />);
    const boss = (await screen.findByRole("cell", { name: "boss@example.com" })).closest("tr")!;
    expect(screen.queryByText("Also an administrator")).toBeNull();
    expect(screen.queryByText("Database (technical)")).toBeNull();
    expect(screen.queryByRole("button", { name: "Change rights" })).toBeNull();
    expect(boss.textContent).toContain("System owner");
    expect(boss.textContent).not.toContain("Deactivate");
    expect(screen.getAllByRole("button", { name: "Reset password" })).toHaveLength(1);
  });

  it("the owner makes an administrator", async () => {
    const setRights = vi.fn(async () => ok({ user_id: "usr_2", is_admin: true, is_system_owner: false }));
    render(<AdminScreen client={client({ ...people(true), setRights })} />);
    await screen.findByRole("cell", { name: "eng@example.com" });
    expect(screen.getByText("Also an administrator")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Change rights" })[1]);
    await userEvent.click(screen.getByRole("radio", { name: /^Administrator/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(setRights).toHaveBeenCalledWith("usr_2", { is_admin: true, is_system_owner: false }));
  });
});
