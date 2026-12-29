// Verify live goal updates in both offline simulators without copying camera data to Node.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

async function check(browser, dual) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route(/^https?:/, (route) => route.abort());
  const file = dual ? '../web/dual/index.html' : '../web/index.html';
  await page.goto(pathToFileURL(path.resolve(__dirname, file)).href + (dual ? '' : '#sim'));
  await page.waitForFunction(() => window.skydive && !document.querySelector('main')?.inert);
  const state = () => page.evaluate(() => window.skydive.getState());
  const initial = await state();
  assert(await page.isHidden('#goalStatus'));
  assert(await page.isDisabled('#goalDefault'));
  const view = await page.locator('#mainView').boundingBox();
  await page.mouse.move(view.x + view.width / 2, view.y + view.height / 2);
  await page.mouse.down();
  await page.mouse.move(view.x + view.width / 3, view.y + view.height / 3, { steps: 3 });
  await page.mouse.up();

  // Compare in one browser frame, so physics settling cannot obscure a camera reset.
  const result = await page.evaluate((dual) => {
    const api = window.skydive;
    if (dual) {
      const both = (command) => api.step({ left: command, right: command });
      both({ ee: [0, 0, -120, 0, 0, 0] });
      both({ gripper: -80 });
      both({ ee: [0, 0, 120, 0, 0, 0] });
    } else api.step({ ee: [4, -3, 2, 1, -2, 3], gripper: -7 });
    const { state: before, ...images } = api.observe();
    const notifications = [];
    const unsubscribe = api.subscribe?.((state) => notifications.push(state.instruction));
    const changed = api.setInstruction('  先移动   夹爪  ');
    const { state: after, ...nextImages } = api.observe();
    api.setInstruction('先移动 夹爪');
    for (const bad of [null, 42, '', '  ', '目标\n动作', '目\u0085标', '目\u2028标',
      '目\u2029标', '\ud800', '🥣'.repeat(301)]) {
      try {
        api.setInstruction(bad);
      } catch (error) {
        if (error instanceof TypeError || error instanceof RangeError) continue;
        throw error;
      }
      throw new Error('Invalid goal accepted');
    }
    unsubscribe?.();
    const final = api.getState();
    return {
      before, after, changed, final, notifications,
      sameImages: Object.keys(images).every((name) => images[name] === nextImages[name]),
    };
  }, dual);
  const { before, after, changed, final, notifications, sameImages } = result;
  assert.deepEqual(changed, { ...before, revision: before.revision + 1, instruction: '先移动 夹爪' });
  assert.deepEqual(after, changed);
  assert.deepEqual(final, changed);
  assert(sameImages);
  if (!dual) assert.deepEqual(notifications, [changed.instruction]);
  else {
    for (const side of ['left', 'right']) {
      assert(
        Math.abs(changed[side].gripperMm - 36) < 1,
        `${side} gripper missed pot handle: ${initial[side].gripperMm} -> ${changed[side].gripperMm}`,
      );
    }
  }
  const scenes = await page.evaluate(() => window.skydive.listScenes());
  assert.equal(scenes.find((s) => s.id === initial.sceneId).instruction, initial.instruction);
  assert.equal((await page.evaluate(() => skydive.reset())).instruction, changed.instruction);
  if (dual) assert.equal((await page.evaluate(() => skydive.randomize())).instruction, changed.instruction);

  const edit = '#editGoal';
  const input = '#goalInput';
  const cancel = '#goalCancel';
  const restore = '#goalDefault';
  await page.click(edit);
  await page.fill(input, '未保存的草稿');
  assert(
    await page.evaluate(() =>
      !document.querySelector('#goalInput').dispatchEvent(
        new KeyboardEvent('keydown', {
          key: 'Enter',
          bubbles: true,
          cancelable: true,
          isComposing: true,
          keyCode: 229,
        }),
      ),
    ),
  );
  assert(await page.isVisible(input));
  await page.press(input, 'Escape');
  assert.equal((await state()).instruction, changed.instruction);
  await page.click(edit);
  await page.fill(input, '  ');
  await page.press(input, 'Enter');
  assert(await page.isVisible(input));
  assert.equal((await state()).instruction, changed.instruction);
  if (dual) {
    await page.click(cancel);
    await page.click('#sync');
    await page.fill('#leftXYZ', '12 -3 0');
    await page.click(edit);
    await page.fill(input, '修改目标时保留 XYZ 草稿');
    await page.click('#goalSave');
    assert.equal((await state()).instruction, '修改目标时保留 XYZ 草稿');
    assert.equal(await page.inputValue('#leftXYZ'), '12 -3 0');
    assert.equal(await page.getAttribute('#sync', 'aria-pressed'), 'true');
    await page.click('#sync');
    assert.equal(await page.inputValue('#leftXYZ'), '');
    assert.equal(await page.getAttribute('#sync', 'aria-pressed'), 'false');
    await page.click(edit);
  }
  await page.fill(input, '🥣'.repeat(300));
  await page.click('#goalSave');
  assert.equal((await state()).instruction, '🥣'.repeat(300));
  assert(await page.isVisible('#goalStatus'));
  assert.equal(await page.isDisabled(restore), false);
  assert(await page.locator(edit).evaluate((el) => el.classList.contains('custom')));
  assert((await page.locator('#mainView').boundingBox()).height > 180);

  for (const width of [1440, 900, 700, 500, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await page.click(edit);
    const overflow = await page.evaluate(() =>
      [...document.querySelectorAll('.scene-tools,.scene-header,.goal-line,#goalEditor')]
        .filter((el) => el.scrollWidth > el.clientWidth + 1)
        .map((el) => el.className),
    );
    assert.deepEqual(overflow, [], 'editor overflow at ' + width + 'px');
    await page.click(cancel);
    const goalHeight = await page
      .locator('#instruction')
      .evaluate((el) => el.getBoundingClientRect().height);
    assert(goalHeight > 0 && goalHeight <= 64, 'goal height ' + goalHeight + ' at ' + width + 'px');
  }
  await page.click(edit);
  await page.click(restore);
  assert.equal((await state()).instruction, initial.instruction);
  assert(await page.isHidden('#goalStatus'));
  assert(await page.isDisabled(restore));
  await page.click(edit);
  await page.fill(input, '切换场景前的草稿');
  const other = scenes.find((s) => s.id !== initial.sceneId);
  await page.evaluate((id) => skydive.selectScene(id), other.id);
  assert.equal((await state()).instruction, other.instruction);
  assert(await page.isHidden(input));

  if (!dual) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.click('#jointEye');
    const joint = page.locator('.joint:first-child .angle input');
    for (const target of ['reset', initial.sceneId]) {
      await joint.fill('10');
      // Check in one frame: natural physics updates can also advance revision.
      const result = await joint.evaluate((el, name) => {
        const next = name === 'reset' ? skydive.reset() : skydive.selectScene(name);
        const shown = Number(el.value);
        el.blur();
        return { shown, angle: next.jointsDeg[0], committed: skydive.getState().revision !== next.revision };
      }, target);
      assert(Math.abs(result.shown - result.angle) < 0.06);
      assert.equal(result.committed, false, 'stale joint draft after ' + target);
    }
    await joint.fill('5');
    await joint.press('Enter');
    assert(Math.abs((await state()).jointsDeg[0] - 5) < 0.2);
    console.log('PASS single-arm reset and scene switch discard stale joint drafts');
  }

  assert.deepEqual(errors, []);
  await page.close();
  console.log('PASS', dual ? 'dual' : 'single', 'live goal, camera, pose, reset and editor');
}

(async () => {
  const browser = await chromium.launch({
    channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome',
    headless: true,
    args: ['--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  });
  try {
    await check(browser, false);
    await check(browser, true);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
