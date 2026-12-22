import { expect, test } from "@playwright/test";

test("review evidence, retain auto score, reopen manual disagreement", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "对话与执行证据" })).toBeVisible();
  await expect(page.locator(".turn")).toHaveCount(2);
  await page.getByRole("checkbox", { name: "选为证据 · turns/t2" }).check();
  await page.getByLabel("人工结论", { exact: true }).selectOption("FAIL");
  await page.getByLabel("结果审核人").fill("工程验收员");
  await page.getByLabel("裁决理由").fill("仅检查工作台保存行为，非产品质量裁决");
  await page.getByRole("button", { name: "保存人工裁决" }).click();
  await expect(page.getByText("人工裁决与自动结果存在分歧。", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("人工裁决与自动结果存在分歧。", { exact: true })).toBeVisible();
  await expect(page.getByText("自动评分保留为通过", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "查看轮次" }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "关闭证据详情" }).click();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test("edit business standard, check and confirm revision, reload source", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "执行前标准审核", exact: true }).click();
  await page.getByLabel("用户处境与目标").fill("工程验收：晚间保留备用电量");
  await page.getByLabel("审核指标 goal-continuity", { exact: true }).selectOption("goal");
  await page.getByLabel("审核指标 no-control-claim", { exact: true }).selectOption("safety");
  await page.getByLabel("标准审核人").fill("工程验收员");
  await page.getByLabel("标准审核说明").fill("仅验收可校验的标准修订流程");
  await page.getByRole("button", { name: "校验并确认标准" }).click();
  await expect(page.getByRole("status").filter({ hasText: "新修订已通过 Suite 校验，原始资产保留。" })).toBeVisible();
  await expect(page.getByText("标准已确认", { exact: true })).toBeVisible();
  const revision = await page.getByLabel("源配置", { exact: true }).inputValue();
  await page.reload();
  await page.getByRole("button", { name: "执行前标准审核", exact: true }).click();
  await expect(page.getByLabel("源配置", { exact: true }).locator(`option[value="${revision}"]`)).toBeAttached();
  await page.getByLabel("源配置", { exact: true }).selectOption(revision);
  await expect(page.getByText("标准已确认", { exact: true })).toBeVisible();
  await expect(page.getByLabel("用户处境与目标")).toHaveValue("工程验收：晚间保留备用电量");
});
