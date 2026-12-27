/**
 * The R21 side-by-side view in a panel, opened from any page reference (owner, 2 Dec 2026): a review's comment, point or point to
 * confirm, a "How this review was made" proof, the page-by-page list, a chat source. Loaded only when a reference is opened
 * (`sides.useSideBySide`), so it is not part of the first load.
 */
import { createPortal } from "react-dom";

import { Drawer } from "../Drawer";
import { SideBySideEvidence } from "./SideBySideEvidence";
import { toRefs } from "./sideRefs";
import type { SideAsk } from "./sides";

export function SideBySideViewer({ ask, onClose }: { ask: SideAsk; onClose: () => void }) {
  const refs = toRefs(ask);
  // drawn on the page itself, never inside the panel it was opened from (a blurred panel would hold a fixed panel inside it)
  return createPortal(
    <Drawer title="Side by side" subtitle="The page cited, with its words boxed, beside the rule book's clause" size="wide" onClose={onClose}>
      {/* a new reference is a new view: nothing of the last one's pages is kept */}
      {/* it stands outside `main`: its own width is the room its two columns are chosen by (`lg:`, index.css) */}
      <div className="app-page">
        <SideBySideEvidence key={JSON.stringify(refs)} refs={refs} />
      </div>
    </Drawer>,
    document.body,
  );
}
