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
import { useId, useState, type FormEvent } from "react";

import { SIGN_IN_ENDED_LINE, clearSignInEnded, useSignInEndedOnStart } from "../components/review/workspace/startFailures";
import type { SessionExpired } from "../hooks/useSessionExpiry";
import type { LoginRequest, Me } from "../types/api";
import { Button, Fold, LinkButton, Tag } from "../components/kit/Kit";
import { NEW_LOOK } from "../look";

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
    <div role="status" className="mb-4 rounded-[var(--radius-xs)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-sm text-warn-500">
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
    /* THE FIRST SCREEN A CLIENT SEES, and it was the weakest in the app: a
       bare form floating on the page ground with no container, headed "Sign
       in" and nothing else - a reader arriving cold could not tell what the
       product was. The form is now on a raised card, under the product's own
       name, with the two sentences that make this product different (it is
       local, and your role decides what you see) where they will actually be
       read.

       The card is `bg-ink-800` on `ink-900`: the same raised-surface step the
       Dashboard tiles use, so this screen belongs to the same system rather
       than looking like a login bolted on. */
    <main className="flex min-h-screen w-full items-center justify-center px-4 py-12">
      <div className="w-full max-w-md">
        <div className="mb-5 text-center">
          <h1 className="text-2xl font-semibold tracking-tight text-slateish-100">
            RAG Intelligence System
          </h1>
        </div>

        <div className={NEW_LOOK ? "kit-card" : "rounded-[var(--radius-lg)] border border-ink-700 bg-ink-800 px-6 py-6 shadow-lg shadow-black/20"}>
          <header className="mb-5 flex items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-semibold text-slateish-200">Sign in</h2>
              <p className="mt-1 text-sm leading-relaxed text-slateish-400">
                Local accounts only. Your role decides which documents you can see.
              </p>
            </div>
            <ConnectionLine connected={connected} />
          </header>

      {endedOnStart && (
        <p role="status" data-testid="sign-in-ended-on-start" className="mb-4 rounded-[var(--radius-xs)] border border-warn-500/50 bg-warn-500/10 px-3 py-2 text-sm text-warn-500">
          {SIGN_IN_ENDED_LINE}.
        </p>
      )}
      {expired && <ExpiredNotice unsaved={expired.unsaved} />}

      <form onSubmit={submit} noValidate className="space-y-4" aria-describedby={errorId}>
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
          {resetOpen && (
            <form
              className="mt-4 space-y-3 border-t border-ink-600 pt-4"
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
              <p className="text-xs text-slateish-400">
                Enter the one-time code from your administrator. It expires after 24 hours.
              </p>
              <label className="block text-xs font-medium text-slateish-300">
                One-time reset code
                <input required value={resetToken} onChange={(e) => setResetToken(e.target.value)}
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
        </div>

        {/* Outside the card, quieter: these are properties of the deployment,
            not instructions for signing in. They stay because they are the two
            facts a security reviewer checks first, and burying them in a
            tooltip would be hiding the product's best argument. */}
        {NEW_LOOK ? (
          // two short lines, the rest folded (owner, 27 Nov 2026 08:45: the long grey paragraph was hard to read)
          <div className="mt-5 text-sm text-slateish-300">
            <p>You stay signed in for 8 hours or until you sign out. On a shared computer, sign out.</p>
            <Fold title="More about sign-in">
              <p>
                Your sign-in is kept in a protected browser cookie that this page cannot read. It survives closing the browser, and
                reloading the page does not sign you out. Over plain http on a network address the server keeps no cookie, and then a
                reload does sign you out.
              </p>
            </Fold>
          </div>
        ) : (
        <p className="mt-5 text-xs leading-relaxed text-slateish-400">
          Your sign-in is kept in a protected browser cookie that this page cannot
          read. It lasts 8 hours or until you sign out, and it survives closing the
          browser: on a shared computer, sign out. Reloading the page does not sign
          you out. Over plain http on a network address the server keeps no
          cookie, and then a reload does sign you out.
        </p>
        )}
        {/* Whether Claude is switched on is not knowable before sign-in (the
            status route needs a session), so this states both halves, in the
            words the sidebar uses once signed in (CLAUDE.md rule 1). */}
        <p className="mt-2 text-xs text-slateish-500">
          Your documents are stored on this machine. When Claude is switched on,
          the parts of pages an answer needs are sent to it.
        </p>
      </div>
    </main>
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

export function RoleBadge({ me, onLogout }: { me: Me | null; onLogout: () => void }) {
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
  /* STACKED, NOT SIDE BY SIDE. In a 256px sidebar the row layout put the name
     and two role chips in one flex child and "Sign out" in another, so the
     button was squeezed to its minimum width and broke across two lines - a
     two-line button reads as a layout fault. The identity gets the full width
     and the action sits under it, which also puts a destructive control where
     it will not be hit while reaching for a role chip. */
  return (
    <div className="text-xs">
      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
        <span className="font-medium text-slateish-200">{me.display_name}</span>
        {me.roles.length === 0 ? (
          <span className="text-slateish-500">no roles</span>
        ) : (
          me.roles.map((r) => <Tag key={r}>{roleWords(r)}</Tag>)
        )}
      </div>
      <button
        type="button"
        onClick={onLogout}
        className="mt-2 w-full rounded-[var(--radius-xs)] border border-ink-600 px-2.5 py-1 text-xs text-slateish-300 motion-safe:transition-colors hover:bg-ink-700"
      >
        Sign out
      </button>
    </div>
  );
}
