/** The project's name in steel letters (owner, 28 Dec 2026): real text, read once, and still there where nothing can be drawn. Invented name. */
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { ProjectName, widthOf } from "./ProjectName";
import { toOutline } from "./steelLetters";

it("is plain text once, as it was typed, and stays readable where the browser cannot draw", () => {
  render(<h2><ProjectName name="Zorvo Field" /></h2>);
  expect(screen.getByRole("heading", { name: "Zorvo Field" })).toBeInTheDocument();
  const part = document.querySelector<HTMLElement>(".project-name")!;
  expect(part.textContent).toBe("Zorvo Field");
  expect(part.dataset.drawn).toBeUndefined(); // the white letters are hidden only under a finished drawing
  expect(part.querySelector("canvas")).toHaveAttribute("aria-hidden", "true");
});

it("knows how far each point of a letter is from its outline", () => {
  const w = 23, h = 17, inside = new Uint8Array(w * h);
  for (let y = 2; y < 14; y++) for (let x = 3; x < 20; x++) inside[y * w + x] = (x - 9) ** 2 + (y - 8) ** 2 < 5 || (x + y) % 11 === 0 ? 0 : 1;
  const got = toOutline(inside, w, h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    let near = Infinity;
    for (let b = 0; b < h; b++) for (let a = 0; a < w; a++) if (!inside[b * w + a]) near = Math.min(near, Math.hypot(a - x, b - y));
    expect(got[y * w + x]).toBeCloseTo(near, 3);
  }
});

it("counts wide letters as wide, so a name with many of them still fits its room", () => {
  expect(widthOf("Momentum")).toBeGreaterThan(widthOf("Reliable"));
  expect(widthOf("zorvo")).toBe(widthOf("ZORVO"));
});
