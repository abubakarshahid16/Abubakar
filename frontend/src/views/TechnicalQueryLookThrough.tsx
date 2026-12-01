import { useEffect, useState } from "react";

import { technicalQueriesApi } from "../api/client";
import { LinkButton } from "../components/kit/Kit";

/**
 * While the Claude app looks through the documents before writing a query's reply (`technical_query_agent`, 2 Dec 2026): how far it
 * got (questions asked, sources found, seconds), read from the server every two seconds, and a way to stop it. The stop link is
 * shown ONLY while a look-through is running; a stop that finds nothing running says so.
 */
export function LookThrough({ queryId }: { queryId: string }) {
  const [now, setNow] = useState<{ running: boolean; requests: number; sources: number; seconds: number } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const read = () => void technicalQueriesApi.investigation(queryId).then((r) => { if (live && r.ok) setNow(r.data); });
    read();
    const timer = window.setInterval(read, 2000);
    return () => { live = false; window.clearInterval(timer); };
  }, [queryId]);
  const stop = () => void technicalQueriesApi.stopInvestigation(queryId).then((r) => {
    setNote(r.ok && r.data.stopped ? "Stopping: the reply is written from what was found so far." : "Nothing was running to stop.");
  });
  if (note) return <p data-testid="look-through" role="status" className="mt-1 text-xs text-slateish-300">{note}</p>;
  if (!now?.running) return null;
  return (
    <p data-testid="look-through" role="status" className="mt-1 text-xs text-slateish-300">
      The Claude app is looking through the documents: {now.requests} question{now.requests === 1 ? "" : "s"} asked, {now.sources}{" "}
      source{now.sources === 1 ? "" : "s"} found, {Math.round(now.seconds)} s.{" "}
      <LinkButton tone="action" onClick={stop}>Stop the look-through and write the reply from what was found so far</LinkButton>
    </p>
  );
}
