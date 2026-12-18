// Playwright configuration (PLAN.md section 12.1).
//
// Two projects:
//  - "ui"    the built static export against a small fake BFF
//            (e2e/fake-bff.ts) — no Docker, covers what the real stack cannot
//            produce on demand (the confirmation dialog, error states).
//  - "stack" the real compose stack (`make up`) at https://chat.localhost —
//            real Keycloak login, real tool call through mcp-siebel.
//
// Certificates: Chromium is NOT told to ignore certificate errors. It is
// told to trust exactly one certificate — the stack's mkcert leaf — by its
// SPKI hash, so a different certificate on that host would still fail.

import { X509Certificate, createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

// Playwright compiles this file to CommonJS, so __dirname is available.
const certificate = join(__dirname, "..", "deploy", "certs", "localhost.pem");

function spkiHash(): string | undefined {
  if (!existsSync(certificate)) return undefined; // no stack certs: the "ui" project does not need them
  const spki = new X509Certificate(readFileSync(certificate)).publicKey.export({ type: "spki", format: "der" });
  return createHash("sha256").update(spki).digest("base64");
}

const pin = spkiHash();

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  workers: 1,
  projects: [
    { name: "ui", testMatch: /ui\.spec\.ts|model\.spec\.ts/ },
    {
      name: "stack",
      testMatch: /stack\.spec\.ts/,
      use: {
        baseURL: "https://chat.localhost",
        launchOptions: pin ? { args: [`--ignore-certificate-errors-spki-list=${pin}`] } : {},
      },
    },
  ],
});
