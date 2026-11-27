function managerChatCsvCell(cell){
 if(cell.hasAttribute('data-chat-csv-empty'))return '""';
 const content=cell.cloneNode(true);
 content.querySelectorAll('br, .chat-downloadable-table').forEach(node=>{
  if(node.tagName==='BR')node.replaceWith('\n');
  else node.remove();
 });
 let value=content.textContent;
 // Keep formula-like text inert in spreadsheets while preserving signed numbers.
 if(/^[\t\r\n]|^\s*[=+@\-＝＋＠－]/u.test(value)&&!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value))value="'"+value;
 return '"'+value.replace(/"/g,'""')+'"';
}
function downloadManagerChatTable(button){
 const table=button.closest('.chat-downloadable-table')?.querySelector(':scope > .chat-table-scroll > table');
 if(!table?.rows.length)throw new Error('表格中没有可下载的内容');
 const rows=Array.from(table.rows,row=>Array.from(row.cells,managerChatCsvCell).join(','));
 const link=document.createElement('a');
 const header=table.tHead?.rows[0]||table.rows[0];
 const columns=Array.from(header.cells,cell=>cell.textContent.trim()).filter(Boolean).slice(0,3).join('-');
 const title=button.dataset.chatTableDownload.trim()||columns||`表格-${new Date().toISOString().slice(0,10)}`;
 link.download=title.replace(/[\\/:*?"<>|\u0000-\u001f]/g,'_').slice(0,100)+'.csv';
 const url=URL.createObjectURL(new Blob(['\ufeff',rows.join('\r\n')+'\r\n'],{type:'text/csv;charset=utf-8'}));
 link.href=url;
 try{
  document.body.append(link);
  link.click();
 }finally{
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
}
function managerChatMessageActions(message,index){if(message.role!=='user')return '';return `<div class="chat-message-actions"><button type="button" data-chat-message-action="edit" data-message-index="${index}" aria-label="修改" title="修改"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 5 5 5M4 20l4.2-.8L19 8.4a2.1 2.1 0 0 0-3-3L5.2 16.2 4 20Z"/><path d="M13 20h7"/></svg></button><button type="button" data-chat-message-action="copy" data-message-index="${index}" aria-label="复制" title="复制"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg></button></div>`;}
$('managerChatMessages').onclick=async event=>{
 const downloadButton=event.target.closest('.chat-table-download');
 if(downloadButton){
  try{downloadManagerChatTable(downloadButton);}
  catch(error){uiAlert('下载CSV失败：'+error.message);}
  return;
 }
 const messageAction=event.target.closest('[data-chat-message-action]');if(messageAction){const index=Number(messageAction.dataset.messageIndex),message=managerChatCurrent()?.messages?.[index];if(!message||message.role!=='user')return;if(messageAction.dataset.chatMessageAction==='edit'){const input=$('managerChatInput');input.value=message.content||'';input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();input.setSelectionRange(input.value.length,input.value.length);}else if(messageAction.dataset.chatMessageAction==='copy'){try{await copyManagerText(message.content||'');window.ManagerActionFeedback?.success(messageAction,'已复制');}catch(error){uiAlert('复制失败：'+error.message);}}return;}const copyButton=event.target.closest('.chat-code-copy');if(copyButton){const code=extractManagerCodeText(copyButton.closest('.chat-code-block')?.querySelector('code'));try{await copyManagerText(code);window.ManagerActionFeedback?.success(copyButton,'已复制');}catch(e){uiAlert('复制失败：'+e.message);}return;}const button=event.target.closest('[data-suggest]');if(button){$('managerChatInput').value=button.dataset.suggest;$('managerChatInput').focus();}};
