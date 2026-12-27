/** What corrected TQ, CFC and letter replies teach the app (`/api/company-lessons`), administrators only. A server without it answers 404. */
import { request, type ShapeCheck } from "./client";

export interface CompanyLesson {
  source: "query" | "letter"; source_id: string; version: number; name: string; asks: string;
  /** The app's text before a person changed it; null: it was not kept. */ ours: string | null;
  theirs: string; reason: string | null; at: string;
  state: "waits" | "checking" | "in use" | "to check" | "not used"; why: string | null;
  /** In use, but not given now, and why. */ idle?: string | null;
  /** The papers behind it are not all recorded. */ not_all?: string | null;
  /** An administrator read the clause and decided. */ settled: boolean;
  clauses: Array<{ document_id: string; page: number; paper: string; quote: string }>;
  own_case: string | null;
}
export interface CompanyLessons {
  on: boolean; /** Why nothing is listed. */ missing: string | null;
  /** Questions kept for a fair test. */ kept_out: number;
  /** Approved as the app wrote them. */ unchanged: number;
  /** They rest on a paper this reader may not open, or their papers are not all known. */ hidden: number;
  lessons: CompanyLesson[];
}
export type LessonWish = "use" | "settle" | "leave";

const isLessons: ShapeCheck = (b) => { const l = b as CompanyLessons | null; return !!l && typeof l === "object" && typeof l.on === "boolean" && Array.isArray(l.lessons) && l.lessons.every((x) => !!x && typeof x.name === "string" && typeof x.theirs === "string" && Array.isArray(x.clauses)); };

export const readCompanyLessons = () => request<CompanyLessons>("/company-lessons", undefined, isLessons);
export const decideCompanyLesson = (l: Pick<CompanyLesson, "source" | "source_id" | "version">, wish: LessonWish) =>
  request<CompanyLessons>("/company-lessons", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: l.source, source_id: l.source_id, version: l.version, wish }) }, isLessons);
