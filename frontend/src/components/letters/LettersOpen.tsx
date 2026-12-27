/** How many letters need a reply, beside "Letters" in the menu. The same count as the letters' own page and the Dashboard (`letters.overview`),
 *  asked again once a minute and whenever that page reads its list. Nothing is shown where nothing waits or the count is not known. */
import { useEffect, useState } from "react";
import { lettersApi, onLettersOpen } from "../../api/letters";
import { usePoll } from "../../hooks/usePoll";

export function LettersOpen() {
  const [open, setOpen] = useState<number | null>(null);
  useEffect(() => onLettersOpen(setOpen), []);
  usePoll(lettersApi.list, false);
  if (!open) return null;
  return (
    <span data-testid="menu-letters-open" className="ms-2 shrink-0 rounded-[var(--radius-full)] bg-signal-500 px-2 py-0.5 text-xs font-semibold tabular-nums text-ink-950">
      <span aria-hidden>{open} to answer</span><span className="sr-only">, {open} need{open === 1 ? "s" : ""} a reply</span>
    </span>
  );
}
