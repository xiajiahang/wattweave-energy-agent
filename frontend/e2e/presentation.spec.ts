import { expect, test } from '@playwright/test';

test('production component gallery formats Plant time and preserves exact data at mobile width', async({page})=>{
  await page.setViewportSize({width:375,height:900});
  await page.goto('/?presentation-preview=1');
  await expect(page.getByTestId('energy-trend')).toHaveCount(3);
  await expect(page.getByTestId('energy-composition')).toHaveCount(3);
  const soc=page.getByTestId('energy-trend').first();
  await expect(soc.locator('.energy-period')).toHaveText('2026-10-03 18:00 – 2026-10-04 06:00');
  const composition=page.getByTestId('energy-composition').first();
  await expect(composition.locator('.energy-composition-list')).toContainText('8.78 kWh');
  await composition.getByRole('button', {name:/光伏供电/}).click();
  await expect(composition.getByRole('button', {name:/光伏供电/})).toHaveAttribute('aria-pressed','true');
  await expect(composition.locator('.recharts-tooltip-wrapper')).toHaveCount(0);
  await expect(composition.getByText('查看数据')).toHaveCount(0);
  await expect(composition.getByRole('table')).toHaveCount(0);
  const hours=page.getByTestId('energy-trend').nth(1);
  await expect(hours.locator('.recharts-bar-rectangle')).toHaveCount(24);
  await expect(hours).toContainText('24:00');
  const positions = await hours.locator('.recharts-bar-rectangle path').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x + n.getBoundingClientRect().width / 2));
  expect(positions).toHaveLength(24);
  for (let i=2;i<positions.length;i++) expect(positions[i]-positions[i-1]).toBeCloseTo(positions[1]-positions[0],1);
  const chart=hours.getByRole('application');
  await page.mouse.move(0,0);
  await chart.focus();
  for (let i=0;i<24;i++) await chart.press('ArrowLeft');
  await chart.press('ArrowRight');
  await expect(hours.locator('.recharts-tooltip-wrapper')).toContainText('2026-10-03 01:00 – 2026-10-03 02:00');
  await expect(hours.locator('.recharts-tooltip-wrapper')).toContainText('1.05 kWh');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth)).toBe(false);
});

for (const width of [320,375,1280]) {
  test(`real graph + SDK custom, ordered UI and history at ${width}px`,async({page})=>{
    await page.setViewportSize({width,height:900});
    const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto('/');
    await expect(page.getByTestId('composer-input')).toBeEnabled();
    await page.getByRole('button',{name:'Chat history',exact:true}).click();
    const restored = page.waitForResponse(r => r.url().endsWith('/state') && r.request().method() === 'GET');
    await page.getByTestId('new-conversation').click();
    await restored;
    await expect(page.getByTestId('energy-trend')).toHaveCount(0);
    await page.getByTestId('composer-input').fill('昨晚 SOC 趋势与家庭用电组成');
    await page.getByTestId('composer-send').click();
    await expect(page.getByTestId('energy-trend')).toHaveCount(2);
    await expect(page.getByTestId('energy-composition')).toHaveCount(1);
    // The trailing AI message streams while its durable text block does not
    // exist yet (after_model has not run). This used to stay hidden until end.
    await expect(page.getByTestId('message-assistant')).toContainText('主要下');
    await expect(page.getByTestId('composer-stop')).toBeVisible();
    await expect(page.getByTestId('composer-send')).toBeVisible();
    const answer=page.getByTestId('message-assistant');
    await expect(answer).toHaveCount(1);
    await expect(answer).toContainText('SOC 从 80% 降至 40%');
    await expect(answer).toContainText('主要下降发生在晚间。');
    await expect(answer).toContainText('电网购电');
    await expect(answer.getByText('0 kWh')).toBeVisible();
    const chart=answer.locator('.energy-chart [role="application"]').first();
    await page.mouse.move(0,0);
  await chart.focus(); await chart.press('ArrowLeft');
    await expect(answer.locator('.recharts-tooltip-wrapper').first()).toContainText('80 %');
    await chart.tap({position:{x:45,y:60}});
    await expect(answer.locator('.recharts-tooltip-wrapper').first()).toBeVisible();
    await page.reload();
    await expect(page.getByTestId('energy-trend')).toHaveCount(2);
    await expect(page.getByTestId('energy-composition')).toHaveCount(1);
    await expect(page.getByRole('button',{name:'Good response'})).toBeVisible();
    await page.getByRole('button',{name:'Good response'}).click();
    await expect(page.getByRole('button',{name:'Good response'})).toHaveAttribute('aria-pressed','true');
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth);
    expect(overflow).toBe(false);
    if(width===375) await page.screenshot({path:'/tmp/wattweave-presentation-mobile-review.png',fullPage:true});
    expect(errors).toEqual([]);
  });
}


test('stop keeps a ready chart, cancels remaining slots and restores the partial answer', async({page})=>{
  await page.goto('/');
  await expect(page.getByTestId('composer-input')).toBeEnabled();
  await page.getByRole('button',{name:'Chat history',exact:true}).click();
  const restored = page.waitForResponse(r=>r.url().endsWith('/state') && r.request().method()==='GET');
  await page.getByTestId('new-conversation').click(); await restored;
  await page.getByTestId('composer-input').fill('展示 SOC 与用电组成');
  await page.getByTestId('composer-send').click();
  await expect(page.getByTestId('energy-trend')).toHaveCount(1);
  await page.getByTestId('composer-stop').click();
  await expect(page.getByTestId('composer-send')).toBeVisible();
  await expect(page.locator('.energy-pending')).toHaveCount(0);
  await expect(page.getByTestId('energy-trend')).toHaveCount(1);
  await expect(page.getByTestId('energy-composition')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Good response'})).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId('energy-trend')).toHaveCount(1);
  await expect(page.locator('.energy-pending')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Good response'})).toHaveCount(0);
});

test('paired comparison, stacked attribution and tariff preserve mobile axes and details',async({page})=>{
  await page.setViewportSize({width:375,height:900});
  await page.goto('/?presentation-preview=1');
  const comparison=page.locator('[data-chart-kind="COMPARISON_BAR"]');
  const stack=page.locator('[data-chart-kind="COMPOSITION_STACK"]');
  const price=page.locator('[data-chart-kind="PRICE_STEP"]');
  await expect(comparison.locator('.recharts-bar')).toHaveCount(2);
  await expect(stack.locator('.recharts-bar')).toHaveCount(3);
  for(const chart of [comparison,stack,price]) {
    await expect(chart).toContainText('24:00');
    await expect(chart).not.toContainText('06:56');
  }
  await expect(page.getByText('查看数据')).toHaveCount(0);
  await expect(comparison.locator('.energy-legend')).toContainText('10-03');
  const colors = await comparison.locator('.energy-legend i').evaluateAll(nodes => nodes.map(n => getComputedStyle(n).backgroundColor));
  expect(colors).toEqual(['rgb(228, 171, 54)', 'rgb(66, 118, 200)']);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth)).toBe(false);
});
