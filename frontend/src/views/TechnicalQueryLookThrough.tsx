import { useEffect, useState } from "react";

import { technicalQueriesApi } from "../api/client";
import { LinkButton } from "../components/kit/Kit";
import { askAgain } from "../hooks/askAgain";

/**
 * While the Claude app looks through the documents before writing a query's reply (`technical_query_agent`, 2 Dec 2026): how far it
 * got (questions asked, sources found, seconds), read from the server two seconds after its last answer, and a way to stop it. The stop link is
 * shown ONLY while a look-through is running; a stop that finds nothing running says so.
 */
export function LookThrough({ queryId, idle }: { queryId: string; idle?: string | null }) {
  const [now, setNow] = useState<{ running: boolean; requests: number; sources: number; seconds: number } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const stop = askAgain(() => technicalQueriesApi.investigation(queryId).then((r) => { if (live && r.ok) setNow(r.data); }), 2000, true);
    return () => { live = false; stop(); };
  }, [queryId]);
  const stop = () => void technicalQueriesApi.stopInvestigation(queryId).then((r) => {
    setNote(r.ok && r.data.stopped ? "Stopping. If no new reply can be written, the page stays as it is and you can ask again." : "Nothing was running to stop.");
  });
  if (note) return <p data-testid="look-through" role="status" className="mt-1 text-xs text-slateish-300">{note}</p>;
  if (!now?.running && idle) return <p role="status" data-testid="ready-line" className="mt-1 text-xs text-slateish-300">{idle}</p>;
  // before and after the look-through, until the new reply lands (owner's live CFC, 16 Dec 2026: two silent minutes)
  if (!now?.running) return <p data-testid="claude-writing" role="status" className="mt-1 text-xs text-slateish-300">Claude is writing the reply&hellip; It replaces the reply shown when it is ready.</p>;
  return (
    <p data-testid="look-through" role="status" className="mt-1 text-xs text-slateish-300">
      The Claude app is looking through the documents: {now.requests} step{now.requests === 1 ? "" : "s"}, {now.sources}{" "}
      place{now.sources === 1 ? "" : "s"} looked at, {Math.round(now.seconds)} s.{" "}
      <LinkButton tone="action" onClick={stop}>Stop</LinkButton>
    </p>
  );
}
