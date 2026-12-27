/**
 * THE PROJECT IN 3D (owner, 27 Dec 2026), opened from the Dashboard (`/dashboard/3d`). The visual was made outside the app: it runs in a closed
 * frame (`ClosedFrame`) that has no part in the sign-in and cannot read a record. It looks real, so the line that says what it is always
 * stands above it. An administrator says here who else may open it.
 */
import { useEffect, useState } from "react";

import { letOpen, projectView, projectViewPage, type ProjectViewState } from "../api/projectView";
import { Button, CheckField, Fold, Notice, PageHeader, Small, Stack } from "../components/kit/Kit";
import { useProjectName } from "../hooks/useProjectName";
import { ClosedFrame } from "../components/kit/KitManager";

export const WHAT_IT_IS = "Concept picture. Not the approved layout, not to scale, not progress.";

export function ProjectView({ onBack }: { onBack: () => void }) {
  const name = useProjectName();
  const [page, setPage] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [state, setState] = useState<ProjectViewState | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  useEffect(() => {
    let here = true;
    void projectViewPage().then((r) => { if (!here) return; if (r.ok) setPage(r.data); else setFailed(true); });
    void projectView().then((r) => { if (here && r.ok) setState(r.data); });
    return () => { here = false; };
  }, []);
  const tick = async (id: string, allowed: boolean) => {
    setRefused(null); setSaving(id);
    const r = await letOpen(id, allowed);
    setSaving(null);
    if (r.ok) setState(r.data); else setRefused(r.error.message);
  };
  const back = <Button onClick={onBack}>Back to the Dashboard</Button>;
  return (
    <Stack gap={4}>
      <PageHeader title={`${name ?? "The project"} in 3D`} lead="Drag to turn, scroll to zoom, press a place to read about it." actions={back} />
      {failed ? <Notice tone="problem" title="The 3D view could not be opened">It is not on this computer, or an administrator has not opened it for you.</Notice> : (
        <>
          <Notice tone="warn" title={WHAT_IT_IS}>For what is built, late or approved, use the app’s own pages.</Notice>
          {page === null ? <div role="status"><Small>Loading the 3D view.</Small></div> : <ClosedFrame title={`The project in 3D. ${WHAT_IT_IS}`} page={page} />}
        </>
      )}
      {state?.may_set ? (
        <Fold title="Who may open the 3D view" testId="project-3d-people">
          <Stack gap={2}>
            <Small>Administrators always can. Tick the other people who may see it.</Small>
            {state.people.map((p) => <CheckField key={p.id} id={`view-3d-${p.id}`} label={p.name} checked={p.allowed} disabled={saving !== null} onChange={(e) => void tick(p.id, e.target.checked)} />)}
            {state.people.length === 0 ? <Small>There are no other accounts yet.</Small> : null}
            {refused ? <Notice tone="problem" title="Not saved">{refused}</Notice> : null}
          </Stack>
        </Fold>
      ) : null}
    </Stack>
  );
}
