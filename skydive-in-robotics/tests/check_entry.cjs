// Run against web/ on disk, or pass the published project URL for a read-only smoke test.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const home = process.argv[2] || pathToFileURL(path.join(__dirname, '../web/index.html')).href;
const url = (path) => new URL(path, home).href;

(async () => {
  const browser = await chromium.launch({
    channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome',
    headless: true,
    args: ['--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  });
  try {
    const errors = [];
    const page = await browser.newPage({ viewport: { width: 1440, height: 870 } });
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('response', (response) => {
      if (response.status() >= 400) errors.push([response.url(), response.status()]);
    });
    const waitForScene = async (name) =>
      page.waitForFunction((id) => window.skydive?.getState().sceneId === id, name, {
        timeout: 45000,
      });
    await page.goto(home);
    await page.waitForSelector('#welcome[open] #enterDual');
    const project = 'MiniSkydive Robotics Lab';
    const repo = 'https://github.com/xingkonglxl/miniskydive-robotics';
    assert.equal((await page.textContent('#welcomeTitle')).trim(), project);
    for (const [selector, suffix] of [
      ['.repo-link', ''],
      ['#starRepo', ''],
      ['.welcome-nav a', '/blob/main/skydive-in-robotics/docs/guide.zh-CN.md'],
      ['#feedbackLink', '/issues/new'],
      ['#changelog', '/blob/main/skydive-in-robotics/CHANGELOG.md'],
    ])
      assert.equal(await page.getAttribute(selector, 'href'), repo + suffix);
    await page.getByRole('link', { name: '实时回放' }).click();
    assert.equal(page.url(), url('demos/index.html'));
    assert.equal(await page.title(), '实时操作回放 · ' + project);
    await page.goBack();
    await page.waitForSelector('#welcome[open]');
    const credits = await page.innerText('.welcome-meta');
    for (const text of ['上游代码 MIT', '原创代码 Apache-2.0', '视频/封面 CC BY 4.0', 'xingkonglxl'])
      assert(credits.includes(text));
    for (const width of [1440, 1280, 1152, 1024, 921, 768, 560, 390, 320]) {
      await page.setViewportSize({ width, height: 870 });
      const result = await page.evaluate(() => {
        const style = (id) => {
          const button = document.getElementById(id);
          const css = getComputedStyle(button);
          return [css.color, css.backgroundColor, button.offsetWidth, button.offsetHeight];
        };
        return {
          single: style('enterSim'),
          dual: style('enterDual'),
          overflow: [...document.querySelectorAll('#welcome, #welcomeTitle')].some(
            (el) => el.scrollWidth > el.clientWidth,
          ),
        };
      });
      assert.deepEqual(result.single, result.dual);
      assert.equal(result.single[1], 'rgb(33, 95, 241)');
      assert.equal(result.overflow, false, 'Welcome overflow at ' + width);
    }
    await page.setViewportSize({ width: 1440, height: 870 });
    if (process.env.HOME_SCREENSHOT) await page.screenshot({ path: process.env.HOME_SCREENSHOT });
    await page.click('#enterDual');
    await waitForScene('lift_pot');
    assert.equal(await page.locator('.feeds canvas').count(), 3);
    await page.selectOption('#task', 'stack_blocks_two');
    await waitForScene('stack_blocks_two');
    await page.goBack();
    await page.click('#enterSim');
    await waitForScene('spatial03');
    await page.click('#tryFocus');
    await page.waitForSelector('body.focus-mode');
    await page.keyboard.press('Escape');
    await page.waitForSelector('body:not(.focus-mode) #focusMode');
    await page.goto(url('#focus'));
    await page.reload();
    await waitForScene('spatial03');
    assert.equal(await page.isVisible('.topbar'), false);
    const dual = url(home.startsWith('file:') ? 'dual/index.html' : 'dual/');
    await page.goto(dual + '?task=stack_blocks_two');
    await waitForScene('stack_blocks_two');
    console.log('PASS home, both arms, both tasks, back, single-arm focus and bookmarks');

    const local = await browser.newPage({ viewport: { width: 1440, height: 870 } });
    local.on('pageerror', (error) => errors.push(error.message));
    await local.route('http://127.0.0.1:8765/**', (route) => {
      const pathname = decodeURIComponent(new URL(route.request().url()).pathname);
      if (pathname === '/health') return route.fulfill({ status: 503, body: 'offline test' });
      return route.fulfill({
        path: path.join(__dirname, '../web', pathname === '/' ? 'index.html' : pathname.slice(1)),
      });
    });
    await local.goto('http://127.0.0.1:8765/');
    await local.waitForFunction(() => window.skydive && !document.querySelector('main')?.inert);
    assert.equal(await local.evaluate(() => document.getElementById('welcome').open), false);
    await local.close();
    console.log('PASS localhost without hash closes welcome and starts the single arm');

    const phone = await browser.newPage({
      isMobile: true,
      hasTouch: true,
      viewport: { width: 390, height: 844 },
      userAgent: 'iPhone',
    });
    const downloads = [];
    phone.on('request', (r) => {
      if (/mujoco|three\.min|panda-assets|wood\.js/.test(r.url())) downloads.push(r.url());
    });
    for (const link of [home, url('#sim'), dual]) {
      await phone.goto(link);
      await phone.waitForSelector('#welcome.phone #starRepo');
      assert.equal(await phone.locator('a:visible').count(), 1);
      assert.equal(await phone.isVisible('.phone-note'), true);
    }
    assert.deepEqual(downloads, []);
    assert.deepEqual(errors, []);
    console.log('PASS phone fallback, no phone model downloads or page errors');
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
