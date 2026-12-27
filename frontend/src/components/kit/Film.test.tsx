/** The film over a still picture: it comes in when it runs, one press stops it for good, and it leaves the picture alone where it cannot or may not run. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { Film } from "./Film";

const play = vi.fn(() => Promise.resolve());
const pause = vi.fn();
let seen: (inSight: boolean) => void;
beforeEach(() => {
  localStorage.clear(); play.mockClear(); pause.mockClear();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(play);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(pause);
  vi.stubGlobal("IntersectionObserver", class { constructor(tell: (e: unknown[]) => void) { seen = (isIntersecting) => act(() => tell([{ isIntersecting }])); } observe() {} disconnect() {} });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });
const film = (box: HTMLElement) => box.querySelector("video");

it("runs only while it is in sight, and one press stops it here and on the next page", () => {
  const { container, unmount } = render(<Film src="/film" className="x" />);
  expect(play).not.toHaveBeenCalled();
  expect(screen.queryByRole("button")).toBeNull(); // nothing to stop yet
  seen(true); expect(play).toHaveBeenCalledTimes(1);
  seen(false); expect(pause).toHaveBeenCalledTimes(1);
  seen(true); fireEvent.playing(film(container)!);
  expect(film(container)).toHaveAttribute("data-seen");
  play.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Stop the film" }));
  seen(true); expect(play).not.toHaveBeenCalled();
  unmount();
  render(<Film src="/film" className="x" />);
  seen(true); expect(play).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Play the film" }));
  seen(true); expect(play).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("button", { name: "Stop the film" })).toBeInTheDocument(); // the press did not take it away
});

it("is not there without a film, or for a reader who asks for less movement", () => {
  const { container, unmount } = render(<Film src="/film" className="x" />);
  fireEvent.error(film(container)!);
  expect(container).toBeEmptyDOMElement();
  unmount();
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("reduced-motion") }));
  expect(film(render(<Film src="/film" className="x" />).container)).toBeNull();
});
