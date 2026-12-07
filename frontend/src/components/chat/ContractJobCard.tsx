/**
 * A whole-contract investigation running in the BACKGROUND (`chat_contract_jobs`): its stored progress ("Contract documents: batch 3 of
 * 16; documents investigated 18 of 91") read from the job, not from the page, so a refresh or a return later finds it where it is. Stop
 * ends the job (what it had done is kept and said in the answer). When the job ends, the chat reloads and the finished answer takes
 * this message's place. A message whose job belongs to an earlier request ("already") only shows that job's progress.
 */
import { useEffect, useRef, useState } from "react";

import { api } from "../../api/client";
import type { ContractJobStatus } from "../../types/api";
import { Button, Notice } from "../kit/Kit";

const POLL_MS = 3000;
const ENDED = new Set(["done", "failed", "cancelled"]);

export function ContractJobCard({ jobId, mirror, onFinished }: { jobId: string; mirror?: boolean; onFinished?: () => void }) {
  const [job, setJob] = useState<ContractJobStatus | null>(null);
  const [stopping, setStopping] = useState(false);
  const [missing, setMissing] = useState(false);
  const told = useRef(false);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      const r = await api.contractJob(jobId);
      if (!live) return;
      if (!r.ok) {
        setMissing(true);
        return;
      }
      setJob(r.data);
      if (ENDED.has(r.data.state)) {
        if (!mirror && !told.current) {
          told.current = true;
          onFinished?.();
        }
        return;
      }
      timer = setTimeout(() => void tick(), POLL_MS);
    };
    void tick();
    return () => {
      live = false;
      if (timer) clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, mirror]);

  if (missing) return <Notice tone="info">This investigation is no longer on this computer.</Notice>;
  const ended = job ? ENDED.has(job.state) : false;
  const label = job?.label || "queued";
  return (
    <div data-testid="contract-job" className="mt-3">
      <Notice tone="info">
        <span data-testid="contract-job-label">{ended ? (mirror ? "That investigation has finished." : "Finished.") : label}</span>
        {!ended && job && job.documents_total > 0 && (
          <span data-testid="contract-job-count"> · {job.documents_investigated} of {job.documents_total} contract documents investigated</span>
        )}
      </Notice>
      {!ended && (
        <div className="mt-2">
          <Button
            variant="secondary"
            disabled={stopping}
            onClick={async () => {
              setStopping(true);
              await api.cancelContractJob(jobId);
            }}
          >
            {stopping ? "Stopping..." : "Stop"}
          </Button>
        </div>
      )}
    </div>
  );
}
