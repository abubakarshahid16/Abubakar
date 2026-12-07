/**
 * A visual block at the full thread width, with a button that opens the block in a full-viewport workspace. While it is open the
 * block is drawn ONLY in the dialog (never mounted twice); the thread keeps a blank of the same height so nothing jumps.
 */
import { useRef, useState, type ReactNode } from "react";
import { Button } from "../kit/Kit";
import { FullscreenDialog } from "./FullscreenDialog";

export function WideBlock({ label, render }: { label: string; render: () => ReactNode }) {
  const [full, setFull] = useState(false);
  const [held, setHeld] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  return (
    <div className="chat-wide relative" data-testid="wide-block" ref={box} style={full && held ? { minHeight: held } : undefined}>
      <div className="absolute end-2 top-2 z-10">
        <Button size="sm" onClick={() => { setHeld(box.current?.getBoundingClientRect().height ?? 0); setFull(true); }} aria-label={`Open the ${label} full screen`}>Full screen</Button>
      </div>
      {!full && render()}
      {full && <FullscreenDialog title={label} onClose={() => setFull(false)}>{render()}</FullscreenDialog>}
    </div>
  );
}
