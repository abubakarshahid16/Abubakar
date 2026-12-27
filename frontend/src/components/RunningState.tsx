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
import { Waiting } from "./kit/KitWaiting";
import { NavLink } from "./NavLink";

export const LOOK_EVERY_MS = 60_000;

function useRunning(on: boolean, load: typeof loadRunning) {
  const [seen, setSeen] = useState<{ running: Running | null; failure: string | null; last: Running | null } | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    let newest = 0;
    const ask = () => {
      if (tabHidden()) return;
      const mine = ++newest; // a late answer never stands over a newer one
      void load().then((r) => {
        if (live && mine === newest) setSeen((was) => (r.ok ? { running: r.data, failure: null, last: r.data } : { running: null, failure: r.error.message, last: was?.last ?? null }));
      });
    };
    ask();
    const timer = window.setInterval(ask, LOOK_EVERY_MS);
    document.addEventListener("visibilitychange", ask);
    return () => { live = false; window.clearInterval(timer); document.removeEventListener("visibilitychange", ask); };
  }, [on, load]);
  return seen;
}

/** The menu's foot: silent while all is well. What was last known stays when one question fails. The empty line stands ready, so a screen
 * reader says the words when they come. */
export function RunningLine({ on, load = loadRunning }: { on: boolean; load?: typeof loadRunning }) {
  const count = useRunning(on, load)?.last?.problems.length ?? 0;
  if (!on) return null;
  return (
    <p aria-live="polite" className="text-xs font-semibold text-warn-500">
      {count > 0 ? <NavLink view="admin" className="underline">{count === 1 ? "1 thing in the app needs a look" : `${count} things in the app need a look`}</NavLink> : null}
    </p>
  );
}

export function RunningSection({ load = loadRunning }: { load?: typeof loadRunning }) {
  const seen = useRunning(true, load);
  if (seen === null) return <Card title="Is everything running"><Waiting label="Looking at the app" rows={1} /></Card>;
  const { running, failure } = seen;
  return (
    <Card title="Is everything running">
      <Stack gap={3}>
        {!running ? <Notice tone="problem" title="This could not be looked at">{failure}</Notice> : (<>
          {running.problems.length === 0
            ? <p>Yes. No problem was found with the mailbox, the replies, the papers or the reviews.</p>
            : <Notice tone="warn" title="Something needs a look"><ul>{running.problems.map((p) => <li key={p}>{p}</li>)}</ul></Notice>}
          {running.started_again.map((s) => <Small key={s.what}>{s.what}: had stopped and was started again by itself{s.times > 1 ? `, ${s.times} times in the last hour` : ""}. Last: {formatWhen(s.last)}.</Small>)}
          <Small>{running.backup}{running.backup_at ? ` ${formatWhen(running.backup_at)}.` : ""}</Small>
        </>)}
      </Stack>
    </Card>
  );
}
