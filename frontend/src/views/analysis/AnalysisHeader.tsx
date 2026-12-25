import { Notice, PageHeader } from "../../components/kit/Kit";
import { InfoFold } from "../../components/look/LookParts";

/** The kit's page header and notices (H's audit #28 and #33, 27 Nov 2026): no one-off green subtitle under the title, and the rules in
 *  the kit's one notice box instead of a hand-made pill. */
export function AnalysisHeader() {
  return (
    <div>
      <PageHeader title="Analysis Hub" lead="For one question that needs proof: the AI looks through all your papers, and every answer shows its page. For a quick talk, use Chat." />
      {/* The market rule (samples are labelled samples) now sits in the market panel, where it applies (walk W3, 17 Dec 2026). */}
    </div>
  );
}

/** How an answer is checked: for who wants to know, beside the answer and not above the question. */
export function HowChecked() {
  return (
      <InfoFold title="How answers are checked">
          <p className="text-sm text-slateish-300">
            Every sentence of an answer must rest on a page of your papers. Anything from the internet is kept apart.
          </p>
          <div className="mt-4 grid gap-2 md:grid-cols-2">
            <Notice title="Statements">A statement about a document is shown only when the page it comes from is found.</Notice>
            <Notice title="Advice">Advice is kept apart from what the documents say, and an engineer checks it.</Notice>
          </div>
      </InfoFold>
  );
}
