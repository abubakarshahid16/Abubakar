/**
 * "Open" beside a saved report's Download (owner, 17 Dec 2026: "I cannot open a generated report in the live app").
 *
 * `GET /api/reports/{id}/view` answers the HTML the report's PDF is drawn from, with the PDF's own CSS, behind the download's access
 * check. It is shown in a sandboxed frame: no script runs, and the report's styles stay inside it.
 */
import { useEffect, useState } from "react";
import { reports as reportsApi, type ReportView } from "../../api/review";
import { FullscreenDialog } from "../chat/FullscreenDialog";
import { Button, Row, Small } from "../kit/Kit";

type Load = { state: "loading" } | { state: "ready"; view: ReportView } | { state: "refused"; message: string };

/** The frame's whole page: the report's HTML and CSS, on white like the PDF. */
export function reportPage(view: ReportView): string {
  return `<!doctype html><html><head><meta charset="utf-8"><style>${view.css}\nbody{background:#fff;margin:0;padding:16px;max-width:820px}</style></head><body>${view.html}</body></html>`;
}

export function ReportViewer({ reportId, title, onClose, onDownload }: {
  reportId: string;
  title: string;
  onClose: () => void;
  /** the page's own download (it says what went wrong in its own words) */
  onDownload?: () => void;
}) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  useEffect(() => {
    let live = true;
    void reportsApi.view(reportId).then((r) => {
      if (!live) return;
      setLoad(r.ok ? { state: "ready", view: r.data } : { state: "refused", message: r.error.message });
    });
    return () => { live = false; };
  }, [reportId]);

  return (
    <FullscreenDialog title={title} onClose={onClose}>
      <div data-testid="report-viewer" className="mx-auto flex h-full max-w-4xl flex-col gap-3">
        {load.state === "loading" && <Small>Opening the report…</Small>}
        {load.state === "refused" && <p role="alert" data-testid="report-refused" className="text-sm text-danger-500">{load.message}</p>}
        {load.state === "ready" && (
          <>
            <Row gap={2}>
              {onDownload && <Button size="sm" variant="secondary" onClick={onDownload} data-testid="report-download">Download PDF</Button>}
              <Small>{load.view.recreated ? "The original PDF is missing. This copy uses the saved sources." : "Drawn from the same saved evidence as the PDF."}</Small>
            </Row>
            <iframe title={title} sandbox="" srcDoc={reportPage(load.view)} data-testid="report-frame"
              className="min-h-[70vh] w-full flex-1 rounded-[var(--radius-md)] border border-ink-700" />
          </>
        )}
      </div>
    </FullscreenDialog>
  );
}

/** An "Open" button and the viewer it opens, beside a report's Download. */
export function OpenReport({ reportId, title, onDownload, label = "Open", testId }: {
  reportId: string;
  title: string;
  onDownload?: () => void;
  label?: string;
  testId?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => setOpen(true)} data-testid={testId ?? "report-open"}>{label}</Button>
      {open && <ReportViewer reportId={reportId} title={title} onDownload={onDownload} onClose={() => setOpen(false)} />}
    </>
  );
}
