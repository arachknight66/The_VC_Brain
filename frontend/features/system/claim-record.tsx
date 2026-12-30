import type { ReactNode } from "react";

export type ClaimTone = "good" | "caution" | "bad";

/**
 * A statement, what it was checked against, and what we found. The product
 * shows founders' claims this way, and holds its own error pages to the same form.
 */
export function ClaimRecord({ claim, checked, finding, tone, note }: {
  claim: string;
  checked: ReactNode;
  finding: string;
  tone: ClaimTone;
  note?: ReactNode;
}) {
  return (
    <figure className="claim-record" style={{ margin: 0 }}>
      <blockquote className="source-quote">
        <span className="marked">{claim}</span>
      </blockquote>
      <dl>
        <div><dt>Checked</dt><dd>{checked}</dd></div>
        <div><dt>Finding</dt><dd><span className={`status-tag ${tone}`}>{finding}</span></dd></div>
        {note && <div><dt>Note</dt><dd>{note}</dd></div>}
      </dl>
    </figure>
  );
}
