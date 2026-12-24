"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Brand, Loading, Notice, styles } from "../../components/ui/ws-ui";
import { errorMessage } from "../../lib/ws-session";
import { useAuth } from "./ws-auth-provider";

export function AuthForm({ register = false }: { register?: boolean }) {
  const { client, state } = useAuth();
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState(false);

  useEffect(() => {
    if (state.status === "authenticated") router.replace("/dashboard");
  }, [state.status, router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      if (
        register &&
        ([...password].length < 12 || [...password].length > 128)
      ) {
        setError("Use a password between 12 and 128 characters.");
        return;
      }
      if (register) {
        await client.register({
          email: email.trim(),
          password,
          full_name: name.trim(),
        });
        setCreated(true);
      } else {
        await client.login({ email: email.trim(), password });
        router.replace("/dashboard");
      }
      setPassword("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.authPage}>
      <aside className={styles.authVisual}>
        <Brand />
        <div>
          <h1>Your team’s knowledge, in one place.</h1>
          <p>Organize workspaces and collaborate with your team.</p>
          <div className={styles.diagram} aria-hidden="true">
            <div>
              <b>Team workspace</b>
              <span />
              <span />
            </div>
            <div>
              <b>Documents</b>
              <span />
              <span />
            </div>
            <div>
              <b>Members</b>
              <span />
              <span />
            </div>
          </div>
        </div>
        <footer>WorkSphere AI · Enterprise knowledge platform</footer>
      </aside>
      <main className={styles.authFormSide}>
        <section className={styles.authCard} aria-labelledby="auth-title">
          <div className={styles.mobileBrand}>
            <Brand />
          </div>
          {state.status === "loading" || state.status === "authenticated" ? (
            <Loading label="Checking your session…" />
          ) : (
            <>
              <h2 id="auth-title">
                {register ? "Create your account" : "Welcome back"}
              </h2>
              <p>
                {register
                  ? "Get started with your first workspace."
                  : "Sign in to your WorkSphere AI account."}
              </p>
              {created ? (
                <>
                  <Notice>
                    Account created successfully. You can now sign in.
                  </Notice>
                  <p className={styles.switch}>
                    <Link href="/login">Continue to sign in →</Link>
                  </p>
                </>
              ) : (
                <form className={styles.form} onSubmit={submit}>
                  {state.status === "unavailable" && (
                    <Notice error>
                      We could not restore your session. Check the API
                      connection or sign in again.
                    </Notice>
                  )}
                  {error && <Notice error>{error}</Notice>}
                  {register && (
                    <div className={styles.field}>
                      <label htmlFor="ws-name">Full name</label>
                      <input
                        id="ws-name"
                        autoComplete="name"
                        maxLength={150}
                        required
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                      />
                    </div>
                  )}
                  <div className={styles.field}>
                    <label htmlFor="ws-email">Email address</label>
                    <input
                      id="ws-email"
                      type="email"
                      autoComplete="email"
                      maxLength={320}
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="you@example.com"
                    />
                  </div>
                  <div className={styles.field}>
                    <label htmlFor="ws-password">Password</label>
                    <input
                      id="ws-password"
                      type="password"
                      autoComplete={
                        register ? "new-password" : "current-password"
                      }
                      maxLength={256}
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                    {register && (
                      <small>
                        At least 12 characters. Choose a unique password.
                      </small>
                    )}
                  </div>
                  <button
                    type="submit"
                    className={styles.primary}
                    disabled={busy}
                  >
                    {busy
                      ? "Please wait…"
                      : register
                        ? "Create account"
                        : "Sign in"}
                  </button>
                </form>
              )}
              {!created && (
                <p className={styles.switch}>
                  {register
                    ? "Already have an account? "
                    : "New to WorkSphere? "}
                  <Link href={register ? "/login" : "/register"}>
                    {register ? "Sign in" : "Create account"}
                  </Link>
                </p>
              )}
            </>
          )}
        </section>
      </main>
    </div>
  );
}
