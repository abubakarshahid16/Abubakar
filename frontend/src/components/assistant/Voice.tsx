/**
 * SPEAKING WITH THE ASSISTANT (owner, 25 Dec 2026: "a voice feature like Duet"). The microphone fills the question box, nothing more: the person
 * reads the words and presses Ask, so speech never asks, approves or sends. The sound goes to this computer's own speech tool and is kept nowhere;
 * without such a tool there is no microphone. "Listen" reads an answer aloud with a voice of this computer, never one of the internet.
 */
import { useEffect, useRef, useState } from "react";

import { heard, readVoice } from "../../api/voice";
import type { Message } from "../../types/api";
import { plainText } from "../chat/AnswerActions";
import { record, type Recording } from "./recording";

const LONGEST = 60;
const canRecord = () => typeof navigator !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia) && typeof MediaRecorder !== "undefined" && typeof OfflineAudioContext !== "undefined";

const Mic = () => <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>;

/** The microphone beside the question box. `open`: the panel is in sight; when it closes, a running recording is forgotten. */
export function Microphone({ open, onWords, onSay }: { open: boolean; onWords: (text: string) => void; onSay: (note: string | null) => void }) {
  const [languages, setLanguages] = useState<string[]>([]);
  const [state, setState] = useState<"still" | "asking" | "listening" | "reading">("still");
  const [seconds, setSeconds] = useState(0);
  const now = useRef<Recording | null>(null);
  /** counts the recordings: what an older one brings after the panel closed is not used */
  const turn = useRef(0);
  // the server looks for the tool at the first asking and says none until it knows (about 4 seconds once): asked again a few times
  useEffect(() => {
    if (!open || languages.length > 0 || !canRecord()) return;
    let later: ReturnType<typeof setTimeout> | undefined, on = true;
    const look = async (left: number) => {
      const r = await readVoice();
      if (!on || !r?.ok) return;
      if (r.data.languages.length > 0) setLanguages(r.data.languages); else if (left > 0) later = setTimeout(() => void look(left - 1), 3000);
    };
    void look(4);
    return () => { on = false; clearTimeout(later); };
  }, [open, languages.length]);
  const forget = () => { turn.current += 1; now.current?.drop(); now.current = null; setState("still"); };
  useEffect(() => { if (!open) forget(); }, [open]);
  useEffect(() => () => { turn.current += 1; now.current?.drop(); }, []);

  const start = async () => {
    const mine = ++turn.current;
    onSay(null); setSeconds(0); setState("asking");
    window.speechSynthesis?.cancel();
    try {
      const made = await record();
      if (turn.current !== mine) { made.drop(); return; }
      now.current = made; setState("listening");
    } catch (e) {
      if (turn.current !== mine) return;
      setState("still");
      onSay((e as DOMException | null)?.name === "NotFoundError" ? "This computer has no microphone the browser can use." : "The browser did not allow the microphone. Press the lock beside the address to allow it, or type your question.");
    }
  };
  const stop = async () => {
    const mine = turn.current, made = now.current;
    if (!made) return;
    now.current = null; setState("reading");
    let words = "", fault: string | null = null;
    try {
      const said = languages.includes(navigator.language) ? navigator.language : languages[0];
      const r = await heard(await made.stop(), said);
      if (r.ok) words = r.data.text.trim(); else fault = r.error.message;
    } catch { fault = "I could not read that recording. Try again, or type it."; }
    if (turn.current !== mine) return;
    setState("still");
    if (words) { onWords(words); onSay("This is what I heard. Correct it if needed, then press Ask."); } else onSay(fault ?? "I heard no words. Try again, closer to the microphone.");
  };
  const ending = useRef(stop);
  ending.current = stop;
  useEffect(() => { if (state !== "listening") return; const t = setInterval(() => setSeconds((s) => s + 1), 1000); return () => clearInterval(t); }, [state]);
  useEffect(() => { if (state === "listening" && seconds >= LONGEST) void ending.current(); }, [state, seconds]);

  if (languages.length === 0) return null;
  const listening = state === "listening";
  return (
    <button type="button" className="assistant-mic" data-on={listening || undefined} disabled={state === "asking" || state === "reading"} aria-label={listening ? "Stop and write what I said" : state === "reading" ? "Writing what you said" : "Speak your question"}
      title={listening ? "Stop" : "Speak your question. The sound stays on this computer."} onClick={() => void (listening ? stop() : start())}>
      {listening ? <span aria-hidden="true">Stop {seconds} s</span> : state === "reading" ? <span aria-hidden="true">Writing…</span> : <Mic />}
    </button>
  );
}

/** What is read aloud: the answer and its points, and the warning that some of it is not proven. Empty: nothing to read. */
export function spoken(m: Message): string {
  const a = m.analysis ?? m.payload?.analysis, q = m.quick ?? m.payload?.quick;
  const counted = m.query_records ?? m.payload?.query_records;
  if (counted) return plainText([counted.summary, ...counted.rows.slice(0, 3).map((r) => `${r.short ?? r.ref}${r.title ? `, ${r.title}` : ""}`), counted.rows.length + counted.more > 3 ? "The rest is on the screen." : ""].filter(Boolean).join("\n"));
  if (q) return q.parts.flatMap((p) => [p.head, ...p.points.map((x) => x.text)]).join("\n");
  if (a) {
    const doubt = (a.unchecked?.length ?? 0) > 0 || a.cards.some((c) => !c.proven) || a.evidence.some((e) => !e.found);
    return [a.headline, ...a.cards.map((c) => `${c.title}. ${c.text ?? ""}`), a.decide.what ? `To decide: ${a.decide.what}${a.decide.by ? ` By ${a.decide.by}.` : ""}${a.decide.why ? ` ${a.decide.why}` : ""}` : "", a.decide.then ? `Then: ${a.decide.then}` : "", a.against ? `What speaks against this: ${a.against}` : "", a.limits ? `What I could not check: ${a.limits}` : "", a.check_first ?? "",
      doubt ? "Not everything in this answer is proven. The marks on the screen show what to check." : ""].filter(Boolean).join("\n");
  }
  return ["generated", "general"].includes(m.answer_type ?? "") ? plainText(m.text ?? "").replace(/[#*_`>|]/g, "").trim() : "";
}

/** Only a voice that is on this computer: an internet voice would send the answer out. */
const localVoice = () => (typeof window === "undefined" ? [] : window.speechSynthesis?.getVoices?.() ?? []).filter((v) => v.localService && v.lang.toLowerCase().startsWith("en")).sort((a, b) => Number(b.default) - Number(a.default))[0] ?? null;

/** `open`: the panel is in sight; a closed one falls silent. */
export function Listen({ message, open }: { message: Message; open: boolean }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(localVoice);
  const [speaking, setSpeaking] = useState(false);
  const mine = useRef(false);
  useEffect(() => { const s = window.speechSynthesis; if (!s?.addEventListener) return; const look = () => setVoice(localVoice()); s.addEventListener("voiceschanged", look); return () => s.removeEventListener("voiceschanged", look); }, []);
  useEffect(() => () => { if (mine.current) window.speechSynthesis?.cancel(); }, []);
  useEffect(() => { if (!open && mine.current) { window.speechSynthesis?.cancel(); mine.current = false; setSpeaking(false); } }, [open]);
  const text = spoken(message);
  if (!voice || !text) return null;
  const end = () => { mine.current = false; setSpeaking(false); };
  const press = () => {
    window.speechSynthesis.cancel();
    if (speaking) { end(); return; }
    const lines = text.split("\n").filter((l) => l.trim());
    // one line at a time: a long text in one piece falls silent in Chrome after some seconds
    lines.forEach((line, n) => {
      const u = new SpeechSynthesisUtterance(line);
      u.voice = voice; u.lang = voice.lang; u.onerror = end;
      if (n === lines.length - 1) u.onend = end;
      window.speechSynthesis.speak(u);
    });
    mine.current = true; setSpeaking(true);
  };
  return <button type="button" className="assistant-listen" onClick={press}>{speaking ? "Stop reading" : "Listen"}</button>;
}
