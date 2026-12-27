/**
 * Login screen. Rendered ABOVE the Shell, not inside it (design-authentication
 * section F): health stays unauthenticated, so the connection badge works here
 * and "backend offline" is distinguishable from "wrong password".
 *
 * Two rules this file exists to enforce:
 *  - ONE message for every credential failure. Unknown email and wrong password
 *    read identically, or the login page becomes an account-enumeration oracle.
 *    Rate limiting (429) is the single permitted exception: the user has to be
 *    told to wait, and 429 reveals nothing about which half was wrong.
 *  - The login lives in an HttpOnly cookie the server sets (order 164.2): the
 *    page holds no token, and a reload keeps you signed in for the token's 8
 *    hours. The screen says so, rather than letting the reader find out.
 *
 * Data flow is by props; this component calls no api.* function itself.
 */
import { APP_LINE, APP_NAME } from "../brand";
import { useId, useState, type CSSProperties, type FormEvent } from "react";

import { SIGN_IN_ENDED_LINE, clearSignInEnded, useSignInEndedOnStart } from "../components/review/workspace/startFailures";
import type { SessionExpired } from "../hooks/useSessionExpiry";
import type { LoginRequest, Me } from "../types/api";
import { Button, Fold, LinkButton } from "../components/kit/Kit";
import { NEW_LOOK } from "../look";
import "../components/kit/kitInsight.css"; // the band's colours
import { Film } from "../components/kit/Film";
import { PROJECT_FILM, SIGN_IN_PICTURE } from "../api/projectView";
import { useProjectName } from "../hooks/useProjectName";
import "./login.css";

export type LoginOutcome =
  | { ok: true }
  | { ok: false; kind?: "credentials" | "rate_limited" | "offline"; message?: string };

export type ResetOutcome = { ok: true } | { ok: false; message: string };

// The ONE string. Never branch on which half was wrong.
const CREDENTIALS_MESSAGE = "That email and password did not match an account.";
const MISSING_MESSAGE = "Enter your email and password.";
const RATE_LIMITED_MESSAGE =
  "Too many sign-in attempts. Wait a minute and try again.";
const OFFLINE_MESSAGE =
  "The app is not answering at the moment, so sign-in cannot be checked. This is not a password problem.";

/** Says why the form is here. The drafts are kept under the person's id, so
 *  "the same person" is part of the promise (App's keepOnlyDraftsOf). */
function ExpiredNotice({ unsaved }: { unsaved: number }) {
  return (
    <div role="status" className="kit-notice kit-notice--warn mb-4">
      <p>Sign-in expired, sign in again.</p>
      {unsaved > 0 && (
        <p className="mt-1">
          {unsaved === 1 ? "1 decision" : `${unsaved} decisions`} not saved yet are kept in this browser tab.
          Sign in again as the same person to get them back.
        </p>
      )}
    </div>
  );
}

export function LoginView({
  onLogin,
  onResetPassword = async () => ({ ok: false, message: "Password reset could not be completed." }),
  connected,
  expired = null,
}: {
  /** Resolves with ok:false and an optional kind. A `message` on a
   *  credentials failure is deliberately IGNORED so a backend that
   *  distinguishes unknown-email from wrong-password cannot leak it here. */
  onLogin: (req: LoginRequest) => Promise<LoginOutcome>;
  onResetPassword?: (token: string, password: string) => Promise<ResetOutcome>;
  connected: boolean;
  /** Why this form is showing when a sign-in ran out (order 4b); null otherwise. */
  expired?: SessionExpired | null;
}) {
  const project = useProjectName();
  const [photo, setPhoto] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetToken, setResetToken] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [resetMessage, setResetMessage] = useState<string | null>(null);
  const endedOnStart = useSignInEndedOnStart();
  const emailId = useId();
  const passwordId = useId();
  const errorId = useId();

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (submitting) return;
    setError(null);
    if (!connected) {
      setError(OFFLINE_MESSAGE);
      return;
    }
    // the button stays a real, enabled button (owner, 27 Nov 2026 08:45: a disabled "Sign in" read as plain grey text), so an
    // empty field is said in words here instead
    if (email.trim().length === 0 || password.length === 0) {
      setError(MISSING_MESSAGE);
      return;
    }
    setSubmitting(true);
    try {
      const result = await onLogin({ email: email.trim(), password });
      if (result.ok) clearSignInEnded();
      if (!result.ok) {
        if (result.kind === "rate_limited") setError(result.message ?? RATE_LIMITED_MESSAGE);
        else if (result.kind === "offline") setError(OFFLINE_MESSAGE);
        else setError(CREDENTIALS_MESSAGE);
      }
    } catch {
      // A thrown error is a transport failure, not a credential verdict.
      setError(OFFLINE_MESSAGE);
    } finally {
      setSubmitting(false);
      setPassword("");
    }
  };

  const disabled = submitting;

  return (
    /* THE FIRST SCREEN A MANAGER SEES (owner, 25 Dec 2026: a small box in an empty grey page). The app's name and what it is for stand on
       the Dashboard's dark band, the form beside them, or under them where the window is narrow. Nobody has signed in yet, so no
       client name and no figure stands here; of the project only its name (owner, 27 Dec 2026), where this computer holds one. */
    <main className="sign-in">
      <div className="sign-in__band" data-photo={photo || undefined} data-named={project ? true : undefined}>
        {/* a still picture of the project where this computer holds one (owner, 27 Dec 2026): no names or figures in it. It lies behind
            the words and comes in when it is loaded, so nothing moves; without it the page stays as it is */}
        <img className="sign-in__photo" src={SIGN_IN_PICTURE} alt="" onLoad={() => setPhoto(true)} onError={() => setPhoto(false)} />
        {photo ? <Film src={PROJECT_FILM} className="sign-in__photo" /> : null}
        <div className="sign-in__words">
          <h1>{APP_NAME}</h1>
          <p className="sign-in__line">{APP_LINE}</p>
          <p>Find project documents, answer contractor questions and check submittals. Every answer names its document and page.</p>
        </div>
        <Picture />
        {project ? <p className="sign-in__project" style={{ "--letters": Math.max(project.length, 10) } as CSSProperties}>{project}</p> : null}
      </div>
      <div className="sign-in__side">
        <div className="sign-in__form">
          <header className="mb-6 flex items-start justify-between gap-4">
            <div>
              <h2>{resetOpen ? "Set or reset password" : "Sign in"}</h2>
              <p className="mt-1 text-sm leading-relaxed text-slateish-400">
                {resetOpen ? "Enter the one-time code from your administrator. It expires after 24 hours." : "Your role decides which documents you can see."}
              </p>
            </div>
            <ConnectionLine connected={connected} />
          </header>

      {endedOnStart && (
        <p role="status" data-testid="sign-in-ended-on-start" className="kit-notice kit-notice--warn mb-4">
          {SIGN_IN_ENDED_LINE}.
        </p>
      )}
      {expired && <ExpiredNotice unsaved={expired.unsaved} />}

      <form onSubmit={submit} noValidate hidden={resetOpen} className="space-y-4" aria-describedby={errorId}>
        <div>
          <label htmlFor={emailId} className="block text-xs font-medium text-slateish-300">
            Email
          </label>
          <input
            id={emailId}
            name="email"
            type="email"
            autoComplete="username"
            inputMode="email"
            required
            disabled={disabled}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={NEW_LOOK ? "kit-input mt-1 w-full" : "mt-1 w-full rounded-[var(--radius-xs)] border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-slateish-200 placeholder:text-slateish-500 disabled:opacity-40"}
          />
        </div>

        <div>
          <label htmlFor={passwordId} className="block text-xs font-medium text-slateish-300">
            Password
          </label>
          <input
            id={passwordId}
            name="password"
            type="password"
            autoComplete="current-password"
            required
            disabled={disabled}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={NEW_LOOK ? "kit-input mt-1 w-full" : "mt-1 w-full rounded-[var(--radius-xs)] border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-slateish-200 disabled:opacity-40"}
          />
        </div>

        {/* The single error region. aria-live so a screen reader hears the
            verdict without focus moving; role=alert for the same reason. */}
        {/* the new look: no empty slot while there is nothing to say (H's gate: a 50px gap above Sign in), the region kept for a
            screen reader; the message in the kit's notice shape, not a red pill */}
        <div id={errorId} role="alert" aria-live="assertive" className={NEW_LOOK ? (error ? undefined : "sr-only") : "min-h-[1.25rem]"}>
          {error && (NEW_LOOK ? (
            <p className="kit-notice kit-notice--problem">{error}</p>
          ) : (
            <p className="rounded-[var(--radius-xs)] border border-danger-500/50 bg-danger-500/10 px-3 py-2 text-sm text-danger-500">
              <span aria-hidden="true">! </span>
              {error}
            </p>
          ))}
        </div>

        {NEW_LOOK ? (
          // the kit's primary button (owner, 27 Nov 2026 08:45: "Sign in" looked like plain grey text)
          <Button variant="primary" type="submit" disabled={disabled} aria-busy={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </Button>
        ) : (
        <button
          type="submit"
          disabled={disabled || email.length === 0 || password.length === 0}
          aria-busy={submitting}
          className="w-full rounded-[var(--radius-xs)] bg-signal-500/20 px-4 py-2 text-sm font-medium text-signal-300 ring-1 ring-signal-500/50 hover:bg-signal-500/30 disabled:opacity-40"
        >
          {submitting ? "Signing in…" : "Sign in"}
        </button>
        )}
      </form>
          {resetOpen && (
            <form
              className="space-y-4"
              onSubmit={async (event) => {
                event.preventDefault();
                setResetMessage(null);
                if (newPassword !== confirmPassword) {
                  setResetMessage("The two passwords do not match.");
                  return;
                }
                const result = await onResetPassword(resetToken.trim(), newPassword);
                if (result.ok) {
                  setResetToken("");
                  setNewPassword("");
                  setConfirmPassword("");
                  setResetMessage("Password saved. You can now sign in.");
                } else setResetMessage(result.message);
              }}
            >
              <label className="block text-xs font-medium text-slateish-300">
                One-time reset code
                {/* the button that opens this form stands under it: the first field takes the focus */}
                <input autoFocus required value={resetToken} onChange={(e) => setResetToken(e.target.value)}
                  autoComplete="one-time-code"
                  className={NEW_LOOK ? "kit-input mt-1 w-full" : "mt-1 w-full rounded-[var(--radius-xs)] border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-slateish-200"} />
              </label>
              <label className="block text-xs font-medium text-slateish-300">
                New password
                <input required minLength={12} type="password" value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)} autoComplete="new-password"
                  className={NEW_LOOK ? "kit-input mt-1 w-full" : "mt-1 w-full rounded-[var(--radius-xs)] border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-slateish-200"} />
              </label>
              <label className="block text-xs font-medium text-slateish-300">
                Confirm new password
                <input required minLength={12} type="password" value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)} autoComplete="new-password"
                  className={NEW_LOOK ? "kit-input mt-1 w-full" : "mt-1 w-full rounded-[var(--radius-xs)] border border-ink-600 bg-ink-900 px-3 py-2 text-sm text-slateish-200"} />
              </label>
              {resetMessage && <p role="status" className="text-sm text-slateish-300">{resetMessage}</p>}
              {NEW_LOOK ? <Button variant="primary" type="submit">Save new password</Button> : (
              <button type="submit" className="w-full rounded-[var(--radius-xs)] bg-signal-500/20 px-4 py-2 text-sm font-medium text-signal-300 ring-1 ring-signal-500/50">
                Save new password
              </button>
              )}
            </form>
          )}
          {NEW_LOOK ? (
            <p className="mt-3 text-center">
              <LinkButton tone="action" size="sm" onClick={() => { setResetOpen((open) => !open); setResetMessage(null); }}>
                {resetOpen ? "Back to sign in" : "Set or reset password"}
              </LinkButton>
            </p>
          ) : (
          <button
            type="button"
            onClick={() => { setResetOpen((open) => !open); setResetMessage(null); }}
            className="mt-3 w-full text-center text-sm text-signal-300 underline underline-offset-4"
          >
            {resetOpen ? "Back to sign in" : "Set or reset password"}
          </button>
          )}
          <div className="sign-in__after">
            <p>You stay signed in for 8 hours or until you sign out. On a shared computer, sign out.</p>
            <Fold title="More about sign-in">
              <p>
                Your sign-in is kept in a protected browser cookie that this page cannot read. It survives closing the browser, and
                reloading the page does not sign you out. Over plain http on a network address the server keeps no cookie, and then a
                reload does sign you out.
              </p>
              <p className="mt-2">The AI reads the parts of your documents that an answer needs.</p>
            </Fold>
          </div>
        </div>
      </div>
    </main>
  );
}

/** What the app does, drawn: a line found on a page, and the answer that names it. Only a picture: no words, no figures. */
function Picture() {
  return (
    <svg className="sign-in__picture" viewBox="0 0 520 300" aria-hidden="true" focusable="false">
      <g className="sign-in__sheet"><rect x="62" y="20" width="184" height="236" rx="12" /></g>
      <g className="sign-in__sheet"><rect x="42" y="34" width="184" height="236" rx="12" /></g>
      <g className="sign-in__sheet sign-in__sheet--top"><rect x="22" y="48" width="184" height="236" rx="12" /></g>
      <g className="sign-in__line">
        <rect x="44" y="72" width="84" height="10" rx="5" /><rect x="44" y="102" width="140" height="6" rx="3" /><rect x="44" y="120" width="126" height="6" rx="3" />
        <rect x="44" y="188" width="140" height="6" rx="3" /><rect x="44" y="206" width="112" height="6" rx="3" /><rect x="44" y="224" width="134" height="6" rx="3" /><rect x="44" y="242" width="76" height="6" rx="3" />
      </g>
      <g className="sign-in__found"><rect x="36" y="140" width="156" height="34" rx="7" /><path d="M192 157 C 250 157 238 128 292 128" /><circle cx="292" cy="128" r="5" /></g>
      <g className="sign-in__answer">
        <rect x="292" y="72" width="206" height="136" rx="14" />
        <circle cx="322" cy="104" r="13" /><path d="M316 104.500 l4.500 4.500 l8 -9" />
      </g>
      <g className="sign-in__line sign-in__line--answer"><rect x="346" y="99" width="104" height="10" rx="5" /><rect x="312" y="134" width="164" height="6" rx="3" /><rect x="312" y="150" width="138" height="6" rx="3" /></g>
      <rect className="sign-in__source" x="312" y="172" width="96" height="20" rx="10" />
    </svg>
  );
}

/** A reduced copy of the Shell's badge for the two states that matter here.
 *  Text as well as colour: "offline" is the word, not just an amber dot. */
function ConnectionLine({ connected }: { connected: boolean }) {
  return connected ? (
    <span className="flex shrink-0 items-center gap-2 text-xs text-signal-400" role="status">
      <span aria-hidden className="h-2 w-2 rounded-[var(--radius-full)] bg-signal-500" />
      Connected
    </span>
  ) : (
    <span
      className="flex shrink-0 items-center gap-2 text-xs font-medium text-warn-500"
      role="status"
      aria-live="assertive"
    >
      <span aria-hidden className="h-2 w-2 rounded-[var(--radius-full)] bg-warn-500" />
      Not answering
    </span>
  );
}

/**
 * Role badge for the shell header. Under auth_mode="disabled" there is no user,
 * and it says so quietly - never a placeholder name, because a made-up
 * "Administrator" on a report or a screen is a false attribution.
 */
/** A role in everyday words (owner's 03:30 list, H: "TECHNICAL_QUERY_REVIEWER" and "IT ADMIN" in capitals were system words in the
 *  menu). A known role has its own words; any other loses its underscores and capitals. The kit's neutral tag, never a status colour. */
const ROLE_WORDS: Record<string, string> = {
  admin: "Administrator",
  it: "IT",
  technical_query_reviewer: "Query reviewer",
};
export function roleWords(role: string): string {
  const known = ROLE_WORDS[role.trim().toLowerCase()];
  if (known) return known;
  const plain = role.trim().replace(/[_-]+/g, " ").toLowerCase();
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

export function RoleBadge({ me, onLogout, named = true }: { me: Me | null; onLogout: () => void; /** False where the name stands just above. */ named?: boolean }) {
  if (me === null) {
    // Not role="status". A live region announces CHANGES, and this text never
    // changes - it is a standing label about the deployment. As a status it
    // also collided with the real status messages elsewhere on screen, so a
    // screen reader heard it interrupt them.
    return (
      <span className="text-xs text-slateish-500">
        Sign-in is off on this computer: everyone sees every document
      </span>
    );
  }
  /* TWO SHORT LINES AND THE BUTTON BESIDE THEM (owner, 25 Dec 2026: the foot of the menu took so much room that the menu scrolled).
     The roles are plain words, so nothing squeezes the button; it never breaks across lines. */
  return (
    <div className="flex items-center justify-between gap-2 text-xs">
      <div className="min-w-0">
        {named ? <span className="block truncate font-medium text-slateish-200">{me.display_name}</span> : <span className="block font-medium text-slateish-200">What you may do</span>}
        <span className="block text-slateish-500">{me.roles.length === 0 ? "no roles" : me.roles.map((r, i) => <span key={r}>{i ? ", " : ""}<span>{roleWords(r)}</span></span>)}</span>
      </div>
      <button
        type="button"
        onClick={onLogout}
        className="shrink-0 whitespace-nowrap rounded-[var(--radius-xs)] border border-ink-600 px-2.5 py-1 text-xs text-slateish-300 motion-safe:transition-colors hover:bg-ink-700"
      >
        Sign out
      </button>
    </div>
  );
}
