const assert = require('node:assert/strict');
const fs = require('node:fs');
const css = fs.readFileSync('static/manager/shared/manager-enterprise.css', 'utf8');
const html = fs.readFileSync('templates/manager/users.html', 'utf8');
assert.ok(/class="user-activity-table-scroll"[\s\S]*id="userActivityRows"[\s\S]*<\/table>\s*<\/div>\s*<div class="user-list-pagination"/.test(html), 'only the records table belongs to the list scroll container');
assert.match(html, /<th>记录类型<\/th><th>访问IP<\/th>/, 'activity table has an IP column beside the event type');
assert.ok(/#view-users:has\(#userActivityContent:not\(\[hidden\]\)\) > \.view-scroll\s*\{[^}]*overflow: hidden;/.test(css), 'activity view must not scroll the whole page');
assert.ok(/#view-users #userActivityContent:not\(\[hidden\]\)\s*\{[^}]*min-height: 0;/.test(css), 'activity content must shrink to available space');
assert.ok(/#view-users \.user-activity-table-scroll\s*\{[^}]*min-height: 0;[^}]*overflow: auto;/.test(css), 'table scrolls within remaining height');
assert.ok(/#shell #view-users:has\(#userActivityContent:not\(\[hidden\]\)\)\s*\{\s*height: 100%;/.test(css), 'activity view fits the content area including outer padding');
console.log('PASS activity list scroll containment and fixed pagination structure');

const usersCss = fs.readFileSync('static/manager/users/roles.css', 'utf8');
assert.match(html, /class="user-list-table-scroll"[^>]*>[\s\S]*?id="userRows"[\s\S]*?<\/table>\s*<\/div>\s*<div class="user-list-pagination"/, 'user pagination stays outside the scrolling table');
assert.match(usersCss, /#view-users:has\(#userListContent:not\(\[hidden\]\)\) > \.view-scroll\s*\{[^}]*overflow: hidden;/);
