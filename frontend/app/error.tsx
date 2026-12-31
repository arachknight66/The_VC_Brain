"use client";

import { useEffect } from "react";
import { ClaimRecord } from "../features/system/claim-record";
import { StatusScreen } from "../features/system/status-screen";

export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  const digest = error && typeof error === "object" && "digest" in error ? String(error.digest) : undefined;

  return (
    <StatusScreen
      title="Something broke on our side"
      reference={digest}
      actions={<>
        <button type="button" className="primary-button" onClick={() => retry()}>Try again</button>
        {/* A full page load, so a broken client state is not carried along. */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="secondary-button" href="/">Go to the start page</a>
      </>}
      record={<ClaimRecord
        claim="This page will load."
        checked="Just now, in your browser"
        finding="Not supported"
        tone="caution"
        note="Unexpected error"
      />}
    >
      This page failed to load. Anything you already saved is safe. Trying again usually fixes it.
    </StatusScreen>
  );
}
