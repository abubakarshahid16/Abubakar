import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import "./look.css";
import App from "./App.tsx";
import { ErrorBoundary } from "./components/ErrorBoundary.tsx";
import { keepOutsideWritersOut } from "./noOutsideWriters.ts";

keepOutsideWritersOut(); // before anything is drawn

// The preview app is started with VITE_PREVIEW_LABEL: it is never mistaken for the live one (owner, 23 Dec 2026).
const preview = import.meta.env.VITE_PREVIEW_LABEL;
if (preview) document.title = `${preview}: ${document.title}`;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {preview && (
      <div role="note" className="fixed bottom-2 left-1/2 z-50 -translate-x-1/2 rounded bg-amber-400 px-3 py-1 text-sm font-semibold text-black shadow">
        {preview}: practice data, not the live app
      </div>
    )}
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
