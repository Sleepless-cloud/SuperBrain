(function() {
    'use strict';

    var categories = [];
    var relationsData = null;
    var searchTimer = null;
    var categoryFilter = '';
    var minStrength = 0.3;
    var currentView = 'links';
    var selectedDocId = null;
    var selectedTag = null;
    var docSearchQuery = '';

    var categoryListEl = document.getElementById('categoryList');
    var categoryFilterEl = document.getElementById('relationCategoryFilter');
    var minStrengthEl = document.getElementById('relationMinStrength');
    var relationsSubtitleEl = document.getElementById('relationsSubtitle');
    var relationsStatsEl = document.getElementById('relationsStats');
    var relationsTableBody = document.getElementById('relationsTableBody');
    var linksEmptyEl = document.getElementById('linksEmpty');
    var relationDocListEl = document.getElementById('relationDocList');
    var relationDocDetailEl = document.getElementById('relationDocDetail');
    var relationTagGridEl = document.getElementById('relationTagGrid');
    var relationTagDetailEl = document.getElementById('relationTagDetail');

    function strengthBar(pct) {
        var value = Math.max(0, Math.min(100, pct || 0));
        return (
            '<div class="kb-strength-cell">' +
                '<div class="kb-strength-bar"><span style="width:' + value + '%"></span></div>' +
                '<span class="kb-strength-value">' + value + '%</span>' +
            '</div>'
        );
    }

    function docLinkCell(title, category, docId) {
        return (
            '<button type="button" class="kb-doc-link" data-doc-id="' + docId + '">' +
                '<span class="kb-doc-link-title">' + escapeHtml(title) + '</span>' +
                '<span class="kb-doc-link-meta">' + escapeHtml(category || '未分类') + '</span>' +
            '</button>'
        );
    }

    function loadCategories(query) {
        var url = '/api/categories/';
        if (query) url += '?q=' + encodeURIComponent(query);
        return apiFetch(url).then(function(data) {
            categories = data.categories || [];
            renderCategoryList();
            renderCategoryFilterOptions();
        }).catch(function(err) {
            categoryListEl.innerHTML = '<p class="text-danger px-2">' + escapeHtml(err.message) + '</p>';
        });
    }

    function renderCategoryList() {
        if (!categories.length) {
            categoryListEl.innerHTML = '<p class="text-muted kb-category-empty">暂无分类，可在下方添加</p>';
            return;
        }
        categoryListEl.innerHTML = categories.map(function(cat) {
            var active = String(categoryFilter) === String(cat.id) ? ' is-active' : '';
            var actions = '';
            if (!cat.is_system) {
                actions = '<div class="kb-category-actions">' +
                    '<button type="button" class="kb-icon-btn" data-action="edit" title="修改"><i class="fas fa-pen"></i></button>' +
                    '<button type="button" class="kb-icon-btn danger" data-action="delete" title="删除"><i class="fas fa-trash"></i></button>' +
                    '</div>';
            } else {
                actions = '<span class="kb-category-system-tag">系统</span>';
            }
            return (
                '<div class="kb-category-item' + active + '" data-id="' + cat.id + '" data-selectable="1">' +
                    '<span class="kb-category-dot" style="background:' + escapeHtml(cat.color || '#a8a29e') + '"></span>' +
                    '<div class="kb-category-meta">' +
                        '<span class="kb-category-name">' + escapeHtml(cat.name) + '</span>' +
                        '<span class="kb-category-count">' + (cat.doc_count || 0) + ' 篇文档</span>' +
                    '</div>' + actions +
                '</div>'
            );
        }).join('');
    }

    function renderCategoryFilterOptions() {
        if (!categoryFilterEl) return;
        var current = categoryFilterEl.value;
        var html = '<option value="">全部</option>';
        (categories || []).forEach(function(cat) {
            html += '<option value="' + cat.id + '">' + escapeHtml(cat.name) + '</option>';
        });
        categoryFilterEl.innerHTML = html;
        categoryFilterEl.value = current || categoryFilter || '';
    }

    function buildRelationsUrl() {
        var url = '/api/organize/relations/?min_strength=' + encodeURIComponent(minStrength);
        if (categoryFilter) url += '&category_id=' + encodeURIComponent(categoryFilter);
        return url;
    }

    function loadRelations() {
        return apiFetch(buildRelationsUrl()).then(function(data) {
            relationsData = data;
            renderRelations();
        }).catch(function(err) {
            showNotification(err.message, 'error');
        });
    }

    function renderRelations() {
        if (!relationsData) return;
        var stats = relationsData.stats || {};
        var mode = relationsData.llm_available
            ? 'Agent 语义关联（需已接入 AI）'
            : 'Agent 未接入，语义关联分析不可用';
        if (relationsData.llm_available) {
            mode += ' · 标签/关键词关联仍可展示';
        }

        relationsSubtitleEl.textContent = mode;

        relationsStatsEl.innerHTML =
            '<div class="kb-relations-stat"><span class="kb-relations-stat-value">' + (stats.documents || 0) + '</span><span class="kb-relations-stat-label">文档</span></div>' +
            '<div class="kb-relations-stat"><span class="kb-relations-stat-value">' + (stats.links || 0) + '</span><span class="kb-relations-stat-label">关联对</span></div>' +
            '<div class="kb-relations-stat"><span class="kb-relations-stat-value">' + (stats.linked_documents || 0) + '</span><span class="kb-relations-stat-label">有关联的文档</span></div>' +
            '<div class="kb-relations-stat"><span class="kb-relations-stat-value">' + (stats.tags || 0) + '</span><span class="kb-relations-stat-label">知识点标签</span></div>' +
            '<div class="kb-relations-stat"><span class="kb-relations-stat-value">' + Math.round((stats.avg_strength || 0) * 100) + '%</span><span class="kb-relations-stat-label">平均强度</span></div>';

        if (currentView === 'links') renderLinksView();
        if (currentView === 'docs') renderDocsView();
        if (currentView === 'tags') renderTagsView();
    }

    function renderLinksView() {
        var links = relationsData.links || [];
        if (!links.length) {
            relationsTableBody.innerHTML = '';
            linksEmptyEl.hidden = false;
            return;
        }
        linksEmptyEl.hidden = true;
        relationsTableBody.innerHTML = links.map(function(link) {
            return (
                '<tr>' +
                    '<td>' + docLinkCell(link.source_title, link.source_category, link.source_id) + '</td>' +
                    '<td class="col-strength">' + strengthBar(link.strength_pct) + '</td>' +
                    '<td>' + docLinkCell(link.target_title, link.target_category, link.target_id) + '</td>' +
                    '<td class="kb-relations-reason">' + escapeHtml(link.reason || '内容相关') + '</td>' +
                    '<td class="col-type"><span class="kb-link-type">' + escapeHtml(link.link_type_label || link.link_type) + '</span></td>' +
                '</tr>'
            );
        }).join('');
    }

    function filterDocuments(docs) {
        if (!docSearchQuery) return docs;
        var q = docSearchQuery.toLowerCase();
        return docs.filter(function(doc) {
            return (doc.title || '').toLowerCase().indexOf(q) >= 0 ||
                (doc.category || '').toLowerCase().indexOf(q) >= 0;
        });
    }

    function renderDocsView() {
        var docs = filterDocuments(relationsData.documents || []);
        if (!docs.length) {
            relationDocListEl.innerHTML = '<p class="text-muted px-2 py-3">暂无文档</p>';
            relationDocDetailEl.innerHTML = '<p class="text-muted">当前筛选下没有文档</p>';
            return;
        }
        if (!selectedDocId || !docs.some(function(d) { return d.id === selectedDocId; })) {
            selectedDocId = docs[0].id;
        }
        relationDocListEl.innerHTML = docs.map(function(doc) {
            var active = doc.id === selectedDocId ? ' is-active' : '';
            return (
                '<button type="button" class="kb-relations-doc-item' + active + '" data-doc-id="' + doc.id + '">' +
                    '<span class="kb-relations-doc-title">' + escapeHtml(doc.title) + '</span>' +
                    '<span class="kb-relations-doc-meta">' +
                        escapeHtml(doc.category) +
                        (doc.link_count ? ' · ' + doc.link_count + ' 条关联' : '') +
                    '</span>' +
                '</button>'
            );
        }).join('');
        renderDocDetail(selectedDocId);
    }

    function getDocRelations(docId) {
        var links = relationsData.links || [];
        var relations = [];
        links.forEach(function(link) {
            if (link.source_id === docId) {
                relations.push({
                    peer_id: link.target_id,
                    peer_title: link.target_title,
                    peer_category: link.target_category,
                    strength_pct: link.strength_pct,
                    reason: link.reason,
                    link_type_label: link.link_type_label,
                });
            } else if (link.target_id === docId) {
                relations.push({
                    peer_id: link.source_id,
                    peer_title: link.source_title,
                    peer_category: link.source_category,
                    strength_pct: link.strength_pct,
                    reason: link.reason,
                    link_type_label: link.link_type_label,
                });
            }
        });
        relations.sort(function(a, b) { return b.strength_pct - a.strength_pct; });
        return relations;
    }

    function renderDocDetail(docId) {
        var doc = (relationsData.documents || []).find(function(d) { return d.id === docId; });
        if (!doc) {
            relationDocDetailEl.innerHTML = '<p class="text-muted">未找到文档</p>';
            return;
        }
        var relations = getDocRelations(docId);
        var tagsHtml = (doc.tags || []).map(function(tag) {
            return '<button type="button" class="kb-tag-chip" data-tag="' + escapeHtml(tag) + '">' + escapeHtml(tag) + '</button>';
        }).join('');

        var relationsHtml = '';
        if (!relations.length) {
            relationsHtml = '<p class="text-muted">该文档暂无关联，可点击「分析关联」重新发现。</p>';
        } else {
            relationsHtml = relations.map(function(rel) {
                return (
                    '<div class="kb-relation-card">' +
                        '<div class="kb-relation-card-head">' +
                            '<button type="button" class="kb-doc-link" data-doc-id="' + rel.peer_id + '">' +
                                '<span class="kb-doc-link-title">' + escapeHtml(rel.peer_title) + '</span>' +
                                '<span class="kb-doc-link-meta">' + escapeHtml(rel.peer_category) + '</span>' +
                            '</button>' +
                            strengthBar(rel.strength_pct) +
                        '</div>' +
                        '<p class="kb-relation-card-reason">' + escapeHtml(rel.reason || '内容相关') + '</p>' +
                        '<span class="kb-link-type">' + escapeHtml(rel.link_type_label || '相关') + '</span>' +
                    '</div>'
                );
            }).join('');
        }

        relationDocDetailEl.innerHTML =
            '<div class="kb-relation-focus">' +
                '<div class="kb-relation-focus-head">' +
                    '<div><h6>' + escapeHtml(doc.title) + '</h6>' +
                    '<p class="kb-relation-focus-meta">' + escapeHtml(doc.category) + ' · ' + relations.length + ' 条关联</p></div>' +
                    '<button type="button" class="kb-btn kb-btn-secondary btn-sm" data-open-doc="' + doc.id + '">在知识库打开</button>' +
                '</div>' +
                (doc.summary ? '<p class="kb-relation-focus-summary">' + escapeHtml(doc.summary) + '</p>' : '') +
                (tagsHtml ? '<div class="kb-relation-focus-tags">' + tagsHtml + '</div>' : '') +
            '</div>' +
            '<div class="kb-relation-card-list">' + relationsHtml + '</div>';
    }

    function renderTagsView() {
        var tags = relationsData.tags || [];
        if (!tags.length) {
            relationTagGridEl.innerHTML = '<p class="text-muted px-2 py-3">暂无标签，上传文档后会自动提取关键词标签</p>';
            relationTagDetailEl.innerHTML = '<p class="text-muted">暂无知识点可展示</p>';
            return;
        }
        if (!selectedTag || !tags.some(function(t) { return t.name === selectedTag; })) {
            selectedTag = tags[0].name;
        }
        relationTagGridEl.innerHTML = tags.map(function(tag) {
            var active = tag.name === selectedTag ? ' is-active' : '';
            return (
                '<button type="button" class="kb-tag-card' + active + '" data-tag="' + escapeHtml(tag.name) + '">' +
                    '<span class="kb-tag-card-name">' + escapeHtml(tag.name) + '</span>' +
                    '<span class="kb-tag-card-count">' + tag.doc_count + ' 篇文档</span>' +
                '</button>'
            );
        }).join('');
        renderTagDetail(selectedTag);
    }

    function renderTagDetail(tagName) {
        var tagEntry = (relationsData.tags || []).find(function(t) { return t.name === tagName; });
        if (!tagEntry) {
            relationTagDetailEl.innerHTML = '<p class="text-muted">未找到标签</p>';
            return;
        }
        var docs = (relationsData.documents || []).filter(function(doc) {
            return (doc.tags || []).indexOf(tagName) >= 0;
        });
        var docsHtml = docs.map(function(doc) {
            return (
                '<button type="button" class="kb-relations-doc-item" data-doc-id="' + doc.id + '">' +
                    '<span class="kb-relations-doc-title">' + escapeHtml(doc.title) + '</span>' +
                    '<span class="kb-relations-doc-meta">' + escapeHtml(doc.category) + '</span>' +
                '</button>'
            );
        }).join('') || '<p class="text-muted">暂无文档</p>';

        var relatedHtml = (tagEntry.related_tags || []).map(function(item) {
            return (
                '<button type="button" class="kb-tag-chip" data-tag="' + escapeHtml(item.name) + '">' +
                    escapeHtml(item.name) + ' <small>(' + item.count + ')</small>' +
                '</button>'
            );
        }).join('');

        relationTagDetailEl.innerHTML =
            '<div class="kb-relation-focus">' +
                '<h6>#' + escapeHtml(tagName) + '</h6>' +
                '<p class="kb-relation-focus-meta">共 ' + tagEntry.doc_count + ' 篇文档包含此知识点</p>' +
                (relatedHtml ? '<div class="kb-relation-focus-tags"><span class="kb-tag-group-label">常共现标签：</span>' + relatedHtml + '</div>' : '') +
            '</div>' +
            '<div class="kb-relation-doc-group">' + docsHtml + '</div>';
    }

    function switchView(view) {
        currentView = view;
        document.querySelectorAll('.kb-relations-tab').forEach(function(btn) {
            btn.classList.toggle('active', btn.dataset.view === view);
        });
        document.getElementById('viewLinks').hidden = view !== 'links';
        document.getElementById('viewDocs').hidden = view !== 'docs';
        document.getElementById('viewTags').hidden = view !== 'tags';
        renderRelations();
    }

    function focusDocument(docId) {
        selectedDocId = docId;
        switchView('docs');
    }

    function openDocumentInEditor(docId) {
        window.location.href = '/documents/?doc=' + docId;
    }

    function discoverLinks() {
        var btn = document.getElementById('btnDiscoverLinks');
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-inline"></span> 分析中';
        apiFetch('/api/organize/', { method: 'POST', body: '{}' })
            .then(function(data) {
                var count = data.links_created || 0;
                showNotification('关联分析完成，新增/更新 ' + count + ' 条关联', 'success');
                return loadRelations();
            })
            .catch(function(err) { showNotification(err.message, 'error'); })
            .finally(function() {
                btn.disabled = false;
                btn.innerHTML = '<i class="fas fa-search-plus"></i> 分析关联';
            });
    }

    function createCategory() {
        var name = document.getElementById('newCategory').value.trim();
        if (!name) {
            showNotification('请输入分类名称', 'warning');
            return;
        }
        apiFetch('/api/categories/create/', {
            method: 'POST',
            body: JSON.stringify({ name: name }),
        }).then(function() {
            showNotification('分类已创建', 'success');
            document.getElementById('newCategory').value = '';
            loadCategories(document.getElementById('categorySearch').value.trim());
        }).catch(function(err) { showNotification(err.message, 'error'); });
    }

    function editCategory(catId) {
        var cat = categories.find(function(c) { return c.id === catId; });
        if (!cat) return;
        var name = prompt('修改分类名称', cat.name);
        if (!name || !name.trim() || name.trim() === cat.name) return;
        apiFetch('/api/categories/' + catId + '/', {
            method: 'PUT',
            body: JSON.stringify({ name: name.trim() }),
        }).then(function() {
            showNotification('分类已更新', 'success');
            loadCategories(document.getElementById('categorySearch').value.trim()).then(loadRelations);
        }).catch(function(err) { showNotification(err.message, 'error'); });
    }

    function deleteCategory(catId) {
        var cat = categories.find(function(c) { return c.id === catId; });
        if (!cat) return;
        if (cat.is_system) return;
        if (!confirm('确定删除分类「' + cat.name + '」？该分类下的文档将移入「未分类」。')) return;
        apiFetch('/api/categories/' + catId + '/delete/', { method: 'DELETE' })
            .then(function(data) {
                showNotification(data.message || '分类已删除', 'success');
                if (String(categoryFilter) === String(catId)) {
                    categoryFilter = '';
                    categoryFilterEl.value = '';
                }
                loadCategories(document.getElementById('categorySearch').value.trim()).then(loadRelations);
            })
            .catch(function(err) { showNotification(err.message, 'error'); });
    }

    function selectCategoryFilter(catId) {
        categoryFilter = catId ? String(catId) : '';
        categoryFilterEl.value = categoryFilter;
        renderCategoryList();
        loadRelations();
    }

    function smartClassify() {
        $('#smartClassifyModal').modal('show');
    }

    function runSmartClassify() {
        $('#smartClassifyModal').modal('hide');
        $('#smartClassifyLoadingModal').modal('show');
        var btn = document.getElementById('btnSmartClassify');
        var progressEl = document.getElementById('smartClassifyProgress');
        btn.disabled = true;

        var totalClassified = 0;

        function updateProgress(data) {
            var remaining = data.remaining != null ? data.remaining : 0;
            progressEl.textContent = '已处理 ' + totalClassified + ' 篇，剩余 ' + remaining + ' 篇未分类...';
        }

        function runBatch() {
            return apiFetch('/api/organize/smart-classify/', {
                method: 'POST',
                body: JSON.stringify({ batch_size: 6 }),
            }).then(function(data) {
                totalClassified += data.classified || 0;
                updateProgress(data);
                if (!data.done && (data.remaining || 0) > 0) {
                    return runBatch();
                }
                return data;
            });
        }

        runBatch()
            .then(function(data) {
                data = data || {};
                var msg = '智能分类完成：已分类 ' + totalClassified + ' 篇';
                if (totalClassified === 0 && data.message) {
                    showNotification(data.message, 'warning');
                } else {
                    showNotification(msg, 'success');
                }
                return loadCategories(document.getElementById('categorySearch').value.trim()).then(loadRelations);
            })
            .catch(function(err) {
                showNotification(err.message || 'Agent 调用失败', 'error');
            })
            .finally(function() {
                btn.disabled = false;
                progressEl.textContent = 'Agent 正在分析未分类文档...';
                $('#smartClassifyLoadingModal').modal('hide');
            });
    }

    categoryListEl.addEventListener('click', function(e) {
        var btn = e.target.closest('button[data-action]');
        if (btn) {
            var item = btn.closest('.kb-category-item');
            if (!item) return;
            var catId = parseInt(item.dataset.id, 10);
            if (btn.dataset.action === 'edit') editCategory(catId);
            if (btn.dataset.action === 'delete') deleteCategory(catId);
            return;
        }
        var row = e.target.closest('.kb-category-item[data-selectable]');
        if (!row) return;
        var id = row.dataset.id;
        if (String(categoryFilter) === String(id)) {
            selectCategoryFilter('');
        } else {
            selectCategoryFilter(id);
        }
    });

    relationsTableBody.addEventListener('click', function(e) {
        var btn = e.target.closest('.kb-doc-link');
        if (!btn) return;
        focusDocument(parseInt(btn.dataset.docId, 10));
    });

    relationDocListEl.addEventListener('click', function(e) {
        var btn = e.target.closest('.kb-relations-doc-item');
        if (!btn) return;
        selectedDocId = parseInt(btn.dataset.docId, 10);
        renderDocsView();
    });

    relationDocDetailEl.addEventListener('click', function(e) {
        var openBtn = e.target.closest('[data-open-doc]');
        if (openBtn) {
            openDocumentInEditor(parseInt(openBtn.dataset.openDoc, 10));
            return;
        }
        var docBtn = e.target.closest('.kb-doc-link');
        if (docBtn) {
            focusDocument(parseInt(docBtn.dataset.docId, 10));
            return;
        }
        var tagBtn = e.target.closest('.kb-tag-chip');
        if (tagBtn) {
            selectedTag = tagBtn.dataset.tag;
            switchView('tags');
        }
    });

    relationTagGridEl.addEventListener('click', function(e) {
        var btn = e.target.closest('.kb-tag-card');
        if (!btn) return;
        selectedTag = btn.dataset.tag;
        renderTagsView();
    });

    relationTagDetailEl.addEventListener('click', function(e) {
        var tagBtn = e.target.closest('.kb-tag-chip');
        if (tagBtn) {
            selectedTag = tagBtn.dataset.tag;
            renderTagsView();
            return;
        }
        var docBtn = e.target.closest('.kb-relations-doc-item');
        if (docBtn) {
            selectedDocId = parseInt(docBtn.dataset.docId, 10);
            switchView('docs');
        }
    });

    document.getElementById('btnAddCategory').addEventListener('click', createCategory);
    document.getElementById('newCategory').addEventListener('keydown', function(e) {
        if (e.key === 'Enter') createCategory();
    });
    document.getElementById('categorySearch').addEventListener('input', function(e) {
        clearTimeout(searchTimer);
        var q = e.target.value.trim();
        searchTimer = setTimeout(function() { loadCategories(q); }, 250);
    });
    document.getElementById('btnSmartClassify').addEventListener('click', smartClassify);
    document.getElementById('smartClassifyYes').addEventListener('click', runSmartClassify);
    document.getElementById('btnRefreshRelations').addEventListener('click', loadRelations);
    document.getElementById('btnDiscoverLinks').addEventListener('click', discoverLinks);
    categoryFilterEl.addEventListener('change', function() {
        categoryFilter = categoryFilterEl.value;
        renderCategoryList();
        loadRelations();
    });
    minStrengthEl.addEventListener('change', function() {
        minStrength = parseFloat(minStrengthEl.value) || 0;
        loadRelations();
    });
    document.getElementById('docSearchInput').addEventListener('input', function(e) {
        docSearchQuery = e.target.value.trim();
        renderDocsView();
    });
    document.querySelectorAll('.kb-relations-tab').forEach(function(btn) {
        btn.addEventListener('click', function() {
            switchView(btn.dataset.view);
        });
    });

    loadCategories().then(loadRelations);
})();
