// Base-frame TCP numeric controls. Inputs are validated locally, then sent
// through the same IK and plane checks used by drag and button controls.
(function () {
  'use strict';
  window.makeTcpEditor = function (api, onInterrupt, formatMm) {
    const $ = (selector) => document.querySelector(selector);
    const axes = ['X', 'Y', 'Z'];
    const rows = axes.map((axis, i) => {
      const row = document.createElement('div');
      row.className = 'tcp-axis axis' + i;
      row.innerHTML =
        '<span class="tcp-axis-name"><i></i>' +
        axis +
        '</span><output class="tcp-current"><strong>0.0</strong><small>mm</small></output>' +
        '<button type="button" class="tcp-nudge" data-sign="-1" title="沿 ' +
        axis +
        ' 轴负向微调">−</button>' +
        '<button type="button" class="tcp-nudge" data-sign="1" title="沿 ' +
        axis +
        ' 轴正向微调">+</button>';
      $('#tcpAxes').append(row);
      return {
        current: row.querySelector('strong'),
        buttons: [...row.querySelectorAll('.tcp-nudge')],
      };
    });
    const field = $('#tcpVector');
    const applyButton = $('#tcpApply');
    const hint = $('#tcpHint');
    const modeButtons = { delta: $('#tcpDelta'), target: $('#tcpTarget') };
    const stepButtons = [...document.querySelectorAll('.tcp-steps button')];
    let mode,
      step = 10,
      dirty = false,
      liveValues = '';
    function setHint(text, error = false) {
      hint.textContent = text;
      hint.classList.toggle('error', error);
    }
    function parseValue(text) {
      const value = Number(text);
      if (!/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(text) || !Number.isFinite(value))
        throw new Error('请输入有效数字');
      return value;
    }
    // In target mode the three values track the live TCP until the user
    // begins editing. Applying or switching back restores live synchronization.
    function syncField() {
      if (mode !== 'target' || dirty) return;
      if (field.value !== liveValues) field.value = liveValues;
    }
    function syncMode(forMode) {
      mode = forMode;
      $('#tcpClear').textContent = mode === 'target' ? '回填' : '清空';
      $('#tcpClear').title =
        mode === 'target' ? '回填当前基座坐标' : '清空输入';
      for (const [name, button] of Object.entries(modeButtons))
        button.setAttribute('aria-pressed', name === mode);
      const label = mode === 'target' ? '目标' : '增量';
      $('#tcpVectorLabel').textContent = label + ' XYZ';
      field.placeholder = mode === 'target' ? '420  0  610' : '10  -5  0';
      field.setAttribute('aria-label', '基座系 X Y Z ' + label + '（毫米）');
      applyButton.textContent = mode === 'target' ? '移动 ↵' : '应用 ↵';
      clear();
    }
    function render(next) {
      const values = next.tcp.positionMm.map(formatMm);
      liveValues = values.join(' ');
      values.forEach((value, i) => {
        rows[i].current.textContent = value;
        rows[i].current.parentElement.title = '当前位置 ' + axes[i] + ' = ' + value + ' mm';
      });
      syncField();
    }
    function readVector() {
      const raw = field.value.normalize('NFKC').trim().replaceAll('−', '-');
      const pieces = raw.split(/\s*,\s*|\s+/);
      if (pieces.length !== 3 || pieces.some((v) => !v))
        throw new Error('请按 X Y Z 输入三个数值');
      return pieces.map(parseValue);
    }
    function move(values, absolute = false) {
      const start = api.getState().tcp.positionMm;
      const delta = absolute ? values.map((value, i) => value - start[i]) : values;
      const distance = Math.hypot(...delta);
      if (distance > 2000) throw new Error('单次位移不能超过 2000 mm');
      if (distance < 0.001) throw new Error(absolute ? '已在目标位置' : '增量不能全为 0');
      onInterrupt();
      const goal = start.map((value, i) => value + delta[i]);
      const actual = api.moveEE([...delta, 0, 0, 0], 'world').tcp.positionMm;
      const error = Math.hypot(...goal.map((v, i) => v - actual[i]));
      // A contact may stop the drive before the IK target. Always use feedback.
      if (error > 0.5) clear('未到位 · 偏差 ' + error.toFixed(1) + ' mm', true);
      else clear('已应用 · ' + delta.map((v) => +v.toFixed(2)).join(' / ') + ' mm');
    }
    function apply() {
      try {
        move(readVector(), mode === 'target');
        if (mode === 'target') field.select();
      } catch (error) {
        setHint(error.message, true);
        field.select();
      }
    }
    function nudge(index, sign) {
      const delta = [0, 0, 0];
      delta[index] = sign * step;
      try {
        move(delta);
      } catch (error) {
        setHint(error.message, true);
      }
    }
    function clear(
      message = mode === 'target' ? '目标为基座坐标 · 回车移动' : '按 X Y Z 输入增量 · 空格分隔',
      error = false,
    ) {
      dirty = false;
      field.value = mode === 'target' ? liveValues : '';
      setHint(message, error);
    }
    for (const [index, row] of rows.entries())
      row.buttons.forEach((button) => {
        button.onclick = () => nudge(index, Number(button.dataset.sign));
      });
    for (const [name, button] of Object.entries(modeButtons))
      button.onclick = () => {
        onInterrupt();
        syncMode(name);
        field.focus();
      };
    for (const button of stepButtons)
      button.onclick = () => {
        step = Number(button.textContent);
        stepButtons.forEach((b) => b.setAttribute('aria-pressed', b === button));
        rows.forEach(({ buttons }) =>
          buttons.forEach((b) => {
            b.setAttribute('aria-label', b.title + ' ' + step + ' 毫米');
            b.textContent = (b.dataset.sign === '1' ? '+' : '−') + step;
          }),
        );
      };
    field.addEventListener('focus', () => field.select());
    field.addEventListener('input', () => {
      dirty = true;
      setHint(mode === 'target' ? '输入目标后按 Enter 移动' : '输入增量后按 Enter 应用');
    });
    field.addEventListener('keydown', (event) => {
      if (event.isComposing) return;
      if (event.key === 'Enter') {
        event.preventDefault();
        if (!event.repeat) apply();
      } else if (event.key === 'Escape') {
        event.preventDefault();
        clear();
        field.blur();
      }
    });
    applyButton.onclick = apply;
    $('#tcpClear').onclick = () => {
      clear();
      field.focus();
    };
    stepButtons.find((button) => Number(button.textContent) === step)?.click();
    syncMode('delta');
    return { render, clear };
  };
})();
