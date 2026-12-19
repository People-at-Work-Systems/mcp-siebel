// UI behaviour against the fake BFF (e2e/fake-bff.ts): what the real stack
// cannot produce on demand. Needs `npm run build` first (serves out/).

import { expect, test } from "@playwright/test";
import { FakeBff, startFakeBff } from "./fake-bff";

let bff: FakeBff;

test.beforeAll(async () => {
  bff = await startFakeBff();
});
test.afterAll(async () => {
  await bff.close();
});
test.beforeEach(async ({ page }) => {
  bff.reset();
  await page.addInitScript(() => window.localStorage.setItem("harness.language", "en"));
  await page.goto(bff.url);
  await expect(page.getByTestId("whoami")).toContainText("tester");
});

async function ask(page: import("@playwright/test").Page, text: string) {
  await page.getByTestId("composer").fill(text);
  await page.getByTestId("send").click();
}

test("Markdown tables render as tables, and images are not loaded", async ({ page }) => {
  const imageRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("example.invalid")) imageRequests.push(request.url());
  });
  await ask(page, "show a table");
  const message = page.getByTestId("assistant-message").last();
  await expect(message.locator("table")).toBeVisible();
  await expect(message.locator("th")).toHaveText(["Name", "Location"]);
  await expect(message.locator("tbody tr")).toHaveCount(2);
  await expect(message.locator("img")).toHaveCount(0);
  expect(imageRequests).toEqual([]);
});

test("text streams in and the composer is locked while the turn runs", async ({ page }) => {
  await ask(page, "answer slowly");
  await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
  await expect(page.getByTestId("assistant-message").last()).toContainText("ten");
  await expect(page.getByTestId("send")).toBeVisible();
});

test("a write tool waits for the user: approve", async ({ page }) => {
  await ask(page, "please write an account");
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("create_record");
  await expect(dialog).toContainText("New Account");
  // Nothing happens until the user answers.
  await expect(page.getByTestId("tool-card")).toHaveAttribute("data-status", "awaiting");
  await dialog.getByRole("button", { name: "Allow" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId("tool-card")).toHaveAttribute("data-status", "done");
  await expect(page.getByTestId("tool-card")).toContainText("approved by you");
  await expect(page.getByTestId("assistant-message").last()).toContainText("was created");
  expect([...bff.answers.values()]).toEqual([true]);
});

test("a write tool waits for the user: decline, and Escape also declines", async ({ page }) => {
  await ask(page, "please write an account");
  await page.getByTestId("confirm-dialog").getByRole("button", { name: "Decline" }).click();
  await expect(page.getByTestId("tool-card")).toContainText("declined by you");
  await expect(page.getByTestId("assistant-message").last()).toContainText("did not create");

  await ask(page, "please write another account");
  await expect(page.getByTestId("confirm-dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("confirm-dialog")).toBeHidden();
  await expect(page.getByTestId("assistant-message").last()).toContainText("did not create");
  expect([...bff.answers.values()]).toEqual([false, false]);
});

test("a failed turn shows a notice, and it is still there after reopening", async ({ page }) => {
  await ask(page, "this will fail");
  await expect(page.getByTestId("note")).toContainText("not reachable");
  await page.reload();
  await page.getByTestId("conversation-item").getByRole("button").first().click();
  await expect(page.getByTestId("note")).toContainText("not reachable");
});

test("the UI switches to German", async ({ page }) => {
  await page.getByRole("button", { name: "de", exact: true }).click();
  await expect(page.getByRole("button", { name: "Neue Unterhaltung" })).toBeVisible();
  await expect(page.getByTestId("composer")).toHaveAttribute("placeholder", /Siebel-Daten/);
  await expect(page.locator("html")).toHaveAttribute("lang", "de");
  await ask(page, "please write an account");
  await expect(page.getByTestId("confirm-dialog")).toContainText("Diese Aktion zulassen?");
  await page.getByTestId("confirm-dialog").getByRole("button", { name: "Ablehnen" }).click();
});

test("conversations: select, rename, delete", async ({ page }) => {
  await ask(page, "first question");
  await expect(page.getByTestId("assistant-message").last()).toContainText("Hello");
  await page.getByTestId("new-conversation").click();
  await expect(page.getByTestId("user-message")).toHaveCount(0);
  await ask(page, "second question");
  await expect(page.getByTestId("conversation-item")).toHaveCount(2);

  await page.getByTestId("conversation-item").filter({ hasText: "first question" }).getByRole("button").first().click();
  await expect(page.getByTestId("user-message")).toHaveText(/first question/);

  await page.getByRole("button", { name: "Rename" }).click();
  await page.getByLabel("Conversation title").fill("Renamed");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByTestId("conversation-item").filter({ hasText: "Renamed" })).toHaveCount(1);

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByTestId("conversation-item")).toHaveCount(1);
  await expect(page.getByTestId("user-message")).toHaveCount(0);
});

test("guardrail notices are shown in the viewer's language", async ({ page }) => {
  await ask(page, "offtopic please");
  await expect(page.getByTestId("note")).toContainText("only helps with Siebel CRM work");
  await expect(page.getByTestId("note")).not.toContainText("English fallback");

  await page.getByRole("button", { name: "de", exact: true }).click();
  await expect(page.getByTestId("note")).toContainText("nur bei Siebel-CRM-Aufgaben");

  await ask(page, "ratelimit please");
  await expect(page.getByTestId("note").last()).toContainText("zu schnell");
});

test("the audit view: link for admins, rows, filters, language", async ({ page }) => {
  await page.getByTestId("admin-link").click();
  await expect(page).toHaveURL(/\/admin\/$/);
  await expect(page.getByTestId("audit-row")).toHaveCount(3);
  await expect(page.getByTestId("audit-total")).toContainText("3");
  await expect(page.getByTestId("audit-row").first()).toContainText("topic_blocked");

  await page.getByLabel("Type").selectOption("tool");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByTestId("audit-row")).toHaveCount(2);
  await page.getByLabel("User (Siebel login)").fill("cable");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByTestId("audit-row")).toHaveCount(1);
  await expect(page.getByTestId("audit-row")).toContainText("count_records");
  await page.getByRole("button", { name: "Reset" }).click();
  await expect(page.getByTestId("audit-row")).toHaveCount(3);

  await page.getByRole("button", { name: "de", exact: true }).click();
  await expect(page.getByRole("columnheader", { name: "Ergebnis" })).toBeVisible();
  await page.getByTestId("back-to-chat").click();
  await expect(page.getByTestId("composer")).toBeVisible();
});

test("no audit link and no audit data for someone who is not an administrator", async ({ page }) => {
  bff.setAdmin(false);
  await page.reload();
  await expect(page.getByTestId("whoami")).toBeVisible();
  await expect(page.getByTestId("admin-link")).toHaveCount(0);
  await page.goto(bff.url + "/admin/");
  await expect(page.getByTestId("forbidden")).toBeVisible();
  await expect(page.getByTestId("audit-row")).toHaveCount(0);
});
