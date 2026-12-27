/** Speech for the question box (`/api/assistant/voice`): read by this computer's own tool, kept nowhere. A server without it answers 404 or no language. */
import { request, type ShapeCheck } from "./client";

const isVoice: ShapeCheck = (b) => Array.isArray((b as { languages?: unknown } | null)?.languages);
const isHeard: ShapeCheck = (b) => typeof (b as { text?: unknown } | null)?.text === "string";

export const readVoice = () => request<{ languages: string[] }>("/assistant/voice", undefined, isVoice);
export const heard = (sound: Blob, language: string) =>
  request<{ text: string }>(`/assistant/voice?language=${encodeURIComponent(language)}`, { method: "POST", headers: { "Content-Type": "audio/wav" }, body: sound }, isHeard);
