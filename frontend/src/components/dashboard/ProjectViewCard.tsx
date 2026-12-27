/** The way to the 3D view of the project (owner, 27 Dec 2026): one card, only for who may open it. The view itself loads when it is opened. */
import { useEffect, useState } from "react";

import { projectView } from "../../api/projectView";
import { useProjectName } from "../../hooks/useProjectName";
import { VIEW_3D } from "../../routing";
import { Button } from "../kit/Kit";
import { Insight } from "../kit/KitInsight";
import type { Target } from "./needsYou";

export function ProjectViewCard({ onOpen }: { onOpen: (to: Target) => void }) {
  const [open, setOpen] = useState(false);
  const name = useProjectName();
  useEffect(() => { let here = true; void projectView().then((r) => { if (here && r.ok) setOpen(r.data.open); }); return () => { here = false; }; }, []);
  if (!open) return null;
  return (
    <Insight testId="project-3d" title={name ? `${name} in 3D` : "See the project in 3D"} note="Turn, zoom and press the places to see what belongs where. A concept picture, not the approved layout.">
      <div className="kit-ask"><Button variant="primary" onClick={() => onOpen({ view: "dashboard", id: VIEW_3D })}>Open the 3D view</Button></div>
    </Insight>
  );
}
