/** The way to the 3D view of the project (owner, 27 Dec 2026): a still picture that opens it, only for who may. The view itself loads when it
 *  is opened. It stands right under the band: the band says what is urgent, so that stays the first thing on the page.
 *  That it is no approved layout is said on the view's own page (`WHAT_IT_IS`), not here (owner, 27 Dec 2026). */
import { useEffect, useState } from "react";

import { CARD_PICTURE, PROJECT_FILM, projectView } from "../../api/projectView";
import { useProjectName } from "../../hooks/useProjectName";
import { VIEW_3D } from "../../routing";
import { Button } from "../kit/Kit";
import { Scene } from "../kit/KitManager";
import { useAuthedImage } from "../useAuthedImage";
import type { Target } from "./needsYou";

/** Read with the page's first figures, not after them: the card is there when the page is drawn, and nothing below it moves. */
export function useProjectCard() {
  const [open, setOpen] = useState(false);
  const name = useProjectName();
  useEffect(() => { let here = true; void projectView().then((r) => { if (here && r.ok) setOpen(r.data.open); }); return () => { here = false; }; }, []);
  const picture = useAuthedImage(open ? CARD_PICTURE : null).src;
  return { open, name, picture };
}

export function ProjectViewCard({ card, onOpen }: { card: ReturnType<typeof useProjectCard>; onOpen: (to: Target) => void }) {
  if (!card.open) return null;
  return (
    <Scene testId="project-3d" title={card.name ?? "The project in 3D"} picture={card.picture} film={PROJECT_FILM}
      action={<Button variant="primary" onClick={() => onOpen({ view: "dashboard", id: VIEW_3D })}>Open the 3D view</Button>} />
  );
}
