/**
 * v2.1 L1: the "select bar" is back. A searchable, grouped list of every document the reader may open (owner correction C.10, 6 Dec
 * 2026: `PaperPicker`, no cap) and a "Start review" button that ALWAYS starts a fresh review (never opens an old one). Before it starts
 * it asks when the latest review is signed, carries the engineer's final code, or the readiness check says nothing changed since
 * (`ReviewAgainButton`'s one confirm). The start watches the run (`reviewAgain` -> `watchRun`), so the "ready" notice appears wherever
 * the reader goes (L6).
 */
import { useState } from "react";

import type { PickerItem } from "../../../../api/paperPicker";
import type { ReviewRunSummary } from "../../../../types/api";
import { ReviewAgainButton } from "../ReviewAgainButton";
import { NO_ROLE_LINE } from "./landingRows";
import { PaperPicker } from "./PaperPicker";

export function StartReviewBar({ runs, onStarted }: {
  runs: ReviewRunSummary[];
  onStarted: (runId: string) => void;
}) {
  const [chosen, setChosen] = useState<PickerItem | null>(null);
  // no Start button while there is nothing to choose (an empty library, or a list that could not be loaded)
  const [papers, setPapers] = useState<number | null>(null);

  return (
    <div className="space-y-2" data-testid="start-review-bar">
      <p className="block text-sm font-medium text-slateish-200">Choose a document</p>
      <PaperPicker chosen={chosen?.id ?? ""} onChoose={setChosen} onLoaded={setPapers} />
      {papers !== null && papers > 0 && <div>
        <ReviewAgainButton
          documentId={chosen?.id ?? ""}
          filename={chosen?.name ?? null}
          runs={runs}
          label="Start review"
          primary
          disabled={!chosen}
          onStarted={onStarted}
        />
      </div>}
      {chosen && !chosen.role && <p data-testid="start-no-role" className="text-xs text-slateish-300">{NO_ROLE_LINE}</p>}
      <p className="text-xs text-slateish-400">Start review always starts a fresh review. Earlier reviews stay as they are.</p>
    </div>
  );
}
