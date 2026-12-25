/** Is Claude connected to this computer (CLAUDE THROUGH MCP, owner, 30 Nov 2026)? A status chip with the server's one sentence, a
 *  "Connect Claude" button when it is not connected and a "Disconnect" link when it is. Asked again every 15 seconds while shown.
 *
 *  Nothing is drawn while the first answer is not in, when the answer cannot be read (never an error wall), or when Claude through
 *  this computer is switched off (the review then uses Claude the usual way). Being connected sends nothing.
 *
 *  DISCONNECT IS THE SYSTEM OWNER'S (`manages`, said by the server; owner, 25 Dec 2026); others may start it again when it stopped by
 *  itself (`may_connect`), never after the owner switched it off.
 *
 *  `isAdmin` false (15 Dec 2026, review A of #2259): the status is shown, the Connect / Disconnect buttons are not (the server refuses
 *  Disconnect to anyone but an administrator; chat shows the status to everyone). Undefined: shown, as the review screens decide. */
import { useCallback, useEffect, useRef, useState } from "react";

import { claudeConnection, type ClaudeConnection as Connection } from "../../api/claudeConnection";
import { Button, LinkButton, Row, Small, StatusChip } from "../kit/Kit";

export const POLL_MS = 15_000;

export function ClaudeConnection({ isAdmin, runId, whenAway = false }: { isAdmin?: boolean; runId?: string; /** draw it only while the AI is not connected: the menu says "connected" already */ whenAway?: boolean } = {}) {
  const controls = isAdmin !== false;
  const [seen, setSeen] = useState<Connection | null>(null);
  const [busy, setBusy] = useState(false);
  const live = useRef(true);

  const ask = useCallback(async () => {
    const r = await claudeConnection.get(runId);
    if (!live.current) return;
    setSeen(r.ok ? r.data : null);
  }, [runId]);

  useEffect(() => {
    live.current = true;
    void ask();
    const timer = setInterval(() => void ask(), POLL_MS);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [ask]);

  async function press(action: "connect" | "disconnect") {
    setBusy(true);
    const r = await claudeConnection[action]();
    if (!live.current) return;
    setBusy(false);
    if (r.ok) setSeen(r.data);
  }

  if (!seen || !seen.enabled || (whenAway && seen.connected)) return null;
  return (
    <div data-testid="claude-connection">
      <Row gap={2} label="The AI">
        <StatusChip word={seen.connected ? "Connected" : "Not connected"} />
        <Small>{seen.words}</Small>
        {!controls || !(seen.connected ? seen.manages : seen.may_connect) ? null : seen.connected ? (
          <LinkButton tone="action" size="sm" disabled={busy} onClick={() => void press("disconnect")}>Disconnect</LinkButton>
        ) : (
          <Button variant="secondary" size="sm" disabled={busy} onClick={() => void press("connect")}>Connect the AI</Button>
        )}
      </Row>
      {typeof seen.engine_words === "string" && seen.engine_words ? (
        <Small>{`AI steps: ${seen.engine_words}`}</Small>
      ) : null}
      {typeof seen.waiting_words === "string" && seen.waiting_words ? <Small>{seen.waiting_words}</Small> : null}
      {typeof seen.place_words === "string" && seen.place_words ? <Small>{seen.place_words}</Small> : null}
    </div>
  );
}
