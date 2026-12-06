import type { Message } from "../../types/api";
import type { PickedDocument } from "./DocumentPicker";

/** The papers the conversation's LAST answer was asked with ("@ a document"), picked again when it is reopened (owner's live test,
 *  7 Dec 2026: a follow-up lost its one-paper pick): a follow-up keeps that scope, shown above the composer, unless the reader
 *  removes it. A last answer asked with none, or withheld (a revoked grant), picks none. */
export function lastPicked(messages: readonly Message[]): PickedDocument[] {
  const last = [...messages].reverse().find((m) => m.role === "assistant");
  return (last?.picked ?? []).map((p) => ({ id: p.document_id, name: p.name }));
}
