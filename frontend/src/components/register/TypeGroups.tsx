/**
 * THE TYPES OF PAPER, EACH BESIDE ITS OWN KIND (owner, 24 Dec 2026: "make sure documents are categorised correctly"): the contract's papers,
 * the design, the rules, and last what is unclear. The type of a paper and its count are the server's (`buttons` of `/api/register`); a
 * type this page does not know yet is kept in the last group, never dropped. A group shows no sum: it cannot be pressed (24 Dec 2026).
 */
import type { RegisterPage } from "../../api/register";
import { ChipGroups, CountChip } from "../kit/KitInsight";

type TypeButton = RegisterPage["buttons"][number];

const GROUPS: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["Contract and contractor", ["contract", "submittal", "correspondence"]],
  ["Design", ["specification", "datasheet", "drawing", "pid", "calculation", "study", "list", "procedure"]],
  ["Standards and company rules", ["standard", "company"]],
];
const LAST = "Type unclear";

/** The groups that hold a button, in their fixed order, each with the sum of its buttons. */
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
  return (
    <ChipGroups label="Types of paper" first={buttons.filter((b) => b.id === "all").map(chip)}
      groups={typeGroups(buttons.filter((b) => b.count > 0 || b.hidden_by_team > 0 || b.id === chosen)).map((g) => ({ name: g.name, chips: g.buttons.map(chip) }))} />
  );
}
