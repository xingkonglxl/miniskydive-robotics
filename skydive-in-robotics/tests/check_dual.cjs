// Offline browser regression. Requires Playwright and Chrome (or PLAYWRIGHT_CHANNEL=chromium).
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const checkDrag = require('./dual_drag.cjs');
const target = process.argv[2] || path.join(__dirname, '../web/dual/index.html');
const near = (actual, expected, tol = 0.35) =>
  assert.ok(Math.abs(actual - expected) < tol, actual + ' ≈ ' + expected);
const delta = (s, t, side, i) => t[side].tcp.positionMm[i] - s[side].tcp.positionMm[i];
const motion = (id) => '[data-motion="' + id + '"]';

(async () => {
  const browser = await chromium.launch({
    channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome',
    headless: true,
    args: ['--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  });
  try {
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, hasTouch: true });
    const errors = [],
      external = [];
    p.on('pageerror', (e) => errors.push(String(e)));
    p.on('console', (e) => {
      if (e.type() === 'error') errors.push(e.text().slice(0, 500));
    });
    await p.route(/^https?:/, (r) => {
      external.push(r.request().url());
      return r.abort();
    });
    await p.goto(pathToFileURL(path.resolve(target)).href);
    await p.waitForFunction(
      () => window.skydive || document.querySelector('#busy').textContent.includes('无法'),
      null,
      { timeout: 22000 },
    );
    assert.equal(await p.isVisible('#busy'), false, errors.join('\n'));
    const state = () => p.evaluate(() => skydive.getState());
    const step = (a) => p.evaluate((a) => skydive.step(a), a);
    const reset = () => p.evaluate(() => skydive.reset());
    const paint = () =>
      p.evaluate(
        () =>
          new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
          ),
      );
    await checkDrag({ page: p, state, reset, paint, near, delta });
    await p.click('#buttonMode');
    assert.equal(await p.getAttribute('#buttonMode', 'aria-pressed'), 'true');
    const home = await reset();
    assert.equal(home.sceneId, 'lift_pot');
    assert.deepEqual(Object.keys(home).sort(), [
      'instruction',
      'left',
      'revision',
      'right',
      'sceneId',
    ]);
    for (const side of ['left', 'right']) {
      assert.deepEqual(Object.keys(home[side]).sort(), ['gripperMm', 'jointsDeg', 'tcp']);
      assert.deepEqual(Object.keys(home[side].tcp).sort(), ['positionMm', 'quaternion']);
    }
    const cams = await p.evaluate(() => {
      const obs = skydive.observe();
      const frames = [obs.main, obs.leftWrist, obs.rightWrist];
      window.firstView = obs.main;
      return [
        new Set(frames).size,
        frames.every((x) => x.startsWith('data:image/png;base64,') && x.length > 20000),
      ];
    });
    assert.deepEqual(cams, [3, true]);
    await p.mouse.move(460, 270);
    await p.mouse.down();
    await p.mouse.move(550, 280, { steps: 4 });
    await p.mouse.up();
    assert(await p.evaluate(() => skydive.capture('main') !== window.firstView));
    near(delta(home, await state(), 'left', 0), 0);
    await p.dblclick('#mainView');
    const a = await step({ left: { ee: [10, 0, 0, 0, 0, 0], gripper: -10 } });
    near(delta(home, a, 'left', 0), 10);
    near(delta(home, a, 'right', 0), 0);
    near(a.left.gripperMm, 70);
    near(a.right.gripperMm, 80);
    const b = await step({
      left: { ee: [0, -8, 3, 0, 0, 0] },
      right: { ee: [10, 8, -3, 0, 0, 0] },
    });
    near(delta(a, b, 'right', 0), 10);
    near(delta(a, b, 'right', 1), 8);
    near(delta(a, b, 'left', 1), -8);
    const c = await step({ right: { ee: [10, 0, 0, 0, 0, 0], frame: 'tool' } });
    near(delta(b, c, 'right', 0), -10);
    await reset();
    const turned = await step({
      left: { ee: [0, 0, 0, 2, 3, 4] },
      right: { ee: [0, 0, 0, 2, 3, 4] },
    });
    for (const side of ['left', 'right']) {
      const q = turned[side].tcp.quaternion,
        q0 = home[side].tcp.quaternion;
      const dot = q.reduce((sum, x, i) => sum + x * q0[i], 0);
      near((Math.acos(Math.abs(dot)) * 360) / Math.PI, Math.hypot(2, 3, 4), 0.06);
      for (let i = 0; i < 3; i++) near(delta(home, turned, side, i), 0);
    }
    await assert.rejects(
      step({ left: { ee: [0, 0, 10, 0, 0, 0] }, right: { gripper: 90 } }),
      /开度/,
    );
    const rejected = await state();
    assert.equal(rejected.revision, turned.revision);
    near(delta(turned, rejected, 'left', 2), 0);
    console.log(
      'PASS cameras, orbit, left/right separation, world/tool IK, rotation, combined action, validation',
    );
    await reset();
    await p.fill('#mm', '3.5');
    await p.press('#mm', 'Enter');
    await p.click(motion('left-Y+'));
    await paint();
    near(delta(home, await state(), 'left', 1), 3.5);
    await p.click('#translation [data-step="5"]');
    await reset();
    // Inject two physical touch points together so Chromium exercises pointer capture.
    const cdp = await p.context().newCDPSession(p);
    const points = await Promise.all(
      ['left-Y+', 'right-Y-'].map(async (id, i) => {
        const box = await p.locator(motion(id)).boundingBox();
        return { x: box.x + box.width / 2, y: box.y + box.height / 2, id: i + 1 };
      }),
    );
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: points });
    await p.waitForFunction(
      () => {
        const s = skydive.getState();
        return s.left.tcp.positionMm[1] > 11 && s.right.tcp.positionMm[1] < -11;
      },
      null,
      { timeout: 10000 },
    );
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await paint();
    const held = await state();
    assert(delta(home, held, 'left', 1) > 11 && delta(home, held, 'right', 1) < -11);
    near(delta(home, held, 'left', 1), -delta(home, held, 'right', 1), 0.5);
    await p.waitForTimeout(330);
    for (const side of ['left', 'right']) near(delta(held, await state(), side, 1), 0);
    assert.equal(await p.locator('.held').count(), 0);
    console.log('PASS custom step and two simultaneous long presses with release');
    await p.click('#reset');
    await p.click('#sync');
    await p.keyboard.press('Escape');
    assert.equal(await p.getAttribute('#sync', 'aria-pressed'), 'false');
    await p.click('#sync');
    await p.click('#translation [data-step="20"]');
    const clicks = async (id, n = 1) => {
      for (let i = 0; i < n; i++) {
        await p.click(motion(id));
        await paint();
      }
    };
    await clicks('left-Z-', 6);
    await clicks('right-close');
    await clicks('left-Z+', 6);
    const lifted = await state();
    for (const side of ['left', 'right']) {
      near(lifted[side].gripperMm, 36, 1);
      near(delta(home, lifted, side, 2), 0, 2);
    }
    await p.mouse.move(0, 0);
    if (process.env.DUAL_SCREENSHOT) await p.screenshot({ path: process.env.DUAL_SCREENSHOT });
    for (const task of ['stack_blocks_two', 'sort_blocks_two']) {
      await p.selectOption('#task', task);
      const current = await state();
      assert.equal(current.sceneId, task);
      assert.equal(await p.getAttribute('#task', 'title'), current.instruction);
      assert.equal(await p.getAttribute('#sync', 'aria-pressed'), 'false');
      await p.click('#shuffleTask');
      await p.click('#reset');
      assert.equal((await state()).sceneId, task);
      assert.equal(await p.isVisible('#message'), false);
    }
    console.log('PASS linked grippers, lift, Esc, switch, shuffle, reset');

    const slider = p.locator('.panel.left .grip input[type="range"]');
    const moveSlider = async (fraction) => {
      const box = await slider.boundingBox();
      await p.mouse.move(box.x + box.width * fraction, box.y + box.height / 2);
    };
    await moveSlider(0.3);
    await p.mouse.down();
    await moveSlider(0.5);
    await p.mouse.up();
    const moved = (await state()).left.gripperMm;
    near(moved, 40, 2);
    await slider.press('ArrowLeft');
    near((await state()).left.gripperMm, moved - 1, 0.6);
    console.log('PASS gripper range via mouse and keyboard');

    const beforeCancel = await reset();
    await p.evaluate(() => {
      const key = document.querySelector('[data-motion="left-Y+"]');
      key.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 91, bubbles: true }));
      key.dispatchEvent(new PointerEvent('pointercancel', { pointerId: 91, bubbles: true }));
    });
    await paint();
    const afterCancel = await state();
    assert.equal(afterCancel.revision, beforeCancel.revision);
    near(delta(beforeCancel, afterCancel, 'left', 1), 0);
    assert.equal(await p.locator('.held').count(), 0);
    console.log('PASS pointercancel removes queued dual button action');

    await p.click('#sync');
    await p.fill('#leftXYZ', '5 6 7');
    await p.click('#editGoal');
    await p.fill('#goalInput', '保留的编辑草稿');
    const beforeBadSeed = await state();
    await assert.rejects(p.evaluate(() => skydive.selectScene('breakfast', -1)), /布局编号/);
    assert.equal((await state()).revision, beforeBadSeed.revision);
    assert.equal(await p.getAttribute('#sync', 'aria-pressed'), 'true');
    assert.equal(await p.inputValue('#leftXYZ'), '5 6 7');
    assert(await p.isVisible('#goalInput'));
    assert.equal(await p.inputValue('#goalInput'), '保留的编辑草稿');
    await p.click('#goalCancel');
    await p.click('#sync');
    console.log('PASS rejected layout seed preserves sync, vectors and goal draft');

    const holdSlider = async () => {
      await moveSlider(0.4);
      await p.mouse.down();
      assert(Number(await slider.inputValue()) < 50, 'the drag should have a pending draft');
    };
    const releaseSlider = async (switched) => {
      const measured = Math.round(switched.left.gripperMm);
      assert.equal(Number(await slider.inputValue()), measured);
      await p.keyboard.press('Shift');
      await moveSlider(0.25);
      await p.mouse.up();
      await paint();
      assert.equal(Number(await slider.inputValue()), measured);
      assert.equal((await state()).revision, switched.revision, 'stale slider or button action');
    };
    await holdSlider();
    await releaseSlider(await step({ left: { gripper: -10 } }));
    for (const method of ['selectScene', 'randomize', 'reset']) {
      await p.click('#sync');
      await p.fill('#leftXYZ', '7 0 0');
      await p.fill('#rightXYZ', '7');
      await p.press('#rightXYZ', 'Enter');
      assert(await p.isVisible('#message'));
      await holdSlider();
      const switched = await p.evaluate((method) => {
        // Queue a long press and interrupt it before the next animation frame.
        const key = document.querySelector('[data-motion="left-Y+"]');
        key.dispatchEvent(new PointerEvent('pointerdown', { pointerId: 77 }));
        return method === 'selectScene' ? skydive.selectScene('breakfast') : skydive[method]();
      }, method);
      await releaseSlider(switched);
      assert.equal(switched.sceneId, 'breakfast');
      assert.equal(await p.locator('.held').count(), 0);
      assert.equal(await p.getAttribute('#sync', 'aria-pressed'), 'false');
      assert.equal(await p.inputValue('#leftXYZ'), '');
      assert.equal(await p.inputValue('#rightXYZ'), '');
      assert.equal(await p.isVisible('#message'), false);
      await p.press('#leftXYZ', 'Enter');
      assert.equal((await state()).revision, switched.revision, 'stale action after ' + method);
    }
    console.log('PASS external API clears pending slider, buttons, XYZ, warnings and linked state');
    for (const [width, height] of [
      [1440, 900],
      [1280, 720],
      [1211, 730],
      [1091, 730],
      [1024, 768],
      [881, 768],
      [741, 768],
      [390, 844],
    ]) {
      await p.setViewportSize({ width, height });
      for (const mode of ['button', 'drag']) {
        await p.click('#' + mode + 'Mode');
        await paint();
        const issues = await p.evaluate((drag) => {
          const selectors = 'body,main,.scene-tools,#bar,#panels,.panel,.step,.grip,header,.axes,.pads,.axis-pad,.button-grid';
          const bad = [...document.querySelectorAll(selectors)]
            .filter((el) => el.scrollWidth > el.clientWidth + 1)
            .map((el) => el.id || el.className || el.tagName);
          if (document.documentElement.scrollWidth > innerWidth + 1) bad.push('page width');
          if (!drag) return bad;
          if (innerWidth > 740 && document.documentElement.scrollHeight > innerHeight + 1)
            bad.push('page height');
          for (const svg of document.querySelectorAll('.pad')) {
            const box = svg.getBoundingClientRect();
            const card = svg.parentElement.getBoundingClientRect();
            if (box.width <= 80 || box.height <= 85 || box.left < card.left - 1 ||
                box.right > card.right + 1 || box.top < card.top + 20 || box.bottom > card.bottom + 1)
              bad.push(svg.id);
          }
          return bad;
        }, mode === 'drag');
        assert.deepEqual(issues, [], `${mode} ${width}×${height}: ${issues.join(', ')}`);
      }
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    console.log('PASS 8 viewport sizes, offline, no page errors');
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
