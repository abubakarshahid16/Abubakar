/**
 * Standards the reviews need but the library does not hold - API, ASME, ASTM,
 * ISO, IEC, NFPA, NACE, NORSOK and the client's own - each with where to
 * obtain it and whether it has been asked for.
 *
 * WHAT IT REFUSES TO DO:
 *  - Download anything. Every one of these is sold under licence; the link is
 *    the publisher's own catalogue page (no search query, so nothing from a
 *    document is sent when it is followed). A company standard has no link:
 *    it comes from the client's standards custodian.
 *  - Say "requested" for a standard nobody recorded. MISSING_LOCALLY is the
 *    default; REQUESTED shows who recorded it and when.
 */
import { SectionFold } from "../look/LookParts";
import { NEW_LOOK } from "../../look";
import { useCallback, useEffect, useState } from "react";

import { api } from "../../api/client";
import { Button } from "../kit/Kit";
import { ErrorState, Spinner } from "../states";
import type { ApiError, MissingStandard } from "../../types/api";

type Load =
  | { state: "loading" }
  | { state: "error"; error: ApiError }
  | { state: "ready"; rows: MissingStandard[] };

const STATUS_LABEL: Record<string, string> = {
  MISSING_LOCALLY: "Missing",
  REQUESTED: "Requested",
  OBTAINED: "Received",
};

/** The buying list in its useful order: the standard most papers cite comes first, those already asked for last. */
export const mostCited = (rows: readonly MissingStandard[]) =>
  [...rows].sort((a, b) => Number(a.status !== "MISSING_LOCALLY") - Number(b.status !== "MISSING_LOCALLY") || b.cited_by.length - a.cited_by.length || (a.identifier < b.identifier ? -1 : 1));

/** Said while the list is made: the first reading of a paper after it arrived, or after an update of the reader, takes time. */
export const READING_CITED = "Reading which standards our papers cite. This can take a few minutes after the app was restarted; the rest of the app can be used meanwhile";

export function MissingStandards({ open = false }: {
  /** The reader came for this list: it stands open. */
  open?: boolean;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const result = await api.missingStandards();
    if (result.ok) setLoad({ state: "ready", rows: result.data });
    else setLoad({ state: "error", error: result.error });
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const markRequested = async (identifier: string) => {
    setBusy(identifier);
    setFailure(null);
    const result = await api.requestMissingStandard(identifier, null);
    setBusy(null);
    if (!result.ok) {
      setFailure(result.error.message || "Your request was not saved. Nothing changed. Try again.");
      return;
    }
    await refresh();
  };

  if (load.state === "loading") return <Spinner label={READING_CITED} />;
  if (load.state === "error") {
    return <ErrorState error={load.error} onRetry={() => void refresh()} />;
  }

  return (
    <section aria-labelledby="missing-standards" className="flex flex-col gap-2">
      <SectionFold on={NEW_LOOK} open={open} heading={
        <h3 id="missing-standards" className="text-sm font-medium">
          Standards cited but not in the library ({load.rows.length.toLocaleString("en-US")})
        </h3>
      }>
      <p className="text-xs opacity-70">
        Documents and standards you can read cite these. The app downloads
        nothing. Each is sold under licence: get a copy the usual way, then
        upload it here. The most cited come first. Each line is a name as a
        paper writes it: one standard can stand here under two spellings, or
        be a wrong reading.
      </p>
      {failure && <p role="alert" className="text-xs text-red-400">{failure}</p>}
      {load.rows.length === 0 ? (
        <p className="text-xs opacity-70">Every cited standard is in the library.</p>
      ) : (
        <div className="relative overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr>
              <th scope="col">Standard</th>
              <th scope="col">Cited by</th>
              <th scope="col">Where to get it</th>
              <th scope="col">Status</th>
              <th scope="col"><span className="sr-only">Action</span></th>
            </tr>
          </thead>
          <tbody>
            {mostCited(load.rows).map((row) => (
              <tr key={row.identifier}>
                <td>{row.identifier}</td>
                <td>{row.cited_by.length}</td>
                <td>
                  {row.obtain.url ? (
                    <a href={row.obtain.url} target="_blank" rel="noopener noreferrer"
                       className="underline">
                      {row.obtain.publisher}
                    </a>
                  ) : (
                    <span>{row.obtain.note}</span>
                  )}
                </td>
                <td>
                  {STATUS_LABEL[row.status] ?? row.status}
                  {row.status === "REQUESTED" && row.requested_by && (
                    <span className="opacity-70"> by {row.requested_by}</span>
                  )}
                </td>
                <td>
                  {row.status === "MISSING_LOCALLY" && (
                    <Button size="sm" disabled={busy === row.identifier} onClick={() => void markRequested(row.identifier)}>Mark requested</Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
      </SectionFold>
    </section>
  );
}
