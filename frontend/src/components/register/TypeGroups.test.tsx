import { readFileSync } from "node:fs";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { TypeGroups, typeGroups } from "./TypeGroups";

const b = (id: string, count: number, hidden_by_team = 0) => ({ id, label: id.toUpperCase(), count, hidden_by_team });

it("no paper is lost between the groups, and a type nobody knows yet stands with the unclear ones", () => {
  const buttons = [b("all", 20), b("contract", 3), b("datasheet", 5), b("standard", 7), b("company", 2), b("other", 1), b("brand_new_type", 2)];
  const got = typeGroups(buttons);
  expect(got.map((g) => [g.name, g.buttons.map((x) => x.id)])).toEqual([["Contract and contractor", ["contract"]], ["Data and quantities", ["datasheet"]], ["Standards and company rules", ["standard", "company"]], ["Type unclear", ["other", "brand_new_type"]]]);
});

it("a type with no paper is not offered, one hidden by the team filter still says so, and a press chooses the type", () => {
  const onChoose = vi.fn();
  render(<TypeGroups buttons={[b("all", 8), b("contract", 3), b("datasheet", 5), b("drawing", 0, 2), b("pid", 0)]} chosen="all" onChoose={onChoose} />);
  expect(screen.queryByTestId("register-button-pid")).toBeNull();
  const design = screen.getByRole("group", { name: "Data and quantities" });
  expect(within(screen.getByRole("group", { name: "Drawings" })).getByTestId("register-button-drawing")).toHaveTextContent("2 more hidden by your team filter");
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

it("many types: the largest stand on the line, what is unclear and the chosen one are never put away, and one press shows the rest", () => {
  const ids = ["contract", "submittal", "correspondence", "specification", "datasheet", "drawing", "pid", "calculation", "study", "list"];
  render(<TypeGroups buttons={[b("all", 99), ...ids.map((id, i) => b(id, 50 - i)), b("other", 1)]} chosen="list" onChoose={vi.fn()} />);
  const shown = () => screen.getAllByTestId(/^register-button-/).length;
  expect(shown()).toBe(1 + 6 + 2);
  expect(screen.getByTestId("register-button-other")).toBeInTheDocument();
  expect(screen.getByTestId("register-button-list")).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByRole("button", { name: "3 more types" }));
  expect(shown()).toBe(12);
  expect(screen.getByRole("button", { name: "Fewer types" })).toHaveAttribute("aria-expanded", "true");
});
