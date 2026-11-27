const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const security = fs.readFileSync('static/manager/app-config-security.js', 'utf8');
const masking = security.slice(security.indexOf('const enforceSecretMasking ='), security.indexOf('const removeSecretRevealControls ='));
const inputs = Object.fromEntries(['appCookieKey', 'appBdaReqSpellKey'].map(id => [id, { type: 'text', style: {}, value: 'test-only-key' }]));
vm.runInNewContext(`${masking}; enforceSecretMasking(); enforceSecretMasking();`, {
  document: { getElementById: id => inputs[id] },
});
for (const input of Object.values(inputs)) {
  assert.equal(input.type, 'text', 'API keys must not be credential fields');
  assert.equal(input.autocomplete, 'off');
  assert.equal(input.style.webkitTextSecurity, 'disc', 'keys remain visually masked');
  assert.equal(input.value, 'test-only-key', 'masking preserves the submitted key');
}

const tools = fs.readFileSync('templates/manager/common-tools.html', 'utf8');
const appConfig = fs.readFileSync('static/manager/app-config/view.js', 'utf8');
assert.match(appConfig, /Cookie\/接口\s*AES\s*加密密钥/);
const aesInput = tools.match(/<input\b[^>]*id="commonToolsAesKey"[^>]*>/)[0];
assert.match(aesInput, /type="text"/);
assert.match(aesInput, /autocomplete="off"/);
assert.match(aesInput, /-webkit-text-security:\s*disc/);
const auth = fs.readFileSync('templates/manager/auth.html', 'utf8');
assert.match(auth, /id="loginPassword" type="password" autocomplete="current-password"/);
console.log('PASS masked non-credential keys and login password semantics');
