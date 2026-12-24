import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { TechnicalQueryRemark } from "./TechnicalQueryRemark";

it("sends the engineer's remark once, and nothing for an empty one", () => {
  const onWrite = vi.fn();
  render(<TechnicalQueryRemark busy={false} onWrite={onWrite} />);
  fireEvent.click(screen.getByTestId("remark-open"));
  expect(screen.getByTestId("remark-write")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("What should be different?"), { target: { value: " Name the invented clause. " } });
  fireEvent.click(screen.getByTestId("remark-write"));
  expect(onWrite).toHaveBeenCalledExactlyOnceWith("Name the invented clause.");
  expect(screen.queryByTestId("remark")).toBeNull();
});
