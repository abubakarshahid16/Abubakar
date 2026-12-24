/** The open query beside its page: what the contractor asks, where it stands, what is missing. From its own record, no AI. */
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../../api/client";
import { shortRef } from "./pages";
import type { AssistantQuery } from "../../types/api";

/** The page beside the panel can change the query (an approval, a new reply), so its record is read again this often while it is shown. */
const AGAIN_MS = 30_000;

/** [the open query as its record stands, read it again now]. */
export function useOpenQuery(id: string | null): [AssistantQuery | null, () => Promise<AssistantQuery | null>] {
  const [query, setQuery] = useState<AssistantQuery | null>(null);
  const wanted = useRef(id);
  wanted.current = id;
  const read = useCallback(async () => {
    if (!id) return null;
    const r = await api.assistantQuery(id);
    if (!r.ok || wanted.current !== id) return null;
    setQuery(r.data);
    return r.data;
  }, [id]);
  useEffect(() => {
    setQuery(null);
    if (!id) return;
    void read();
    const timer = window.setInterval(() => { if (!document.hidden) void read(); }, AGAIN_MS);
    return () => window.clearInterval(timer);
  }, [id, read]);
  return [query, read];
}

export function AssistantQueryCard({ query }: { query: AssistantQuery }) {
  return (
    <section className="assistant-query" aria-label={`About ${shortRef(query.ref)}`}>
      <p className="assistant-query__title">{query.title || query.ref}</p>
      <p className="assistant-query__state">
        {query.status}
        {query.deadline && <> · <span data-late={query.late || undefined}>{query.deadline}</span></>}
      </p>
      <h3>What is missing</h3>
      {query.missing.length > 0 ? <ul>{query.missing.map((m) => <li key={m}>{m}</li>)}</ul> : <p>Nothing that the record shows.</p>}
      <h3>Next step</h3>
      <p>{query.next}</p>
      {query.asks && <><h3>What the contractor asks</h3><p>{query.asks}{query.asks_cut && <small> The whole question is on the page.</small>}</p></>}
      {query.reply && <><h3>What our reply says</h3><p>{query.reply}{query.reply_cut && <small> The whole reply is on the page.</small>}</p></>}
    </section>
  );
}
