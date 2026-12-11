'use strict';
const { test, expect } = require('@playwright/test');
const AxeBuilder = require('@axe-core/playwright').default;

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function settle(page) {
  await page.waitForFunction(() => (document.getAnimations ? document.getAnimations() : [])
    .every(a => a.playState === 'finished' || a.playState === 'idle'));
}

async function expectNoViolations(page, where) {
  await settle(page);
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  const detail = results.violations.map(v =>
    v.id + ' (' + v.impact + '): ' + v.nodes.map(n => n.target.join(' ')).join(' | '));
  expect(detail, '无障碍违规 @ ' + where).toEqual([]);
}

test('首页加载并检索、打开条目、进入组装', async ({ page }) => {
  await page.goto('/studio/');
  await expect(page.locator('#results .hit').first()).toBeVisible();
  await expect(page.locator('#statline')).toContainText('条');
  await expectNoViolations(page, '首页');

  await page.fill('#q', '写周报');
  await expect(page.locator('#results .hit').first()).toBeVisible();
  await expect(page.locator('#resultmeta')).toContainText('写周报');
  await expectNoViolations(page, '检索结果');

  await page.locator('#results .hit').first().click();
  await expect(page.locator('#detail .entry h2')).toBeVisible();
  await expectNoViolations(page, '条目解读');

  await page.locator('#detail button[data-action="compose"]').click();
  await expect(page.locator('#detail .compose-head')).toBeVisible();
  await expectNoViolations(page, '组装视图');
});

test('移动端视口无横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/studio/');
  await expect(page.locator('#results .hit').first()).toBeVisible();
  await settle(page);
  const overflow = await page.evaluate(() =>
    document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

test('宽屏视口（2550×1440）可正常检索', async ({ page }) => {
  await page.setViewportSize({ width: 2550, height: 1440 });
  await page.goto('/studio/');
  await expect(page.locator('#results .hit').first()).toBeVisible();
  await settle(page);
  const overflow = await page.evaluate(() =>
    document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  await page.locator('#results .hit').first().click();
  await expect(page.locator('#detail .entry h2')).toBeVisible();
});
