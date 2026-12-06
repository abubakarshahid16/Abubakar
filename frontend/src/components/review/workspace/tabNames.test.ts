/**
 * FIRST LOAD (6 Dec 2026): the first screen's address code (`workspaceRoute`, imported by App) must never import a VALUE from the
 * workspace's `contract` barrel. The barrel re-exports the whole review page, so one value import put the page into the first load
 * (269,823 -> 151,592 gzip bytes when it was cut). Types are erased and may stay. The tab list lives in the leaf `tabNames`.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import * as contract from "./contract";
import { WORKSPACE_TAB_LABELS, WORKSPACE_TABS } from "./tabNames";

const here = join(process.cwd(), "src", "components", "review", "workspace");
const source = (name: string) => readFileSync(join(here, name), "utf8");
/** Every import of `./contract` that is not `import type ...` (a value import, or a mixed one). */
const valueImportsOfContract = (text: string) =>
  [...text.matchAll(/import\s+(type\s+)?[^;]*?from\s+["']\.\/contract["']/g)].filter((m) => !m[1]).map((m) => m[0]);

describe("the first load does not carry the review page", () => {
  it("workspaceRoute imports only types from the contract barrel", () => {
    expect(valueImportsOfContract(source("workspaceRoute.ts"))).toEqual([]);
  });

  it("the tab list is a leaf with no imports", () => {
    expect(source("tabNames.ts")).not.toMatch(/^\s*import\s/m);
  });

  it("the guard sees a value import when there is one", () => {
    expect(valueImportsOfContract('import { WORKSPACE_TABS, type WorkspaceTab } from "./contract";')).toHaveLength(1);
    expect(valueImportsOfContract('import type { WorkspaceTab } from "./contract";')).toEqual([]);
  });

  it("the contract still re-exports the same tabs and names", () => {
    expect(contract.WORKSPACE_TABS).toBe(WORKSPACE_TABS);
    expect(contract.WORKSPACE_TAB_LABELS).toBe(WORKSPACE_TAB_LABELS);
  });
});
