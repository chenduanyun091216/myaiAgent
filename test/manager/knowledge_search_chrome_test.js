const assert = require('node:assert/strict');
const fs = require('node:fs');

const css = fs.readFileSync('static/manager/knowledge-base/knowledge-base.css', 'utf8');
function declarations(selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const match = css.match(new RegExp(`${escaped}\\s*\\{([^}]*)\\}`));
  assert.ok(match, `${selector} rule exists`);
  return match[1];
}

assert.match(declarations('#view-knowledge-base .knowledge-search-card'), /border:\s*1px solid/, 'outer search card keeps its border');
assert.match(declarations('#view-knowledge-base .knowledge-search-composer'), /border:\s*0(?:;|$)/, 'inner search component has no border');
assert.doesNotMatch(css, /\.knowledge-search-composer:focus-within\s*\{/, 'focus adds no outer ring to the search component');
assert.doesNotMatch(declarations('#view-knowledge-base .knowledge-search-composer.is-open'), /\bborder(?:-(?:color|top|right|bottom|left))?\s*:/, 'open suggestions add no border line');
assert.match(css, /interpolate-size:allow-keywords; height:auto; min-height:0; transition:height \.4s/, 'dropdown animates its actual height over 0.4 seconds');
assert.match(css, /\.knowledge-suggestions\[hidden\] \{ height:0; pointer-events:none; \}/, 'dropdown retracts to zero height');
assert.match(css, /@supports not \(\(interpolate-size:allow-keywords\) and \(transition-behavior:allow-discrete\)\)/, 'older browser engines receive the fallback dropdown animation');
assert.match(css, /@keyframes knowledge-suggestions-expand\s*\{\s*from \{ max-height:0; \}\s*to \{ max-height:560px; \}\s*\}/, 'fallback animation expands the clipped dropdown');
assert.match(css, /\.knowledge-suggestions:not\(\[hidden\]\) \{ animation:knowledge-suggestions-expand \.4s/, 'fallback animation runs when suggestions open');
assert.doesNotMatch(css, /knowledge-suggestions[^\n]*(?:clip-path|transition:opacity|animation:knowledge-suggestions-in)/, 'dropdown uses height movement without fading or clipping animation');
const reducedMotionBlocks = Array.from(css.matchAll(/@media\(prefers-reduced-motion:reduce\) \{([^}]*)\}/g), match => match[1]);
assert.ok(reducedMotionBlocks.some(block => /knowledge-suggestions/.test(block) && /transition:none/.test(block) && /animation:none/.test(block)), 'reduced-motion preference disables the dropdown animation');

console.log('knowledge search component chrome regression: passed');
