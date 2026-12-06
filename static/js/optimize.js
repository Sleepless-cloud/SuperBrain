(function() {
    'use strict';

    var documents = [];
    var selectedDocId = null;
    var filterMode = 'all';
    var searchQuery = '';
    var SUMMARY_PREVIEW_LEN = 120;

    var docListEl = document.getElementById('docList');
    var workspaceEmpty = document.getElementById('workspaceEmpty');
    var workspacePanel = document.getElementById('workspacePanel');

    function loadOverview() {
        return apiFetch('/api/optimize/overview/').then(function(data) {
            var o = data.overview || {};
            document.getElementById('statReady').textContent = o.total_ready || 0;
            document.getElementById('statNoSummary').textContent = o.missing_summary || 0;
            document.getElementById('statUncategorized').textContent = o.uncategorized || 0;
            document.getElementById('statHealth').textContent = (o.avg_health || 0) + '%';
            document.getElementById('statDuplicates').textContent =
                o.duplicate_pairs == null ? '—' : o.duplicate_pairs;
        });
    }

    function loadDocuments() {
        return apiFetch('/api/optimize/documents/').then(function(data) {
            documents = data.documents || [];
            renderDocList();
        }).catch(function(err) {
            docListEl.innerHTML = '<p class="text-danger px-2">' + escapeHtml(err.message) + '</p>';
        });
    }

    function filteredDocuments() {
        var q = searchQuery.toLowerCase();
        return documents.filter(function(d) {
            if (q && d.title.toLowerCase().indexOf(q) < 0) return false;
            if (filterMode === 'issues' && d.issue_count === 0) return false;
            if (filterMode === 'no-summary' && d.has_summary) return false;
            return true;
        });
    }

    function healthClass(score) {
        if (score >= 80) return 'good';
        if (score >= 50) return 'mid';
        return 'low';
    }

    function renderCategoryBadge(doc) {
        if (doc.category === '未分类') {
            return '<span class="kb-doc-category kb-doc-category-default">' + escapeHtml(doc.category) + '</span>';
        }
        return '<span class="kb-doc-category" style="background:' + escapeHtml(doc.category_color || '#0d9488') + '">' +
            escapeHtml(doc.category) + '</span>';
    }

    function renderDocList() {
        var list = filteredDocuments();
        document.getElementById('qualityDocCount').textContent = list.length;
        if (!list.length) {
            docListEl.innerHTML = '<p class="text-muted kb-category-empty px-2">没有匹配的文档</p>';
            return;
        }
        docListEl.innerHTML = list.map(function(d) {
            var active = selectedDocId === d.id ? ' active' : '';
            return (
                '<button type="button" class="kb-opt-doc-item' + active + '" data-id="' + d.id + '">' +
                    '<div class="kb-opt-doc-top">' +
                        '<span class="kb-opt-health-dot ' + healthClass(d.health_score) + '" title="健康度 ' + d.health_score + '"></span>' +
                        '<span class="kb-opt-doc-title">' + escapeHtml(d.title) + '</span>' +
                        '<span class="ws-quality-doc-score">' + d.health_score + '%</span>' +
                    '</div>' +
                    '<div class="kb-opt-doc-bottom">' +
                        renderCategoryBadge(d) +
                        (d.issue_count ? '<span class="kb-opt-issue-badge">' + d.issue_count + ' 项待优化</span>' : '<span class="kb-opt-ok-badge">良好</span>') +
                    '</div>' +
                '</button>'
            );
        }).join('');
    }

    function selectDocument(docId) {
        selectedDocId = docId;
        var doc = documents.find(function(d) { return d.id === docId; });
        if (!doc) return;
        var params = new URLSearchParams(location.search);
        params.set('doc', docId);
        history.replaceState(null, '', location.pathname + '?' + params.toString());
        renderDocList();
        workspaceEmpty.style.display = 'none';
        workspacePanel.style.display = 'flex';
        document.getElementById('panelDocTitle').textContent = doc.title;
        document.getElementById('panelDocMeta').innerHTML =
            renderCategoryBadge(doc) +
            '<span class="kb-opt-meta-text">更新于 ' + escapeHtml(doc.updated_at) + '</span>';
        document.getElementById('btnOpenDoc').href = '/documents/?doc=' + docId;
        updateHealthUI(doc.health_score);
        renderSummaryBox(doc);
        loadSuggestions(docId);
    }

    function updateHealthUI(score) {
        score = Math.max(0, Math.min(100, Number(score) || 0));
        document.getElementById('healthScoreText').textContent = score + '%';
        var bar = document.getElementById('healthScoreBar');
        bar.style.width = score + '%';
        bar.className = 'kb-optimize-health-fill ' + healthClass(score);
        document.getElementById('healthScoreRing').style.setProperty('--health-score', score + '%');
        document.getElementById('healthScoreTrack').setAttribute('aria-valuenow', score);
    }

    function renderSummaryBox(doc) {
        var box = document.getElementById('summaryBox');
        var full = (doc.summary || '').trim();
        if (!full) {
            box.innerHTML = '<p class="text-muted mb-0">暂无摘要，点击「优化摘要」由 Agent 生成精炼摘要</p>';
            return;
        }
        var truncated = full.length > SUMMARY_PREVIEW_LEN;
        var preview = truncated ? full.slice(0, SUMMARY_PREVIEW_LEN) + '...' : full;
        box.innerHTML =
            '<p class="kb-optimize-summary-text">' + escapeHtml(preview) + '</p>' +
            (truncated
                ? '<button type="button" class="kb-btn kb-btn-secondary btn-sm kb-optimize-summary-more" id="btnShowFullSummary">' +
                    '<i class="fas fa-expand-alt"></i> 显示完整摘要' +
                  '</button>'
                : '');
        if (truncated) {
            document.getElementById('btnShowFullSummary').addEventListener('click', function() {
                showFullSummaryModal(doc.title, full);
            });
        }
    }

    function showFullSummaryModal(title, summary) {
        document.getElementById('fullSummaryDocTitle').textContent = title || '';
        document.getElementById('fullSummaryBody').innerHTML = '<p>' + escapeHtml(summary).replace(/\n/g, '<br>') + '</p>';
        $('#fullSummaryModal').modal('show');
    }

    function loadSuggestions(docId) {
        var el = document.getElementById('suggestionsList');
        var doc = documents.find(function(d) { return d.id === docId; });
        if (doc && doc._suggestions) {
            renderSuggestions(docId, doc._suggestions, doc.health_score);
            return;
        }
        el.innerHTML = '<span class="spinner-inline"></span> 加载建议...';
        apiFetch('/api/optimize/suggestions/' + docId + '/').then(function(data) {
            if (doc) {
                doc._suggestions = data.suggestions || [];
                doc.health_score = data.health_score || doc.health_score;
            }
            if (selectedDocId !== docId) return;
            renderSuggestions(docId, data.suggestions || [], data.health_score || 0);
        }).catch(function(err) {
            if (selectedDocId !== docId) return;
            el.innerHTML = '<p class="text-danger">' + escapeHtml(err.message) + '</p>';
        });
    }

    function renderSuggestions(docId, suggestions, healthScore) {
        var el = document.getElementById('suggestionsList');
        updateHealthUI(healthScore || 0);
        if (!suggestions.length) {
            el.innerHTML = '<div class="kb-opt-suggestion-good"><i class="fas fa-check-circle"></i> 文档状态良好，暂无改进建议</div>';
            return;
        }
        el.innerHTML = suggestions.map(function(s) {
                var icon = s.level === 'warning' ? 'exclamation-triangle' : 'info-circle';
                var actionBtn = '';
                if (s.action === 'edit') {
                    actionBtn = '<a href="/documents/?doc=' + docId + '" class="kb-opt-suggestion-link">去编辑</a>';
                } else if (s.action === 'summary') {
                    actionBtn = '<button type="button" class="kb-opt-suggestion-link btn-link" data-run="summary">优化摘要</button>';
                } else if (s.action === 'reprocess') {
                    actionBtn = '<button type="button" class="kb-opt-suggestion-link btn-link" data-run="reprocess">重新处理</button>';
                } else if (s.action === 'organize') {
                    actionBtn = '<a href="/documents/?doc=' + docId + '" class="kb-opt-suggestion-link">整理文档</a>';
                }
                return (
                    '<div class="kb-opt-suggestion ' + s.level + '">' +
                        '<div><i class="fas fa-' + icon + '"></i> ' + escapeHtml(s.text) + '</div>' +
                        actionBtn +
                    '</div>'
                );
            }).join('');
            el.querySelectorAll('[data-run="summary"]').forEach(function(btn) {
                btn.addEventListener('click', optimizeSummary);
            });
            el.querySelectorAll('[data-run="reprocess"]').forEach(function(btn) {
                btn.addEventListener('click', reprocessDoc);
            });
    }

    function optimizeSummary() {
        if (!selectedDocId) return;
        var btn = document.getElementById('btnOptimizeSummary');
        btn.disabled = true;
        var box = document.getElementById('summaryBox');
        box.innerHTML = '<span class="spinner-inline"></span> Agent 正在优化摘要...';
        apiFetch('/api/optimize/summary/', {
            method: 'POST',
            body: JSON.stringify({ document_id: selectedDocId }),
        }).then(function(data) {
            var doc = documents.find(function(d) { return d.id === selectedDocId; });
            if (doc) {
                doc.summary = data.summary || '';
                doc.has_summary = !!doc.summary;
                doc.summary_preview = doc.summary.slice(0, SUMMARY_PREVIEW_LEN);
            }
            renderSummaryBox({ title: doc ? doc.title : '', summary: data.summary || '' });
            showNotification('摘要优化完成', 'success');
            refreshAll();
        }).catch(function(err) {
            var doc = documents.find(function(d) { return d.id === selectedDocId; });
            if (doc && doc.summary) {
                renderSummaryBox(doc);
            } else {
                box.innerHTML = '<p class="text-danger">' + escapeHtml(err.message) + '</p>';
            }
            showNotification(err.message, 'error');
        }).finally(function() {
            btn.disabled = false;
        });
    }

    function reprocessDoc() {
        if (!selectedDocId) return;
        if (!confirm('将重新解析并索引该文档，是否继续？')) return;
        apiFetch('/api/documents/' + selectedDocId + '/reprocess/', { method: 'POST', body: '{}' })
            .then(function() {
                showNotification('文档已重新处理', 'success');
                refreshAll().then(function() { selectDocument(selectedDocId); });
            })
            .catch(function(err) { showNotification(err.message, 'error'); });
    }

    function batchSummary() {
        if (!confirm('将为所有缺摘要的文档批量生成摘要（最多 30 篇），是否继续？')) return;
        var btn = document.getElementById('btnBatchSummary');
        btn.disabled = true;
        showNotification('正在批量优化摘要...', 'info');
        apiFetch('/api/optimize/batch-summary/', { method: 'POST', body: '{}' })
            .then(function(data) {
                showNotification('已优化 ' + data.updated + ' 篇文档摘要', 'success');
                refreshAll();
            })
            .catch(function(err) { showNotification(err.message, 'error'); })
            .finally(function() { btn.disabled = false; });
    }

    function smartClassify() {
        var uncategorized = parseInt(document.getElementById('statUncategorized').textContent, 10);
        if (!uncategorized) {
            showNotification('没有待分类的文档', 'info');
            return;
        }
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
                var msg = '一键分类完成：已分类 ' + totalClassified + ' 篇';
                if (totalClassified === 0 && data.message) {
                    showNotification(data.message, 'warning');
                } else {
                    showNotification(msg, 'success');
                }
                return refreshAll();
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

    function scanDuplicates() {
        var threshold = parseInt(document.getElementById('dupThreshold').value, 10) / 100;
        var container = document.getElementById('duplicateList');
        var button = document.getElementById('btnScanDup');
        button.disabled = true;
        container.innerHTML = '<div class="ws-loading-state"><span class="spinner-inline"></span> 正在对照文档内容…</div>';
        apiFetch('/api/optimize/duplicates/?threshold=' + threshold).then(function(data) {
            document.getElementById('statDuplicates').textContent = data.duplicates.length;
            if (!data.duplicates.length) {
                container.innerHTML = '<div class="ws-duplicate-empty"><span class="ws-icon mint"><i class="fas fa-check" aria-hidden="true"></i></span><div><h3>当前阈值下，没有发现重复内容</h3><p>可以调整相似度阈值，进一步检查其他文档。</p></div></div>';
                return;
            }
            container.innerHTML = data.duplicates.map(function(pair) {
                return (
                    '<div class="kb-opt-dup-card">' +
                        '<div class="kb-opt-dup-score">' + (pair.similarity * 100).toFixed(1) + '%<small>内容相似度</small></div>' +
                        '<div class="kb-opt-dup-docs">' +
                            '<a href="/documents/?doc=' + pair.doc_a.id + '">' + escapeHtml(pair.doc_a.title) + '</a>' +
                            '<i class="fas fa-arrows-alt-h"></i>' +
                            '<a href="/documents/?doc=' + pair.doc_b.id + '">' + escapeHtml(pair.doc_b.title) + '</a>' +
                        '</div>' +
                        '<p class="kb-opt-dup-hint">' + escapeHtml(pair.suggestion) + '</p>' +
                    '</div>'
                );
            }).join('');
        }).catch(function(err) {
            container.innerHTML = '<p class="text-danger">' + escapeHtml(err.message) + '</p>';
        }).finally(function() {
            button.disabled = false;
        });
    }

    function switchTab(tab) {
        document.querySelectorAll('.kb-optimize-tab').forEach(function(btn) {
            btn.classList.toggle('active', btn.dataset.tab === tab);
            btn.setAttribute('aria-selected', String(btn.dataset.tab === tab));
        });
        document.getElementById('tabSummary').classList.toggle('active', tab === 'summary');
        document.getElementById('tabSuggestions').classList.toggle('active', tab === 'suggestions');
    }

    function refreshAll() {
        return loadOverview().then(loadDocuments).then(function() {
            documents.forEach(function(d) { delete d._suggestions; });
            if (selectedDocId) {
                var doc = documents.find(function(d) { return d.id === selectedDocId; });
                if (doc) selectDocument(selectedDocId);
            }
        });
    }

    docListEl.addEventListener('click', function(e) {
        var item = e.target.closest('.kb-opt-doc-item');
        if (!item) return;
        selectDocument(parseInt(item.dataset.id, 10));
    });

    document.getElementById('docSearch').addEventListener('input', function(e) {
        searchQuery = e.target.value.trim();
        renderDocList();
    });

    document.querySelectorAll('.kb-opt-chip').forEach(function(chip) {
        chip.addEventListener('click', function() {
            document.querySelectorAll('.kb-opt-chip').forEach(function(c) { c.classList.remove('active'); });
            chip.classList.add('active');
            filterMode = chip.dataset.filter;
            renderDocList();
        });
    });

    document.querySelectorAll('.kb-optimize-tab').forEach(function(tab) {
        tab.addEventListener('click', function() { switchTab(tab.dataset.tab); });
    });

    document.getElementById('btnOptimizeSummary').addEventListener('click', optimizeSummary);
    document.getElementById('btnSmartClassify').addEventListener('click', smartClassify);
    document.getElementById('smartClassifyYes').addEventListener('click', runSmartClassify);
    document.getElementById('btnBatchSummary').addEventListener('click', batchSummary);
    document.getElementById('btnScanDup').addEventListener('click', scanDuplicates);
    document.getElementById('btnRefreshOptimize').addEventListener('click', refreshAll);

    var dupSlider = document.getElementById('dupThreshold');
    var dupVal = document.getElementById('dupThresholdVal');
    dupSlider.addEventListener('input', function() {
        dupVal.textContent = dupSlider.value + '%';
    });

    refreshAll().then(function() {
        var docId = parseInt(new URLSearchParams(location.search).get('doc'), 10);
        if (docId && documents.some(function(doc) { return doc.id === docId; })) selectDocument(docId);
    }).catch(function(error) {
        showNotification(error.message || '暂时无法读取文档概览', 'error');
    });
})();
