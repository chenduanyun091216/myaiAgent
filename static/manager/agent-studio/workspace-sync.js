/* Three-way reconciliation is independent of browser file access. */
(() => {
  function planWorkspaceSync(local, remote, baseline=new Map(), deleted=[]) {
    const actions=[],conflicts=[];
    const server=new Map(remote.map(file=>[file.path,file]));
    const removed=new Map(deleted.map(file=>[file.path,file.base_sha256]));
    for(const path of new Set([...local.keys(),...server.keys(),...baseline.keys(),...removed.keys()])){
      const left=local.get(path),right=server.get(path);
      if(!right&&removed.has(path)){
        if(!left)actions.push({type:'ackDeleted',path,expected:removed.get(path)});
        else if(left.hash===removed.get(path))actions.push({type:'removeLocal',path,expected:left.hash,ackDeleted:true});
        else conflicts.push(path);
        continue;
      }
      if(!left&&!right)continue;
      if(!right){
        if(!baseline.has(path))actions.push({type:'upload',path,expected:''});
        else if(left.hash===baseline.get(path))actions.push({type:'removeLocal',path,expected:left.hash});
        else conflicts.push(path);
      }else if(!left){
        if(!right.base_sha256)actions.push({type:'download',path,expected:''});
        else if(right.content_sha256===right.base_sha256)actions.push({type:'removeRemote',path,expected:right.content_sha256});
        else conflicts.push(path);
      }else if(left.hash===right.content_sha256){
        if(right.base_sha256!==right.content_sha256)actions.push({type:'ack',path,expected:right.content_sha256});
      }else if(left.hash===right.base_sha256){
        actions.push({type:'download',path,expected:left.hash});
      }else if(right.content_sha256===right.base_sha256){
        actions.push({type:'upload',path,expected:right.content_sha256});
      }else conflicts.push(path);
    }
    return {actions,conflicts};
  }
  function planDirectorySync(local, remote=[], deleted=[], localFiles=new Map(), remoteFiles=[], deletedFiles=[]) {
    const actions=[],conflicts=[],server=new Map(remote.map(item=>[item.path,item])),removed=new Set(deleted);
    const removedFiles=new Map(deletedFiles.map(item=>[item.path,item.base_sha256]));
    for(const path of new Set([...local,...server.keys(),...removed])){
      const left=local.has(path),right=server.get(path),prefix=path+'/';
      if(removed.has(path)&&!right){
        if(left&&([...localFiles].some(([file,item])=>file.startsWith(prefix)&&removedFiles.get(file)!==item.hash)||[...local].some(dir=>dir.startsWith(prefix)&&!removed.has(dir))))conflicts.push(path);
        else actions.push({type:left?'removeLocalDirectory':'ackDeletedDirectory',path});
      }else if(right&&!left){
        if(right.base_exists){
          if(remoteFiles.some(file=>file.path.startsWith(prefix)&&file.content_sha256!==file.base_sha256)||remote.some(dir=>dir.path.startsWith(prefix)&&!dir.base_exists))conflicts.push(path);
          else actions.push({type:'removeRemoteDirectory',path});
        }else actions.push({type:'createLocalDirectory',path});
      }else if(left&&!right)actions.push({type:'createRemoteDirectory',path});
      else if(left&&right&&!right.base_exists)actions.push({type:'ackDirectory',path});
    }
    const blocked=path=>conflicts.some(parent=>path===parent||path.startsWith(parent+'/'));
    return {actions:actions.filter(action=>!blocked(action.path)),conflicts};
  }
  window.planAgentWorkspaceSync=planWorkspaceSync;
  window.planAgentWorkspaceDirectories=planDirectorySync;
})();
