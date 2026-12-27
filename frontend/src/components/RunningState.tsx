/**
 * A STOPPED JOB IS SAID ON THE SCREEN (owner, 27 Dec 2026). The pages went on working while mail reading or reply writing stood still, and
 * nobody was told. For an administrator: one line at the foot of the menu, only when something needs a look, and the whole state in
 * Administration. A state that could not be read says so; it never reads as "all is well".
 */
import { useEffect, useState } from "react";

import { loadRunning, type Running } from "../api/running";
import { formatWhen } from "../format/when";
import { tabHidden } from "../hooks/usePoll";
import { Card, Notice, Small, Stack } from "./kit/Kit";
import { NavLink } from "./NavLink";

export const LOOK_EVERY_MS = 60_000;

function useRunning(on: boolean, load: typeof loadRunning) {
  const [seen, setSeen] = useState<{ running: Running | null; failure: string | null } | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    const ask = () => { if (!tabHidden()) void load().then((r) => { if (live) setSeen(r.ok ? { running: r.data, failure: null } : { running: null, failure: r.error.message }); }); };
    ask();
    const timer = window.setInterval(ask, LOOK_EVERY_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [on, load]);
  return seen;
}

/** The menu's foot: silent while all is well, and while the state is not known (the connection line says when the app is away). */
export function RunningLine({ on, load = loadRunning }: { on: boolean; load?: typeof loadRunning }) {
  const count = useRunning(on, load)?.running?.problems.length ?? 0;
  if (!on || count === 0) return null;
  return (
    <p role="status" className="text-xs font-semibold text-warn-500">
      <NavLink view="admin" className="underline">{count === 1 ? "1 thing in the app needs a look" : `${count} things in the app need a look`}</NavLink>
    </p>
  );
}

export function RunningSection({ load = loadRunning }: { load?: typeof loadRunning }) {
  const seen = useRunning(true, load);
  if (seen === null) return null;
  const { running, failure } = seen;
  return (
    <Card title="Is everything running">
      <Stack gap={3}>
        {!running ? <Notice tone="problem" title="This could not be looked at">{failure}</Notice> : (<>
          {running.problems.length === 0
            ? <p>Yes. Every background job is at work: the mailbox, the replies, the papers and the reviews.</p>
            : <Notice tone="warn" title="Something needs a look"><ul>{running.problems.map((p) => <li key={p}>{p}</li>)}</ul></Notice>}
          {running.started_again.map((s) => <Small key={s.what}>{s.what}: had stopped and was started again by itself{s.times > 1 ? `, ${s.times} times in the last hour` : ""}. Last: {formatWhen(s.last)}.</Small>)}
          <Small>{running.backup}{running.backup_at ? ` ${formatWhen(running.backup_at)}.` : ""}</Small>
        </>)}
      </Stack>
    </Card>
  );
}
