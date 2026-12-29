(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const sides = ['left', 'right'],
    names = { left: '左臂', right: '右臂' };
  const axes = ['X', 'Y', 'Z', 'Rx', 'Ry', 'Rz'];
  const icon = (name) => '<svg aria-hidden="true"><use href="#' + name + '"/></svg>';
  let api,
    gizmo,
    linked = false,
    frame = 'world',
    shownScene,
    shownRevision,
    timer,
    goalEditor;
  const task = $('task');
  const groups = new Map();
  for (const { id, title, instruction, ref } of window.RobotScenes.dual) {
    const category = ref.replace(/\s+\d+$/, '');
    if (!groups.has(category)) {
      const group = document.createElement('optgroup');
      group.label = category;
      groups.set(category, group);
      task.append(group);
    }
    const option = new Option(title, id);
    option.title = instruction;
    groups.get(category).append(option);
  }
  function warn(error) {
    clearTimeout(timer);
    $('message').textContent = error.message || String(error);
    $('message').hidden = false;
    timer = setTimeout(() => {
      $('message').hidden = true;
    }, 2200);
  }
  function run(fn) {
    try {
      return fn();
    } catch (e) {
      stop();
      warn(e);
    }
  }
  function pressed(el, value) {
    el.setAttribute('aria-pressed', String(value));
  }
  function stepPicker(id, units, values, limit) {
    const input = $(id),
      label = input.parentElement;
    let current = +input.value;
    const choices = values.map((n) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.dataset.step = n;
      btn.textContent = n;
      btn.setAttribute('aria-label', (id === 'mm' ? '平移 ' : '旋转 ') + n + units);
      label.before(btn);
      btn.onclick = () => set(n);
      return btn;
    });
    function set(v) {
      if (!Number.isFinite(v) || v < 0.01 || v > limit) {
        warn(new Error('步长范围 0.01–' + limit + ' ' + units));
        v = current;
      }
      current = v;
      input.value = v;
      for (const c of choices) pressed(c, +c.dataset.step === v);
      label.classList.toggle('custom', !values.includes(v));
    }
    input.onfocus = () => input.select();
    input.onblur = () => set(Number(input.value.trim()));
    input.onkeydown = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        input.value = current;
        input.blur();
      }
      if (e.key === 'Enter') input.blur();
    };
    set(current);
    return () => current;
  }
  const mm = stepPicker('mm', 'mm', [1, 2, 5, 10, 20, 50], 100);
  const deg = stepPicker('deg', '°', [0.1, 0.5, 1, 2, 5, 10], 45);
  const active = new Map();
  const indicators = {};
  let pending = [],
    request = 0;
  function stopKeys() {
    for (const press of active.values()) press.el.classList.remove('held');
    active.clear();
    pending = [];
    cancelAnimationFrame(request);
    request = 0;
  }
  function stop() {
    stopKeys();
    for (const side of sides) indicators[side].cancelGesture();
    gizmo?.stop();
  }
  function send(batch) {
    const state = api.getState(),
      commands = {};
    // Contacts from different fingers or pointers are processed in the same
    // frame. The same linked button pressed on both panels counts only once.
    const seen = new Set();
    for (const part of batch) {
      for (const side of linked ? sides : [part.side]) {
        const key = side + ':' + part.code;
        if (seen.has(key)) continue;
        seen.add(key);
        const cmd = (commands[side] ??= { frame, ee: [0, 0, 0, 0, 0, 0] });
        if (part.axis !== undefined) {
          cmd.ee[part.axis] += part.value * (part.axis < 3 ? mm() : deg());
        } else {
          const opening = state[side].gripperMm;
          const target =
            part.gap ?? Math.min(80, Math.max(0, opening + (cmd.gripper || 0) + part.value));
          cmd.gripper = target - opening;
        }
      }
    }
    if (Object.keys(commands).length) api.step(commands);
  }
  function pump(now) {
    request = 0;
    const batch = pending;
    pending = [];
    for (const press of active.values()) {
      if (now >= press.next) {
        batch.push(press.part);
        press.next = now + 105;
      }
    }
    if (batch.length) run(() => send(batch));
    if (active.size && !request) request = requestAnimationFrame(pump);
  }
  function enqueue(part, pointerId) {
    pending.push({ ...part, pointerId });
    if (!request) request = requestAnimationFrame(pump);
  }
  function bind(el, part) {
    el.dataset.motion = part.side + '-' + part.code;
    el.oncontextmenu = (e) => e.preventDefault();
    el.onpointerdown = (e) => {
      if (e.button !== 0) return;
      if (document.activeElement instanceof HTMLInputElement) document.activeElement.blur();
      e.preventDefault();
      if (e.isTrusted) el.setPointerCapture(e.pointerId);
      enqueue(part, e.pointerId);
      if (part.gap === undefined) {
        active.set(e.pointerId, { el, part, next: performance.now() + 350 });
        el.classList.add('held');
      }
    };
    el.onclick = (e) => {
      if (e.detail === 0) enqueue(part);
    };
    el.onlostpointercapture = release;
  }
  function release(e) {
    const press = active.get(e.pointerId);
    if (press) {
      press.el.classList.remove('held');
      active.delete(e.pointerId);
    }
    if (e.type === 'pointercancel') {
      pending = pending.filter((entry) => entry.pointerId !== e.pointerId);
    }
  }
  for (const event of ['pointerup', 'pointercancel']) window.addEventListener(event, release, true);
  window.addEventListener('blur', stop);
  document.addEventListener('visibilitychange', stop);
  function button(parent, aria, content, part, cls = '') {
    const el = document.createElement('button');
    el.className = cls;
    el.type = 'button';
    el.innerHTML = content;
    el.setAttribute('aria-label', aria);
    parent.append(el);
    bind(el, part);
  }
  function moveEE(ee, frame, side) {
    const command = { frame, ee };
    api.step(linked ? { left: command, right: command } : { [side]: command });
  }
  function vectorControl(panel, side) {
    const form = document.createElement('form');
    form.className = 'vector';
    const id = side + 'XYZ';
    form.innerHTML =
      '<div class="position"><span>世界坐标</span><output></output></div>' +
      '<label for="' + id + '">增量 XYZ <small>mm</small></label>' +
      '<input id="' + id + '" aria-label="' + names[side] + ' XYZ 增量，毫米" ' +
      'placeholder="如 10 -5 0" autocomplete="off" spellcheck="false" maxlength="80">' +
      '<button type="submit">应用 ↵</button>';
    panel.append(form);
    const input = form.querySelector('input');
    input.onkeydown = (event) => {
      if (event.key === 'Enter' && (event.isComposing || event.repeat)) event.preventDefault();
      if (event.key === 'Escape') input.blur();
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      stop();
      input.focus({ preventScroll: true });
      input.select();
      run(() => {
        const delta = parseXYZ(input.value);
        if (!delta.some(Boolean)) throw new Error('平移增量不能全为 0');
        moveEE([...delta, 0, 0, 0], frame, side);
        clearVectors(linked ? sides : [side]);
      });
    };
    return { input, position: form.querySelector('output'), submit: form.querySelector('button') };
  }
  for (const side of sides) {
    const name = names[side],
      panel = document.createElement('section');
    panel.className = 'panel ' + side;
    panel.setAttribute('aria-label', name + '末端控制');
    panel.innerHTML =
      '<header><h2><b>' +
      (side === 'left' ? 'L' : 'R') +
      '</b>' +
      name +
      '</h2>' +
      '<div class="grip"><div class="arm-value">' +
      icon('hand') +
      '<output></output>mm</div></div></header>';
    const grip = panel.querySelector('.grip');
    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = 0;
    slider.max = 80;
    slider.step = 1;
    slider.setAttribute('aria-label', name + '夹爪开度，毫米');
    button(grip, name + '闭合夹爪', '闭合', { side, code: 'close', gap: 0 });
    button(grip, name + '开度减小 1 mm', icon('minus'), { side, code: 'gap-', value: -1 }, 'nudge');
    grip.append(slider);
    button(grip, name + '开度增加 1 mm', icon('plus'), { side, code: 'gap+', value: 1 }, 'nudge');
    button(grip, name + '张开夹爪', '张开', { side, code: 'open', gap: 80 });
    let sliding = false,
      cancelled = false,
      measured;
    function showWidth(width) {
      slider.value = width;
      slider.style.setProperty('--fill', width * 1.25 + '%');
    }
    // The browser can keep sending input after a reset until the pointer is lifted.
    function cancelGesture() {
      cancelled = true;
      if (sliding) showWidth(measured);
      sliding = false;
    }
    slider.onpointercancel = cancelGesture;
    slider.onpointerdown = () => {
      cancelled = false;
    };
    slider.oninput = () => {
      if (cancelled && slider.matches(':active')) return showWidth(measured);
      sliding = true;
      showWidth(slider.value);
    };
    slider.onchange = () => {
      if (!sliding) return;
      sliding = false;
      run(() => send([{ side, code: 'slider', gap: +slider.value }]));
    };
    indicators[side] = {
      out: grip.querySelector('output'),
      cancelGesture,
      updateWidth(width, changed) {
        measured = width;
        if (!sliding) showWidth(width);
        else if (changed) cancelGesture();
      },
      ...vectorControl(panel, side),
    };
    const pads = document.createElement('div');
    pads.className = 'pads';
    pads.setAttribute('role', 'group');
    pads.setAttribute('aria-label', name + '拖拽控制');
    for (const [kind, title, hint, label] of [
      ['move', '末端平移', '沿箭头拖动', '沿彩色轴箭头拖动'],
      ['turn', '末端旋转', '沿圆环拖动', '沿彩色旋转圆环拖动'],
    ]) {
      const card = document.createElement('section');
      card.className = 'axis-pad';
      card.innerHTML =
        '<h3><span>' +
        title +
        '</span><small>' +
        hint +
        '</small></h3>' +
        '<svg id="' +
        side +
        (kind === 'move' ? 'MovePad' : 'TurnPad') +
        '" class="pad" data-side="' +
        side +
        '" data-kind="' +
        kind +
        '" aria-label="' +
        name +
        label +
        '"></svg>';
      pads.append(card);
    }
    panel.append(pads);
    const buttonGrid = document.createElement('div');
    buttonGrid.className = 'button-grid';
    for (let row = 0; row < 2; row++) {
      const axesRow = document.createElement('div');
      axesRow.className = 'axes';
      axesRow.setAttribute('aria-label', row ? '旋转' : '平移');
      for (let i = 3 * row; i < 3 * row + 3; i++) {
        const pair = document.createElement('div'),
          label = document.createElement('b');
        pair.className = 'pair';
        label.textContent = axes[i];
        for (const value of [-1, 1]) {
          const code = axes[i] + (value < 0 ? '-' : '+');
          if (value === 1) pair.append(label);
          button(pair, name + ' ' + code, icon(value < 0 ? 'minus' : 'plus'), {
            side,
            code,
            axis: i,
            value,
          });
        }
        axesRow.append(pair);
      }
      buttonGrid.append(axesRow);
    }
    panel.append(buttonGrid);
    $('panels').append(panel);
  }
  function render(state) {
    const changed = shownRevision !== state.revision;
    shownRevision = state.revision;
    const sceneChanged = state.sceneId !== shownScene || task.value !== state.sceneId;
    if (sceneChanged) {
      shownScene = state.sceneId;
      task.value = state.sceneId;
      $('sceneRef').textContent = task.selectedOptions[0].parentNode.label;
    }
    goalEditor?.render(state);
    for (const side of sides) {
      const width = state[side].gripperMm;
      const { out, position, updateWidth } = indicators[side];
      const xyz = state[side].tcp.positionMm.map((n, i) => axes[i] + ' ' + n.toFixed(1)).join('  ');
      if (position.value !== xyz) position.value = xyz;
      updateWidth(width, changed);
      if (out.value !== width.toFixed(1)) out.value = width.toFixed(1);
    }
  }
  function clearVectors(arms = sides) {
    $('message').hidden = true;
    for (const side of arms) indicators[side].input.value = '';
  }
  function sync(on) {
    stop();
    clearVectors();
    linked = on;
    pressed($('sync'), on);
    document.body.classList.toggle('linked', on);
    for (const side of sides) indicators[side].submit.textContent = on ? '双臂 ↵' : '应用 ↵';
  }
  function interrupt() {
    goalEditor?.close();
    sync(false);
  }
  function setMode(mode) {
    stop();
    document.body.classList.toggle('drag-mode', mode === 'drag');
    for (const name of ['drag', 'button']) pressed($(name + 'Mode'), name === mode);
    clearVectors();
  }
  $('sync').onclick = () => sync(!linked);
  $('dragMode').onclick = () => setMode('drag');
  $('buttonMode').onclick = () => setMode('button');
  for (const key of ['world', 'tool'])
    $(key).onclick = () => {
      stop();
      clearVectors();
      frame = key;
      for (const k of ['world', 'tool']) pressed($(k), k === key);
    };
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (goalEditor?.isOpen()) goalEditor.close(true);
    else if (gizmo?.active()) gizmo.stop();
    else sync(false);
  });
  task.onchange = () => {
    if (!run(() => api.selectScene(task.value))) task.value = shownScene;
  };
  $('reset').onclick = () => run(api.reset);
  $('shuffleTask').onclick = () => run(api.randomize);
  function fatal(e) {
    stop();
    document.querySelector('main').inert = true;
    $('busy').textContent = '仿真无法运行，建议用最新版 Chrome 打开。' + e.message;
    $('busy').hidden = false;
    console.error(e);
  }
  document.querySelector('main').inert = true;
  (async () => {
    api = window.createDualSimulation(await window.loadPhysicsEngine(), render, fatal, interrupt);
    window.skydive = api;
    goalEditor = window.SkydiveInstruction.editor({
      scenes: window.RobotScenes.dual,
      trigger: task,
      stop: () => {
        stop();
        $('message').hidden = true;
      },
      save: api.setInstruction,
      warn,
    });
    goalEditor.render(api.getState());
    gizmo = window.makeGizmo({
      moveEE,
      getFrame: () => frame,
      stopKeys: () => {
        stopKeys();
        clearVectors();
      },
      batch: true,
      limits: [285, 85],
      onError: warn,
    });
    $('busy').hidden = true;
    document.querySelector('main').inert = false;
  })().catch(fatal);
})();
