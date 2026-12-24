"""Mutations of the frontend screen audit (2026-09-30): routing, review runs,
Standards Library tabs, the Dashboard's review block and labels, Deliverables,
provenance wording, and a 401 on every transport.

Each entry puts back the defect the audit found; the named vitest test must
fail on it. Ids M1500-M1519.
"""

from __future__ import annotations

from ._base import FRONTEND_SRC, Mutation

_ROUTING = FRONTEND_SRC / "routing.ts"
_STD = FRONTEND_SRC / "views" / "StandardsView.tsx"
_PANEL = FRONTEND_SRC / "components" / "review" / "ReviewDashboardPanel.tsx"
_DELIV = FRONTEND_SRC / "views" / "DeliverablesView.tsx"
_DASH = FRONTEND_SRC / "views" / "ClassicDashboard.tsx"
#: The app's own figures stand on the Administration page since 24 Dec 2026; the classic Dashboard draws the same part.
_HEALTH = FRONTEND_SRC / "views" / "AppHealth.tsx"
_PROV = FRONTEND_SRC / "components" / "chat" / "Provenance.tsx"
_CLIENT = FRONTEND_SRC / "api" / "client.ts"
#: Order 79b split client.ts: the page-image code now lives in core.ts, the CRS
#: workbook download in review.ts.
_CORE = FRONTEND_SRC / "api" / "core.ts"
_REVIEW = FRONTEND_SRC / "api" / "review.ts"
_UPLOADER = FRONTEND_SRC / "components" / "Uploader.tsx"
#: The one-file upload, moved out of Uploader.tsx so the first screen does not carry the large-upload code (#2052).
_UPLOAD_ONE = FRONTEND_SRC / "components" / "uploadOne.ts"

_T_ROUTING = "src/routing.test.ts"
_T_STD = "src/views/StandardsView.test.tsx"
_T_PANEL = "src/components/review/ReviewDashboardPanel.test.tsx"
_T_DELIV = "src/views/DeliverablesView.test.tsx"
_T_DASH = "src/views/DashboardView.test.tsx"
_T_PROV = "src/components/chat/Provenance.unknown.test.ts"
_T_CLIENT = "src/api/client.pageImage.test.ts"
_T_UPLOADER = "src/components/Uploader.auth.test.tsx"

MUTATIONS: tuple[Mutation, ...] = (
    Mutation(id="M1500", phase=1500, runner="vitest",
             description="the route allow-list is a hand-kept list that omits standards",
             path=_ROUTING,
             anchor="  if (!isRoutableView(view)) {",
             replacement='  if (!["dashboard", "documents", "chat", "analysis", "reports", '
                         '"deliverables", "ingestion", "admin", "review"].includes(view)) {',
             target=_T_ROUTING, keyword="every navigation entry survives a refresh",
             tags=("ui",)),
    Mutation(id="M1505", phase=1505, runner="vitest",
             description="the requirements tab spins forever when its list fails",
             path=_STD,
             anchor="    return loadError !== null\n"
                    '      ? <TabLoadError what="requirements" message={loadError} />\n'
                    "      : <Spinner />;",
             replacement="    return <Spinner />;",
             target=_T_STD, keyword="requirements load failure",
             tags=("honesty", "ui")),
    Mutation(id="M1506", phase=1506, runner="vitest",
             description="the revisions tab spins forever when its list fails",
             path=_STD,
             anchor="    return loadError !== null\n"
                    '      ? <TabLoadError what="revisions" message={loadError} />\n'
                    "      : <Spinner />;",
             replacement="    return <Spinner />;",
             target=_T_STD, keyword="revisions load failure",
             tags=("honesty", "ui")),
    Mutation(id="M1507", phase=1507, runner="vitest",
             description="the Dashboard review block vanishes, button and all, when its figures fail",
             path=_PANEL,
             anchor="  if (!data && loadError === null) return null;",
             replacement="  if (!data) return null;",
             target=_T_PANEL, keyword="says the figures failed",
             tags=("honesty", "ui")),
    Mutation(id="M1508", phase=1508, runner="vitest",
             description="a failed submittal list shows as an empty picker",
             path=_PANEL,
             anchor="            {submittalsError !== null && (",
             replacement="            {false && (",
             target=_T_PANEL, keyword="submittal list failed",
             tags=("honesty", "ui")),
    Mutation(id="M1509", phase=1509, runner="vitest",
             description="the review block's counts state no boundary",
             path=_PANEL,
             anchor="        These review counts cover only the documents you can open.\n",
             replacement="",
             target=_T_PANEL, keyword="cover only the documents the reader can open",
             tags=("honesty", "ui")),
    Mutation(id="M1510", phase=1510, runner="vitest",
             description="the recent reviews table prints the raw database status",
             path=_PANEL,
             anchor=": rowStatus(run)}",
             replacement=": run.status}",
             target=_T_PANEL, keyword="status in plain words",
             tags=("ui",)),
    Mutation(id="M1511", phase=1511, runner="vitest",
             description="a failed WBS register also says nothing is registered",
             path=_DELIV,
             anchor=': !registerLoaded ? <p className="px-4 py-3 text-sm text-slateish-400">',
             replacement=': false ? <p className="px-4 py-3 text-sm text-slateish-400">',
             target=_T_DELIV, keyword="never that nothing is registered",
             tags=("honesty", "ui")),
    Mutation(id="M1512", phase=1512, runner="vitest",
             description="two Dashboard tiles are both called Needs attention",
             path=_HEALTH,
             anchor='          label="System warnings"',
             replacement='          label="Needs attention"',
             target=_T_DASH, keyword="warnings tile for what it counts",
             tags=("honesty", "ui")),
    Mutation(id="M1513", phase=1513, runner="vitest",
             description="the corpus-wide banner claims the scope-limited review counts too",
             path=_HEALTH,
             anchor="              them because you hold the admin capability. The AI Submittal\n"
                    "              Review counts are not library-wide: they cover only the\n"
                    "              documents you can open, and say so on their own block.",
             replacement="              them because you hold the admin capability.",
             target=_T_DASH, keyword="scope-limited review counts",
             tags=("honesty", "ui")),
    Mutation(id="M1514", phase=1514, runner="vitest",
             description="Open deliverables goes nowhere",
             path=_DASH,
             # the classic Dashboard's link is the kit link since 27 Nov 2026 (a link stays a link); its click is what this removes
             anchor='onClick={onOpenDeliverables}>Open deliverables</LinkButton>',
             replacement='>Open deliverables</LinkButton>',
             target=_T_DASH, keyword="dead hash link",
             tags=("ui",)),
    Mutation(id="M1515", phase=1515, runner="vitest",
             description="a passage of unknown source is labelled Verbatim from PDF",
             path=_PROV,
             anchor='  return isExtracted(passage) ? "Verbatim from PDF" : PROVENANCE_UNKNOWN;',
             replacement='  return "Verbatim from PDF";',
             target=_T_PROV, keyword="never calls",
             tags=("honesty", "ui")),
    Mutation(id="M1516", phase=1516, runner="vitest",
             description="a passage of unknown source is 'quoted directly, no AI rewriting'",
             path=_PROV,
             anchor='  if (isExtracted(passage)) return "quoted directly, no AI rewriting";',
             replacement='  if (!isRecognised(passage)) return "quoted directly, no AI rewriting";',
             target=_T_PROV, keyword="never calls",
             tags=("honesty", "ui")),
    # Re-anchored 2026-10-17 (#967 item 5): the refusal also returns the marks counts.
    Mutation(id="M1517", phase=1517, runner="vitest",
             description="a 401 on a page image leaves the dead token in place",
             path=_CORE,
             anchor="    if (!response.ok) {\n"
                    "      signOutOn401(response.status);\n"
                    "      return { url: null, answerLocated: null, marksLocated: null, marksTotal: null, why: ",
             replacement="    if (!response.ok) {\n"
                         "      return { url: null, answerLocated: null, marksLocated: null, marksTotal: null, why: ",
             target=_T_CLIENT, keyword="page image is refused",
             tags=("auth",)),
    Mutation(id="M1518", phase=1518, runner="vitest",
             description="a 401 on the upload leaves the dead token in place",
             path=_UPLOAD_ONE,
             anchor="        reportResponseStatus(xhr.status);\n",
             replacement="",
             target=_T_UPLOADER, keyword="a 401 on the upload",
             tags=("auth",)),
    Mutation(id="M1519", phase=1519, runner="vitest",
             description="a 401 on the CRS workbook leaves the dead token in place",
             path=_REVIEW,
             anchor="  if (!response.ok) {\n"
                    "    signOutOn401(response.status);\n"
                    "    let error: ApiError = {",
             replacement="  if (!response.ok) {\n"
                         "    let error: ApiError = {",
             target=_T_CLIENT, keyword="CRS workbook is refused",
             tags=("auth",)),
)
