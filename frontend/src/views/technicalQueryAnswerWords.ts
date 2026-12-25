/** The words of an engineer's e-mailed answer, and the signature under them (the first real answer in the app carried a whole signature,
 * 25 Dec 2026). The stored answer is never changed. A signature is only what surely is one: "Regards" or the like with words above it, and
 * under it a few short lines that decide nothing and ask nothing, one of them a link, an address or a telephone number. "Thanks" and "--" are
 * no sign: people go on writing after them. In any doubt everything stays with the words. */
const CLOSING = /^(?:(?:best|kind|warm|many|with|thanks and|thanks &)\s+){0,3}regards|^yours (?:sincerely|faithfully|truly)|^sincerely/i;
const ENDS = /(?:regards|sincerely|faithfully|truly)\s*[,.!]?$/i;
const CONTACT = /https?:\/\/|www\.|\S@\S+\.|\+?\d[\d ()-]{7,}/;
const SAYS_SOMETHING = /[?!]|[.;:]\s*$|^\s*(?:[-•]|\*(?!\S[^*]*\*)|\(?\d{1,2}[.)]|ps\b|p\.\s?s)|\b(?:yes|no|not|ok|okay|agree[ds]?|point|clause|approved?|reject|change|remove|delete|add|use|keep|take|write|correct|wrong|right|please|must|should|shall|is|are|was|only|instead|mm|bar|kpa)\b/i;

export function answerParts(words: string): { own: string; signature: string } {
  const lines = words.split("\n");
  const at = lines.findIndex((line, n) => n > 0 && CLOSING.test(line.trim()) && ENDS.test(line.trim()) && lines.slice(0, n).some((x) => x.trim()));
  if (at < 0) return { own: words, signature: "" };
  // our own line about attached files or text below stays with the words: it is no part of a signature
  const notes = lines.slice(at).filter((line) => /^\(.*open the mailbox to .*\)$/.test(line.trim()));
  const under = lines.slice(at + 1).filter((line) => line.trim() && !notes.includes(line));
  if (!under.some((line) => CONTACT.test(line)) || under.length > 10 || under.some((line) => line.trim().length > 120 || SAYS_SOMETHING.test(line.replace(/https?:\/\/\S+|\S+@\S+/g, " ")))) return { own: words, signature: "" };
  return { own: [lines.slice(0, at).join("\n").trimEnd(), ...notes].join("\n"), signature: [lines[at], ...under].join("\n").trim() };
}

/** Only a test ("Test answer"): the reply is not written again for it. "OK" and "Yes" may settle an open point, so they are not empty. */
export const onlyATest = (own: string) => /^\s*(?:this is )?(?:only )?(?:an? )?test(?: answer| mail| only)?\s*[.!]*\s*$/i.test(own);
