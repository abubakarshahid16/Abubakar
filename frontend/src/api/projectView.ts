/** The project in 3D (`/api/project-view`): a concept picture kept on the app's own computer. A server without it answers `open: false`. */
import { BASE, failureOf, markSession, request, type Result, type ShapeCheck } from "./core";

export interface ProjectViewState {
  open: boolean;
  /** May this reader say who else opens it. */ may_set: boolean;
  /** For an administrator: every other account, and whether it may open the view. */ people: Array<{ id: string; name: string; allowed: boolean }>;
}

const isState: ShapeCheck = (b) => { const s = b as ProjectViewState | null; return !!s && typeof s.open === "boolean" && Array.isArray(s.people); };

export const projectView = () => request<ProjectViewState>("/project-view", undefined, isState);
export const letOpen = (id: string, allowed: boolean) =>
  request<ProjectViewState>(`/project-view/people/${encodeURIComponent(id)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ allowed }) }, isState);

/** The visual itself, as text for the closed frame. */
export async function projectViewPage(): Promise<Result<string>> {
  try {
    const headers = new Headers();
    markSession(headers);
    const response = await fetch(`${BASE}/project-view/page`, { headers });
    return response.ok ? { ok: true, data: await response.text() } : failureOf(response);
  } catch {
    return { ok: false, disconnected: true, error: { code: "internal", message: "The app could not be reached." } };
  }
}

/** The project's name as the app's own computer holds it (never in this code: the repository is public); null: none. Answers before sign-in. */
export async function projectName(): Promise<string | null> {
  const r = await request<{ name: string | null }>("/project-view/name", undefined, (b) => typeof b === "object" && b !== null && "name" in b);
  return r.ok ? r.data.name : null;
}

/** The still picture of the Dashboard card: only for who may open the view. */
export const CARD_PICTURE = `${BASE}/project-view/card-picture`;

/** The short silent film over both pictures; an empty answer where this computer holds none. Answers before sign-in. */
export const PROJECT_FILM = `${BASE}/project-view/film`;

/** The still picture behind the sign-in page. Answers before sign-in, like the name. */
export const SIGN_IN_PICTURE = `${BASE}/project-view/sign-in-picture`;
