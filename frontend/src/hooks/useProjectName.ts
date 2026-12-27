/** The project's name (`/api/project-view/name`), null until it is known or where this computer holds none. */
import { useEffect, useState } from "react";

import { projectName } from "../api/projectView";

export function useProjectName(): string | null {
  const [name, setName] = useState<string | null>(null);
  useEffect(() => { let here = true; void projectName().then((n) => { if (here) setName(n); }); return () => { here = false; }; }, []);
  return name;
}
