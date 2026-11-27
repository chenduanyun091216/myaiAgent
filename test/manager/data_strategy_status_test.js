const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/manager/data-management/strategies.js', 'utf8');
const nodes = {};
const context = {
  $: id => nodes[id] ||= {}, escapeHtml: value => String(value ?? ''),
  managerUserDisplayName: value => value, integrationScheduleLabel: () => '每天',
  dataDistributionSubmitting: new Set(), dataIntegrationSubmitting: new Set(),
};
vm.createContext(context);
for (const name of ['formatDistributionTime', 'renderDataStrategyRunTime', 'distributionStatusLabel', 'renderDataDistributionStrategies', 'renderDataIntegrationStrategies']) {
  const start = source.indexOf(`function ${name}(`);
  const end = source.indexOf('\nfunction ', start + 1);
  vm.runInContext(source.slice(start, end < 0 ? undefined : end), context);
}
for (const kind of ['Distribution', 'Integration']) {
  for (const [duration, label] of [[null, '—'], [0, '0 ms'], [1250, '1.3秒']]) {
    context[`data${kind}Strategies`] = [{
      id: 1, last_run_at: '2026-11-18T08:30:00', last_run_duration_ms: duration,
    }];
    context[`renderData${kind}Strategies`]();
    assert.ok(nodes[`data${kind}StrategyRows`].innerHTML.includes(`2026-11-18 08:30:00<small>耗时 ${label}</small>`));
  }
  for (const enabled of [true, false]) {
    for (const status of ['failed', 'success', 'idle', 'running', 'cancelled']) {
      context[`data${kind}Strategies`] = [{id: 1, enabled, last_run_status: status}];
      context[`renderData${kind}Strategies`]();
      const html = nodes[`data${kind}StrategyRows`].innerHTML;
      const badge = html.match(/<span class="data-status ([^"]+)">([^<]+)<\/span>/);
      assert.ok(badge);
      assert.equal(badge[1], status === 'failed' ? 'is-failed' : enabled ? 'is-enabled' : 'is-disabled', `${kind}: ${enabled}/${status}`);
      assert.ok(badge[2].startsWith(enabled ? '已启用' : '已停用'));
      if (status === 'failed') assert.ok(badge[2].endsWith('失败'));
    }
  }
}
const css = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
assert.match(css, /#shell \.data-status\.is-failed\s*\{[^}]*color:\s*#b42318;[^}]*background:\s*#fef3f2;/);
console.log('PASS distribution and integration failures use red regardless of enabled state');
