/** A visual block at the full thread width, with a button that opens the same block in a full-viewport workspace. */
import { useState, type ReactNode } from "react";
import { Button } from "../kit/Kit";
import { FullscreenDialog } from "./FullscreenDialog";

export function WideBlock({ label, render }: { label: string; render: () => ReactNode }) {
  const [full, setFull] = useState(false);
  return (
    <div className="chat-wide relative" data-testid="wide-block">
      <div className="absolute end-2 top-2 z-10">
        <Button size="sm" onClick={() => setFull(true)} aria-label={`Open the ${label} full screen`}>Full screen</Button>
      </div>
      {render()}
      {full && <FullscreenDialog title={label} onClose={() => setFull(false)}>{render()}</FullscreenDialog>}
    </div>
  );
}
