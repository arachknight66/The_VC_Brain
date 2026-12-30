import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";

const { authErrorCode, authErrorMessage, authFailureUrl } = await import("../app/auth-errors.ts");
const { safeRelativeReturnPath } = await import("../app/return-path.ts");

test("shows only its own words for a sign-in failure", () => {
  assert.match(authErrorMessage("link_invalid"), /expired or was already used/);
  assert.equal(authErrorMessage("Call this number to unlock your account"), authErrorMessage("failed"));
  assert.equal(authErrorMessage("constructor"), authErrorMessage("failed"));
  assert.equal(authErrorMessage(undefined), undefined);
});

test("maps callback errors to safe codes and keeps the destination", () => {
  assert.equal(authErrorCode(new Error("access_denied")), "cancelled");
  assert.equal(authErrorCode(new Error("Invalid Google login state")), "session_mismatch");
  assert.equal(authErrorCode(new Error("relation vc_users does not exist")), "failed");
  const url = authFailureUrl("https://brain.example", "failed", "/?organizationId=a&company=b");
  assert.equal(url.pathname, "/login");
  assert.equal(url.searchParams.get("return_to"), "/?organizationId=a&company=b");
});

test("never returns a visitor to another site after sign-in", () => {
  for (const hostile of ["https://evil.example", "//evil.example", "/.//evil.example", "/\\evil.example", "/%2e//evil.example", "/api/auth/logout", null, undefined, 7]) {
    const path = safeRelativeReturnPath(hostile);
    assert.equal(new URL(path, "https://brain.example").origin, "https://brain.example", String(hostile));
    assert.equal(path, "/", String(hostile));
  }
  assert.equal(safeRelativeReturnPath("/?organizationId=a#notes"), "/?organizationId=a#notes");
});

test("signs out only for a same-origin form post and offers a way back", async () => {
  const logout = await readFile(new URL("../app/api/auth/logout/route.ts", import.meta.url), "utf8");
  assert.match(logout, /export async function POST/);
  assert.match(logout, /303/);
  assert.match(logout, /safeRelativeReturnPath/);
});

test("has a page for a wrong address, a crash and a crash of the layout itself", async () => {
  const [notFound, crash, globalCrash] = await Promise.all(["not-found", "error", "global-error"]
    .map((name) => readFile(new URL(`../app/${name}.tsx`, import.meta.url), "utf8")));
  assert.match(notFound, /This page doesn’t exist/);
  assert.match(crash, /retry/);
  assert.match(globalCrash, /<html/);
  for (const source of [crash, globalCrash]) assert.doesNotMatch(source, /error\.(message|stack)/);
});
