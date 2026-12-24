/** WRITING HELPERS OF THE BROWSER STAY OUT OF EVERY TEXT BOX (25 Dec 2026): an add-on such as Grammarly attaches itself to a text box and
 * checks its words on its own servers. A reply, a comment or a question here holds client text, and nothing derived from a document may
 * leave this computer that way. These marks are the ones the add-ons themselves honour; they are set the moment a box is drawn. */
const MARKS: Record<string, string> = { "data-gramm": "false", "data-gramm_editor": "false", "data-enable-grammarly": "false", "data-lt-active": "false" };
const BOXES = "textarea, input, [contenteditable]";

function mark(box: Element) {
  for (const [name, value] of Object.entries(MARKS)) if (box.getAttribute(name) !== value) box.setAttribute(name, value);
}

/** Marks every text box there is and every one drawn later; returns how to stop. */
export function keepOutsideWritersOut(root: Document = document): () => void {
  const all = (part: Element) => { if (part.matches(BOXES)) mark(part); part.querySelectorAll(BOXES).forEach(mark); };
  all(root.documentElement);
  const seen = new MutationObserver((changes) => {
    for (const change of changes) {
      if (change.type === "attributes") all(change.target as Element);
      else change.addedNodes.forEach((node) => { if (node instanceof Element) all(node); });
    }
  });
  seen.observe(root.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["contenteditable"] });
  return () => seen.disconnect();
}
