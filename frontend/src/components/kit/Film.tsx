/** A short silent film over a still picture (owner, 27 Dec 2026: "like a video"). It comes in when it runs, so the picture stands until then
 *  and stays where there is no film. It runs only while it is in sight. For a reader whose computer asks for less movement it waits for a
 *  press on "Play film" (the browser on the owner's Mac asks for it: without the button the film was never seen there). One press, to stop it or
 *  to play it, holds for every page of this browser until the next one. */
import { useEffect, useRef, useState } from "react";

import "./film.css";

const STOPPED = "sanad-film-stopped";
const lessMovement = () => typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const wasStopped = () => { let said: string | null = null; try { said = localStorage.getItem(STOPPED); } catch { /* nothing was kept */ } return said === null ? lessMovement() : said === "1"; };
const keep = (stopped: boolean) => { try { localStorage.setItem(STOPPED, stopped ? "1" : "0"); } catch { /* it holds for this page only */ } };

export function Film({ src, className }: { src: string; /** Where it lies: the class of the picture under it. */ className: string }) {
  const box = useRef<HTMLVideoElement>(null);
  const [stopped, setStopped] = useState(wasStopped);
  const [seen, setSeen] = useState(false); // its first picture is there
  const [button, setButton] = useState(false); // there when a film is, and then it stays: a press must not take it away
  const [none, setNone] = useState(false);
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
      <video ref={box} className={`${className} kit-film`} data-seen={seen || undefined} src={src} muted loop playsInline preload={stopped ? "metadata" : "none"} aria-hidden="true" tabIndex={-1}
        onLoadedMetadata={() => setButton(true)} onPlaying={() => { setSeen(true); setButton(true); }} onError={() => setNone(true)} />
      {button ? (
        <button type="button" className="kit-film__stop" aria-label={stopped ? "Play film" : "Stop film"} title={stopped ? "Play film" : "Stop film"}
          onClick={() => { keep(!stopped); setStopped(!stopped); }}>
          <span className="kit-film__face" aria-hidden="true">
            <svg viewBox="0 0 16 16">{stopped ? <path d="M5 3 L13 8 L5 13 Z" /> : <path d="M4 3 h3 v10 h-3 Z M9 3 h3 v10 h-3 Z" />}</svg>
            {stopped ? "Play film" : null}
          </span>
        </button>
      ) : null}
    </>
  );
}
