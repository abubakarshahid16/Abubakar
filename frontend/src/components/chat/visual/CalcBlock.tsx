/**
 * A ```calc block of a chat answer (goal 6): the calculations the AI wrote, each with what CODE got when it worked it out again.
 *
 * EVERY MARK COMES FROM THE SERVER'S RECORD (`visual_checks`, matched by the hash of the block's body; backend/app/chat_calc_check.py).
 * The block text is never read for a check: with no record every row says "AI calculation, not checked". The AI's own value is
 * always shown; a difference is said in words beside it ("calculation does not match: code gets X"), never hidden or replaced.
 */
import { Notice } from "../../kit/Kit";
import type { CalcItemCheck } from "../../../types/api";
import { calcCountWords, type CalcRecord, type CalcSpec, type CalcSpecItem } from "./visualSpec";

const OP_WORDS: Record<string, string> = {
  sum: "sum", difference: "difference", product: "product", ratio: "ratio", percent_of: "percentage of",
  percent_change: "percent change", convert: "conversion",
};

const shown = (v: number | string | null, unit: string) => (v === null ? "no number given" : `${v}${unit ? ` ${unit}` : ""}`);

function inputsText(item: CalcSpecItem): string {
  return item.inputs.map((i) => `${i.name || "input"}: ${shown(i.value, i.unit)}${item.assumed.includes(i.name) ? " (assumed by the AI)" : ""}`).join("; ");
}

function Mark({ check }: { check: CalcItemCheck | null }) {
  if (!check) return <span data-testid="calc-unchecked">AI calculation, not checked.</span>;
  const unit = check.code_unit ? ` ${check.code_unit}` : "";
  if (check.state === "agree") {
    return <span data-testid="calc-agree">Checked by code: matches{check.rounded ? ` (rounded: code gets ${check.code_exact ? "" : "about "}${check.code_value ?? ""}${unit})` : ""}.</span>;
  }
  if (check.state === "differ") {
    return (
      <span data-testid="calc-differ">
        <Notice tone="warn">Calculation does not match: code gets {check.code_exact ? "" : "about "}{check.code_value ?? ""}{unit}; the AI wrote {check.stated_text ?? check.stated ?? "no number"}. AI-made, to be checked.</Notice>
      </span>
    );
  }
  return <span data-testid="calc-not-checked">AI calculation, not checked{check.reason ? ` (${check.reason})` : ""}.</span>;
}

export function CalcBlock({ spec, record }: { spec: CalcSpec; record: CalcRecord | null }) {
  // a record that does not describe these rows (another length) is not used: every row then says "not checked"
  const usable = record && record.items.length === spec.items.length ? record : null;
  const total = spec.items.length;
  return (
    <div data-testid="calc-block">
      <div className="overflow-x-auto">
        <table className="kit-table min-w-max">
          <thead>
            <tr>
              <th scope="col">Calculation</th>
              <th scope="col">Inputs</th>
              <th scope="col">AI result</th>
              <th scope="col">Check</th>
            </tr>
          </thead>
          <tbody>
            {spec.items.map((item, i) => (
              <tr key={i} data-testid="calc-row">
                <td>{item.label || "Calculation"}{OP_WORDS[item.op] ? <span className="text-slateish-500"> ({OP_WORDS[item.op]})</span> : null}</td>
                <td>{inputsText(item)}</td>
                <td>{shown(usable?.items[i]?.stated_text ?? item.result.value, item.result.unit)}</td>
                <td><Mark check={usable ? usable.items[i] : null} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-slateish-400" data-testid="calc-counts">
        {usable ? calcCountWords(usable.counts) : `${total} calculation${total === 1 ? "" : "s"}: none checked by code.`}{usable?.rule ? ` ${usable.rule}` : ""} Arithmetic written only in the text, outside a calculation block, is not checked.
      </p>
    </div>
  );
}
