(function () {
    'use strict';
    const $ = id => document.getElementById(id);
    const e = value => String(value == null ? '' : value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const post = (url, data) => apiFetch(url, {method:'POST', body:JSON.stringify(data)});
    const statusLabels = {queued:'等待学习',running:'学习中',completed:'已完成',failed:'需要重试',cancelled:'已停止',interrupted:'执行中断',budget_exceeded:'达到预算上限'};
    const sectionNames = {background:'背景与问题',architecture:'核心架构与组件',training:'训练流程',evaluation:'测试与评价',findings:'结论与实验依据',limitations:'局限与边界',future:'未来方向',identity:'人物与身份',core:'核心知识',context:'阅读情境',history:'相关研究脉络',connections:'知识关联',confusions:'易混淆的地方'};
    const state = {resource:null,tab:'source',study:'overview',page:1,filter:'all',offset:0,request:0,monitor:null,models:null,captureMode:'file',captureSource:null,saving:false,suggestions:null,loadingSuggestions:false};
    let root;

    function safeUrl(value) {
        try { const url = new URL(value || '#', location.origin); return ['http:','https:'].includes(url.protocol) ? url.href : '#'; }
        catch (_) { return '#'; }
    }
    function date(value) { return value ? new Date(value).toLocaleDateString('zh-CN',{month:'2-digit',day:'2-digit'}) : ''; }
    function badge(value) { return '<span class="uw-status '+e(value)+'">'+e(statusLabels[value] || value)+'</span>'; }
    function active(task) { return task && ['queued','running'].includes(task.run.status); }
    function loading(message) { return '<div class="ws-loading-state"><i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> '+e(message || '正在读取…')+'</div>'; }
    function empty(title, message, action) { return '<div class="uw-empty"><i class="far fa-file-alt" aria-hidden="true"></i><h3>'+e(title)+'</h3><p>'+e(message)+'</p>'+(action || '')+'</div>'; }
    function notify(error) { showNotification(error.message || '暂时无法完成，请重试','error'); }
    function setQuery(values) { const url = new URL(location.href); Object.entries(values).forEach(([key,value]) => value == null || value === '' ? url.searchParams.delete(key) : url.searchParams.set(key,value)); history.replaceState(null,'',url); }
    function icon(kind) { return '<span class="uw-doc-icon '+e(kind)+'"><i class="far '+(kind === 'paper' ? 'fa-file-pdf' : 'fa-file-alt')+'" aria-hidden="true"></i></span>'; }
    function documentState(doc) {
        if (doc.task && ['running','queued'].includes(doc.task.status)) return {label:'正在梳理知识',active:true};
        if (doc.studied) return {label:'已形成学习档案'};
        if (doc.cards) return {label:'已有回忆卡'};
        return {label:doc.status === 'ready' ? '等待开始学习' : doc.status === 'failed' ? '解析需要处理' : '原文解析中'};
    }
    function card(doc) {
        const progress = documentState(doc);
        return '<a class="uw-resource-card" href="/library/'+doc.id+'/"><div class="uw-card-top"><span class="uw-card-kind"><i class="far '+(doc.kind === 'paper' ? 'fa-file-pdf' : 'fa-file-alt')+'"></i> '+(doc.kind === 'paper' ? '论文' : '笔记与文档')+'</span><span class="uw-card-type">'+e(doc.file_type || 'text')+'</span></div><h3>'+e(doc.title)+'</h3><p>'+e(doc.summary || '原文已保存。打开资料，可以开始阅读、梳理知识或记录理解。')+'</p><div class="uw-card-footer"><span class="uw-card-state '+(progress.active ? 'running' : '')+'"><span class="uw-card-dot"></span>'+e(progress.label)+'</span><span>'+ (doc.cards ? doc.cards+' 张回忆卡' : date(doc.updated_at)+' 收藏') +'</span></div></a>';
    }
    function recentRow(doc) {
        return '<a class="uw-recent-row" href="/library/'+doc.id+'/">'+icon(doc.kind)+'<div class="uw-recent-copy"><h3>'+e(doc.title)+'</h3><p><span>'+e(documentState(doc).label)+'</span><span>·</span><span>'+ (doc.cards ? doc.cards+' 张回忆卡' : doc.kind === 'paper' ? '论文原文与研读' : '原文与学习线索') +'</span></p></div><time>'+date(doc.updated_at)+'</time><i class="fas fa-arrow-up" style="transform:rotate(45deg)" aria-hidden="true"></i></a>';
    }
    async function home() {
        $('workspaceDate').textContent = new Date().toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'});
        const data = await apiFetch('/api/workspace/home/'), stats = data.stats;
        const items = [['fa-folder-open','已收集的资料',stats.documents,'份','论文与笔记，保留原始来源'],['fa-project-diagram','已梳理的资料',stats.studied,'份','研读结论与原文相互对应'],['fa-clone','积累的回忆卡',stats.cards,'张','围绕读过的内容主动练习']];
        $('workspaceOverview').innerHTML = items.map(([glyph,title,count,unit,note]) => '<div class="uw-overview-item"><span class="uw-overview-icon"><i class="far '+glyph+'"></i></span><div><p>'+title+'</p><strong>'+count+'<small>'+unit+'</small></strong><span>'+note+'</span></div></div>').join('');
        $('workspaceRecent').innerHTML = data.recent.length ? data.recent.slice(0,3).map(recentRow).join('') : empty('从一份资料开始','上传论文，或写下第一份笔记。','<button class="kb-btn kb-btn-primary" data-uw-capture="file">添加资料</button>');
        $('workspaceRecall').innerHTML = '<span class="uw-eyebrow">把理解变成长久的记忆</span><h2>今天，值得再想一遍</h2><div class="uw-recall-number">'+stats.due+'<small>张待回忆</small></div><p>'+ (stats.due ? '先用自己的话解释，再回到原文核对。一次练习，找出真正需要巩固的部分。' : '今天没有到期卡片。继续阅读，新的理解会接着进入复习计划。') +'</p><a class="uw-recall-start" href="/review/">'+(stats.due ? '开始今天的回忆' : '查看回忆记录')+'<i class="fas fa-arrow-right"></i></a><small>每轮最多 20 张 · 按你的评分安排下次练习</small><div class="uw-recall-source">'+data.review_sources.slice(0,2).map(doc => '<a href="/review/?document_id='+doc.id+'">'+e(doc.title)+' · '+doc.due+' 张</a>').join('')+'</div>';
        const next=data.recent.filter(doc=>!doc.studied&&!(doc.task&&['queued','running'].includes(doc.task.status)));
        $('workspaceShelf').innerHTML = next.length ? next.slice(0,3).map(card).join('') : empty('继续积累新的资料','论文、笔记和学习成果会保留在同一份资料下面。','<button class="kb-btn kb-btn-secondary" data-uw-capture="file">添加资料</button>');
        $('workspaceActivity').innerHTML = data.tasks.length ? data.tasks.map(task => '<a class="uw-activity-row" href="/studio/?task='+task.id+'"><i class="fas fa-project-diagram"></i><span>'+e(task.goal)+'</span><small>'+e((task.documents || []).map(doc=>doc.title).join('、'))+'</small>'+badge(task.run.status)+'</a>').join('') : '<p class="uw-muted">开始一次资料学习后，可以在这里查看分析、核查与回忆卡生成的进度。</p>';
    }
    async function library() {
        const request = ++state.request, q = $('workspaceSearch').elements.q.value.trim();
        setQuery({type:state.filter === 'all' ? null : state.filter,q,offset:state.offset || null});
        document.querySelectorAll('[data-uw-filter]').forEach(btn=>{btn.classList.toggle('active',btn.dataset.uwFilter===state.filter);btn.setAttribute('aria-pressed',String(btn.dataset.uwFilter===state.filter));});
        $('workspaceResources').innerHTML = loading('正在汇集资料、研读与回忆记录…');
        const data = await apiFetch('/api/workspace/resources/?'+new URLSearchParams({type:state.filter,q,offset:state.offset}));
        if (request !== state.request) return;
        $('workspaceResultCount').textContent = '共 '+data.count+' 份资料'+(q ? ' · 包含阅读线索匹配' : ' · 最近更新优先');
        $('workspaceResources').innerHTML = data.resources.length ? data.resources.map(card).join('') : empty(q ? '暂时没有匹配的资料' : '这里还没有资料',q ? '尝试更短的关键词，或切换到全部资料。' : '上传一篇论文或记录一份笔记，理解和回忆会沿着同一份资料积累。','<button class="kb-btn kb-btn-secondary" data-uw-capture="note">写一份笔记</button>');
        $('workspacePagination').innerHTML = data.count > data.limit ? '<button type="button" data-uw-page-offset="'+Math.max(0,state.offset-data.limit)+'" '+(state.offset===0?'disabled':'')+'>上一页</button><span>'+Math.floor(state.offset/data.limit+1)+' / '+Math.ceil(data.count/data.limit)+'</span><button type="button" data-uw-page-offset="'+(state.offset+data.limit)+'" '+(state.offset+data.limit>=data.count?'disabled':'')+'>下一页</button>' : '';
    }

    function rich(text) {
        const template = document.createElement('template');
        template.innerHTML = window.renderRichMarkdown ? window.renderRichMarkdown(text) : '<pre>'+e(text)+'</pre>';
        template.content.querySelectorAll('script,style,iframe,object,embed,link,meta,base,form,input,button,foreignObject,animate,animateMotion,animateTransform,set').forEach(node=>node.remove());
        template.content.querySelectorAll('svg,math').forEach(node=>{if(!node.closest('.katex'))node.remove();});
        template.content.querySelectorAll('*').forEach(node=>{
            for (const attr of [...node.attributes]) {
                const key=attr.name.toLowerCase();
                if(key.startsWith('on') || key.startsWith('data-uw-') || ['id','srcdoc','srcset','action','formaction','xlink:href'].includes(key) || (key==='style' && (!node.closest('.katex') || /url\s*\(|expression|@import|position\s*:\s*fixed/i.test(attr.value))))node.removeAttribute(attr.name);
                if(['src','href'].includes(key))node.setAttribute(key,safeUrl(attr.value));
            }
            if(node.tagName==='A'){node.target='_blank';node.rel='noopener noreferrer';}
        });
        return template.innerHTML;
    }
    function quote(item) {
        return '<details class="uw-quote"><summary>核对原文'+(item.page?' · 第 '+e(item.page)+' 页':'')+'</summary><blockquote>'+e(item.quote || '这张卡片尚未保留原句快照，可以打开原始资料核对。')+'</blockquote><a href="/library/'+(item.document_id || state.resource.id)+'/?tab=source'+(item.page?'&page='+encodeURIComponent(item.page):'')+'">返回原始资料 <i class="fas fa-arrow-right"></i></a></details>';
    }
    function claim(item, flow, index) {
        return '<article class="uw-claim" id="uw-claim-'+e(item.id)+'">'+(flow?'<span class="uw-flow-order">'+(item.section==='architecture'?'组件':'步骤')+' '+(index+1)+'</span>':'')+'<h3>'+e(item.title)+'</h3><p>'+e(item.text)+'</p>'+quote(item)+'</article>';
    }
    function context() {
        const doc=state.resource;
        if(!doc.context && !doc.cues.length && !doc.source_url)return '';
        return '<div class="uw-source-context"><strong>保存这份资料时的线索</strong>'+e(doc.context || '')+(doc.source_url?'<div><a class="uw-text-link" href="'+e(safeUrl(doc.source_url))+'" target="_blank" rel="noopener noreferrer">原始来源 <i class="fas fa-external-link-alt"></i></a></div>':'')+(doc.cues.length?'<div class="uw-tags">'+doc.cues.map(c=>'<span>'+e(c)+'</span>').join('')+'</div>':'')+'</div>';
    }
    function taskBanner(task) {
        if(!task)return '';
        const value=task.run.status;
        const title=value==='completed'?'知识梳理与回忆卡已归档':active(task)?'Agent 正在基于这份原文协作学习':'上一次学习尚未完成，原文已保存';
        return '<div class="uw-document-task"><div><strong>'+title+'</strong><a href="/studio/?task='+task.id+'">查看分析、交叉核查与出题记录 <i class="fas fa-arrow-right"></i></a></div>'+badge(value)+(['failed','cancelled','interrupted','budget_exceeded'].includes(value)?'<button class="kb-btn kb-btn-secondary" data-uw-retry="'+task.id+'">继续学习</button>':'')+(task.run.error && task.run.error.message?'<p class="uw-inline-error">'+e(task.run.error.message)+'</p>':'')+'</div>';
    }
    function aside() {
        const doc=state.resource, claims=doc.dossier.claims || [], cards=doc.cards_detail, connections=doc.connections;
        return '<aside class="uw-reading-aside"><section class="uw-aside-card"><h3>让这份理解留得更久</h3><p>'+ (cards.length ? '围绕这份资料已有 '+cards.length+' 张回忆卡，其中 '+doc.due+' 张到期待复习。' : '梳理核心方法与知识，再把它们转成可以主动回忆的问题。') +'</p>'+(cards.length?'<a class="kb-btn kb-btn-primary" href="/review/?document_id='+doc.id+(doc.due?'':'&practice=1')+'"><i class="fas fa-redo"></i> '+(doc.due?'复习这份资料':'练习这些知识')+'</a>':'<button class="kb-btn kb-btn-primary" data-uw-learn="'+doc.id+'" '+(active(doc.task)?'disabled':'')+'><i class="fas fa-project-diagram"></i> 开始学习</button>')+'</section><section class="uw-aside-card"><div class="uw-aside-title"><h3>这份资料的知识</h3><span>'+claims.length+' 项</span></div>'+ (claims.length?claims.slice(0,5).map(item=>'<a class="uw-aside-item" href="#" data-uw-claim="'+e(item.id)+'"><i class="fas fa-circle"></i><span>'+e(item.title)+'</span></a>').join(''):'<p>完成研读后，核心组件与结论会沿着原文保留。</p>') +'</section><section class="uw-aside-card"><div class="uw-aside-title"><h3>连接的资料</h3><span>'+connections.length+'</span></div>'+(connections.length?connections.slice(0,4).map(link=>'<a class="uw-aside-item" href="/library/'+link.document_id+'/"><i class="fas fa-link"></i><span>'+e(link.title)+'</span></a>').join(''):'<p>阅读时记一份笔记，或关联已有资料，让知识相互连接。</p>')+'<button class="kb-btn kb-btn-secondary" data-uw-capture="note" data-uw-note-for="'+doc.id+'"><i class="fas fa-plus"></i> 记一份关联笔记</button></section></aside>';
    }
    function renderResource() {
        const doc=state.resource, claims=doc.dossier.claims || [];
        const tabs={source:'原始资料',study:'知识与研读',connections:'关联笔记',cards:'回忆卡'};
        $('resourceWorkspace').innerHTML = '<div class="uw-resource-crumb"><a href="/library/">知识库</a><span>/</span><span>'+ (doc.kind==='paper'?'论文':'笔记与文档') +'</span></div><header class="uw-detail-heading"><div><span class="uw-card-kind"><i class="far '+(doc.kind==='paper'?'fa-file-pdf':'fa-file-alt')+'"></i> '+ (doc.kind==='paper'?'论文':'笔记与文档') +(doc.category?' · '+e(doc.category):'')+'</span><h1>'+e(doc.title)+'</h1><div class="uw-detail-meta"><span>'+date(doc.created_at)+' 加入知识库</span><span>'+e(doc.file_type.toUpperCase() || 'TEXT')+'</span>'+ (doc.encountered_at?'<span>'+e(doc.encountered_at)+' 阅读记录</span>':'')+'</div></div><div class="uw-detail-actions"><a class="kb-btn kb-btn-secondary" href="/generate/?doc='+doc.id+'"><i class="far fa-comment-dots"></i> 问这份资料</a><button class="kb-btn kb-btn-secondary" data-uw-capture="note" data-uw-note-for="'+doc.id+'"><i class="fas fa-pen"></i> 记笔记</button><button class="kb-btn kb-btn-primary" data-uw-learn="'+doc.id+'" '+(active(doc.task)?'disabled':'')+'><i class="fas fa-project-diagram"></i> '+(active(doc.task)?'学习进行中':claims.length?'重新梳理':'开始学习')+'</button></div></header><div class="uw-learning-chain"><span><strong>1</strong> 份原始资料</span><i class="fas fa-arrow-right"></i><span><strong>'+claims.length+'</strong> 项学习结论</span><i class="fas fa-arrow-right"></i><span><strong>'+doc.cards_detail.length+'</strong> 张回忆卡</span><a href="/library/?type=due">回忆结果留在同一份资料下</a></div><div id="resourceTaskBanner">'+taskBanner(doc.task)+'</div><nav class="uw-resource-tabs" aria-label="资料学习视角">'+Object.entries(tabs).map(([key,title])=>'<button type="button" data-uw-tab="'+key+'" class="'+(state.tab===key?'active':'')+'" aria-pressed="'+(state.tab===key)+'">'+title+(key==='cards'?'<small>'+doc.cards_detail.length+'</small>':key==='connections'?'<small>'+doc.connections.length+'</small>':'')+'</button>').join('')+'</nav><div class="uw-reading-layout"><section class="uw-reading-main" id="resourceContent"></section>'+aside()+'</div>';
        renderResourceContent();
    }
    function sourceContent() {
        const doc=state.resource, pages=doc.paper && doc.paper.pages || [];
        if(pages.length) {
            state.page=Math.min(Math.max(1,state.page),pages.length);const page=pages[state.page-1];
            return context()+'<div class="uw-page-preview"><div class="uw-page-controls"><button data-uw-pdf-page="'+(state.page-1)+'" '+(state.page<=1?'disabled':'')+' aria-label="上一页"><i class="fas fa-chevron-left"></i></button><span>第 '+state.page+' / '+pages.length+' 页</span><a href="'+e(safeUrl(page.url))+'" target="_blank" rel="noopener noreferrer">打开 PDF 原文</a><button data-uw-pdf-page="'+(state.page+1)+'" '+(state.page>=pages.length?'disabled':'')+' aria-label="下一页"><i class="fas fa-chevron-right"></i></button></div><img src="'+e(safeUrl(page.image))+'" alt="'+e(doc.title)+' 第 '+state.page+' 页" data-uw-image="'+e(page.image)+'" data-uw-caption="第 '+state.page+' 页原文"></div>';
        }
        return context()+'<article class="uw-article"><div class="markdown-body">'+ (doc.content?rich(doc.content):empty('原文尚未解析完成',doc.parse_error || '可以先打开上传文件，解析完成后将显示正文。')) +'</div><div class="uw-article-foot"><a href="/documents/?manage=1&doc='+doc.id+'">编辑与管理原文 <i class="fas fa-arrow-right"></i></a>'+(doc.file_url?'<a href="'+e(safeUrl(doc.file_url))+'" target="_blank" rel="noopener noreferrer">打开原始文件</a>':'')+'</div></article>';
    }
    function studyContent() {
        const doc=state.resource, claims=doc.dossier.claims || [], paper=doc.paper, coverage=doc.dossier.coverage;
        if(!claims.length)return empty(active(doc.task)?'正在沿着原文建立理解':'让资料变成能解释的知识',active(doc.task)?'取证、分析与核查的产物会持续保存在这份资料下。可以先阅读原文，完成后继续查看。':'基于原文梳理核心方法、训练与测试流程，并为重要内容生成回忆卡。','<button class="kb-btn kb-btn-primary" data-uw-learn="'+doc.id+'" '+(active(doc.task)?'disabled':'')+'>开始学习这份资料</button>');
        let html='<nav class="uw-study-nav" aria-label="研读视角">'+Object.entries({overview:'知识提要',pipeline:'方法与流程',figures:'图表与数据',history:'研究脉络'}).map(([key,label])=>'<button data-uw-study="'+key+'" class="'+(state.study===key?'active':'')+'">'+label+'</button>').join('')+'</nav>';
        if(coverage && coverage.sampled)html+='<p class="uw-notice">长文按上下文预算跨页采样分析，本轮使用 '+Number(coverage.selected_characters).toLocaleString()+' / '+Number(coverage.total_characters).toLocaleString()+' 个原文字符。未选中的段落不属于结论依据。</p>';
        if(state.study==='figures') {
            const assets=paper && paper.assets || [];
            html+='<p class="uw-muted">图表来自 PDF 原页。自动裁剪是候选区域，可以打开整页核对。</p>';
            return html+(assets.length?'<div class="uw-figures">'+assets.map(asset=>'<figure class="uw-figure"><button data-uw-image="'+e(asset.image)+'" data-uw-caption="'+e(asset.caption)+'"><img src="'+e(safeUrl(asset.image))+'" alt="'+e(asset.caption)+'" loading="lazy"></button><figcaption>'+e(asset.caption)+'</figcaption><footer><span>第 '+asset.page+' 页</span><button data-uw-goto-page="'+asset.page+'">整页核对</button>'+(asset.rows?'<a href="/api/brain/papers/'+doc.id+'/tables/'+encodeURIComponent(asset.id)+'/">导出原表 CSV</a>':'')+'</footer></figure>').join('')+'</div>':empty('没有识别到图表区域','可以在原始资料中查看完整页面。'));
        }
        const keys=state.study==='pipeline'?['architecture','training','evaluation']:state.study==='history'?['history','connections','confusions']:['background','identity','core','context','findings','limitations','future'];
        if(state.study==='history')html+='<p class="uw-muted">'+e(doc.dossier.history_scope || '只基于提供的资料建立关联，不代表完整领域综述。')+'</p>';
        const groups=keys.filter(key=>claims.some(item=>item.section===key));
        if(!groups.length)return html+empty('这部分还没有通过核查的内容','可以切换其它视角，或回到原文查阅。');
        return html+groups.map(key=>'<section class="uw-study-section"><h2>'+sectionNames[key]+'</h2><div class="'+(state.study==='pipeline'?'uw-flow-grid':'')+'">'+claims.filter(item=>item.section===key).sort((a,b)=>(a.order || 0)-(b.order || 0)).map((item,index)=>claim(item,state.study==='pipeline',index)).join('')+'</div></section>').join('');
    }
    function cardsContent() {
        const doc=state.resource;
        if(!doc.cards_detail.length)return empty('理解之后，再练习想起来','先基于原文梳理知识，生成的回忆卡会保存到这里。','<button class="kb-btn kb-btn-primary" data-uw-learn="'+doc.id+'" '+(active(doc.task)?'disabled':'')+'>梳理知识与回忆题</button>');
        return '<div class="uw-section-head"><div><h2>'+doc.cards_detail.length+' 张回忆卡</h2><p class="uw-muted">答案与来源保留在一起，复习安排按你的实际评分更新。</p></div><a class="kb-btn kb-btn-primary" href="/review/?document_id='+doc.id+'&practice=1"><i class="fas fa-redo"></i> 开始练习</a></div><div class="uw-card-list">'+doc.cards_detail.map(item=>'<article class="uw-claim"><h3>'+e(item.concept)+'</h3><p>'+e(item.front)+'</p><details class="uw-quote"><summary>展开参考答案</summary><blockquote>'+e(item.back)+'</blockquote></details>'+quote({...item.provenance,document_id:doc.id})+'<div class="uw-card-next">'+(item.next_review_at?'下次练习：'+e(new Date(item.next_review_at).toLocaleString('zh-CN')):'等待第一次主动回忆')+'</div></article>').join('')+'</div>';
    }
    function connectionsContent() {
        const doc=state.resource;
        let html='<div class="uw-section-head"><div><h2>沿着原文继续思考</h2><p class="uw-muted">关联笔记、已有资料与共同研读的内容会在这里相互连接。</p></div></div><div class="uw-link-actions"><button class="kb-btn kb-btn-primary" data-uw-capture="note" data-uw-note-for="'+doc.id+'"><i class="fas fa-plus"></i> 写关联笔记</button><button class="kb-btn kb-btn-secondary" data-uw-open-link><i class="fas fa-link"></i> 关联已有资料</button></div>';
        html+=doc.connections.length?doc.connections.map(link=>'<a class="uw-connection" href="/library/'+link.document_id+'/">'+icon(link.kind)+'<div><h3>'+e(link.title)+'</h3><p>'+e(link.type)+' · '+e(link.reason || link.bridge_concept)+'</p></div><i class="fas fa-arrow-right"></i></a>').join(''):state.suggestions&&state.suggestions.length?'<p class="uw-source-context">尚未固定关联。可以先阅读下方候选，或写下自己对这份资料的理解。</p>':empty('给这份理解留一个连接','写下阅读时的想法，或把它与已有的论文、笔记关联起来。连接会同时出现在两份资料中。');
        if(doc.connection_count>doc.connections.length)html+='<p class="uw-muted">显示最近 '+doc.connections.length+' 条关联，共 '+doc.connection_count+' 条。完整关系可在知识图谱查看。</p>';
        if(state.suggestions===null){
            html+=loading('正在从已有资料中寻找相关线索…');
            if(!state.loadingSuggestions){state.loadingSuggestions=true;apiFetch('/api/workspace/resources/'+doc.id+'/suggestions/').then(data=>{state.suggestions=data.suggestions;if(state.tab==='connections')renderResourceContent();}).catch(()=>{state.suggestions=[];if(state.tab==='connections')renderResourceContent();}).finally(()=>{state.loadingSuggestions=false;});}
        }else{
            const choices=state.suggestions.filter(item=>!doc.connections.some(link=>link.document_id===item.document_id));
            if(choices.length)html+='<section class="uw-suggestion-section"><h2>从知识库里，找到下一条线索</h2><p class="uw-muted">以下候选来自原文关键词重合，尚未建立关联。请阅读后再确认。</p>'+choices.map(item=>'<article class="uw-suggestion"><div><a href="/library/'+item.document_id+'/"><h3>'+e(item.title)+'</h3></a><p>'+e(item.excerpt)+'</p><span>匹配线索：'+item.matched_terms.map(e).join('、')+'</span></div><button class="kb-btn kb-btn-secondary" data-uw-connect="'+item.document_id+'">建立关联</button></article>').join('')+'</section>';
        }
        return html;
    }
    function renderResourceContent() {
        $('resourceContent').innerHTML=state.tab==='study'?studyContent():state.tab==='connections'?connectionsContent():state.tab==='cards'?cardsContent():sourceContent();
        document.querySelectorAll('[data-uw-tab]').forEach(btn=>{if(btn.tagName==='BUTTON'){btn.classList.toggle('active',btn.dataset.uwTab===state.tab);btn.setAttribute('aria-pressed',String(btn.dataset.uwTab===state.tab));}});
        setQuery({tab:state.tab==='source'?null:state.tab,page:state.tab==='source'&&state.page>1?state.page:null,view:state.tab==='study'&&state.study!=='overview'?state.study:null});
    }
    async function loadResource(poll) {
        const id=Number(root.dataset.resource),{resource}=await apiFetch('/api/workspace/resources/'+id+'/');
        state.resource=resource;document.title=resource.title+' · SuperBrain';renderResource();
        if(!poll)monitor(resource.task);
    }
    function monitor(task) {
        clearTimeout(state.monitor);
        if(!active(task))return;
        let signature=task.run.status+task.run.steps.map(step=>step.id+step.status).join('');
        async function tick() {
            try {
                const {task:latest}=await apiFetch('/api/workspace/tasks/'+task.id+'/');
                const next=latest.run.status+latest.run.steps.map(step=>step.id+step.status).join('');
                if(next!==signature){signature=next;await loadResource(true);}
                else if($('resourceTaskBanner'))$('resourceTaskBanner').innerHTML=taskBanner(latest);
                if(active(latest))state.monitor=setTimeout(tick,3000);
            }catch(_){state.monitor=setTimeout(tick,6000);}
        }
        state.monitor=setTimeout(tick,2500);
    }

    async function models() {
        if(!state.models)state.models=await apiFetch('/api/brain/models/');
        const select=$('workspaceCaptureForm').elements.provider;
        select.innerHTML=state.models.providers.map(provider=>'<option value="'+e(provider.id)+'">'+e(provider.name+' · '+provider.model+(provider.available?'':'（未配置）'))+'</option>').join('');
        select.value=state.models.default_provider;
    }
    function captureMode(mode) {
        state.captureMode=mode;
        const form=$('workspaceCaptureForm');
        $('captureFileFields').hidden=mode!=='file';$('captureNoteFields').hidden=mode!=='note';
        form.elements.title.placeholder=mode==='file'?'填写标题，也可以保留文件名':'给这份理解一个便于辨认的标题';
        document.querySelectorAll('[data-uw-capture-mode]').forEach(btn=>btn.setAttribute('aria-selected',String(btn.dataset.uwCaptureMode===mode)));
        form.elements.build_memory.checked=mode==='file';captureLabel();
    }
    function captureLabel() {
        const learn=$('workspaceCaptureForm').elements.build_memory.checked;
        $('captureModelField').hidden=!learn;
        $('captureSubmit').textContent=learn?'保存并开始学习':state.captureMode==='file'?'保存资料':'保存笔记';
        $('captureSaveHint').textContent=learn?'原文先保存，知识与回忆卡会随后归档。':'原文保存后，随时可以开始学习。';
    }
    async function openCapture(mode,sourceId) {
        if(state.saving)return;
        const form=$('workspaceCaptureForm');form.reset();$('captureError').hidden=true;
        state.captureSource=Number(sourceId)||null;
        $('captureSource').hidden=!state.captureSource;
        $('captureSource').textContent=state.captureSource?'笔记将关联到：'+(state.resource?state.resource.title:'当前资料'):'';
        if(state.captureSource)form.elements.source_url.value=location.origin+'/library/'+state.captureSource+'/';
        $('captureFileLabel').textContent='选择一份资料';captureMode(mode);
        if(!$('workspaceCapture').open)$('workspaceCapture').showModal();
        try{await models();}catch(err){$('captureError').hidden=false;$('captureError').textContent=err.message;}
    }
    async function saveCapture(ev) {
        ev.preventDefault();const form=ev.currentTarget,learn=form.elements.build_memory.checked;
        $('captureError').hidden=true;state.saving=true;$('captureSubmit').disabled=true;
        try {
            let data,docId;
            if(state.captureMode==='note') {
                data=await post('/api/workspace/notes/',{title:form.elements.title.value,text:form.elements.text.value,context:form.elements.context.value,source_url:form.elements.source_url.value,cues:form.elements.cues.value,kind:'concept',build_memory:learn,provider:form.elements.provider.value,source_document_id:state.captureSource});docId=data.document_id;
            } else {
                const file=$('captureFile').files[0];if(!file)throw new Error('请先选择一份资料');if(file.size>20*1024*1024)throw new Error('单份资料不能超过 20 MB');
                const fd=new FormData();fd.append('file',file);fd.append('title',form.elements.title.value);fd.append('provider',form.elements.provider.value);
                const paper=file.name.toLowerCase().endsWith('.pdf');
                $('captureSaveHint').textContent='正在保存与解析原始资料，请稍候…';
                data=await apiFetch(paper&&learn?'/api/brain/papers/upload/':'/api/documents/upload/',{method:'POST',body:fd});
                if(!data.success)throw new Error(data.message || '资料保存失败');
                docId=data.paper?data.paper.document_id:data.document.id;
                if(form.elements.context.value || form.elements.source_url.value || form.elements.cues.value) {
                    try{await post('/api/workspace/resources/'+docId+'/context/',{context:form.elements.context.value,source_url:form.elements.source_url.value,cues:form.elements.cues.value});}
                    catch(err){showNotification('资料已保存，阅读线索暂未写入：'+err.message,'warning');}
                }
                if(learn&&!paper) {
                    try{await post('/api/workspace/resources/'+docId+'/learn/',{provider:form.elements.provider.value});}
                    catch(err){showNotification('原文已保存，学习任务暂未启动：'+err.message,'warning');}
                }
            }
            $('workspaceCapture').close();showNotification(state.captureSource?'笔记已保存，并关联到当前资料':'已保存到知识库','success');
            if(state.captureSource&&state.resource){state.tab='connections';await loadResource();}
            else location.href='/library/'+docId+'/';
        }catch(err){$('captureError').hidden=false;$('captureError').textContent=err.message;}
        finally{state.saving=false;$('captureSubmit').disabled=false;captureLabel();}
    }
    async function linkChoices(query) {
        const data=await apiFetch('/api/workspace/resources/?'+new URLSearchParams({q:query || ''}));
        const docs=data.resources.filter(doc=>doc.id!==state.resource.id&&!state.resource.connections.some(link=>link.document_id===doc.id));
        $('workspaceLinkResults').innerHTML=docs.length?docs.slice(0,10).map(doc=>'<button type="button" class="uw-link-choice" data-uw-connect="'+doc.id+'"><span>'+e(doc.title)+'</span><i class="fas fa-plus"></i></button>').join(''):'<p class="uw-muted">没有找到可关联的资料，换个关键词试试。</p>';
    }
    async function onClick(ev) {
        const capture=ev.target.closest('[data-uw-capture]');if(capture){ev.preventDefault();await openCapture(capture.dataset.uwCapture,capture.dataset.uwNoteFor);return;}
        const close=ev.target.closest('[data-uw-close-dialog]');if(close){if(!state.saving)close.closest('dialog').close();return;}
        const captureTab=ev.target.closest('[data-uw-capture-mode]');if(captureTab){captureMode(captureTab.dataset.uwCaptureMode);return;}
        const image=ev.target.closest('[data-uw-image]');if(image){$('workspaceFullImage').src=safeUrl(image.dataset.uwImage);$('workspaceImageCaption').textContent=image.dataset.uwCaption || '';$('workspaceImage').showModal();return;}
        if(ev.target.closest('[data-uw-close-image]')){$('workspaceImage').close();return;}
        if(!root)return;
        const claimLink=ev.target.closest('[data-uw-claim]');
        if(claimLink){
            ev.preventDefault();const item=(state.resource.dossier.claims || []).find(claim=>claim.id===claimLink.dataset.uwClaim);
            if(item){state.tab='study';state.study=['architecture','training','evaluation'].includes(item.section)?'pipeline':['history','connections','confusions'].includes(item.section)?'history':'overview';renderResourceContent();document.getElementById('uw-claim-'+item.id)?.scrollIntoView({block:'center'});}
            return;
        }
        const filter=ev.target.closest('[data-uw-filter]');if(filter){state.filter=filter.dataset.uwFilter;state.offset=0;await library();return;}
        const offset=ev.target.closest('[data-uw-page-offset]');if(offset){state.offset=Number(offset.dataset.uwPageOffset);await library();root.scrollIntoView({block:'start'});return;}
        const tab=ev.target.closest('[data-uw-tab]');if(tab){ev.preventDefault();state.tab=tab.dataset.uwTab;renderResourceContent();return;}
        const study=ev.target.closest('[data-uw-study]');if(study){state.study=study.dataset.uwStudy;renderResourceContent();return;}
        const page=ev.target.closest('[data-uw-pdf-page]');if(page){state.page=Number(page.dataset.uwPdfPage);renderResourceContent();return;}
        const goto=ev.target.closest('[data-uw-goto-page]');if(goto){state.page=Number(goto.dataset.uwGotoPage);state.tab='source';renderResourceContent();return;}
        const learn=ev.target.closest('[data-uw-learn]');if(learn){learn.disabled=true;try{const {task}=await post('/api/workspace/resources/'+Number(learn.dataset.uwLearn)+'/learn/',{});state.tab='study';await loadResource();monitor(task);}finally{learn.disabled=false;}return;}
        const retry=ev.target.closest('[data-uw-retry]');if(retry){retry.disabled=true;try{await post('/api/brain/tasks/'+Number(retry.dataset.uwRetry)+'/retry/',{});await loadResource();}finally{retry.disabled=false;}return;}
        if(ev.target.closest('[data-uw-open-link]')){$('workspaceLinkDialog').showModal();await linkChoices('');return;}
        const connect=ev.target.closest('[data-uw-connect]');if(connect){connect.disabled=true;try{await post('/api/workspace/resources/'+state.resource.id+'/link/',{target_id:Number(connect.dataset.uwConnect)});$('workspaceLinkDialog').close();state.tab='connections';await loadResource();showNotification('两份资料已建立关联','success');}finally{connect.disabled=false;}}
    }
    async function init() {
        root=$('learningWorkspace');
        document.addEventListener('click',ev=>onClick(ev).catch(notify));
        $('workspaceCaptureForm').addEventListener('submit',saveCapture);
        $('workspaceCaptureForm').elements.build_memory.addEventListener('change',captureLabel);
        $('captureFile').addEventListener('change',()=>{$('captureFileLabel').textContent=$('captureFile').files[0]?.name || '选择一份资料';});
        if(!root)return;
        const params=new URLSearchParams(location.search);
        if(root.dataset.page==='home')await home();
        else if(root.dataset.page==='library') {
            state.filter=['all','paper','note','due','studied'].includes(params.get('type'))?params.get('type'):'all';state.offset=Math.max(0,Number(params.get('offset')) || 0);
            $('workspaceSearch').elements.q.value=params.get('q') || '';
            $('workspaceSearch').addEventListener('submit',ev=>{ev.preventDefault();state.offset=0;library().catch(notify);});
            await library();if(params.get('focus')==='search')$('workspaceSearch').elements.q.focus();
            if(params.has('capture'))await openCapture(params.get('capture')==='note'?'note':'file');
        } else {
            state.tab=['source','study','connections','cards'].includes(params.get('tab'))?params.get('tab'):'source';state.study=['overview','pipeline','figures','history'].includes(params.get('view'))?params.get('view'):'overview';state.page=Math.max(1,Number(params.get('page')) || 1);
            $('workspaceLinkSearch').addEventListener('submit',ev=>{ev.preventDefault();linkChoices(ev.currentTarget.elements.q.value).catch(notify);});
            await loadResource();
        }
    }
    document.addEventListener('DOMContentLoaded',()=>init().catch(err=>{notify(err);if(root){const target=$('resourceWorkspace') || $('workspaceResources') || $('workspaceOverview');if(target)target.innerHTML=empty('暂时无法读取学习记录',err.message);}}));
    window.addEventListener('pagehide',()=>clearTimeout(state.monitor));
})();
