/**
 * The assistant's thinking answer (`chat_analyst.py`): what the contractor questions, our replies, the contract and the standards mean
 * together. One sentence first, then at most three cards, what to decide, and one press away the exact words it rests on and what speaks
 * against it. Code checked every quote, count and number; what it could not find is said here, never hidden.
 */
import type { Analysis, AnalysisEvidence } from "../../types/api";
import { PageLink } from "../../views/TechnicalQuerySourceLinks";
import { statusWords } from "../../views/technicalQueryInbox";
import { InsightBar } from "./InsightBar";
import "./insight.css";

const query = (id: string) => `/technicalQueries/${encodeURIComponent(id)}`;

const WHERE: Record<string, string> = { asks: "The contractor asks in", draft: "Our own reply to", record: "The app's record of", "": "The question" };

/** "12 questions: 7 for an engineer to check, 5 approved": counted from the app's own rows, never by Claude. */
function stand(of: { status?: string }[]): string {
  const by = new Map<string, number>();
  for (const q of of) if (q.status) by.set(q.status, (by.get(q.status) ?? 0) + 1);
  const words = [...by].sort((a, b) => b[1] - a[1]).map(([s, n]) => `${of.length > 1 ? `${n} ` : ""}${s === "Awaiting approval" ? "for an engineer to check" : s.toLowerCase()}`).join(", ");
  return of.length > 1 ? `${of.length} questions${words && `: ${words}`}` : words;
}

function Refs({ of }: { of: { id: string; ref: string }[] }) {
  return <>{of.map((q, n) => <span key={q.id}>{n > 0 && ", "}<a href={query(q.id)}>{q.ref}</a></span>)}</>;
}

const pages = (r: { pages: number; of: number | null }) => (r.of ? `${r.pages} of ${r.of} pages opened` : `${r.pages} pages opened`);

/** The papers a card rests on, each opened at the words found there: on the card itself (owner's screen, 25 Dec 2026: only the question had a link). */
function behind(card: Analysis["cards"][number], evidence: AnalysisEvidence[]): AnalysisEvidence[] {
  return firstThree(evidence.filter((e) => (card.sources ?? []).includes(e.n)));
}

/** At most three pages on which code found the quoted words, each page once. */
function firstThree(evidence: AnalysisEvidence[]): AnalysisEvidence[] {
  const of = evidence.filter((e) => e.found && e.document_id && !e.question);
  return of.filter((e, i) => of.findIndex((x) => x.name === e.name) === i).slice(0, 3);
}

function Pages({ of }: { of: AnalysisEvidence[] }) {
  return <>{of.map((e, n) => <span key={e.n}>{n > 0 && ", "}<PageLink source={{ name: e.name.replace(/, pages? [\d-]+$/, ""), documentId: e.document_id!, page: e.page ?? null, quote: e.quote }}>{e.name}</PageLink></span>)}</>;
}

function Card({ card, evidence, read }: { card: Analysis["cards"][number]; evidence: AnalysisEvidence[]; read?: NonNullable<Analysis["read"]>[number] }) {
  const one = card.questions.length === 1 && card.questions[0].ref === card.title ? card.questions[0] : null;
  const many = card.questions.length;
  const papers = card.paper ? [] : behind(card, evidence);
  return (
    <li className="insight__card" data-tone={card.tone}>
      {card.on_record > 0 && <span className="insight__pill" data-tone="done">{many === 1 ? "KJO reply on record: compare it first" : `${card.on_record} of ${many} have a KJO reply on record: compare first`}</span>}
      <div className="insight__top">
        <h3 className="insight__title">{one ? <a href={query(one.id)}>{card.title}</a> : card.title}</h3>
        {card.tag && <span className="insight__pill" data-tone={card.tone}>{card.tag}</span>}
      </div>
      {card.text && <p>{card.text}</p>}
      {!one && many > 0 && (many > 4
        ? <details className="insight__refs"><summary>{stand(card.questions)}</summary><p><Refs of={card.questions} /></p></details>
        : <p className="insight__refs"><Refs of={card.questions} /> <span className="insight__small">{stand(card.questions)}</span></p>)}
      {one && one.status && <p className="insight__small">{statusWords(one.status)}</p>}
      {card.paper && <p className="insight__refs"><PageLink source={{ name: card.paper.name, documentId: card.paper.document_id, page: null, quote: undefined }}>{card.paper.name}</PageLink>{read && <> <span className="insight__small">{read.pages > 0 ? pages(read) : "Not opened, so do not rely on this card."}</span></>}</p>}
      {papers.length > 0 && <p className="insight__refs"><Pages of={papers} /></p>}
      {!card.proven && <p className="insight__small">No quote stands behind this point: check it in the papers.</p>}
    </li>
  );
}

function Evidence({ of }: { of: AnalysisEvidence }) {
  return (
    <li>
      {of.question ? <>{WHERE[of.where ?? ""]} <a href={query(of.question.id)}>{of.name}</a></>
        : <PageLink source={{ name: of.name.replace(/, pages? [\d-]+$/, ""), documentId: of.document_id!, page: of.page ?? null, quote: of.found ? of.quote : undefined }}>{of.name}</PageLink>}
      <blockquote>&ldquo;{of.quote}&rdquo;</blockquote>
      {of.found && of.where === "draft" && <p className="insight__small">Our own reply is not proof.</p>}
      {!of.found && <p className="insight__small"><strong>These words were not found there.</strong> Do not rely on them.</p>}
    </li>
  );
}

export function AnalystAnswer({ analysis: a }: { analysis: Analysis }) {
  const settled = a.settled ?? [];
  const read = a.read ?? [];
  const alone = read.filter((r) => !a.cards.some((c) => c.paper?.document_id === r.document_id));
  const about = [a.decide.who, a.decide.by && `by ${a.decide.by}`].filter(Boolean).join(", ");
  // an answer of one sentence has no card to carry its pages: they stand right under it, not only in the fold below (exam, 25 Dec 2026)
  const under = a.cards.some((c) => c.paper || behind(c, a.evidence).length > 0) ? [] : firstThree(a.evidence);
  const missing = a.evidence.filter((e) => !e.found).length;
  return (
    <section aria-label="Answer from the records and papers" className="insight" data-wide="">
      <h2 className="insight__head">{a.headline}</h2>
      {under.length > 0 && <p className="insight__refs">{under.length === 1 ? "Page: " : "Pages: "}<Pages of={under} /></p>}
      {a.cards.length > 0 && <ul className="insight__cards">{a.cards.map((c, n) => <Card key={n} card={c} evidence={a.evidence} read={read.find((r) => r.document_id === c.paper?.document_id)} />)}</ul>}
      {(a.watch ?? []).length > 0 && (
        <div className="insight__call" data-tone="care"><strong>To watch across these papers</strong>
          <ul className="insight__points">{a.watch!.map((w, n) => <li key={n}>{w.text}{!w.proven && " (no quote stands behind this: check it)"}</li>)}</ul>
        </div>
      )}
      {(alone.length > 0 || (a.left_out ?? 0) > 0) && (
        <div className="insight__small insight__read">
          {alone.length > 0 && <ul className="insight__points">{alone.map((r) => <li key={r.document_id}>{r.name}: {r.pages > 0 ? pages(r) : "not opened, so nothing here comes from it"}{r.told === false && ". No summary of it was written."}</li>)}</ul>}
          {(a.left_out ?? 0) > 0 && <p>{a.left_out === 1 ? "One of the papers you ticked" : `${a.left_out} of the papers you ticked`} could not be read for this answer: still being read in, or not open to the AI.</p>}
        </div>
      )}
      {a.chart && <><InsightBar title={a.chart.title} parts={a.chart.parts} /><p className="insight__small">The AI sorted the questions into these groups; the app counted them.</p></>}
      {a.why && <p className="insight__call" data-tone="care"><strong>Why it matters: </strong>{a.why}</p>}
      {a.decide.what && <p className="insight__call"><strong>Decide: </strong>{a.decide.what}{about && <> <span className="insight__small">({about})</span></>}
        {a.decide.why && <>{" "}<span className="insight__line"><strong>Why this first: </strong>{a.decide.why}</span></>}
        {a.decide.then && <>{" "}<span className="insight__line"><strong>Then: </strong>{a.decide.then}</span></>}</p>}
      {(a.sums ?? []).length > 0 && <p className="insight__small">Worked out by the AI. The app did the sum again with the numbers as printed: {a.sums!.map((s) => `${s.sum} = ${s.gives}`).join("; ")}. Check the unit.</p>}
      {a.unchecked.length > 0 && <p className="insight__call" data-tone="risk">Check before using: <strong>{a.unchecked.join(", ")}</strong>. {a.unchecked.length === 1 ? "This number was" : "These numbers were"} worked out by the AI, or not found on a page it opened.</p>}
      {(a.against || a.cards.length > 0 || a.decide.what) && <p className="insight__call" data-tone="quiet"><strong>What speaks against this: </strong>{a.against || "The AI named nothing. Ask for it before you rely on this answer."}</p>}
      {settled.length > 0 && <p className="insight__call" data-tone="care"><strong>Not open any more:</strong> {settled.map((s) => s.split("/")[0]).join(", ")} (approved, sent, closed, or a KJO reply is on record).</p>}
      {a.check_first && <p className="insight__call" data-tone="care">{a.check_first}</p>}
      {(a.uncounted ?? []).length > 0 && <p className="insight__call" data-tone="risk">The AI&rsquo;s own count, not the app&rsquo;s, so check before using: <strong>{a.uncounted!.join(", ")}</strong>.</p>}
      {a.evidence.length > 0 && (
        <details><summary>Sources: the exact words{missing > 0 ? ` (${missing} not found)` : ""}</summary><ul className="insight__list">{a.evidence.map((e) => <Evidence key={e.n} of={e} />)}</ul></details>
      )}
      {(a.lessons ?? []).length > 0 && (
        <details><summary>Corrections the AI had for this answer</summary><ul className="insight__list">{a.lessons!.map((l) => <li key={l.id}>{l.said} <span className="insight__small">(a person&rsquo;s word, {l.day})</span></li>)}</ul></details>
      )}
      {(a.limits || a.closed > 0 || (a.drafts_out ?? 0) > 0) && (
        <details><summary>What I could not check</summary>
          {a.limits && <p className="insight__text">{a.limits}</p>}
          {a.closed > 0 && <p className="insight__text">{a.closed} {a.closed === 1 ? "question has" : "questions have"} a file that may not be used for this answer. Only the number and status were read.</p>}
          {(a.drafts_out ?? 0) > 0 && <p className="insight__text">{a.drafts_out} of our drafts {a.drafts_out === 1 ? "was" : "were"} left out: {a.drafts_out === 1 ? "it rests" : "they rest"} on a paper that may not be used here.</p>}
        </details>
      )}
    </section>
  );
}
