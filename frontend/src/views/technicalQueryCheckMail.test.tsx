/** Finished replies by e-mail to COMPANY's own engineer. Invented address and words only. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CheckMail } from "../api/technicalQueries";
import { TechnicalQueryCheckMail } from "./TechnicalQueryCheckMail";
import { CheckMailSection } from "./admin/CheckMailSection";

const req = vi.hoisted(() => vi.fn());
vi.mock("../api/core", async (importOriginal) => ({ ...(await importOriginal<object>()), request: (...a: unknown[]) => req(...a) }));

const OFF = { address: null, on: false, own_engineer: false, per_day: 5, problem: null, mailbox_id: "mb", needs_permission: true, can_grant: true, sent_today: 0, last_at: null, gave_up: 0, left_out: 0 };

describe("Send finished replies to your engineer", () => {
  beforeEach(() => { req.mockReset(); });

  it("switches on only with an address and the tick, and says what stops it", async () => {
    req.mockImplementation(async (_p: string, init?: RequestInit) => ({ ok: true, data: init ? { ...OFF, ...JSON.parse(String(init.body)), problem: "Google has not yet given the app permission." } : OFF }));
    render(<CheckMailSection />);
    const on = await screen.findByRole("button", { name: "Switch on" });
    await userEvent.type(screen.getByLabelText("Your engineer's address"), "eng@invented.example");
    expect(on).toBeDisabled();
    await userEvent.click(screen.getByTestId("check-mail-own"));
    await userEvent.click(on);
    expect(JSON.parse(req.mock.calls[1][1].body)).toEqual({ address: "eng@invented.example", own_engineer: true, on: true, per_day: 5 });
    expect(await screen.findByText("Nothing goes out now")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch off" }));
    expect(JSON.parse(req.mock.calls[2][1].body).on).toBe(false);
    expect(screen.getByTestId("check-mail-now")).toHaveTextContent("switched off");
  });

  it("a changed address needs its tick again", async () => {
    req.mockResolvedValue({ ok: true, data: { ...OFF, address: "eng@invented.example", own_engineer: true, on: true } });
    render(<CheckMailSection />);
    await userEvent.type(await screen.findByLabelText("Your engineer's address"), "x");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("says how many replies are not mailed", async () => {
    for (const [n, said] of [[1, "1 reply is not mailed"], [2, "2 replies are not mailed"]] as const) {
      req.mockResolvedValue({ ok: true, data: { ...OFF, left_out: n, gave_up: n } });
      const { unmount } = render(<CheckMailSection />);
      expect(await screen.findByText(new RegExp(said))).toBeInTheDocument();
      unmount();
    }
  });

  it("shows nothing to a person who may not see it", async () => {
    req.mockResolvedValue({ ok: false, disconnected: false, error: { code: "x", message: "an administrator is required" } });
    const { container } = render(<CheckMailSection />);
    await Promise.resolve();
    expect(container).toBeEmptyDOMElement();
  });
});

describe("The check on the query's page", () => {
  const mail = (over: Partial<CheckMail>): CheckMail => ({ at: "2026-12-25T06:00:00Z", state: "sent", kind: "ready", version: 2, answers: [], ...over });

  it("shows the answer and that it changes nothing by itself, the earlier versions folded", () => {
    render(<TechnicalQueryCheckMail version={2} mails={[mail({ answers: [{ words: "Use plan 54.", at: "2026-12-25T07:00:00Z" }] }), mail({ version: 1 })]} />);
    expect(screen.getAllByTestId("check-mail")[0]).toHaveTextContent("this version");
    expect(screen.getByTestId("check-mail-answer")).toHaveTextContent("Use plan 54.");
    expect(screen.getByText(/changes nothing by itself/)).toBeInTheDocument();
    expect(screen.getByText("Earlier versions (1)")).toBeInTheDocument();
  });

  it("an unknown outcome is said as it is, and no mail shows nothing", () => {
    const { container, rerender } = render(<TechnicalQueryCheckMail version={2} mails={[]} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<TechnicalQueryCheckMail version={3} mails={[mail({ state: "uncertain", kind: "decide" })]} />);
    expect(screen.getByTestId("check-mail")).toHaveTextContent("It is not known whether");
  });
});
