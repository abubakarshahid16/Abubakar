/** Letters and the Excel log into the app: a folder or single files, one after another; each file gets a line saying what became of it. */
import { useRef, useState, type InputHTMLAttributes } from "react";
import { lettersApi, type LetterFile } from "../../api/letters";
import { Button, Fold } from "../kit/Kit";

const READABLE = /\.(pdf|docx|xlsx)$/i;
/** Not in React's own types, though every browser of the last years knows it: the picker takes a whole folder. */
const FOLDER = { webkitdirectory: "" } as InputHTMLAttributes<HTMLInputElement>;

export function LetterFiles({ onDone, open }: { onDone: () => void; open?: boolean }) {
  const [results, setResults] = useState<LetterFile[]>([]);
  const [skipped, setSkipped] = useState(0);
  const [left, setLeft] = useState(0);
  const stop = useRef(false);
  const load = async (input: HTMLInputElement) => {
    const all = Array.from(input.files ?? []).filter((f) => !f.name.startsWith(".") && !f.name.startsWith("~$"));
    const files = all.filter((f) => READABLE.test(f.name));
    if (!all.length) return;
    stop.current = false;
    setResults([]);
    setSkipped(all.length - files.length);
    for (const [n, file] of files.entries()) { // one after another: the computer reads one letter at a time
      if (stop.current) break;
      setLeft(files.length - n);
      const r = await lettersApi.load(file);
      const said: LetterFile = r.ok ? r.data : { filename: file.name, state: "refused", words: r.error.message, letter: null };
      setResults((old) => [...old, said]);
    }
    setLeft(0);
    input.value = "";
    onDone();
  };
  const refused = results.filter((r) => r.state === "refused");
  const picker = (label: string, more: InputHTMLAttributes<HTMLInputElement>, testId: string) => <label className="block text-base">{label}
    <input type="file" multiple disabled={left > 0} data-testid={testId} className="mt-1 block w-full text-base" onChange={(e) => void load(e.target)} {...more} /></label>;
  const body = <div className="space-y-3 text-base">
    <p>PDF and Word letters and your Excel log. A file already in the app is not loaded twice. Nothing is sent to anyone.</p>
    {picker("A whole folder", FOLDER, "letters-folder")}
    {picker("Or single files", { accept: ".pdf,.docx,.xlsx" }, "letters-files")}
    {left > 0 && <p role="status" className="font-semibold">Loading: {left} left. Keep this page open. <Button size="sm" onClick={() => { stop.current = true; }}>Stop after this file</Button></p>}
    {left === 0 && results.length > 0 && <p role="status" className="font-semibold" data-testid="letters-loaded">{results.length - refused.length} of {results.length} in place{refused.length ? `, ${refused.length} not loaded` : ""}.{skipped ? ` ${skipped} other file${skipped === 1 ? " was" : "s were"} passed over (only PDF, Word and Excel are read).` : ""}</p>}
    {results.length > 0 && <Fold title="What became of each file" testId="letters-results"><ul className="space-y-1">
      {[...refused, ...results.filter((r) => r.state !== "refused")].map((r, i) => <li key={i} className={r.state === "refused" ? "text-danger-500" : ""}><strong className="[overflow-wrap:anywhere]">{r.filename}</strong>: {r.words}</li>)}</ul></Fold>}
    {left === 0 && results.some((r) => r.state === "loaded") && <Button size="sm" onClick={onDone}>Show the letters read by now</Button>}
  </div>;
  return open || results.length > 0 ? body : <Fold title="Load letters or a newer log" testId="letters-load">{body}</Fold>;
}
