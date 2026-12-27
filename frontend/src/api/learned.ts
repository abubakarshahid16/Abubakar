/** What the assistant learned from people (`/api/assistant/lessons`): corrections with their state, and how this reader likes answers. A server without it answers 404. */
import { request, type ShapeCheck } from "./client";

export interface Lesson {
  id: number; /** What was asked, and what the person says is right. */ question: string; said: string;
  /** Used for later answers; waiting for an administrator; not used any more. */ state: "in use" | "waits" | "taken back";
  by: string | null; mine: boolean; at: string; changed_at: string | null;
}
export interface Learned { on: boolean; /** May this reader put a correction in use. */ may_approve: boolean; way: string; lessons: Lesson[] }

const isLearned: ShapeCheck = (b) => { const l = b as Learned | null; return !!l && typeof l === "object" && typeof l.way === "string" && Array.isArray(l.lessons) && l.lessons.every((x) => !!x && typeof x.id === "number" && typeof x.said === "string"); };
const send = (path: string, method: string, body: unknown) => request<Learned>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, isLearned);

export const readLearned = () => request<Learned>("/assistant/lessons", undefined, isLearned);
export const correctAnswer = (message_id: string, said: string) => send("/assistant/lessons", "POST", { message_id, said });
export const changeLesson = (id: number, state: "in use" | "taken back") => send(`/assistant/lessons/${id}`, "PUT", { state });
export const setWay = (said: string) => send("/assistant/way", "PUT", { said });
