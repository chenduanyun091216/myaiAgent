(() => {
  const ignoredProjectParts=new Set(['.git','.hg','.svn','node_modules','.venv','venv','__pycache__','.pytest_cache','.mypy_cache','.ruff_cache','dist','build','coverage','.next','.nuxt','target','.aws','.ssh','.azure','.gnupg','.kube']);
  function ignoredProjectPath(path) {
    const parts=String(path||'').split('/'),name=parts[parts.length-1].toLowerCase();
    return String(path).length>512||parts.some(part=>ignoredProjectParts.has(part.toLowerCase())||/[\\:*?"<>|]/.test(part))||name==='.env'||name.startsWith('.env.')||['id_rsa','id_ed25519','credentials','secrets.json','.npmrc','.pypirc','.netrc','.git-credentials','.htpasswd','terraform.tfstate','credentials.json','service-account.json','token.json','token','.envrc'].includes(name)||/\.(pem|key|p12|pfx|tfstate|tfvars)$/i.test(name);
  }

  async function collectProjectFiles(directoryHandle) {
    const files=[],directories=[]; let totalBytes=0, skipped=0;
    async function visit(directory,prefix='') {
      for await (const [name,handle] of directory.entries()) {
        const path=prefix?`${prefix}/${name}`:name;
        if(ignoredProjectPath(path)){skipped++;continue;}
        if(handle.kind==='directory'){if(directories.length>=1000)throw new Error('项目文件夹超过1000个上限');directories.push(path);await visit(handle,path);continue;}
        const file=await handle.getFile();
        if(file.size>64*1024*1024){skipped++;continue;}
        if(!/\.(docx|xlsx|pdf)$/i.test(path)){
          const buffer=await file.arrayBuffer();
          try { new TextDecoder('utf-8',{fatal:true}).decode(buffer); } catch(_){skipped++;continue;}
          if(new Uint8Array(buffer).includes(0)){skipped++;continue;}
        }
        if(files.length>=1000||totalBytes+file.size>256*1024*1024)throw new Error('项目文本文件超过上限（最多1000个文件、总计256 MiB）');
        totalBytes+=file.size; files.push({path,file});
      }
    }
    await visit(directoryHandle);
    files.directories=directories;
    return {files,directories,totalBytes,skipped};
  }

  async function collectSelectedProjectFiles(fileList, emptyFolderName='', workspaceUpload=false) {
    const selected=[...fileList],firstPath=selected[0]?.webkitRelativePath||'';
    const rootName=firstPath.split('/')[0]||(!selected.length?String(emptyFolderName||'').trim():'');
    if(!rootName&&!workspaceUpload)throw new Error(selected.length?'浏览器没有返回项目文件的相对路径，请通过HTTPS页面重新选择，或使用支持目录选择的Chrome或Edge。':'浏览器没有返回空文件夹名称，请输入项目文件夹名称。');
    if(/[\\/]/.test(rootName))throw new Error('项目文件夹名称不能包含路径分隔符。');
    const files=[],directories=new Set();let totalBytes=0,skipped=0;
    for(const file of selected){
      const relative=file.webkitRelativePath||'';
      const path=workspaceUpload?(relative||file.name):relative.startsWith(`${rootName}/`)?relative.slice(rootName.length+1):'';
      if(!path||ignoredProjectPath(path)){skipped++;continue;}
      if(file.size>64*1024*1024){skipped++;continue;}
      if(!/\.(docx|xlsx|pdf)$/i.test(path)){
        const buffer=await file.arrayBuffer();
        try {new TextDecoder('utf-8',{fatal:true}).decode(buffer);} catch(_){skipped++;continue;}
        if(new Uint8Array(buffer).includes(0)){skipped++;continue;}
      }
      if(files.length>=1000||totalBytes+file.size>256*1024*1024)throw new Error('项目文本文件超过上限（最多1000个文件、总计256 MiB）');
      totalBytes+=file.size;files.push({path,file});
      const parts=path.split('/');
      for(let index=1;index<parts.length;index++){
        directories.add(parts.slice(0,index).join('/'));
        if(directories.size>1000)throw new Error('项目文件夹超过1000个上限');
      }
    }
    files.directories=[...directories];
    return {name:rootName,files,directories:files.directories,totalBytes,skipped};
  }

  function planManualProjectUpload(projectFiles, state) {
    const serverFiles=new Set((state.files||[]).map(file=>file.path));
    const serverDirectories=new Set((state.directories||[]).map(item=>typeof item==='string'?item:item.path));
    const deletedFiles=new Set((state.deleted_files||[]).map(item=>item.path));
    const deletedDirectories=new Set(state.deleted_directories||[]);
    const additions=[];let skipped=0;
    for(const item of projectFiles){
      const parts=item.path.split('/');
      const parents=parts.slice(1).map((_,index)=>parts.slice(0,index+1).join('/'));
      const blocked=serverFiles.has(item.path)||serverDirectories.has(item.path)||deletedFiles.has(item.path)||
        deletedDirectories.has(item.path)||parents.some(parent=>serverFiles.has(parent)||deletedFiles.has(parent)||deletedDirectories.has(parent));
      if(blocked){skipped++;continue;}
      additions.push(item);
    }
    return {additions,skipped};
  }

  window.AgentStudioWorkspaceFiles={ignoredProjectPath, collectProjectFiles, collectSelectedProjectFiles, planManualProjectUpload};
})();
