import { GOOGLE_LOGIN_URL } from "../services/api"

export function GoogleSignIn({ children = "Sign in with Google" }) {
  return <a className="button google-signin" href={GOOGLE_LOGIN_URL}>
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
      <path fill="currentColor" d="M21.6 12.2c0-.7-.1-1.5-.2-2.2H12v4.1h5.4c-.5 2.4-2.6 4.1-5.4 4.1a6.2 6.2 0 1 1 0-12.4c1.5 0 2.9.5 4 1.5l3-3A10.4 10.4 0 1 0 12 22.4c5.9 0 9.6-4.2 9.6-10.2z" />
    </svg>{children}
  </a>
}

export default function AuthControls({ account, loginFailed }) {
  const { user, status, retrySession, signOut, signingOut, logoutError } = account
  const name = user?.display_name || user?.email || "Signed in with Google"

  return <section aria-label="Account" className="account">
    {loginFailed && <p role="alert">Google sign-in failed. Please try again.</p>}
    {status === "loading" && <p role="status">Checking sign-in...</p>}
    {status === "error" && <>
      <p role="alert">Could not check your sign-in status.</p>
      <button className="button" onClick={retrySession}>Try again</button>
    </>}
    {status === "ready" && !user && <GoogleSignIn />}
    {user && <>
      <div className="identity"><span className="avatar" aria-hidden="true">{name.trim().slice(0, 1).toUpperCase()}</span>
        <strong>{name}</strong>
        <button className="text-button" onClick={signOut} disabled={signingOut}>{signingOut ? "Signing out..." : "Sign out"}</button>
      </div>
      {logoutError && <p role="alert">Could not sign out. Reload the page and try again.</p>}
    </>}
  </section>
}
