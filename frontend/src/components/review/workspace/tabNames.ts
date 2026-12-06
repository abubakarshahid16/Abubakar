/**
 * The workspace's tabs and their plain names: a leaf with no imports, so the first screen's address code (`workspaceRoute`)
 * can read them without pulling the whole review page into the first load. `contract.ts` re-exports them unchanged.
 */

/** The tabs inside the workspace. "sheet" is the comment sheet (default). */
export const WORKSPACE_TABS = ["sheet", "how", "findings", "standards", "steps", "numbers", "crs", "agent", "rules"] as const;
export type WorkspaceTab = (typeof WORKSPACE_TABS)[number];

/** Plain-English tab names, in display order. */
export const WORKSPACE_TAB_LABELS: Record<WorkspaceTab, string> = {
  sheet: "Comment sheet",
  how: "How this was reviewed",
  findings: "Findings",
  standards: "Standards",
  steps: "Steps",
  numbers: "Numbers",
  // The comment sheet as issued: the contractor's replies, transmittal
  // numbers, which comments are open or closed (the old "crs" page).
  crs: "CRS preview and replies",
  // The two tabs of the AI reviewer (#1690); drawn only while its switch is on.
  agent: "AI review",
  rules: "Rules used",
};
