(function() {
    'use strict';

    var SLASH_COMMANDS = [
        { cmd: '/h1', label: '一级标题', insert: '# ', cursor: 2 },
        { cmd: '/h2', label: '二级标题', insert: '## ', cursor: 3 },
        { cmd: '/h3', label: '三级标题', insert: '### ', cursor: 4 },
        { cmd: '/eq', label: '公式块', insert: '$$\n\n$$', cursor: 3 },
        { cmd: '/code', label: '代码块', insert: '```\n\n```', cursor: 4 },
    ];

    var state = {
        docId: null,
        dirty: false,
        previewMode: false,
        saveTimer: null,
    };

    var editor = document.getElementById('markdownEditor');
    var preview = document.getElementById('markdownPreview');
    var slashMenu = document.getElementById('slashMenu');

    var mathStore = [];

    if (editor && window.marked) {
        marked.setOptions({ breaks: true, gfm: true });
    }

    /** 在 Markdown 解析前抽出公式，避免 _ 等符号被当成强调语法 */
    function protectMath(text) {
        mathStore = [];
        var processed = text || '';

        processed = processed.replace(/\$\$([\s\S]+?)\$\$/g, function(_, math) {
            var id = mathStore.length;
            mathStore.push({ math: math.trim(), display: true });
            return '\n\n`MMATH' + id + 'MMATH`\n\n';
        });

        processed = processed.replace(/\$([^\$\n]+?)\$/g, function(_, math) {
            var id = mathStore.length;
            mathStore.push({ math: math.trim(), display: false });
            return '`MMATH' + id + 'MMATH`';
        });

        return processed;
    }

    function renderMathItem(item) {
        if (!window.katex) {
            return item.display ? '$$' + item.math + '$$' : '$' + item.math + '$';
        }
        try {
            return katex.renderToString(item.math, {
                displayMode: item.display,
                throwOnError: false,
                strict: 'ignore',
                trust: true,
            });
        } catch (e) {
            return '<code class="math-error">' + escapeHtml(item.math) + '</code>';
        }
    }

    function restoreMath(html) {
        return html.replace(/<code>MMATH(\d+)MMATH<\/code>/g, function(_, idStr) {
            var item = mathStore[parseInt(idStr, 10)];
            if (!item) return _;
            var rendered = renderMathItem(item);
            if (item.display) {
                return '<div class="math-display">' + rendered + '</div>';
            }
            return '<span class="math-inline">' + rendered + '</span>';
        });
    }

    function renderMarkdown(text) {
        var counter = document.getElementById('editorCharCount');
        if (counter) counter.textContent = Array.from(text || '').length.toLocaleString();
        var breadcrumb = document.getElementById('documentTitleBreadcrumb');
        if (breadcrumb) breadcrumb.textContent = document.getElementById('docTitleInput').value || '未命名文档';
        if (!preview) return;
        if (!window.marked) {
            preview.textContent = text || '';
            return;
        }
        try {
            var html = marked.parse(protectMath(text || ''));
            preview.innerHTML = restoreMath(html);
        } catch (err) {
            preview.textContent = text || '';
            console.error('Markdown render failed:', err);
        }
    }

    function updatePreviewChrome() {
        var btn = document.getElementById('btnTogglePreview');
        var label = document.getElementById('previewLabel');
        var icon = document.getElementById('previewIcon');
        if (!btn) return;
        if (state.previewMode) {
            btn.classList.add('active');
            if (label) label.textContent = '编辑';
            if (icon) icon.className = 'fas fa-pen';
        } else {
            btn.classList.remove('active');
            if (label) label.textContent = '阅读';
            if (icon) icon.className = 'fas fa-eye';
        }
    }

    function setSaveStatus(text, type) {
        var el = document.getElementById('saveStatus');
        if (!el) return;
        el.textContent = text || '';
        el.className = 'kb-save-status' + (type ? ' kb-save-' + type : '');
    }

    function showEditor(show) {
        document.getElementById('editorEmpty').style.display = show ? 'none' : 'flex';
        document.getElementById('editorPanel').style.display = show ? 'flex' : 'none';
    }

    function setPreviewMode(on) {
        state.previewMode = !!on;
        var body = document.getElementById('editorBody');
        if (state.previewMode) {
            body.classList.add('preview-mode');
            renderMarkdown(editor.value);
        } else {
            body.classList.remove('preview-mode');
        }
        updatePreviewChrome();
    }

    function wrapFirstMatch(root, needle) {
        if (!root || !needle || needle.length < 2) return false;
        var nodes = [];
        var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        var n;
        while (n = walker.nextNode()) nodes.push(n);

        var lowerNeedle = needle.toLowerCase();
        for (var i = 0; i < nodes.length; i++) {
            var node = nodes[i];
            var text = node.textContent;
            var idx = text.toLowerCase().indexOf(lowerNeedle);
            if (idx < 0) continue;

            var before = text.slice(0, idx);
            var match = text.slice(idx, idx + needle.length);
            var after = text.slice(idx + needle.length);
            var parent = node.parentNode;
            var mark = document.createElement('mark');
            mark.className = 'kb-search-anchor';
            mark.textContent = match;

            if (before) parent.insertBefore(document.createTextNode(before), node);
            parent.insertBefore(mark, node);
            if (after) parent.insertBefore(document.createTextNode(after), node);
            parent.removeChild(node);

            mark.scrollIntoView({ behavior: 'smooth', block: 'center' });
            return true;
        }
        return false;
    }

    function scrollToLocation(options) {
        options = options || {};
        var offset = parseInt(options.offset, 10) || 0;
        var anchor = (options.anchor || '').trim();
        var query = (options.query || '').trim();
        var text = editor.value;

        var findText = query || anchor;
        if (findText) {
            var idx = text.toLowerCase().indexOf(findText.toLowerCase(), Math.max(0, offset - 120));
            if (idx >= 0) offset = idx;
        }

        setPreviewMode(true);
        renderMarkdown(text);

        var candidates = [];
        if (query) candidates.push(query);
        if (anchor && anchor !== query) candidates.push(anchor);
        candidates.push(text.substring(offset, offset + 30).replace(/[#*`_\[\]()]/g, ' ').trim());

        for (var c = 0; c < candidates.length; c++) {
            var needle = (candidates[c] || '').replace(/\s+/g, ' ').trim();
            if (needle.length < 2) continue;
            for (var len = Math.min(needle.length, 30); len >= 4; len--) {
                if (wrapFirstMatch(preview, needle.substring(0, len))) {
                    return;
                }
            }
        }
    }

    function loadDocument(docId, options) {
        options = options || {};
        if (state.dirty && !options.skipDirtyCheck && !confirm('当前文档未保存，确定切换？')) {
            return Promise.reject(new Error('已取消'));
        }
        return apiFetch('/api/documents/' + docId + '/').then(function(data) {
            state.docId = docId;
            document.getElementById('docTeamLink').href = '/studio/?doc=' + docId + '&goal=' + encodeURIComponent('请帮我理解《' + data.document.title + '》的核心内容，辨析容易混淆的部分，并建立有原文依据的回忆题。');
            state.dirty = false;
            document.getElementById('docTitleInput').value = data.document.title;
            editor.value = data.markdown_content || '';
            renderMarkdown(editor.value);
            setPreviewMode(true);
            showEditor(true);
            setSaveStatus('已加载', 'ok');
            if (window.KBExplorer) KBExplorer.selectNode('doc', docId);
            if (options.offset || options.anchor || options.query) {
                setTimeout(function() {
                    scrollToLocation(options);
                }, 80);
            }
            return data;
        }).catch(function(err) {
            showNotification(err.message, 'error');
            throw err;
        });
    }

    function applyExtractedContent(content) {
        if (!state.docId) return;
        editor.value = content || '';
        state.dirty = true;
        setPreviewMode(true);
        renderMarkdown(editor.value);
        showEditor(true);
        setSaveStatus('知识已抽取，请检查后保存', 'pending');
    }

    function saveDocument(silent) {
        if (!state.docId) return Promise.resolve();
        var content = editor.value;
        var title = document.getElementById('docTitleInput').value.trim();
        setSaveStatus('保存中...', 'pending');
        return apiFetch('/api/documents/' + state.docId + '/content/', {
            method: 'PUT',
            body: JSON.stringify({ content: content }),
        }).then(function() {
            if (title) {
                return apiFetch('/api/documents/' + state.docId + '/rename/', {
                    method: 'PUT',
                    body: JSON.stringify({ title: title }),
                });
            }
        }).then(function() {
            state.dirty = false;
            setSaveStatus(silent ? '已自动保存' : '已保存', 'ok');
            if (window.KBExplorer) KBExplorer.refreshTree();
        }).catch(function(err) {
            setSaveStatus('保存失败', 'error');
            if (!silent) showNotification(err.message, 'error');
            throw err;
        });
    }

    function scheduleAutoSave() {
        clearTimeout(state.saveTimer);
        state.saveTimer = setTimeout(function() {
            if (state.dirty && state.docId) saveDocument(true);
        }, 2000);
    }

    function deleteCurrentDoc() {
        if (!state.docId || !confirm('确定删除此文档？')) return;
        apiFetch('/api/documents/' + state.docId + '/delete/', { method: 'DELETE' })
            .then(function() {
                showNotification('文档已删除', 'success');
                state.docId = null;
                state.dirty = false;
                editor.value = '';
                showEditor(false);
                if (window.KBExplorer) KBExplorer.refreshTree();
            })
            .catch(function(err) { showNotification(err.message, 'error'); });
    }

    function createDocument(folderId, title) {
        return apiFetch('/api/documents/create/', {
            method: 'POST',
            body: JSON.stringify({
                title: title || '未命名文档',
                folder_id: folderId || null,
                content: '',
            }),
        }).then(function(data) {
            if (window.KBExplorer) KBExplorer.refreshTree().then(function() {
                loadDocument(data.document.id);
            });
            return data.document;
        });
    }

    function getCaretLineInfo() {
        var pos = editor.selectionStart;
        var text = editor.value.substring(0, pos);
        var lineStart = text.lastIndexOf('\n') + 1;
        var lineText = editor.value.substring(lineStart, pos);
        return { pos: pos, lineStart: lineStart, lineText: lineText };
    }

    function applySlashCommand(item) {
        var info = getCaretLineInfo();
        var slashMatch = info.lineText.match(/^\/(\w*)$/);
        if (!slashMatch) return;
        var before = editor.value.substring(0, info.lineStart);
        var after = editor.value.substring(info.pos);
        editor.value = before + item.insert + after;
        var newPos = info.lineStart + item.cursor;
        editor.focus();
        editor.setSelectionRange(newPos, newPos);
        slashMenu.style.display = 'none';
        state.dirty = true;
        setSaveStatus('未保存', 'pending');
        renderMarkdown(editor.value);
        scheduleAutoSave();
    }

    function updateSlashMenu() {
        var info = getCaretLineInfo();
        var match = info.lineText.match(/^\/(\w*)$/);
        if (!match) {
            slashMenu.style.display = 'none';
            return;
        }
        var query = match[1].toLowerCase();
        var filtered = SLASH_COMMANDS.filter(function(c) {
            return c.cmd.substring(1).indexOf(query) === 0;
        });
        if (!filtered.length) {
            slashMenu.style.display = 'none';
            return;
        }
        slashMenu.innerHTML = filtered.map(function(c, i) {
            return '<li data-idx="' + i + '"><code>' + c.cmd + '</code> ' + escapeHtml(c.label) + '</li>';
        }).join('');
        slashMenu.style.display = 'block';
        slashMenu._items = filtered;
    }

    if (editor) {
        editor.addEventListener('input', function() {
            state.dirty = true;
            setSaveStatus('未保存', 'pending');
            updateSlashMenu();
            if (state.previewMode) renderMarkdown(editor.value);
            scheduleAutoSave();
        });

        editor.addEventListener('keydown', function(e) {
            if (slashMenu.style.display !== 'none') {
                if (e.key === 'Enter' && slashMenu._items && slashMenu._items.length) {
                    e.preventDefault();
                    applySlashCommand(slashMenu._items[0]);
                    return;
                }
                if (e.key === 'Escape') {
                    slashMenu.style.display = 'none';
                }
            }
            if ((e.ctrlKey || e.metaKey) && e.key === 's') {
                e.preventDefault();
                saveDocument(false);
            }
        });

        slashMenu.addEventListener('click', function(e) {
            var li = e.target.closest('li');
            if (!li || !slashMenu._items) return;
            applySlashCommand(slashMenu._items[parseInt(li.dataset.idx, 10)]);
        });
    }

    document.getElementById('btnSaveDoc').addEventListener('click', function() { saveDocument(false); });
    document.getElementById('btnDeleteDoc').addEventListener('click', deleteCurrentDoc);
    document.getElementById('btnTogglePreview').addEventListener('click', function() {
        setPreviewMode(!state.previewMode);
    });
    updatePreviewChrome();

    document.getElementById('docTitleInput').addEventListener('input', function() {
        var breadcrumb = document.getElementById('documentTitleBreadcrumb');
        if (breadcrumb) breadcrumb.textContent = this.value || '未命名文档';
        state.dirty = true;
        setSaveStatus('未保存', 'pending');
        scheduleAutoSave();
    });

    window.KBEditor = {
        scrollToLocation: scrollToLocation,
        loadDocument: loadDocument,
        createDocument: createDocument,
        saveDocument: saveDocument,
        applyExtractedContent: applyExtractedContent,
        getCurrentDocId: function() { return state.docId; },
        isDirty: function() { return state.dirty; },
    };
})();
