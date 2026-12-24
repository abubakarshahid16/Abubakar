/** The questions and the letters on one page (owner, 25 Dec 2026): the questions' own page stays as it is. */
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

const drawn = vi.hoisted(() => vi.fn());
vi.mock("./TechnicalQueriesView", () => ({ TechnicalQueriesView: (props: unknown) => { drawn(props); return <p>The questions</p>; } }));
vi.mock("../components/letters/LettersList", () => ({ LettersList: () => <p>The letters</p> }));
import { QuestionsAndLetters } from "./QuestionsAndLetters";

const page = (more: { search?: string; queryId?: string } = {}) => {
  const onSearch = vi.fn(), onShow = vi.fn();
  render(<QuestionsAndLetters search="" isAdmin onShow={onShow} onSearch={onSearch} {...more} />);
  return { onSearch, onShow };
};

it("opens on the questions, whatever filter the address names, and the letters are one press away", () => {
  const { onSearch, onShow } = page({ search: "?kind=CFC&show=waiting" });
  expect(screen.getByText("The questions")).toBeTruthy();
  expect(drawn).toHaveBeenLastCalledWith({ queryId: undefined, isAdmin: true, onShow });
  fireEvent.click(screen.getByRole("button", { name: "Letters" }));
  expect(onSearch).toHaveBeenCalledWith("?kind=LETTER");
});

it("shows the letters at their own address, and goes back", async () => {
  const { onSearch } = page({ search: "?kind=LETTER" });
  expect(await screen.findByText("The letters")).toBeTruthy();
  expect(screen.queryByText("The questions")).toBeNull();
  expect(screen.getByRole("button", { name: "Letters" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "TQs and CFCs" }));
  expect(onSearch).toHaveBeenCalledWith("");
});

it("an opened question has the page to itself", () => {
  page({ queryId: "q1", search: "?kind=LETTER" });
  expect(screen.getByText("The questions")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Letters" })).toBeNull();
});
