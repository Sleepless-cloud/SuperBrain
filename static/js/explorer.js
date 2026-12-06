(function() {
    'use strict';

    var state = {
        tree: null,
        selectedType: null,
        selectedId: null,
        contextTarget: null,
        expanded: {},
        filter: '',
        multiSelectMode: false,
        checked: {},
        pendingMoveItems: [],
        categories: [],
        classifyDocId: null,
        importing: false,
    };

    var treeEl = document.getElementById('fsTree');
    var contextMenu = document.getElementById('contextMenu');
    var localImportInput = document.getElementById('localImportInput');
    var btnMultiSelect = document.getElementById('btnMultiSelect');

    function itemKey(type, id) {
        return type + ':' + id;
    }

    function isChecked(type, id) {
        return !!state.checked[itemKey(type, id)];
    }

    function getSelectedItems() {
        var items = [];
        Object.keys(state.checked).forEach(function(key) {
            if (!state.checked[key]) return;
            var parts = key.split(':');
            var node = treeEl.querySelector('.kb-tree-node[data-type="' + parts[0] + '"][data-id="' + parts[1] + '"]');
            items.push({
                type: parts[0],
                id: parseInt(parts[1], 10),
                depth: node ? parseInt(node.dataset.depth || '0', 10) : 0,
            });
        });
        return items;
    }

    function loadCategories() {
        return apiFetch('/api/categories/').then(function(data) {
            state.categories = data.categories || [];
        }).catch(function() {
            state.categories = [];
        });
    }

    function renderCategoryBadge(doc) {
        var name = doc.category || '未分类';
        var color = doc.category_color || '#a8a29e';
        if (name === '未分类') {
            return '<span class="kb-doc-category kb-doc-category-default">' + escapeHtml(name) + '</span>';
        }
        return '<span class="kb-doc-category" style="background:' + escapeHtml(color) + '">' +
            escapeHtml(name) + '</span>';
    }

    function refreshTree() {
        return apiFetch('/api/fs/tree/').then(function(data) {
            state.tree = data.tree;
            renderTree();
        }).catch(function(err) {
            treeEl.innerHTML = '<div class="p-3 text-danger">' + escapeHtml(err.message) + '</div>';
        });
    }

    function folderMatchesFilter(folder) {
        if (!state.filter) return true;
        var q = state.filter.toLowerCase();
        if (folder.name.toLowerCase().indexOf(q) >= 0) return true;
        if (folder.documents) {
            for (var i = 0; i < folder.documents.length; i++) {
                if (folder.documents[i].title.toLowerCase().indexOf(q) >= 0) return true;
            }
        }
        if (folder.children) {
            for (var j = 0; j < folder.children.length; j++) {
                if (folderMatchesFilter(folder.children[j])) return true;
            }
        }
        return false;
    }

    function renderCheck(type, id) {
        if (!state.multiSelectMode) return '';
        var checked = isChecked(type, id) ? ' checked' : '';
        return '<label class="kb-tree-check" onclick="event.stopPropagation()">' +
            '<input type="checkbox" class="kb-tree-checkbox" data-type="' + type + '" data-id="' + id + '"' + checked + '>' +
            '</label>';
    }

    function renderDocNode(doc, depth) {
        var active = !state.multiSelectMode && state.selectedType === 'doc' && state.selectedId === doc.id;
        var multiActive = state.multiSelectMode && isChecked('doc', doc.id);
        var hidden = state.filter && doc.title.toLowerCase().indexOf(state.filter.toLowerCase()) < 0;
        if (hidden) return '';
        return (
            '<div class="kb-tree-node kb-tree-doc' + (active ? ' active' : '') + (multiActive ? ' checked' : '') + '" ' +
            'style="padding-left:' + (depth * 16 + 12) + 'px" ' +
            'data-type="doc" data-id="' + doc.id + '" data-parent-id="' + (doc.folder_id || '') + '" data-depth="' + depth + '" role="button" tabindex="0" ' +
            'oncontextmenu="KBExplorer.showContextMenu(event, \'doc\', ' + doc.id + ', ' + (doc.folder_id || 'null') + ')">' +
            renderCheck('doc', doc.id) +
            '<i class="fas fa-file-alt"></i> ' +
            '<span class="kb-tree-label">' + escapeHtml(doc.title) + '</span>' +
            renderCategoryBadge(doc) +
            '<button type="button" class="ws-node-menu" aria-label="文档操作" title="文档操作"><i class="fas fa-ellipsis-h" aria-hidden="true"></i></button>' +
            '</div>'
        );
    }

    function renderFolderNode(folder, depth) {
        if (state.filter && !folderMatchesFilter(folder)) return '';
        var expanded = state.expanded[folder.id] === true;
        if (state.filter) expanded = true;
        var active = !state.multiSelectMode && state.selectedType === 'folder' && state.selectedId === folder.id;
        var multiActive = state.multiSelectMode && isChecked('folder', folder.id);
        var html = (
            '<div class="kb-tree-node kb-tree-folder' + (active ? ' active' : '') + (multiActive ? ' checked' : '') + '" ' +
            'style="padding-left:' + (depth * 16 + 12) + 'px" ' +
            'data-type="folder" data-id="' + folder.id + '" data-parent-id="' + (folder.parent_id || '') + '" data-depth="' + depth + '" role="button" tabindex="0" ' +
            'oncontextmenu="KBExplorer.showContextMenu(event, \'folder\', ' + folder.id + ', ' + (folder.parent_id || 'null') + ')">' +
            renderCheck('folder', folder.id) +
            '<span class="kb-tree-toggle" onclick="KBExplorer.toggleFolder(' + folder.id + ', event)">' +
            '<i class="fas fa-chevron-' + (expanded ? 'down' : 'right') + '"></i></span> ' +
            '<i class="fas fa-folder' + (expanded ? '-open' : '') + '"></i> ' +
            '<span class="kb-tree-label">' + escapeHtml(folder.name) + '</span>' +
            '<button type="button" class="ws-node-menu" aria-label="文件夹操作" title="文件夹操作"><i class="fas fa-ellipsis-h" aria-hidden="true"></i></button>' +
            '</div>'
        );
        if (expanded) {
            (folder.children || []).forEach(function(child) {
                html += renderFolderNode(child, depth + 1);
            });
            (folder.documents || []).forEach(function(doc) {
                html += renderDocNode(doc, depth + 1);
            });
        }
        return html;
    }

    function renderTree() {
        if (!state.tree) return;
        var docCount = (state.tree.documents || []).length, folderCount = 0;
        function countFolders(folders) {
            (folders || []).forEach(function(folder) {
                folderCount += 1;
                docCount += (folder.documents || []).length;
                countFolders(folder.children);
            });
        }
        countFolders(state.tree.folders);
        document.getElementById('libraryDocCount').textContent = docCount;
        document.getElementById('libraryFolderCount').textContent = folderCount;
        document.getElementById('librarySelectionBar').hidden = !state.multiSelectMode;
        document.getElementById('librarySelectionCount').textContent = '已选 ' + Object.keys(state.checked).length + ' 项';
        var html = '';
        (state.tree.folders || []).forEach(function(f) {
            html += renderFolderNode(f, 0);
        });
        (state.tree.documents || []).forEach(function(d) {
            html += renderDocNode(d, 0);
        });
        treeEl.innerHTML = html || '<div class="ws-empty-state"><span class="ws-icon mint"><i class="far fa-folder-open" aria-hidden="true"></i></span><p>' +
            (state.filter ? '没有匹配的文档或文件夹' : '这里还没有资料，试着导入一份文档。') + '</p></div>';
        bindTreeClicks();
    }

    function bindTreeClicks() {
        treeEl.querySelectorAll('.kb-tree-node').forEach(function(node) {
            node.addEventListener('click', function(e) {
                if (e.target.closest('.kb-tree-toggle') || e.target.closest('.kb-tree-check')) return;
                var type = node.dataset.type;
                var id = parseInt(node.dataset.id, 10);
                if (e.target.closest('.ws-node-menu')) {
                    showContextMenu(e, type, id, parseInt(node.dataset.parentId, 10) || null);
                    return;
                }
                if (state.multiSelectMode) {
                    toggleItemCheck(type, id);
                    return;
                }
                selectNode(type, id);
                if (type === 'doc' && window.KBEditor) {
                    KBEditor.loadDocument(id);
                }
            });
            node.addEventListener('keydown', function(event) {
                if (event.target === node && (event.key === 'Enter' || event.key === ' ')) {
                    event.preventDefault();
                    node.click();
                }
            });
        });
        treeEl.querySelectorAll('.kb-tree-checkbox').forEach(function(cb) {
            cb.addEventListener('change', function(e) {
                e.stopPropagation();
                setItemCheck(cb.dataset.type, parseInt(cb.dataset.id, 10), cb.checked);
            });
        });
    }

    function setItemCheck(type, id, on) {
        var key = itemKey(type, id);
        if (on) state.checked[key] = true;
        else delete state.checked[key];
        renderTree();
    }

    function toggleItemCheck(type, id) {
        setItemCheck(type, id, !isChecked(type, id));
    }

    function selectNode(type, id) {
        state.selectedType = type;
        state.selectedId = id;
        renderTree();
    }

    function toggleFolder(folderId, event) {
        event.stopPropagation();
        state.expanded[folderId] = !state.expanded[folderId];
        renderTree();
    }

    function expandPathToFolder(folderId) {
        if (!folderId || !state.tree) return;
        var parentMap = {};
        function walk(folders, parentId) {
            (folders || []).forEach(function(f) {
                parentMap[f.id] = parentId;
                walk(f.children, f.id);
            });
        }
        walk(state.tree.folders, null);
        var current = folderId;
        while (current) {
            state.expanded[current] = true;
            current = parentMap[current];
        }
    }

    function expandPathToDoc(docId) {
        var doc = findDocInTree(docId);
        if (doc && doc.folder_id) {
            expandPathToFolder(doc.folder_id);
        }
    }

    function toggleMultiSelectMode() {
        state.multiSelectMode = !state.multiSelectMode;
        if (!state.multiSelectMode) state.checked = {};
        btnMultiSelect.classList.toggle('active', state.multiSelectMode);
        renderTree();
    }

    function findFolderInTree(folderId, callback) {
        function walk(folders) {
            (folders || []).forEach(function(f) {
                if (f.id === folderId) callback(f);
                walk(f.children);
            });
        }
        if (state.tree) walk(state.tree.folders);
    }

    function getExcludedTargetFolderIds(moveItems) {
        var exclude = new Set();
        moveItems.forEach(function(item) {
            if (item.type !== 'folder') return;
            findFolderInTree(item.id, function(folder) {
                function collectDesc(f) {
                    exclude.add(f.id);
                    (f.children || []).forEach(collectDesc);
                }
                collectDesc(folder);
            });
        });
        return exclude;
    }

    function buildFolderOptions(folders, depth, excludeIds) {
        var html = '';
        (folders || []).forEach(function(f) {
            if (excludeIds.has(f.id)) return;
            var prefix = depth ? '\u3000'.repeat(depth) + '└ ' : '';
            html += '<option value="' + f.id + '">' + escapeHtml(prefix + f.name) + '</option>';
            html += buildFolderOptions(f.children, depth + 1, excludeIds);
        });
        return html;
    }

    function openMoveModal(items) {
        if (!items || !items.length) {
            showNotification('请先选择要移动的文档或文件夹', 'warning');
            return;
        }
        state.pendingMoveItems = items;
        var exclude = getExcludedTargetFolderIds(items);
        var select = document.getElementById('moveTargetSelect');
        select.innerHTML = '<option value="">根目录</option>' +
            buildFolderOptions(state.tree && state.tree.folders, 0, exclude);
        document.getElementById('moveModalHint').textContent =
            '已选 ' + items.length + ' 项，请选择目标文件夹（不能移动到自身或其子文件夹内）';
        $('#moveModal').modal('show');
    }

    function confirmMove() {
        var items = state.pendingMoveItems;
        if (!items.length) return;
        var targetVal = document.getElementById('moveTargetSelect').value;
        var targetFolderId = targetVal ? parseInt(targetVal, 10) : null;
        var btn = document.getElementById('moveModalConfirm');
        btn.disabled = true;
        apiFetch('/api/fs/move/', {
            method: 'POST',
            body: JSON.stringify({
                target_folder_id: targetFolderId,
                items: items.map(function(i) { return { type: i.type, id: i.id, depth: i.depth }; }),
            }),
        }).then(function(data) {
            $('#moveModal').modal('hide');
            showNotification('已移动 ' + data.moved + ' 项', 'success');
            state.checked = {};
            state.pendingMoveItems = [];
            refreshTree();
        }).catch(function(err) {
            showNotification(err.message, 'error');
        }).finally(function() {
            btn.disabled = false;
        });
    }

    function hideContextMenu() {
        contextMenu.style.display = 'none';
        state.contextTarget = null;
    }

    function configureContextMenu(type) {
        var renameBtn = contextMenu.querySelector('[data-action="rename"]');
        var deleteBtn = contextMenu.querySelector('[data-action="delete"]');
        var moveBtn = contextMenu.querySelector('[data-action="move"]');
        var classifyBtn = contextMenu.querySelector('[data-action="classify"]');
        var extractBtn = contextMenu.querySelector('[data-action="extract-knowledge"]');
        var expandBtn = contextMenu.querySelector('[data-action="expand-document"]');
        var newDocBtn = contextMenu.querySelector('[data-action="new-doc"]');
        var newFolderBtn = contextMenu.querySelector('[data-action="new-folder"]');
        var importBtn = contextMenu.querySelector('[data-action="import-local"]');
        var hr = contextMenu.querySelector('hr');

        if (state.multiSelectMode) {
            [newDocBtn, newFolderBtn, importBtn, extractBtn, expandBtn, classifyBtn, renameBtn].forEach(function(btn) {
                if (btn) btn.style.display = 'none';
            });
            if (moveBtn) moveBtn.style.display = 'block';
            if (deleteBtn) deleteBtn.style.display = 'block';
            if (hr) hr.style.display = 'none';
            return;
        }

        [newDocBtn, newFolderBtn, importBtn].forEach(function(btn) {
            if (btn) btn.style.display = 'block';
        });
        renameBtn.style.display = type === 'root' ? 'none' : 'block';
        deleteBtn.style.display = type === 'root' ? 'none' : 'block';
        if (moveBtn) moveBtn.style.display = type === 'root' ? 'none' : 'block';
        if (classifyBtn) classifyBtn.style.display = type === 'doc' ? 'block' : 'none';
        if (extractBtn) extractBtn.style.display = type === 'doc' ? 'block' : 'none';
        if (expandBtn) expandBtn.style.display = type === 'doc' ? 'block' : 'none';
        if (hr) hr.style.display = 'block';
    }

    function showContextMenu(event, type, id, parentId) {
        event.preventDefault();
        event.stopPropagation();
        state.contextTarget = { type: type, id: id, parentId: parentId };
        if (!state.multiSelectMode) selectNode(type, id);
        configureContextMenu(type);

        contextMenu.style.display = 'block';
        var x = event.clientX, y = event.clientY;
        contextMenu.style.left = x + 'px';
        contextMenu.style.top = y + 'px';

        requestAnimationFrame(function() {
            var rect = contextMenu.getBoundingClientRect();
            if (rect.right > window.innerWidth) contextMenu.style.left = (x - rect.width) + 'px';
            if (rect.bottom > window.innerHeight) contextMenu.style.top = (y - rect.height) + 'px';
        });
    }

    function showContextMenuOnBlank(event) {
        if (event.target.closest('.kb-tree-node')) return;
        showContextMenu(event, 'root', null, null);
    }

    function promptInput(title, defaultValue) {
        return new Promise(function(resolve) {
            document.getElementById('promptModalTitle').textContent = title;
            var input = document.getElementById('promptModalInput');
            input.value = defaultValue || '';
            $('#promptModal').modal('show');
            setTimeout(function() { input.focus(); input.select(); }, 300);

            function cleanup() {
                document.getElementById('promptModalOk').removeEventListener('click', onOk);
                input.removeEventListener('keydown', onKey);
                $('#promptModal').off('hidden.bs.modal', onCancel);
            }
            function onOk() {
                var val = input.value.trim();
                cleanup();
                $('#promptModal').modal('hide');
                resolve(val);
            }
            function onKey(e) {
                if (e.key === 'Enter' && !e.isComposing) onOk();
            }
            function onCancel() { cleanup(); resolve(''); }
            document.getElementById('promptModalOk').addEventListener('click', onOk);
            input.addEventListener('keydown', onKey);
            $('#promptModal').one('hidden.bs.modal', onCancel);
        });
    }

    function openClassifyModal(docId) {
        state.classifyDocId = docId;
        var node = treeEl.querySelector('.kb-tree-doc[data-id="' + docId + '"] .kb-tree-label');
        var title = node ? node.textContent.trim() : '文档';
        document.getElementById('classifyModalHint').textContent = '为「' + title + '」选择分类';
        var select = document.getElementById('classifyCategorySelect');
        select.innerHTML = state.categories.map(function(cat) {
            return '<option value="' + cat.id + '">' + escapeHtml(cat.name) + '</option>';
        }).join('');
        var docNode = findDocInTree(docId);
        if (docNode && docNode.category_id) {
            select.value = String(docNode.category_id);
        }
        $('#classifyModal').modal('show');
    }

    function findDocInTree(docId) {
        var found = null;
        function scanDocs(docs) {
            (docs || []).forEach(function(d) {
                if (d.id === docId) found = d;
            });
        }
        function walk(folders) {
            (folders || []).forEach(function(f) {
                scanDocs(f.documents);
                walk(f.children);
            });
        }
        if (state.tree) {
            scanDocs(state.tree.documents);
            walk(state.tree.folders);
        }
        return found;
    }

    function confirmClassify() {
        if (!state.classifyDocId) return;
        var catId = parseInt(document.getElementById('classifyCategorySelect').value, 10);
        apiFetch('/api/documents/' + state.classifyDocId + '/meta/', {
            method: 'POST',
            body: JSON.stringify({ category_id: catId }),
        }).then(function() {
            $('#classifyModal').modal('hide');
            showNotification('分类已更新', 'success');
            state.classifyDocId = null;
            refreshTree();
        }).catch(function(err) {
            showNotification(err.message, 'error');
        });
    }

    function getContextFolderId(target) {
        var t = target !== undefined ? target : state.contextTarget;
        if (!t) return null;
        if (t.type === 'folder') return t.id;
        if (t.type === 'doc') return t.parentId;
        return null;
    }

    function handleContextAction(action) {
        var t = state.contextTarget;
        hideContextMenu();
        var folderId = getContextFolderId(t);

        if (action === 'new-doc') {
            promptInput('新建文档名称', '未命名文档').then(function(name) {
                if (!name) return;
                if (window.KBEditor) {
                    KBEditor.createDocument(folderId, name);
                }
            });
        } else if (action === 'new-folder') {
            promptInput('新建文件夹名称', '新建文件夹').then(function(name) {
                if (!name) return;
                apiFetch('/api/fs/folders/', {
                    method: 'POST',
                    body: JSON.stringify({ name: name, parent_id: folderId }),
                }).then(function() {
                    showNotification('文件夹已创建', 'success');
                    refreshTree();
                }).catch(function(err) { showNotification(err.message, 'error'); });
            });
        } else if (action === 'import-local') {
            localImportInput.dataset.folderId = folderId || '';
            localImportInput.click();
        } else if (action === 'classify') {
            if (!t || t.type !== 'doc') return;
            if (!state.categories.length) {
                loadCategories().then(function() { openClassifyModal(t.id); });
            } else {
                openClassifyModal(t.id);
            }
        } else if (action === 'move') {
            if (state.multiSelectMode) {
                var moveItems = getSelectedItems();
                if (!moveItems.length) {
                    showNotification('请先选择要移动的文档或文件夹', 'warning');
                    return;
                }
                openMoveModal(moveItems);
                return;
            }
            if (!t || t.type === 'root') return;
            openMoveModal([{ type: t.type, id: t.id, depth: 0 }]);
        } else if (action === 'extract-knowledge') {
            if (!t || t.type !== 'doc') return;
            if (window.DocAgent) DocAgent.startExtract(t.id);
        } else if (action === 'expand-document') {
            if (!t || t.type !== 'doc') return;
            if (window.DocAgent) DocAgent.startExpand(t.id);
        } else if (action === 'rename') {
            if (!t || t.type === 'root') return;
            var currentName = '';
            if (t.type === 'folder') {
                var folderNode = treeEl.querySelector('[data-type="folder"][data-id="' + t.id + '"] .kb-tree-label');
                if (folderNode) currentName = folderNode.textContent.trim();
            } else {
                var docNode = treeEl.querySelector('[data-type="doc"][data-id="' + t.id + '"] .kb-tree-label');
                if (docNode) currentName = docNode.textContent.trim();
            }
            promptInput('重命名', currentName).then(function(name) {
                if (!name) return;
                var req = t.type === 'folder'
                    ? apiFetch('/api/fs/folders/' + t.id + '/', { method: 'PUT', body: JSON.stringify({ name: name }) })
                    : apiFetch('/api/documents/' + t.id + '/rename/', { method: 'PUT', body: JSON.stringify({ title: name }) });
                req.then(function() {
                    showNotification('已重命名', 'success');
                    refreshTree();
                }).catch(function(err) { showNotification(err.message, 'error'); });
            });
        } else if (action === 'delete') {
            if (state.multiSelectMode) {
                var delItems = getSelectedItems();
                if (!delItems.length) {
                    showNotification('请先选择要删除的文档或文件夹', 'warning');
                    return;
                }
                if (!confirm('确定删除选中的 ' + delItems.length + ' 项？')) return;
                var chain = Promise.resolve();
                delItems.forEach(function(item) {
                    chain = chain.then(function() {
                        var url = item.type === 'folder'
                            ? '/api/fs/folders/' + item.id + '/delete/'
                            : '/api/documents/' + item.id + '/delete/';
                        return apiFetch(url, { method: 'DELETE' }).then(function() {
                            if (item.type === 'doc' && window.KBEditor && KBEditor.getCurrentDocId() === item.id) {
                                document.getElementById('editorPanel').style.display = 'none';
                                document.getElementById('editorEmpty').style.display = 'flex';
                            }
                        });
                    });
                });
                chain.then(function() {
                    showNotification('已删除 ' + delItems.length + ' 项', 'success');
                    state.checked = {};
                    refreshTree();
                }).catch(function(err) { showNotification(err.message, 'error'); });
                return;
            }
            if (!t || t.type === 'root') return;
            var msg = t.type === 'folder' ? '确定删除此文件夹及其全部内容？' : '确定删除此文档？';
            if (!confirm(msg)) return;
            var delReq = t.type === 'folder'
                ? apiFetch('/api/fs/folders/' + t.id + '/delete/', { method: 'DELETE' })
                : apiFetch('/api/documents/' + t.id + '/delete/', { method: 'DELETE' });
            delReq.then(function() {
                showNotification('已删除', 'success');
                if (t.type === 'doc' && window.KBEditor && KBEditor.getCurrentDocId() === t.id) {
                    document.getElementById('editorPanel').style.display = 'none';
                    document.getElementById('editorEmpty').style.display = 'flex';
                }
                refreshTree();
            }).catch(function(err) { showNotification(err.message, 'error'); });
        }
    }

    function importLocalFiles(files, folderId) {
        if (state.importing) return;
        var list = Array.from(files).filter(function(file) { return /\.(pdf|docx|md|markdown|txt)$/i.test(file.name); });
        if (!list.length) { showNotification('请选择 PDF、DOCX、Markdown 或 TXT 文件', 'info'); return; }
        state.importing = true;
        var progress = document.getElementById('libraryImportStatus');
        progress.dataset.active = 'true';
        document.querySelectorAll('[data-library-action="import-local"]').forEach(function(button) { button.disabled = true; });
        var chain = Promise.resolve();
        list.forEach(function(file, index) {
            chain = chain.then(function() {
                progress.textContent = '正在导入 ' + (index + 1) + '/' + list.length + ' · ' + file.name;
                var fd = new FormData();
                fd.append('file', file);
                if (folderId) fd.append('folder_id', folderId);
                return fetch('/api/documents/upload/', {
                    method: 'POST',
                    headers: { 'X-CSRFToken': getCsrfToken() },
                    body: fd,
                }).then(function(r) { return r.json(); }).then(function(data) {
                    if (!data.success) throw new Error(data.message || '上传失败');
                });
            });
        });
        return chain.then(function() {
            showNotification('已导入 ' + list.length + ' 份文档', 'success');
        }).catch(function(err) { showNotification(err.message, 'error'); }).finally(function() {
            state.importing = false;
            progress.dataset.active = 'false';
            progress.textContent = 'PDF、Word、Markdown、TXT 都可以收藏在这里';
            document.querySelectorAll('[data-library-action="import-local"]').forEach(function(button) { button.disabled = false; });
            return refreshTree();
        });
    }

    contextMenu.querySelectorAll('button').forEach(function(btn) {
        btn.addEventListener('click', function(e) {
            e.stopPropagation();
            handleContextAction(btn.dataset.action);
        });
    });

    document.addEventListener('click', function(e) {
        if (e.target.closest('#contextMenu')) return;
        hideContextMenu();
    });
    document.addEventListener('scroll', hideContextMenu, true);
    treeEl.addEventListener('contextmenu', showContextMenuOnBlank);

    document.getElementById('btnRefreshTree').addEventListener('click', refreshTree);
    function selectionContext() {
        if (state.selectedType === 'folder') return { type: 'folder', id: state.selectedId };
        if (state.selectedType === 'doc') {
            var doc = findDocInTree(state.selectedId);
            return { type: 'doc', id: state.selectedId, parentId: doc ? doc.folder_id : null };
        }
        return { type: 'root', id: null, parentId: null };
    }
    document.querySelectorAll('[data-library-action]').forEach(function(button) {
        button.addEventListener('click', function() {
            state.contextTarget = selectionContext();
            handleContextAction(button.dataset.libraryAction);
        });
    });
    var layout = document.querySelector('.kb-explorer-layout');
    var dragDepth = 0;
    layout.addEventListener('dragenter', function(event) {
        if (Array.from(event.dataTransfer.types || []).indexOf('Files') < 0) return;
        event.preventDefault(); dragDepth += 1; layout.classList.add('is-dragging');
    });
    layout.addEventListener('dragover', function(event) {
        if (Array.from(event.dataTransfer.types || []).indexOf('Files') < 0) return;
        event.preventDefault(); event.dataTransfer.dropEffect = 'copy';
    });
    layout.addEventListener('dragleave', function() {
        dragDepth = Math.max(0, dragDepth - 1);
        if (!dragDepth) layout.classList.remove('is-dragging');
    });
    layout.addEventListener('drop', function(event) {
        if (!event.dataTransfer.files.length) return;
        event.preventDefault(); dragDepth = 0; layout.classList.remove('is-dragging');
        importLocalFiles(event.dataTransfer.files, getContextFolderId(selectionContext()));
    });
    document.getElementById('treeFilter').addEventListener('input', function(e) {
        state.filter = e.target.value.trim();
        renderTree();
    });

    if (btnMultiSelect) {
        btnMultiSelect.addEventListener('click', toggleMultiSelectMode);
    }
    document.getElementById('moveModalConfirm').addEventListener('click', confirmMove);
    document.getElementById('classifyModalConfirm').addEventListener('click', confirmClassify);

    localImportInput.addEventListener('change', function() {
        if (!localImportInput.files.length) return;
        importLocalFiles(localImportInput.files, localImportInput.dataset.folderId || '');
        localImportInput.value = '';
    });

    window.KBExplorer = {
        refreshTree: refreshTree,
        selectNode: selectNode,
        toggleFolder: toggleFolder,
        showContextMenu: showContextMenu,
    };

    loadCategories().then(function() {
        refreshTree().then(function() {
            var params = new URLSearchParams(window.location.search);
            var docParam = params.get('doc');
            if (docParam && window.KBEditor) {
                var docId = parseInt(docParam, 10);
                if (docId) {
                    expandPathToDoc(docId);
                    selectNode('doc', docId);
                    var loadOpts = { skipDirtyCheck: true };
                    var offset = params.get('offset');
                    var anchor = params.get('anchor');
                    var query = params.get('q');
                    var chunkId = params.get('chunk');
                    if (offset) loadOpts.offset = offset;
                    if (anchor) loadOpts.anchor = anchor;
                    if (query) loadOpts.query = query;

                    function openDoc(opts) {
                        KBEditor.loadDocument(docId, opts);
                    }

                    if (chunkId && !anchor && !query) {
                        apiFetch('/api/documents/' + docId + '/chunks/' + chunkId + '/location/')
                            .then(function(data) {
                                loadOpts.offset = data.char_offset;
                                loadOpts.anchor = data.anchor;
                                openDoc(loadOpts);
                            })
                            .catch(function() { openDoc(loadOpts); });
                    } else {
                        openDoc(loadOpts);
                    }
                }
            }
        });
    });
})();
