import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { TechnicalQueryEmailHold } from "./TechnicalQueryEmailHold";

const { holdEmail } = vi.hoisted(() => ({ holdEmail: vi.fn() }));
vi.mock("../api/client", () => ({ technicalQueriesApi: { holdEmail } }));

it("holds the e-mail only with a reason, and lets a person say it is settled", async () => {
  holdEmail.mockResolvedValue({ ok: true, data: {} });
  const onChanged = vi.fn();
  const { rerender } = render(<TechnicalQueryEmailHold queryId="q1" held={false} onChanged={onChanged} />);
  fireEvent.click(screen.getByTestId("email-hold-open"));
  expect(screen.getByTestId("email-hold-save")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("What must be settled first?"), { target: { value: " An invented pressure. " } });
  fireEvent.click(screen.getByTestId("email-hold-save"));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(holdEmail).toHaveBeenLastCalledWith("q1", "An invented pressure.");
  rerender(<TechnicalQueryEmailHold queryId="q1" held onChanged={onChanged} />);
  fireEvent.click(screen.getByTestId("email-hold-settled"));
  await waitFor(() => expect(holdEmail).toHaveBeenLastCalledWith("q1", null));
});
