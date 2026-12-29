// Offline browser regression for the dual-arm drag controls.
'use strict';
const assert = require('node:assert/strict');
const distance = (before, after, side) =>
  after[side].tcp.positionMm.map((value, i) => value - before[side].tcp.positionMm[i]);

module.exports = async function checkDrag({ page, state, reset, paint, near, delta }) {
  const center = async (locator) => {
    const box = await locator.boundingBox();
    assert(box && box.width > 0 && box.height > 0, 'control has no visible box');
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  const drag = async (from, vector, length, options = {}) => {
    if (options.shift) await page.keyboard.down('Shift');
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(from.x + vector.x * length, from.y + vector.y * length, {
      steps: 8,
    });
    await page.mouse.up();
    if (options.shift) await page.keyboard.up('Shift');
    await paint();
  };
  const arrowDrag = async (side, key, positive, length = 20, options = {}) => {
    const svg = page.locator('#' + side + 'MovePad');
    const grip = page.locator(
      '#' + side + 'MovePad [data-handle="' + key + '"] ' + (positive ? '[data-grip]' : '.negative'),
    );
    const origin = await center(svg.locator('circle[id$="MoveCenter"]').first());
    const start = await center(grip);
    let x = start.x - origin.x,
      y = start.y - origin.y;
    const lengthPx = Math.hypot(x, y);
    assert(lengthPx > 20, 'arrow marker is too close to its center');
    x /= lengthPx;
    y /= lengthPx;
    await drag(start, { x, y }, length, options);
  };
  const ringDrag = async (side, key, sign) => {
    const handle = page.locator('#' + side + 'TurnPad [data-handle="' + key + '"]');
    const start = await center(handle.locator('[data-grip]'));
    const d = await handle.locator('path[fill="currentColor"]').getAttribute('d');
    const numbers = d.match(/-?\d+(?:\.\d+)?/g).map(Number);
    assert.equal(numbers.length, 6, 'ring arrow marker should contain one triangle');
    const base = { x: (numbers[2] + numbers[4]) / 2, y: (numbers[3] + numbers[5]) / 2 };
    const x = numbers[0] - base.x,
      y = numbers[1] - base.y;
    const length = Math.hypot(x, y);
    assert(length > 4, 'ring arrow direction is degenerate');
    await drag(start, { x: x / length, y: y / length }, 20 * sign);
  };
  const rotation = (side, before, after) =>
    page.evaluate(
      ({ q0, q1 }) => {
        const delta = new THREE.Quaternion(...q1).multiply(
          new THREE.Quaternion(...q0).invert(),
        );
        const axis = new THREE.Vector3(delta.x, delta.y, delta.z);
        const angle = (2 * Math.atan2(axis.length(), delta.w) * 180) / Math.PI;
        if (axis.length() > 1e-9) axis.normalize();
        return { angle, axis: axis.toArray() };
      },
      {
        q0: before[side].tcp.quaternion,
        q1: after[side].tcp.quaternion,
      },
    );

  assert.equal(await page.getAttribute('#dragMode', 'aria-pressed'), 'true');
  assert.equal(await page.getAttribute('#buttonMode', 'aria-pressed'), 'false');
  assert.equal(await page.locator('.pad:visible').count(), 4);
  assert.equal(await page.locator('.button-grid:visible').count(), 0);
  assert.equal(await page.isVisible('#translation'), false);
  assert.equal(await page.isVisible('#normal'), true);
  for (const side of ['left', 'right']) {
    assert.equal(await page.locator('#' + side + 'MovePad [data-handle]').count(), 3);
    assert.equal(await page.locator('#' + side + 'TurnPad [data-handle]').count(), 3);
  }
  console.log('PASS default drag mode, four control pads and top-bar controls');

  await page.click('#buttonMode');
  assert.equal(await page.locator('.pad:visible').count(), 0);
  assert.equal(await page.locator('.button-grid:visible').count(), 2);
  assert.equal(await page.isVisible('#translation'), true);
  assert.equal(await page.isVisible('#normal'), false);
  const home = await reset();
  await page.click('[data-motion="left-Y+"]');
  await paint();
  near(delta(home, await state(), 'left', 1), 5);
  await page.click('#dragMode');
  await paint();
  assert.equal(await page.locator('.pad:visible').count(), 4);
  assert.equal(await page.locator('.button-grid:visible').count(), 0);
  console.log('PASS button mode keeps the original grid and drag mode restores all pads');

  for (const [side, axis, pixels] of [['left', 0, 20], ['right', 1, -15], ['left', 2, 15]]) {
    const start = await reset();
    await arrowDrag(side, 'XYZ'[axis], pixels > 0, Math.abs(pixels));
    const end = await state();
    for (const arm of ['left', 'right']) {
      distance(start, end, arm).forEach((d, i) => near(d, arm === side && i === axis ? 2 * pixels : 0, 0.8));
    }
  }
  console.log('PASS independent left/right XYZ arrow drags and positive/negative axes');

  let before = await reset();
  await page.click('#fine');
  assert.equal(await page.getAttribute('#fine', 'aria-pressed'), 'true');
  await arrowDrag('left', 'X', true);
  let after = await state();
  near(delta(before, after, 'left', 0), 8, 0.5);
  await page.click('#normal');
  before = await reset();
  await arrowDrag('left', 'X', true, 20, { shift: true });
  after = await state();
  near(delta(before, after, 'left', 0), 8, 0.5);
  console.log('PASS fine mode and Shift scaling');

  before = await reset();
  const pad = page.locator('#leftMovePad');
  const grip = await center(pad.locator('[data-handle="X"] [data-grip]'));
  const wholePad = await center(pad);
  const norm = Math.hypot(grip.x - wholePad.x, grip.y - wholePad.y);
  const dx = (grip.x - wholePad.x) / norm, dy = (grip.y - wholePad.y) / norm;
  const captured = () => pad.evaluate((svg) => svg.hasPointerCapture(1));
  await page.mouse.move(grip.x, grip.y);
  await page.mouse.down();
  assert(await captured(), 'active drag should capture the mouse');
  await page.keyboard.press('Escape');
  assert(!(await captured()), 'Escape should release pointer capture');
  await page.mouse.move(grip.x + dx * 30, grip.y + dy * 30);
  await page.mouse.up();
  await paint();
  assert.equal((await state()).revision, before.revision);

  const cancelDrag = (resetLayout) => pad.evaluate(
    (svg, { dx, dy, x, y, resetLayout }) => {
      const hit = svg.querySelector('[data-handle="X"] .hit');
      const fire = (type, px, py) =>
        hit.dispatchEvent(
          new PointerEvent(type, {
            bubbles: true,
            cancelable: true,
            pointerId: 91,
            pointerType: 'mouse',
            isPrimary: true,
            button: 0,
            buttons: 1,
            clientX: px,
            clientY: py,
          }),
        );
      fire('pointerdown', x, y);
      const started = svg.classList.contains('manipulating');
      fire('pointermove', x + dx * 10, y + dy * 10);
      if (resetLayout) skydive.reset();
      else fire('pointercancel', x + dx * 10, y + dy * 10);
      fire('pointermove', x + dx * 30, y + dy * 30);
      return started && !svg.classList.contains('manipulating');
    },
    { dx, dy, ...grip, resetLayout },
  );
  assert(await cancelDrag(false));
  await paint();
  assert.equal((await state()).revision, before.revision);
  assert(await cancelDrag(true));
  await paint();
  assert.equal((await state()).revision, before.revision + 1, 'only reset may commit');

  before = await reset();
  await page.fill('#leftXYZ', '99 88 77');
  await arrowDrag('left', 'X', true);
  after = await state();
  assert.equal(await page.inputValue('#leftXYZ'), '');
  near(delta(before, after, 'left', 0), 40);
  near(delta(before, after, 'left', 1), 0);
  near(delta(before, after, 'left', 2), 0);
  console.log('PASS pointer capture, Escape cancel, pointercancel and stale typed-input isolation');

  for (const side of ['left', 'right']) {
    for (const [key, axis, sign] of [['Rz', 2, 1], ['Rz', 2, -1], ['Rx', 0, 1], ['Ry', 1, 1]]) {
      before = await reset();
      await ringDrag(side, key, sign);
      after = await state();
      const rotated = await rotation(side, before, after);
      assert(rotated.angle > 5 && sign * rotated.axis[axis] > 0.95, side + ' ' + key + ' direction');
      for (const displacement of distance(before, after, side)) near(displacement, 0);
    }
  }
  console.log('PASS rotation rings: signed yaw, reverse yaw, roll and pitch mapping');

  await reset();
  await page.click('#world');
  await ringDrag('left', 'Rz', 1);
  const turned = await state();
  await arrowDrag('left', 'X', true);
  after = await state();
  const worldMove = distance(turned, after, 'left');
  near(worldMove[0], 40);
  near(worldMove[1], 0);
  near(worldMove[2], 0);

  await reset();
  await ringDrag('left', 'Rz', 1);
  await page.click('#tool');
  before = await state();
  await arrowDrag('left', 'X', true);
  after = await state();
  const toolMove = distance(before, after, 'left');
  const expectedDirection = await page.evaluate((q) => {
    const v = new THREE.Vector3(1, 0, 0).applyQuaternion(new THREE.Quaternion(...q));
    return v.toArray();
  }, before.left.tcp.quaternion);
  const moveLength = Math.hypot(...toolMove);
  const projection =
    toolMove.reduce((sum, value, i) => sum + value * expectedDirection[i], 0) / moveLength;
  assert(moveLength > 25, 'tool-frame drag should move the TCP');
  assert(projection > 0.995, 'tool-frame +X drag should follow the current tool X axis');
  assert(Math.abs(toolMove[1]) > 4, 'rotated tool-frame X should differ from world X');
  await page.click('#world');
  console.log('PASS world/tool frame mapping after rotating the tool');

  const dragHome = await reset();
  await page.click('#sync');
  assert.equal(await page.getAttribute('#sync', 'aria-pressed'), 'true');
  for (let i = 0; i < 4; i++) await arrowDrag('left', 'Z', false, 15);
  const lowered = await state();
  for (const side of ['left', 'right']) near(delta(dragHome, lowered, side, 2), -120, 2);
  await page.click('[data-motion="left-close"]');
  await paint();
  for (let i = 0; i < 4; i++) await arrowDrag('left', 'Z', true, 15);
  const liftedByDrag = await state();
  for (const side of ['left', 'right']) {
    near(liftedByDrag[side].gripperMm, 36, 1);
    near(delta(dragHome, liftedByDrag, side, 2), 0, 2);
  }
  await page.click('#reset');
  await page.click('#sync');
  assert.equal(await page.getAttribute('#sync', 'aria-pressed'), 'true');
  before = await state();
  await arrowDrag('left', 'Y', true);
  after = await state();
  for (const side of ['left', 'right']) {
    near(delta(before, after, side, 1), 40);
    near(delta(before, after, side, 0), 0);
    near(delta(before, after, side, 2), 0);
  }
  await page.click('#sync');
  assert.equal(await page.getAttribute('#sync', 'aria-pressed'), 'false');
  console.log('PASS linked drag sends the same increment and lifts the pot');
};
