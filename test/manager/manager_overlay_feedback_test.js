const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/manager/appearance.js','utf8');
const open=source.split('\n').find(line=>line.startsWith('function openManagerSettings()'));
const calls=[];
vm.runInNewContext(`${open};openManagerSettings();`,{
 $:()=>({classList:{remove:name=>calls.push(['show',name])}}),
 window:{raiseAgentStudioWorkbenchSettings:()=>calls.push(['raise'])},
 localStorage:{getItem:()=>null},
 managerThemeStorage:'theme',managerLayoutStorage:'layout',
 applyManagerTheme:()=>calls.push(['theme-reset']),applyManagerLayout:()=>calls.push(['layout-reset'])
});
assert.deepEqual(calls,[['show','hidden'],['raise']],'opening settings must preserve layout, theme and collapsed menu state');
const css=fs.readFileSync('static/manager/shared/manager-motion.css','utf8');
assert.match(css,/#settingsPanel\.hidden \.settings-drawer \{ transform: translateX\(100%\)/,'settings must slide fully out instead of moving 28px and waiting');
assert.match(css,/#personalFavoritesPanel\[hidden\] \.favorites-drawer \{ transform: translateX\(100%\)/,'favorites must slide completely out');
assert.match(css,/@starting-style \{ #personalFavoritesPanel \{ opacity: 0; \}/,'favorites backdrop must not appear fully dark in one frame');
console.log('PASS settings state preservation and complete drawer/backdrop feedback');

assert.match(css, /#shell #schedulerDrawer\.hidden \.scheduler-drawer[^}]*translateX\(100%\)/, 'scheduler drawer slides fully out before display is removed');
assert.match(css, /#wichat-window \.wichat-group-drawer\[hidden\][^}]*translateX\(100%\)/, 'group drawer retains a slide-out transition');
assert.match(css, /overlay\s+\.\d+s allow-discrete/, 'native dialogs retain their top-layer surface through closing');
assert.match(css, /#settingsPanel\.hidden \.settings-drawer[^}]*transition-duration: \.5s/, 'drawer exit is softened without a delayed removal timer');
assert.match(css, /#modal:not\(\.rag-reference-backdrop\),\s*#modal:not\(\.rag-reference-backdrop\) \.modal-card \{ transition: none !important; \}/, 'standard modal closes immediately to prevent a retained display-transition frame');
