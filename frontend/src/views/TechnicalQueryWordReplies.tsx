/**
 * CORRECTED WORD REPLIES (owner, 23 Dec 2026: "Import the corrected Word responses into their corresponding live application records").
 * A person picks one or many Word files. The server matches each file to its query by the number printed in it and stores it as the newest
 * reply; every file gets its own line here saying what became of it. Nothing is approved or sent.
 */
import { useRef, useState } from "react";
import { technicalQueriesApi, type WordReplyResult } from "../api/technicalQueries";
import { Button, Fold, LinkButton } from "../components/kit/Kit";

export function TechnicalQueryWordReplies({ onLoaded, onOpen }: { onLoaded: (queryIds: string[]) => void; onOpen: (id: string) => void }) {
  const [results, setResults] = useState<WordReplyResult[]>([]);
  const [left, setLeft] = useState(0);
  const picker = useRef<HTMLInputElement | null>(null);
  const load = async (files: File[]) => {
    setResults([]);
    setLeft(files.length);
    const changed: string[] = [];
    for (const file of files) { // one after another: each file is read, checked and stored before the next
      const r = await technicalQueriesApi.loadWordReply(file);
      const said: WordReplyResult = r.ok ? r.data : { filename: file.name, query_id: null, reference: null, state: "refused", words: r.error.message };
      if (said.state === "loaded" && said.query_id) changed.push(said.query_id);
      setResults((old) => [...old, said]);
      setLeft((n) => n - 1);
    }
    if (picker.current) picker.current.value = "";
    if (changed.length) onLoaded(changed);
  };
  const refused = results.filter((r) => r.state === "refused").length;
  return (
    <Fold title="Load corrected Word replies" testId="word-replies">
      <p className="text-base">Pick one or more corrected Word forms. Each file goes to the query whose number is printed in it and becomes its newest reply. Older replies are kept. Nothing is approved or sent.</p>
      <label className="mt-2 block text-base">Word files (.docx)
        <input ref={picker} type="file" accept=".docx" multiple disabled={left > 0} data-testid="word-replies-files" className="mt-1 block w-full text-base"
          onChange={(e) => { const files = Array.from(e.target.files ?? []); if (files.length) void load(files); }} />
      </label>
      {(left > 0 || results.length > 0) && <p role="status" className="mt-2 text-base font-semibold" data-testid="word-replies-status">
        {left > 0 ? `Loading: ${left} left.` : `${results.length - refused} of ${results.length} file${results.length === 1 ? "" : "s"} in place${refused ? `, ${refused} refused` : ""}.`}</p>}
      {results.length > 0 && <ul className="mt-2 space-y-2 text-base" data-testid="word-replies-results">
        {results.map((r, i) => <li key={i} className={r.state === "refused" ? "text-danger-500" : ""}>
          <strong className="[overflow-wrap:anywhere]">{r.reference ?? r.filename}</strong>: {r.words} {r.query_id && r.state !== "refused" && <LinkButton onClick={() => onOpen(r.query_id!)}>Open</LinkButton>}</li>)}
      </ul>}
      {left === 0 && results.length > 0 && <div className="mt-2"><Button size="sm" onClick={() => setResults([])}>Clear this list</Button></div>}
    </Fold>
  );
}
