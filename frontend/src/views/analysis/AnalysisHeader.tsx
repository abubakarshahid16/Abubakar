import { Notice, PageHeader } from "../../components/kit/Kit";
import { InfoFold } from "../../components/look/LookParts";

/** The kit's page header and notices (H's audit #28 and #33, 27 Nov 2026): no one-off green subtitle under the title, and the rules in
 *  the kit's one notice box instead of a hand-made pill. */
export function AnalysisHeader() {
  return (
    <div>
      <PageHeader title="Analysis Hub" lead="Ask one question across all your papers. Every answer shows the page it comes from." />
      <InfoFold title="How answers are checked">
          <p className="text-sm text-slateish-300">
            Every sentence of an answer must rest on a page of your papers. Anything from the internet is kept apart.
          </p>
          <div className="mt-4 grid gap-2 md:grid-cols-2">
            <Notice title="Statements">A statement about a document is shown only when the page it comes from is found.</Notice>
            <Notice title="Advice">Advice is kept apart from what the documents say, and an engineer checks it.</Notice>
          </div>
      </InfoFold>
      {/* The market rule (samples are labelled samples) now sits in the market panel, where it applies (walk W3, 17 Dec 2026). */}
    </div>
  );
}
