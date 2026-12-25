/** Where a press on a kind of work, or on one piece of it, leads; and the days beside them in few words. */
import type { WorkItem, WorkKind } from "../../api/dashboardWork";
import { dayParts, type Target } from "./needsYou";

export const shortDay = (day: string) => { const p = dayParts(day.slice(0, 10)); return `${p.date} ${p.month.slice(0, 3)}`; };
export const longDay = (day: string) => { const p = dayParts(day.slice(0, 10)); return `${p.name} ${p.date} ${p.month}`; };
export const openKind = (k: WorkKind, search?: string): Target => (typeof k.answer_wanted === "number" ? { view: "technicalQueries", search: search?.includes("show=overdue") ? "?kind=LETTER&show=overdue" : "?kind=LETTER" } : { view: k.page, search: search ?? k.search ?? (k.page === "review" ? `?of=${k.id}` : undefined) });
export const openItem = (k: WorkKind, i: WorkItem): Target => (k.page === "deliverables" ? { view: "deliverables" } : k.page === "documents" ? { view: "documents", search: `?open=${encodeURIComponent(i.id)}` }
  : k.page === "review" && !i.reviewed_run ? { view: "review", search: `?document=${encodeURIComponent(i.document_id ?? i.id)}` } : { view: k.page, id: i.id });
