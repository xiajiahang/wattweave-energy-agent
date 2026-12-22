// frontend/e2e/happy-path.spec.ts
import { expect, test } from "@playwright/test";

test("send message → streamed reply, history and usage limit", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("composer-input").fill("今天用电情况怎么样？");
  await page.getByTestId("composer-send").click();

  await expect(page.getByTestId("message-assistant").last()).toContainText("12.3", {
    timeout: 15_000,
  });
  await expect(page.getByTestId("process-chip")).toBeVisible();
  await expect(page.getByTestId("todo-panel")).toHaveCount(0);
  await expect(page.getByTestId("composer-send")).toBeVisible();

  await page.getByRole("button", { name: "Chat history", exact: true }).click();
  await page.getByTestId("new-conversation").click();
  await expect(page.getByTestId("message-assistant")).toHaveCount(0);
  await page.getByRole("button", { name: "Chat history", exact: true }).click();
  await expect(page.getByTestId("thread-item")).toHaveCount(2);
  await expect(page.getByTestId("message-assistant")).toHaveCount(0);
  await page.getByTestId("thread-item").nth(1).click();
  await expect(page.getByTestId("message-assistant").last()).toContainText("12.3");

  await page.getByTestId("composer-input").fill("再看看昨天？");
  const denied = page.waitForResponse((response) =>
    response.url().includes("/runs/stream") && response.status() === 429
  );
  await page.getByTestId("composer-send").click();
  await denied;
  await expect(page.getByTestId("error-card")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("error-card")).toContainText("usage limit");
  await expect(page.getByTestId("error-card")).toContainText("reset");
  await expect(page.getByTestId("error-retry")).toHaveCount(0);
});
