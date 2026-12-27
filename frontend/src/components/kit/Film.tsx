/** A short silent film over a still picture (owner, 27 Dec 2026: "like a video"). It comes in when it runs, so the picture stands until then
 *  and stays where there is no film. It runs only while it is in sight, never for a reader whose computer asks for less movement, and one
 *  press stops it on every page of this browser until the next press. */
import { useEffect, useRef, useState } from "react";

import "./film.css";

const STOPPED = "sanad-film-stopped";
const wasStopped = () => { try { return localStorage.getItem(STOPPED) === "1"; } catch { return false; } };
const keep = (stopped: boolean) => { try { if (stopped) localStorage.setItem(STOPPED, "1"); else localStorage.removeItem(STOPPED); } catch { /* it holds for this page only */ } };
const lessMovement = () => typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function Film({ src, className }: { src: string; /** Where it lies: the class of the picture under it. */ className: string }) {
  const box = useRef<HTMLVideoElement>(null);
  const [stopped, setStopped] = useState(wasStopped);
  const [seen, setSeen] = useState(false); // its first picture is there
  const [button, setButton] = useState(stopped); // once there it stays: a press must not take it away
  const [none, setNone] = useState(lessMovement);
  useEffect(() => {
    const film = box.current;
    if (!film) return;
    // a browser that refuses to start a film by itself leaves the still picture; "ended by a pause" is no fault either
    const run = (go: boolean) => { if (go && !stopped) void Promise.resolve(film.play()).catch(() => undefined); else film.pause(); };
    if (typeof IntersectionObserver === "undefined") { run(true); return; }
    const io = new IntersectionObserver((e) => run(e[e.length - 1]!.isIntersecting));
    io.observe(film);
    return () => io.disconnect();
  }, [stopped, none]);
  if (none) return null;
  return (
    <>
      <video ref={box} className={`${className} kit-film`} data-seen={seen || undefined} src={src} muted loop playsInline preload="none" aria-hidden="true" tabIndex={-1}
        onPlaying={() => { setSeen(true); setButton(true); }} onError={() => setNone(true)} />
      {button ? (
        <button type="button" className="kit-film__stop" aria-label={stopped ? "Play the film" : "Stop the film"} title={stopped ? "Play the film" : "Stop the film"}
          onClick={() => { keep(!stopped); setStopped(!stopped); }}>
          <svg viewBox="0 0 16 16" aria-hidden="true">{stopped ? <path d="M5 3 L13 8 L5 13 Z" /> : <path d="M4 3 h3 v10 h-3 Z M9 3 h3 v10 h-3 Z" />}</svg>
        </button>
      ) : null}
    </>
  );
}
