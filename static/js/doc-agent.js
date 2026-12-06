(function() {
    'use strict';

    var pendingExtract = null;
    var pendingExpand = null;
    var AGENT_REQUEST_TIMEOUT = 120000;

    function showModal(id) {
        $('#' + id).modal('show');
    }

    function hideModal(id) {
        $('#' + id).modal('hide');
    }

    function getDocTitle(docId) {
        var node = document.querySelector('.kb-tree-doc[data-id="' + docId + '"] .kb-tree-label');
        return node ? node.textContent.trim() : '文档 #' + docId;
    }

    function showAgentLoading(title, subtitle) {
        document.getElementById('agentLoadingTitle').textContent = title || 'Agent 正在思考';
        document.getElementById('agentLoadingSubtitle').textContent = subtitle || '请稍候，大模型正在处理文档...';
        showModal('agentLoadingModal');
    }

    function hideAgentLoading() {
        hideModal('agentLoadingModal');
    }

    function apiFetchTimeout(url, options, timeoutMs) {
        var ms = timeoutMs || AGENT_REQUEST_TIMEOUT;
        var controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
        var timer = null;
        options = options || {};
        if (controller) {
            options.signal = controller.signal;
            timer = setTimeout(function() { controller.abort(); }, ms);
        }
        return apiFetch(url, options).finally(function() {
            if (timer) clearTimeout(timer);
        }).catch(function(err) {
            if (controller && controller.signal.aborted) {
                throw new Error('请求超时，请稍后重试');
            }
            throw err;
        });
    }

    function getEditorContent(docId) {
        if (!window.KBEditor || KBEditor.getCurrentDocId() !== docId) return null;
        var textarea = document.getElementById('markdownEditor');
        var titleInput = document.getElementById('docTitleInput');
        var content = textarea ? textarea.value.trim() : '';
        if (!content && titleInput) {
            content = titleInput.value.trim();
        }
        return content;
    }

    function ensureDocSaved(docId) {
        if (window.KBEditor && KBEditor.getCurrentDocId() === docId && KBEditor.isDirty()) {
            return KBEditor.saveDocument(false);
        }
        return Promise.resolve();
    }

    function applyContentToDocument(pending, successMessage) {
        if (!pending || !pending.content) return Promise.resolve();
        var docId = pending.docId;
        var content = pending.content;
        hideModal(pending.previewModal);

        var chain = Promise.resolve();
        if (window.KBEditor && KBEditor.getCurrentDocId() !== docId) {
            chain = KBEditor.loadDocument(docId, { skipDirtyCheck: true });
        }
        return chain.then(function() {
            if (window.KBEditor) {
                KBEditor.applyExtractedContent(content);
                return KBEditor.saveDocument(false);
            }
        }).then(function() {
            showNotification(successMessage, 'success');
        });
    }

    function startExtract(docId) {
        pendingExtract = { docId: docId, title: getDocTitle(docId) };
        document.getElementById('extractConfirmText').textContent =
            '将对「' + pendingExtract.title + '」进行知识抽取与整理，生成结构化 Markdown。是否继续？';
        showModal('extractConfirmModal');
    }

    function runExtract() {
        if (!pendingExtract) return;
        hideModal('extractConfirmModal');
        showAgentLoading('知识抽取中', '正在分析并整理「' + pendingExtract.title + '」...');

        apiFetchTimeout('/api/documents/' + pendingExtract.docId + '/extract/', {
            method: 'POST',
            body: JSON.stringify({}),
        }).then(function(data) {
            hideAgentLoading();
            pendingExtract.content = data.content;
            pendingExtract.contentHtml = data.content_html;
            pendingExtract.usedLlm = data.used_llm;
            pendingExtract.previewModal = 'extractPreviewModal';
            document.getElementById('extractPreviewBody').innerHTML = data.content_html || escapeHtml(data.content);
            document.getElementById('extractPreviewMeta').textContent = '整理结果预览 · 检查内容后，可替换原文';
            showModal('extractPreviewModal');
        }).catch(function(err) {
            hideAgentLoading();
            pendingExtract = null;
            showNotification(err.message, 'error');
        });
    }

    function rejectExtract() {
        pendingExtract = null;
        hideModal('extractPreviewModal');
        showNotification('已取消，原文档未修改', 'info');
    }

    function acceptExtract() {
        if (!pendingExtract || !pendingExtract.content) return;
        applyContentToDocument(pendingExtract, '已替换并保存文档')
            .then(function() { pendingExtract = null; })
            .catch(function(err) { showNotification(err.message || '保存失败', 'error'); });
    }

    function startExpand(docId) {
        pendingExpand = { docId: docId, title: getDocTitle(docId) };
        document.getElementById('expandConfirmText').textContent =
            '将基于「' + pendingExpand.title + '」中的内容，由 Agent 撰写一份完整的学习笔记。是否继续？';
        showModal('expandConfirmModal');
    }

    function runExpand() {
        if (!pendingExpand) return;
        hideModal('expandConfirmModal');
        showAgentLoading('撰写笔记中', 'Agent 正在根据「' + pendingExpand.title + '」撰写完整文档...');

        var docId = pendingExpand.docId;
        var body = {};
        var editorContent = getEditorContent(docId);
        if (editorContent !== null) {
            body.content = editorContent;
        }

        ensureDocSaved(docId)
            .then(function() {
                return apiFetchTimeout('/api/documents/' + docId + '/expand/', {
                    method: 'POST',
                    body: JSON.stringify(body),
                });
            })
            .then(function(data) {
                hideAgentLoading();
                pendingExpand.content = data.content;
                pendingExpand.contentHtml = data.content_html;
                pendingExpand.usedLlm = data.used_llm;
                pendingExpand.previewModal = 'expandPreviewModal';
                document.getElementById('expandPreviewBody').innerHTML = data.content_html || escapeHtml(data.content);
            document.getElementById('expandPreviewMeta').textContent = '学习笔记预览 · 检查内容后，可替换原文';
                showModal('expandPreviewModal');
            })
            .catch(function(err) {
                hideAgentLoading();
                pendingExpand = null;
                showNotification(err.message, 'error');
            });
    }

    function rejectExpand() {
        pendingExpand = null;
        hideModal('expandPreviewModal');
        showNotification('已取消，原文档未修改', 'info');
    }

    function acceptExpand() {
        if (!pendingExpand || !pendingExpand.content) return;
        applyContentToDocument(pendingExpand, '已完善并保存文档')
            .then(function() { pendingExpand = null; })
            .catch(function(err) { showNotification(err.message || '保存失败', 'error'); });
    }

    function cancelAgentTask() {
        pendingExtract = null;
        pendingExpand = null;
        hideAgentLoading();
        showNotification('已取消', 'info');
    }

    document.getElementById('extractConfirmYes').addEventListener('click', runExtract);
    document.getElementById('extractConfirmNo').addEventListener('click', function() {
        pendingExtract = null;
        hideModal('extractConfirmModal');
    });
    document.getElementById('extractRejectBtn').addEventListener('click', rejectExtract);
    document.getElementById('extractAcceptBtn').addEventListener('click', acceptExtract);

    document.getElementById('expandConfirmYes').addEventListener('click', runExpand);
    document.getElementById('expandConfirmNo').addEventListener('click', function() {
        pendingExpand = null;
        hideModal('expandConfirmModal');
    });
    document.getElementById('expandRejectBtn').addEventListener('click', rejectExpand);
    document.getElementById('expandAcceptBtn').addEventListener('click', acceptExpand);

    var cancelBtn = document.getElementById('agentLoadingCancel');
    if (cancelBtn) {
        cancelBtn.addEventListener('click', cancelAgentTask);
    }

    window.DocAgent = {
        startExtract: startExtract,
        startExpand: startExpand,
    };
})();
