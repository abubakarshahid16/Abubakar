/** One line at the foot of the page: the app was updated while this tab was open. "Later" puts it away for ten minutes. */
import { useEffect, useState } from "react";

import { Button } from "./kit/Kit";

const LATER_MS = 600_000;

export function NewVersionLine({ onLoad }: { onLoad: () => void }) {
  const [later, setLater] = useState(false);
  useEffect(() => {
    if (!later) return undefined;
    const timer = window.setTimeout(() => setLater(false), LATER_MS);
    return () => window.clearTimeout(timer);
  }, [later]);
  if (later) return null;
  return (
    <div role="status" data-testid="new-version" className="new-version">
      <span>A new version is ready. Text you have not saved is not kept.</span>
      <Button variant="primary" size="sm" onClick={onLoad}>Load it</Button>
      <Button size="sm" onClick={() => setLater(true)}>Later</Button>
    </div>
  );
}
