/**
 * Administration. Users, disciplines, and which discipline sees which document.
 *
 * THE ROUTES THIS SCREEN CALLS DO NOT EXIST YET. They are specified in
 * docs/design-admin-screen.md and are being implemented in parallel; until
 * they land every section renders "not built yet" rather than an empty table,
 * because an empty table is a claim about the data and a 404 is not.
 *
 * Rules this file exists to hold, all from the design document:
 *  - A null renders as NOTHING. Never a zero, never a dash, never "N/A".
 *    `last_login_at` is the one that matters and the one most likely to be
 *    given a placeholder by somebody being helpful.
 *  - Revoke and deactivate are destructive: quiet until hovered, danger
 *    coloured then, and they confirm before acting. A revoke that looks like
 *    a neutral button gets clicked like one.
 *  - A setup/reset token is shown ONCE, beside a sentence saying so. It is never
 *    re-rendered, never stored and never logged.
 *  - "The backend is not running" and "that request failed" never look alike.
 *
 * Data flow is by props; this component calls no api.* function itself.
 */
import { InfoFold } from "../components/look/LookParts";
import { formatWhen } from "../format/when";
import { NEW_LOOK } from "../look";
import { filterGrantDocuments, grantPage } from "./grantList";
import { kindsOf, ManyPapers, RightsEditor, TeamsEditor } from "./AccessControl";
import { useEffect, useState } from "react";

import { DisconnectedState, EmptyState, Spinner } from "../components/states";
import type {
  AccessChangeRequest,
  UserRights,
  AdminDiscipline,
  AdminGrantDocument,
  AdminUser,
  CreateUserRequest,
  CreatedUser,
  GrantRequest,
  LoadFailure,
} from "../types/admin";
import { management, reviews } from "../api/client";
import { Button, LinkButton, PageHeader, StatusChip } from "../components/kit/Kit";

/**
 * The "seeded but useless" summary.
 *
 * A user with no discipline signs in successfully and sees an empty corpus;
 * during a demo that is indistinguishable from broken search. Counting it at
 * the top is the whole reason this screen is worth building - an admin should
 * not have to scan three tables to find out the system is quietly inert.
 */
export function summarise(
  users: AdminUser[] | null,
  disciplines: AdminDiscipline[] | null,
): string[] {
  const lines: string[] = [];
  const noDiscipline = (users ?? []).filter((u) => u.active && u.warning === "no_discipline").length;
  const noDocuments = (disciplines ?? []).filter((d) => d.warning === "no_documents").length;
  if (noDiscipline > 0) {
    lines.push(
      `${noDiscipline} user${noDiscipline === 1 ? " has" : "s have"} no discipline.`,
    );
  }
  if (noDocuments > 0) {
    lines.push(
      `${noDocuments} discipline${noDocuments === 1 ? " has" : "s have"} no documents.`,
    );
  }

  return lines;
}

/**
 * Documents no discipline can see come first (#609), each with its Grant
 * buttons, so an administrator finds them without scrolling a long list.
 * Stable: within each group the server's order is kept.
 */
export function orphansFirst(documents: AdminGrantDocument[]): AdminGrantDocument[] {
  const unseen = (d: AdminGrantDocument) => d.warning === "no_discipline_can_see_this";
  return [...documents.filter(unseen), ...documents.filter((d) => !unseen(d))];
}

/** Failure states, kept visually distinct on purpose. An unbuilt route, a
 *  dead backend and a rejected request are three different facts and an
 *  operator acts differently on each. */
function SectionFailure({ failure, onRetry }: { failure: LoadFailure; onRetry: () => void }) {
  if (failure.kind === "offline") return <DisconnectedState onRetry={onRetry} />;
  if (failure.kind === "missing") {
    return (
      <div
        role="status"
        className="rounded-[var(--radius-md)] border border-dashed border-ink-600 bg-ink-850/60 p-6 text-sm"
      >
        <p className="text-slateish-300">This page is not built yet.</p>
        <p className="mt-1 text-slateish-400">
          The backend answered 404. That is not the same as having no data - nothing
          about users, disciplines or grants can be shown until the route exists.
        </p>
      </div>
    );
  }
  // Not the shared ErrorState: its ApiError type carries the closed shared
  // code union, and the admin codes are not in it yet (see AdminErrorCode).
  // Same shape and same colour, so the two read identically on screen.
  return (
    <div role="alert" className="rounded-[var(--radius-md)] border border-danger-500/50 bg-danger-500/10 p-4 text-sm">
      <p className="font-medium text-danger-500">That request failed</p>
      <p className="mt-1 text-slateish-300">{failure.message}</p>
      <Button variant="secondary" size="sm"
       
        onClick={onRetry}
      >
        Try again
      </Button>
    </div>
  );
}

/**
 * A destructive action.
 *
 * Quiet until hovered, danger-coloured then, and it will not act on one
 * click: the first click asks, and only the confirm button calls through.
 * The cancel path is as easy to reach as the confirm path, because an
 * accidental revoke and an accidental confirm are the same mistake.
 */
export function DangerAction({
  label,
  confirmLabel,
  question,
  onConfirm,
  busy,
}: {
  label: string;
  confirmLabel: string;
  question: string;
  onConfirm: () => void;
  busy?: boolean;
}) {
  const [asking, setAsking] = useState(false);

  if (!asking) {
    return (
      // red is for the confirm step only: a routine button on every row is neutral (H's walk, 27 Nov 2026: a red "Deactivate" on every
      // user row); the question that follows keeps the red, as Documents' Delete does
      <Button variant={NEW_LOOK ? "secondary" : "danger"} size="sm"
        disabled={busy}
        onClick={() => setAsking(true)}
      >
        {label}
      </Button>
    );
  }

  return (
    <span className="inline-flex items-center gap-2">
      <span className="text-xs text-danger-500">{question}</span>
      <Button variant="danger" size="sm"
       
        disabled={busy}
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
      >
        {confirmLabel}
      </Button>
      <Button variant="secondary" size="sm"
       
        onClick={() => setAsking(false)}
      >
        Keep it
      </Button>
    </span>
  );
}

/** The one place in the application that renders a secret. Once. */
function SetupTokenBlock({ created, onDismiss }: { created: CreatedUser; onDismiss: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div
      role="alert"
      className="rounded-[var(--radius-md)] border border-signal-500 bg-signal-500/10 p-4 text-sm"
    >
      <p className="font-medium text-slateish-200">
        One-time sign-in code for {created.email}
      </p>
      <p className="mt-1 text-slateish-300">
        This is shown once and cannot be retrieved again. Send it to the person now;
        if it is lost, create the user again. It expires{" "}
        {formatWhen(created.setup_token_expires_at)}.
      </p>
      <p className="mt-3 break-all rounded-[var(--radius-xs)] bg-ink-900 p-3 font-mono text-xs text-slateish-200">
        {created.setup_token}
      </p>
      <div className="mt-3 flex gap-2">
        <Button variant="secondary" size="sm"
         
          onClick={() => {
            // Best effort: the clipboard API is unavailable over plain http on
            // some hosts, and a failed copy must not lose the only copy of the
            // token - the value stays on screen either way.
            void navigator.clipboard?.writeText(created.setup_token).then(
              () => setCopied(true),
              () => setCopied(false),
            );
          }}
        >
          Copy
        </Button>
        <Button variant="secondary" size="sm"
         
          onClick={onDismiss}
        >
          Done - hide it
        </Button>
        {copied && <span className="self-center text-xs text-slateish-400">Copied.</span>}
      </div>
    </div>
  );
}

function CreateUserForm({
  disciplines,
  onCreate,
  busy,
  error,
  mayMakeAdmin,
}: {
  disciplines: AdminDiscipline[] | null;
  onCreate: (body: CreateUserRequest) => void;
  busy: boolean;
  error: string | null;
  /** only the system owner makes an administrator */
  mayMakeAdmin: boolean;
}) {
  const [email, setEmail] = useState("");
  const [discipline, setDiscipline] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);

  return (
    <form
      className="rounded-[var(--radius-md)] border border-ink-600 bg-ink-800 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        onCreate({
          email: email.trim(),
          disciplines: discipline ? [discipline] : [],
          is_admin: isAdmin,
        });
      }}
    >
      <h3 className="text-sm font-medium text-slateish-200">Add a user</h3>
      {/* No password field, deliberately. A password typed here is a password
          an admin knows and a password in a request body is a password in a
          log - this repo found exactly that defect in its 422 handler. The
          user redeems a one-time token at first sign-in instead. */}
      <p className="mt-1 text-xs text-slateish-400">
        No password is set here. Creating the user gives a one-time sign-in code,
        shown once, which they enter when they first sign in.
      </p>

      <div className="mt-3 flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs text-slateish-400">
          Email
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="w-64 rounded-[var(--radius-xs)] border border-ink-500 bg-ink-900 px-2 py-1 text-sm text-slateish-200"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-slateish-400">
          Discipline
          <select
            value={discipline}
            onChange={(e) => setDiscipline(e.target.value)}
            className="w-56 rounded-[var(--radius-xs)] border border-ink-500 bg-ink-900 px-2 py-1 text-sm text-slateish-200"
          >
            {/* An empty choice is offered because the state exists anyway, and
                the summary at the top names it the moment it does. Hiding it
                here would only mean creating the user and then wondering. */}
            <option value="">No discipline yet</option>
            {(disciplines ?? []).map((d) => (
              <option key={d.name} value={d.name}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        {mayMakeAdmin && (
          <label className="flex items-center gap-2 pb-1 text-xs text-slateish-300">
            <input
              type="checkbox"
              checked={isAdmin}
              onChange={(e) => setIsAdmin(e.target.checked)}
            />
            Also an administrator
          </label>
        )}
        <Button variant="secondary" size="sm"
          type="submit"
          disabled={busy}
        >
          {busy ? "Creating…" : "Create user"}
        </Button>
      </div>

      {error && (
        <p role="alert" className="mt-3 text-sm text-danger-500">
          {error}
        </p>
      )}
    </form>
  );
}

export interface AdminViewProps {
  /** null = still loading. A failure is carried separately so an empty list
   *  and a failed request are never the same rendering. */
  users: AdminUser[] | null;
  usersFailure: LoadFailure | null;
  disciplines: AdminDiscipline[] | null;
  disciplinesFailure: LoadFailure | null;
  documents: AdminGrantDocument[] | null;
  documentsFailure: LoadFailure | null;

  /** Set only immediately after a successful create, and cleared on dismiss.
   *  Never re-fetched: the token is not retrievable a second time. */
  created: CreatedUser | null;
  createBusy: boolean;
  createError: string | null;
  onCreateUser: (body: CreateUserRequest) => void;
  onDismissCreated: () => void;

  onDeactivateUser: (userId: string) => void;
  onResetPassword?: (userId: string) => void;
  onGrant: (body: GrantRequest) => void;
  onRevoke: (body: GrantRequest) => void;
  /** Many papers at once, for a team or one person. */
  onChangeAccess?: (body: AccessChangeRequest) => void;
  /** What the last change of many papers did. */
  accessDone?: string | null;
  accessStill?: { document_ids: string[]; words: string; name: string; close: () => void } | null;
  onSetTeams?: (userId: string, teams: string[]) => void;
  /** The one who looks is the system owner: only they make an administrator and see the engine and the raw database. */
  systemOwner?: boolean;
  onSetRights?: (userId: string, rights: UserRights) => void;
  onRetry: () => void;
  /** A row-level action in flight, so the row it belongs to can say so. */
  busyKey: string | null;
  /** #620: Company standards waiting for an administrator's confirmation. */
  companyStandardsSection?: React.ReactNode;
  /** Is everything running: first on the page, where the menu's line leads. */
  runningSection?: React.ReactNode;
  /** One press closes the contract papers, prices and letters. */
  contractPapersSection?: React.ReactNode;
  /** The read-only Database section, passed in already built so this view
   *  keeps no transport of its own. Absent in tests that do not care. */
  databaseSection?: React.ReactNode;
  /** The Review model section (local default and one model per step), passed in already built. */
  reviewModelSection?: React.ReactNode;
  /** The Quality section (how each kind of paper scored on practice copies): administrators only, so it lives here and nowhere else. */
  qualitySection?: React.ReactNode;
  /** The Library health section (out-of-date search vectors, kinds waiting for an engineer, classification gaps), passed in already built. */
  libraryHealthSection?: React.ReactNode;
  /** How the app itself is doing: searchable parts, its warnings, the AI models, this computer. */
  appHealthSection?: React.ReactNode;
  /** Who holds the technical-query reviewer role (owner, 26 Nov 2026), passed in already built; absent when not wanted. */
  technicalQueryReviewersSection?: React.ReactNode;
  /** Project facts (owner order W19 section 9), passed in already built. */
  projectFactsSection?: React.ReactNode;
  /** Finished replies by e-mail to COMPANY's own engineer: the switch and Google's permission. */
  checkMailSection?: React.ReactNode;
}

export function AdminView(props: AdminViewProps) {
  const {
    users,
    usersFailure,
    disciplines,
    disciplinesFailure,
    documents,
    documentsFailure,
    created,
    createBusy,
    createError,
    onCreateUser,
    onDismissCreated,
    onDeactivateUser,
    onResetPassword = () => undefined,
    onGrant,
    onRevoke,
    onChangeAccess,
    accessDone = null,
    accessStill = null,
    onSetTeams,
    systemOwner = false,
    onSetRights,
    onRetry,
    busyKey,
  } = props;

  const summary = summarise(users, disciplines);
  // test accounts (a reserved test e-mail domain) are left out of the list unless asked for; nothing is deleted
  const [showTestUsers, setShowTestUsers] = useState(false);
  const testUsers = (users ?? []).filter((u) => u.is_test === true);
  const shownUsers = users === null ? null : showTestUsers ? users : users.filter((u) => u.is_test !== true);
  const disciplineNames = (disciplines ?? []).map((d) => d.name);
  // The grant list is searched and shown one page at a time: it holds hundreds of documents.
  const [grantQuery, setGrantQuery] = useState("");
  const [grantPageIndex, setGrantPageIndex] = useState(0);
  const [grantKind, setGrantKind] = useState("");
  const grantMatches = filterGrantDocuments(orphansFirst(documents ?? []), grantQuery).filter((d) => !grantKind || d.kind === grantKind);
  const paperKinds = kindsOf(documents ?? []);
  const emailOf = new Map((users ?? []).map((u) => [u.user_id, u.email]));
  const grantView = grantPage(grantMatches, grantPageIndex);
  const unfiledAttachments = (documents ?? []).filter((d) => d.warning === "query_attachment_unfiled").length;
  const [baselineRules, setBaselineRules] = useState<import("../types/api").ReviewBaselineRule[]>([]);
  const [baselineType, setBaselineType] = useState("");
  const [baselineTarget, setBaselineTarget] = useState("");
  const [baselineMessage, setBaselineMessage] = useState<string | null>(null);
  const [baselineFailure, setBaselineFailure] = useState<string | null>(null);
  const [editingBaseline, setEditingBaseline] = useState<string | null>(null);
  const [summarySchedule, setSummarySchedule] = useState("disabled");
  const [summaryFailure, setSummaryFailure] = useState<string | null>(null);
  useEffect(() => {
    void reviews.baselineRules().then((result) => {
      if (result.ok) setBaselineRules(Array.isArray(result.data?.rules) ? result.data.rules : []);
      else setBaselineFailure(result.error.message);
    });
    void management.summarySchedule().then((result) => {
      if (result.ok) setSummarySchedule(result.data?.schedule ?? "disabled");
      else setSummaryFailure(result.error.message);
    });
  }, []);
  async function createBaselineRule() {
    if (!baselineType.trim() || !baselineTarget.trim()) return;
    const result = editingBaseline
      ? await reviews.updateBaselineRule(editingBaseline, { submittal_doc_type: baselineType.trim(), baseline_doc_type: baselineTarget.trim(), priority: 0, active: true })
      : await reviews.createBaselineRule({ submittal_doc_type: baselineType.trim(), baseline_doc_type: baselineTarget.trim(), priority: 0, active: true });
    if (result.ok) { setBaselineFailure(null); setBaselineRules((current) => editingBaseline ? current.map((rule) => rule.id === result.data.id ? result.data : rule) : [result.data, ...current]); setBaselineType(""); setBaselineTarget(""); setEditingBaseline(null); setBaselineMessage(editingBaseline ? "Baseline rule updated." : "Baseline rule created."); }
    else { setBaselineMessage(null); setBaselineFailure(result.error.message); }
  }

  async function updateSummarySchedule(next: "disabled" | "daily" | "weekly") {
    setSummarySchedule(next);
    const result = await management.setSummarySchedule({ schedule: next, weekday_utc: 0, hour_utc: 8 });
    setSummaryFailure(result.ok ? null : result.error.message);
  }

  async function sendSummaryNow() {
    const result = await management.emailSummary();
    setSummaryFailure(result.ok ? null : result.error.message);
  }

  const controls = (
      <section aria-label="Engineering review administration" className="space-y-4">
        <h2 className="text-sm font-semibold text-slateish-200">Reviews and summaries</h2>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-[var(--radius-md)] border border-ink-600 bg-ink-800 p-4">
            <InfoFold title="Fixed comparisons (seldom needed)">
            <p className="text-xs text-slateish-400">A review finds the standards that fit a paper by itself and does not use these lines. They only suggest a reference paper for a single finding in the Analysis Hub.</p>
            <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead className="text-slateish-400"><tr><th className="px-2 py-1">Kind of paper</th><th className="px-2 py-1">Compared with</th><th className="px-2 py-1">Priority</th><th /></tr></thead><tbody>{baselineRules.map((rule) => <tr key={rule.id} className="border-t border-ink-600"><td className="px-2 py-2 text-slateish-200">{rule.submittal_doc_type || "Any"}</td><td className="px-2 py-2 text-slateish-200">{rule.baseline_doc_type}</td><td className="px-2 py-2 text-slateish-400">{rule.priority}</td><td className="px-2 py-2"><LinkButton tone="action" onClick={() => { setEditingBaseline(rule.id); setBaselineType(rule.submittal_doc_type || ""); setBaselineTarget(rule.baseline_doc_type); }}>Edit</LinkButton></td></tr>)}</tbody></table></div>
            <div className="mt-3 flex flex-wrap gap-2"><input aria-label="Submittal document type" value={baselineType} onChange={(e) => setBaselineType(e.target.value)} placeholder="Kind of paper" className="w-36 rounded-[var(--radius-xs)] border border-ink-500 bg-ink-900 px-2 py-1.5 text-xs text-slateish-200" /><input aria-label="Baseline document type" value={baselineTarget} onChange={(e) => setBaselineTarget(e.target.value)} placeholder="Compared with" className="w-36 rounded-[var(--radius-xs)] border border-ink-500 bg-ink-900 px-2 py-1.5 text-xs text-slateish-200" /><Button variant="secondary" size="sm" onClick={() => void createBaselineRule()}>{editingBaseline ? "Save rule" : "Add rule"}</Button></div>
            {baselineFailure && <p role="alert" className="mt-2 text-xs text-danger-500">{baselineFailure}</p>}
            {baselineMessage && <p role="status" className="mt-2 text-xs text-slateish-400">{baselineMessage}</p>}
            </InfoFold>
          </div>
          <div className="rounded-[var(--radius-md)] border border-ink-600 bg-ink-800 p-4"><h3 className="text-sm font-medium text-slateish-200">Management summaries</h3><p className="mt-1 text-xs text-slateish-400">Choose how often the summary email is sent.</p><div className="mt-3 flex flex-wrap items-center gap-2"><select aria-label="Summary schedule" value={summarySchedule} onChange={(e) => void updateSummarySchedule(e.target.value as "disabled" | "daily" | "weekly")} className="rounded-[var(--radius-xs)] border border-ink-500 bg-ink-900 px-2 py-1.5 text-xs text-slateish-200"><option value="disabled">Disabled</option><option value="daily">Daily</option><option value="weekly">Weekly</option></select><Button variant="secondary" size="sm" onClick={() => void sendSummaryNow()}>Send now</Button></div><p className="mt-2 text-xs text-slateish-500">Sent: {summarySchedule}.</p>{summaryFailure && <p role="alert" className="mt-2 text-xs text-danger-500">{summaryFailure}</p>}</div>
        </div>
      </section>
  );

  return (
    <div className="space-y-8">
      <div>
        {NEW_LOOK ? (
          <>
            <PageHeader title="Administration" lead={<span data-testid="admin-summary">Who may use the app and which documents each team may see. The review settings are further down.</span>} />
            <InfoFold title="How access works">
              Adding somebody to a team gives them the team&apos;s papers. A paper can also be opened for one person by name. An administrator opens every paper.
            </InfoFold>
          </>
        ) : (<>
          <h1 className="text-xl font-semibold text-slateish-200">Administration</h1>
          <p className="mt-1 text-sm text-slateish-400">
            Adding somebody to a team gives them the team's papers. A paper can also be opened for one person by name. An administrator opens every paper.
          </p>
        </>)}
      </div>

      {props.runningSection}

      {summary.length > 0 && (
        <section
          role="status"
          aria-label="Access problems"
          className="rounded-[var(--radius-md)] border border-warn-500/50 bg-warn-500/10 p-4 text-sm"
        >
          <p className="font-medium text-warn-500">Some people will find nothing yet</p>
          <p className="mt-1 text-slateish-300">{summary.join(" ")}</p>
          <p className="mt-2 text-slateish-400">
            They can sign in, but search will find nothing for them.
          </p>
        </section>
      )}

      {created && <SetupTokenBlock created={created} onDismiss={onDismissCreated} />}

      {/* near the top: it is what an administrator comes for, and it stood at the far end (walk of 25 Dec 2026) */}
      {props.checkMailSection}

      {!NEW_LOOK && controls}

      <section aria-labelledby="admin-users-heading" className="space-y-3">
        <h2 id="admin-users-heading" className="text-sm font-semibold text-slateish-200">
          Users
        </h2>

        <CreateUserForm
          disciplines={disciplines}
          onCreate={onCreateUser}
          busy={createBusy}
          error={createError}
          mayMakeAdmin={systemOwner}
        />

        {usersFailure && <SectionFailure failure={usersFailure} onRetry={onRetry} />}
        {!usersFailure && users === null && <Spinner label="Loading users" />}
        {!usersFailure && users !== null && users.length === 0 && (
          <EmptyState title="No users" hint="Nobody can sign in to this app yet." />
        )}

        {testUsers.length > 0 && (
          <p className="text-xs text-slateish-400" data-testid="test-users-line">
            {showTestUsers ? `Showing ${testUsers.length} test ${testUsers.length === 1 ? "account" : "accounts"}. ` : `${testUsers.length} test ${testUsers.length === 1 ? "account is" : "accounts are"} hidden. `}
            <LinkButton onClick={() => setShowTestUsers((v) => !v)}>{showTestUsers ? "Hide test accounts" : "Show test accounts"}</LinkButton>
          </p>
        )}

        {!usersFailure && shownUsers !== null && shownUsers.length > 0 && (
          // the kit's stacking table in the new look: below 42rem each user is a block of labelled facts, not columns running off the
          // right edge (C's walk at 480 px, 27 Nov 2026: "Last sign-in" ran off and wrapped)
          <div className={NEW_LOOK ? "kit-stack-wrap overflow-x-auto rounded-[var(--radius-md)] border border-ink-600" : "overflow-x-auto rounded-[var(--radius-md)] border border-ink-600"}>
            <table className={NEW_LOOK ? "kit-stack-table w-full text-left text-sm" : "w-full text-left text-sm"}>
              <thead className="bg-ink-850 text-xs uppercase text-slateish-400">
                <tr>
                  <th className="px-3 py-2">Email</th>
                  <th className="px-3 py-2">Disciplines</th>
                  <th className="px-3 py-2">Admin</th>
                  <th className="px-3 py-2">Created</th>
                  <th className="px-3 py-2">Last sign-in</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {shownUsers.map((u) => (
                  // Keyed by user_id and every cell read from `u`. One user's
                  // data appearing in another's row is the failure mode of
                  // index keys plus row-level state; there is no row state
                  // here beyond the confirm, which is keyed with the row.
                  <tr key={u.user_id} className="border-t border-ink-600 align-top">
                    <td className="px-3 py-2 text-slateish-200">
                      {u.email}
                      {!u.active && (
                        <span className="ms-2 text-xs text-slateish-400">deactivated</span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-slateish-300" data-label="Disciplines">
                      {u.disciplines.length > 0 ? (
                        u.disciplines.join(", ")
                      ) : (
                        <span className="text-warn-500">
                          {(documents ?? []).some((d) => (d.people ?? []).includes(u.user_id)) ? "No discipline - sees only the papers opened by name" : "No discipline - this account sees nothing"}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-slateish-300">
                      {/* A false flag is not a fact worth a word. */}
                      {u.is_system_owner ? "System owner" : u.is_admin ? "Admin" : null}
                    </td>
                    <td className="px-3 py-2 text-slateish-400" data-label="Created">{formatWhen(u.created_at)}</td>
                    <td className="px-3 py-2 text-slateish-400" data-label="Last sign-in">
                      {/* null renders as NOTHING. Not a dash, not "never",
                          not a zero - a placeholder invents a fact the
                          server did not send. */}
                      {u.last_login_at ? formatWhen(u.last_login_at) : null}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {u.active && (
                        <div className="flex flex-wrap items-start justify-end gap-2">
                          {onSetTeams && disciplineNames.length > 0 && (
                            <TeamsEditor user={u} teams={disciplineNames} busy={busyKey === `teams:${u.user_id}`} onSave={(teams) => onSetTeams(u.user_id, teams)} />
                          )}
                          {onSetRights && <RightsEditor user={u} busy={busyKey === `rights:${u.user_id}`} onSave={(rights) => onSetRights(u.user_id, rights)} />}
                          {(systemOwner || !u.is_admin) && (<>
                          <Button variant="secondary" size="sm"
                            disabled={busyKey === `reset:${u.user_id}`}
                            onClick={() => onResetPassword(u.user_id)}>
                            Reset password
                          </Button>
                          <DangerAction
                            label="Deactivate"
                            confirmLabel="Deactivate"
                            question={`Deactivate ${u.email}?`}
                            busy={busyKey === `user:${u.user_id}`}
                            onConfirm={() => onDeactivateUser(u.user_id)}
                          />
                          </>)}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="admin-disciplines-heading" className="space-y-3">
        <h2 id="admin-disciplines-heading" className="text-sm font-semibold text-slateish-200">
          Disciplines
        </h2>

        {disciplinesFailure && (
          <SectionFailure failure={disciplinesFailure} onRetry={onRetry} />
        )}
        {!disciplinesFailure && disciplines === null && <Spinner label="Loading disciplines" />}
        {!disciplinesFailure && disciplines !== null && disciplines.length === 0 && (
          <EmptyState title="No disciplines" />
        )}

        {!disciplinesFailure && disciplines !== null && disciplines.length > 0 && (
          <div className="overflow-x-auto rounded-[var(--radius-md)] border border-ink-600">
            <table className="w-full text-left text-sm">
              <thead className="bg-ink-850 text-xs uppercase text-slateish-400">
                <tr>
                  <th className="px-3 py-2">Discipline</th>
                  <th className="px-3 py-2">Users</th>
                  <th className="px-3 py-2">Documents</th>
                </tr>
              </thead>
              <tbody>
                {disciplines.map((d) => (
                  <tr key={d.name} className="border-t border-ink-600">
                    <td className="px-3 py-2 text-slateish-200">{d.name}</td>
                    <td className="px-3 py-2 text-slateish-300">{d.user_count}</td>
                    <td className="px-3 py-2 text-slateish-300">
                      {d.document_count}
                      {d.warning === "no_documents" && (
                        <span className="ms-2 text-warn-500">
                          Nobody in this discipline can find anything
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="admin-documents-heading" className="space-y-3">
        <h2 id="admin-documents-heading" className="text-sm font-semibold text-slateish-200">
          Documents and who can see them
        </h2>

        {props.contractPapersSection}
        {documentsFailure && <SectionFailure failure={documentsFailure} onRetry={onRetry} />}
        {!documentsFailure && documents === null && <Spinner label="Loading documents" />}
        {!documentsFailure && documents !== null && documents.length === 0 && (
          <EmptyState title="No documents" hint="Upload a document before granting access to it." />
        )}

        {!documentsFailure && documents !== null && documents.length > 0 && (
          <>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="search"
              value={grantQuery}
              onChange={(e) => { setGrantQuery(e.target.value); setGrantPageIndex(0); }}
              placeholder="Search documents by file name"
              aria-label="Search documents"
              className="w-full max-w-md rounded-[var(--radius-xs)] border border-ink-500 bg-ink-850 px-3 py-1.5 text-sm text-slateish-200"
            />
            {paperKinds.length > 0 && (
              <select value={grantKind} onChange={(e) => { setGrantKind(e.target.value); setGrantPageIndex(0); }} aria-label="Kind of paper"
                className="rounded-[var(--radius-xs)] border border-ink-500 bg-ink-850 px-3 py-1.5 text-sm text-slateish-200">
                <option value="">All kinds</option>
                {paperKinds.map((k) => <option key={k.kind} value={k.kind}>{k.kind} ({k.count.toLocaleString()})</option>)}
              </select>
            )}
            <p className="text-xs text-slateish-400" data-testid="admin-grant-shown">
              {grantMatches.length === documents.length
                ? `${documents.length.toLocaleString()} documents in the library${unfiledAttachments > 0 ? `, ${unfiledAttachments.toLocaleString()} of them attached to queries` : ""}`
                : `${grantMatches.length.toLocaleString()} of ${documents.length.toLocaleString()} documents match`}
            </p>
          </div>
          {onChangeAccess && grantMatches.length > 0 && (
            <ManyPapers matches={grantMatches} chosen={grantKind !== "" || grantQuery.trim() !== ""} teams={disciplineNames} users={users ?? []}
              busy={busyKey === "access"} done={accessDone} still={accessStill} onChange={onChangeAccess} />
          )}
          {grantMatches.length === 0 && (
            <p className="text-sm text-slateish-400">No document matches that search.</p>
          )}
          {/* a file attached to a query is kept out of the library on purpose: said once here, never counted as "visible to nobody" (F, 27 Nov 2026) */}
          {unfiledAttachments > 0 && (
            <p className="text-xs text-slateish-400" data-testid="admin-unfiled-attachments">
              {unfiledAttachments === 1 ? "1 file attached to a query is" : `${unfiledAttachments.toLocaleString()} files attached to queries are`} kept out of the library on purpose. File one from its query to share it.
            </p>
          )}
          <ul className="space-y-2">
            {grantView.rows.map((doc) => (
              <li
                key={doc.document_id}
                className="rounded-[var(--radius-md)] border border-ink-600 bg-ink-800 p-3"
              >
                {/* ONE SHORT CHIP PER ROW, THE SENTENCE ONCE (H's audit 54, 27 Nov 2026): the same red two-line warning on every
                    card was 25 warnings on one page. The page's own notice above says what it means; the chip keeps the full
                    sentence on hover and for a screen reader. */}
                <p className="flex flex-wrap items-center gap-2 text-sm text-slateish-200">
                  {doc.filename}
                  {doc.warning === "no_discipline_can_see_this" && (
                    <StatusChip word="Administrator only" why="No team can see this yet, only an administrator. Give a team access below." testId="admin-visible-to-nobody" />
                  )}
                  {doc.warning === "query_attachment_unfiled" && (
                    <StatusChip word="Attached to a query" why="Not in the library by design. Open its query to file and share it." testId="admin-query-attachment" />
                  )}
                </p>

                {(doc.people ?? []).length > 0 && (
                  <p className="mt-1 text-xs text-slateish-400">Opened for {(doc.people ?? []).map((id) => emailOf.get(id) ?? id).join(", ")}</p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {disciplineNames.map((name) => {
                    const granted = doc.disciplines.includes(name);
                    const key = `grant:${doc.document_id}:${name}`;
                    if (granted) {
                      return (
                        <span
                          key={name}
                          className="inline-flex items-center gap-2 rounded-[var(--radius-xs)] border border-ink-500 bg-ink-850 px-2 py-1 text-xs text-slateish-200"
                        >
                          {name}
                          <DangerAction
                            label="Revoke"
                            confirmLabel="Revoke"
                            question={`Revoke ${name}?`}
                            busy={busyKey === key}
                            onConfirm={() =>
                              onRevoke({ document_id: doc.document_id, discipline: name })
                            }
                          />
                        </span>
                      );
                    }
                    return (
                      <Button variant="secondary" size="sm"
                        key={name}
                       
                        disabled={busyKey === key}
                        onClick={() => onGrant({ document_id: doc.document_id, discipline: name })}
                      >
                        Grant {name}
                      </Button>
                    );
                  })}
                </div>
              </li>
            ))}
          </ul>
          {grantView.pages > 1 && (
            <nav aria-label="Document pages" className="flex items-center gap-3 text-xs text-slateish-300">
              <Button variant="secondary" size="sm"
               
                disabled={grantView.index === 0}
                onClick={() => setGrantPageIndex(grantView.index - 1)}
              >
                Previous
              </Button>
              <span>Page {grantView.index + 1} of {grantView.pages}</span>
              <Button variant="secondary" size="sm"
               
                disabled={grantView.index >= grantView.pages - 1}
                onClick={() => setGrantPageIndex(grantView.index + 1)}
              >
                Next
              </Button>
            </nav>
          )}
          </>
        )}
      </section>

      {NEW_LOOK && controls}

      {props.companyStandardsSection}

      {props.reviewModelSection}

      {props.qualitySection}

      {props.libraryHealthSection}

      {props.technicalQueryReviewersSection}

      {props.projectFactsSection}

      {props.appHealthSection}

      {NEW_LOOK && props.databaseSection ? <InfoFold title="Database (technical)">{props.databaseSection}</InfoFold> : props.databaseSection}

      <p className="text-xs text-slateish-400">
        Reset codes are shown once and expire after 24 hours. The user enters the code on the sign-in screen.
      </p>
    </div>
  );
}
