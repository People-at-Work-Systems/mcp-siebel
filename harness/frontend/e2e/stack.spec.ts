// Happy path against the real stack (`make up`, https://chat.localhost):
// Keycloak login as the sample user, a question that makes the assistant call
// a Siebel tool (llm-mock by default), the tool card, the answer, the
// conversation list, language switch, sign-out.
//
// The sample users' password is KC_SAMPLE_PASSWORD from harness/deploy/.env
// (or the environment). Numbers match harness/eval chat_turn_check.py:
// cable sees 12 accounts, ccheng 3.

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Page, expect, test } from "@playwright/test";

function samplePassword(): string {
  if (process.env.KC_SAMPLE_PASSWORD) return process.env.KC_SAMPLE_PASSWORD;
  const env = join(__dirname, "..", "..", "deploy", ".env");
  const line = readFileSync(env, "utf-8").split("\n").find((l) => l.startsWith("KC_SAMPLE_PASSWORD="));
  if (!line) throw new Error("KC_SAMPLE_PASSWORD not found");
  return line.slice("KC_SAMPLE_PASSWORD=".length).trim();
}

// Signs in through the real Keycloak login form, then empties the user's
// conversation list (through the API, with the CSRF header) so every test
// starts from the same state no matter what earlier runs left behind.
async function signIn(page: Page, user: string) {
  await page.goto("/");
  await page.locator("#username").fill(user);
  await page.locator("#password").fill(samplePassword());
  await page.locator("#kc-login").click();
  await expect(page.getByTestId("whoami")).toContainText(user);
  // In-page fetch, not page.request: the browser carries the certificate pin
  // (playwright.config.ts), Playwright's Node-side request context does not.
  await page.evaluate(async () => {
    const list = await fetch("/api/conversations");
    for (const conversation of (await list.json()) as { id: string }[]) {
      await fetch(`/api/conversations/${conversation.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Protection": "1" },
      });
    }
  });
  await page.reload();
  await expect(page.getByTestId("whoami")).toBeVisible();
}

async function ask(page: Page, text: string) {
  await page.getByTestId("composer").fill(text);
  await page.getByTestId("send").click();
}

test("cable signs in, asks for the account count, sees the tool call and the answer", async ({ page }) => {
  await signIn(page, "cable");
  await expect(page.getByTestId("whoami")).toContainText("CABLE");

  await ask(page, "How many accounts do I have?");
  const card = page.getByTestId("tool-card");
  await expect(card).toHaveCount(1);
  await expect(card).toHaveAttribute("data-tool", "count_records");
  await expect(card).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("assistant-message").last()).toContainText("12");

  // The card is collapsed; opening it shows the arguments.
  await card.locator("summary").click();
  await expect(card).toContainText("Account");

  // The conversation shows up in the sidebar with a title from the question.
  await expect(page.getByTestId("conversation-item")).toHaveCount(1);
  await expect(page.getByTestId("conversation-item")).toContainText("How many accounts");

  // Reloading the page and opening the conversation shows the same thing.
  await page.reload();
  await page.getByTestId("conversation-item").getByRole("button").first().click();
  await expect(page.getByTestId("tool-card")).toHaveCount(1);
  await expect(page.getByTestId("assistant-message").last()).toContainText("12");
});

test("a list question calls the query tool", async ({ page }) => {
  await signIn(page, "cable");
  await ask(page, "List my accounts");
  await expect(page.getByTestId("tool-card")).toHaveAttribute("data-tool", "query_data");
  await expect(page.getByTestId("tool-card")).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("assistant-message").last()).toBeVisible();
});

test("ccheng sees different data than cable", async ({ page }) => {
  await signIn(page, "ccheng");
  await ask(page, "How many accounts do I have?");
  await expect(page.getByTestId("assistant-message").last()).toContainText("3");
});

test("language switch, rename, delete, sign-out", async ({ page }) => {
  await signIn(page, "cable");
  await page.getByRole("button", { name: "de", exact: true }).click();
  await expect(page.getByRole("button", { name: "Neue Unterhaltung" })).toBeVisible();
  await page.getByRole("button", { name: "en", exact: true }).click();

  await ask(page, "How many accounts do I have?");
  await expect(page.getByTestId("assistant-message").last()).toContainText("12");

  await page.getByRole("button", { name: "Rename" }).click();
  await page.getByLabel("Conversation title").fill("Account count");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByTestId("conversation-item")).toContainText("Account count");

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByTestId("conversation-item")).toHaveCount(0);

  await page.getByTestId("sign-out").click();
  // Back at the IdP's login page (or the chat, which redirects there again).
  await expect(page.locator("#username")).toBeVisible();
  // The old session no longer works.
  // (The page now sits on the IdP's host, so go back to the chat origin.)
  const response = await page.goto("https://chat.localhost/api/me");
  expect(response?.status()).toBe(401);
});
