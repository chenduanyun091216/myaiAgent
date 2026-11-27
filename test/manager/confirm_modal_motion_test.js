const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('static/manager/manager-core-base.js', 'utf8');
const motionCss = fs.readFileSync('static/manager/shared/manager-motion.css', 'utf8');
const modalSource = source.slice(source.indexOf('function modal('), source.indexOf('\nconst uiAlert ='));

function createHarness(reducedMotion = false) {
  const timers = [];
  const elements = Object.fromEntries(['modal', 'modalInput', 'modalTextarea', 'modalToggleRow', 'modalToggle', 'modalTitle', 'modalMessage', 'modalToggleLabel', 'modalCancel', 'modalOk'].map(id => [id, {
    classList: {
      values: new Set(id === 'modal' ? ['hidden'] : []),
      add(value) { this.values.add(value); },
      remove(...values) { values.forEach(value => this.values.delete(value)); },
      contains(value) { return this.values.has(value); },
      toggle(value, force) { if (force ?? !this.values.has(value)) this.values.add(value); else this.values.delete(value); },
    },
    focus() {},
    value: '',
    checked: false,
    onclick: null,
    textContent: '',
  }]));
  const context = {
    $: id => elements[id],
    window: {
      matchMedia: () => ({matches: reducedMotion}),
      setTimeout: (callback, delay) => { timers.push({callback, delay}); return timers.length; },
    },
  };
  vm.createContext(context);
  vm.runInContext(`${modalSource}\nthis.openModal = modal;`, context);
  return {context, elements, timers};
}

async function main() {
  const {context, elements, timers} = createHarness();
  const unsettled = Symbol('unsettled');
  let settled = unsettled;
  const confirmation = context.openModal('请确认', '确定退出登录吗？', {confirm: true}).then(value => { settled = value; });
  assert.equal(elements.modal.classList.contains('modal-confirm-dialog'), true, 'plain confirmation dialogs get the scoped motion class');
  assert.equal(elements.modal.classList.contains('hidden'), false, 'confirmation dialog opens');
  elements.modalCancel.onclick();
  assert.equal(elements.modal.classList.contains('modal-confirm-closing'), true, 'confirmation dialog enters its closing state');
  assert.equal(elements.modal.classList.contains('hidden'), false, 'confirmation dialog stays visible while closing');
  assert.equal(settled, unsettled, 'confirmation promise waits until the exit animation completes');
  assert.equal(timers[0].delay, 220, 'exit delay matches the CSS animation duration');
  timers[0].callback();
  await confirmation;
  assert.equal(elements.modal.classList.contains('hidden'), true, 'confirmation dialog hides after the exit animation');
  assert.equal(settled, false, 'cancel still resolves to false after the exit animation');

  const accepted = createHarness();
  let acceptedValue;
  const acceptedConfirmation = accepted.context.openModal('请确认', '确定退出登录吗？', {confirm: true}).then(value => { acceptedValue = value; });
  accepted.elements.modalOk.onclick();
  assert.equal(accepted.elements.modal.classList.contains('modal-confirm-closing'), true, 'confirm action uses the same exit animation');
  accepted.timers[0].callback();
  await acceptedConfirmation;
  assert.equal(acceptedValue, true, 'confirm still resolves to true after the exit animation');

  for (const title of ['提示', '错误']) {
    const ordinary = createHarness();
    const alert = ordinary.context.openModal(title, '保存失败');
    assert.equal(ordinary.elements.modal.classList.contains('modal-confirm-dialog'), false, `${title} dialogs do not get confirmation motion`);
    ordinary.elements.modalOk.onclick();
    assert.equal(ordinary.elements.modal.classList.contains('hidden'), true, `${title} dialogs keep their existing immediate close behavior`);
    assert.equal(ordinary.timers.length, 0, `${title} dialogs do not schedule an exit animation`);
    await alert;
  }

  const prompt = createHarness();
  const inputPrompt = prompt.context.openModal('请输入', '输入名称', {confirm: true, input: true});
  assert.equal(prompt.elements.modal.classList.contains('modal-confirm-dialog'), false, 'input prompts remain outside the scoped confirmation animation');
  prompt.elements.modalCancel.onclick();
  assert.equal(prompt.elements.modal.classList.contains('hidden'), true, 'input prompts keep their existing immediate close behavior');
  await inputPrompt;

  const reduced = createHarness(true);
  const reducedConfirm = reduced.context.openModal('请确认', '确定退出登录吗？', {confirm: true});
  reduced.elements.modalCancel.onclick();
  assert.equal(reduced.elements.modal.classList.contains('hidden'), true, 'reduced-motion preference skips the exit delay');
  assert.equal(reduced.timers.length, 0, 'reduced-motion preference schedules no animation timer');
  await reducedConfirm;

  assert.match(motionCss, /#modal\.modal-confirm-dialog:not\(\.hidden\)/, 'opening animation targets only the scoped confirmation dialog');
  assert.match(motionCss, /#modal\.modal-confirm-dialog\.modal-confirm-closing/, 'closing animation targets only the scoped confirmation dialog');
  console.log('confirmation modal motion regression: passed');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
