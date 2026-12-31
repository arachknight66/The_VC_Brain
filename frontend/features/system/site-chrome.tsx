import type { ReactNode } from "react";
import Link from "next/link";
import { BrandMark } from "../workspace/brand-mark";

export function SiteBrand() {
  return (
    <Link href="/" className="site-brand">
      <BrandMark size={24} />
      The VC Brain
    </Link>
  );
}

export function SiteHeader({ nav, actions }: { nav?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="site-header">
      <div className="site-wrap">
        <SiteBrand />
        {nav && <nav className="site-nav" aria-label="Main">{nav}</nav>}
        {actions && <div className="site-header-actions">{actions}</div>}
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="site-wrap">
        <span>The VC Brain is a research aid, not investment advice.</span>
        <nav aria-label="Legal">
          <Link href="/legal/privacy">Privacy</Link>
          <Link href="/legal/terms">Terms</Link>
          <Link href="/legal/subprocessors">Subprocessors</Link>
        </nav>
      </div>
    </footer>
  );
}
