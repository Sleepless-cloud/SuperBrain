(function () {
    'use strict';
    const key = 'superbrain.guide.v1';
    const steps = ['models','capture','study','connect','ask','review'];
    const $ = id => document.getElementById(id);
    let memory = {read:[], last:'models', dismissed:false};
    let state, current = 'models';

    function read() {
        try {
            const value = JSON.parse(localStorage.getItem(key) || 'null');
            if (value && typeof value === 'object') {
                return {read:[...new Set(Array.isArray(value.read) ? value.read.filter(id=>steps.includes(id)) : [])],
                    last:steps.includes(value.last) ? value.last : 'models', dismissed:value.dismissed === true};
            }
            return {read:[],last:'models',dismissed:false};
        } catch (_) { return memory; }
    }
    function save() {
        memory = {...state, read:[...state.read]};
        try { localStorage.setItem(key, JSON.stringify(state)); } catch (_) { /* Keep this page usable. */ }
    }
    function banner() {
        const target = $('workspaceOnboarding');
        if (!target) return;
        target.hidden = state.dismissed || state.read.length === steps.length;
        $('onboardingLink').href = '/guide/' + (state.read.length || state.last !== 'models' ? '#'+state.last : '');
        if (state.read.length) {
            $('onboardingTitle').textContent = '接着上次的教程，继续熟悉学习空间。';
            $('onboardingDescription').textContent = '已读 ' + state.read.length + ' / 6 步。上传资料、研读、关联和回忆，可以按自己的节奏了解。';
            $('onboardingLink').firstChild.textContent = '继续教程 ';
        } else {
            $('onboardingTitle').textContent = '第一次使用？从一份资料开始。';
            $('onboardingDescription').textContent = '花几分钟，了解如何添加资料、研读、关联笔记，再通过回忆把知识留下来。';
            $('onboardingLink').firstChild.textContent = '跟着教程上手 ';
        }
    }
    function fromHash() {
        const id = location.hash.slice(1);
        return steps.includes(id) ? id : state.last;
    }
    function render(focus) {
        if (!$('learningGuide')) return;
        const count = state.read.length;
        document.querySelectorAll('[data-guide-panel]').forEach(panel=>{panel.hidden = panel.dataset.guidePanel !== current;});
        document.querySelectorAll('[data-guide-step]').forEach(link=>{
            const id = link.dataset.guideStep, selected = id === current, done = state.read.includes(id);
            link.classList.toggle('is-current',selected);link.classList.toggle('is-read',done);
            if(selected)link.setAttribute('aria-current','step');else link.removeAttribute('aria-current');
            link.querySelector('i').hidden = !done;
            link.setAttribute('aria-label', (steps.indexOf(id)+1) + '，' + link.querySelector('strong').textContent + (done ? '，已读' : '，未读'));
        });
        $('guideProgressText').textContent = '已读 ' + count + ' / 6 步';
        $('guideProgressBar').setAttribute('aria-valuenow',String(count));
        $('guideProgressFill').style.width = (100*count/steps.length) + '%';
        $('guidePrevious').disabled = current === steps[0];
        $('guideNavigation').hidden = false;$('guideReset').hidden = false;
        $('guideComplete').hidden = count !== steps.length;
        $('guideReadNext').innerHTML = count === steps.length ? '返回工作台 <i class="fas fa-arrow-right" aria-hidden="true"></i>' : '这一步已了解，继续 <i class="fas fa-arrow-right" aria-hidden="true"></i>';
        if(focus) {
            const panel = $(current);
            panel.scrollIntoView({block:'start'});panel.focus({preventScroll:true});
            const link = document.querySelector('[data-guide-step="'+current+'"]');
            if(link)link.scrollIntoView({block:'nearest',inline:'nearest'});
        }
    }
    function go(id, push) {
        if(!steps.includes(id))return;
        current = id;state.last = id;save();
        if(location.hash !== '#'+id)history[push ? 'pushState' : 'replaceState'](null,'','#'+id);
        render(push);
    }
    async function context() {
        const outcomes = await Promise.allSettled([
            apiFetch('/api/brain/models/'), apiFetch('/api/workspace/home/')
        ]);
        if(outcomes[0].status === 'fulfilled') {
            const prefs=outcomes[0].value, provider=(prefs.providers || []).find(item=>item.id===prefs.default_provider);
            $('guideModelStatus').textContent = provider && provider.available
                ? '默认模型连接已填写：'+provider.name+' · '+provider.model+'。可以继续添加资料，实际调用结果以学习任务状态为准。'
                : '默认模型尚未填写 API Key。可以先保存和阅读资料，需要 AI 研读时再补充连接。';
        }
        const home = outcomes[1].status === 'fulfilled' ? outcomes[1].value : null;
        const recent = home && home.recent || [];
        const doc = recent.find(item=>item.status==='ready' && item.studied) || recent.find(item=>item.status==='ready');
        const urls = doc ? {
            study:'/library/'+doc.id+'/?tab=study', connections:'/library/'+doc.id+'/?tab=connections',
            ask:'/generate/?doc='+doc.id, review:doc.cards ? '/review/?document_id='+doc.id+'&practice=1' : '/review/',
            cards:'/library/'+doc.id+'/?tab=cards'
        } : {study:'/library/',connections:'/library/',ask:'/generate/',review:'/review/',cards:'/library/'};
        document.querySelectorAll('[data-guide-context-link]').forEach(link=>{
            link.href=urls[link.dataset.guideContextLink];
            if(doc)link.title='当前资料：'+doc.title;
            else if(['study','connections','cards'].includes(link.dataset.guideContextLink))link.textContent='先到知识库添加资料';
        });
        document.querySelectorAll('[data-guide-resource-status]').forEach(target=>{
            target.textContent = doc ? '可以使用知识库里的「'+doc.title+'」练习；也可以返回知识库选择自己的另一份资料。'
                : '知识库还没有可研读的资料。先添加一份文件或笔记，再从它的详情页开始学习。';
        });
    }
    function init() {
        state=read();banner();
        document.querySelectorAll('[data-guide-dismiss]').forEach(button=>button.addEventListener('click',()=>{state.dismissed=true;save();banner();}));
        if(!$('learningGuide'))return;
        current=fromHash();state.last=current;save();render(false);
        document.querySelectorAll('[data-guide-step],[data-guide-go]').forEach(link=>link.addEventListener('click',event=>{
            event.preventDefault();go(link.dataset.guideStep || link.dataset.guideGo,true);
        }));
        $('guidePrevious').addEventListener('click',()=>go(steps[Math.max(0,steps.indexOf(current)-1)],true));
        $('guideReadNext').addEventListener('click',()=>{
            if(state.read.length===steps.length){location.href='/';return;}
            if(!state.read.includes(current))state.read.push(current);save();
            const start=steps.indexOf(current), next=[...steps.slice(start+1),...steps.slice(0,start)].find(id=>!state.read.includes(id));
            if(next)go(next,true);
            else{render(false);$('guideComplete').scrollIntoView({block:'center'});}
        });
        $('guideReset').addEventListener('click',()=>{state={read:[],last:'models',dismissed:false};save();go('models',true);});
        window.addEventListener('popstate',()=>go(fromHash(),false));
        window.addEventListener('hashchange',()=>go(fromHash(),false));
        context().catch(()=>{ /* Static instructions and navigation remain available. */ });
    }
    document.addEventListener('DOMContentLoaded',init);
    window.addEventListener('storage',event=>{
        if(event.key===key || event.key===null){state=read();banner();if($('learningGuide'))render(false);}
    });
})();
