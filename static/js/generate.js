(function() {
    'use strict';

    var allDocs = [];
    var contextDocs = [];
    var pinnedDocs = [];
    var initialSourceId = Number(new URLSearchParams(location.search).get('doc')) || null;
    var quickMode = '';
    var questionType = 'choice';
    var sending = false;
    var restoring = false;
    var mode = 'auto';
    var thinking = false;
    var activeRequest = null;
    var stickToBottom = true;
    var STORAGE_KEY = 'kb_generate_chat' + (initialSourceId ? '_doc_' + initialSourceId : '');

    var chatMessages = document.getElementById('chatMessages');
    var chatInput = document.getElementById('chatInput');
    var mentionMenu = document.getElementById('mentionMenu');
    var contextChips = document.getElementById('contextChips');
    var questionPanel = document.getElementById('questionPanel');
    var sendBtn = document.getElementById('sendBtn');
    var thinkingBtn = document.getElementById('thinkingBtn');
    var newChatBtn = document.getElementById('newChatBtn');
    var welcomeHtml = chatMessages.innerHTML;

    function sanitizeHtml(html) {
        var fragment = document.createElement('template');
        fragment.innerHTML = html || '';
        fragment.content.querySelectorAll('script,style,iframe,object,embed,link,meta,base,form,foreignObject,annotation-xml,animate,animateMotion,animateTransform,set').forEach(function(node) { node.remove(); });
        fragment.content.querySelectorAll('*').forEach(function(node) {
            Array.from(node.attributes).forEach(function(attr) {
                var name = attr.name.toLowerCase();
                if (name.indexOf('on') === 0 || ['id', 'srcdoc', 'action', 'formaction', 'srcset', 'xlink:href'].indexOf(name) >= 0) node.removeAttribute(attr.name);
                if (name === 'style' && (!node.closest('.katex') || /url\s*\(|expression|@import|position\s*:\s*fixed/i.test(attr.value))) node.removeAttribute(attr.name);
                if (name === 'href' || name === 'src') {
                    try {
                        var url = new URL(attr.value, location.origin);
                        if (['http:', 'https:', 'mailto:'].indexOf(url.protocol) < 0) node.removeAttribute(attr.name);
                    } catch (err) { node.removeAttribute(attr.name); }
                }
            });
            if (node.tagName === 'A') { node.target = '_blank'; node.rel = 'noopener noreferrer'; }
        });
        return fragment.innerHTML;
    }

    function loadDocuments() {
        return apiFetch('/api/documents/').then(function(data) {
            allDocs = (data.documents || []).filter(function(d) { return d.status === 'ready'; });
        });
    }

    function renderMarkdown(text) {
        if (window.renderRichMarkdown) return sanitizeHtml(window.renderRichMarkdown(text));
        if (window.marked && typeof window.marked.parse === 'function') return sanitizeHtml(window.marked.parse(text || ''));
        return escapeHtml(text || '');
    }

    function scrollToBottom(force) {
        if (force || stickToBottom) chatMessages.scrollTop = chatMessages.scrollHeight;
    }

    function removeWelcome() {
        var welcome = chatMessages.querySelector('.kb-chat-welcome');
        if (welcome) welcome.remove();
    }

    function getSessionData() {
        var messages = [];
        chatMessages.querySelectorAll('.kb-chat-row').forEach(function(row) {
            if (row.classList.contains('kb-chat-loading')) return;
            var bubble = row.querySelector('.kb-chat-bubble');
            if (!bubble) return;
            if (row.classList.contains('user')) {
                messages.push({ role: 'user', text: bubble.textContent });
            } else if (row.classList.contains('agent')) {
                var contentEl = bubble.querySelector('.kb-chat-content');
                var metaEl = bubble.querySelector('.kb-chat-meta');
                messages.push({
                    role: 'agent',
                    html: contentEl ? contentEl.innerHTML : bubble.innerHTML,
                    meta: metaEl ? metaEl.innerHTML : '',
                    raw: bubble.dataset.raw || '',
                    excluded: bubble.dataset.excluded === 'true',
                    process: bubble.querySelector('.chat-process') ? bubble.querySelector('.chat-process').outerHTML : '',
                });
            }
        });
        return {
            messages: messages,
            quickMode: quickMode,
            questionType: questionType,
            qCount: parseInt(document.getElementById('qCount').value, 10) || 1,
            draftInput: chatInput.value,
            mode: mode,
            thinking: thinking,
        };
    }

    function saveSession() {
        if (restoring) return;
        try {
            sessionStorage.setItem(STORAGE_KEY, JSON.stringify(getSessionData()));
        } catch (e) { /* ignore quota errors */ }
    }

    function restoreSession() {
        var raw;
        try {
            raw = sessionStorage.getItem(STORAGE_KEY);
        } catch (e) {
            return;
        }
        if (!raw) return;
        try {
            var data = JSON.parse(raw);
            if (!data.messages || !data.messages.length) return;
            restoring = true;
            chatMessages.innerHTML = '';
            data.messages.forEach(function(msg) {
                if (msg.role === 'user') {
                    appendMessage('user', msg.text);
                } else {
                    var bubble = appendMessage('agent', msg.html, (msg.meta || '').replace(/AI\s*增强/g, '历史回答'));
                    bubble.dataset.raw = msg.raw || '';
                    bubble.dataset.excluded = msg.excluded ? 'true' : 'false';
                    if (msg.process) {
                        bubble.insertAdjacentHTML('afterbegin', sanitizeHtml(msg.process));
                        var spinner = bubble.querySelector('.fa-spin');
                        if (spinner) {
                            spinner.className = 'fas fa-pause';
                            bubble.querySelector('.chat-process-title').textContent = '上次生成已中断';
                        }
                    }
                }
            });
            setQuickMode(data.quickMode || '', true);
            setMode(['auto', 'chat', 'knowledge'].indexOf(data.mode) >= 0 ? data.mode : 'auto');
            thinking = Boolean(data.thinking && !thinkingBtn.disabled);
            updateThinkingButton();
            if (data.questionType) {
                questionType = data.questionType;
                document.querySelectorAll('.kb-qtype-btn').forEach(function(b) {
                    b.classList.toggle('active', b.dataset.qtype === questionType);
                });
            }
            if (data.qCount) document.getElementById('qCount').value = data.qCount;
            if (data.draftInput) {
                chatInput.value = data.draftInput;
                chatInput.style.height = 'auto';
                chatInput.style.height = Math.min(chatInput.scrollHeight, 160) + 'px';
                syncContextFromInput();
            }
            scrollToBottom();
        } catch (e) {
            try { sessionStorage.removeItem(STORAGE_KEY); } catch (err) { /* ignore */ }
        } finally {
            restoring = false;
        }
    }

    function escapeRegex(str) {
        return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }

    function findMentionedDocs(text) {
        var docs = [];
        var mentionRe = /@([\u4e00-\u9fff\w\s\-().（）]+?)(?=\s|$|@)/g;
        var match;
        while ((match = mentionRe.exec(text)) !== null) {
            var name = match[1].trim();
            var doc = allDocs.find(function(d) { return d.title === name; });
            if (doc && !docs.some(function(d) { return d.id === doc.id; })) docs.push(doc);
        }
        return docs;
    }

    function syncContextFromInput() {
        contextDocs = pinnedDocs.concat(findMentionedDocs(chatInput.value).filter(function(doc) {
            return !pinnedDocs.some(function(source) { return source.id === doc.id; });
        }));
        renderContextChips();
    }

    function parseMentionIds(text) {
        return Array.from(new Set(pinnedDocs.concat(findMentionedDocs(text)).map(function(d) { return d.id; })));
    }

    function appendMessage(role, html, meta) {
        var wrap = document.createElement('div');
        wrap.className = 'kb-chat-row ' + role;
        var avatar = document.createElement('div');
        avatar.className = 'kb-chat-avatar ' + role;
        avatar.innerHTML = role === 'user' ? '<i class="fas fa-user"></i>' : '<i class="fas fa-robot"></i>';
        var bubble = document.createElement('div');
        bubble.className = 'kb-chat-bubble ' + role;
        if (role === 'agent') {
            var contentWrap = document.createElement('div');
            contentWrap.className = 'kb-chat-content markdown-body';
            contentWrap.innerHTML = sanitizeHtml(html);
            bubble.appendChild(contentWrap);
        } else {
            bubble.textContent = html;
            bubble.dataset.raw = html;
        }
        if (meta) {
            var foot = document.createElement('div');
            foot.className = 'kb-chat-meta';
            foot.innerHTML = sanitizeHtml(meta);
            bubble.appendChild(foot);
        }
        wrap.appendChild(avatar);
        wrap.appendChild(bubble);
        chatMessages.appendChild(wrap);
        scrollToBottom();
        saveSession();
        return bubble;
    }

    function renderContextChips() {
        if (!contextDocs.length) {
            contextChips.innerHTML = '';
            contextChips.style.display = 'none';
            return;
        }
        contextChips.style.display = 'flex';
        contextChips.innerHTML = contextDocs.map(function(doc) {
            return '<span class="kb-context-chip"><a href="/library/' + doc.id + '/">' + escapeHtml(doc.title) + '</a>' +
                '<button type="button" data-id="' + doc.id + '" aria-label="移除">&times;</button></span>';
        }).join('');
        contextChips.querySelectorAll('button').forEach(function(btn) {
            btn.addEventListener('click', function() {
                var id = parseInt(btn.dataset.id, 10);
                var doc = contextDocs.find(function(d) { return d.id === id; });
                if (!doc) return;
                pinnedDocs = pinnedDocs.filter(function(source) { return source.id !== id; });
                var pattern = new RegExp('@' + escapeRegex(doc.title) + '\\s?', 'g');
                chatInput.value = chatInput.value.replace(pattern, '').replace(/^\s+|\s+$/g, '');
                syncContextFromInput();
            });
        });
    }

    function renderCitedText(text) {
        var re = /\[\[?(\d+)\]\]?\((\/documents\/\?[^\s)]*)\)/g;
        var output = '', cursor = 0, match;
        text = text || '';
        while ((match = re.exec(text)) !== null) {
            output += escapeHtml(text.slice(cursor, match.index));
            output += '<a class="kb-inline-citation" href="' + escapeHtml(match[2]) +
                '" target="_blank" rel="noopener noreferrer" aria-label="查看来源 ' + match[1] + '">[' + match[1] + ']</a>';
            cursor = re.lastIndex;
        }
        return output + escapeHtml(text.slice(cursor));
    }

    function renderSources(citations) {
        if (!citations || !citations.length) return '';
        return '<details class="kb-rag-sources"><summary>引用来源 · ' + citations.length + '</summary>' +
            '<div class="kb-rag-source-list">' + citations.map(function(c) {
                return '<a class="kb-rag-source" href="' + escapeHtml(c.url) +
                    '" target="_blank" rel="noopener noreferrer">' +
                    '<strong>[' + c.id + '] ' + escapeHtml(c.title) + '</strong>' +
                    '<span>文档片段 ' + (c.chunk_index + 1) + ' · 点击查看原文</span>' +
                    '<p>' + escapeHtml(c.quote) + '</p></a>';
            }).join('') + '</div></details>';
    }

    function renderInteractiveQuestions(questions, qType, sourceType) {
        sourceType = sourceType || 'generated';
        var html = '';
        questions.forEach(function(q, idx) {
            var qid = 'quiz-' + Date.now() + '-' + idx;
            var interactive = qType === 'choice' || qType === 'judge';
            var payload = encodeURIComponent(JSON.stringify({
                front: q.stem || '',
                back: q.answer || '',
                explanation: q.explanation || '',
                question_type: qType,
                options: q.options || [],
                source_type: sourceType,
            }));
            html += '<div class="kb-quiz-item" data-qid="' + qid + '" data-answer="' + escapeHtml(q.answer || '') + '" data-type="' + qType + '" data-payload="' + payload + '">';
            html += '<div class="kb-quiz-head">第 ' + q.index + ' 题</div>';
            html += '<div class="kb-quiz-stem">' + renderCitedText(q.stem) + '</div>';

            if (interactive && q.options && q.options.length) {
                html += '<div class="kb-quiz-options">';
                q.options.forEach(function(opt) {
                    var label = qType === 'choice' ? (opt.key + '. ' + opt.text) : opt.text;
                    html += '<label class="kb-quiz-option"><input type="radio" name="' + qid + '" value="' +
                        escapeHtml(opt.key) + '"><span>' + escapeHtml(label) + '</span></label>';
                });
                html += '</div>';
            } else {
                html += '<textarea class="kb-quiz-text-answer" rows="3" placeholder="请输入你的答案..."></textarea>';
            }

            html += '<div class="kb-quiz-actions">';
            html += '<button type="button" class="kb-btn kb-btn-secondary btn-sm kb-quiz-submit">提交答案</button>';
            html += '<button type="button" class="kb-btn kb-btn-secondary btn-sm kb-quiz-add-wrong">加入错题本</button>';
            html += '</div>';
            html += '<div class="kb-quiz-result" hidden></div>';
            html += '<div class="kb-quiz-answer-block" hidden>';
            html += '<div class="kb-quiz-answer-label">参考答案</div>';
            html += '<div class="kb-quiz-answer-text">' + escapeHtml(q.answer || '') + '</div>';
            if (q.explanation) {
                html += '<div class="kb-quiz-explanation"><strong>解析：</strong>' + renderCitedText(q.explanation) + '</div>';
            }
            html += '</div></div>';
        });
        return html;
    }

    function addQuizToWrongbook(item) {
        var raw = item.dataset.payload || '';
        if (!raw) {
            showNotification('无法读取题目数据', 'error');
            return;
        }
        var payload;
        try {
            payload = JSON.parse(decodeURIComponent(raw));
        } catch (e) {
            showNotification('题目数据格式错误', 'error');
            return;
        }
        var btn = item.querySelector('.kb-quiz-add-wrong');
        if (btn) btn.disabled = true;
        apiFetch('/api/wrongbook/add/', {
            method: 'POST',
            body: JSON.stringify(payload),
        }).then(function(data) {
            showNotification(
                data.message || (data.created ? '已加入错题本' : '该题已在错题本中'),
                data.created ? 'success' : 'info'
            );
            if (btn) {
                btn.textContent = data.created ? '已加入' : '已在错题本';
            }
        }).catch(function(err) {
            showNotification(err.message, 'error');
            if (btn) btn.disabled = false;
        });
    }

    function normalizeAnswer(ans) {
        return (ans || '').trim().toLowerCase().replace(/\s+/g, '');
    }

    function isTextAnswerCorrect(userAns, refAns) {
        var u = normalizeAnswer(userAns);
        var r = normalizeAnswer(refAns);
        if (!u || !r) return false;
        if (u === r) return true;
        return r.indexOf(u) >= 0 || u.indexOf(r) >= 0;
    }

    function gradeQuizItem(item) {
        var type = item.dataset.type;
        var answer = item.dataset.answer;
        var resultEl = item.querySelector('.kb-quiz-result');
        var answerBlock = item.querySelector('.kb-quiz-answer-block');
        var submitBtn = item.querySelector('.kb-quiz-submit');
        var correct = false;
        var userDisplay = '';

        if (type === 'choice' || type === 'judge') {
            var selected = item.querySelector('input[type="radio"]:checked');
            if (!selected) {
                showNotification('请先选择答案', 'warning');
                return;
            }
            userDisplay = selected.value;
            correct = normalizeAnswer(selected.value) === normalizeAnswer(answer);
        } else {
            var textEl = item.querySelector('.kb-quiz-text-answer');
            var userText = textEl ? textEl.value.trim() : '';
            if (!userText) {
                showNotification('请先输入答案', 'warning');
                return;
            }
            userDisplay = userText;
            correct = isTextAnswerCorrect(userText, answer);
        }

        resultEl.hidden = false;
        resultEl.className = 'kb-quiz-result ' + (correct ? 'is-correct' : 'is-wrong');
        resultEl.innerHTML = correct
            ? '<i class="fas fa-check-circle"></i> 回答正确'
            : '<i class="fas fa-times-circle"></i> 回答错误，你的答案：' + escapeHtml(userDisplay);

        answerBlock.hidden = false;
        submitBtn.disabled = true;
        if (type === 'choice' || type === 'judge') {
            item.querySelectorAll('input[type="radio"]').forEach(function(r) { r.disabled = true; });
        } else {
            var ta = item.querySelector('.kb-quiz-text-answer');
            if (ta) ta.disabled = true;
        }
        scrollToBottom();
        saveSession();
    }

    function responseMeta(c) {
        var rag = c.rag || {};
        var label = '模型回答';
        if (rag.status === 'insufficient_evidence') label = '资料不足';
        else if (rag.status === 'model_answer') label = '直接对话';
        else if (rag.status === 'model_fallback') label = '模型回答 · 未引用知识库';
        else if (rag.status === 'grounded') label = '知识库 · 已核验';
        else if (rag.status === 'unverified') label = '未核验';
        return '<span class="tag-pill">' + label + '</span> ' +
            '<span class="kb-meta-title">' + escapeHtml(c.title || '') + '</span>' +
            '<button type="button" class="chat-copy-button" aria-label="复制回答" title="复制回答"><i class="far fa-copy" aria-hidden="true"></i></button>';
    }

    function answerHtml(c) {
        var sources = renderSources(c.citations);
        if (c.type === 'question' && c.questions && c.questions.length) {
            var sourceType = quickMode === 'exam' ? 'exam' : 'generated';
            return renderInteractiveQuestions(c.questions, c.question_type || questionType, sourceType) + sources;
        }
        return (c.content_html ? sanitizeHtml(c.content_html) : renderMarkdown(c.content)) + sources;
    }

    function setMode(value) {
        mode = value;
        document.querySelectorAll('[data-mode]').forEach(function(button) {
            var selected = button.dataset.mode === value;
            button.classList.toggle('active', selected);
            button.setAttribute('aria-pressed', String(selected));
        });
        document.getElementById('modeHint').textContent = {
            auto: '自动选择直接回答或参考知识库，引用会单独标明。',
            chat: '直接与模型对话，不检索知识库。',
            knowledge: '优先依据知识库并核验引用；找不到可靠依据时，切换为模型自身回答并单独标明。',
        }[value];
        saveSession();
    }

    function updateThinkingButton() {
        thinkingBtn.classList.toggle('active', thinking);
        thinkingBtn.setAttribute('aria-pressed', String(thinking));
    }

    function updateSendButton() {
        sendBtn.disabled = !sending && !chatInput.value.trim();
        sendBtn.classList.toggle('is-stopping', sending);
        sendBtn.innerHTML = '<i class="fas ' + (sending ? 'fa-stop' : 'fa-arrow-up') + '" aria-hidden="true"></i>';
        sendBtn.title = sending ? '停止本次生成' : '发送消息';
        sendBtn.setAttribute('aria-label', sendBtn.title);
        newChatBtn.disabled = sending;
    }

    function conversationHistory() {
        var history = [], total = 0;
        Array.from(chatMessages.querySelectorAll('.kb-chat-row')).reverse().some(function(row) {
            var bubble = row.querySelector('.kb-chat-bubble');
            if (!bubble || bubble.dataset.excluded === 'true') return false;
            var text = (bubble.dataset.raw || '').slice(0, 2000);
            if (!text) return false;
            if (history.length >= 12 || total + text.length > 12000) return true;
            total += text.length;
            history.unshift({ role: row.classList.contains('user') ? 'user' : 'assistant', content: text });
            return false;
        });
        return history;
    }

    function ensureResponse(request, stepId) {
        if (request.views[stepId]) return request.views[stepId];
        if (request.pending && stepId !== 'pending') {
            request.views[stepId] = request.pending;
            delete request.views.pending;
            request.pending = null;
            request.current = request.views[stepId];
            return request.current;
        }
        var bubble = appendMessage('agent', '');
        bubble.dataset.excluded = 'true';
        var process = document.createElement('details');
        process.className = 'chat-process';
        process.open = true;
        process.innerHTML = '<summary><i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i><span class="chat-process-title">准备回答</span><span class="chat-process-time"></span></summary><div class="chat-stage-list"></div><div class="chat-reasoning" hidden></div>';
        bubble.insertBefore(process, bubble.firstChild);
        var meta = document.createElement('div');
        meta.className = 'kb-chat-meta';
        bubble.appendChild(meta);
        var view = { bubble: bubble, content: bubble.querySelector('.kb-chat-content'), process: process,
            meta: meta, text: '', reasoning: '', started: Date.now(), timer: null, stages: {}, finalized: false };
        request.views[stepId] = view;
        request.current = view;
        if (stepId === 'pending') request.pending = view;
        scrollToBottom();
        return view;
    }

    function renderDraft(view) {
        clearTimeout(view.timer);
        view.timer = null;
        view.content.innerHTML = renderMarkdown(view.text);
        view.bubble.dataset.raw = view.text;
        scrollToBottom();
    }

    function finishProcess(view, title) {
        view.content.classList.remove('is-streaming');
        view.process.querySelector('.chat-process-title').textContent = title || (view.reasoning ? '思考完成' : '处理完成');
        view.process.querySelector('summary i').className = 'fas fa-check';
        view.process.querySelector('.chat-process-time').textContent = ((Date.now() - view.started) / 1000).toFixed(1) + ' 秒';
        view.process.open = false;
    }

    function finalizeResponse(view, content) {
        clearTimeout(view.timer);
        view.content.innerHTML = sanitizeHtml(answerHtml(content));
        view.meta.innerHTML = responseMeta(content);
        view.text = content.content || '';
        view.bubble.dataset.raw = view.text;
        view.bubble.dataset.excluded = content.rag && content.rag.status === 'insufficient_evidence' ? 'true' : 'false';
        view.finalized = true;
        finishProcess(view);
        scrollToBottom();
        saveSession();
    }

    function annotateResponse(view, message, isError) {
        if (!view || view.finalized || view.noted) return;
        renderDraft(view);
        finishProcess(view, isError ? '生成中断' : '已停止');
        var note = document.createElement('p');
        note.className = isError ? 'chat-error-note' : 'chat-stop-note';
        note.textContent = message;
        view.content.appendChild(note);
        view.bubble.dataset.excluded = 'true';
        view.meta.textContent = view.text ? '未完成的回答' : '';
        view.noted = true;
        saveSession();
    }

    function handleStreamEvent(request, event) {
        if (request.stopped) return;
        var view;
        if (event.event === 'start') { request.runId = event.run_id; return; }
        if (event.event === 'plan') return;
        if (event.event === 'step_start') { ensureResponse(request, event.step_id); return; }
        if (event.event === 'progress') {
            view = event.step_id === 'plan' ? (request.pending || request.current) : ensureResponse(request, event.step_id);
            if (!view) return;
            var stages = {
                plan: ['正在选择回答方式', '已选择回答方式'], dispatch: ['开始处理任务', '任务处理完成'],
                'rag.retrieve': ['正在检索知识库', '已完成检索'], 'rag.rewrite': ['正在优化检索词', '已优化检索词'],
                'rag.generate': ['正在生成回答', '已生成草稿'], 'rag.verify': ['正在核验原文引用', '已完成依据核验'],
                'rag.fallback': ['正在直接回答', '已完成回答'],
            };
            var titles = stages[event.stage];
            if (!titles) return;
            var title = event.status === 'started' ? titles[0] : event.status === 'failed' ? '此阶段未完成' : titles[1];
            view.process.querySelector('.chat-process-title').textContent = title;
            if (event.status === 'started' || !view.stages[event.stage]) {
                var line = document.createElement('div');
                line.className = 'chat-stage-line';
                view.process.querySelector('.chat-stage-list').appendChild(line);
                view.stages[event.stage] = line;
            }
            view.stages[event.stage].textContent = (event.status === 'completed' ? '✓ ' : '· ') + title;
            document.getElementById('chatLiveStatus').textContent = title;
            scrollToBottom();
            return;
        }
        if (event.event === 'answer_start') {
            view = ensureResponse(request, event.step_id);
            clearTimeout(view.timer);
            view.text = ''; view.reasoning = '';
            view.content.innerHTML = '';
            view.content.classList.add('is-streaming');
            view.process.querySelector('.chat-reasoning').textContent = '';
            view.process.querySelector('.chat-reasoning').hidden = true;
            view.meta.textContent = event.provisional ? '知识库草稿 · 待核验' : '直接回答中';
            return;
        }
        if (event.event === 'answer_delta') {
            view = ensureResponse(request, event.step_id);
            view.text += event.text;
            if (!view.timer) view.timer = setTimeout(function() { renderDraft(view); }, 45);
            return;
        }
        if (event.event === 'reasoning_delta') {
            view = ensureResponse(request, event.step_id);
            view.reasoning += event.text;
            var reasoning = view.process.querySelector('.chat-reasoning');
            reasoning.hidden = false;
            reasoning.textContent = view.reasoning;
            view.process.querySelector('.chat-process-title').textContent = '思考中';
            reasoning.scrollTop = reasoning.scrollHeight;
            scrollToBottom();
            return;
        }
        if (event.event === 'step_complete') {
            view = ensureResponse(request, event.step_id);
            if (event.step.content) finalizeResponse(view, event.step.content);
            else annotateResponse(view, event.step.error ? event.step.error.message : '此步骤未完成', true);
            return;
        }
        if (event.event === 'done') {
            request.terminal = true;
            (event.orchestration.steps || []).forEach(function(step) {
                if (step.content) finalizeResponse(ensureResponse(request, step.id), step.content);
            });
            document.getElementById('chatLiveStatus').textContent = '回答完成';
            return;
        }
        if (event.event === 'error' || event.event === 'cancelled') {
            request.terminal = true;
            annotateResponse(request.current, event.message || '生成中断', event.event === 'error');
        }
    }

    async function readEventStream(request, body) {
        var response = await fetch('/api/agent/stream/', {
            method: 'POST', credentials: 'same-origin', signal: request.controller.signal,
            headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream', 'X-CSRFToken': getCsrfToken() },
            body: JSON.stringify(body),
        });
        if (!response.ok) {
            var error = await response.json().catch(function() { return {}; });
            throw new Error(error.message || '请求失败，请刷新页面后重试');
        }
        if (!response.body) throw new Error('当前浏览器不支持流式响应，请使用新版浏览器');
        var reader = response.body.getReader(), decoder = new TextDecoder('utf-8'), buffer = '';
        try {
            while (!request.stopped) {
                var chunk = await reader.read();
                buffer += decoder.decode(chunk.value || new Uint8Array(), { stream: !chunk.done });
                var match;
                while ((match = /\r?\n\r?\n/.exec(buffer)) !== null) {
                    var frame = buffer.slice(0, match.index);
                    buffer = buffer.slice(match.index + match[0].length);
                    var payload = frame.split(/\r?\n/).filter(function(line) { return line.indexOf('data:') === 0; }).map(function(line) { return line.slice(5).trimStart(); }).join('\n');
                    if (payload) handleStreamEvent(request, JSON.parse(payload));
                }
                if (chunk.done || request.terminal) break;
            }
            if (!request.terminal && !request.stopped) throw new Error('连接提前结束，已保留收到的内容');
        } finally { await reader.cancel().catch(function() {}); reader.releaseLock(); }
    }

    function requestCancellation(request) {
        if (!request.runId) return;
        fetch('/api/agent/runs/' + request.runId + '/cancel/', {
            method: 'POST', credentials: 'same-origin', keepalive: true,
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrfToken() }, body: '{}',
        }).catch(function() {});
    }

    function stopGeneration() {
        if (!activeRequest || activeRequest.terminal) return;
        activeRequest.stopped = true;
        requestCancellation(activeRequest);
        activeRequest.controller.abort();
        annotateResponse(activeRequest.current, '已停止本次生成，保留已收到的内容。', false);
        document.getElementById('chatLiveStatus').textContent = '已停止生成';
    }

    function showMentionMenu(query) {
        var q = (query || '').toLowerCase();
        var list = allDocs.filter(function(d) {
            return !q || d.title.toLowerCase().indexOf(q) >= 0;
        }).slice(0, 8);
        if (!list.length) {
            mentionMenu.style.display = 'none';
            return;
        }
        mentionMenu.innerHTML = list.map(function(d, i) {
            return '<li data-idx="' + i + '"><i class="fas fa-file-alt"></i> ' + escapeHtml(d.title) + '</li>';
        }).join('');
        mentionMenu._list = list;
        mentionMenu.style.display = 'block';
    }

    function hideMentionMenu() {
        mentionMenu.style.display = 'none';
    }

    function insertMention(doc) {
        var val = chatInput.value;
        var pos = chatInput.selectionStart;
        var before = val.substring(0, pos);
        var at = before.lastIndexOf('@');
        if (at < 0) return;
        chatInput.value = val.substring(0, at) + '@' + doc.title + ' ' + val.substring(pos);
        hideMentionMenu();
        syncContextFromInput();
        chatInput.focus();
    }

    function getMentionQuery() {
        var val = chatInput.value;
        var pos = chatInput.selectionStart;
        var before = val.substring(0, pos);
        var at = before.lastIndexOf('@');
        if (at < 0) return null;
        var fragment = before.substring(at + 1);
        if (fragment.indexOf('\n') >= 0) return null;
        return fragment;
    }

    function setQuickMode(mode, force) {
        if (force) {
            quickMode = mode || '';
        } else {
            quickMode = quickMode === mode ? '' : mode;
        }
        document.querySelectorAll('.kb-quick-btn').forEach(function(btn) {
            btn.classList.toggle('active', btn.dataset.quick === quickMode);
        });
        questionPanel.style.display = quickMode === 'question' ? 'flex' : 'none';
        saveSession();
    }

    function getEffectiveType() {
        if (quickMode === 'question') return 'question';
        if (quickMode === 'explain') return 'explain';
        if (quickMode === 'exam') return 'exam';
        return 'auto';
    }

    function normalizeTopic(text) {
        return (text || '').trim()
            .replace(/@([\u4e00-\u9fff\w\s\-().（）]+)/g, '$1')
            .replace(/\s+/g, ' ')
            .trim();
    }

    function buildRequestBody(text) {
        var type = getEffectiveType();
        var topic = normalizeTopic(text);
        var body = {
            type: type,
            mode: mode,
            thinking: thinking,
            history: conversationHistory(),
            document_ids: parseMentionIds(text),
            prompt: topic || text,
            topic: topic || text,
            style: 'blog',
            provider: document.getElementById('chatProviderSelect').value,
        };
        if (type === 'question') {
            var count = parseInt(document.getElementById('qCount').value, 10) || 1;
            if (count > 20) {
                showNotification('题目数量不能超过 20 道', 'warning');
                return null;
            }
            body.question_type = questionType;
            body.question_count = Math.max(1, count);
        }
        return body;
    }

    function sendMessage() {
        if (sending) return;
        var text = chatInput.value.trim();
        if (!text) {
            showNotification('请输入内容', 'warning');
            return;
        }
        var body = buildRequestBody(text);
        if (!body) return;

        sending = true;
        document.getElementById('chatProviderSelect').disabled = true;
        updateSendButton();
        removeWelcome();
        stickToBottom = true;
        appendMessage('user', text);
        chatInput.value = '';
        chatInput.style.height = 'auto';
        syncContextFromInput();

        var request = { controller: new AbortController(), runId: null, views: Object.create(null),
            current: null, pending: null, stopped: false, terminal: false };
        activeRequest = request;
        ensureResponse(request, 'pending');
        var timeout = setTimeout(function() {
            request.timedOut = true;
            requestCancellation(request);
            request.controller.abort();
        }, 240000);
        readEventStream(request, body)
            .catch(function(err) {
                if (!request.stopped) {
                    requestCancellation(request);
                    annotateResponse(request.current, request.timedOut ? '生成超时，已保留收到的内容。' : err.message, true);
                }
            })
            .finally(function() {
                clearTimeout(timeout);
                sending = false;
                document.getElementById('chatProviderSelect').disabled = false;
                activeRequest = null;
                updateSendButton();
                saveSession();
            });
    }

    var draftSaveTimer = null;
    chatInput.addEventListener('input', function() {
        chatInput.style.height = 'auto';
        chatInput.style.height = Math.min(chatInput.scrollHeight, 160) + 'px';
        syncContextFromInput();
        var query = getMentionQuery();
        if (query !== null) showMentionMenu(query);
        else hideMentionMenu();
        clearTimeout(draftSaveTimer);
        draftSaveTimer = setTimeout(saveSession, 300);
        updateSendButton();
    });

    chatInput.addEventListener('keydown', function(e) {
        if (e.isComposing || e.keyCode === 229) return;
        if (mentionMenu.style.display !== 'none' && mentionMenu._list && mentionMenu._list.length) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                insertMention(mentionMenu._list[0]);
                return;
            }
            if (e.key === 'Escape') hideMentionMenu();
        }
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            sendMessage();
        }
    });

    mentionMenu.addEventListener('click', function(e) {
        var li = e.target.closest('li');
        if (!li || !mentionMenu._list) return;
        insertMention(mentionMenu._list[parseInt(li.dataset.idx, 10)]);
    });

    chatMessages.addEventListener('click', function(e) {
        var suggestion = e.target.closest('[data-prompt]');
        if (suggestion) {
            chatInput.value = suggestion.dataset.prompt;
            chatInput.focus();
            updateSendButton();
            saveSession();
            return;
        }
        var copy = e.target.closest('.chat-copy-button');
        if (copy) {
            var bubble = copy.closest('.kb-chat-bubble');
            if (!navigator.clipboard) { showNotification('请选中回答文本进行复制', 'info'); return; }
            navigator.clipboard.writeText(bubble.dataset.raw || bubble.querySelector('.kb-chat-content').textContent)
                .then(function() { showNotification('已复制回答', 'success'); })
                .catch(function() { showNotification('无法访问剪贴板，请选择文本复制', 'error'); });
            return;
        }
        var wrongBtn = e.target.closest('.kb-quiz-add-wrong');
        if (wrongBtn) {
            var wrongItem = wrongBtn.closest('.kb-quiz-item');
            if (wrongItem) addQuizToWrongbook(wrongItem);
            return;
        }
        var btn = e.target.closest('.kb-quiz-submit');
        if (!btn) return;
        var item = btn.closest('.kb-quiz-item');
        if (item) gradeQuizItem(item);
    });

    sendBtn.addEventListener('click', function() { if (sending) stopGeneration(); else sendMessage(); });
    document.querySelectorAll('[data-mode]').forEach(function(button) {
        button.addEventListener('click', function() { setMode(button.dataset.mode); });
    });
    thinkingBtn.addEventListener('click', function() {
        if (thinkingBtn.disabled) return;
        thinking = !thinking;
        updateThinkingButton();
        saveSession();
    });
    newChatBtn.addEventListener('click', function() {
        if (sending) return;
        chatMessages.innerHTML = welcomeHtml;
        chatInput.value = '';
        chatInput.style.height = 'auto';
        setQuickMode('', true);
        setMode('auto');
        syncContextFromInput();
        updateSendButton();
        saveSession();
        chatInput.focus();
    });
    chatMessages.addEventListener('scroll', function() {
        stickToBottom = chatMessages.scrollHeight - chatMessages.scrollTop - chatMessages.clientHeight < 100;
        document.getElementById('scrollToBottomBtn').hidden = stickToBottom;
    }, { passive: true });
    document.getElementById('scrollToBottomBtn').addEventListener('click', function() { stickToBottom = true; scrollToBottom(true); });
    document.addEventListener('keydown', function(event) { if (event.key === 'Escape' && sending) stopGeneration(); });

    document.querySelectorAll('.kb-quick-btn').forEach(function(btn) {
        btn.addEventListener('click', function() { setQuickMode(btn.dataset.quick); });
    });

    document.querySelectorAll('.kb-qtype-btn').forEach(function(btn) {
        btn.addEventListener('click', function() {
            questionType = btn.dataset.qtype;
            document.querySelectorAll('.kb-qtype-btn').forEach(function(b) { b.classList.remove('active'); });
            btn.classList.add('active');
            saveSession();
        });
    });

    document.getElementById('qCount').addEventListener('change', function() {
        var v = parseInt(this.value, 10);
        if (v > 20) {
            showNotification('题目数量不能超过 20 道', 'warning');
            this.value = 20;
        } else if (v < 1) {
            this.value = 1;
        }
        saveSession();
    });

    document.addEventListener('click', function(e) {
        if (!e.target.closest('.kb-input-wrap')) hideMentionMenu();
    });

    window.addEventListener('pagehide', function() { stopGeneration(); saveSession(); });

    document.getElementById('openTeamBtn').addEventListener('click', function() {
        var params = new URLSearchParams();
        if (chatInput.value.trim()) params.set('goal', chatInput.value.trim());
        if (contextDocs.length) params.set('doc', contextDocs[0].id);
        location.href = '/studio/?' + params;
    });
    var providerSelect = document.getElementById('chatProviderSelect');
    apiFetch('/api/brain/models/').then(function(data) {
        var providers = data.providers || [];
        providerSelect.innerHTML = '';
        providers.forEach(function(p) {
            var option = document.createElement('option');
            option.value = p.id;
            option.textContent = p.name + ' · ' + p.model + (p.available ? '' : '（未配置）');
            providerSelect.appendChild(option);
        });
        providerSelect.value = data.default_provider;
        function updateProvider() {
            var active = providers.find(function(p) { return p.id === providerSelect.value; });
            if (!active) return;
            thinkingBtn.disabled = !active.supports_thinking;
            thinkingBtn.title = active.supports_thinking ? '提高模型的思考强度；仅展示供应商实际返回的思考内容' : '当前模型未配置思考模式';
            if (thinkingBtn.disabled) { thinking = false; updateThinkingButton(); }
            var dot = document.querySelector('.chat-status-dot');
            if (dot) dot.classList.toggle('is-offline', !active.available);
        }
        providerSelect.addEventListener('change', updateProvider);
        updateProvider();
    }).catch(function() { /* The server-rendered default still works. */ });

    restoreSession();
    updateSendButton();
    loadDocuments().then(function() {
        if (!initialSourceId) return;
        var found = allDocs.find(function(doc) { return doc.id === initialSourceId; });
        if (found) { pinnedDocs = [found]; return; }
        return apiFetch('/api/documents/' + initialSourceId + '/').then(function(data) {
            if (data.document.status === 'ready') { allDocs.push(data.document); pinnedDocs = [data.document]; }
        });
    }).then(function() {
        syncContextFromInput();
        var welcome = chatMessages.querySelector('.kb-chat-welcome');
        if (pinnedDocs.length && welcome) {
            welcome.querySelector('h2').textContent = '围绕这份资料，继续想清楚。';
            welcome.querySelector('p').textContent = '已选择「' + pinnedDocs[0].title + '」作为参考资料。可以从核心方法开始，也可以带着疑问继续追问。';
            var prompts = welcome.querySelectorAll('[data-prompt]');
            if (prompts[1]) prompts[1].dataset.prompt = '请基于当前资料梳理核心问题、关键方法和主要结论，并注明原文依据。';
            if (prompts[2]) prompts[2].dataset.prompt = '请围绕当前资料的核心知识设计三道回忆题，并给出参考答案和原文依据。';
        }
    }).catch(function() { /* Direct conversation remains available without a document list. */ });
})();
