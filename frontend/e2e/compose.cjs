// Only run against the disposable Compose project started by tests/demo_smoke.sh.
const { chromium } = require("@playwright/test");
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.goto("http://127.0.0.1:" + process.env.WATTWEAVE_PORT);
    await page.getByTestId("composer-input").fill("请分析我家的光伏装机容量");
    await page.getByTestId("composer-send").click();
    await page.getByTestId("message-assistant").filter({hasText: "WattWeave MCP OK · 5 kW"}).last().waitFor();
    console.log("Browser → main Agent → analysis Skill → MCP → streamed answer passed");
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
