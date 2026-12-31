import type { Metadata } from "next";
import Link from "next/link";
import { ClaimRecord } from "../features/system/claim-record";
import { StatusScreen } from "../features/system/status-screen";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <StatusScreen
      title="This page doesn’t exist"
      actions={<>
        <Link className="primary-button" href="/">Go to The VC Brain</Link>
        <Link className="secondary-button" href="/login">Sign in</Link>
      </>}
      record={<ClaimRecord
        claim="There is a page at this address."
        checked="Every page on this site"
        finding="Contradicted"
        tone="bad"
        note="Error 404"
      />}
    >
      The address may be mistyped, or the page may have moved. Your companies, notes and decisions are not affected.
    </StatusScreen>
  );
}
