/** The open query beside its page: what the contractor asks, where it stands, what is missing. From its own record, no AI. */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import { shortRef } from "./pages";
import type { AssistantQuery } from "../../types/api";

export function useOpenQuery(id: string | null): AssistantQuery | null {
  const [query, setQuery] = useState<AssistantQuery | null>(null);
  useEffect(() => {
    setQuery(null);
    if (!id) return;
    let gone = false;
    void api.assistantQuery(id).then((r) => { if (!gone && r.ok) setQuery(r.data); });
    return () => { gone = true; };
  }, [id]);
  return query;
}

export function AssistantQueryCard({ query }: { query: AssistantQuery }) {
  return (
    <section className="assistant-query" aria-label={`About ${shortRef(query.ref)}`}>
      <p className="assistant-query__title">{query.title || query.ref}</p>
      <p className="assistant-query__state">
        {query.status}
        {query.deadline && <> · <span data-late={query.late || undefined}>{query.deadline}</span></>}
      </p>
      {query.asks && <><h3>What the contractor asks</h3><p>{query.asks}{query.asks_cut && <small> The whole question is on the page.</small>}</p></>}
      {query.reply && <><h3>What our reply says</h3><p>{query.reply}{query.reply_cut && <small> The whole reply is on the page.</small>}</p></>}
      <h3>What is missing</h3>
      {query.missing.length > 0 ? <ul>{query.missing.map((m) => <li key={m}>{m}</li>)}</ul> : <p>Nothing that the record shows.</p>}
      <h3>Next step</h3>
      <p>{query.next}</p>
    </section>
  );
}
