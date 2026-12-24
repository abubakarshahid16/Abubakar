/**
 * THE TYPES OF PAPER, EACH BESIDE ITS OWN KIND (owner, 24 Dec 2026: "make sure documents are categorised correctly"): the contract's papers,
 * the design, the rules, and last what is unclear. The type of a paper and its count are the server's (`buttons` of `/api/register`); a
 * type this page does not know yet is kept in the last group, never dropped. A group shows no sum: it cannot be pressed (24 Dec 2026).
 */
import { useState } from "react";

import type { RegisterPage } from "../../api/register";
import { LinkButton } from "../kit/Kit";
import { ChipGroups, CountChip } from "../kit/KitInsight";

type TypeButton = RegisterPage["buttons"][number];

const GROUPS: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["Contract and contractor", ["contract", "submittal", "correspondence"]],
  ["Design", ["specification", "datasheet", "drawing", "pid", "calculation", "study", "list", "procedure", "requisition"]],
  ["Standards and company rules", ["standard", "company"]],
];
const LAST = "Type unclear";

/** How many types stand beside "All" before "More types" is pressed: one line on a laptop. */
const FIRST = 6;

/** The groups that hold a button, in their fixed order. */
export function typeGroups(buttons: readonly TypeButton[]): Array<{ name: string; buttons: TypeButton[] }> {
  const named = new Set(GROUPS.flatMap(([, ids]) => ids));
  const all: Array<{ name: string; buttons: TypeButton[] }> = GROUPS.map(([name, ids]) => ({ name, buttons: ids.flatMap((id) => buttons.filter((b) => b.id === id)) }));
  all.push({ name: LAST, buttons: buttons.filter((b) => b.id !== "all" && !named.has(b.id)) });
  return all.filter((g) => g.buttons.length > 0);
}

export function TypeGroups({ buttons, chosen, onChoose }: { buttons: readonly TypeButton[]; chosen: string; onChoose: (id: string) => void }) {
  const chip = (b: TypeButton) => (
    <CountChip key={b.id} name={b.label} pressed={chosen === b.id} onPress={() => onChoose(b.id)} testId={`register-button-${b.id}`}
      count={`${b.count.toLocaleString("en-US")}${b.hidden_by_team > 0 ? `, ${b.hidden_by_team} more hidden by your team filter` : ""}`} />
  );
  const [every, setEvery] = useState(false);
  const held = buttons.filter((b) => b.id !== "all" && (b.count > 0 || b.hidden_by_team > 0 || b.id === chosen));
  // the types with the most papers; the chosen one and what is unclear are never put away
  const most = [...held].sort((a, b) => b.count - a.count).slice(0, FIRST);
  const near = held.length <= FIRST + 2 ? held : held.filter((b) => most.includes(b) || b.id === chosen || b.id === "other");
  const shown = every ? held : near;
  return (
    <ChipGroups label="Types of paper" first={buttons.filter((b) => b.id === "all").map(chip)}
      groups={typeGroups(shown).map((g) => ({ name: g.name, chips: g.buttons.map(chip) }))}
      last={held.length > near.length ? <LinkButton tone="action" aria-expanded={every} onClick={() => setEvery((x) => !x)}>{every ? "Fewer types" : `${held.length - near.length} more ${held.length - near.length === 1 ? "type" : "types"}`}</LinkButton> : null} />
  );
}
