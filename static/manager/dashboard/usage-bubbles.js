function managerUsageBubblePosition(wrapRect,svgRect,x,y,width,height) {
    if (!(wrapRect.width > 0 && svgRect.width > 0 && svgRect.height > 0)) return null;
    return {
        left: svgRect.left - wrapRect.left + x / width * svgRect.width,
        top: svgRect.top - wrapRect.top + y / height * svgRect.height,
    };
}
let usageBubbleResizeObserver,usageBubblePosition=()=>{};
const renderUsageChartFinal=renderUsageChart;
renderUsageChart=function(rows) {
    const recent=(rows||[]).slice(-14);
    renderUsageChartFinal(rows);
    const byDate=new Map(recent.map(row=>[row.date,{tokens:Number(row.total_tokens)||0,calls:Number(row.calls)||0}])),days=[];
    for(let offset=13;offset>=0;offset--){const day=new Date();day.setHours(0,0,0,0);day.setDate(day.getDate()-offset);const key=`${day.getFullYear()}-${String(day.getMonth()+1).padStart(2,'0')}-${String(day.getDate()).padStart(2,'0')}`;days.push({key,...(byDate.get(key)||{tokens:0,calls:0})});}
    const totalTokens=days.reduce((sum,day)=>sum+day.tokens,0),totalCalls=days.reduce((sum,day)=>sum+day.calls,0),today=days[days.length-1],formatTokens=value=>value>=10000?`${(value/10000).toFixed(2)}万`:value.toLocaleString();
    document.querySelector('#statLlmCallsTotal').textContent=totalCalls.toLocaleString();document.querySelector('#statLlmTokens').textContent=formatTokens(totalTokens);document.querySelector('#statLlmCallsToday').textContent=today.calls.toLocaleString();document.querySelector('#statLlmTokensToday').textContent=formatTokens(today.tokens);
    const wrap=document.querySelector('#usageChart .usage-chart-wrap'),svg=wrap?.querySelector('svg');
    if(!wrap||!svg)return;
    wrap.querySelector('.usage-bubbles')?.remove();
    const maxTokens=Math.max(...days.map(day=>day.tokens),0),maxCalls=Math.max(...days.map(day=>day.calls),0),tokenAxisMax=maxTokens*1.12,callAxisMax=maxCalls*1.28,width=720,height=160,padding=22,xAt=index=>padding+index*(width-padding*2)/(days.length-1),yAt=(value,max)=>height-padding-value*(height-padding*2)/(max||1),tokenPeak=days.reduce((best,day,index)=>day.tokens>days[best].tokens?index:best,0),callPeak=days.reduce((best,day,index)=>day.calls>days[best].calls?index:best,0),layer=document.createElement('div');
    layer.className='usage-bubbles';layer.style.visibility='hidden';
    [[callPeak,'max','calls'],[tokenPeak,'today','tokens']].forEach(([index,kind,series])=>{const day=days[index],value=series==='calls'?day.calls:day.tokens,bubble=document.createElement('span');bubble.className=`usage-bubble usage-bubble-${kind} usage-bubble-peak-${series}`;bubble.dataset.index=String(index);bubble.dataset.series=series;bubble.innerHTML=`<span><strong>${series==='calls'?'请求峰值':'Token峰值'}</strong><em>${series==='calls'?value.toLocaleString()+' 次':formatTokens(value)}</em></span>`;bubble.title=`${day.key} ${series==='calls'?'请求次数峰值':'Token 数峰值'}：${series==='calls'?value.toLocaleString()+' 次':formatTokens(value)}`;layer.append(bubble);});
    wrap.append(layer);
    usageBubblePosition=()=>{const wrapRect=wrap.getBoundingClientRect(),svgRect=svg.getBoundingClientRect();if(!(wrapRect.width>0&&svgRect.width>0&&svgRect.height>0))return;layer.querySelectorAll('.usage-bubble').forEach(bubble=>{const index=Number(bubble.dataset.index),series=bubble.dataset.series,y=yAt(days[index][series],series==='calls'?callAxisMax:tokenAxisMax),position=managerUsageBubblePosition(wrapRect,svgRect,xAt(index),y,width,height);if(position){bubble.style.left=`${position.left}px`;bubble.style.top=`${position.top}px`;}});layer.style.visibility='visible';};
    if(window.ResizeObserver){if(!usageBubbleResizeObserver)usageBubbleResizeObserver=new ResizeObserver(()=>usageBubblePosition());else usageBubbleResizeObserver.disconnect();usageBubbleResizeObserver.observe(wrap);usageBubbleResizeObserver.observe(svg);}
    usageBubblePosition();
};
