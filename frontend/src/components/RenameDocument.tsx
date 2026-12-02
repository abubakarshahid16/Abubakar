/**
 * Correct the name SHOWN for a document (WP011; owner, 2 Dec 2026).
 *
 * Display only: the document's identity, search index, access, citations and review history do not change. Every rename is
 * kept, with who made it and when, and the old name stays in the list below. Undo is just another rename. The server decides
 * who may do this; a person without the permission is told in plain words.
 */
import { useCallback, useEffect, useState } from "react";

import { api } from "../api/client";
import { formatWhen } from "../format/when";
import type { DocumentNameChange, DocumentRecord } from "../types/api";
import { Button, Notice, Row, Small, Stack, TextField } from "./kit/Kit";

export function RenameDocument({ doc, onRenamed }: { doc: DocumentRecord; onRenamed?: (name: string) => void }) {
  const [name, setName] = useState(doc.filename);
  const [history, setHistory] = useState<DocumentNameChange[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadHistory = useCallback(async () => {
    const result = await api.documentNameHistory(doc.id);
    if (result.ok) setHistory(result.data.history);
  }, [doc.id]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const save = async () => {
    setBusy(true);
    setMessage(null);
    const result = await api.renameDocument(doc.id, name);
    setBusy(false);
    if (!result.ok) {
      setMessage(result.error.message || "The name could not be changed.");
      return;
    }
    setName(result.data.name);
    setMessage(result.data.changed ? "The name is changed. The old name is kept in the list below." : "That is already the name shown.");
    if (result.data.changed) onRenamed?.(result.data.name);
    await loadHistory();
  };

  return (
    <section aria-label="Rename this document">
      <Stack gap={3}>
        <h4 className="text-xs font-medium opacity-80">Name shown for this document</h4>
        <TextField
          id={`rename-${doc.id}`}
          label="Name"
          hint="Only the name people see changes. The document, its search and who may read it stay as they are."
          value={name}
          maxLength={150}
          onChange={(event) => setName(event.target.value)}
        />
        <Row>
          <Button variant="secondary" disabled={busy || !name.trim() || name === doc.filename} onClick={() => void save()}>
            Rename
          </Button>
        </Row>
        {message ? <Notice tone="info">{message}</Notice> : null}
        {history.length > 0 ? (
          <Stack gap={2} label="Earlier names">
            {history.map((change, index) => (
              <Small key={index}>
                {`Renamed${change.renamed_by_name ? ` by ${change.renamed_by_name}` : ""} on ${formatWhen(change.renamed_at)}; was: ${change.old_name}`}
              </Small>
            ))}
          </Stack>
        ) : null}
      </Stack>
    </section>
  );
}
