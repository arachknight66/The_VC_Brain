"use client";

import { useEffect } from "react";

/**
 * Last resort: the root layout itself failed, so no stylesheet, font or shared
 * component can be relied on. Everything this page needs is in this file.
 */
const css = `
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #fff; color: #14181f;
    font: 17px/1.55 "Helvetica Neue", Arial, sans-serif; }
  main { max-width: 560px; padding: 32px; }
  .brand { margin: 0 0 40px; font-weight: 600; font-size: 16px; }
  h1 { margin: 0 0 16px; font-size: 38px; line-height: 1.12; letter-spacing: -0.025em; }
  p { margin: 0 0 24px; color: #434b58; }
  .actions { display: flex; flex-wrap: wrap; gap: 12px; }
  button, a { min-height: 44px; box-sizing: border-box; display: inline-flex; align-items: center; padding: 0 16px;
    border: 1px solid #14181f; border-radius: 6px; font: 500 15px "Helvetica Neue", Arial, sans-serif; text-decoration: none; cursor: pointer; }
  button { background: #14181f; color: #fff; }
  a { background: #fff; color: #14181f; border-color: #c3c8cf; }
  button:focus-visible, a:focus-visible { outline: 2px solid #1f4fbf; outline-offset: 2px; }
  small { display: block; margin-top: 24px; color: #5c6573; }
`;

export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  const digest = error && typeof error === "object" && "digest" in error ? String(error.digest) : undefined;

  return (
    <html lang="en">
      <body>
        <title>Something broke · The VC Brain</title>
        <style>{css}</style>
        <main>
          <p className="brand">The VC Brain</p>
          <h1>Something broke on our side</h1>
          <p>The application could not start. Anything you already saved is safe. Trying again usually fixes it.</p>
          <div className="actions">
            <button type="button" onClick={() => retry()}>Try again</button>
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/">Go to the start page</a>
          </div>
          {digest && <small>Reference for support: {digest}</small>}
        </main>
      </body>
    </html>
  );
}
