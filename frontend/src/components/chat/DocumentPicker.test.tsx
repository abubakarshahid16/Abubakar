import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { expect, it, vi } from "vitest";

import { DocumentPicker } from "./DocumentPicker";

vi.mock("../../api/client", () => ({
  api: {
    documents: vi.fn().mockResolvedValue({
      ok: true,
      data: [
        { id: "a", filename: "90000-ABC-DEF-00012.pdf", title: "Fire water pump datasheet", document_number: "90000-ABC-DEF-00012" },
        { id: "b", filename: "hydrotest procedure.pdf", title: null },
      ],
    }),
  },
}));

it("lists each paper by its title, its number under it, and chooses it by its title", async () => {
  const onChange = vi.fn();
  render(<DocumentPicker picked={[]} anchorRef={createRef()} onChange={onChange} onClose={() => {}} />);
  const row = await screen.findByRole("checkbox", { name: /Fire water pump datasheet\s*90000-ABC-DEF-00012/ });
  expect(screen.getByRole("checkbox", { name: "hydrotest procedure.pdf" })).toBeInTheDocument(); // no title read: the file's name, once
  await userEvent.click(row);
  expect(onChange).toHaveBeenCalledWith([{ id: "a", name: "Fire water pump datasheet" }]);
});
