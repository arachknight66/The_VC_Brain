"use client";

import { useEffect, useRef } from "react";
import { ChevronsUpDown, FolderPlus, LogOut, Rows3 } from "lucide-react";
import Link from "next/link";
import { labelizeJob } from "./types";

export function AccountMenu({ displayName, email, role, density, onToggleDensity }: {
  displayName: string;
  email: string;
  role: string;
  density: "comfortable" | "compact";
  onToggleDensity: () => void;
}) {
  const menu = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const close = (event: Event) => {
      const element = menu.current;
      if (!element?.open) return;
      if (event instanceof KeyboardEvent) {
        if (event.key !== "Escape") return;
        element.open = false;
        element.querySelector("summary")?.focus();
      } else if (!element.contains(event.target as Node)) {
        element.open = false;
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, []);

  const initials = displayName
    .split(/\s+/)
    .map((part) => part.replace(/[^\p{L}\p{N}]/gu, "")[0])
    .filter(Boolean)
    .slice(0, 2)
    .join("")
    .toUpperCase() || "VC";

  return <details className="account-menu" ref={menu}>
    <summary aria-label={`Account menu for ${displayName}`}>
      <span className="avatar" aria-hidden="true">{initials}</span>
      <span className="account-name">
        <strong>{displayName}</strong>
        <small>{role ? labelizeJob(role) : "Signed in"}</small>
      </span>
      <ChevronsUpDown size={14} strokeWidth={1.5} />
    </summary>
    <div className="account-popover">
      <p>Signed in as<br />{email}</p>
      <hr />
      <button type="button" className="menu-item" onClick={onToggleDensity}><Rows3 size={16} strokeWidth={1.5} />Use {density === "compact" ? "comfortable" : "compact"} spacing</button>
      <Link href="/onboarding" className="menu-item"><FolderPlus size={16} strokeWidth={1.5} />New workspace</Link>
      <hr />
      <form action="/api/auth/logout" method="post">
        <button type="submit" className="menu-item"><LogOut size={16} strokeWidth={1.5} />Sign out</button>
      </form>
    </div>
  </details>;
}
