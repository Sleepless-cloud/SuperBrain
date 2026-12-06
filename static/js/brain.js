(function () {
    'use strict';
    const root = document.getElementById('superbrain');
    if (!root) return;
    const page = root.dataset.page;
    const $ = id => document.getElementById(id);
    const e = value => escapeHtml(String(value == null ? '' : value));
    const state = { prefs: null, paper: null, paperTab: 'overview', monitors: new Map(), docs: [], review: null };
    const labels = { queued: '等待执行', running: '执行中', completed: '已完成', failed: '需要重试',
        cancelled: '已停止', interrupted: '执行中断', budget_exceeded: '达到预算上限' };
    const kinds = { person: ['人物', 'fa-user'], concept: ['知识', 'fa-leaf'], event: ['片段', 'fa-bookmark'], paper: ['论文', 'fa-file-alt'] };
    const sections = { background: '背景与问题', architecture: '核心架构与组件', training: '训练流程', evaluation: '测试与评价流程',
        findings: '实验结果与证据', limitations: '适用边界与局限', future: '未来方向', identity: '这是谁', core: '核心内容',
        context: '遇见时的情境', history: '发表时的研究脉络', connections: '知识关联', confusions: '容易混淆的地方' };
    const status = value => '<span class="sb-status ' + e(value) + '">' + e(labels[value] || value || '待执行') + '</span>';
    const post = (url, data) => apiFetch(url, { method: 'POST', body: JSON.stringify(data) });
    const error = err => showNotification(err.message || '暂时无法完成，请重试', 'error');
    const loading = text => '<div class="ws-loading-state"><i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> ' + e(text || '正在读取…') + '</div>';
    const empty = (title, text) => '<div class="sb-empty"><span class="sb-empty-mark"><i class="far fa-bookmark"></i></span><h3>' + e(title) + '</h3><p>' + e(text) + '</p></div>';
    const isActive = task => ['running', 'queued'].includes(task.run.status);
    function busy(form, value) { form.querySelectorAll('button[type="submit"]').forEach(b => { b.disabled = value; b.setAttribute('aria-busy', String(value)); }); }
    function query(values) { const url = new URL(location.href); Object.entries(values).forEach(([k, v]) => v ? url.searchParams.set(k, v) : url.searchParams.delete(k)); history.replaceState(null, '', url); }
    function sourceLink(url, title, cls) { return '<a class="' + (cls || 'sb-link') + '" href="' + e(safeUrl(url)) + '" target="_blank" rel="noopener noreferrer">' + e(title) + ' <i class="fas fa-external-link-alt" aria-hidden="true"></i></a>'; }
    function safeUrl(value) { try { const u = new URL(value || '#', location.origin); return ['http:', 'https:'].includes(u.protocol) ? u.href : '#'; } catch (_) { return '#'; } }
    function math(target) {
        if (!window.renderMathInElement || !target) return;
        try { window.renderMathInElement(target, { throwOnError:false, trust:false, strict:'ignore', ignoredClasses:['sb-source-quote'],
            delimiters:[{left:'$$',right:'$$',display:true},{left:'\\[',right:'\\]',display:true},{left:'\\(',right:'\\)',display:false},{left:'$',right:'$',display:false}] }); } catch (_) { /* Keep readable source text. */ }
    }
    function metric(label, value, note, icon) { return '<div class="sb-metric"><span>' + e(label) + '</span><strong>' + e(value) + '</strong><small>' + e(note) + '</small><i class="fas ' + icon + '" aria-hidden="true"></i></div>'; }
    function statsHtml(stats) { return metric('已保存的遇见', stats.memories, '人物、知识、经历与论文', 'fa-bookmark') +
        metric('今天待回忆', stats.due, '按实际到期时间安排', 'fa-brain') +
        metric('最近 7 天回忆成功率', stats.recall_rate_7d == null ? '—' : stats.recall_rate_7d + '%',
            stats.reviews_7d ? stats.reviews_7d + ' 次主动评分 · 自评记得或熟练占比' : '完成回忆并评分后开始记录', 'fa-seedling') +
        metric('已建立回忆卡', stats.cards, '每次练习，留下一次真实记录', 'fa-layer-group'); }

    async function loadModels() {
        state.prefs = await apiFetch('/api/brain/models/');
        document.querySelectorAll('.sb-model-select').forEach(select => {
            const current = select.value || state.prefs.default_provider;
            select.innerHTML = state.prefs.providers.map(p => '<option value="' + e(p.id) + '">' + e(p.name + ' · ' + p.model + (p.available ? '' : '（未配置）')) + '</option>').join('');
            select.value = current;
        });
    }

    function miniTask(task) {
        const steps = Object.fromEntries(task.run.steps.map(s => [s.id, s]));
        const heading = task.run.status === 'completed' ? '协作已完成，学习内容已归档' : isActive(task) ? 'Agent 正在把材料变成可回忆的知识' : '协作暂未完成，原始材料已保存';
        return '<div class="sb-task-mini-head"><strong>' + heading + '</strong>' + status(task.run.status) + '</div>' +
            '<p class="sb-help">资料：' + (task.documents || []).map(d => e(d.title)).join('、') + '</p>' +
            '<div class="sb-mini-stages">' + task.run.plan.map(p => '<span class="' + e((steps[p.id] || {}).status || '') + '">' + e(p.label.split(' · ')[0]) + '</span>').join('') + '</div>' +
            (task.run.error.message ? '<p class="sb-error">' + e(task.run.error.message) + '</p>' : '') +
            '<a class="sb-link" href="/studio/?task=' + task.id + '">查看分工、证据与运行记录 <i class="fas fa-arrow-right"></i></a>';
    }
    function monitorTask(taskId, target, onUpdate, full) {
        const key = target.id;
        if (state.monitors.has(key)) clearTimeout(state.monitors.get(key));
        target.hidden = false;
        let stopped = false;
        async function tick() {
            try {
                const { task } = await apiFetch('/api/brain/tasks/' + taskId + '/');
                if (target.dataset.task && target.dataset.task !== String(taskId)) return;
                target.innerHTML = full ? runHtml(task) : miniTask(task);
                if (full) math(target);
                if (onUpdate) await onUpdate(task);
                if (isActive(task) && !stopped && target.dataset.task === String(taskId)) state.monitors.set(key, setTimeout(tick, 1800));
                else state.monitors.delete(key);
            } catch (err) {
                target.innerHTML = '<div class="sb-error">' + e(err.message) + '</div><button class="kb-btn kb-btn-secondary" data-monitor-retry="' + taskId + '">重新连接</button>';
                target.querySelector('[data-monitor-retry]').onclick = () => monitorTask(taskId, target, onUpdate, full);
            }
        }
        target.dataset.task = String(taskId);
        tick();
        return () => { stopped = true; clearTimeout(state.monitors.get(key)); };
    }

    async function home() {
        const data = await apiFetch('/api/brain/overview/');
        $('brainStats').innerHTML = statsHtml(data.stats);
        $('existingLibrary').innerHTML = '<span><i class="far fa-folder-open"></i> 你的知识库中已有 ' + data.stats.documents + ' 份资料，' + data.stats.papers + ' 篇进入论文研读室。</span><a class="sb-link" href="/studio/">从已有资料开始研学 <i class="fas fa-arrow-right"></i></a>';
        $('recentMemories').innerHTML = data.recent.length ? data.recent.map(m => '<a class="sb-encounter-row" href="/memories/?q=' + encodeURIComponent(m.title) + '"><span class="ws-icon"><i class="fas ' + (kinds[m.kind] || kinds.concept)[1] + '"></i></span><div><strong>' + e(m.title) + '</strong><p>' + e(m.context || m.excerpt) + '</p></div><time>' + e(m.date) + '</time></a>').join('') :
            empty('从一次遇见开始', '留住一段你不想忘记的内容，写下它是从哪里来的。');
        $('recentTasks').innerHTML = data.tasks.length ? data.tasks.map(t => '<a class="sb-task-row" href="/studio/?task=' + t.id + '"><strong>' + e(t.goal) + '</strong>' + status(t.run.status) + '<small>第 ' + t.attempt + ' 次执行</small></a>').join('') : '<p class="sb-help">保存第一段记忆或上传一篇论文后，团队会在这里留下真实的协作记录。</p>';
    }

    function memoryHtml(m) {
        const [label, icon] = kinds[m.kind] || kinds.concept;
        const cues = [...new Set([...(m.cues || []), ...(m.structured.cues || [])])].slice(0, 8);
        return '<article class="sb-memory-card"><div class="sb-memory-card-head"><span class="ws-icon mint"><i class="fas ' + icon + '"></i></span><span class="sb-tag">' + label + '</span><time>' + e(m.date) + '</time></div><h2>' + e(m.title) + '</h2><p>' + e(m.excerpt) + '</p>' +
            (m.context ? '<div class="sb-memory-context"><i class="far fa-clock"></i>' + e(m.context) + '</div>' : '') +
            '<div>' + cues.map(c => '<span class="sb-tag">' + e(c) + '</span>').join('') + '</div>' +
            (m.matches && m.matches.length ? '<p class="sb-memory-match">找回线索：' + m.matches.map(x => e(x.field + ' · ' + x.terms.join('、'))).join('；') + '</p>' : '') +
            '<details data-memory-detail="' + m.id + '"><summary>展开原始记录与回忆题</summary><div class="sb-memory-expanded"></div></details>' +
            '<footer><a class="sb-link" href="' + e(m.url) + '">打开原文</a>' + (m.source_url ? sourceLink(m.source_url, '回到来源') : '') +
            (m.structured.card_ids && m.structured.card_ids.length ? '<a class="sb-link" href="/review/?document_id=' + m.document_id + '">练习回忆</a>' : '<button class="ws-icon-button" type="button" data-encode="' + m.document_id + '" title="建立记忆线索与回忆题" aria-label="建立记忆"><i class="fas fa-brain"></i></button>') +
            '</footer><div id="memoryTask' + m.document_id + '" class="sb-task-mini" hidden></div></article>';
    }
    async function loadMemories() {
        const input = $('memorySearch').elements.q;
        const params = new URLSearchParams({ q: input.value.trim(), kind: $('memoryKind').value, since: $('memorySince').value, until: $('memoryUntil').value });
        query(Object.fromEntries(params));
        const signature = params.toString();
        $('memoryResults').dataset.query = signature;
        $('memoryResults').innerHTML = loading('沿着线索找回记录…');
        const data = await apiFetch('/api/brain/memories/?' + params);
        if ($('memoryResults').dataset.query !== signature) return;
        $('memoryCount').textContent = data.memories.length + ' 条记录';
        $('memoryResults').innerHTML = data.memories.length ? data.memories.map(memoryHtml).join('') : empty('暂时没找到这段记忆', '换一个人名、来源、当时的情境或时间范围，也可以先把原始内容收进来。');
        $('memoryResults').querySelectorAll('[data-memory-detail]').forEach(details => details.addEventListener('toggle', async () => {
            if (!details.open || details.dataset.loaded) return;
            const target = details.querySelector('.sb-memory-expanded');
            target.innerHTML = loading();
            try {
                const { memory } = await apiFetch('/api/brain/memories/' + details.dataset.memoryDetail + '/');
                target.innerHTML = '<pre>' + e(memory.text) + '</pre>' + (memory.cards.length ? '<h3 class="sb-result-title">已保存的回忆题</h3>' + memory.cards.map(c => '<details class="sb-source-quote"><summary>' + e(c.front) + '</summary><blockquote>' + e(c.back) + '</blockquote></details>').join('') : '<p class="sb-help">原文已保存，还没有建立回忆题。</p>');
                details.dataset.loaded = 'true';
            } catch (err) { target.textContent = err.message; }
        }));
    }
    async function memories() {
        const params = new URLSearchParams(location.search);
        ['q', 'kind', 'since', 'until'].forEach(k => { const input = k === 'q' ? $('memorySearch').elements.q : $({kind:'memoryKind',since:'memorySince',until:'memoryUntil'}[k]); input.value = params.get(k) || ''; });
        const today = new Date(); $('captureForm').elements.encountered_at.value = today.getFullYear() + '-' + String(today.getMonth()+1).padStart(2,'0') + '-' + String(today.getDate()).padStart(2,'0');
        $('memorySearch').addEventListener('submit', ev => { ev.preventDefault(); loadMemories().catch(error); });
        ['memoryKind', 'memorySince', 'memoryUntil'].forEach(id => $(id).addEventListener('change', () => loadMemories().catch(error)));
        $('captureForm').addEventListener('submit', async ev => {
            ev.preventDefault(); const form = ev.currentTarget;
            const data = Object.fromEntries(new FormData(form)); data.build_memory = form.elements.build_memory.checked;
            busy(form, true);
            try {
                const result = await post('/api/brain/capture/', data);
                showNotification(result.created ? '原始内容和遇见时的情境已保存' : '这段原文已经保存过，已找到原记录', 'success');
                form.elements.text.value = ''; form.elements.title.value = '';
                if (result.task) monitorTask(result.task.id, $('captureProgress'), async t => { if (!isActive(t)) await loadMemories(); });
                await loadMemories();
            } catch (err) { error(err); } finally { busy(form, false); }
        });
        $('memoryResults').addEventListener('click', async ev => {
            const btn = ev.target.closest('[data-encode]'); if (!btn) return;
            btn.disabled = true;
            try { const { task } = await post('/api/brain/tasks/create/', { kind:'encode', document_ids:[Number(btn.dataset.encode)] }); monitorTask(task.id, $('memoryTask' + btn.dataset.encode)); }
            catch (err) { error(err); btn.disabled = false; }
        });
        $('vaultFiles').addEventListener('change', async ev => {
            const files = [...ev.target.files]; if (!files.length) return;
            if (files.length > 200) { error(new Error('每次最多导入 200 个 Markdown 文件')); return; }
            ev.target.disabled = true; let saved = 0, failed = 0;
            for (let i = 0; i < files.length; i++) {
                $('vaultImportStatus').textContent = '正在导入 ' + (i + 1) + ' / ' + files.length + '，已保存 ' + saved + ' 份';
                try {
                    const text = await files[i].text();
                    await post('/api/brain/capture/', { title:files[i].name.replace(/\.markdown$|\.md$/i, ''), text,
                        context:'从 Obsidian / Markdown 导入：' + (files[i].webkitRelativePath || files[i].name), cues:['Obsidian',files[i].name.slice(0,100)], build_memory:false });
                    saved++;
                } catch (_) { failed++; }
            }
            $('vaultImportStatus').textContent = '完成：保存 ' + saved + ' 份，失败 ' + failed + ' 份。选择重要记录后，可单独建立回忆题。';
            ev.target.value = ''; ev.target.disabled = false; await loadMemories();
        });
        await loadMemories();
    }

    function claimHtml(item, flow) {
        return '<article class="sb-claim"><h4' + (flow ? ' data-order="' + e(item.order || '') + '"' : '') + '>' + e(item.title) + '</h4><p>' + e(item.text) + '</p>' + quoteHtml(item) + '</article>';
    }
    function quoteHtml(item) {
        return '<details class="sb-source-quote"><summary>核对原文' + (item.page ? ' · 第 ' + item.page + ' 页' : '') + '<span class="sb-source-id">' + e(item.source_id || '') + '</span></summary><blockquote>' + e(item.quote || '这张旧卡片没有保存原句快照，请打开原文核对。') + '</blockquote>' + sourceLink(item.url || '/documents/?doc=' + item.document_id, '打开来源') + '</details>';
    }
    function claimsBySection(claims, keys, flow) {
        return keys.map(key => { const items = claims.filter(c => c.section === key).sort((a,b) => (a.order || 0) - (b.order || 0)); return '<section class="sb-paper-section"><h3>' + e(sections[key] || key) + '</h3>' + (items.length ? '<div class="' + (flow ? 'sb-flow' : '') + '">' + items.map(i => claimHtml(i, flow)).join('') + '</div>' : '<p class="sb-help">当前已分析原文中，没有找到通过核查的明确说明。</p>') + '</section>'; }).join('');
    }
    async function loadPapers() {
        const data = await apiFetch('/api/brain/papers/');
        $('paperShelf').innerHTML = data.papers.length ? data.papers.map(p => '<button type="button" class="' + (state.paper && p.document_id === state.paper.document_id ? 'active' : '') + '" data-paper="' + p.document_id + '"><strong>' + e(p.title) + '</strong><small>' + e(p.ready ? '已完成协作研读' : p.page_count ? '已提取原始图表' : '等待提取') + ' · ' + p.page_count + ' 页</small></button>').join('') : '<p class="sb-help">第一篇论文会在这里安放。</p>';
        $('existingPdfs').innerHTML = data.available_documents.length ? data.available_documents.map(d => '<option value="' + d.id + '">' + e(d.title) + '</option>').join('') : '<option value="">没有尚未接入的 PDF</option>';
        return data.papers;
    }
    async function loadPaper(docId) {
        const { paper, task } = await apiFetch('/api/brain/papers/' + docId + '/');
        if (state.paper && state.paper.document_id !== Number(docId)) return;
        state.paper = paper; query({ paper:docId }); renderPaper();
        $('paperShelf').querySelectorAll('[data-paper]').forEach(b => b.classList.toggle('active', Number(b.dataset.paper) === Number(docId)));
        const target = $('paperProgress');
        if (task && target.dataset.task !== String(task.id)) watchPaperTask(task, Number(docId));
        else if (!task) {
            clearTimeout(state.monitors.get(target.id)); state.monitors.delete(target.id);
            target.dataset.task = ''; target.hidden = true; query({task:null});
        }
    }
    function renderPaper() {
        const p = state.paper, dossier = p.dossier || {};
        const tabs = { overview:'读懂这篇', pipeline:'方法与流程', figures:'图表与数据', history:'发表时的脉络', source:'原始页图' };
        $('paperDetail').innerHTML = '<header class="sb-paper-heading"><span class="sb-overline">EVIDENCE BEFORE CONCLUSIONS</span><h2>' + e(p.title) + '</h2><div class="ws-action-row">' +
            sourceLink(p.pdf_url, '打开 PDF') + '<a class="sb-link" href="/review/?document_id=' + p.document_id + '">复习核心组件</a>' + (dossier.run_id ? '<a class="sb-link" href="/studio/?run=' + e(dossier.run_id) + '">查看 Agent 交接</a>' : '<button class="kb-btn kb-btn-secondary btn-sm" type="button" data-reanalyze-paper="' + p.document_id + '">启动 / 重新研读</button>') + '</div></header>' +
            '<nav class="sb-paper-tabs" aria-label="论文阅读视角">' + Object.entries(tabs).map(([k, v]) => '<button type="button" data-paper-tab="' + k + '" class="' + (k === state.paperTab ? 'active' : '') + '" aria-pressed="' + (k === state.paperTab) + '">' + v + '</button>').join('') + '</nav><div class="sb-paper-body" id="paperBody"></div>';
        const claims = dossier.claims || []; let html = '';
        if (p.extraction.warnings && p.extraction.warnings.length) html += '<div class="sb-paper-notice">' + p.extraction.warnings.map(e).join('<br>') + '</div>';
        if (dossier.coverage && dossier.coverage.sampled) html += '<p class="sb-paper-notice">材料超过模型上下文预算，本轮跨页采样分析。未选中的段落不属于结论依据。</p>';
        if (state.paperTab === 'overview') {
            html += dossier.claims ? claimsBySection(claims, ['background','findings','limitations','future']) : empty('先提取，再共同理解', '原文与页图会先保存。分析进行中时可查看协作进度；失败后可在任务台继续。');
            if (dossier.card_ids) html += '<p class="sb-help">已保存 ' + dossier.card_ids.length + ' 道通过核查的回忆题。' + '<a class="sb-link" href="/review/?document_id=' + p.document_id + '">现在试着讲一遍 <i class="fas fa-arrow-right"></i></a></p>';
        } else if (state.paperTab === 'pipeline') {
            html += '<p class="sb-timeline-label">以下组件和步骤来自原文；训练、测试分别呈现。每个节点均可展开对应依据。</p>' + claimsBySection(claims,['architecture','training','evaluation'],true);
        } else if (state.paperTab === 'history') {
            html += '<p class="sb-timeline-label">' + e(dossier.history_scope || '以这篇论文的背景、Related Work 与 References 为视角，避免混入发表后的知识；不代表当时领域的完整综述。') + '</p>';
            const items = claims.filter(c => c.section === 'history').sort((a,b) => (a.year || 9999) - (b.year || 9999));
            html += items.length ? items.map(c => claimHtml({...c,title:(c.year ? c.year + ' · ' : '') + c.title})).join('') : empty('还没有可核对的历史脉络', '需要从论文的相关工作与引用中找到明确依据，才会在这里呈现。');
        } else if (state.paperTab === 'figures') {
            html += '<p class="sb-timeline-label">图表来自 PDF。图题附近的自动裁剪是候选区域，可点“整页核对”查看完整布局；表格单元格直接提取，导出前请对照原图。</p>';
            html += p.assets.length ? '<div class="sb-figure-grid">' + p.assets.map(a => '<figure class="sb-figure"><button type="button" data-image="' + e(a.image) + '" data-caption="' + e(a.caption) + '"><img src="' + e(a.image) + '" alt="' + e(a.caption) + '" loading="lazy"></button><figcaption>' + e(a.caption) + '</figcaption><footer><span>第 ' + a.page + ' 页 · ' + (a.type === 'table' ? '单元格提取' : '候选裁剪') + '</span><button type="button" class="sb-link" data-image="' + e(a.page_image) + '" data-caption="第 ' + a.page + ' 页原文">整页核对</button></footer>' +
                (a.rows ? '<details><summary>查看表格数据 / CSV</summary><div class="sb-table-wrap"><table><tbody>' + a.rows.map(row => '<tr>' + row.map(cell => '<td>' + e(cell) + '</td>').join('') + '</tr>').join('') + '</tbody></table></div><a class="sb-link" href="/api/brain/papers/' + p.document_id + '/tables/' + e(a.id) + '/">下载 CSV</a></details>' : '') + '</figure>').join('') + '</div>' : empty('没有识别到图表区域', '可以切换到原始页图查看。没有识别到图题或线条表格时，不会生成替代图表。');
        } else {
            html += p.pages.length ? '<div class="sb-pages-grid">' + p.pages.map(pg => '<button type="button" data-image="' + e(pg.image) + '" data-caption="第 ' + pg.number + ' 页原文"><img src="' + e(pg.image) + '" alt="第 ' + pg.number + ' 页" loading="lazy">第 ' + pg.number + ' 页</button>').join('') + '</div>' : empty('原始页图尚未就绪', '取证阶段会从 PDF 保存每一页的页面图片。');
        }
        $('paperBody').innerHTML = html;
        math($('paperBody'));
    }
    function watchPaperTask(task, docId) {
        if (!(task.documents || []).some(d => d.id === Number(docId))) return;
        query({ task:task.id, paper:docId }); let last = '';
        monitorTask(task.id, $('paperProgress'), async t => {
            const sig = t.run.status + t.run.steps.map(s => s.id + s.status).join('');
            if (sig !== last) { last = sig; if (state.paper && state.paper.document_id === docId) await loadPaper(docId); await loadPapers(); }
        });
    }
    async function papers() {
        $('paperFile').addEventListener('change', ev => { $('paperFileName').textContent = ev.target.files[0] ? ev.target.files[0].name : '选择 PDF 论文'; });
        $('paperUploadForm').addEventListener('submit', async ev => {
            ev.preventDefault(); const form = ev.currentTarget; if (!$('paperFile').files.length) { error(new Error('请先选择一份 PDF 论文')); return; } const fd = new FormData(form); busy(form,true);
            try { const data = await apiFetch('/api/brain/papers/upload/', {method:'POST',body:fd}); state.paper = {document_id:data.paper.document_id}; state.paperTab='overview'; await loadPapers(); await loadPaper(data.paper.document_id); }
            catch (err) { error(err); } finally { busy(form,false); }
        });
        $('paperAdoptForm').addEventListener('submit', async ev => {
            ev.preventDefault(); const form=ev.currentTarget; busy(form,true);
            try { const data=await post('/api/brain/papers/adopt/',{document_id:Number(form.elements.document_id.value),goal:$('paperUploadForm').elements.goal.value,provider:$('paperUploadForm').elements.provider.value}); state.paper={document_id:data.paper.document_id}; await loadPapers(); await loadPaper(data.paper.document_id); }
            catch(err){error(err);}finally{busy(form,false);}
        });
        $('paperShelf').addEventListener('click',ev=>{ const btn=ev.target.closest('[data-paper]'); if(btn){state.paper={document_id:Number(btn.dataset.paper)};loadPaper(btn.dataset.paper).catch(error);} });
        $('paperDetail').addEventListener('click',async ev=>{
            const tab=ev.target.closest('[data-paper-tab]'); if(tab){state.paperTab=tab.dataset.paperTab;renderPaper();}
            const btn=ev.target.closest('[data-reanalyze-paper]'); if(btn){btn.disabled=true;try{const {task}=await post('/api/brain/tasks/create/',{kind:'paper',document_ids:[Number(btn.dataset.reanalyzePaper)]});watchPaperTask(task,Number(btn.dataset.reanalyzePaper));}catch(err){error(err);btn.disabled=false;}}
        });
        const shelf=await loadPapers(), params=new URLSearchParams(location.search), selected=Number(params.get('paper')) || (shelf[0] && shelf[0].document_id);
        if(selected){state.paper={document_id:selected};await loadPaper(selected);}
        if(params.get('task') && selected){const {task}=await apiFetch('/api/brain/tasks/'+Number(params.get('task'))+'/');if((task.documents || []).some(d=>d.id===selected))watchPaperTask(task,selected);}
    }

    function runHtml(task) {
        const run=task.run, steps=Object.fromEntries(run.steps.map(s=>[s.id,s])), metrics=run.metrics || {}, calls=(run.trace || {}).model_calls || [];
        let tokens = metrics.usage_reported_calls ? Number(metrics.prompt_tokens || 0)+Number(metrics.completion_tokens || 0) : '—';
        let html='<div class="ws-panel sb-run-panel"><header class="sb-run-heading"><div><span class="sb-overline">COLLABORATION #' + task.id + '</span><h2>'+e(task.goal)+'</h2><p>第 '+task.attempt+' 次执行 · '+e(run.run_id.slice(0,8))+'</p></div><div class="ws-action-row">'+status(run.status)+(isActive(task)?'<button class="kb-btn kb-btn-secondary btn-sm" type="button" data-cancel-task="'+e(run.run_id)+'">停止</button>':['failed','interrupted','cancelled','budget_exceeded'].includes(run.status)?'<button type="button" class="kb-btn kb-btn-primary btn-sm" data-retry-task="'+task.id+'">从已完成阶段继续</button>':'')+'</div></header>';
        html+='<p class="sb-run-note">资料：'+(task.documents || []).map(d=>'<a class="sb-link" href="'+(task.kind==='paper'?'/papers/?paper=':'/documents/?doc=')+d.id+'">'+e(d.title)+'</a>').join('、')+'</p>';
        if(run.error.message)html+='<div class="sb-error">'+e(run.error.message)+'</div>';
        html+='<div class="sb-run-metrics"><div><small>累计模型调用</small><strong>'+e(metrics.total_llm_calls == null ? metrics.llm_calls || 0 : metrics.total_llm_calls)+'</strong></div><div><small>本轮上报 Token</small><strong>'+e(tokens)+'</strong></div><div><small>本轮耗时</small><strong>'+((metrics.elapsed_ms || 0)/1000).toFixed(1)+' s</strong></div></div><p class="sb-run-note">结构师与关联师并行工作，核查员读取两者产物。原文引用先做程序定位检查，再交给模型核查语义；回忆题另做一次核查。模型核查仍需要你对照原文。</p><div class="sb-run-graph">';
        const plans=[...run.plan,...run.steps.filter(s=>!run.plan.some(p=>p.id===s.id)).map(s=>({id:s.id,label:s.label,role:s.role,depends_on:s.depends_on}))];
        plans.forEach(p=>{const s=steps[p.id] || {}, elapsed=s.elapsed_ms != null ? (s.elapsed_ms/1000).toFixed(1)+' 秒' : s.status==='running' && s.started_at ? Math.max(0,(Date.now()-new Date(s.started_at).getTime())/1000).toFixed(1)+' 秒' : '';
            html+='<article class="sb-run-node '+e(s.status || '')+' '+(['reader','researcher'].includes(p.id)?'':'wide')+'"><div class="sb-run-node-header"><strong>'+e(p.label)+'</strong>'+status(s.status || '待执行')+'</div><small>接收：'+e((p.depends_on || []).join('、') || '用户材料与目标')+'</small><small>'+e(s.model ? s.provider+' / '+s.model : p.role==='tool'?'本地工具 · 不调用模型':'等待分配模型')+(elapsed?' · '+elapsed:'')+'</small>'+(s.error?'<p class="sb-error">'+e(s.error.message)+'</p>':'')+(s.artifact?'<details><summary>查看交接产物</summary><pre>'+e(JSON.stringify(s.artifact,null,2))+'</pre></details>':'')+'</article>';
        });
        html+='</div>';
        if(task.result.claims){html+='<h3 class="sb-result-title">最终保留的学习结论</h3>'+task.result.claims.map(c=>claimHtml(c)).join('')+'<p class="sb-run-note">核查后保留 '+task.result.claims.length+' 项结论，移除 '+(task.result.rejected_count || 0)+' 项；保存 '+(task.result.card_ids || []).length+' 道回忆题。这里是核查过程计数，不代表事实准确率。</p><a class="kb-btn kb-btn-primary" href="/review/?document_id='+(run.document_ids[0] || '')+'">练习主动回忆</a>';}
        html+='<details class="sb-source-quote"><summary>模型调用明细与用量</summary><div class="sb-table-wrap"><table><thead><tr><td>角色 / 阶段</td><td>提供商 / 模型</td><td>状态</td><td>输入 / 输出 Token</td><td>耗时</td></tr></thead><tbody>'+calls.map(c=>'<tr><td>'+e(c.step_id)+'</td><td>'+e(c.provider+' / '+c.model)+'</td><td>'+e(c.status)+'</td><td>'+e(c.prompt_tokens == null?'未上报':c.prompt_tokens)+' / '+e(c.completion_tokens == null?'未上报':c.completion_tokens)+'</td><td>'+e(c.elapsed_ms == null?'—':c.elapsed_ms+' ms')+'</td></tr>').join('')+'</tbody></table></div></details></div>';
        return html;
    }
    async function loadTaskList() {
        const {tasks}=await apiFetch('/api/brain/tasks/');
        $('taskList').innerHTML=tasks.length?tasks.map(t=>'<button type="button" data-task="'+t.id+'"><strong>'+e(t.goal)+'</strong><small>'+e(labels[t.run.status] || t.run.status)+' · '+e(t.kind)+' · #'+t.id+'</small></button>').join(''):'<p class="sb-help">保存片段、研读论文或启动协作后，会在这里留下记录。</p>';
        return tasks;
    }
    async function studio() {
        const catalog=await apiFetch('/api/brain/documents/');state.docs=catalog.documents;
        function renderDocs(){const term=$('teamDocFilter').value.toLowerCase(), selected=[...$('teamDocuments').selectedOptions].map(o=>o.value);$('teamDocuments').innerHTML=state.docs.filter(d=>d.title.toLowerCase().includes(term)).map(d=>'<option value="'+d.id+'" '+(selected.includes(String(d.id))?'selected':'')+'>'+e(d.title)+'</option>').join('');}
        renderDocs();$('teamDocFilter').addEventListener('input',renderDocs);
        const params=new URLSearchParams(location.search);
        if(params.get('goal'))$('teamForm').elements.goal.value=params.get('goal');
        if(params.get('doc'))[...$('teamDocuments').options].forEach(o=>{o.selected=o.value===params.get('doc');});
        function selectTask(id){query({task:id,run:''});monitorTask(id,$('teamDetail'),async t=>{if(!isActive(t))await loadTaskList();},true);}
        $('teamForm').addEventListener('submit',async ev=>{ev.preventDefault();const form=ev.currentTarget,ids=[...form.elements.document_ids.selectedOptions].map(o=>Number(o.value));if(ids.length>5){error(new Error('最多选择 5 篇资料'));return;}busy(form,true);try{const {task}=await post('/api/brain/tasks/create/',{kind:'study',goal:form.elements.goal.value,document_ids:ids,provider:form.elements.provider.value});await loadTaskList();selectTask(task.id);}catch(err){error(err);}finally{busy(form,false);}});
        $('taskList').addEventListener('click',ev=>{const b=ev.target.closest('[data-task]');if(b)selectTask(Number(b.dataset.task));});
        $('teamDetail').addEventListener('click',async ev=>{
            const retry=ev.target.closest('[data-retry-task]'),cancel=ev.target.closest('[data-cancel-task]');
            try{if(retry){retry.disabled=true;await post('/api/brain/tasks/'+retry.dataset.retryTask+'/retry/',{});selectTask(Number(retry.dataset.retryTask));}if(cancel){cancel.disabled=true;await post('/api/agent/runs/'+cancel.dataset.cancelTask+'/cancel/',{});cancel.textContent='正在停止…';}}
            catch(err){error(err);if(retry)retry.disabled=false;if(cancel)cancel.disabled=false;}
        });
        const tasks=await loadTaskList();let selected=Number(params.get('task'));
        if(!selected&&params.get('run'))selected=(tasks.find(t=>t.run.run_id===params.get('run')) || {}).id;
        if(!selected&&tasks.length)selected=tasks[0].id;
        if(selected)selectTask(selected);
    }

    async function review() {
        const params=new URLSearchParams(location.search),doc=params.get('document_id');
        const data=await apiFetch('/api/brain/review/due/'+(doc?'?document_id='+encodeURIComponent(doc)+(params.get('practice')==='1'?'&practice=1':''):''));
        if(doc){
            const {resource}=await apiFetch('/api/workspace/resources/'+Number(doc)+'/');
            $('reviewStats').innerHTML='<div class="uw-review-origin"><span>当前资料：'+e(resource.title)+'</span><a href="/library/'+Number(doc)+'/?tab=cards"><i class="fas fa-arrow-left"></i> 返回这份资料</a></div>';
            $('reviewStats').style.display='block';
        }else{
            $('reviewStats').classList.add('uw-review-metrics');
            $('reviewStats').innerHTML=metric('今天待回忆',data.stats.due,'围绕实际到期的知识安排','fa-redo')+metric('已积累回忆卡',data.stats.cards,'每张卡保留对应原文','fa-layer-group')+metric('最近 7 天回忆成功率',data.stats.recall_rate_7d==null?'—':data.stats.recall_rate_7d+'%',data.stats.reviews_7d?data.stats.reviews_7d+' 次显式评分 · 用户自评':'完成练习并评分后开始记录','fa-seedling');
        }
        state.review={cards:data.cards,index:0,answered:0,success:0,document:doc};renderReview();
    }
    function renderReview() {
        const r=state.review,card=r.cards[r.index],shell=$('reviewShell');
        if(!card){shell.innerHTML=empty(r.answered?'这一轮回忆已完成':'这份计划暂时没有待复习内容',r.answered?'你完成了 '+r.answered+' 次回忆，其中 '+r.success+' 次自评为记得或熟练。下一次练习已按你的评分安排。':'可以继续阅读原始资料，或选择另一份知识进行练习。')+'<div class="ws-action-row" style="justify-content:center"><a class="kb-btn kb-btn-primary" href="'+(r.document?'/library/'+Number(r.document)+'/?tab=cards':'/library/')+'">'+(r.document?'返回这份资料':'回到知识库')+'</a><button class="kb-btn kb-btn-secondary" data-uw-capture="note">记下新的理解</button></div>';return;}
        const attemptId=crypto.randomUUID(),started=Date.now();let hint=0;
        shell.innerHTML='<div class="sb-review-topline"><span>本轮 '+(r.index+1)+' / '+r.cards.length+' · '+e(card.document_title)+'</span><div class="sb-review-progress"><span style="width:'+(100*r.index/r.cards.length)+'%"></span></div></div><div class="sb-review-question"><span class="sb-tag">'+e(card.concept)+'</span><h2>'+e(card.front)+'</h2>'+(card.context?'<p>'+e(card.encountered_at)+' · '+e(card.context)+'</p>':'')+'</div><label class="sr-only" for="recallAnswer">写下你的回忆</label><textarea id="recallAnswer" class="sb-review-answer-input" maxlength="6000" placeholder="先别翻原文。用自己的话写下你还记得的内容，也可以先在脑海里讲一遍。"></textarea><div class="sb-review-actions"><button class="kb-btn kb-btn-secondary" type="button" id="recallHint"><i class="far fa-lightbulb"></i> 给一点线索</button><button class="kb-btn kb-btn-secondary" type="button" id="recallFeedback"><i class="far fa-comment-dots"></i> 请教练看我的回答</button><button class="kb-btn kb-btn-primary" type="button" id="revealRecall">对照答案</button></div><div id="recallHintBox" class="sb-hint" hidden></div><div id="recallFeedbackBox" class="sb-feedback" hidden></div><div id="recallRevealed" hidden><div class="sb-revealed"><h3>参考答案</h3><p>'+e(card.back)+'</p>'+quoteHtml({...card.provenance,url:'/documents/?doc='+card.document_id,document_id:card.document_id})+'</div><span class="sb-rating-label">根据你对照答案前的回忆状态，安排下一次练习</span><div class="sb-ratings"><button type="button" data-rating="again">忘记了 · 10 分钟后</button><button type="button" data-rating="hard">想得吃力</button><button type="button" data-rating="good">能说清楚</button><button type="button" data-rating="easy">很熟练</button></div></div>';
        math(shell);
        $('recallHint').onclick=()=>{const hints=card.hints || [];$('recallHintBox').hidden=false;$('recallHintBox').textContent='线索 '+(hint+1)+'：'+(hints[hint] || '回到遇见这段内容的情境，再想一想。');hint++;if(hint>=hints.length)$('recallHint').disabled=true;};
        $('revealRecall').onclick=()=>{$('recallRevealed').hidden=false;$('revealRecall').disabled=true;};
        $('recallFeedback').onclick=async()=>{const btn=$('recallFeedback');btn.disabled=true;$('recallFeedbackBox').hidden=false;$('recallFeedbackBox').innerHTML=loading('教练正在对照问题、回答与原文…');try{const {feedback}=await post('/api/brain/review/feedback/',{card_id:card.id,answer:$('recallAnswer').value});const names={correct_points:'你已经想起的',missing_points:'可以再补充的',corrections:'需要调整的'};$('recallFeedbackBox').innerHTML=Object.entries(names).map(([key,title])=>Array.isArray(feedback[key])&&feedback[key].length?'<h3>'+title+'</h3><ul>'+feedback[key].map(v=>'<li>'+e(v)+'</li>').join('')+'</ul>':'').join('')+'<p>'+e(feedback.hint || '')+'</p><p class="sb-help">教练反馈用于对照，下一次练习仍由你的主动评分决定。</p>';}catch(err){$('recallFeedbackBox').textContent=err.message;}finally{btn.disabled=false;}};
        shell.querySelectorAll('[data-rating]').forEach(btn=>btn.onclick=async()=>{shell.querySelectorAll('[data-rating]').forEach(b=>b.disabled=true);try{await post('/api/brain/review/submit/',{card_id:card.id,attempt_id:attemptId,rating:btn.dataset.rating,answer:$('recallAnswer').value,elapsed_ms:Date.now()-started});r.answered++;if(['good','easy'].includes(btn.dataset.rating))r.success++;r.index++;renderReview();}catch(err){error(err);shell.querySelectorAll('[data-rating]').forEach(b=>b.disabled=false);}});
    }

    function showProvider(id) {
        const p=state.prefs.providers.find(p=>p.id===id),form=$('modelForm');if(!p)return;
        form.elements.provider.value=p.id;form.elements.model.value=p.model;form.elements.api_base.value=p.api_base;form.elements.api_key.value='';form.elements.supports_thinking.checked=p.supports_thinking;form.elements.omit_temperature.checked=p.omit_temperature;form.elements.reasoning_effort.value=p.reasoning_effort || '';form.elements.make_default.checked=p.is_default;
        $('modelKeyState').textContent=p.available?'已配置 · 不会回显密钥':'尚未配置';
        $('providerTabs').querySelectorAll('button').forEach(b=>b.classList.toggle('active',b.dataset.provider===id));
    }
    function renderModels(selected) {
        $('providerTabs').innerHTML=state.prefs.providers.map(p=>'<button type="button" class="'+(p.available?'available':'')+'" data-provider="'+e(p.id)+'">'+e(p.name)+(p.is_default?' · 默认':'')+'<i class="sb-provider-dot" aria-hidden="true"></i></button>').join('');
        $('roleBindings').innerHTML=Object.entries(state.prefs.roles).map(([role,cfg])=>'<label class="sb-field">'+e(cfg.label)+'<select name="'+e(role)+'"><option value="">沿用任务选择 / 默认模型</option>'+state.prefs.providers.map(p=>'<option value="'+e(p.id)+'" '+(cfg.provider===p.id?'selected':'')+'>'+e(p.name+' · '+p.model+(p.available?'':'（未配置）'))+'</option>').join('')+'</select></label>').join('');
        showProvider(selected || state.prefs.default_provider);
    }
    async function models() {
        renderModels();$('providerTabs').onclick=ev=>{const b=ev.target.closest('[data-provider]');if(b)showProvider(b.dataset.provider);};
        $('modelForm').addEventListener('submit',async ev=>{ev.preventDefault();const form=ev.currentTarget,data=Object.fromEntries(new FormData(form));data.supports_thinking=form.elements.supports_thinking.checked;data.omit_temperature=form.elements.omit_temperature.checked;if(form.elements.make_default.checked)data.default_provider=data.provider;delete data.make_default;busy(form,true);try{state.prefs=await post('/api/brain/models/save/',data);renderModels(data.provider);showNotification('模型连接配置已保存，新请求立即使用新配置','success');}catch(err){error(err);}finally{busy(form,false);}});
        $('roleForm').addEventListener('submit',async ev=>{ev.preventDefault();const form=ev.currentTarget;busy(form,true);try{state.prefs=await post('/api/brain/models/save/',{roles:Object.fromEntries(new FormData(form))});showNotification('角色模型分配已保存，下一次协作任务生效','success');}catch(err){error(err);}finally{busy(form,false);}});
    }
    root.addEventListener('click',ev=>{const btn=ev.target.closest('[data-image]');if(!btn)return;const dialog=$('brainImageDialog');$('brainFullImage').src=safeUrl(btn.dataset.image);$('brainImageCaption').textContent=btn.dataset.caption || '';$('brainFullImage').alt=btn.dataset.caption || '论文原始图表';if(!dialog.open)dialog.showModal();});
    $('closeBrainImage').onclick=()=>$('brainImageDialog').close();
    $('brainImageDialog').addEventListener('click',ev=>{if(ev.target===$('brainImageDialog'))$('brainImageDialog').close();});
    (async()=>{try{await loadModels();await ({home,memories,papers,review,studio,models}[page] || home)();}catch(err){error(err);const target={home:'brainStats',memories:'memoryResults',papers:'paperShelf',review:'reviewShell',studio:'teamDetail',models:'providerTabs'}[page];if($(target))$(target).innerHTML='<div class="sb-error">'+e(err.message)+'</div>';}})();
})();
