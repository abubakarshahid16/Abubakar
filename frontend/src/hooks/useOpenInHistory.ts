/** The open row of a list, with the browser's Back closing it (`openEntry.ts`); a reload keeps it open. */
import { useCallback, useEffect, useRef, useState } from "react";
import { cameTo, markOf, writeOpen } from "./openEntry";

export function useOpenInHistory(list: string): [string | null, (id: string | null, arrived?: boolean) => void] {
  const [open, setOpen] = useState<string | null>(() => markOf(list)?.open ?? null);
  const at = useRef(markOf(list));
  useEffect(() => {
    const back = () => {
      const came = cameTo(list, at.current);
      if (came) { at.current = came.mark; setOpen(came.mark.open); }
    };
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, [list]);
  const choose = useCallback((id: string | null, arrived = false) => {
    setOpen(id);
    if (id !== null || markOf(list)) at.current = writeOpen(list, id, { arrived });
  }, [list]);
  return [open, choose];
}
