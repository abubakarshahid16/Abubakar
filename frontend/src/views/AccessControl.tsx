/**
 * Who may open which paper, for many papers at once and for one person.
 *
 * It works on what the list below shows: choose a kind or search by name, choose a team or a person, then open or close. The number of
 * papers stands on the buttons and again in the question, so nobody closes 900 papers thinking of one.
 */
import { useState } from "react";

import { Button, Card, SelectField } from "../components/kit/Kit";
import type { AccessChangeRequest, AdminGrantDocument, AdminUser, UserRights } from "../types/admin";
import { DangerAction } from "./AdminView";

/** The kinds in the list with their numbers, most papers first. */
export function kindsOf(documents: AdminGrantDocument[]): { kind: string; count: number }[] {
  const n = new Map<string, number>();
  for (const d of documents) if (d.kind) n.set(d.kind, (n.get(d.kind) ?? 0) + 1);
  return [...n].map(([kind, count]) => ({ kind, count })).sort((a, b) => b.count - a.count || a.kind.localeCompare(b.kind));
}

/** Whether the paper is open to the chosen team or person already. */
function openTo(d: AdminGrantDocument, who: string): boolean {
  return who.startsWith("team:") ? d.disciplines.includes(who.slice(5)) : (d.people ?? []).includes(who.slice(7));
}

export function ManyPapers({ matches, chosen, teams, users, busy, done, still = null, onChange }: {
  matches: AdminGrantDocument[];
  /** a kind or a search is set: without one, the action would be on the whole library */
  chosen: boolean;
  teams: string[];
  users: AdminUser[];
  busy: boolean;
  done: string | null;
  /** the last closing left these merged files open: they still show the closed papers' pages */
  still?: { document_ids: string[]; words: string; name: string; close: () => void } | null;
  onChange: (body: AccessChangeRequest) => void;
}) {
  const [who, setWho] = useState("");
  const people = users.filter((u) => u.active && !u.is_admin);
  const name = who.startsWith("team:") ? `the ${who.slice(5)} team` : (people.find((u) => `person:${u.user_id}` === who)?.email ?? "");
  const open = who ? matches.filter((d) => openTo(d, who)) : [];
  const send = (docs: AdminGrantDocument[], to: boolean) =>
    onChange({
      document_ids: docs.map((d) => d.document_id),
      ...(who.startsWith("team:") ? { discipline: who.slice(5) } : { user_id: who.slice(7) }),
      open: to,
    });
  // a paper can be open to a person through the team as well: closing the person's own access does not close that
  const person = people.find((u) => `person:${u.user_id}` === who);
  const byTeam = person ? matches.filter((d) => d.disciplines.some((t) => person.disciplines.includes(t))) : [];
  const openingTeams = person ? person.disciplines.filter((t) => byTeam.some((d) => d.disciplines.includes(t))) : [];
  const staysOpen = byTeam.length > 0 && person
    ? `${byTeam.length === 1 ? "1 of these papers is" : `${byTeam.length.toLocaleString()} of these papers are`} open to ${person.email} through the ${openingTeams.join(" and ")} team${openingTeams.length > 1 ? "s" : ""}. Closing for one person does not close them.`
    : null;
  const closed = who ? matches.filter((d) => !openTo(d, who) && !byTeam.includes(d)) : [];
  const papers = (n: number) => `${n.toLocaleString()} ${n === 1 ? "paper" : "papers"}`;
  return (
    <Card>
      <div className="space-y-2" data-testid="admin-many-papers">
      <div className="flex flex-wrap items-end gap-3">
        <SelectField id="admin-access-who" label="Open or close these papers for" value={who} onChange={(e) => setWho(e.target.value)}>
          <option value="">Choose a team or a person</option>
          <optgroup label="Teams">{teams.map((t) => <option key={t} value={`team:${t}`}>{t}</option>)}</optgroup>
          {people.length > 0 && <optgroup label="People">{people.map((u) => <option key={u.user_id} value={`person:${u.user_id}`}>{u.email}</option>)}</optgroup>}
        </SelectField>
        {chosen && who && closed.length > 0 && (
          <DangerAction label={`Open ${papers(closed.length)}`} confirmLabel="Open" question={`Open ${papers(closed.length)} to ${name}?`} busy={busy} onConfirm={() => send(closed, true)} />
        )}
        {chosen && who && open.length > 0 && (
          <DangerAction label={`Close ${papers(open.length)}`} confirmLabel="Close" question={`Close ${papers(open.length)} to ${name}?`} busy={busy} onConfirm={() => send(open, false)} />
        )}
      </div>
      {still && (
        <div className="flex flex-wrap items-center gap-3 text-sm text-warn-500" data-testid="admin-still-shown">
          <span>{still.words}</span>
          <DangerAction label={still.document_ids.length === 1 ? "Close that file too" : `Close those ${still.document_ids.length} files too`} confirmLabel="Close"
            question={`Close ${still.document_ids.length === 1 ? "it" : "them"} to ${still.name}, with all papers inside?`} busy={busy} onConfirm={still.close} />
        </div>
      )}
      {chosen && staysOpen && <p className="text-sm text-slateish-200" data-testid="admin-stays-open">{staysOpen}</p>}
      <p className="text-xs text-slateish-400" role="status">
        {done ?? (chosen ? "An administrator always opens every paper. When a merged file closes, its parts close with it." : "Choose a type of paper or search first. The change then applies to every paper found.")}
      </p>
      </div>
    </Card>
  );
}

/** The teams of one person, changed in place. */
export function TeamsEditor({ user, teams, busy, onSave }: { user: AdminUser; teams: string[]; busy: boolean; onSave: (teams: string[]) => void }) {
  const [draft, setDraft] = useState<string[] | null>(null);
  if (draft === null) {
    return <Button variant="secondary" size="sm" disabled={busy} onClick={() => setDraft(user.disciplines)}>Change team</Button>;
  }
  return (
    <fieldset className="space-y-2 text-left text-sm text-slateish-200">
      <legend className="text-xs text-slateish-400">Teams of {user.email}</legend>
      {teams.map((t) => (
        <label key={t} className="flex items-center gap-2">
          <input type="checkbox" checked={draft.includes(t)} onChange={(e) => setDraft(e.target.checked ? [...draft, t] : draft.filter((x) => x !== t))} />
          {t}
        </label>
      ))}
      <span className="flex gap-2">
        <Button size="sm" disabled={busy} onClick={() => { onSave(draft); setDraft(null); }}>Save</Button>
        <Button variant="secondary" size="sm" onClick={() => setDraft(null)}>Cancel</Button>
      </span>
    </fieldset>
  );
}

const LEVELS: { id: string; word: string; may: string; rights: UserRights }[] = [
  { id: "team", word: "Team member", may: "opens the papers of the team, and papers opened by name", rights: { is_admin: false, is_system_owner: false } },
  { id: "admin", word: "Administrator", may: "opens every paper, contracts and prices too, and decides who opens what", rights: { is_admin: true, is_system_owner: false } },
  { id: "owner", word: "System owner", may: "an administrator who also sees which AI is used and says who is an administrator", rights: { is_admin: true, is_system_owner: true } },
];

/** What a person may do in the app: chosen by the system owner, saved after a look at what each level means. */
export function RightsEditor({ user, busy, onSave }: { user: AdminUser; busy: boolean; onSave: (rights: UserRights) => void }) {
  const now = user.is_system_owner ? "owner" : user.is_admin ? "admin" : "team";
  const [draft, setDraft] = useState<string | null>(null);
  if (draft === null) return <Button variant="secondary" size="sm" disabled={busy} onClick={() => setDraft(now)}>Change rights</Button>;
  return (
    <fieldset className="space-y-2 text-left text-sm text-slateish-200">
      <legend className="text-xs text-slateish-400">Rights of {user.email}</legend>
      {LEVELS.map((l) => (
        <label key={l.id} className="flex items-start gap-2">
          <input type="radio" name={`rights-${user.user_id}`} checked={draft === l.id} onChange={() => setDraft(l.id)} />
          <span>{l.word}<span className="block text-xs text-slateish-400">{l.may}</span></span>
        </label>
      ))}
      {draft !== now && draft !== "team" && (
        <p className="max-w-xs text-xs text-slateish-400">A code to set the password that is not used yet stops working. Give this person a new one with Reset password, also when somebody else made the account.</p>
      )}
      <span className="flex gap-2">
        <Button size="sm" disabled={busy || draft === now} onClick={() => { onSave(LEVELS.find((l) => l.id === draft)!.rights); setDraft(null); }}>Save</Button>
        <Button variant="secondary" size="sm" onClick={() => setDraft(null)}>Cancel</Button>
      </span>
    </fieldset>
  );
}
