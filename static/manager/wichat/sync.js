/* Message reconciliation never treats the latest page as the entire history. */
(function(root){
  function order(messages){
    return [...messages].sort((a,b)=>{
      const aId=Number(a.id),bId=Number(b.id),aPersisted=Number.isFinite(aId)&&aId>0,bPersisted=Number.isFinite(bId)&&bId>0;
      if(aPersisted&&bPersisted)return aId-bId;
      if(aPersisted!==bPersisted)return aPersisted?-1:1;
      return 0;
    });
  }
  function merge(current,next,replaceIds=[]){
    const removed=new Set(replaceIds.map(String)),byId=new Map();
    current.forEach(message=>{if(!removed.has(String(message.id)))byId.set(String(message.id),message);});
    next.forEach(message=>byId.set(String(message.id),message));
    return order([...byId.values()]);
  }
  function latest(current,next){
    const first=next[0]?.id;
    return merge(current,next,first==null?[]:current.filter(message=>Number(message.id)>=Number(first)).map(message=>message.id));
  }
  function serial(run){
    let pending=null,active=null;
    return function request(options){
      pending=pending?{load:pending.load||options.load,bottom:pending.bottom||options.bottom,background:pending.background&&options.background}:options;
      if(!active)active=(async()=>{let result;try{while(pending){const next=pending;pending=null;result=await run(next);}}finally{active=null;}return result;})();
      return active;
    };
  }
  const api={merge,latest,order,serial};
  if(typeof module==='object')module.exports=api;
  else root.WiChatSync=api;
})(typeof window==='object'?window:globalThis);
