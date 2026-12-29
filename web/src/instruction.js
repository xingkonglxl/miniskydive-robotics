// Shared goal validation and inline editor for both simulators. Keep the
// normalization rule aligned with performance/numeric_bench.py::normalize_goal.
(function (root) {
  'use strict';
  const MAX_LENGTH = 300;

  function normalize(value) {
    if (typeof value !== 'string') throw new TypeError('目标必须为文本');
    if (/[\u0000-\u001f\u007f-\u009f\u2028\u2029\ud800-\udfff]/u.test(value))
      throw new TypeError('目标只能包含单行可见文本');
    const text = (value.match(/\P{White_Space}+/gu) || []).join(' ');
    if (!text) throw new TypeError('目标不能为空');
    if (Array.from(text).length > MAX_LENGTH)
      throw new RangeError(`目标不能超过 ${MAX_LENGTH} 个字符`);
    return text;
  }

  function editor({ scenes, trigger, stop, save, warn }) {
    const byId = (id) => document.getElementById(id);
    const form = byId('goalEditor');
    form.innerHTML = `
      <input id="goalInput" autocomplete="off" spellcheck="false"
        aria-label="当前任务目标" placeholder="输入一句话目标">
      <button id="goalSave" type="submit">保存</button>
      <button id="goalDefault" type="button" title="恢复此场景的默认目标">恢复默认</button>
      <button id="goalCancel" type="button">取消</button>`;
    const text = byId('instruction'),
      display = byId('goalDisplay'),
      edit = byId('editGoal'),
      input = byId('goalInput'),
      restore = byId('goalDefault');
    let current, original, scene;

    function close(focus = false) {
      if (document.activeElement === input) input.blur();
      form.hidden = true;
      display.hidden = edit.hidden = false;
      if (focus) edit.focus({ preventScroll: true });
    }
    function render({ sceneId, instruction }) {
      if (sceneId === scene && current === instruction) return;
      // An external update supersedes any draft for the previous goal.
      if (!form.hidden) close();
      scene = sceneId;
      current = instruction;
      original = scenes.find(({ id }) => id === scene).instruction;
      text.textContent = text.title = trigger.title = current;
      restore.disabled = current === original;
      edit.classList.toggle('custom', !restore.disabled);
      edit.title = restore.disabled
        ? '只修改目标，不重置场景或机械臂'
        : '当前为自定义目标；点击修改，不重置场景或机械臂';
      byId('goalStatus').hidden = restore.disabled;
    }
    function apply(value) {
      try {
        save(value);
        close(true);
      } catch (error) {
        warn(error.message);
        input.focus({ preventScroll: true });
        input.select();
      }
    }
    edit.onclick = () => {
      stop();
      input.value = current;
      display.hidden = edit.hidden = true;
      form.hidden = false;
      input.focus({ preventScroll: true });
      input.select();
    };
    byId('goalCancel').onclick = () => close(true);
    restore.onclick = () => apply(original);
    form.onsubmit = (event) => {
      event.preventDefault();
      apply(input.value);
    };
    form.onkeydown = (event) => {
      const composing = event.isComposing || event.keyCode === 229;
      if (event.key === 'Enter' && (composing || event.repeat)) event.preventDefault();
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      if (!composing) close(true);
    };
    return { render, close, isOpen: () => !form.hidden };
  }

  root.SkydiveInstruction = Object.freeze({ normalize, editor });
})(window);
