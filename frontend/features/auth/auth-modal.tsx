"use client";

import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import Link from "next/link";
import { BrandMark } from "../workspace/brand-mark";
import { SignInPanel, type AuthMode } from "./sign-in-panel";
import styles from "./auth-modal.module.css";

export function AuthModal({
  open,
  onClose,
  googleHref,
  microsoftHref,
  microsoftEnabled,
  initialMode = "magic",
  selectedPlan,
  authError,
}: {
  open: boolean;
  onClose: () => void;
  googleHref: string;
  microsoftHref: string;
  microsoftEnabled: boolean;
  initialMode?: AuthMode;
  selectedPlan?: string | null;
  authError?: string;
}) {
  const closeRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  const isSignup = initialMode === "signup";
  const loginQuery = new URLSearchParams();
  if (initialMode !== "magic") loginQuery.set("mode", initialMode);
  if (selectedPlan) loginQuery.set("plan", selectedPlan);
  const fullLoginHref = loginQuery.toString() ? `/login?${loginQuery.toString()}` : "/login";

  return (
    <div
      className={styles.backdrop}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className={styles.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="auth-modal-title"
      >
        <div className={styles.header}>
          <div className={styles.brandRow}>
            <span className={styles.brandBadge}>
              <BrandMark size={28} />
            </span>
            <span className={styles.brandName}>The VC Brain</span>
          </div>
          <button
            ref={closeRef}
            type="button"
            className={styles.closeButton}
            onClick={onClose}
            aria-label="Close sign-in dialog"
          >
            <X size={18} strokeWidth={1.75} />
          </button>
        </div>

        <div className={styles.intro}>
          <h2 id="auth-modal-title">
            {isSignup ? "Create your private fund workspace" : "Sign in to The VC Brain"}
          </h2>
          <p>
            {isSignup
              ? "Start on the Free tier with zero credit card required. Launch a private, isolated fund workspace in under a minute."
              : "Access your fund dossiers, claim ledgers, Investor Chat, and IC memos."}
          </p>
          {selectedPlan && (
            <div className={styles.planTag}>
              Preview tier selected: <strong>{selectedPlan}</strong> (paid billing paused during preview)
            </div>
          )}
        </div>

        <SignInPanel
          key={`${initialMode}-${selectedPlan ?? "default"}`}
          googleHref={googleHref}
          microsoftHref={microsoftHref}
          microsoftEnabled={microsoftEnabled}
          initialMode={initialMode}
          authError={authError}
          bare
        />

        <div className={styles.footer}>
          <span>Prefer a full-page sign-in view?</span>
          <Link href={fullLoginHref} onClick={onClose}>
            Open dedicated login
          </Link>
        </div>
      </div>
    </div>
  );
}
