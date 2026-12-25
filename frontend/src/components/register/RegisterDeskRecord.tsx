/**
 * THE CHOSEN PAPER'S RECORD beside the register's list (owner, 24 Dec 2026): what it is, what can be done with it, its role, every value
 * with where it was read (or why it is empty), and the other files that carry its number. It never says which of those governs. A value
 * is corrected in the full record (`onDetails`). Kit parts only (kitPages).
 */
import { useEffect, useRef, useState } from "react";

import { classification } from "../../api/documents";
import { REGISTER_FIELDS, type RegisterField, type RegisterRow } from "../../api/register";
import { ROLE_OPTIONS } from "../classification/roleOptions";
import { formatDay } from "../../format/when";
import type { DocumentRole } from "../../types/api";
import { Button, LinkButton, Notice, Row, SelectField, Small, StatusChip } from "../kit/Kit";
import { Facts, Files, RecordHead, RecordPart } from "../kit/KitInsight";
import { PaperSign } from "../kit/PaperSign";
import { familyOf, signOf } from "./typeFamily";
import { COLUMN_WORDS, readFrom, typeCell } from "./RegisterTable";
import { emptyWords, numberWords, standing, titleLine, unclear } from "./needWords";

/** The server's words as one sentence. */
const sentence = (words: string) => `${words.charAt(0).toUpperCase()}${words.slice(1).replace(/\.$/, "")}.`;

const FACTS = REGISTER_FIELDS.filter((f) => f !== "number" && f !== "title");

function fact(row: RegisterRow, field: RegisterField) {
  const value = field === "type" ? typeCell(row) : field === "date" ? formatDay(row.date) || row.date : row[field];
  const flag = row.flags[field];
  if (value && field === "type" && !row.type) return { key: field, name: COLUMN_WORDS.type, value: value.replace(" (read from the paper)", ""), from: "Read by the app; nobody has confirmed it yet" };
  if (value) return { key: field, name: COLUMN_WORDS[field], value, from: row.where[field] ? readFrom(row.where[field]) : undefined };
  if (!flag || !unclear(flag)) return null;
  return { key: field, name: COLUMN_WORDS[field], value: emptyWords(flag), missing: true, from: sentence(flag.seen ? `${flag.why} (seen: ${flag.seen})` : flag.why) };
}

/** The fields without a value, in one line a reason: five rows of "None found" told a manager nothing (owner, 25 Dec 2026). What this kind
 *  of paper never carries is not said at all. */
function gapLines(row: RegisterRow): string[] {
  const gone = FACTS.filter((f) => !fact(row, f));
  const names = (state: (s: string | undefined) => boolean) => gone.filter((f) => state(row.flags[f]?.state)).map((f) => COLUMN_WORDS[f].toLowerCase()).join(", ");
  const waits = names((s) => s === "waiting"), later = names((s) => !s || s === "not_yet"), none = names((s) => s === "not_found" || s === "not_read");
  return [
    waits ? `The paper itself is not read yet, so these are still to come: ${waits}.` : "",
    later ? `The app has not looked for these yet: ${later}.` : "",
    none ? `Not seen in the file name or on the first pages: ${none}. If you know one, add it below.` : "",
  ].filter(Boolean);
}

export interface DeskRecordProps {
  row: RegisterRow;
  isAdmin: boolean;
  /** Bumped when a person chose this paper: the record's title takes the focus, so a reader on a phone or a screen reader is brought to it. */
  asked: number;
  onOpen: (id: string) => void;
  onReview?: (id: string) => void;
  onDetails: (id: string) => void;
  onFile: (id: string) => void;
  onChoose: (id: string) => void;
  /** A use is being saved: the page keeps this paper in view. */
  onSaving: (id: string) => void;
  onRole: (id: string, role: DocumentRole) => void;
}

export function RegisterDeskRecord({ row, isAdmin, asked, onOpen, onReview, onDetails, onFile, onChoose, onSaving, onRole }: DeskRecordProps) {
  const title = useRef<HTMLHeadingElement>(null);
  const suggested = row.role ? null : row.role_suggestion ?? null;
  useEffect(() => { if (asked > 0) title.current?.focus(); }, [asked]);
  const [picked, setPicked] = useState<string | null>(null); // a person's choice, kept whatever arrives in the background
  const [changing, setChanging] = useState(false);
  // what stands in the list is only what is saved or what this person picked: a suggestion has a button of its own (24 Dec 2026)
  const role = picked ?? row.role ?? "";
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [stood, setStood] = useState(row.role);
  if (stood !== row.role) { setStood(row.role); setPicked(null); setChanging(false); setProblem(null); } // saved here or elsewhere: nothing is left to choose

  const save = async (role: string) => {
    setSaving(true);
    onSaving(row.document_id);
    const r = await classification.setRoleBulk({ document_ids: [row.document_id], document_role: role as DocumentRole });
    setSaving(false);
    if (!r.ok) setProblem(r.error.message);
    else if (r.data.failed.length > 0) setProblem("This was not saved. Try again.");
    else { setProblem(null); onRole(row.document_id, role as DocumentRole); }
  };

  const stand = standing(row);
  const shared = row.same_number ?? [];
  const roleWords = ROLE_OPTIONS.find((o) => o.value === row.role)?.label;
  return (
    <>
      <RecordHead sign={<PaperSign type={signOf(row)} family={familyOf(signOf(row))} size="large" />} number={numberWords(row)} title={titleLine(row)} titleRef={title}
        actions={<>
          <Button variant="primary" onClick={() => onOpen(row.document_id)}>Open the paper</Button>
          {onReview ? <Button onClick={() => onReview(row.document_id)}>Review it</Button> : null}
        </>}>
        {titleLine(row) !== row.name ? <>File: {row.name}. </> : null}Added {formatDay(row.uploaded_at)}. {stand ? <StatusChip word={stand.word} why={stand.why} /> : null}
      </RecordHead>
      {row.state_words && row.state_words !== "Current" ? <Small>{row.state_words}.</Small> : null}
      {row.older_than ? <Small>A newer revision{row.older_than.revision ? ` (${row.older_than.revision})` : ""} of {row.part ?? "this paper"} is in the library. <LinkButton tone="action" onClick={() => onChoose(row.older_than!.document_id)}>Show the newer one</LinkButton></Small> : null}

      {shared.length > 0 ? (
        <RecordPart title={`${shared.length} other ${shared.length === 1 ? "file has" : "files have"} this number`}
          note={row.needs?.includes("same_number") ? `${row.same_number_why ? `${sentence(row.same_number_why)} ` : ""}The app does not say which one governs. Open each before you rely on one.` : row.same_number_why ? sentence(row.same_number_why) : "Their revisions are linked in the register."}>
          <Files rows={shared.map((s) => ({
            key: s.document_id, name: s.name, onOpen: () => onChoose(s.document_id),
            note: [s.revision ? `Rev ${s.revision}` : "No revision found", s.date ? `dated ${formatDay(s.date) || s.date}` : "", s.uploaded_at ? `added ${formatDay(s.uploaded_at)}` : ""].filter(Boolean).join(", "),
          }))} />
        </RecordPart>
      ) : null}

      {row.copies && row.copies.length > 0 ? (
        <RecordPart title={row.copies.length === 1 ? "The same paper, held twice" : `The same paper, held ${row.copies.length + 1} times`}
          note="This file is the one that is searched, counted and used in reviews. The copy is kept and still opens.">
          <Files rows={row.copies.map((c) => ({
            key: c.id, name: c.filename, onOpen: () => onOpen(c.id),
            note: `Set aside ${formatDay(c.set_at)}. ${c.difference ? `Different words: ${c.difference}` : "The words are the same"}`,
          }))} />
        </RecordPart>
      ) : null}

      <RecordPart title="What this paper is for" note={roleWords ? undefined : suggested && isAdmin ? `The app suggests \u201c${suggested.label}\u201d: ${suggested.reason}. Nothing is saved until you confirm.` : row.needs?.includes("role") ? "Nobody has said yet: the contract, a standard, or something to review." : undefined}>
        {suggested && isAdmin && !picked ? <div><Button variant="primary" disabled={saving} onClick={() => void save(suggested.role)}>{saving ? "Saving\u2026" : `Yes, use it as ${suggested.label.toLowerCase()}`}</Button></div> : null}
        {roleWords && !(isAdmin && changing) ? <Row gap={3}><span data-testid="saved-use"><strong>{roleWords}</strong></span>{isAdmin ? <LinkButton tone="action" onClick={() => setChanging(true)}>Change</LinkButton> : null}</Row> : isAdmin ? (
          <Row gap={2}>
            <SelectField id="desk-role" label={suggested ? "Or use it as" : "Use it as"} value={role} onChange={(e) => setPicked(e.target.value)}>
              {row.role ? null : <option value="">Choose one</option>}
              {ROLE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </SelectField>
            {role && role !== row.role ? <Button variant="primary" disabled={saving} onClick={() => void save(role)}>{saving ? "Saving…" : "Save"}</Button> : null}
          </Row>
        ) : null}
        {problem ? <Notice tone="problem">{problem}</Notice> : null}
      </RecordPart>

      <RecordPart title="What the paper says about itself">
        <Facts rows={FACTS.flatMap((f) => fact(row, f) ?? [])} />
        {gapLines(row).map((line) => <Small key={line}>{line}</Small>)}
        <Row gap={2}>
          <Button size="sm" onClick={() => onDetails(row.document_id)}>Correct a value or see its history</Button>
          {isAdmin ? <Button size="sm" onClick={() => onFile(row.document_id)}>More for this file</Button> : null}
        </Row>
      </RecordPart>
    </>
  );
}
