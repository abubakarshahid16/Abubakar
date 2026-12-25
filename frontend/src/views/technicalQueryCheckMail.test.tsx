import { answerParts, onlyATest } from "./technicalQueryAnswerWords";
/** Finished replies by e-mail to COMPANY's own engineer. Invented address and words only. */
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CheckMail } from "../api/technicalQueries";
import { TechnicalQueryCheckMail } from "./TechnicalQueryCheckMail";
import { ENGINEER_ANSWERED, WhatNow, mailOf, openLines, withAnswer } from "./TechnicalQueryAtAGlance";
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

  const PAGE = { queryId: "q1", send: null, waiting: true, busy: false, onSend: vi.fn(), onAllow: vi.fn() };
  const OFF = { can: false, why: "Google has not yet allowed the app to send.", go: "google" as const, mailbox_id: "mb" };

  it("sends with one press when it can; else says the one reason with a button straight to it, and never both", () => {
    const onSend = vi.fn(), onAllow = vi.fn();
    const { rerender } = render(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[]} send={{ can: true, why: null, go: null, mailbox_id: null }} onSend={onSend} />);
    fireEvent.click(screen.getByTestId("check-send"));
    expect(onSend).toHaveBeenCalledTimes(1);
    rerender(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[]} send={OFF} onAllow={onAllow} />);
    expect(screen.queryByTestId("check-send")).toBeNull();
    expect(screen.getByTestId("check-why")).toHaveTextContent("Google has not yet allowed");
    fireEvent.click(screen.getByTestId("check-allow"));
    expect(onAllow).toHaveBeenCalledWith("mb");
    rerender(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[]} send={{ ...OFF, mailbox_id: null }} />);
    expect(screen.queryByTestId("check-allow")).toBeNull();
    expect(screen.getByTestId("check-setting")).toHaveAttribute("href", "/admin#check-mail");
    rerender(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[mail({})]} send={{ can: true, why: null, go: null, mailbox_id: null }} />);
    expect(screen.queryByTestId("check-send")).toBeNull(); // this version went out
    rerender(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[]} send={{ can: true, why: null, go: null, mailbox_id: null }} waiting={false} />);
    expect(screen.queryByTestId("check-send")).toBeNull();
    // an approved reply: the check that went before the approval does not hide the e-mail to look at, and the one that went does
    rerender(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[mail({})]} send={{ can: true, why: null, go: null, mailbox_id: null }} waiting={false} approved />);
    expect(screen.getByTestId("check-preview")).toBeEnabled();
    rerender(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[mail({ passed_on: true }), mail({})]} send={{ can: true, why: null, go: null, mailbox_id: null }} waiting={false} approved />);
    expect(screen.queryByTestId("check-preview")).toBeNull();
    expect(screen.getAllByTestId("check-mail")[0]).toHaveTextContent("The approved reply went to the engineer's address");
  });

  it("what to do now names one step: send, wait, read the answer, or go on by oneself; an approved reply leads to the e-mail", () => {
    const NOW = { open: { hold: null, ask: 1, decide: 0, held: 0, revisions: 0, points: 2 }, approved: false, canClose: false, mail: null, version: 2, emailHeld: null, send: { can: true, why: null, go: null, mailbox_id: null }, busy: false,
      onSend: vi.fn(), onAllow: vi.fn(), onApprove: vi.fn(), onAnswered: vi.fn() };
    const step = () => screen.getByTestId("now-step").textContent;
    const { rerender } = render(<WhatNow {...NOW} />);
    expect(step()).toMatch(/^Send the reply to your engineer for a check/);
    expect(screen.getByTestId("now-open")).toHaveTextContent("Look at these first: 1 point"); // the app's own two smaller checks stand below, not in the figure
    expect(screen.queryByTestId("now-unread")).toBeNull();
    expect(screen.queryByTestId("now-claim-ways")).toBeNull();
    rerender(<WhatNow {...NOW} claimWays={["CONTRACTOR shall submit its claim within 30 days."]} />);
    expect(screen.getByTestId("now-claim-ways")).toHaveTextContent("may take it as a way to a claim.CONTRACTOR shall submit");
    rerender(<WhatNow {...NOW} unread={["invented.xlsx"]} />);
    expect(screen.getByTestId("now-unread")).toHaveTextContent("has not read one attached file: invented.xlsx");
    expect(screen.queryByRole("button", { name: "Approve the reply" })).toBeNull(); // points are open: it leads to them
    rerender(<WhatNow {...NOW} send={OFF} />);
    expect(step()).toContain("cannot go yet. Google has not yet allowed");
    rerender(<WhatNow {...NOW} mail={mail({})} />);
    expect(step()).toMatch(/Wait for the answer/);
    rerender(<WhatNow {...NOW} mail={mail({ answers: [{ words: "OK", at: "2026-12-25T07:00:00Z" }] })} />);
    expect(step()).toMatch(/^The engineer answered on/);
    rerender(<WhatNow {...NOW} send={null} open={{ hold: null, ask: 0, decide: 0, held: 0, revisions: 0, points: 0 }} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve the reply" }));
    expect(NOW.onApprove).toHaveBeenCalledTimes(1);
    // what is true comes first: a sending that failed, a changed letter, a reply on record, an old reply, a held e-mail
    rerender(<WhatNow {...NOW} mail={mail({ state: "failed" })} />);
    expect(step()).toMatch(/could not be sent. Try it again/);
    rerender(<WhatNow {...NOW} mail={mail({ state: "sending" })} />);
    expect(step()).toContain("being sent now");
    const said = [{ words: "Change it", at: "2026-12-25T07:00:00Z" }];
    rerender(<WhatNow {...NOW} mail={mail({ version: 1, same_letter: true, answers: said })} />); // a ticked sentence made version 2
    expect(step()).toMatch(/^The engineer answered on/);
    rerender(<WhatNow {...NOW} mail={mail({ version: 1, same_letter: false, answers: said })} />);
    expect(step()).toMatch(/^The reply was changed after the engineer's answer/);
    rerender(<WhatNow {...NOW} replied record={<p>Replied by letter.</p>} />);
    expect(step()).toContain("already on record");
    expect(screen.getByText("Replied by letter.")).toBeInTheDocument();
    expect(screen.queryByTestId("check-send")).toBeNull();
    rerender(<WhatNow {...NOW} mail={mail({ answers: [{ words: "TEST ANSWER\nRegards\nInvented Name\nwww.example.test", at: "2026-12-25T07:00:00Z" }] })} onUseAnswer={vi.fn()} />);
    expect(screen.queryByTestId("now-use-answer")).toBeNull();
    expect(screen.getByText(/only a test/)).toBeInTheDocument();
    const use = vi.fn();
    rerender(<WhatNow {...NOW} mail={mail({ answers: said })} onUseAnswer={use} />);
    fireEvent.click(screen.getByTestId("now-use-answer"));
    expect(use).toHaveBeenCalledWith([ENGINEER_ANSWERED, "Change it"]); // put into the remark, for a person to read and press
    rerender(<WhatNow {...NOW} mail={mail({ state: "failed" })} send={{ can: false, why: "No right.", go: null, mailbox_id: null }} />);
    expect(step()).toMatch(/^The e-mail to the engineer could not be sent. Settle/);
    rerender(<WhatNow {...NOW} mail={mail({ state: "failed" })} send={OFF} />);
    expect(step()).toMatch(/could not be sent. .*Google has not yet allowed/);
    rerender(<WhatNow {...NOW} refused="A source changed." />);
    expect(screen.getByRole("alert")).toHaveTextContent("A source changed.");
    rerender(<WhatNow {...NOW} approved canClose emailHeld={undefined} record={<p>Replied by letter.</p>} />);
    expect(step()).toContain("is being made");
    expect(screen.getByText("Replied by letter.")).toBeInTheDocument();
    const again = vi.fn();
    rerender(<WhatNow {...NOW} onRewrite={again} />);
    fireEvent.click(screen.getByRole("button", { name: "Write the reply again" }));
    expect(again).toHaveBeenCalledTimes(1);
    rerender(<WhatNow {...NOW} approved canClose emailHeld="An open point holds the e-mail." />);
    // an approved reply goes to the engineer's one address by a press; when it went already, the button is gone
    expect(screen.getByTestId("now-pass-on")).toBeEnabled();
    rerender(<WhatNow {...NOW} approved canClose send={{ can: false, why: "It goes once only.", go: null, mailbox_id: null }} />);
    expect(screen.queryByTestId("now-pass-on")).toBeNull();
    // and the box says that it went, that it did not, or that it is not known; the check of the same letter before the approval is not taken for it
    const gone = { can: false, why: "It goes once only.", go: null, mailbox_id: null };
    rerender(<WhatNow {...NOW} approved canClose emailHeld="An open point holds the e-mail." send={gone} mail={mail({ passed_on: true })} />);
    expect(step()).toMatch(/went to the engineer's address on .* do not send it to the contractor as well/);
    rerender(<WhatNow {...NOW} approved canClose send={gone} mail={mail({ passed_on: true, state: "uncertain" })} />);
    expect(step()).toMatch(/^It is not known/);
    rerender(<WhatNow {...NOW} approved canClose send={gone} mail={mail({ passed_on: true, answers: said })} />);
    expect(step()).toMatch(/^The engineer answered on/);
    rerender(<WhatNow {...NOW} approved canClose mail={mail({ passed_on: true, state: "failed" })} />);
    expect(screen.getByTestId("what-now")).toHaveTextContent("could not be sent. Try it again.");
    expect(screen.getByTestId("now-pass-on")).toBeEnabled();
    rerender(<WhatNow {...NOW} mail={null} gone={[mail({ passed_on: true })]} />); // its approval was taken back
    expect(screen.getByTestId("now-recall")).toHaveTextContent("Tell the engineer not to send it.");
    rerender(<WhatNow {...NOW} approved canClose mail={mail({ passed_on: true })} gone={[mail({ passed_on: true })]} />);
    expect(screen.queryByTestId("now-recall")).toBeNull();
    expect(mailOf([mail({})], true)).toBeNull();
    expect(mailOf([mail({ passed_on: true }), mail({ version: 1 })], false)?.version).toBe(1);
    rerender(<WhatNow {...NOW} approved canClose emailHeld="An open point holds the e-mail." />);
    expect(screen.getByTestId("what-now")).toHaveTextContent("An open point holds the e-mail.");
    expect(screen.queryByRole("button", { name: /mark as answered/ })).toBeNull();
    rerender(<WhatNow {...NOW} approved canClose />);
    expect(step()).toContain("Send it to the contractor from your own mail program");
    expect(screen.queryByTestId("check-send")).toBeNull();
  });

  it("shows the answer and that it changes nothing by itself, the earlier versions folded", () => {
    render(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[mail({ answers: [{ words: "Use plan 54.", at: "2026-12-25T07:00:00Z" }] }), mail({ version: 1 })]} />);
    expect(screen.getAllByTestId("check-mail")[0]).toHaveTextContent("this version");
    expect(screen.getByTestId("check-mail-answer")).toHaveTextContent("Use plan 54.");
    expect(screen.getByText(/changes nothing by itself/)).toBeInTheDocument();
    expect(screen.getByText("Earlier versions (1)")).toBeInTheDocument();
  });

  it("an unknown outcome is said as it is, and no mail shows nothing", () => {
    const { container, rerender } = render(<TechnicalQueryCheckMail {...PAGE} version={2} mails={[]} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<TechnicalQueryCheckMail {...PAGE} version={3} mails={[mail({ state: "uncertain", kind: "decide" })]} />);
    expect(screen.getByTestId("check-mail")).toHaveTextContent("It is not known whether");
  });
});

describe("the engineer's answer in the remark", () => {
  it("never wipes what a person typed and is not put in twice", () => {
    expect(withAnswer("", ["Change it"])).toBe("Change it");
    const joined = withAnswer("My own words. Note this.", ["No"]);
    expect(joined).toBe("My own words. Note this.\n\nNo"); // a short answer is not taken for a part of a word
    expect(withAnswer(joined, ["No", "Second\n\nanswer"])).toBe(`${joined}\n\nSecond\n\nanswer`);
    expect(withAnswer(`${joined}\n\nSecond\n\nanswer`, ["No", "Second\n\nanswer"])).toBe(`${joined}\n\nSecond\n\nanswer`);
  });
});

describe("the signature under the engineer's answer", () => {
  const SIGNED = "Point 1: yes.\n\nBest regards,\nInvented Name\nLead Engineer | Invented Company\nhttps://example.test/a?b=1";
  it("stands apart from the words, which stay as they are", () => {
    expect(answerParts(SIGNED).own).toBe("Point 1: yes.");
    expect(answerParts(SIGNED).signature).toContain("Invented Name");
    expect(answerParts(`${SIGNED}\n(1 file attached: open the mailbox to see it.)`).own).toBe("Point 1: yes.\n(1 file attached: open the mailbox to see it.)");
  });
  it("a signature in bold, as Gmail writes it in plain text, is one too", () => {
    const parts = answerParts("TEST ANSWER\n\nKind regards,\n\n*Invented Name* | Tel. +00 11 222 3333\n\nInvented Title\n\n*Invented motto*");
    expect(parts.own).toBe("TEST ANSWER");
    for (const line of ["* case two stays", "*case two stays", "-Winter case governs"]) expect(answerParts(`OK\nRegards\nwww.example.test\n${line}`).signature).toBe("");
  });
  it("the reason beside Approve is no point of its own where the points are listed", () => {
    const none = { hold: "A long reason.", ask: 0, decide: 0, held: 0, revisions: 0, points: 0 };
    expect(openLines(none).map((l) => [l.count, l.words])).toEqual([[1, "A long reason."]]);
    expect(openLines({ ...none, decide: 3 }).map((l) => l.count)).toEqual([3, 0]);
  });
  it.each(["Thanks,\nPoint 1: yes", "Good.\nThanks\nUse 12 mm", "Point 1: yes\nRegards\nInvented Name\nPS clause 5 is wrong", "Yes.\nRegards\n2) no", "Yes to all", "OK\nThanks,\nWinter case governs\nwww.example.test", "OK\n--\nDesign temperature 85 C", "OK\nRegards\nWinter case governs"])("nothing is taken out in doubt: %s", (words) => {
    expect(answerParts(words)).toEqual({ own: words, signature: "" });
  });
  it("only a test offers no new version; a short yes does", () => {
    for (const w of ["TEST ANSWER", "This is a test."]) expect(onlyATest(w)).toBe(true);
    for (const w of ["OK", "Yes", "Agreed", "Test \u0646\u0639\u0645", "OK, but point 2: no", "No", "Test pressure is 12 bar", "Correct the first line"]) expect(onlyATest(w)).toBe(false);
  });
});
