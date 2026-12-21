/**
 * One document's register record: every field with where it was read (or why it could not be), an engineer's correction of any
 * field, and the history of every change (the old value, the new value, who, when). The register reader never writes a field a
 * person corrected. Correcting needs the library editor permission (the server checks it too). Kit parts only (kitPages).
 */
import { useCallback, useEffect, useState } from "react";

import {
  REGISTER_FIELDS,
  correctRegisterField,
  registerRecord,
  type RegisterField,
  type RegisterRecord as Record_,
} from "../../api/register";
import { Button, Notice, Row, SelectField, Small, Stack, Table, Tag, TextField } from "../kit/Kit";
import { COLUMN_WORDS, readFrom } from "./RegisterTable";

function shown(rec: Record_, field: RegisterField): string | null {
  if (field === "type") return rec.row.type ? rec.row.type_words : null;
  return rec.row[field];
}

export function RegisterRecordPanel({ documentId, onChanged }: { documentId: string; onChanged?: () => void }) {
  const [rec, setRec] = useState<Record_ | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [editing, setEditing] = useState<RegisterField | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    const r = await registerRecord(documentId);
    if (r.ok) { setRec(r.data); setProblem(null); } else setProblem(r.error.message);
  }, [documentId]);

  useEffect(() => { void load(); }, [load]);

  if (problem && !rec) return <Notice tone="problem">{problem}</Notice>;
  if (!rec) return <Small>Loading…</Small>;

  const start = (field: RegisterField) => {
    setEditing(field);
    setDraft(field === "type" ? (rec.row.type ?? "") : (rec.row[field] ?? ""));
  };
  const save = async () => {
    if (!editing) return;
    setSaving(true);
    const r = await correctRegisterField(documentId, editing, draft);
    setSaving(false);
    if (!r.ok) { setProblem(r.error.message); return; }
    setEditing(null);
    setProblem(null);
    await load();
    onChanged?.();
  };

  return (
    <Stack gap={4} label="Register record">
      <Small>
        Each value was read from the file name or the first page by the register reader, or set by hand. A value that could not be
        read stays empty: nothing is guessed. A corrected value is never changed by the reader again.
      </Small>
      {problem && <Notice tone="problem">{problem}</Notice>}
      <Table
        caption="Register fields"
        columns={["Field", "Value", "Where it came from", ""]}
        rows={REGISTER_FIELDS.map((f) => {
          const value = shown(rec, f);
          const flag = rec.row.flags[f];
          return {
            key: f,
            cells: [
              COLUMN_WORDS[f],
              editing === f ? (
                f === "type" ? (
                  <SelectField id={`register-edit-${f}`} label="Type" value={draft} onChange={(e) => setDraft(e.target.value)}>
                    <option value="">(none)</option>
                    {rec.types.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                  </SelectField>
                ) : (
                  <TextField id={`register-edit-${f}`} label={COLUMN_WORDS[f]} value={draft}
                    hint={f === "date" ? "Year-month-day, for example 2026-12-02. Leave empty to clear." : "Leave empty to clear."}
                    onChange={(e) => setDraft(e.target.value)} />
                )
              ) : value ? value : flag ? <Tag>{flag.words}</Tag> : "",
              value ? (rec.row.where[f] ? readFrom(rec.row.where[f]) : "") : (flag?.why ?? ""),
              rec.may_edit ? (
                editing === f ? (
                  <Row gap={2}>
                    <Button size="sm" variant="primary" disabled={saving} onClick={() => void save()}>{saving ? "Saving…" : "Save"}</Button>
                    <Button size="sm" variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
                  </Row>
                ) : (
                  <Button size="sm" variant="secondary" onClick={() => start(f)}>Correct</Button>
                )
              ) : "",
            ],
          };
        })}
      />
      {rec.row.state_words && <Small>{rec.row.state_words}.</Small>}
      {rec.history.length === 0 ? (
        <Small>No change has been recorded yet.</Small>
      ) : (
        <Table
          caption="Changes"
          columns={["Field", "Was", "Now", "Who", "When"]}
          rows={rec.history.map((h, i) => ({
            key: String(i),
            cells: [h.field_words, h.old_value ?? "(empty)", h.new_value ?? "(empty)", h.by, h.changed_at.replace("T", " ").slice(0, 16)],
          }))}
        />
      )}
    </Stack>
  );
}
