import { useState } from "react";
import { technicalQueriesApi } from "../api/client";
import { Button, TextField } from "../components/kit/Kit";

/** An open point on an approved reply holds its e-mail until a person says it is settled (25 Dec 2026). The approval stays as it is. */
export function TechnicalQueryEmailHold({ queryId, held, onChanged }: { queryId: string; held: boolean; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const press = async (words: string | null) => {
    setBusy(true);
    setProblem(null);
    const r = await technicalQueriesApi.holdEmail(queryId, words);
    setBusy(false);
    if (r.ok) { setOpen(false); setWhy(""); onChanged(); } else setProblem(r.error.message);
  };
  return (
    <div className="mt-3 max-w-md" data-testid="email-hold">
      {held ? <Button data-testid="email-hold-settled" disabled={busy} onClick={() => void press(null)}>It is settled: prepare this e-mail</Button>
        : !open ? <Button data-testid="email-hold-open" onClick={() => setOpen(true)}>Hold this e-mail</Button>
        : <>
          <TextField id="email-hold-why" label="What must be settled first?" hint="The approval stays. The e-mail is not prepared until a person says this point is settled." maxLength={500} value={why} onChange={(e) => setWhy(e.target.value)} />
          <div className="mt-2 flex flex-wrap gap-2">
            <Button data-testid="email-hold-save" disabled={busy || !why.trim()} onClick={() => void press(why.trim())}>Hold it</Button>
            <Button disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </>}
      {problem && <p role="alert" className="mt-1 text-danger-500">{problem}</p>}
    </div>
  );
}
