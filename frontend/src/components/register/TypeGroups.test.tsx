import { readFileSync } from "node:fs";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { TypeGroups, typeGroups } from "./TypeGroups";

const b = (id: string, count: number, hidden_by_team = 0) => ({ id, label: id.toUpperCase(), count, hidden_by_team });

it("a group's figure is the sum of its own buttons, and no paper is lost between the groups", () => {
  const buttons = [b("all", 20), b("contract", 3), b("datasheet", 5), b("standard", 7), b("company", 2), b("other", 1), b("brand_new_type", 2)];
  const got = typeGroups(buttons);
  expect(got.map((g) => [g.name, g.count])).toEqual([["Contract and contractor", 3], ["Design", 5], ["Standards and company rules", 9], ["Still being sorted", 3]]);
  expect(got.reduce((sum, g) => sum + g.count, 0)).toBe(20);
});

it("a type with no paper is not offered, one hidden by the team filter still says so, and a press chooses the type", () => {
  const onChoose = vi.fn();
  render(<TypeGroups buttons={[b("all", 8), b("contract", 3), b("datasheet", 5), b("drawing", 0, 2), b("pid", 0)]} chosen="all" onChoose={onChoose} />);
  expect(screen.queryByTestId("register-button-pid")).toBeNull();
  const design = screen.getByRole("group", { name: "Design" });
  expect(within(design).getByTestId("register-button-drawing")).toHaveTextContent("2 more hidden by your team filter");
  expect(design).toHaveTextContent(/^Design 5/);
  fireEvent.click(within(design).getByTestId("register-button-datasheet"));
  expect(onChoose).toHaveBeenCalledWith("datasheet");
});

it("every type the server knows has a group of its own choosing: only a design paper of no known type and 'other' wait to be sorted", () => {
  const source = readFileSync("../backend/app/document_register.py", "utf8");
  const block = /^BUTTONS[^=]*= \(\n([\s\S]*?)^\)/m.exec(source)![1];
  const ids = [...block.matchAll(/\("([a-z]+)",/g)].map((m) => m[1]);
  expect(ids.length).toBeGreaterThan(10);
  expect(typeGroups(ids.map((id) => b(id, 1))).at(-1)!.buttons.map((x) => x.id)).toEqual(["design", "other"]);
});
