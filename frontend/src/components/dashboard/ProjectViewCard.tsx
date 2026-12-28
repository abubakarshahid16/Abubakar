/** The way to the 3D view of the project (owner, 27 Dec 2026): a still picture that opens it, only for who may. The view itself loads when it
 *  is opened. It is the first thing on the page (owner, 28 Dec 2026), low enough that what is urgent is still seen under it. */
import { useEffect, useState } from "react";

import { CARD_PICTURE, PROJECT_FILM, projectView } from "../../api/projectView";
import { useProjectName } from "../../hooks/useProjectName";
import { VIEW_3D } from "../../routing";
import { Button } from "../kit/Kit";
import { Scene, SceneRoom } from "../kit/KitManager";
import { useAuthedImage } from "../useAuthedImage";
import type { Target } from "./needsYou";

/** Whether the film stood here the last time on this browser: yes or no, nothing else is kept. */
const FILM_HERE = "sanad-project-film";
const hadFilm = () => { try { return localStorage.getItem(FILM_HERE) === "1"; } catch { return false; } };
const keepFilm = (open: boolean) => { try { if (open) localStorage.setItem(FILM_HERE, "1"); else localStorage.removeItem(FILM_HERE); } catch { /* the room is then not kept */ } };

/** Read with the page's first figures, not after them: the card is there when the page is drawn, and nothing below it moves. */
export function useProjectCard() {
  const [open, setOpen] = useState(false);
  const [room, setRoom] = useState(hadFilm);
  const name = useProjectName();
  useEffect(() => { let here = true; void projectView().then((r) => { if (!here) return; if (r.ok) { setOpen(r.data.open); keepFilm(r.data.open); } setRoom(false); }); return () => { here = false; }; }, []);
  const picture = useAuthedImage(open ? CARD_PICTURE : null).src;
  return { open, name, picture, /** Not answered yet, and it stood here the last time: its room is kept. */ room };
}

/** A longer name would get too small in one line: it stays the plain heading, which may take two. */
const LETTERED = 24;

export function ProjectViewCard({ card, onOpen }: { card: ReturnType<typeof useProjectCard>; onOpen: (to: Target) => void }) {
  if (!card.open) return card.room ? <SceneRoom /> : null;
  return (
    <Scene testId="project-3d" title={card.name ?? "The project in 3D"} lettering={card.name !== null && card.name.length <= LETTERED} picture={card.picture} film={PROJECT_FILM}
      action={<Button variant="primary" onClick={() => onOpen({ view: "dashboard", id: VIEW_3D })}>Open the 3D view</Button>} />
  );
}
