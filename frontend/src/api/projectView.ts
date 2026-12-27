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

/** The still picture behind the sign-in page: the one address here that answers before sign-in. */
export const SIGN_IN_PICTURE = `${BASE}/project-view/sign-in-picture`;
