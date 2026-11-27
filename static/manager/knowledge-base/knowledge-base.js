(() => {
  const $ = id => document.getElementById(id);
  const path = '/myai/apijson/manager/knowledge';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const request = (suffix, payload={}) => api(path + suffix, {method:'POST', body:JSON.stringify(payload)});
  const status = item => ({queued:'等待解析',processing:'正在解析',ready:'可检索',saved:'仅保存附件',failed:'解析失败'})[item.status] || item.status;
  let loaded = false;
  let currentScope = '';
  let knowledgeDialogCloseTimer = 0;
  let knowledgePreviewRequest = 0;
  let knowledgePreviewCloseTimer = 0;
  let knowledgeScopeRequest = 0;
  let knowledgeSearchRequest = 0;
  let knowledgeSearchPage = null;
  let knowledgeResultsExit = null;
  let categories = [];
  const pendingLikes = new Set();
  const pendingDeletes = new Set();
  let knowledgeCardMenu;
  const historyIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/></svg>';
  const popularIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></svg>';
  function setSuggestions(open) {
    if (open && !$('knowledgeResults').hidden) return;
    $('knowledgeSuggestions').hidden = !open;
    $('knowledgeSearchInput').setAttribute('aria-expanded', String(open));
    document.querySelector('.knowledge-search-composer').classList.toggle('is-open', open);
  }
  function setSearchLoading(loading) {
    $('knowledgeSearchProgress').hidden = !loading;
    $('knowledgeSearchForm').setAttribute('aria-busy', String(loading));
    $('knowledgeSearchInput').setAttribute('aria-busy', String(loading));
  }
  function renderSearchCategories(selected = $('knowledgeSearchCategory').value) {
    const colors = ['--kb-chart-1', '--kb-chart-2', '--kb-chart-3', '--kb-chart-4', '--kb-chart-5', '--kb-chart-6'];
    $('knowledgeCategoryFilters').innerHTML = [
      {key:'all', label:'全部分类'},
      ...categories.map((item, index) => ({key:item.key, label:item.label, color:colors[index % colors.length]})),
    ].map(item => `<button type="button" class="knowledge-filter-chip${item.key===selected?' is-selected':''}" data-knowledge-category="${esc(item.key)}" aria-pressed="${item.key===selected}" style="--knowledge-category-color:var(${item.color || colors[0]})">${esc(item.label)}</button>`).join('');
  }
  function renderHistory(history) {
    $('knowledgeHistory').innerHTML = history.length
      ? history.map(query => `<button type="button" title="${esc(query)}" data-knowledge-question="${esc(query)}">${historyIcon}<span>${esc(query)}</span></button>`).join('')
      : '<span class="knowledge-muted">暂无搜索历史</span>';
    $('knowledgeClearHistory').hidden = !history.length;
  }

  const formatKnowledgeNumber = value => Math.max(0, Number(value) || 0).toLocaleString('zh-CN');

  function animateKnowledgeMetric(value, render, duration=3000, delay=0) {
    const generation = window.knowledgeAnimationGeneration || 0;
    const total = Math.max(0, Number(value) || 0);
    if (!total || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { render(total); return; }
    let start;
    const update = now => {
      if (generation !== (window.knowledgeAnimationGeneration || 0)) return;
      const progress = Math.min(1, (now - start) / duration);
      render(Math.round(total * (1 - (1 - progress) ** 3)));
      if (progress < 1) requestAnimationFrame(update);
      else render(total);
    };
    const begin = () => { start = performance.now(); requestAnimationFrame(update); };
    render(0);
    if (delay) window.setTimeout(begin, delay); else begin();
  }

  function animateKnowledgeCounts(entries) {
    const maximum = Math.max(0, ...entries.map(([, value]) => Number(value) || 0));
    animateKnowledgeMetric(maximum, current => entries.forEach(([id, value]) => {
      $(id).textContent = formatKnowledgeNumber(maximum ? Math.round(value * current / maximum) : 0);
    }));
  }

  function renderKnowledgeCategoryChart(categories) {
    const list = $('knowledgeCategoryChart');
    const sorted = categories.map(item=>({label:String(item.label||'未分类'),count:Math.max(0,Number(item.count)||0)}))
      .sort((left,right)=>right.count-left.count);
    const visible = sorted.length>6 ? [...sorted.slice(0,5),{label:'其他分类',count:sorted.slice(5).reduce((sum,item)=>sum+item.count,0)}] : sorted;
    const total = visible.reduce((sum,item)=>sum+item.count,0);
    const svgNS='http://www.w3.org/2000/svg', chart=document.createElementNS(svgNS,'svg');
    chart.setAttribute('class','knowledge-dashboard-pie');
    chart.setAttribute('viewBox','0 0 100 100');
    chart.setAttribute('preserveAspectRatio','xMidYMid meet');
    chart.setAttribute('role','img');
    chart.setAttribute('aria-label',`知识分类分布，共${formatKnowledgeNumber(total)}条知识`);
    const circumference=2*Math.PI*44, track=document.createElementNS(svgNS,'circle');
    track.setAttribute('class','knowledge-dashboard-pie-track'); track.setAttribute('cx','50'); track.setAttribute('cy','50'); track.setAttribute('r','44'); chart.append(track);
    const detail=document.createElement('div'); detail.className='knowledge-dashboard-pie-detail'; detail.hidden=true;
    const slices=total?visible.map((item,index)=>({item,index})).filter(({item})=>item.count>0):[{item:{label:'暂无知识',count:0},index:0}];
    let offset=0;
    slices.forEach(({item,index})=>{
      const length=total?item.count/total*circumference:circumference, segment=Math.max(0,length-(slices.length>1?.6:0));
      const slice=document.createElementNS(svgNS,'circle'); slice.setAttribute('class','knowledge-dashboard-pie-slice'); slice.dataset.categoryIndex=String(index);
      slice.setAttribute('cx','50'); slice.setAttribute('cy','50'); slice.setAttribute('r','44'); slice.setAttribute('stroke',`var(--kb-chart-${index%6+1})`);
      slice.setAttribute('stroke-dasharray',`${segment} ${circumference-segment}`); slice.setAttribute('stroke-dashoffset',String(-offset));
      slice.setAttribute('transform','rotate(-90 50 50)');
      const percent=total?Math.round(item.count/total*100):0;
      slice.setAttribute('aria-label',`${item.label}，${formatKnowledgeNumber(item.count)}条，占比${percent}%`);
      const showDetail=event=>{
        detail.replaceChildren(); const name=document.createElement('strong'), values=document.createElement('span');
        name.textContent=item.label; values.textContent=`${formatKnowledgeNumber(item.count)}条 · ${percent}%`; detail.append(name,values); detail.hidden=false;
        const bounds=list.getBoundingClientRect(), card=detail.getBoundingClientRect();
        detail.style.left=`${Math.max(8,Math.min((event.clientX||bounds.left+8)-bounds.left+10,bounds.width-card.width-8))}px`;
        detail.style.top=`${Math.max(8,Math.min((event.clientY||bounds.top+8)-bounds.top+10,bounds.height-card.height-8))}px`;
      };
      slice.addEventListener('pointerenter',showDetail); slice.addEventListener('pointermove',showDetail); slice.addEventListener('pointerleave',()=>{detail.hidden=true;});
      chart.append(slice);
      offset+=length;
    });
    const center=document.createElementNS(svgNS,'text'); center.setAttribute('class','knowledge-dashboard-pie-total'); center.setAttribute('x','50'); center.setAttribute('y','48'); center.textContent='0';
    animateKnowledgeMetric(total,current=>{center.textContent=formatKnowledgeNumber(current);},3000);
    const caption=document.createElementNS(svgNS,'text'); caption.setAttribute('class','knowledge-dashboard-pie-caption'); caption.setAttribute('x','50'); caption.setAttribute('y','59'); caption.textContent='条知识'; chart.append(center,caption);
    const legend=document.createElement('div'); legend.className='knowledge-category-legend';
    visible.forEach((item,index)=>{
      const row=document.createElement('div'); row.className='knowledge-category-row';
      if(item.count){row.addEventListener('pointerenter',()=>chart.querySelector(`[data-category-index="${index}"]`)?.classList.add('is-hovered'));row.addEventListener('pointerleave',()=>chart.querySelector(`[data-category-index="${index}"]`)?.classList.remove('is-hovered'));}
      const swatch=document.createElement('i'); swatch.style.backgroundColor=`var(--kb-chart-${index%6+1})`;
      const name=document.createElement('span'); name.className='knowledge-category-name'; name.textContent=item.label;
      const value=document.createElement('strong'); value.className='knowledge-category-count'; value.textContent=formatKnowledgeNumber(item.count);
      const percent=document.createElement('span'); percent.className='knowledge-category-share'; percent.textContent=`${total?Math.round(item.count/total*100):0}%`;
      row.append(swatch,name,value,percent); legend.append(row);
    });
    list.replaceChildren(chart,legend,detail);
  }

  function renderStatistics(statistics={}) {
    animateKnowledgeCounts([
      ['knowledgeStatPublished',statistics.published_count],['knowledgeStatContributors',statistics.contributor_count],
      ['knowledgeStatCategories',statistics.category_count],['knowledgeStatSearches',statistics.search_count],
    ]);
    const days=Array.isArray(statistics.daily)?statistics.daily.slice(-7):[];
    const today = days.at(-1);
    [['Published','count'],['Contributors','contributor_count'],['Categories','category_count'],['Searches','search_count']].forEach(([name,key]) => {
      const element=$(`knowledgeStatToday${name}`);
      if (!element) return;
      const value=today?.[key];
      element.textContent=value==null?'—':formatKnowledgeNumber(value);
      element.title=value==null?'暂无数据':`今日${formatKnowledgeNumber(value)}`;
    });
    renderKnowledgeTrend(days);
    renderKnowledgeCategoryChart(Array.isArray(statistics.categories)?statistics.categories:[]);
  }

  function simulatedKnowledgeTrendDays() {
    const counts=[2,5,3,7,4,6,9], today=new Date();
    today.setHours(12,0,0,0);
    return counts.map((count,index)=>{
      const day=new Date(today);
      day.setDate(today.getDate()-(counts.length-index-1));
      const date=[day.getFullYear(),String(day.getMonth()+1).padStart(2,'0'),String(day.getDate()).padStart(2,'0')].join('-');
      return {date,count};
    });
  }

  function buildKnowledgeTrendSvg(days, simulated = false) {
    const values=days.map(day=>Math.max(0,Number(day.count)||0)), max=Math.max(2,...values);
    const points=days.map((day,index)=>[days.length<2?180:37+index*302/(days.length-1),104-(values[index]/max)*72]);
    const ticks=[0,Math.ceil(max/2),max].filter((value,index,list)=>list.indexOf(value)===index);
    const guides=ticks.map(value=>{const y=104-value/max*72;return `<line class="knowledge-trend-guide" x1="26" x2="350" y1="${y}" y2="${y}"/><text x="18" y="${y+3}" text-anchor="end">${value}</text>`;}).join('');
    const labels=days.map((day,index)=>`<text x="${points[index][0]}" y="129" text-anchor="middle">${esc(String(day.date||'').slice(5).replace('-','/'))}</text>`).join('');
    const bars=days.map((day,index)=>`<g class="knowledge-trend-rise" style="--bar-index:${index}"><rect class="knowledge-trend-bar" x="${points[index][0]-11}" y="${points[index][1]}" width="22" height="${values[index]/max*72}" rx="3"><title>${esc(day.date)}：${formatKnowledgeNumber(values[index])}条</title></rect></g>`).join('');
    return `<svg viewBox="0 0 360 140" preserveAspectRatio="none" role="img" aria-label="近七日知识发布数量柱状图${simulated?'，模拟预览':''}"><line class="knowledge-trend-axis" x1="10" x2="10" y1="10" y2="104"/><line class="knowledge-trend-axis" x1="10" x2="350" y1="104" y2="104"/>${guides}${bars}${labels}</svg>`;
  }

  function renderKnowledgeTrend(days) {
    const chart=$('knowledgeTrendChart'), previewButton=$('knowledgeTrendPreview');
    if (!chart) return;
    let simulated=previewButton?.getAttribute?.('aria-pressed')==='true';
    const draw=()=>{
      const visibleDays=simulated?simulatedKnowledgeTrendDays():days;
      if (visibleDays.length) {
        const values=visibleDays.map(day=>Math.max(0,Number(day.count)||0));
        chart.innerHTML=`${buildKnowledgeTrendSvg(visibleDays,simulated)}<div class="knowledge-trend-tooltip" hidden></div>`;
        const svg=chart.querySelector('svg'), tooltip=chart.querySelector('.knowledge-trend-tooltip');
        if (svg && tooltip) {
          svg.addEventListener('pointermove',event=>{
            const bounds=svg.getBoundingClientRect(), chartBounds=chart.getBoundingClientRect();
            const x=(event.clientX-bounds.left)/bounds.width*360;
            const index=visibleDays.length<2?0:Math.max(0,Math.min(visibleDays.length-1,Math.round((x-37)/302*(visibleDays.length-1))));
            tooltip.innerHTML=`<strong>${esc(visibleDays[index].date)}</strong><span>发布知识：${formatKnowledgeNumber(values[index])}条</span>`;
            tooltip.hidden=false;
            tooltip.style.left=`${Math.max(8,Math.min(event.clientX-chartBounds.left+12,chartBounds.width-tooltip.offsetWidth-8))}px`;
            tooltip.style.top=`${Math.max(8,Math.min(event.clientY-chartBounds.top-tooltip.offsetHeight-12,chartBounds.height-tooltip.offsetHeight-8))}px`;
          });
          svg.addEventListener('pointerleave',()=>{tooltip.hidden=true;});
        }
      } else {
        chart.innerHTML='<p class="knowledge-chart-empty">近7日暂无发布记录</p>';
      }
      if (previewButton) {
        previewButton.setAttribute?.('aria-pressed',String(simulated));
        previewButton.textContent=simulated?'退出预览':'模拟预览';
        previewButton.title=simulated?'显示实际发布数据':'显示模拟发布数据';
      }
    };
    if (previewButton) previewButton.onclick=()=>{simulated=!simulated;draw();};
    draw();
  }

  function isOwnKnowledge(item) {
    return typeof managerCurrentUser !== 'undefined' && !!managerCurrentUser?.username && managerCurrentUser.username === item.created_by;
  }

  function knowledgeTextMarkup(content) {
    const text = String(content || '暂无内容');
    const highlight = (code, language='') => {
      if (typeof window.managerSyntaxHighlight !== 'function') return esc(code);
      if (!language) {
        const patterns = [
          ['typescript', /\b(?:interface\s+\w+|type\s+\w+\s*=|(?:const|let)\s+\w+\s*:\s*\w+)/],
          ['javascript', /\b(?:const|let|var|function)\s+\w+|=>/],
          ['java', /\b(?:public|private|protected)\s+(?:static\s+)?(?:class|void|int|String)\b/],
          ['go', /^(?:package\s+\w+|func\s+\w+\s*\()/m],
          ['rust', /\b(?:fn\s+\w+|let\s+mut\s+|impl\s+\w+)/],
          ['bash', /^#!.*\b(?:bash|sh|zsh)\b|^\s*(?:export\s+\w+=|echo\s+|sudo\s+)/m],
          ['xml', /^\s*<(?:!DOCTYPE|[a-zA-Z][\w:-]*[\s>])/],
          ['css', /[.#][\w-]+\s*\{[^}]*[\w-]+\s*:/],
        ];
        language = patterns.find(([,pattern]) => pattern.test(code))?.[0] || window.managerDetectLanguage(code);
      }
      return language === 'plaintext' ? esc(code) : window.managerSyntaxHighlight(code, language);
    };
    const fenced = /```([\w+-]*)[^\S\n]*\n([\s\S]*?)```/g;
    let result = '', offset = 0;
    for (const match of text.matchAll(fenced)) {
      result += esc(text.slice(offset, match.index)) + highlight(match[2], match[1]);
      offset = match.index + match[0].length;
    }
    return offset ? result + esc(text.slice(offset)) : highlight(text);
  }

  function likeMarkup(liked, count, detail = false) {
    return `<span class="knowledge-like-heart" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 20.5 4.3 13a5 5 0 0 1 7.1-7.1l.6.6.6-.6a5 5 0 0 1 7.1 7.1Z"/></svg></span><span>${detail && liked?'已点赞':'点赞'}<span class="knowledge-like-count-window"><span class="knowledge-like-count">${count}</span></span></span>`;
  }

  function animateLike(button, previousCount) {
    if (!button.isConnected || !button.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const heart = button.querySelector('.knowledge-like-heart');
    const count = button.querySelector('.knowledge-like-count');
    const options = {duration:600, easing:'cubic-bezier(.2,.7,.3,1)'};
    const pulse = heart.querySelector('svg').animate([
      {transform:'scale(1)', color:'var(--kb-sub)', fill:'transparent', easing:'ease-in'},
      {transform:'scale(.8)', color:'var(--kb-sub)', fill:'transparent', offset:.18},
      {transform:'scale(1.2)', color:'var(--kb-like-red)', fill:'currentColor', offset:.46},
      {transform:'scale(1)', color:'var(--kb-like-red)', fill:'currentColor'},
    ], {...options, easing:'linear'});
    const colors = ['#ef526d','#f59e0b','#38bdb0','#8b8bf5'];
    for (let i = 0; i < 8; i++) {
      const dot = document.createElement('span');
      dot.className = 'knowledge-like-particle';
      dot.style.backgroundColor = colors[i % colors.length];
      heart.append(dot);
      const angle = i * Math.PI / 4;
      const x = Math.cos(angle) * 16;
      const y = Math.sin(angle) * 16;
      dot.animate([
        {transform:'translate(0,0) scale(.4)', opacity:0},
        {transform:'translate(0,0) scale(1)', opacity:1, offset:.18},
        {transform:`translate(${x}px,${y}px) scale(.4)`, opacity:0},
      ], options).finished.then(() => dot.remove(), () => dot.remove());
    }
    const oldCount = document.createElement('span');
    oldCount.className = 'knowledge-like-count-old';
    oldCount.setAttribute('aria-hidden', 'true');
    oldCount.textContent = String(previousCount);
    count.before(oldCount);
    oldCount.animate([{transform:'translateY(0)'},{transform:'translateY(-100%)'}], options)
      .finished.then(() => oldCount.remove(), () => oldCount.remove());
    count.animate([{transform:'translateY(100%)'},{transform:'translateY(0)'}], options);
    return pulse.finished.catch(() => {});
  }

  function itemMarkup(item) {
    const date = String(item.created_at || '').slice(0, 10);
    const fullName = String(item.created_by_full_name || '').trim();
    const author = fullName ? `${item.created_by}（${fullName}）` : item.created_by;
    return `<article class="knowledge-item" data-category="${esc(item.category||'other')}" data-knowledge-item="${esc(item.id)}" data-knowledge-owned="${isOwnKnowledge(item)}"><button type="button" class="knowledge-item-open"><span class="knowledge-item-heading"><span class="knowledge-item-category">${esc(item.category_label||'其他')}</span><span class="knowledge-item-meta">${date?`<time datetime="${esc(date)}">${esc(date)}</time>`:''}</span></span><strong>${esc(item.title)}</strong><p>${esc(item.preview || (item.status==='saved'?'仅保存附件，未建立向量索引':item.file_id?'原文件已保存，等待文本解析':'暂无摘要'))}</p></button><div class="knowledge-item-metrics"><span class="knowledge-item-format">${item.file_id?'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m8 13 6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l9-9"/></svg>含附件':'文本知识'}</span><span class="knowledge-item-status" data-status="${esc(item.status||'')}">${esc(status(item)||'')}</span><span data-knowledge-heat>热度${Number(item.heat)||0}</span></div><footer><span class="knowledge-item-author" title="${esc(author)}"><span aria-hidden="true">${esc(Array.from(item.created_by||'?')[0].toUpperCase())}</span>${esc(author)}</span><button type="button" class="knowledge-item-like" data-knowledge-like="${esc(item.id)}" ${isOwnKnowledge(item)?'disabled title="不能给自己发布的知识点赞"':''} aria-pressed="${!!item.liked}" data-like-count="${Number(item.like_count)||0}">${likeMarkup(item.liked, Number(item.like_count)||0)}</button><button type="button" class="knowledge-item-go" aria-label="查看${esc(item.title)}">查看 <span aria-hidden="true">→</span></button></footer></article>`;
  }

  function closeKnowledgeCardMenu() {
    knowledgeCardMenu?.remove();
    knowledgeCardMenu = null;
  }

  function showKnowledgeCardMenu(card, x, y) {
    closeKnowledgeCardMenu();
    const id = card.dataset.knowledgeItem;
    const like = card.querySelector('[data-knowledge-like]');
    const menu = knowledgeCardMenu = document.createElement('div');
    menu.className = 'knowledge-card-menu';
    menu.setAttribute('role', 'menu');
    menu.setAttribute('aria-label', '知识操作');
    if (menu.showPopover) menu.setAttribute('popover', 'manual');
    const entries = [
      [like.getAttribute('aria-pressed') === 'true' ? '取消点赞' : '点赞', like.disabled, () => toggleLike(id, like)],
      ['查看', false, () => openItem(id)],
      ['删除', card.dataset.knowledgeOwned !== 'true' || pendingDeletes.has(id), () => deleteKnowledgeItem(id, card)],
    ];
    const trigger = card.querySelector('.knowledge-item-open');
    entries.forEach(([label, disabled, action], index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.disabled = disabled;
      button.setAttribute('role', 'menuitem');
      if (index === 2) button.className = 'is-danger';
      button.onclick = () => {
        if (button.disabled) return;
        closeKnowledgeCardMenu();
        trigger.focus({preventScroll:true});
        if (card.isConnected) void action();
      };
      menu.append(button);
    });
    $('shell').append(menu);
    menu.showPopover?.();
    const bounds = menu.getBoundingClientRect();
    menu.style.left = `${Math.max(4, Math.min(x, window.innerWidth - bounds.width - 4))}px`;
    menu.style.top = `${Math.max(4, Math.min(y, window.innerHeight - bounds.height - 4))}px`;
    const items = [...menu.querySelectorAll('button:not(:disabled)')];
    menu.onkeydown = event => {
      if (event.key === 'Escape' || event.key === 'Tab') {
        if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); }
        closeKnowledgeCardMenu();
        trigger.focus({preventScroll:true});
      } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
        event.preventDefault();
        const index = items.indexOf(document.activeElement);
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
          : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
        items[next].focus({preventScroll:true});
      }
    };
    items[0]?.focus({preventScroll:true});
  }

  async function toggleLike(id, button) {
    if (button.disabled || pendingLikes.has(id)) return;
    const wasLiked = button.getAttribute('aria-pressed') === 'true';
    const previousCount = Number(button.dataset.likeCount);
    pendingLikes.add(id);
    button.disabled = true;
    try {
      const response = await request(`/${encodeURIComponent(id)}/like`);
      document.querySelectorAll('[data-knowledge-like], [data-knowledge-detail-like]').forEach(control => {
        const {knowledgeLike, knowledgeDetailLike} = control.dataset;
        if ((knowledgeLike ?? knowledgeDetailLike) !== id) return;
        const delta = Number(response.liked) - Number(control.getAttribute('aria-pressed') === 'true');
        const count = Math.max(0, Number(control.dataset.likeCount) + delta);
        control.dataset.likeCount = String(count);
        control.setAttribute('aria-pressed', String(response.liked));
        control.innerHTML = likeMarkup(response.liked, count, knowledgeDetailLike !== undefined);
        const heat = control.closest('.knowledge-item')?.querySelector('[data-knowledge-heat]');
        if (heat) heat.textContent = `热度${Math.max(0, Number(heat.textContent.replace('热度', '')) + delta * 5)}`;
      });
      button.disabled = false;
      if (response.liked && !wasLiked) await animateLike(button, previousCount);
      await loadHome();
    } catch (error) {
      if ($('knowledgeDialog').hidden && $('knowledgeResults').hidden) await uiAlert(error.message);
      else showError(error.message);
    }
    finally { pendingLikes.delete(id); button.disabled = false; }
  }

  function alignDialogDivider(dialog) {
    if (!dialog || dialog.hidden || dialog.dataset.mode !== 'drawer') return;
    const pageHeader = document.querySelector('#view-knowledge-base .page-workspace-header');
    const dialogHeader = dialog.querySelector('.knowledge-dialog-panel header');
    if (!pageHeader || !dialogHeader) return;
    const height = pageHeader.getBoundingClientRect().bottom - dialogHeader.getBoundingClientRect().top;
    dialog.style.setProperty('--kb-dialog-header-height', `${Math.max(0, height)}px`);
  }

  function sizeScopeCards() {
    const dialog = $('knowledgeDialog');
    if (!['mine','liked','contributor'].includes(dialog.dataset.scope)) return;
    const card = document.querySelector('#knowledgeHotList .knowledge-item');
    const width = card?.getBoundingClientRect().width;
    if (width > 0) dialog.style.setProperty('--kb-scope-card-width', `${width}px`);
  }

  function positionPreview() {
    const preview = $('knowledgePreview');
    const scopeList = $('knowledgeScopeList');
    const beside = !$('knowledgeDialog').hidden && !!scopeList;
    // The list drawer slides horizontally, so its width stays stable during entry.
    const right = beside ? $('knowledgeDialog').querySelector('.knowledge-dialog-panel').getBoundingClientRect().width : 0;
    const leftColumn = document.querySelector('.knowledge-left').getBoundingClientRect();
    const rightColumn = document.querySelector('.knowledge-right').getBoundingClientRect();
    const boundary = rightColumn.left > leftColumn.right ? (leftColumn.right + rightColumn.left) / 2 : 0;
    const width = Math.max(0, Math.min(window.innerWidth - boundary, window.innerWidth - right));
    preview.style.setProperty('--kb-preview-right', `${right}px`);
    preview.style.setProperty('--kb-preview-width', `${width}px`);
  }

  function closePreview() {
    ++knowledgePreviewRequest;
    const preview = $('knowledgePreview');
    if (preview.hidden || preview.dataset.closing === 'true') return;
    const finish = () => { preview.hidden = true; delete preview.dataset.closing; };
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { finish(); return; }
    preview.dataset.closing = 'true';
    knowledgePreviewCloseTimer = window.setTimeout(() => { finish(); knowledgePreviewCloseTimer = 0; }, 500);
  }

  function renderItems(target, items, empty, animateReflow = false) {
    const positions = new Map();
    if (animateReflow && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      target.querySelectorAll('[data-knowledge-item]').forEach(card => positions.set(card.dataset.knowledgeItem, card.getBoundingClientRect()));
    }
    target.innerHTML = items.length ? items.map(itemMarkup).join('') : `<p class="knowledge-muted">${esc(empty)}</p>`;
    if (!positions.size) return;
    target.querySelectorAll('[data-knowledge-item]').forEach(card => {
      const before = positions.get(card.dataset.knowledgeItem);
      if (!before || !card.animate) return;
      const after = card.getBoundingClientRect();
      const x = before.left - after.left, y = before.top - after.top;
      if (!x && !y) return;
      // Keep the layout movement independent of the card's hover transform.
      try {
        const animation = card.animate([
          {translate: `${x}px ${y}px`},
          {translate: '0px 0px'},
        ], {duration: 750, easing: 'cubic-bezier(.4,0,.25,1)'});
        void animation.finished.catch(() => {});
      } catch (_) { /* Animation failure must not interrupt a refreshed knowledge list. */ }
    });
  }

  function leaderAvatar(entry) {
    const current = typeof managerCurrentUser !== 'undefined' ? managerCurrentUser : null;
    const user = entry && current?.username === entry.username ? current : entry;
    const source = user && typeof managerUserAvatarSource === 'function' ? managerUserAvatarSource(user) : '';
    const initial = Array.from(String(user?.full_name || user?.username || ''))[0] || '';
    const placeholder = '<svg viewBox="0 0 32 32" aria-hidden="true"><circle cx="12" cy="11" r="5"/><circle cx="22" cy="13" r="4"/><path d="M2 29v-3a10 10 0 0 1 19-4M18 29v-2a8 8 0 0 1 12 0v2"/></svg>';
    return `<span class="knowledge-leader-avatar${entry?'':' is-empty'}" aria-hidden="true">${source ? `<img src="${esc(source)}" alt="" loading="lazy">` : initial ? `<span>${esc(initial.toUpperCase())}</span>` : placeholder}</span>`;
  }

  function renderLeaders(leaders) {
    $('knowledgePodium').innerHTML = [2, 1, 3].map(place => {
      const entry = leaders[place - 1];
      const displayName = entry?.full_name || entry?.username || '虚位以待';
      const points = Number(entry?.points || 0).toFixed(0);
      const knowledgeCount = Number(entry?.knowledge_count || 0).toFixed(0);
      const retrievedCount = Number(entry?.retrieved_count || 0).toFixed(0);
      const likeCount = Number(entry?.like_count || 0).toFixed(0);
      const ariaLabel = entry
        ? `第${place}名${displayName}@${entry.username}，得分${points}分，知识数${knowledgeCount}，被检索数${retrievedCount}，点赞数${likeCount}`
        : `第${place}名，暂无贡献者`;
      const imageBase = `/myai/manager/assets/manager/knowledge-base/assets/ranking/ranking-${place}`;
      const tooltipId = `knowledgeMedalTooltip${place}`;
      return `<div class="knowledge-podium-place knowledge-podium-place-${place}${entry?'':' is-empty'}" ${entry?`role="button" tabindex="0" data-knowledge-contributor="${esc(entry.username)}" data-knowledge-contributor-name="${esc(displayName)}"`:'role="group"'} aria-label="${esc(ariaLabel)}" aria-describedby="${tooltipId}"><div class="knowledge-medal-shell"><img class="knowledge-medal-background" src="${imageBase}-bg.png" alt="" aria-hidden="true"><img class="knowledge-medal-ornament" src="${imageBase}-top.png" alt="" aria-hidden="true"><div class="knowledge-medal-content">${leaderAvatar(entry)}<b class="knowledge-medal-name" title="${esc(displayName)}">${esc(displayName)}</b><small class="knowledge-medal-account">${entry?`@${esc(entry.username)}`:'暂无贡献者'}</small><div class="knowledge-medal-score">${entry?`<strong>${points}</strong><span>分</span>`:'<strong>—</strong><span>待上榜</span>'}</div><div id="${tooltipId}" class="knowledge-medal-tooltip" role="tooltip"><span><small>得分</small><strong>${entry?`${points}分`:'—'}</strong></span><span><small>知识数</small><strong>${entry?knowledgeCount:'—'}</strong></span><span><small>被检索数</small><strong>${entry?retrievedCount:'—'}</strong></span><span><small>点赞数</small><strong>${entry?likeCount:'—'}</strong></span></div></div></div><div class="knowledge-podium-step"></div></div>`;
    }).join('');
    $('knowledgeLeaderboard').innerHTML = leaders.slice(3).map((entry, index) => {
      const displayName = entry.full_name ? `${entry.full_name}@${entry.username}` : entry.username;
      const points = Number(entry.points || 0).toFixed(0);
      const knowledgeCount = Number(entry.knowledge_count || 0).toFixed(0);
      const retrievedCount = Number(entry.retrieved_count || 0).toFixed(0);
      const likeCount = Number(entry.like_count || 0).toFixed(0);
      return `<div class="knowledge-leaderboard-row" role="button" tabindex="0" data-knowledge-contributor="${esc(entry.username)}" data-knowledge-contributor-name="${esc(displayName)}" aria-label="查看${esc(displayName)}贡献的知识"><span class="knowledge-row-rank">${index+4}</span>${leaderAvatar(entry)}<b title="${esc(displayName)}">${esc(displayName)}</b><span class="knowledge-row-metrics"><span class="knowledge-row-metric"><small>知识数</small><strong>${knowledgeCount}</strong></span><span class="knowledge-row-metric"><small>被检索数</small><strong>${retrievedCount}</strong></span><span class="knowledge-row-metric"><small>点赞数</small><strong>${likeCount}</strong></span><span class="knowledge-row-score"><small>得分</small><strong>${points}<i>分</i></strong></span></span></div>`;
    }).join('');
  }

  async function loadHome(force = true) {
    const cache = window.ManagerReadCache;
    cache?.clearError?.('view-knowledge-base');
    const render = data => {
      categories = data.categories || [];
      renderStatistics(data.statistics || {});
      const selected = categories.some(item => item.key === $('knowledgeSearchCategory').value)
        ? $('knowledgeSearchCategory').value : 'all';
      $('knowledgeSearchCategory').value = selected;
      renderSearchCategories(selected);
      if (data.hot?.length) {
        renderItems($('knowledgeHotList'), data.hot, '');
      } else {
        $('knowledgeHotList').innerHTML = '<div class="knowledge-empty"><span class="knowledge-empty-mark" aria-hidden="true">知</span><strong>知识库还在等待第一条分享</strong><p>上传方案、代码或经验，让团队可以检索和复用。</p><button type="button" id="knowledgeEmptyUpload">上传第一条知识</button></div>';
        $('knowledgeEmptyUpload').onclick = openUpload;
      }
      renderLeaders(data.leaders || []);
      renderHistory(data.history || []);
      $('knowledgeQuestions').innerHTML = (data.questions || []).length
        ? data.questions.map(query => `<button type="button" title="${esc(query)}" data-knowledge-question="${esc(query)}">${popularIcon}<span>${esc(query)}</span></button>`).join('')
        : '<span class="knowledge-muted">暂无常用搜索</span>';
      loaded = true;
    };
    if (cache?.load) return cache.load('knowledge-home', 15000, () => request('/home'), render, force);
    render(await request('/home'));
  }

  function showDialog(title, html, mode='modal') {
    ++knowledgeScopeRequest;
    closePreview();
    window.clearTimeout(knowledgeDialogCloseTimer);
    knowledgeDialogCloseTimer = 0;
    delete $('knowledgeDialog').dataset.closing;
    $('knowledgeDialogTitle').textContent = title;
    $('knowledgeDialogBody').innerHTML = html;
    delete $('knowledgeDialog').dataset.preview;
    delete $('knowledgeDialog').dataset.scope;
    $('knowledgeDialog').dataset.mode = mode;
    $('knowledgeDialog').hidden = false;
    alignDialogDivider($('knowledgeDialog'));
    $('knowledgeDialogBody').querySelector('input,textarea,button')?.focus();
  }
  function closeDialog() {
    ++knowledgeScopeRequest;
    closePreview();
    const dialog = $('knowledgeDialog');
    if (dialog.hidden || dialog.dataset.closing === 'true') return;
    const finish = () => { dialog.hidden = true; delete dialog.dataset.mode; delete dialog.dataset.closing; $('knowledgeDialogBody').replaceChildren(); };
    if (dialog.dataset.mode !== 'drawer' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { finish(); return; }
    dialog.dataset.closing = 'true';
    knowledgeDialogCloseTimer = window.setTimeout(() => { finish(); knowledgeDialogCloseTimer = 0; }, 500);
  }
  function showError(message) {
    const target = $('knowledgeDialog').hidden ? $('knowledgeResultsList') : $('knowledgeDialogBody');
    const notice = document.createElement('p'); notice.className = 'knowledge-status'; notice.textContent = String(message);
    target.prepend(notice);
  }

  function duplicateWarningMessage(duplicates) {
    const describeTitles = titles => {
      const shown = titles.slice(0, 3).map(title => `《${title}》`).join('、');
      return `${shown}${titles.length > 3 ? ` 等${titles.length}条` : ''}`;
    };
    const messages = [];
    if (duplicates.content?.length) messages.push(`正文与已有知识完全一致：${describeTitles(duplicates.content)}`);
    for (const file of duplicates.files || []) {
      messages.push(`附件“${file.filename}”与已有知识中的附件完全一致：${describeTitles(file.titles || [])}`);
    }
    return `检测到重复内容，继续发布会产生重复知识：\n\n${messages.join('\n')}\n\n仍要继续发布吗？`;
  }

  async function openScope(scope, contributor='', displayName=contributor) {
    currentScope = scope;
    const title = scope === 'contributor' ? `${displayName}贡献的知识` : scope === 'mine' ? '我的知识' : '我的点赞';
    showDialog(title, '<div id="knowledgeScopeList" class="knowledge-result-list"><p class="knowledge-muted">正在读取知识…</p></div>', 'drawer');
    $('knowledgeDialog').dataset.scope = scope;
    sizeScopeCards();
    const sequence = ++knowledgeScopeRequest;
    try {
      const data = await request('/list', {scope, ...(scope === 'contributor' ? {author:contributor} : {})});
      if (sequence !== knowledgeScopeRequest) return;
      renderItems($('knowledgeScopeList'), data.items || [], scope === 'contributor' ? '该用户还没有贡献知识' : '这里还没有知识条目');
    } catch (error) { if (sequence === knowledgeScopeRequest) renderItems($('knowledgeScopeList'), [], error.message); }
  }

  let allKnowledgePage = 0;
  const ALL_PAGE_SIZE = 15;
  async function openAllKnowledge() {
    currentScope = 'all';
    allKnowledgePage = 0;
    showDialog('所有知识', '<div id="knowledgeScopeList" class="knowledge-result-list"></div><div class="knowledge-pager" id="knowledgePager"></div>', 'drawer');
    $('knowledgeDialog').dataset.scope = 'all';
    sizeScopeCards();
    await loadAllKnowledge();
  }
  async function loadAllKnowledge() {
    const sequence = ++knowledgeScopeRequest;
    try {
      const data = await request('/list', {scope:'all', offset: allKnowledgePage * ALL_PAGE_SIZE, limit: ALL_PAGE_SIZE});
      if (sequence !== knowledgeScopeRequest) return;
      const total = Number(data.total) || (data.items || []).length;
      const lastPage = Math.max(0, Math.ceil(total / ALL_PAGE_SIZE) - 1);
      if (allKnowledgePage > lastPage) {
        allKnowledgePage = lastPage;
        return loadAllKnowledge();
      }
      renderItems($('knowledgeScopeList'), data.items || [], '知识库还没有任何内容');
      renderAllKnowledgePager(total);
    } catch (error) { if (sequence === knowledgeScopeRequest) renderItems($('knowledgeScopeList'), [], error.message); }
  }
  function renderAllKnowledgePager(total) {
    const pager = $('knowledgePager');
    if (!pager) return;
    const pages = Math.max(1, Math.ceil(total / ALL_PAGE_SIZE));
    const current = allKnowledgePage + 1;
    pager.innerHTML = `<button type="button" id="knowledgePrevPage" class="knowledge-pager-btn" ${allKnowledgePage <= 0 ? 'disabled' : ''}>上一页</button><span class="knowledge-pager-status">第 ${current} / ${pages} 页 · 共 ${total} 条</span><button type="button" id="knowledgeNextPage" class="knowledge-pager-btn" ${allKnowledgePage >= pages - 1 ? 'disabled' : ''}>下一页</button>`;
    if ($('knowledgePrevPage')) $('knowledgePrevPage').onclick = () => { if (allKnowledgePage > 0) { allKnowledgePage--; void loadAllKnowledge(); } };
    if ($('knowledgeNextPage')) $('knowledgeNextPage').onclick = () => { if (allKnowledgePage < pages - 1) { allKnowledgePage++; void loadAllKnowledge(); } };
  }

  async function openItem(id) {
    const sequence = ++knowledgePreviewRequest;
    try {
      const data = await request(`/${encodeURIComponent(id)}/detail`);
      if (sequence !== knowledgePreviewRequest) return;
      const item = data.item;
      const fullName = String(item.created_by_full_name || '').trim();
      const author = fullName ? `${item.created_by}（${fullName}）` : item.created_by;
      const fileActions = (item.attachments || []).map(file => {
        if (file.missing) return `<div class="knowledge-attachment"><span class="knowledge-attachment-name">${esc(file.name)}（文件内容已丢失）</span></div>`;
        const fileUrl = `${path}/${encodeURIComponent(id)}/file?file_id=${encodeURIComponent(file.file_id)}`;
        const extension = String(file.name || '').split('.').pop().slice(0, 8).toUpperCase();
        const type = extension === 'PDF' ? 'pdf' : /^(DOCX?|TXT|MD)$/.test(extension) ? 'document' : /^(XLSX?|CSV)$/.test(extension) ? 'sheet' : /^(PPTX?)$/.test(extension) ? 'slides' : /^(PNG|JPE?G|GIF|WEBP|SVG)$/.test(extension) ? 'image' : /^(PY|JS|TS|JSON|SQL|HTML|CSS|SH)$/.test(extension) ? 'code' : 'file';
        return `<div class="knowledge-attachment" data-file-type="${type}"><a class="knowledge-attachment-open" href="${fileUrl}&inline=true" target="_blank" rel="noopener" aria-label="打开${esc(file.name)}"><span class="knowledge-attachment-icon" aria-hidden="true"><svg viewBox="0 0 48 56" fill="none"><path d="M10 2h19l13 13v35a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4Z" fill="currentColor"/><path d="M29 2v13h13M14 25h20" stroke="white" stroke-opacity=".8" stroke-width="2.5" stroke-linecap="round"/></svg><b>${esc(extension || 'FILE')}</b></span><span class="knowledge-attachment-info"><span class="knowledge-attachment-name">${esc(file.name)}</span><small>点击打开文件 ↗</small></span></a><a class="knowledge-attachment-download" href="${fileUrl}" download>下载</a></div>`;
      }).join('');
      $('knowledgePreviewTitle').textContent = item.title;
      const ownActions = currentScope === 'mine' && !$('knowledgeDialog').hidden && $('knowledgeScopeList') && isOwnKnowledge(item) ? '<button type="button" id="knowledgeEdit">编辑</button><button type="button" id="knowledgeDelete">删除</button>' : '';
      $('knowledgePreviewBody').innerHTML = `<p class="knowledge-status">${esc(item.category_label||'其他')} · ${esc(author)} · ${esc(status(item))} · 热度${Number(item.heat)||0} · 查看${Number(item.view_count)||0}${item.error?' · '+esc(item.error):''}</p><div class="knowledge-detail-actions"><button type="button" id="knowledgeLikeDetail" data-knowledge-detail-like="${esc(id)}" aria-pressed="${!!item.liked}" data-like-count="${Number(item.like_count)||0}" ${isOwnKnowledge(item)?'disabled title="不能给自己发布的知识点赞"':''}>${likeMarkup(item.liked, Number(item.like_count)||0, true)}</button>${ownActions}</div><div class="knowledge-attachments">${fileActions}</div><div class="knowledge-detail-text">${knowledgeTextMarkup(item.content || (item.status==='saved'?'压缩包已保存，内部文件不会进入向量库。':item.file_id?'原文件已保存，解析完成后这里会显示提取的文本。':'暂无内容'))}</div>`;
      $('knowledgePreviewBody').scrollTop = 0;
      window.clearTimeout(knowledgePreviewCloseTimer);
      knowledgePreviewCloseTimer = 0;
      delete $('knowledgePreview').dataset.closing;
      positionPreview();
      $('knowledgePreview').dataset.previewItem = String(id);
      $('knowledgePreview').hidden = false;
      alignDialogDivider($('knowledgePreview'));
      $('knowledgeLikeDetail').onclick = event => void toggleLike(id, event.currentTarget);
      if ($('knowledgeEdit')) $('knowledgeEdit').onclick = () => editItem(item);
      if ($('knowledgeDelete')) $('knowledgeDelete').onclick = event => {
        const card = [...$('knowledgeScopeList').querySelectorAll('[data-knowledge-item]')]
          .find(entry => entry.dataset.knowledgeItem === String(id));
        return deleteKnowledgeItem(String(id), card, event.currentTarget);
      };
    } catch (error) {
      if (sequence !== knowledgePreviewRequest) return;
      const notice = document.createElement('p'); notice.className = 'knowledge-status'; notice.textContent = error.message;
      if (!$('knowledgePreview').hidden) $('knowledgePreviewBody').prepend(notice);
      else showError(error.message);
    }
  }

  async function deleteKnowledgeItem(id, card, button) {
    if (pendingDeletes.has(id)) return;
    pendingDeletes.add(id);
    try {
      if (!(await uiConfirm('删除后知识及专属附件会从知识库移除；已设为常用下载的附件会保留在文件管理中。确认继续吗？'))) return;
      if (button) button.disabled = true;
      await request(`/${encodeURIComponent(id)}/delete`);
      if ($('knowledgePreview').dataset.previewItem === id) closePreview();
      await animateManagerCardDelete(card, {collapse:false});
      const copies = [...document.querySelectorAll('[data-knowledge-item]')]
        .filter(entry => entry.dataset.knowledgeItem === id);
      const scopeList = $('knowledgeScopeList');
      const searchList = $('knowledgeResultsList');
      const inScope = copies.some(entry => entry.parentElement === scopeList);
      if (copies.some(entry => entry.parentElement === searchList) && knowledgeSearchPage) {
        knowledgeSearchPage.offset = Math.max(0, knowledgeSearchPage.offset - 1);
      }
      const mineCard = currentScope === 'mine' ? copies.find(entry => entry.parentElement === scopeList) : null;
      copies.forEach(entry => {
        // Keep the grid slot for measuring reflow without showing the deleted card again.
        if (entry === mineCard) entry.style.visibility = 'hidden';
        else entry.remove();
      });
      if (!searchList.children.length) renderItems(searchList, [], '没有找到相关知识');
      if (inScope && currentScope === 'all') await loadAllKnowledge();
      else if (mineCard) {
        const sequence = ++knowledgeScopeRequest;
        try {
          const data = await request('/list', {scope:'mine'});
          if (sequence === knowledgeScopeRequest) renderItems(scopeList, data.items || [], '这里还没有知识条目', true);
        } finally {
          mineCard.remove();
          if (sequence === knowledgeScopeRequest && !scopeList.children.length) {
            renderItems(scopeList, [], '这里还没有知识条目');
          }
        }
      } else if (inScope && !scopeList.children.length) {
        renderItems(scopeList, [], currentScope === 'contributor' ? '该用户还没有贡献知识' : '这里还没有知识条目');
      }
      await loadHome();
    } catch (error) {
      if ($('knowledgeDialog').hidden && $('knowledgeResults').hidden) await uiAlert(error.message);
      else showError(error.message);
    } finally {
      pendingDeletes.delete(id);
      if (button) button.disabled = false;
    }
  }

  function editItem(item) {
    const choices = `<option value="">请选择分类</option>` + categories.map(category => `<option value="${esc(category.key)}" ${category.key === item.category ? 'selected' : ''}>${esc(category.label)}</option>`).join('');
    $('knowledgePreviewBody').innerHTML = `<form id="knowledgeEditForm"><label for="knowledgeEditTitle">知识标题</label><input id="knowledgeEditTitle" maxlength="180" required value="${esc(item.title)}"><label for="knowledgeEditCategory">知识分类</label><select id="knowledgeEditCategory" required>${choices}</select><label for="knowledgeEditContent">知识正文</label><textarea id="knowledgeEditContent" maxlength="50000" ${item.file_id?'':'required'}></textarea><p class="knowledge-status">已有附件将保留。正文可能包含已提取的附件文字；正文为空时会重新解析附件。</p><p id="knowledgeEditStatus" class="knowledge-status" role="alert"></p><div class="knowledge-detail-actions"><button type="submit">保存</button><button type="button" id="knowledgeEditCancel">取消</button></div></form>`;
    $('knowledgeEditContent').value = item.content || '';
    $('knowledgeEditCancel').onclick = () => void openItem(item.id);
    $('knowledgeEditForm').onsubmit = async event => {
      event.preventDefault();
      const button = event.currentTarget.querySelector('[type="submit"]'); button.disabled = true;
      try {
        await request(`/${encodeURIComponent(item.id)}/edit`, {title:$('knowledgeEditTitle').value, category:$('knowledgeEditCategory').value, content:$('knowledgeEditContent').value});
        await openScope('mine'); await loadHome(); await openItem(item.id);
      } catch (error) { $('knowledgeEditStatus').textContent = error.message; button.disabled = false; }
    };
  }

  async function openUpload() {
    if (!categories.length) {
      try { await loadHome(); } catch (error) { showError(error.message); return; }
    }
    const options = categories.map(item => `<label class="knowledge-category-chip"><input type="radio" name="category" value="${esc(item.key)}" required><span>${esc(item.label)}</span></label>`).join('');
    showDialog('上传知识', `<form id="knowledgeUploadForm" novalidate><label for="knowledgeUploadTitle">知识标题</label><input id="knowledgeUploadTitle" name="title" maxlength="180" required placeholder="用一句话概括这条知识"><p id="knowledgeTitleError" class="knowledge-validation" role="alert" hidden></p><div class="knowledge-upload-label">知识分类</div><div class="knowledge-category-list">${options}</div><p id="knowledgeCategoryError" class="knowledge-validation" role="alert" hidden></p><label for="knowledgeUploadContent">知识内容</label><textarea id="knowledgeUploadContent" name="content" maxlength="50000" placeholder="输入文本、代码或经验记录，可同时添加附件"></textarea><label class="knowledge-upload-file-label" for="knowledgeUploadFile">上传文档、图片或压缩包（最多10个，单文件不超过50 MiB，总计不超过100 MiB；压缩包内文件不会进入向量库），请不要上传真实的excel业务数据、需保密的私密数据、敏感数据等！</label><input id="knowledgeUploadFile" name="files" type="file" multiple><label class="knowledge-ocr-option"><input id="knowledgeOcrImages" type="checkbox" role="switch"><span class="textured-switch" aria-hidden="true"></span> <span>识别文档图片</span></label><p id="knowledgeUploadStatus" class="knowledge-status">开启后识别附件中的图片文字和扫描页，可能需要更长时间。</p><div class="knowledge-form-actions"><button type="submit" class="knowledge-upload-submit"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5"/><path d="M5 14v5h14v-5"/></svg>发布知识</button></div></form>`, 'drawer');
    const form = $('knowledgeUploadForm');
    const titleInput = $('knowledgeUploadTitle');
    const clearTitleError = () => { $('knowledgeTitleError').hidden = true; titleInput.removeAttribute('aria-invalid'); };
    const clearCategoryError = () => { $('knowledgeCategoryError').hidden = true; form.querySelectorAll('input[name="category"]').forEach(input => input.removeAttribute('aria-invalid')); };
    titleInput.addEventListener('input', clearTitleError);
    form.querySelectorAll('input[name="category"]').forEach(input => input.addEventListener('change', clearCategoryError));
    form.onsubmit = async event => {
      event.preventDefault();
      const category = form.querySelector('input[name="category"]:checked')?.value;
      const titleMissing = !titleInput.value.trim();
      const categoryMissing = !category;
      $('knowledgeTitleError').textContent = titleMissing ? '请填写知识标题，让大家一眼了解内容。' : '';
      $('knowledgeTitleError').hidden = !titleMissing;
      $('knowledgeCategoryError').textContent = categoryMissing ? '请选择一个分类，方便团队查找和整理。' : '';
      $('knowledgeCategoryError').hidden = !categoryMissing;
      titleInput.setAttribute('aria-invalid', String(titleMissing));
      form.querySelectorAll('input[name="category"]').forEach(input => input.setAttribute('aria-invalid', String(categoryMissing)));
      if (titleMissing || categoryMissing) { (titleMissing ? titleInput : form.querySelector('input[name="category"]')).focus(); return; }
      const button = form.querySelector('[type="submit"]'); button.disabled = true;
      $('knowledgeUploadStatus').textContent = '正在保存…';
      try {
        const selected = [...$('knowledgeUploadFile').files];
        if (!selected.length && !$('knowledgeUploadContent').value.trim()) throw new Error('请输入知识内容或添加附件');
        if (selected.length > 10 || selected.reduce((size, file) => size + file.size, 0) > 100 * 1024 * 1024) throw new Error('最多10个附件，总大小不能超过100 MiB');
        if (selected.some(file => file.size > 50 * 1024 * 1024)) throw new Error('单文件大小不能超过50 MiB');
        const publish = async allowDuplicates => {
          if (selected.length) {
            const payload = new FormData(); payload.append('title', $('knowledgeUploadTitle').value); payload.append('category', category); payload.append('content', $('knowledgeUploadContent').value); payload.append('ocr_images', $('knowledgeOcrImages').checked ? 'true' : 'false');
            selected.forEach(file => payload.append('files', file));
            if (allowDuplicates) payload.append('allow_duplicates', 'true');
            return api(path+'/file', {method:'POST', body:payload,
              uploadProgress: {anchor: form.querySelector('#knowledgeUploadStatus'), label: selected.length === 1 ? selected[0].name : `${selected.length} 个知识附件`}});
          }
          return request('/text', {title:$('knowledgeUploadTitle').value, category, content:$('knowledgeUploadContent').value, allow_duplicates:allowDuplicates});
        };
        let result = await publish(false);
        if (result.duplicate_warning) {
          if (!await uiConfirm(duplicateWarningMessage(result.duplicates || {}))) {
            $('knowledgeUploadStatus').textContent = '已取消发布。';
            return;
          }
          $('knowledgeUploadStatus').textContent = '正在保存…';
          result = await publish(true);
        }
        $('knowledgeUploadStatus').textContent = '知识上传成功，后台正在建立检索内容。';
        form.reset();
        await loadHome();
      } catch (error) { $('knowledgeUploadStatus').textContent = error.message; }
      finally { button.disabled = false; }
    };
  }

  function updateSearchMoreButton() {
    const button = $('knowledgeMoreResults'), page = knowledgeSearchPage;
    button.hidden = !page?.more;
    button.disabled = Boolean(page?.loading);
    button.textContent = page?.loading ? '正在加载…' : page?.failed ? '加载失败，点击重试' : '加载更多';
  }

  async function loadMoreKnowledge() {
    const page = knowledgeSearchPage;
    if (!page?.more || page.loading) return;
    page.loading = true;
    page.failed = false;
    updateSearchMoreButton();
    try {
      const data = await request('/search', {q:page.q, category:page.category, offset:page.offset});
      if (page !== knowledgeSearchPage) return;
      const items = data.items || [];
      const added = items.filter(item => {
        if (page.seen.has(item.id)) return false;
        page.seen.add(item.id);
        return true;
      });
      $('knowledgeResultsList').insertAdjacentHTML('beforeend', added.map(itemMarkup).join(''));
      page.offset += items.length;
      page.more = Boolean(data.has_more && items.length && page.offset <= 1000);
    } catch {
      page.failed = true;
    } finally {
      page.loading = false;
      if (page === knowledgeSearchPage) updateSearchMoreButton();
    }
  }

  async function search() {
    const q = $('knowledgeSearchInput').value.trim();
    if (!q) return;
    if (knowledgeResultsExit) closeResults();
    const sequence = ++knowledgeSearchRequest;
    const category = $('knowledgeSearchCategory').value;
    knowledgeSearchPage = null;
    updateSearchMoreButton();
    setSearchLoading(true);
    try {
      const response = await request('/search', {q, category, offset:0})
        .then(data => ({data}), error => ({error}));
      if (sequence !== knowledgeSearchRequest) return;
      const suggestions = $('knowledgeSuggestions');
      const suggestionsBottom = suggestions.hidden ? 0 : suggestions.getBoundingClientRect().bottom;
      setSuggestions(false);
      const results = $('knowledgeResults');
      results.style.setProperty('--kb-results-entry-offset', '0px');
      results.hidden = false;
      document.querySelector('.knowledge-search-card').classList.add('has-results');
      document.querySelector('.knowledge-left').classList.add('has-results');
      positionResults();
      results.style.setProperty('--kb-results-entry-offset', `${Math.max(0, suggestionsBottom - results.getBoundingClientRect().top)}px`);
      $('knowledgeResultsList').innerHTML = '<p class="knowledge-muted">正在检索…</p>';
      const {data, error} = response;
      if (error) throw error;
      const items = data.items || [], list = $('knowledgeResultsList');
      renderItems(list, items, '没有找到相关知识');
      window.ManagerActionFeedback?.results(list);
      list.scrollTop = 0;
      knowledgeSearchPage = {q, category, offset:items.length, more:Boolean(data.has_more && items.length),
        seen:new Set(items.map(item => item.id)), loading:false, failed:false};
      updateSearchMoreButton();
      setSearchLoading(false);
      await Promise.allSettled(suggestions.getAnimations().map(animation => animation.finished));
      if (sequence !== knowledgeSearchRequest) return;
      await loadHome();
      positionResults();
    } catch (error) { if (sequence === knowledgeSearchRequest) $('knowledgeResultsList').textContent = error.message; }
    finally { if (sequence === knowledgeSearchRequest) setSearchLoading(false); }
  }

  function positionResults() {
    const column = document.querySelector('.knowledge-left');
    const searchCard = document.querySelector('.knowledge-search-card');
    if (!column || !searchCard) return;
    const available = Math.max(160, column.clientHeight - searchCard.offsetTop - searchCard.offsetHeight);
    $('knowledgeResults').style.setProperty('--kb-results-height', `${available}px`);
  }

  function closeResults(animate = false) {
    ++knowledgeSearchRequest;
    knowledgeSearchPage = null;
    setSearchLoading(false);
    const results = $('knowledgeResults');
    const finish = () => {
      results.hidden = true;
      results.inert = false;
      updateSearchMoreButton();
      document.querySelector('.knowledge-search-card').classList.remove('has-results');
      document.querySelector('.knowledge-left').classList.remove('has-results');
    };
    if (!animate) {
      knowledgeResultsExit?.cancel();
      knowledgeResultsExit = null;
    }
    if (knowledgeResultsExit) return;
    const list = $('knowledgeResultsList');
    if (!animate || results.hidden || !list?.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      finish();
      return;
    }
    results.inert = true;
    const exit = knowledgeResultsExit = list.animate(
      [{transform:'translateY(0)', opacity:1}, {transform:'translateY(38px)', opacity:0}],
      {duration:340, easing:'cubic-bezier(.22,1,.36,1)', fill:'forwards'},
    );
    const complete = () => {
      if (knowledgeResultsExit !== exit) return;
      knowledgeResultsExit = null;
      finish();
      exit.cancel();
    };
    exit.finished.then(complete, complete);
  }

  $('knowledgeSearchForm').onsubmit = event => { event.preventDefault(); void search(); };
  $('knowledgeMoreResults').onclick = () => { void loadMoreKnowledge(); };
  $('knowledgeResultsList').addEventListener('scroll', event => {
    const list = event.currentTarget;
    if (!knowledgeSearchPage?.failed && list.scrollHeight - list.scrollTop - list.clientHeight < 48) void loadMoreKnowledge();
  }, {passive:true});
  $('knowledgeSearchInput').addEventListener('focus', () => setSuggestions(true));
  $('knowledgeSearchInput').addEventListener('click', () => setSuggestions(true));
  $('knowledgeCategoryFilters').addEventListener('click', event => {
    const button = event.target.closest('[data-knowledge-category]');
    if (!button) return;
    $('knowledgeSearchCategory').value = button.dataset.knowledgeCategory;
    renderSearchCategories(button.dataset.knowledgeCategory);
  });
  $('knowledgeSuggestions').onclick = event => { const button=event.target.closest('[data-knowledge-question]'); if(button) { $('knowledgeSearchInput').value=button.dataset.knowledgeQuestion; void search(); } };
  $('knowledgeClearHistory').onclick = async () => {
    $('knowledgeClearHistory').disabled = true;
    try { await request('/history/clear'); renderHistory([]); }
    catch (error) { $('knowledgeHistory').innerHTML = `<span class="knowledge-muted">${esc(error.message)}</span>`; }
    finally { $('knowledgeClearHistory').disabled = false; }
  };
  document.addEventListener('pointerdown', event => { if (!event.target.closest('.knowledge-search-composer')) setSuggestions(false); });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !$('knowledgePreview').hidden) closePreview();
    else if (event.key === 'Escape' && !$('knowledgeDialog').hidden) closeDialog();
    else if (event.key === 'Escape' && !$('knowledgeSuggestions').hidden) { setSuggestions(false); $('knowledgeSearchInput').blur(); }
    else if (event.key === 'Escape' && !$('knowledgeResults').hidden) closeResults(true);
  });
  $('knowledgeSearchInput').addEventListener('input', () => { if (!$('knowledgeSearchInput').value) closeResults(true); });
  window.addEventListener('resize', () => { if (!$('knowledgeResults').hidden) positionResults(); });
  $('knowledgeUpload').onclick = openUpload;
  $('knowledgeMine').onclick = () => openScope('mine');
  $('knowledgeLiked').onclick = () => openScope('liked');
  $('knowledgeAll').onclick = openAllKnowledge;
  $('knowledgeHotAll').onclick = openAllKnowledge;
  $('knowledgeDialog').onclick = event => { if(event.target.closest('[data-knowledge-close]')) closeDialog(); };
  $('view-knowledge-base').addEventListener('contextmenu', event => {
    const card = event.target.closest('[data-knowledge-item]');
    if (!card) return;
    event.preventDefault();
    showKnowledgeCardMenu(card, event.clientX, event.clientY);
  });
  document.addEventListener('pointerdown', event => {
    if (knowledgeCardMenu && !knowledgeCardMenu.contains(event.target)) closeKnowledgeCardMenu();
  });
  document.addEventListener('scroll', closeKnowledgeCardMenu, true);
  window.addEventListener('resize', closeKnowledgeCardMenu);
  $('view-knowledge-base').addEventListener('click', event => {
    const contributor = event.target.closest('[data-knowledge-contributor]');
    if (contributor) { void openScope('contributor', contributor.dataset.knowledgeContributor, contributor.dataset.knowledgeContributorName); return; }
    const like = event.target.closest('[data-knowledge-like]');
    if (like) { void toggleLike(like.dataset.knowledgeLike, like); return; }
    const button = event.target.closest('[data-knowledge-item]');
    if (button) void openItem(button.dataset.knowledgeItem);
  });
  $('view-knowledge-base').addEventListener('keydown', event => {
    if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
      const card = event.target.closest('[data-knowledge-item]');
      if (card) {
        event.preventDefault();
        const bounds = card.getBoundingClientRect();
        showKnowledgeCardMenu(card, bounds.left, bounds.bottom);
        return;
      }
    }
    const contributor = event.target.closest('[data-knowledge-contributor]');
    if (contributor && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); contributor.click(); }
  });
  document.addEventListener('pointerdown', event => {
    if (!$('knowledgePreview').hidden && !event.target.closest('#knowledgePreview .knowledge-dialog-panel') && !event.target.closest('[data-knowledge-item]') && !event.target.closest('.knowledge-card-menu')) closePreview();
  });
  $('knowledgePreview').onclick = event => { if (event.target.closest('[data-knowledge-preview-close]')) closePreview(); };
  window.addEventListener('resize', sizeScopeCards);
  window.addEventListener('resize', positionPreview);
  window.addEventListener('resize', () => {
    alignDialogDivider($('knowledgeDialog'));
    alignDialogDivider($('knowledgePreview'));
  });
  window.loadKnowledgeBase = async () => { try { await loadHome(false); } catch (error) { if (!loaded) renderItems($('knowledgeHotList'), [], error.message); window.ManagerReadCache?.showError?.('view-knowledge-base'); } };
  window.addEventListener('manager-cache-reset', () => {
    closeKnowledgeCardMenu();
    window.knowledgeAnimationGeneration = (window.knowledgeAnimationGeneration || 0) + 1; loaded = false; categories = []; closePreview(); closeDialog(); closeResults();
    renderStatistics({}); renderLeaders([]); renderHistory([]);
    $('knowledgeHotList').replaceChildren(); $('knowledgeQuestions').replaceChildren(); $('knowledgeResultsList').replaceChildren();
  });
  window.publishKnowledgeFromWiChat = async (conversationId, messageIds) => {
    const ids = (Array.isArray(messageIds) ? messageIds : [messageIds])
      .map(value => Number(value)).filter(value => Number.isInteger(value) && value > 0);
    if (!ids.length) throw new Error('请选择要发布的消息');
    const payload = {conversation_id:conversationId, message_ids:[...new Set(ids)]};
    const result = await request('/wichat', payload);
    if (!result.duplicate_warning) return result;
    if (!await uiConfirm(duplicateWarningMessage(result.duplicates || {}))) throw new Error('已取消发布');
    return request('/wichat', {...payload, allow_duplicates:true});
  };
})();
