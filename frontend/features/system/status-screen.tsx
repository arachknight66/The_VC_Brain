import type { ReactNode } from "react";
import { SiteFooter, SiteHeader } from "./site-chrome";

/** Full-page state for a route that cannot be shown: missing, crashed or refused. */
export function StatusScreen({ title, children, actions, record, reference }: {
  title: string;
  children: ReactNode;
  actions: ReactNode;
  record: ReactNode;
  reference?: string;
}) {
  return (
    <div className="site-page">
      <SiteHeader />
      <main className="site-wrap">
        <div className="status-screen">
          <div>
            <h1>{title}</h1>
            <p className="status-lede">{children}</p>
            <div className="status-actions">{actions}</div>
            {reference && <p className="status-reference">Reference for support: {reference}</p>}
          </div>
          {record}
        </div>
      </main>
      <SiteFooter />
    </div>
  );
}
