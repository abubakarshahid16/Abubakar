import { useCallback, useState } from "react";

import { management } from "../api/client";
import { DashboardBrief } from "../components/dashboard/DashboardBrief";
import type { Target } from "../components/dashboard/needsYou";
import { Button, ButtonLink } from "../components/kit/Kit";
import type { Connection } from "../components/Shell";
import { DisconnectedState } from "../components/states";
import { usePoll } from "../hooks/usePoll";
import { NEW_LOOK } from "../look";
import type { ManagementSummary } from "../types/api";
import { ClassicDashboard } from "./ClassicDashboard";

export function DashboardView({
  connection,
  onRetryConnection,
  onOpenReview,
  onOpenDocuments,
  onOpenDeliverables,
  onOpenTarget,
  isAdmin = false,
}: {
  connection: Connection;
  onRetryConnection: () => void;
  /** Rule 10's primary workflow: the Dashboard's one button leads here. */
  onOpenReview?: (runId?: string) => void;
  onOpenDocuments?: () => void;
  /** The app's router, not a `#deliverables` hash the router never reads. */
  onOpenDeliverables?: () => void;
  /** Open a page at one item or one list ("/technicalQueries?show=overdue"): what the first screen's lists and buttons lead to. */
  onOpenTarget?: (to: Target) => void;
  /** An administrator reads the figures of the whole project; anybody else is told they cover only their own papers. */
  isAdmin?: boolean;
}) {
  const [delivery, setDelivery] = useState<ManagementSummary | null | undefined>(undefined);
  const loadDelivery = useCallback(async () => {
    const r = await management.summary();
    setDelivery(r.ok ? r.data : null);
  }, []);
  // #1070: the shared poller: once a minute, nothing while the tab is hidden, a fresh look when it is shown again
  usePoll(useCallback(() => { void loadDelivery(); }, [loadDelivery]), false);

  // the shell already knows the backend is gone, so say so at once rather than waiting for this screen's own request to time out
  if (connection.state === "offline") return <DisconnectedState onRetry={onRetryConnection} />;
  if (!NEW_LOOK) return <ClassicDashboard {...{ delivery, onRetryConnection, onOpenReview, onOpenDocuments, onOpenDeliverables, isAdmin }} />;
  return (
    <div className="aurora-field">
      <div aria-hidden className="aurora-a" />
      <div aria-hidden className="aurora-b" />
      <DashboardBrief delivery={delivery} isAdmin={isAdmin} onRetry={() => void loadDelivery()} onOpen={onOpenTarget ?? (() => undefined)}
        actions={<>
          {onOpenReview ? <Button onClick={() => onOpenReview()}>Start a review</Button> : null}
          <ButtonLink href="/api/management/report" download="management-report.pdf" data-testid="download-management-report"
            title="Team copy: AI, to be checked. Counts only documents you can open.">Download report (PDF)</ButtonLink>
        </>} />
    </div>
  );
}
