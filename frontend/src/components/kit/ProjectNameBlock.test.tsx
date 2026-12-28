import { render } from "@testing-library/react";
import { expect, it } from "vitest";

import { ProjectNameBlock, twoLines } from "./ProjectNameBlock";

it("puts a name on two lines that are near in width, and a single word on one", () => {
  expect(twoLines("Zorvo Field")).toEqual(["Zorvo", "Field"]);
  expect(twoLines("Zorvo Offshore Field Expansion Package 3")).toEqual(["Zorvo Offshore Field", "Expansion Package 3"]);
  expect(twoLines(" Zorvo ")).toEqual(["Zorvo"]);
});

it("reads as one name with its spaces, and the shorter line has the larger letters, within a limit", () => {
  const { container } = render(<p><ProjectNameBlock name="Zorvo Projects" /></p>);
  expect(container.querySelector("p")).toHaveTextContent("Zorvo Projects");
  const [one, two] = [...container.querySelectorAll<HTMLElement>(".project-name-line")].map((l) => Number(l.style.getPropertyValue("--ems")));
  expect(one!).toBeLessThan(two!);
  expect(two! / one!).toBeLessThanOrEqual(1.4501);
});

it("does not blow up a very short name", () => {
  const { container } = render(<p><ProjectNameBlock name="A B" /></p>);
  for (const l of container.querySelectorAll<HTMLElement>(".project-name-line")) expect(Number(l.style.getPropertyValue("--ems"))).toBeGreaterThan(3);
});
