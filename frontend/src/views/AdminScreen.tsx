/**
 * The container for AdminView: owns the API calls, hands the view data.
 *
 * THE ROUTES CALLED HERE DO NOT EXIST YET. They are specified, exactly, in
 * docs/design-admin-screen.md and are being implemented in parallel. Until
 * they land every read returns 404, and a 404 is reported to the view as
 * `missing` rather than as an empty list - "no users" is a claim about the
 * data and this screen is not entitled to make it.
 *
 * The transport is an interface (AdminClient) rather than a direct import
 * because api/client.ts has no admin section yet and is open in another
 * editor. `makeAdminClient` here mirrors that module's rules exactly - one
 * fetch, the bearer token attached in one place, a typed Result, and a network
 * failure kept distinct from an API error. When the admin block lands in
 * api/client.ts, delete makeAdminClient and pass that object in instead;
 * nothing else in this file changes.
 */
import { ClaudeConnection } from "../components/review/ClaudeConnection";
import { useCallback, useEffect, useMemo, useState } from "react";

import type {
  AccessChangeRequest,
  UserRights,
  AdminClient,
  AdminResult,
  AdminDiscipline,
  AdminGrantDocument,
  AdminUser,
  CreateUserRequest,
  CreatedUser,
  GrantRequest,
  LoadFailure,
} from "../types/admin";
import { SESSION_HEADER, reportResponseStatus } from "../api/client";
import { AdminView } from "./AdminView";
import { CompanyStandardsSection } from "./admin/CompanyStandardsSection";
import { ContractPapersSection } from "./admin/ContractPapersSection";
import { DatabaseSection } from "./admin/DatabaseSection";
import { ReviewModelSection } from "./admin/ReviewModelSection";
import { QualitySection } from "./admin/QualitySection";
import { LibraryHealthSection } from "./admin/LibraryHealthSection";
import { AppHealthSection } from "./AppHealth";
import { RunningSection } from "../components/RunningState";
import { TechnicalQueryReviewersSection } from "./admin/TechnicalQueryReviewersSection";
import { CheckMailSection } from "./admin/CheckMailSection";
import { CompanyLessonsSection } from "./admin/CompanyLessonsSection";
import { ReplyApprovalModeSection } from "./admin/ReplyApprovalModeSection";
import { ProjectFactsSection } from "./admin/ProjectFactsSection";

const BASE = "/api";
const GATEWAY_STATUSES = new Set([502, 503, 504]);

/** Why a failed call failed, in the two words a reader can act on. Codes are
 *  the contract's own; anything else is a generic failure. */
const MESSAGES: Record<string, string> = {
  email_in_use: "That email address already has an account.",
  invalid_email: "Enter a valid email address.",
  unknown_discipline: "That discipline does not exist.",
  cannot_deactivate_self: "You cannot deactivate your own account. Ask another administrator.",
  unknown_document: "That document is no longer in the app.",
  not_found: "Not found. Reload and try again.",
};

async function adminRequest<T>(
  path: string,
  token: string | null,
  init?: RequestInit,
): Promise<AdminResult<T>> {
  let response: Response;
  try {
    const headers = new Headers(init?.headers);
    headers.set(SESSION_HEADER.name, SESSION_HEADER.value); // the cookie rides by itself
    if (token) headers.set("Authorization", `Bearer ${token}`);
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch (e) {
    // fetch rejects only at the network level: nothing served the request.
    return {
      ok: false,
      disconnected: true,
      error: {
        code: "internal",
        message: `Cannot reach the app's server. ${e instanceof Error ? e.message : "Network request failed."}`,
      },
    };
  }

  if (!response.ok) {
    if (GATEWAY_STATUSES.has(response.status)) {
      return {
        ok: false,
        disconnected: true,
        error: { code: "internal", message: "Cannot reach the app's server. Ask whoever runs the app to check it is running." },
      };
    }
    // The same 401 handling as api/client.ts: drop the dead token and tell the
    // app once, so an expired session on this screen returns to sign-in.
    reportResponseStatus(response.status);
    let code = response.status === 404 ? "not_found" : "internal";
    let message = MESSAGES[code] ?? "Did not finish. Try again.";
    try {
      const body = await response.json();
      const raw = body?.detail ?? body;
      if (raw && typeof raw === "object" && "code" in raw) {
        code = String(raw.code);
        message = MESSAGES[code] ?? String(raw.message ?? message);
      }
    } catch {
      /* keep the fallback */
    }
    return { ok: false, disconnected: false, error: { code, message } };
  }

  // A 200 that is not JSON (a proxy's page) is a failure the screen can show,
  // not a rejected promise.
  try {
    return { ok: true, data: (await response.json()) as T };
  } catch {
    return {
      ok: false,
      disconnected: false,
      error: {
        code: "internal",
        message: "Unclear if your change was saved. Reload to check.",
      },
    };
  }
}

/** The admin routes as api/client.ts would express them. See the file note. */
export function makeAdminClient(token: () => string | null): AdminClient {
  const json = (body: unknown): RequestInit => ({
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return {
    users: () => adminRequest("/admin/users", token()),
    createUser: (body) => adminRequest("/admin/users", token(), { method: "POST", ...json(body) }),
    deactivateUser: (id) =>
      adminRequest(`/admin/users/${encodeURIComponent(id)}`, token(), { method: "DELETE" }),
    issuePasswordReset: (id) =>
      adminRequest(`/admin/users/${encodeURIComponent(id)}/password-reset`, token(), { method: "POST" }),
    disciplines: () => adminRequest("/admin/disciplines", token()),
    grants: () => adminRequest("/admin/grants", token()),
    // PUT and DELETE on a grant are idempotent by contract, so a retried click
    // cannot double-grant and revoking something already revoked is not an error.
    grant: (body) => adminRequest("/admin/grants", token(), { method: "PUT", ...json(body) }),
    revoke: (body) => adminRequest("/admin/grants", token(), { method: "DELETE", ...json(body) }),
    changeAccess: (body) => adminRequest("/admin/access", token(), { method: "PUT", ...json(body) }),
    setTeams: (id, disciplines) =>
      adminRequest(`/admin/users/${encodeURIComponent(id)}/disciplines`, token(), { method: "PUT", ...json({ disciplines }) }),
    setRights: (id, rights) =>
      adminRequest(`/admin/users/${encodeURIComponent(id)}/rights`, token(), { method: "PUT", ...json(rights) }),
    // The explorer: three GETs, no write. Masking of credential-shaped
    // columns happens on the SERVER, before the value reaches this fetch.
    dbTables: () => adminRequest("/admin/db/tables", token()),
    dbTable: (name) =>
      adminRequest(`/admin/db/tables/${encodeURIComponent(name)}`, token()),
    dbRows: (name, limit, offset) =>
      adminRequest(
        `/admin/db/tables/${encodeURIComponent(name)}/rows`
        + `?limit=${limit}&offset=${offset}`,
        token(),
      ),
    // #620: the held Company standards, and the confirm (idempotent, audited).
    heldCompanyStandards: () => adminRequest("/admin/company-standards/held", token()),
    confirmCompanyStandard: (id) =>
      adminRequest(`/admin/company-standards/${encodeURIComponent(id)}/confirm`, token(), { method: "POST" }),
  };
}

/** An unreachable backend and a rejected request get different sentences, and
 *  a contract error code gets wording the UI owns rather than whatever prose
 *  the server happened to send. */
function explain(r: Extract<AdminResult<unknown>, { ok: false }>, consequence: string): string {
  if (r.disconnected) return `The app's server is not running, ${consequence}.`;
  return MESSAGES[r.error.code] ?? r.error.message;
}

/** Three conditions, never collapsed into one: unreachable backend, unbuilt
 *  route, rejected request. */
const MALFORMED: LoadFailure = { kind: "failed", code: "malformed", message: "The answer could not be read. Try again." };

function toFailure(r: Extract<AdminResult<unknown>, { ok: false }>): LoadFailure {
  if (r.disconnected) return { kind: "offline" };
  if (r.error.code === "not_found") return { kind: "missing" };
  return { kind: "failed", code: r.error.code, message: MESSAGES[r.error.code] ?? r.error.message };
}

export function AdminScreen({
  client,
  tokenProvider = () => null,
}: {
  /** Injected in tests. In the app the default is used. */
  client?: AdminClient;
  /** Reads the bearer token from api/client.ts, which owns it. */
  tokenProvider?: () => string | null;
}) {
  const api = useMemo(
    () => client ?? makeAdminClient(tokenProvider),
    [client, tokenProvider],
  );

  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [owner, setOwner] = useState(false);
  const [usersFailure, setUsersFailure] = useState<LoadFailure | null>(null);
  const [disciplines, setDisciplines] = useState<AdminDiscipline[] | null>(null);
  const [disciplinesFailure, setDisciplinesFailure] = useState<LoadFailure | null>(null);
  const [documents, setDocuments] = useState<AdminGrantDocument[] | null>(null);
  const [documentsFailure, setDocumentsFailure] = useState<LoadFailure | null>(null);

  const [created, setCreated] = useState<CreatedUser | null>(null);
  const [createBusy, setCreateBusy] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [u, d, g] = await Promise.all([api.users(), api.disciplines(), api.grants()]);

    // Each section keeps its own outcome. One dead route must not blank the
    // other two, and a failure must never leave a stale list on screen
    // looking live.
    // an answer that is not the list it should be is a failed load of this section, never a blank page
    if (u.ok && Array.isArray((u.data as { users?: unknown } | null)?.users)) {
      setUsers(u.data.users);
      setOwner(u.data.you_are_system_owner === true);
      setUsersFailure(null);
    } else {
      setUsers(null);
      setUsersFailure(u.ok ? MALFORMED : toFailure(u));
    }
    // an answer that is not the list it should be is a failed load of this section, never a blank page
    if (d.ok && Array.isArray((d.data as { disciplines?: unknown } | null)?.disciplines)) {
      setDisciplines(d.data.disciplines);
      setDisciplinesFailure(null);
    } else {
      setDisciplines(null);
      setDisciplinesFailure(d.ok ? MALFORMED : toFailure(d));
    }
    // an answer that is not the list it should be is a failed load of this section, never a blank page
    if (g.ok && Array.isArray((g.data as { documents?: unknown } | null)?.documents)) {
      setDocuments(g.data.documents);
      setDocumentsFailure(null);
    } else {
      setDocuments(null);
      setDocumentsFailure(g.ok ? MALFORMED : toFailure(g));
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const createUser = useCallback(
    async (body: CreateUserRequest) => {
      setCreateBusy(true);
      setCreateError(null);
      const r = await api.createUser(body);
      setCreateBusy(false);
      if (r.ok) {
        // Held in state for this render only, never persisted and never
        // logged. The token is not retrievable a second time, so the list
        // refresh below cannot and must not bring it back.
        setCreated(r.data);
        await load();
        return;
      }
      setCreateError(explain(r, "so nothing was created"));
    },
    [api, load],
  );

  const deactivateUser = useCallback(
    async (userId: string) => {
      setBusyKey(`user:${userId}`);
      const r = await api.deactivateUser(userId);
      setBusyKey(null);
      if (!r.ok) {
        setCreateError(explain(r, "so nothing was changed"));
        return;
      }
      await load();
    },
    [api, load],
  );

  const issuePasswordReset = useCallback(async (userId: string) => {
    setBusyKey(`reset:${userId}`);
    setCreateError(null);
    const result = api.issuePasswordReset
      ? await api.issuePasswordReset(userId)
      : { ok: false as const, disconnected: false as const,
          error: { code: "not_found", message: "Password reset could not be completed." } };
    setBusyKey(null);
    if (result.ok) setCreated(result.data);
    else setCreateError(explain(result, "so no one-time code was made"));
  }, [api]);

  const changeGrant = useCallback(
    async (body: GrantRequest, grant: boolean) => {
      setBusyKey(`grant:${body.document_id}:${body.discipline}`);
      const r = grant ? await api.grant(body) : await api.revoke(body);
      setBusyKey(null);
      if (!r.ok) {
        setCreateError(explain(r, "so access was not changed"));
        return;
      }
      // Re-read rather than patch locally: a revoke takes effect on the next
      // request by contract, and the counts and warnings all move with it.
      await load();
    },
    [api, load],
  );

  const [accessDone, setAccessDone] = useState<string | null>(null);
  const [accessStill, setAccessStill] = useState<{ request: AccessChangeRequest; words: string } | null>(null);
  const changeAccess = useCallback(
    async (body: AccessChangeRequest) => {
      if (!api.changeAccess) return;
      setBusyKey("access");
      setAccessDone(null);
      setAccessStill(null);
      const r = await api.changeAccess(body);
      setBusyKey(null);
      if (!r.ok) {
        setAccessDone(explain(r, "so access was not changed"));
        return;
      }
      const more = r.data.changed - r.data.documents;
      setAccessDone(`${r.data.documents.toLocaleString()} ${r.data.documents === 1 ? "paper" : "papers"} ${r.data.open ? "opened" : "closed"}${more > 0 ? `, and ${more.toLocaleString()} parts of merged files with them` : ""}.`);
      const files = r.data.still_shown_in ?? [];
      if (files.length > 0) {
        const others = files.reduce((n, f) => n + (f.others ?? 0), 0);
        const inside = files.slice(0, 3).map((f) => `${f.papers.toLocaleString()} in "${f.filename}"`).join(", ");
        setAccessStill({
          request: { ...body, document_ids: files.map((f) => f.document_id) },
          words: `Some of these papers can still be read inside a merged file that is open: ${inside}${files.length > 3 ? ` and ${files.length - 3} more files` : ""}.${others > 0 ? ` Closing ${files.length === 1 ? "it" : "them"} also closes ${others.toLocaleString()} other ${others === 1 ? "paper" : "papers"} inside, for example technical queries.` : ""}`,
        });
      }
      await load();
    },
    [api, load],
  );
  const setTeams = useCallback(
    async (userId: string, teams: string[]) => {
      if (!api.setTeams) return;
      setBusyKey(`teams:${userId}`);
      const r = await api.setTeams(userId, teams);
      setBusyKey(null);
      if (!r.ok) {
        setCreateError(explain(r, "so the team was not changed"));
        return;
      }
      await load();
    },
    [api, load],
  );

  const setRights = useCallback(
    async (userId: string, rights: UserRights) => {
      if (!api.setRights) return;
      setBusyKey(`rights:${userId}`);
      const r = await api.setRights(userId, rights);
      setBusyKey(null);
      if (!r.ok) {
        setCreateError(explain(r, "so the rights were not changed"));
        return;
      }
      await load();
    },
    [api, load],
  );

  return (
    <AdminView
      users={users}
      usersFailure={usersFailure}
      disciplines={disciplines}
      disciplinesFailure={disciplinesFailure}
      documents={documents}
      documentsFailure={documentsFailure}
      created={created}
      createBusy={createBusy}
      createError={createError}
      onCreateUser={(body) => void createUser(body)}
      onDismissCreated={() => setCreated(null)}
      onDeactivateUser={(id) => void deactivateUser(id)}
      onResetPassword={(id) => void issuePasswordReset(id)}
      onGrant={(body) => void changeGrant(body, true)}
      onRevoke={(body) => void changeGrant(body, false)}
      onChangeAccess={(body) => void changeAccess(body)}
      accessDone={accessDone}
      accessStill={accessStill && { document_ids: accessStill.request.document_ids, words: accessStill.words, name: accessStill.request.discipline ? `the ${accessStill.request.discipline} team` : (users?.find((u) => u.user_id === accessStill.request.user_id)?.email ?? "this person"), close: () => void changeAccess(accessStill.request) }}
      contractPapersSection={<ContractPapersSection onChanged={() => void load()} />}
      onSetTeams={(id, teams) => void setTeams(id, teams)}
      onRetry={() => void load()}
      busyKey={busyKey}
      runningSection={<RunningSection />}
      companyStandardsSection={<CompanyStandardsSection client={api} />}
      databaseSection={owner ? <DatabaseSection client={api} /> : undefined}
      systemOwner={owner}
      onSetRights={owner ? (id, rights) => void setRights(id, rights) : undefined}
      reviewModelSection={owner ? <ReviewModelSection /> : undefined}
      qualitySection={<QualitySection />}
      libraryHealthSection={<LibraryHealthSection />}
      appHealthSection={<><ClaudeConnection isAdmin /><AppHealthSection isAdmin /></>}
      technicalQueryReviewersSection={<><TechnicalQueryReviewersSection users={users} /><ReplyApprovalModeSection /></>}
      checkMailSection={<><CheckMailSection /><CompanyLessonsSection /></>}
      projectFactsSection={<ProjectFactsSection />}
    />
  );
}
