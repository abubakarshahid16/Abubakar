/** Where a contractor's letter stands in the office: the seven steps, "reply needed", the next date, a note and the history. Some steps move by
 * themselves; what happens outside the app a person marks here. */
import { useState } from "react";
import { lettersApi, type Letter, type LetterStageChange } from "../../api/letters";
import { formatDay, formatSaudi } from "../../format/when";
import { Button, Fold, Row, SelectField, Small, Stack, TextField } from "../kit/Kit";
import { RecordPart } from "../kit/KitInsight";

export const STEP_NAMES = ["Received", "In evaluation, document control", "In evaluation, project team", "Preparing the reply", "Under signature", "Signed reply received", "Reply issued"];
/** The button of the next step, for the steps a person marks. */
const NEXT: Record<number, string> = { 1: "Mark: with document control", 2: "Mark: sent to the project team", 4: "Mark: sent for signature", 5: "Mark: signed reply received", 6: "Mark: reply issued" };

export function LetterStagePart({ letter: x, busy, onSay, onSigned }: { letter: Letter; busy: boolean; onSay: (change: LetterStageChange) => Promise<boolean>; /** Link the loaded signed reply, by its letter number. */ onSigned: (reply: string) => Promise<boolean> }) {
  const [day, setDay] = useState(x.next_date ?? "");
  const [note, setNote] = useState(x.note ?? "");
  const [lines, setLines] = useState<Array<{ what: string; at: string; by: string | null }> | null>(null);
  const [loading, setLoading] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const load = async (file: File) => {
    setLoading(true);
    const r = await lettersApi.load(file);
    const held = r.ok && r.data.state !== "refused" ? r.data.letter : null;
    if (held && await onSigned(held)) setSaid(`Loaded and linked as the reply: ${held}`);
    else if (held) setSaid(`Not linked as the reply. The file says it is letter ${held}: see why above.`);
    else setSaid(`Not loaded: ${r.ok ? r.data.words : r.error.message}`);
    setLoading(false);
  };
  const read = () => void lettersApi.history(x.letter).then((r) => { if (r.ok) setLines(r.data.lines); });
  const say = (change: LetterStageChange) => void onSay(change).then((ok) => { if (ok && lines) read(); });
  const next = x.step ? NEXT[x.step] : null;
  return (
    <RecordPart title="Where it stands">
      <Stack gap={3}>
        <span>{x.aside === "cancelled" ? "Cancelled" : x.aside === "duplicate" ? "Duplicate" : <>{x.step ? `Step ${x.step} of 7: ${x.step_name}` : "No step: finished or nothing asked"}{x.on_hold ? ", on hold" : ""}</>}{x.next_date ? `. Next by ${formatDay(x.next_date)}` : ""}</span>
        <Row>
          <Button size="sm" variant={x.reply_needed === true ? "primary" : undefined} disabled={busy || (x.reply_needed === true && (x.step ?? 0) >= 4)} onClick={() => say({ reply_needed: true })}>Reply needed</Button>
          <Button size="sm" variant={x.reply_needed === false ? "primary" : undefined} disabled={busy || x.reply_needed === false} onClick={() => say({ reply_needed: false })}>No reply needed</Button>
          {next && !x.aside ? <Button size="sm" disabled={busy} onClick={() => say({ step: x.step! + 1 })}>{next}</Button> : null}
        </Row>
        {(x.step === 4 || x.step === 5) && !x.aside ? <div className="kit-field">
          <label className="kit-label" htmlFor="letter-signed">Load the signed reply</label>
          <input id="letter-signed" type="file" accept=".pdf,.docx" disabled={busy || loading} onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void load(file); }} />
          <span className="kit-hint">Its file name must hold the reply&rsquo;s letter number. The app links it and sends nothing.</span>
        </div> : null}
        {said ? <Small>{said}</Small> : null}
        <Fold title="Change the step, date or note">
          <Stack gap={3}>
            <SelectField id="letter-step" label="Step" value={String(x.step ?? "")} disabled={busy} onChange={(e) => say({ step: e.target.value ? Number(e.target.value) : null })}>
              <option value="">As the app sees it</option>
              {STEP_NAMES.map((n, i) => <option key={n} value={i + 1}>{i + 1}. {n}</option>)}
            </SelectField>
            <SelectField id="letter-aside" label="Set aside" value={x.aside ?? ""} disabled={busy} onChange={(e) => say({ aside: e.target.value || null })}>
              <option value="">No</option><option value="hold">On hold</option><option value="cancelled">Cancelled</option><option value="duplicate">Duplicate</option>
            </SelectField>
            <TextField id="letter-next" label="Next date" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
            <TextField id="letter-note" label="Note" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
            <Row><Button size="sm" disabled={busy || (day === (x.next_date ?? "") && note.trim() === (x.note ?? ""))} onClick={() => say({ next_date: day || null, note: note.trim() || null })}>Save date and note</Button></Row>
          </Stack>
        </Fold>
        {lines === null ? <Row><Button size="sm" onClick={read}>Show the history</Button></Row> : <Stack gap={2}>
          {lines.length === 0 ? <Small>Nothing has been marked yet.</Small> : lines.map((l, i) => <Small key={`${l.at}-${i}`}>{formatSaudi(l.at)}: {l.what}{l.by ? ` (${l.by})` : ""}</Small>)}
        </Stack>}
      </Stack>
    </RecordPart>
  );
}
