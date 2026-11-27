const chatAttachmentExtensions = 'docx pptx xls xlsx xlsm pdf txt md markdown csv json log xml html htm css js py java go rs bash c cc conf cpp h hpp ini sh sql toml ts tsx vue yaml yml png jpg jpeg gif webp bmp tif tiff heic heif'.split(' ');
const chatAttachmentAccept = chatAttachmentExtensions.map(extension => '.' + extension).concat('text/*', 'image/*').join(',');

function addChatAttachmentFiles(pending, files) {
  let notice = '';
  for (const file of files) {
    if (pending.length >= 10) return '一次最多添加10个附件';
    const extension = file.name.split('.').pop().toLowerCase();
    if (!chatAttachmentExtensions.includes(extension)) {
      notice = `暂不支持${file.name}；请选择常见文本、DOCX、PPTX、XLSX/XLSM、PDF或图片文件`;
      continue;
    }
    pending.push({name: file.name, file});
  }
  return notice;
}

async function uploadChatAttachmentFiles(files, anchor, signal) {
  let uploaded = false;
  try {
    for (const item of files) {
      if (item.reference) continue;
      if (!item.file) throw new Error(`附件${item.name}已失效，请重新选择`);
      const form = new FormData();
      form.append('file', item.file);
      form.append('source', 'chat_upload');
      const result = await api('/myai/apijson/manager/files', {
        method: 'POST', body: form, signal, uploadProgress: {anchor, label: item.name},
      });
      if (!result.file?.file_id) throw new Error(`附件${item.name}上传失败`);
      item.reference = result.file;
      uploaded = true;
    }
  } finally {
    if (uploaded) window.notifyManagerFilesChanged?.('chat_upload');
  }
  return files.map(item => item.reference);
}

function bindChatFileSelection(textarea, picker, addFiles) {
  picker.accept = chatAttachmentAccept;
  picker.onchange = () => {
    const files = Array.from(picker.files || []);
    picker.value = '';
    if (files.length) addFiles(files);
  };
  bindFilePaste(textarea, addFiles);
}

function bindFilePaste(input, addFiles, listen=(target,...args)=>target.addEventListener(...args), onPaste) {
  listen(input,'paste', event => {
    onPaste?.(event);
    if (event.defaultPrevented) return;
    const clipboard = event.clipboardData;
    const files = Array.from(clipboard?.files || []);
    const itemFiles = Array.from(clipboard?.items || [])
      .filter(item => item.kind === 'file')
      .map(item => item.getAsFile())
      .filter(Boolean);
    const batch = itemFiles.length > files.length ? itemFiles : files;
    if (!batch.length) return;
    event.preventDefault();
    addFiles(batch);
  });
}
function initManagerUpload(){const row=$('managerChatInput')?.closest('.chat-compose-row'),modeBar=row?.closest('.chat-composer')?.querySelector('.chat-mode-bar');if(!row||row.closest('.chat-composer')?.querySelector('.manager-upload-btn'))return;const input=document.createElement('input');input.type='file';input.multiple=true;input.accept=chatAttachmentAccept;input.hidden=true;const button=document.createElement('button');button.type='button';button.className='manager-upload-btn';button.title='上传文档、文本文件或图片！';button.textContent='↑';const notice=document.createElement('div');notice.className='manager-file-notice';notice.hidden=true;notice.textContent='';row.parentElement.insertBefore(notice,row);row.prepend(input);if(modeBar)modeBar.prepend(button);else row.prepend(button);button.onclick=()=>input.click();input.onchange=()=>{$('managerChatInput').focus();};}
function initManagerAttachments(){const row=$('managerChatInput')?.closest('.chat-compose-row'),input=row?.querySelector('input[type=file]'),notice=row?.parentElement.querySelector('.manager-file-notice'),mode=$('managerChatMode');if(!row||!input||!mode)return;managerChat.pendingFiles=[];if(notice)notice.hidden=true;const list=document.createElement('div');list.className='manager-attachments';row.parentElement.insertBefore(list,row);const render=()=>{list.innerHTML=managerChat.pendingFiles.map((file,index)=>`<span class="manager-attachment"><span title="${escapeHtml(file.name)}">📎 ${escapeHtml(file.name)}</span><button type="button" data-attachment-index="${index}" title="删除附件">×</button></span>`).join('');};bindChatFileSelection($('managerChatInput'),input,files=>{const message=addChatAttachmentFiles(managerChat.pendingFiles,files);if(notice){notice.textContent=message;notice.hidden=!message;}render();$('managerChatInput').focus();});list.onclick=event=>{const button=event.target.closest('[data-attachment-index]');if(!button)return;managerChat.pendingFiles.splice(Number(button.dataset.attachmentIndex),1);render();};render();}
