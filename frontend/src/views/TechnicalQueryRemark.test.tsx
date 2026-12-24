import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { TechnicalQueryRemark } from "./TechnicalQueryRemark";

function Page({ onWrite }: { onWrite: (remark: string) => void }) {
  const [remark, setRemark] = useState("");
  return <TechnicalQueryRemark busy={false} remark={remark} onRemark={setRemark} onWrite={onWrite} />;
}

it("sends the engineer's remark once, and nothing for an empty one", () => {
  const onWrite = vi.fn();
  render(<Page onWrite={onWrite} />);
  fireEvent.click(screen.getByTestId("remark-open"));
  expect(screen.getByTestId("remark-write")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("What should be different?"), { target: { value: " Name the invented clause. " } });
  fireEvent.click(screen.getByTestId("remark-write"));
  expect(onWrite).toHaveBeenCalledExactlyOnceWith("Name the invented clause.");
  expect(screen.queryByTestId("remark")).toBeNull();
  fireEvent.click(screen.getByTestId("remark-open")); // the words are still there after a press the app refused
  expect(screen.getByLabelText("What should be different?")).toHaveValue(" Name the invented clause. ");
});
