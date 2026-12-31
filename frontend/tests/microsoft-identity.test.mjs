import assert from "node:assert/strict";
import { before, test } from "node:test";
import { exportJWK, generateKeyPair, SignJWT } from "jose";

const TENANT = "11111111-2222-3333-4444-555555555555";
const OTHER_TENANT = "99999999-2222-3333-4444-555555555555";
const issuer = (tenant) => `https://login.microsoftonline.com/${tenant}/v2.0`;

let privateKey;
let verifyMicrosoftIdToken;

before(async () => {
  const keys = await generateKeyPair("RS256");
  privateKey = keys.privateKey;
  const jwk = { ...(await exportJWK(keys.publicKey)), kid: "test", alg: "RS256", use: "sig" };
  globalThis.fetch = async () => Response.json({ keys: [jwk] });
  process.env.MICROSOFT_CLIENT_ID = "client";
  ({ verifyMicrosoftIdToken } = await import("../app/microsoft-auth.ts"));
});

function idToken(claims) {
  return new SignJWT({
    iss: issuer(TENANT), tid: TENANT, oid: "object-1", nonce: "nonce", email: "Ada@Fund.VC", name: "Ada", ...claims,
  })
    .setProtectedHeader({ alg: "RS256", kid: "test" })
    .setAudience("client")
    .setExpirationTime("5m")
    .sign(privateKey);
}

test("identifies a Microsoft account by tenant and object, not by email", async () => {
  process.env.MICROSOFT_TENANT_ID = "common";
  const identity = await verifyMicrosoftIdToken(await idToken({}), "nonce");
  assert.deepEqual(identity, { subject: `${TENANT}:object-1`, claimedEmail: "ada@fund.vc", displayName: "Ada" });
});

test("rejects tokens whose issuer, tenant, object or nonce does not hold", async () => {
  process.env.MICROSOFT_TENANT_ID = "common";
  for (const claims of [
    { iss: issuer(OTHER_TENANT) },
    { iss: "https://login.microsoftonline.com/evil/v2.0" },
    { tid: undefined },
    { oid: undefined },
    { nonce: "other" },
  ]) {
    await assert.rejects(verifyMicrosoftIdToken(await idToken(claims), "nonce"), JSON.stringify(claims));
  }
});

test("accepts only the configured tenant when one is set", async () => {
  process.env.MICROSOFT_TENANT_ID = TENANT;
  await verifyMicrosoftIdToken(await idToken({}), "nonce");
  const outsider = await idToken({ tid: OTHER_TENANT, iss: issuer(OTHER_TENANT) });
  await assert.rejects(verifyMicrosoftIdToken(outsider, "nonce"), /not allowed/);
});
