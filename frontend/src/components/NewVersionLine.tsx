/** One line at the foot of the page: the app was updated while this tab was open. */
import { Button } from "./kit/Kit";

export function NewVersionLine({ onLoad }: { onLoad: () => void }) {
  return (
    <div role="status" data-testid="new-version" className="kit-notice kit-notice--info fixed bottom-4 left-1/2 z-30 flex w-max max-w-[calc(100vw-2rem)] -translate-x-1/2 flex-wrap items-center gap-3 shadow-lg">
      <span>A new version is ready. Finish what you are typing first: unsaved text is not kept.</span>
      <Button variant="primary" size="sm" onClick={onLoad}>Load it</Button>
    </div>
  );
}
