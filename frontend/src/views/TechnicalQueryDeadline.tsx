/**
 * The response deadline of a query (owner, 23 Dec 2026): read from the contractor's form by the server; a person confirms a date that is
 * not plain, or corrects one that is wrong. Built only from the shared kit. The server decides who may save it.
 */
import { useState } from "react";

import { technicalQueriesApi, type TechnicalQuery } from "../api/client";
import { formatDay } from "../format/when";
import { Button, LinkButton, Row, Small, Stack, TextField } from "../components/kit/Kit";
import { asksDeadline, daysWords, deadlineWords, inboxOf } from "./technicalQueryInbox";

const FROM: Record<string, string> = { confirmed: "set by a person", form: "read from the form", uncertain: "not confirmed" };

/** The date box with Save. `onSaved` gets the query as the server now has it. */
export function DeadlineEditor({ query, onSaved, onClose }: { query: TechnicalQuery; onSaved: (saved: TechnicalQuery) => void; onClose: () => void }) {
  const line = inboxOf(query);
  const [day, setDay] = useState(line.deadline ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = (value: string | null) => {
    setSaving(true);
    setError(null);
    void technicalQueriesApi.setDeadline(query.id, value).then((result) => {
      setSaving(false);
      if (!result.ok) { setError(result.error.message); return; }
      onSaved(result.data);
      onClose();
    });
  };
  return (
    <Stack gap={2} label="Response deadline">
      {line.deadline_state !== "none" && line.deadline_note ? <Small>{line.deadline_note} Check it on the contractor&rsquo;s form.</Small> : null}
      <Row>
        <TextField id={`deadline-${query.id}`} label="Response deadline" type="date" value={day} onChange={(e) => setDay(e.target.value)}
          hint={formatDay(day) || undefined /* the box writes the day and month the browser's own way round: said again in words */} />
      </Row>
      <Row>
        <Button size="sm" variant="primary" disabled={saving || !day} onClick={() => save(day)}>{line.deadline_state === "uncertain" ? "Confirm this date" : "Save this date"}</Button>
        {line.deadline_state === "confirmed" ? <Button size="sm" disabled={saving} onClick={() => save(null)}>Use the form&rsquo;s own date</Button> : null}
        <Button size="sm" disabled={saving} onClick={onClose}>Cancel</Button>
      </Row>
      {error ? <p role="alert" className="kit-late">{error}</p> : null}
    </Stack>
  );
}

/** One line on the opened query: the deadline, where it comes from, the days left, and the way to correct it. */
export function DeadlineLine({ query, onSaved }: { query: TechnicalQuery; onSaved: (saved: TechnicalQuery) => void }) {
  const [open, setOpen] = useState(false);
  if (!query.inbox) return null;
  const line = query.inbox;
  const days = daysWords(line.days_left);
  return (
    <div data-testid="query-deadline" className="mt-1 text-sm text-slateish-300">
      Response deadline: {line.deadline ? `${formatDay(line.deadline)} (${FROM[line.deadline_state] ?? line.deadline_state})` : deadlineWords(line)}
      {days ? <> · <span className={days.tone ? `kit-${days.tone}` : undefined}>{days.words}</span></> : null}
      {!open && line.status !== "Closed" ? <> · <LinkButton onClick={() => setOpen(true)}>{asksDeadline(line) ? "Please confirm" : line.deadline ? "Change" : "Set a date"}</LinkButton></> : null}
      {open ? <DeadlineEditor query={query} onSaved={onSaved} onClose={() => setOpen(false)} /> : null}
    </div>
  );
}
