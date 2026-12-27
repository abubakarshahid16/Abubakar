/**
 * One page, three types (owner, 25 Dec 2026: letters belong with the TQs and CFCs, "don't make it a mess"): the contractor's questions as
 * they always were, and the letters beside them. The questions' own page is not touched: this only says which of the two stands here.
 */
import { lazy, Suspense } from "react";
import { PageSwitch } from "../components/kit/KitManager";
import { asksLate, asksLetters, letterAsked, LETTERS } from "../routing";
import { TechnicalQueriesView } from "./TechnicalQueriesView";

const LettersList = lazy(() => import("../components/letters/LettersList").then((m) => ({ default: m.LettersList })));

export function QuestionsAndLetters({ queryId, search, isAdmin, onShow, onSearch }: {
  queryId?: string; search: string; isAdmin: boolean; onShow: (id: string | undefined) => void; onSearch: (search: string) => void;
}) {
  const letters = !queryId && asksLetters(search);
  return (
    <>
      {queryId && queryId !== "gmail-return" ? null : <PageSwitch label="Questions or letters" choices={[
        { name: "TQs and CFCs", chosen: !letters, onChoose: () => { if (letters) onSearch(""); } }, { name: "Letters", chosen: letters, onChoose: () => { if (!letters) onSearch(LETTERS); } }]} />}
      {letters ? <Suspense fallback={<p role="status">Reading the letters.</p>}><LettersList key={letterAsked(search) ?? ""} start={asksLate(search) ? "late" : "open"} asked={letterAsked(search)} /></Suspense>
        : <TechnicalQueriesView queryId={queryId} isAdmin={isAdmin} onShow={onShow} />}
    </>
  );
}
