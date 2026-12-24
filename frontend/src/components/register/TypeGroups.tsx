/**
 * THE TYPES OF PAPER IN FOUR GROUPS (owner, 24 Dec 2026: "make sure documents are categorised correctly"). Fifteen buttons in one row
 * read as a wall; a controller thinks in the contract, the design and the rules. The type of a paper and its count are the server's
 * (`buttons` of `/api/register`); a group's figure is the sum of the buttons beside it, and a type this page does not know yet is
 * kept in the last group, never dropped.
 */
import type { RegisterPage } from "../../api/register";
import { Button } from "../kit/Kit";
import { ChipGroups } from "../kit/KitInsight";
import { buttonWords } from "./RegisterTable";

type TypeButton = RegisterPage["buttons"][number];

const GROUPS: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["Contract and contractor", ["contract", "submittal", "correspondence"]],
  ["Design", ["specification", "datasheet", "drawing", "pid", "calculation", "study", "list", "procedure", "design"]],
  ["Standards and company rules", ["standard", "company"]],
];
const LAST = "Not sorted yet";

/** The groups that hold a button, in their fixed order, each with the sum of its buttons. */
export function typeGroups(buttons: readonly TypeButton[]): Array<{ name: string; count: number; buttons: TypeButton[] }> {
  const named = new Set(GROUPS.flatMap(([, ids]) => ids));
  const all: Array<{ name: string; buttons: TypeButton[] }> = GROUPS.map(([name, ids]) => ({ name, buttons: ids.flatMap((id) => buttons.filter((b) => b.id === id)) }));
  all.push({ name: LAST, buttons: buttons.filter((b) => b.id !== "all" && !named.has(b.id)) });
  return all.filter((g) => g.buttons.length > 0).map((g) => ({ ...g, count: g.buttons.reduce((sum, b) => sum + b.count, 0) }));
}

export function TypeGroups({ buttons, chosen, onChoose }: { buttons: readonly TypeButton[]; chosen: string; onChoose: (id: string) => void }) {
  const chip = (b: TypeButton) => (
    <Button key={b.id} size="sm" aria-pressed={chosen === b.id} onClick={() => onChoose(b.id)} data-testid={`register-button-${b.id}`}>
      {buttonWords(b.label, b.count, b.hidden_by_team)}
    </Button>
  );
  return (
    <ChipGroups label="Types of paper" first={buttons.filter((b) => b.id === "all").map(chip)}
      groups={typeGroups(buttons.filter((b) => b.count > 0 || b.hidden_by_team > 0 || b.id === chosen)).map((g) => ({ name: g.name, count: g.count, chips: g.buttons.map(chip) }))} />
  );
}
