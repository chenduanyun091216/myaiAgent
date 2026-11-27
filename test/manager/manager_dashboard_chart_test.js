'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../static/manager/dashboard/usage-bubbles.js'), 'utf8');
const chart = fs.readFileSync(path.join(__dirname, '../../static/manager/dashboard/usage-chart.js'), 'utf8');
const data = fs.readFileSync(path.join(__dirname, '../../static/manager/dashboard/data.js'), 'utf8');
const dashboardV2 = fs.readFileSync(path.join(__dirname, '../../static/manager/dashboard/dashboard-v2.js'), 'utf8');
const dashboardV2Css = fs.readFileSync(path.join(__dirname, '../../static/manager/dashboard/dashboard-v2.css'), 'utf8');
const auroraThemeCss = fs.readFileSync(path.join(__dirname, '../../static/manager/shared/manager-aurora-theme.css'), 'utf8');
const managerEnterpriseCss = fs.readFileSync(path.join(__dirname, '../../static/manager/shared/manager-enterprise.css'), 'utf8');
const scripts = fs.readFileSync(path.join(__dirname, '../../templates/manager/scripts.html'), 'utf8');
const tokenNumberFormatter = dashboardV2.match(/function formatDashboardV2Number\([\s\S]*?\n\}/);
const tokenFormatter = dashboardV2.match(/function formatDashboardV2Tokens\([\s\S]*?\n\}/);
assert(tokenNumberFormatter && tokenFormatter, 'Token formatters are available');
const tokenFormatContext = {};
vm.runInNewContext(`${tokenNumberFormatter[0]}\n${tokenFormatter[0]}`, tokenFormatContext);
assert.deepEqual(
  [999, 1000, 9999, 10000, 9999999, 10000000, 100000000].map(tokenFormatContext.formatDashboardV2Tokens),
  ['999', '1.00千', '10.00千', '1.00万', '1000.00万', '1.00千万', '1.00亿'],
  'Token values use the requested 千、万、千万、亿 thresholds',
);
const metricAnimator = dashboardV2.match(/function animateDashboardV2Metric\([\s\S]*?\n\}/);
assert(metricAnimator, 'the dashboard KPI count-up helper is available');
let animationFrames = [];
let metricValues = [];
const metricContext = {
  window: {matchMedia: () => ({matches: false})},
  performance: {now: () => 0},
  requestAnimationFrame: callback => animationFrames.push(callback),
};
vm.runInNewContext(metricAnimator[0], metricContext);
metricContext.animateDashboardV2Metric(816, value => metricValues.push(value));
animationFrames.shift()(1000);
assert.equal(metricValues[0], 0, 'the KPI animation starts at zero');
assert.ok(metricValues.at(-1) > 0 && metricValues.at(-1) < 816, 'the KPI animation advances through intermediate values');
animationFrames.shift()(2000);
assert.ok(metricValues.at(-1) > 0 && metricValues.at(-1) < 816, 'the KPI animation continues until its three-second duration completes');
animationFrames.shift()(3000);
assert.equal(metricValues.at(-1), 816, 'the KPI animation ends at the exact total');
assert.equal(animationFrames.length, 0, 'the KPI animation stops after reaching its total');
let sharedFirst = [], sharedSecond = [];
animationFrames = [];
metricContext.animateDashboardV2Metric(100, value => sharedFirst.push(value), 1000);
metricContext.animateDashboardV2Metric(200, value => sharedSecond.push(value), 1000);
assert.equal(animationFrames.length, 1, 'concurrent count-ups share one animation frame loop');
animationFrames.shift()(500);
assert.equal(animationFrames.length, 1, 'the shared loop schedules the next frame while jobs remain');
animationFrames.shift()(1000);
assert.equal(sharedFirst.at(-1), 100, 'the shared loop completes the first metric');
assert.equal(sharedSecond.at(-1), 200, 'the shared loop completes the second metric');
assert.equal(animationFrames.length, 0, 'the shared loop stops when no metric jobs remain');
let delayedAnimation;
metricContext.window.setTimeout = (callback, delay) => { delayedAnimation = {callback, delay}; };
metricValues = [];
metricContext.animateDashboardV2Metric(20, value => metricValues.push(value), 1000, 300);
assert.deepEqual(metricValues, [0], 'a delayed metric starts at zero');
assert.equal(delayedAnimation.delay, 300, 'a delayed metric waits for its configured start time');
delayedAnimation.callback();
animationFrames.shift()(1000);
assert.equal(metricValues.at(-1), 20, 'a delayed metric still reaches its exact total');
let reducedMotionValue;
metricContext.window.matchMedia = () => ({matches: true});
metricContext.animateDashboardV2Metric(123456, value => { reducedMotionValue = value; });
assert.equal(reducedMotionValue, 123456, 'reduced motion displays the total immediately');
assert.doesNotMatch(scripts, /dashboard\/(?:usage-chart|data|overview|usage-bubbles)\.js/, 'classic-only dashboard scripts are not loaded');
assert.match(chart, /function renderUsageChart\(rows\)/);
assert.match(chart, /usageRowsCache=rows\|\|\[\]/);
assert.match(data, /api\('\/jxai\/apijson\/manager\/dashboard'\)/);
assert.match(data, /renderUsageChart\(usage\.daily\)/);
const helper = dashboardV2.match(/function managerUsageBubblePosition\([\s\S]*?\n\}/);
assert(helper, 'new dashboard marker positioning helper is missing');

const context = {};
vm.runInNewContext(helper[0], context);
const position = context.managerUsageBubblePosition;

assert.equal(
  position({ left: 0, top: 0, width: 0, height: 0 }, { left: 0, top: 0, width: 0, height: 0 }, 382, 80, 720, 160),
  null,
  'markers should wait until the hidden chart has layout dimensions',
);
assert.deepEqual(
  { ...position({ left: 10, top: 20, width: 100, height: 50 }, { left: 15, top: 25, width: 720, height: 160 }, 382, 80, 720, 160) },
  { left: 387, top: 85 },
  'markers should map viewBox coordinates into the chart wrapper',
);
assert.match(source, /usageBubbleResizeObserver\.observe\(wrap\)/);
assert.match(source, /usageBubbleResizeObserver\.observe\(svg\)/);

const bubbleHelper = dashboardV2.match(/function dashboardV2BubbleIndices\(values = \[\]\) \{[\s\S]*?\n\}/);
assert(bubbleHelper, 'the chart selects enough usage markers');
const bubbleContext = {};
vm.runInNewContext(bubbleHelper[0], bubbleContext);
const topThreeBubbles = bubbleContext.dashboardV2BubbleIndices([0, 9, 0, 7, 0, 5, 0, 3, 0]);
assert.deepEqual(
  { indices: Array.from(topThreeBubbles.indices), maximumIndex: topThreeBubbles.maximumIndex },
  { indices: [1, 3, 5], maximumIndex: 1 },
  'no more than three bubbles mark the three highest usage values',
);
const tiedBubbles = bubbleContext.dashboardV2BubbleIndices([5, 5, 5, 5]);
assert.deepEqual(
  { indices: Array.from(tiedBubbles.indices), maximumIndex: tiedBubbles.maximumIndex },
  { indices: [0, 1, 2], maximumIndex: 0 },
  'equal values select the earliest days deterministically',
);
assert.match(dashboardV2, /dashboardV2BubbleIndices\(days\.map\(day => day\.tokens\)\)/);
assert.match(dashboardV2, /index === tokenBubbles\.maximumIndex \? 'maximum' : 'local'/);
assert.match(dashboardV2, /14日最高/);
assert.match(dashboardV2, /bubble\.dataset\.series = 'tokens'/);
assert.match(dashboardV2, /usage-bubble-content/, 'peak labels use a centered counter-rotated text layer');
assert.match(dashboardV2, /const valueMatch = valueLabel\.match\(/, 'the Token unit is separated from the numeric value');
assert.match(dashboardV2, /class="usage-bubble-value"/, 'peak values render separately from units');
assert.match(dashboardV2, /class="usage-bubble-unit"/, 'peak units render below the numeric value');
assert.match(dashboardV2, /--usage-bubble-value-font-size/,'peak numeric value length drives its font size');
assert.match(dashboardV2, /class="calls-bar"/, 'request counts render as bars');
assert.match(dashboardV2, /class="calls-bar" data-index="\$\{index\}"/, 'request bars retain their day index for hover details');
assert.doesNotMatch(dashboardV2, /callsBarLabels|calls-bar-label/, 'request counts are not permanently printed above bars');
assert.match(dashboardV2, /svg\.addEventListener\('pointermove', showTooltip\)/, 'chart hover displays request and token details');
assert.doesNotMatch(dashboardV2, /usage-bubble-peak-calls/, 'request counts do not render droplet markers');
assert.doesNotMatch(dashboardV2, /class="usage-line-draw calls-line"/, 'request counts no longer render as a curve');

const curveHelper = dashboardV2.match(/function dashboardV2CurveSegments\([\s\S]*?\n\}/);
assert(curveHelper, 'the token curve segment helper is missing');
const curveContext = {};
vm.runInNewContext(curveHelper[0], curveContext);
const curveSegments = curveContext.dashboardV2CurveSegments(
  [[0, 100], [50, 80], [100, 60], [150, 80], [200, 100], [250, 120], [300, 140]],
  [0, 2000, 4000, 6000, 8000, 10000, 10000],
);
assert.deepEqual(Array.from(curveSegments, segment => segment.strokeWidth.toFixed(2)), ['1.20', '1.60', '2.00', '2.40', '2.80', '3.00']);
const equalValueSegments = curveContext.dashboardV2CurveSegments([[0, 100], [50, 80], [100, 60]], [5000, 5000, 5000]);
assert.deepEqual(Array.from(equalValueSegments, segment => segment.strokeWidth), [2, 2], 'equal Token values use the neutral width');
const widthLimits = curveContext.dashboardV2CurveSegments([[0,100],[10,100],[20,80],[30,60],[40,40],[50,20],[60,40],[70,60],[80,80],[90,100],[100,120],[110,140],[120,160]], [0,0,10000,10000,10000,10000,10000,10000,10000,10000,10000,10000,10000]);
assert.equal(Math.max(...widthLimits.map(segment => segment.strokeWidth)), 3);
assert.equal(Math.min(...widthLimits.map(segment => segment.strokeWidth)), 1);
assert.ok(Math.abs(curveSegments.reduce((sum, segment) => sum + segment.duration, 0) - 3.5) < 0.0001, 'the curve animation spans three and a half seconds');
assert.equal(curveSegments[0].delay, 0, 'drawing starts at the left edge');
const curveArrivalTimes = [0, ...curveSegments.map(segment => segment.delay + segment.duration)];
assert.equal(curveArrivalTimes[3], curveSegments[0].duration + curveSegments[1].duration + curveSegments[2].duration, 'peak marker timing follows the curve to its point');
assert.match(dashboardV2, /curveArrivalTimes\[index\]/, 'each marker uses the curve arrival time for its peak index');
assert.match(dashboardV2, /dashboardV2CurveSegments\(tokenPoints, days\.map\(day => day\.tokens\)\)/, 'the usage chart scales curve width from daily Token values');
assert.match(dashboardV2, /--usage-bubble-delay/);
assert.match(dashboardV2, /event\.animationName === 'dashboard-usage-bubble-pop'/);
assert.match(dashboardV2Css, /animation-duration: var\(--usage-segment-duration, 3\.5s\)/, 'the Token curve uses a three-and-a-half-second animation');
assert.match(dashboardV2, /dashboardV2UsageDrawGeneration/, 'chart drawing is generation-guarded against stale renders');
assert.match(dashboardV2, /document\.readyState === 'complete'/, 'chart drawing waits for the initial document load');
assert.match(dashboardV2, /classList\.add\('is-drawing'\)/, 'the chart starts drawing only after the ready gate');
assert.match(dashboardV2Css, /:not\(\.is-drawing\) \.dashboard-v2-line-segment \{[^}]*animation: none;[^}]*stroke-dashoffset: 100;/s, 'the Token curve stays concealed until the draw gate opens');
assert.match(dashboardV2Css, /dashboard-usage-bubble-pop[\s\S]*?var\(--usage-bubble-delay, 0s\) both/, 'bubbles pop only after the curve reaches each peak');
assert.match(dashboardV2Css, /\.usage-bubble > span \{[^}]*background: #167f78;/, 'usage droplets use one solid teal color across themes');
assert.match(dashboardV2Css, /\.usage-bubble-maximum > span \{[^}]*background: #b85072;/, 'maximum usage droplets use one solid rose color across themes');
assert.match(auroraThemeCss, /#view-dashboard-v2 \.dashboard-v2-chart \.usage-bubble-maximum > span \{\s*background: #b85072;/, 'Aurora maximum usage droplets use the muted red used by the green theme');
assert.match(dashboardV2, /Math\.min\(12, 40 \/ \(numericLabel\.length \* 0\.5\)\)/, 'peak values adapt with a balanced maximum size');
assert.match(dashboardV2Css, /usage-bubble-value \{[^}]*max-width: 40px;[^}]*font-size: var\(--usage-bubble-value-font-size, 12px\)/, 'peak values stay inside the droplet with a balanced size');
assert.match(dashboardV2Css, /usage-bubble-unit \{[^}]*font-size: 7\.5px/, 'the unit is shown below the value');
assert.match(dashboardV2Css, /prefers-reduced-motion: reduce[\s\S]*?usage-bubble > span \{ opacity: 1; transform: rotate\(-45deg\); animation: none; pointer-events: auto; \}/, 'reduced-motion mode reveals bubbles with the immediately visible curve');
assert.match(dashboardV2Css, /prefers-reduced-motion: reduce[\s\S]*?\.dashboard-v2-line-segment \{\s*stroke-dashoffset: 0;\s*animation: none;/, 'reduced-motion settings keep the full Token curve visible');
assert.match(dashboardV2, /right\.count - left\.count \|\| left\.index - right\.index/, 'collection callouts are ordered by descending document count');
assert.match(dashboardV2, /const calloutInterval = animatedCallouts\.length \? 3000 \/ animatedCallouts\.length : 0;/, 'collection callouts spread their entrance across three seconds');
assert.match(dashboardV2Css, /dashboard-v2-callout-pop[\s\S]*?var\(--dashboard-v2-callout-duration, 500ms\)[\s\S]*?var\(--dashboard-v2-callout-delay, 0ms\) both/, 'collection leaders and values use the configured duration and ranked delay');
assert.match(dashboardV2, /const taskRowInterval = rows\.length \? 3000 \/ rows\.length : 0;/, 'task rows spread their entrance across three seconds');
assert.match(dashboardV2Css, /dashboard-v2-task-row-enter[\s\S]*?var\(--dashboard-v2-task-row-duration, 1s\)[\s\S]*?var\(--dashboard-v2-task-row-delay, 0ms\) both/, 'task rows use the configured duration and staggered entrance');
assert.match(dashboardV2Css, /prefers-reduced-motion: reduce[\s\S]*?\.dashboard-v2-pie-callout \{ animation: none; opacity: var\(--dashboard-v2-callout-opacity, 1\); transform: none; \}/, 'reduced-motion mode shows task rows and chart labels immediately');
assert.match(dashboardV2, /value\.setAttribute\('class', 'dashboard-v2-pie-callout-value'\)/, 'collection counts use their own larger numeric style');
assert.match(dashboardV2, /animateDashboardV2Metric\(count, current => \{[\s\S]*?value\.textContent = `\$\{currentPercent\}% · \$\{formatDashboardV2Number\(current\)\}`;[\s\S]*?\}, duration, delay\);/, 'collection values count up through the remaining stagger interval');
assert.match(dashboardV2, /animateDashboardV2Metric\(documents, current => \{[\s\S]*?centerCount\.textContent = formatDashboardV2Number\(current\);[\s\S]*?\}, 3000\);/, 'the chart center total counts up for three seconds');
assert.match(dashboardV2Css, /dashboard-v2-pie-callout-value \{ font-family: "Barlow Condensed", "DIN Alternate", "Arial Narrow", sans-serif; font-size: 12px;/, 'collection values reuse the KPI number font at a larger size');
assert.match(dashboardV2Css, /dashboard-v2-pie-total \{[^}]*font-family: "Barlow Condensed", "DIN Alternate", "Arial Narrow", sans-serif; font-size: 15px;/, 'the chart center total uses the KPI number font');
assert.match(managerEnterpriseCss, /#shell #account \{ border-radius:8px; \}/, 'the account card uses a reduced corner radius');
assert.match(managerEnterpriseCss, /#shell :is\(#settingsBtn, #logoutBtn\) \{ border-radius:7px; \}/, 'sidebar action buttons use matching reduced corner radii');

console.log('dashboard chart resize test passed');
