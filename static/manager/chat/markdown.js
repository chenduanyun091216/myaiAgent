function renderManagerCodeBlock(code,language){const rawLanguage=String(language||'').trim().split(/\s+/)[0],lang=rawLanguage?(window.managerNormalizeLanguage?window.managerNormalizeLanguage(rawLanguage):rawLanguage):'',className=lang?` class="language-${escapeHtml(lang)}"`:'';const highlighted=window.managerSyntaxHighlight?window.managerSyntaxHighlight(code,lang):escapeHtml(code);return `<div class="chat-code-block"><div class="chat-code-header"><span>${escapeHtml(lang||'代码')}</span><button type="button" class="chat-code-copy">复制</button></div><pre><code${className}>${highlighted}</code></pre></div>`;}
function normalizeManagerTableTotals(text){const lines=text.split('\n'),isRow=line=>/^\s*\|?.+\|.+\|?.*$/.test(line)&&line.split('|').length>=3,isSeparator=line=>/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line),isTotal=line=>/^\s*\|?\s*(?:\*{2}|__)?(?:合计|总计|total)(?:\*{2}|__)?\s*(?:\||$)/i.test(line),normalize=line=>{const cells=line.trim().replace(/^\||\|$/g,'').split('|').map(cell=>cell.trim());return `| ${cells.join(' | ')} |`;};for(let i=0;i<lines.length-1;i++){if(!isRow(lines[i])||!isSeparator(lines[i+1]))continue;let j=i+2;while(j<lines.length&&isRow(lines[j]))j++;const blankStart=j;while(j<lines.length&&!lines[j].trim())j++;if(j<lines.length&&j>blankStart&&isTotal(lines[j])){lines.splice(blankStart,j-blankStart+1,normalize(lines[j]));i=blankStart;}}return lines.join('\n');}
// Keep the local typing cursor outside Markdown tables until the whole block is available.
function managerChatTableRevealPlan(content, complete){
 const tables=[];
 let limit=content.length;
 if(!content.includes('|')||!window.marked)return {tables,limit};
 const markdown=content.replace(/\r\n?/g,'\n');
 const crlf=Array.from(content.matchAll(/\r\n/g),match=>match.index);
 const sourceOffset=offset=>{
  for(const index of crlf){
   if(index>=offset)break;
   offset++;
  }
  return offset;
 };
 let end=0;
 for(const token of window.marked.lexer(markdown,{gfm:true})){
  const start=markdown.indexOf(token.raw,end);
  if(start<0)continue;
  end=start+token.raw.length;
  if(token.type==='table'){
   const trailing=markdown.slice(end);
   const following=trailing.trimStart();
   const nextLine=following.split('\n',1)[0];
   const firstLineMayExtend=!following.includes('\n')&&/^(?:[|*_]|合|总|t)/i.test(nextLine);
   if(!complete&&(!trailing.trim()||firstLineMayExtend)){
    limit=sourceOffset(start);
    break;
   }
   const nextEnd=trailing.length-following.length+nextLine.length;
   const withNextLine=token.raw+trailing.slice(0,nextEnd);
   if(nextLine&&normalizeManagerTableTotals(withNextLine)!==withNextLine)end+=nextEnd;
   tables.push([sourceOffset(start),sourceOffset(end)]);
  }else if(!complete&&token.type==='paragraph'&&!markdown.slice(end).trim()){
   // A trailing header can become a table when its delimiter line arrives.
   const lines=token.raw.trimEnd().split('\n');
   const last=lines.at(-1);
   const candidate=/^\s*[|:\-]/.test(last)&&lines.at(-2)?.includes('|')?lines.at(-2):last;
   if(candidate.includes('|'))limit=sourceOffset(start+token.raw.lastIndexOf(candidate));
  }
 }
 return {tables,limit};
}
function managerChatRevealUnits(content,plan,start=0){
 const units=[];
 for(const [first,last] of plan.tables){
  if(last<=start)continue;
  if(first>start)for(const character of content.slice(start,first))units.push(character);
  units.push(content.slice(Math.max(first,start),last));
  start=last;
 }
 return units.concat(Array.from(content.slice(start,plan.limit)));
}
function managerChatTableDownloadButton(title=''){
 const label=title?`下载CSV：${title}`:'下载CSV';
 return `<button type="button" class="chat-table-download" data-chat-table-download="${escapeHtml(title)}" aria-label="${escapeHtml(label)}" title="下载CSV"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v10m-4-4 4 4 4-4M5 16v4h14v-4"/></svg></button>`;
}
function wrapManagerTables(html,downloadTables=false){
 const template=document.createElement('template');
 template.innerHTML=html;
 template.content.querySelectorAll('table').forEach(table=>{
  const previous=table.previousElementSibling;
  const wrapper=document.createElement('div');
  wrapper.className='chat-table-scroll';
  table.before(wrapper);
  wrapper.appendChild(table);
  if(downloadTables!==true||!table.rows[0]?.cells.length)return;
  const previousText=previous?.textContent.trim()||'';
  const heading=previous?.matches('h1,h2,h3,h4,h5,h6')||
   (previous?.matches('p')&&previousText.length<=36&&!/[。！？.!?]/.test(previousText));
  const title=table.caption?.textContent.trim()||(heading?previousText.replace(/[:：]$/,'').trim():'');
  const group=document.createElement('div');
  group.className='chat-downloadable-table';
  group.innerHTML=managerChatTableDownloadButton(title);
  wrapper.before(group);
  group.appendChild(wrapper);
 });
 return template.innerHTML;
}
function normalizeManagerCjkEmphasis(text){const lines=String(text).split('\n');let fence='',inlineTicks=0;return lines.map(line=>{const fenceMatch=line.match(/^\s*(```+|~~~+)/);if(fenceMatch){if(!fence)fence=fenceMatch[1][0];else if(fence===fenceMatch[1][0])fence='';return line;}if(fence)return line;let output='',plain='';const flush=()=>{if(!plain)return;let normalized=plain.replace(/(_{1,3})([^_]+?)\1(?=[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}])/gu,(match,run,content)=>/[\p{P}\p{S}]$/u.test(content)?`${'*'.repeat(run.length)}${content}${'*'.repeat(run.length)}&#8203;`:match);const chars=Array.from(normalized),result=[];for(let i=0;i<chars.length;i++){const char=chars[i];if(char!=='*'){result.push(char);continue;}let end=i+1;while(end<chars.length&&chars[end]===char)end++;const run=chars.slice(i,end).join(''),before=chars[i-1]||'',after=chars[end]||'',hasOpener=chars.slice(0,i).join('').includes(run);result.push(run);if(end-i<=3&&hasOpener&&/[\p{P}\p{S}]/u.test(before)&&/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(after))result.push('&#8203;');i=end-1;}output+=result.join('');plain='';};for(let i=0;i<line.length;){if(line[i]==='<'){let end=i+1,quote='';while(end<line.length){const char=line[end];if(quote){if(char===quote)quote='';}else if(char==='"'||char==="'")quote=char;else if(char==='>')break;end++;}if(end<line.length&&/^<\/?[A-Za-z!]/.test(line.slice(i,end+1))){flush();output+=line.slice(i,end+1);i=end+1;continue;}}if(line[i]==='`'){let end=i+1;while(line[end]==='`')end++;const run=end-i;if(!inlineTicks){flush();inlineTicks=run;}else if(run===inlineTicks)inlineTicks=0;output+=line.slice(i,end);i=end;continue;}if(inlineTicks){output+=line[i++];continue;}plain+=line[i++];}flush();return output;}).join('\n');}
function renderManagerMarkdown(content,downloadTables=false){const text=normalizeManagerTableTotals(String(content||'').replace(/\r\n/g,'\n').trim());if(!text)return '';const markdown=normalizeManagerCjkEmphasis(text);if(window.marked&&window.DOMPurify){try{const renderer=new window.marked.Renderer();renderer.code=(code,language)=>renderManagerCodeBlock(code,language);return wrapManagerTables(window.DOMPurify.sanitize(window.marked.parse(markdown,{gfm:true,breaks:true,renderer})),downloadTables);}catch(_){}}return escapeHtml(text).replace(/\n/g,'<br>');}
function managerMarkdownSlug(value){return String(value||'').trim().toLowerCase().replace(/[`*_~]/g,'').replace(/[^\w\u00a0-\uffff -]/g,'').replace(/\s+/g,'-').replace(/-+/g,'-').replace(/^-|-$/g,'')||'section';}
function renderManagerMarkdownWithLineNumbers(content){const text=normalizeManagerTableTotals(String(content||'').replace(/\r\n/g,'\n').trim());if(!text)return '';const markdown=normalizeManagerCjkEmphasis(text);if(window.marked&&window.DOMPurify){try{const renderer=new window.marked.Renderer();renderer.code=(code,language)=>{const rawLanguage=String(language||'').trim().split(/\s+/)[0],lang=rawLanguage?(window.managerNormalizeLanguage?window.managerNormalizeLanguage(rawLanguage):rawLanguage):'',className=lang?` class="language-${escapeHtml(lang)}"`:'';const lines=String(code??'').split('\n').map((line,index)=>`<span class="manager-code-line"><span class="manager-code-number">${index+1}</span><span class="manager-code-text">${window.managerSyntaxHighlight?window.managerSyntaxHighlight(line,lang):escapeHtml(line)||' '}</span></span>`).join('');return `<div class="chat-code-block manager-numbered-code"><div class="chat-code-header"><span>${escapeHtml(lang||'代码')}</span><button type="button" class="chat-code-copy">复制</button></div><pre><code${className}>${lines}</code></pre></div>`;};const wrapper=document.createElement('div');wrapper.innerHTML=wrapManagerTables(window.DOMPurify.sanitize(window.marked.parse(markdown,{gfm:true,breaks:true,renderer})));const used=new Set();wrapper.querySelectorAll('h1,h2,h3,h4,h5,h6').forEach(heading=>{let id=managerMarkdownSlug(heading.textContent),base=id,index=2;while(used.has(id))id=`${base}-${index++}`;used.add(id);heading.id=id;});return wrapper.innerHTML;}catch(_){}}return escapeHtml(text).replace(/\n/g,'<br>');}
