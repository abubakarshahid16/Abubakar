/** The words of an engineer's e-mailed answer, and the signature under them (the first real answer in the app carried a whole signature,
 * 25 Dec 2026). The stored answer is never changed. A signature is only what surely is one: a closing line with words above it, and under it
 * a few short lines that decide nothing and ask nothing. In any doubt everything stays with the words. */
const CLOSING = /^(--|(?:(?:best|kind|warm|many|with)\s+){0,2}(?:regards|wishes|thanks)|thank you|thanks (?:and|&) (?:best |kind )?regards|yours (?:sincerely|faithfully|truly)|sincerely|cheers)\s*[,.!]?$/i;
const SAYS_SOMETHING = /[?!]|[.;:]\s*$|^\s*(?:[-*•]|\(?\d{1,2}[.)]|ps\b|p\.\s?s)|\b(?:yes|no|not|ok|okay|agree[ds]?|point|clause|approved?|reject|change|remove|delete|add|use|keep|take|write|correct|wrong|right|please|must|should|shall|is|are|was|only|instead|mm|bar|kpa)\b/i;

export function answerParts(words: string): { own: string; signature: string } {
  const lines = words.split("\n");
  const at = lines.findIndex((line, n) => n > 0 && CLOSING.test(line.trim()) && lines.slice(0, n).some((x) => x.trim()));
  if (at < 0) return { own: words, signature: "" };
  // our own line about attached files or text below stays with the words: it is no part of a signature
  const notes = lines.slice(at).filter((line) => /^\(.*open the mailbox to .*\)$/.test(line.trim()));
  const under = lines.slice(at + 1).filter((line) => line.trim() && !notes.includes(line));
  if (under.length > 10 || under.some((line) => line.trim().length > 120 || SAYS_SOMETHING.test(line.replace(/https?:\/\/\S+|\S+@\S+/g, " ")))) return { own: words, signature: "" };
  return { own: [lines.slice(0, at).join("\n").trimEnd(), ...notes].join("\n"), signature: [lines[at], ...under].join("\n").trim() };
}

/** An answer that names nothing to change ("OK", a test): the reply is not written again for it. */
export const nothingToChange = (own: string) => /^\W*(?:(?:it is |it's |all )?(?:ok|okay|yes|agreed|approved|fine|good|correct)|(?:this is )?(?:only )?(?:a )?test(?: answer| mail| only)?)\W*$/i.test(own);
