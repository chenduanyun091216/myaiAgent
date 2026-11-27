const assert = require('assert');
const fs = require('fs');
const path = require('path');

const source = fs.readFileSync(path.join(__dirname, '../../static/manager/agent-studio/agent-studio.js'), 'utf8');
const marker = "el('agentStudioWorkInput').addEventListener('keydown',event=>{";
const start = source.indexOf(marker);
const end = source.indexOf('\n  });', start);
assert.ok(start >= 0 && end > start, 'work composer keydown handler should exist');
const onKeydown = new Function('event', 'el', source.slice(start + marker.length, end));

function dispatch({isComposing = false, keyCode = 13, key = 'Enter', shiftKey = false} = {}) {
  let prevented = false;
  let submits = 0;
  onKeydown({key, keyCode, isComposing, shiftKey, preventDefault() { prevented = true; }}, id => ({
    requestSubmit() { if (id === 'agentStudioWorkComposer') submits++; },
  }));
  return {prevented, submits};
}

assert.deepStrictEqual(dispatch({isComposing: true, keyCode: 229}), {prevented: false, submits: 0}, 'Enter during IME composition must only confirm the candidate');
assert.deepStrictEqual(dispatch({isComposing: false, keyCode: 229}), {prevented: false, submits: 0}, 'legacy IME Enter must not submit');
assert.deepStrictEqual(dispatch(), {prevented: true, submits: 1}, 'plain Enter submits the message');
assert.deepStrictEqual(dispatch({shiftKey: true}), {prevented: false, submits: 0}, 'Shift+Enter stays in the textarea');
console.log('PASS Agent Studio work composer IME Enter handling');
