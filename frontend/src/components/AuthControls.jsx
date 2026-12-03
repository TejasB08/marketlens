import { GOOGLE_LOGIN_URL } from "../services/api"

export function GoogleSignIn({ children = "Sign in with Google" }) {
  return (
    <a href={GOOGLE_LOGIN_URL} style={{
      display: "inline-block", padding: "6px 10px", border: "1px solid #0066cc",
      borderRadius: 6, color: "#0066cc", fontWeight: 500, textDecoration: "none",
    }}>
      {children}
    </a>
  )
}

export default function AuthControls({ account, loginFailed }) {
  const { user, status, retrySession, signOut, signingOut, logoutError } = account

  return (
    <section aria-label="Account" style={{ padding: "12px 20px", borderBottom: "1px solid #ccc" }}>
      {loginFailed && <p role="alert" style={{ color: "#b00020", marginTop: 0 }}>
        Google sign-in failed. Please try again.
      </p>}
      {status === "loading" && <span role="status">Checking sign-in...</span>}
      {status === "error" && (
        <>
          <p role="alert" style={{ marginTop: 0 }}>Could not check your sign-in status.</p>
          <button onClick={retrySession}>Try again</button>
        </>
      )}
      {status === "ready" && !user && <GoogleSignIn />}
      {user && (
        <>
          <div style={{ overflowWrap: "anywhere", marginBottom: 8 }}>
            {user.display_name || user.email || "Signed in with Google"}
          </div>
          <button onClick={signOut} disabled={signingOut}>{signingOut ? "Signing out..." : "Sign out"}</button>
          {logoutError && <p role="alert" style={{ color: "#b00020", marginBottom: 0 }}>
            Could not sign out. Reload the page and try again.
          </p>}
        </>
      )}
    </section>
  )
}
