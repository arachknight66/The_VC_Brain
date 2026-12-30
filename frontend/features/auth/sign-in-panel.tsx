"use client";

import { type FormEvent, useState } from "react";
import { KeyRound, Lock, Mail } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import styles from "./sign-in-panel.module.css";

export type AuthMode = "magic" | "signin" | "signup";

export function SignInPanel({
  googleHref,
  microsoftHref,
  microsoftEnabled,
  initialMode = "magic",
  authError,
  initialStatus,
  bare = false,
}: {
  googleHref: string;
  microsoftHref: string;
  microsoftEnabled: boolean;
  initialMode?: AuthMode;
  authError?: string;
  initialStatus?: string;
  bare?: boolean;
}) {
  const router = useRouter();
  const [mode, setMode] = useState<AuthMode>(initialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(authError ?? "");
  const [status, setStatus] = useState(initialStatus ?? "");
  const [previewUrl, setPreviewUrl] = useState("");

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setStatus("");
    setPreviewUrl("");
    try {
      if (mode === "magic") {
        const res = await fetch("/api/auth/email/magic-link", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email, return_to: "/" }),
        });
        const data = (await res.json().catch(() => ({}))) as {
          error?: string;
          delivery_mode?: string;
          preview_url?: string;
        };
        if (!res.ok) throw new Error(data.error || "Could not send sign-in link");
        if (data.delivery_mode === "unconfigured") {
          setError("Email delivery is not configured yet. Use Google to sign in for now.");
        } else {
          setStatus("Check your inbox for a one-time sign-in link (valid for 15 minutes).");
          if (data.preview_url) setPreviewUrl(data.preview_url);
        }
        return;
      }

      const endpoint = mode === "signup" ? "/api/auth/email/register" : "/api/auth/email/login";
      const payload = mode === "signup" ? { email, password, display_name: displayName } : { email, password };
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = (await res.json().catch(() => ({}))) as {
        error?: string;
        status?: string;
        preview_url?: string;
      };
      if (!res.ok) throw new Error(data.error || "Authentication failed");
      if (mode === "signup") {
        if (data.status === "unconfigured") {
          setError("Email delivery is not configured yet, so accounts cannot be confirmed. Use Google to sign up for now.");
        } else {
          setStatus("Check your inbox and open the confirmation link in this browser (valid for 15 minutes).");
          if (data.preview_url) setPreviewUrl(data.preview_url);
        }
        return;
      }
      router.refresh();
      router.push("/");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={bare ? `${styles.panel} ${styles.panelBare}` : styles.panel}>
      <div className={styles.oauthRow}>
        <Link prefetch={false} className={`primary-button ${styles.oauthButton}`} href={googleHref}>
          Continue with Google
        </Link>
        {microsoftEnabled && (
          <Link prefetch={false} className={`secondary-button ${styles.oauthButton}`} href={microsoftHref}>
            Continue with Microsoft
          </Link>
        )}
      </div>

      <p className={styles.assurance}>
        <Lock size={16} strokeWidth={1.5} />
        <span>
          Sign in with Google{microsoftEnabled ? ", Microsoft," : ""} or work email to create a private workspace or accept an invite
        </span>
      </p>

      <div className={styles.divider} role="separator">
        <span>or continue with email</span>
      </div>

      <div className={styles.modeTabs} role="group" aria-label="Email authentication method">
        <button
          type="button"
          className={styles.modeTab}
          aria-pressed={mode === "magic"}
          onClick={() => {
            setMode("magic");
            setError("");
            setStatus("");
          }}
        >
          Magic link
        </button>
        <button
          type="button"
          className={styles.modeTab}
          aria-pressed={mode === "signin"}
          onClick={() => {
            setMode("signin");
            setError("");
            setStatus("");
          }}
        >
          Sign in
        </button>
        <button
          type="button"
          className={styles.modeTab}
          aria-pressed={mode === "signup"}
          onClick={() => {
            setMode("signup");
            setError("");
            setStatus("");
          }}
        >
          Create account
        </button>
      </div>

      <form className={styles.form} onSubmit={(event) => void submit(event)}>
        {mode === "signup" && (
          <label className={styles.field}>
            <span>Full name</span>
            <input
              required
              type="text"
              maxLength={120}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              placeholder="Ada Partner"
              autoComplete="name"
            />
          </label>
        )}
        <label className={styles.field}>
          <span>Work email</span>
          <input
            required
            type="email"
            maxLength={320}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="partner@fund.vc"
            autoComplete="email"
          />
        </label>
        {mode !== "magic" && (
          <label className={styles.field}>
            <span>Password</span>
            <input
              required
              type="password"
              minLength={mode === "signup" ? 10 : 1}
              maxLength={128}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder={mode === "signup" ? "At least 10 characters" : "Enter password"}
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
            />
          </label>
        )}
        {error && (
          <p className={styles.error} role="alert">
            {error}
          </p>
        )}
        {status && (
          <p className={styles.status} role="status">
            {status}{" "}
            {previewUrl && (
              <a className={styles.previewLink} href={previewUrl}>
                Open local sign-in link
              </a>
            )}
          </p>
        )}
        <button className={`secondary-button ${styles.submitButton}`} type="submit" disabled={busy}>
          {mode === "magic" ? <Mail size={16} strokeWidth={1.5} /> : <KeyRound size={16} strokeWidth={1.5} />}
          <span>
            {busy
              ? "Working"
              : mode === "magic"
                ? "Send magic sign-in link"
                : mode === "signup"
                  ? "Create email account"
                  : "Sign in with email"}
          </span>
        </button>
      </form>
    </div>
  );
}
