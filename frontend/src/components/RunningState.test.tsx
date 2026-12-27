import { act, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { loadRunning, Running } from "../api/running";
import type { Result } from "../api/core";
import { RunningLine, RunningSection } from "./RunningState";

const well: Running = { problems: [], started_again: [], backup: "The last backup was made and checked.", backup_at: null };
const answers = (data: Running) => vi.fn(async (): Promise<Result<Running>> => ({ ok: true, data, response: new Response() }));
const fails = () => vi.fn(async (): Promise<Result<Running>> => ({ ok: false, disconnected: false, error: { code: "internal", message: "No answer." } }));

it("the menu says how many things need a look, and nothing while all is well", async () => {
  const load = answers({ ...well, problems: ["Reading the mailbox: stopped.", "Reviews: stopped."] });
  const { unmount } = render(<RunningLine on load={load} />);
  expect(await screen.findByText("2 things in the app need a look")).toBeInTheDocument();
  unmount();
  const quiet = answers(well);
  const { container } = render(<RunningLine on load={quiet} />);
  await vi.waitFor(() => expect(quiet).toHaveBeenCalled());
  expect(container.querySelector('[aria-live="polite"]')).toBeEmptyDOMElement(); // it stands ready, so the words are read out when they come
});

it("a known problem stays in the menu when the next question fails", async () => {
  const load = vi.fn<typeof loadRunning>().mockImplementationOnce(answers({ ...well, problems: ["Reviews: stopped."] })).mockImplementation(fails());
  render(<RunningLine on load={load} />);
  expect(await screen.findByText("1 thing in the app needs a look")).toBeInTheDocument();
  await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(load).toHaveBeenCalledTimes(2);
  expect(screen.getByText("1 thing in the app needs a look")).toBeInTheDocument();
});

it("someone who is not an administrator is never asked for", () => {
  const load = answers(well);
  render(<RunningLine on={false} load={load} />);
  expect(load).not.toHaveBeenCalled();
});

it("Administration names each problem and what was started again", async () => {
  render(<RunningSection load={answers({ ...well, problems: ["The mailbox was last read 45 minutes ago."], started_again: [{ what: "Reading the mailbox", times: 2, last: "2026-12-27T10:00:00+00:00" }] })} />);
  expect(await screen.findByText("The mailbox was last read 45 minutes ago.")).toBeInTheDocument();
  expect(screen.getByText(/started again by itself, 2 times/)).toBeInTheDocument();
});

it("a state that could not be read never says that all is well", async () => {
  render(<RunningSection load={fails()} />);
  expect(await screen.findByText("No answer.")).toBeInTheDocument();
  expect(screen.queryByText(/^Yes\./)).toBeNull();
});
