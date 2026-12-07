/**
 * "Read drawings as pictures" on one document's details (8 Dec 2026).
 *
 * Shows how many of the document's drawing pages are read as pictures, out of how many were found, and why the others are not read.
 * An administrator can start the reading; it goes one page at a time through the connected Claude app, never reads a page twice, and
 * gives way to anyone who is waiting for an answer. While it runs, the counts are asked for again every few seconds.
 * A count that could not be made says so (it is never shown as 0).
 */
import { useCallback, useEffect, useState } from "react";

import { drawingPicturesStatus, startDrawingPictures, type DrawingPicturesStatus } from "../api/drawingPictures";
import type { DocumentRecord } from "../types/api";
import { Button, Notice, Row, Small, Stack } from "./kit/Kit";

const EVERY_MS = 8000;

export function DrawingPicturesPanel({ doc, isAdmin }: { doc: DocumentRecord; isAdmin: boolean }) {
  const [status, setStatus] = useState<DrawingPicturesStatus | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const got = await drawingPicturesStatus(doc.id);
    if (got.ok) {
      setStatus(got.data);
      setProblem(null);
    } else {
      setProblem("The drawing pages could not be counted just now.");
    }
  }, [doc.id]);

  useEffect(() => {
    void load();
  }, [load]);

  const running = status?.running === true;
  useEffect(() => {
    if (!running) return undefined;
    const timer = window.setInterval(() => void load(), EVERY_MS);
    return () => window.clearInterval(timer);
  }, [running, load]);

  const start = async () => {
    setBusy(true);
    setMessage(null);
    const got = await startDrawingPictures(doc.id);
    setBusy(false);
    if (!got.ok) {
      setMessage(got.error.message || "The reading could not be started.");
      return;
    }
    setMessage(got.data.words);
    await load();
  };

  const found = status?.drawing_pages_found ?? null;
  return (
    <section aria-label="Drawing pages read as pictures">
      <Stack gap={3}>
        <h4 className="text-xs font-medium opacity-80">Drawing pages read as pictures</h4>
        {problem ? <Notice tone="warn">{problem}</Notice> : null}
        {status === null && !problem ? <Small>Counting the drawing pages...</Small> : null}
        {status !== null ? (
          <Stack gap={2}>
            <Small>{status.words}</Small>
            {found !== null && found > 0 ? (
              <Small>
                {`Read: ${status.read}. Not read: ${status.not_read}. Drawing pages found: ${found}.`}
              </Small>
            ) : null}
            {status.not_read_reasons.map((r) => (
              <Small key={r.reason}>{`${r.pages} not read: ${r.reason}`}</Small>
            ))}
            {status.pid_pages > 0 ? (
              <Small>{`Pages that are piping and instrument drawings: ${status.pid_pages}. With their items and connections read: ${status.pid_read}.`}</Small>
            ) : null}
            {!status.app_connected && status.can_start && !running ? (
              <Small>The Claude app is not connected, so nothing can be read until it is.</Small>
            ) : null}
            {running && !status.app_connected ? (
              <Small>Waiting for the Claude app. Reading starts when it is connected.</Small>
            ) : null}
            {running && status.app_connected ? (
              <Small>Reading now, one page at a time. The counts update by themselves.</Small>
            ) : null}
          </Stack>
        ) : null}
        {isAdmin && status?.can_start ? (
          <Row>
            <Button variant="secondary" disabled={busy || running} onClick={() => void start()}>
              Read drawings as pictures
            </Button>
          </Row>
        ) : null}
        {message ? <Notice tone="info">{message}</Notice> : null}
      </Stack>
    </section>
  );
}
