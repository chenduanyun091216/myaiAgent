const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/manager/wichat/wichat.js','utf8');
const start=source.indexOf('  function trimWichatLink(');
const end=source.indexOf('  function renderLlmAnswer(',start);
const code=source.slice(start,end);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const state={mentionMembers:[{username:'alice',full_name:'Alice'}],user:{username:'me'}};
const context={esc,state,URL,location:{href:'https://manager.local/'}};
vm.createContext(context);
vm.runInContext(code+'\nglobalThis.renderBodyHtml=renderBodyHtml;globalThis.hydrateWichatLinks=hydrateWichatLinks;',context);
const html=context.renderBodyHtml('看这个 https://example.com/a?x=1&y=2 和 @alice');
assert.match(html,/href="https:\/\/example\.com\/a\?x=1&amp;y=2"/,'URLs keep escaped query separators');
assert.match(html,/target="_blank"/);
assert.match(html,/rel="noopener noreferrer"/);
assert.match(html,/wichat-mention[^>]*>@Alice</,'mentions still render');
assert.match(html,/https:\/\/example\.com\/a\?x=1&amp;y=2<\/a> 和/,'following text stays outside the link');
const punctuation=context.renderBodyHtml('(打开 https://example.com/a). 结束)');
assert.match(punctuation,/href="https:\/\/example\.com\/a"/,'trailing punctuation and unbalanced close brackets stay outside');
assert.match(punctuation,/<\/a>\)\. 结束\)/);
assert.doesNotMatch(context.renderBodyHtml('javascript:alert(1)'),/<a /,'only http(s) URLs are linkified');
const adjacent=context.renderBodyHtml('访问https://example.com查看详情');
assert.match(adjacent,/href="https:\/\/example\.com"[^>]*>https:\/\/example\.com<\/a>查看详情/,'CJK text directly after a URL stays outside the link');
assert.doesNotMatch(context.renderBodyHtml('<script>alert(1)</script>'),/<script>/,'message text stays escaped');
const hydrated=[];
const links=[
 {href:'https://example.com/x',link:{getAttribute:()=> 'https://example.com/x',classList:{add:name=>hydrated.push(name)},target:'',rel:''}},
 {href:'javascript:alert(1)',link:{getAttribute:()=> 'javascript:alert(1)',classList:{add:name=>hydrated.push(name)},target:'',rel:''}},
 {href:'/relative',link:{getAttribute:()=> '/relative',classList:{add:name=>hydrated.push(name)},target:'',rel:''}},
];
context.hydrateWichatLinks({querySelectorAll:()=>links.map(item=>item.link)});
assert.equal(links[0].link.target,'_blank');assert.equal(links[0].link.rel,'noopener noreferrer');
assert.equal(links[1].link.target,'','javascript URLs are not treated as external links');
assert.equal(links[2].link.target,'','relative links are not forced to a new tab');
assert.match(source,/hydrateWichatLinks\(messageBox\)/);
assert.match(fs.readFileSync('static/manager/wichat/wichat.css','utf8'),/\.wichat-message-link\{[^}]*text-decoration:underline/);
console.log('PASS WiChat links: http(s) linkification, punctuation, escaping, new-tab hydration and styling');
