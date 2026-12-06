(function() {
    'use strict';

    var state = {
        tab: 'map',
        overview: null,
        mindMapMeta: null,
        selectedDocumentId: null,
        mindNodes: [],
        mindEdges: [],
        selectedMindNodeId: null,
        insights: [],
        dueCards: [],
        currentCardIndex: 0,
        sessionBatchTotal: 0,
        sessionReviewed: 0,
        answerShown: false,
        wrongItems: [],
        selectedWrongId: null,
        selectedWrongItem: null,
        wrongAnswerShown: false,
        dragging: null,
        panning: null,
        fitScale: 1,
        zoomLevel: 1,
        viewPanX: 0,
        viewPanY: 0,
    };

    var canvas = document.getElementById('knowledgeMapCanvas');
    var ctx = canvas ? canvas.getContext('2d') : null;

    function setTab(tab) {
        state.tab = tab;
        var params = new URLSearchParams(location.search);
        if (tab === 'map') params.delete('tab'); else params.set('tab', tab);
        history.replaceState(null, '', location.pathname + (params.toString() ? '?' + params.toString() : ''));
        document.querySelectorAll('.kb-cognition-tab').forEach(function(btn) {
            btn.classList.toggle('active', btn.dataset.tab === tab);
            btn.setAttribute('aria-selected', String(btn.dataset.tab === tab));
            btn.tabIndex = btn.dataset.tab === tab ? 0 : -1;
        });
        document.querySelectorAll('.kb-cognition-panel').forEach(function(panel) {
            var id = panel.id.replace('panel', '').toLowerCase();
            var active = id === tab;
            panel.classList.toggle('active', active);
            panel.hidden = !active;
        });
        if (tab === 'map') resizeCanvas();
        if (tab === 'memory') loadMemory();
        if (tab === 'wrongbook') loadWrongbook();
    }

    function formatMasteryPercent(value) {
        var n = Number(value) || 0;
        if (n > 0 && n < 1) return n.toFixed(1);
        return String(Math.round(n));
    }

    function renderStats(data) {
        var el = document.getElementById('cognitionStats');
        if (!data) return;
        var mem = data.memory || {};
        var rel = data.relations || {};
        var wb = data.wrongbook || {};
        var ins = data.insights || {};
        el.innerHTML =
            statItem(mem.due_count || 0, '待复习') +
            statItem(formatMasteryPercent(mem.avg_mastery) + '%', '平均掌握度') +
            statItem(rel.links || 0, '知识关联') +
            statItem(ins.enriched || 0, '深度洞察') +
            statItem(wb.due_count || 0, '待复习错题') +
            statItem(wb.total || 0, '错题本') +
            statItem(mem.total_cards || 0, '记忆卡片');
    }

    function statItem(val, label) {
        var icons = { '待复习': 'clock', '平均掌握度': 'chart-line', '知识关联': 'project-diagram',
            '深度洞察': 'lightbulb', '待复习错题': 'redo', '错题本': 'book-open', '记忆卡片': 'clone' };
        return '<div class="kb-stat-item"><span class="ws-learning-metric-icon"><i class="fas fa-' + (icons[label] || 'book') +
            '" aria-hidden="true"></i></span><div class="kb-stat-value">' + escapeHtml(String(val)) +
            '</div><div class="kb-stat-label">' + escapeHtml(label) + '</div></div>';
    }

    function loadOverview() {
        return apiFetch('/api/cognition/overview/').then(function(data) {
            state.overview = data;
            renderStats(data);
        });
    }

    function updateMindMapMeta(meta) {
        var el = document.getElementById('mindmapMeta');
        if (!el) return;
        if (!meta || !meta.tree) {
            el.textContent = '输入 @文档名称 生成该文档的思维导图';
            return;
        }
        el.textContent = '《' + (meta.document_title || '') + '》 · Agent 生成' +
            (meta.updated_at ? ' · ' + meta.updated_at : '');
    }

    function setMindMapEmpty(show) {
        var el = document.getElementById('mindmapEmpty');
        if (el) el.hidden = !show;
    }

    function applyMindMapData(data) {
        state.mindMapMeta = data;
        state.selectedDocumentId = data.document_id || null;
        if (!data.tree) {
            state.mindNodes = [];
            state.mindEdges = [];
            setMindMapEmpty(true);
            updateMindMapMeta(null);
            drawMap();
            return;
        }
        layoutMindMapTree(data.tree, data.center_color || '#0d9488');
        setMindMapEmpty(false);
        updateMindMapMeta(data);
        computeFitView();
        drawMap();
    }

    function sendMindmapRequest() {
        var input = document.getElementById('mindmapInput');
        var text = input ? input.value.trim() : '';
        if (!text) {
            showNotification('请输入 @文档名称', 'warning');
            return;
        }
        var btn = document.getElementById('btnMindmapSend');
        if (btn) btn.disabled = true;
        $('#mindmapProgressModal').modal('show');
        apiFetchTimeout('/api/cognition/mindmap/generate/', {
            method: 'POST',
            body: JSON.stringify({ query: text, use_llm: true }),
        }, 180000).then(function(data) {
            $('#mindmapProgressModal').modal('hide');
            applyMindMapData(data);
            showNotification('《' + (data.document_title || '') + '》思维导图已生成', 'success');
        }).catch(function(err) {
            $('#mindmapProgressModal').modal('hide');
            showNotification(err.message, 'error');
        }).finally(function() {
            if (btn) btn.disabled = false;
        });
    }

    function bindMindmapComposer() {
        var input = document.getElementById('mindmapInput');
        var btn = document.getElementById('btnMindmapSend');
        if (btn) btn.addEventListener('click', sendMindmapRequest);
        if (input) {
            input.addEventListener('keydown', function(e) {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    sendMindmapRequest();
                }
            });
        }
    }

    function layoutMindMapTree(tree, centerColor) {
        var nodes = [];
        var edges = [];
        var nodeIndex = 0;
        var root = {
            id: 'root',
            label: tree.root || '中心主题',
            depth: 0,
            isRoot: true,
            document_id: null,
            x: 0,
            y: 0,
            color: centerColor || '#0d9488',
        };
        nodes.push(root);

        function branchColor(depth) {
            var palette = ['#6366f1', '#0d9488', '#0284c7', '#d97706', '#78716c'];
            return palette[Math.min(depth - 1, palette.length - 1)] || '#78716c';
        }

        function layoutChildren(parent, children, depth, angleStart, angleEnd) {
            if (!children || !children.length) return;
            var count = children.length;
            var radius = depth === 1 ? 220 : 150 + depth * 35;
            children.forEach(function(child, i) {
                var angle = angleStart + (angleEnd - angleStart) * (i + 0.5) / count;
                var node = {
                    id: 'n' + (nodeIndex++),
                    label: child.label || '未命名',
                    depth: depth,
                    document_id: child.document_id || null,
                    isRoot: false,
                    x: parent.x + Math.cos(angle) * radius,
                    y: parent.y + Math.sin(angle) * radius,
                    color: depth === 1 ? branchColor(depth) : branchColor(depth),
                };
                nodes.push(node);
                edges.push({ source: parent, target: node });
                if (child.children && child.children.length) {
                    var span = (angleEnd - angleStart) / count;
                    var childStart = angle - span * 0.45;
                    var childEnd = angle + span * 0.45;
                    layoutChildren(node, child.children, depth + 1, childStart, childEnd);
                }
            });
        }

        layoutChildren(root, tree.children || [], 1, 0, Math.PI * 2);
        resolveMindMapCollisions(nodes);
        state.mindNodes = nodes;
        state.mindEdges = edges;
    }

    function mindNodeRadius(node) {
        if (node.isRoot) return 28;
        if (node.depth === 1) return 10;
        return 7;
    }

    function mindNodeBounds(node) {
        var r = mindNodeRadius(node);
        var labelW = Math.min((node.label || '').length, 14) * 7 + 16;
        return {
            w: Math.max(r * 2, labelW),
            h: r * 2 + 22,
        };
    }

    function resolveMindMapCollisions(nodes) {
        for (var pass = 0; pass < 12; pass++) {
            for (var i = 0; i < nodes.length; i++) {
                for (var j = i + 1; j < nodes.length; j++) {
                    var a = nodes[i];
                    var b = nodes[j];
                    if (a.isRoot || b.isRoot) continue;
                    var dx = a.x - b.x;
                    var dy = a.y - b.y;
                    var dist = Math.sqrt(dx * dx + dy * dy) || 0.001;
                    var ba = mindNodeBounds(a);
                    var bb = mindNodeBounds(b);
                    var minDist = (ba.w + bb.w) / 2 + 24;
                    if (dist < minDist) {
                        var push = (minDist - dist) / 2;
                        a.x += (dx / dist) * push;
                        a.y += (dy / dist) * push;
                        b.x -= (dx / dist) * push;
                        b.y -= (dy / dist) * push;
                    }
                }
            }
        }
    }

    function getCanvasSize() {
        if (!canvas) return { w: 800, h: 520 };
        return {
            w: canvas.width / (window.devicePixelRatio || 1),
            h: canvas.height / (window.devicePixelRatio || 1),
        };
    }

    function nodeBoundsRadius(node) {
        var box = mindNodeBounds(node);
        return Math.max(box.w, box.h) / 2;
    }

    function getViewScale() {
        return state.fitScale * state.zoomLevel;
    }

    function screenToWorld(sx, sy) {
        var scale = getViewScale();
        return {
            x: (sx - state.viewPanX) / scale,
            y: (sy - state.viewPanY) / scale,
        };
    }

    function updateZoomLabel() {
        var el = document.getElementById('mapZoomLabel');
        if (el) el.textContent = Math.round(state.zoomLevel * 100) + '%';
    }

    function computeFitView() {
        var nodes = state.mindNodes;
        var size = getCanvasSize();
        if (!nodes.length) {
            state.fitScale = 1;
            state.zoomLevel = 1;
            state.viewPanX = size.w / 2;
            state.viewPanY = size.h / 2;
            updateZoomLabel();
            return;
        }
        var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        nodes.forEach(function(n) {
            var r = nodeBoundsRadius(n);
            minX = Math.min(minX, n.x - r);
            maxX = Math.max(maxX, n.x + r);
            minY = Math.min(minY, n.y - r);
            maxY = Math.max(maxY, n.y + r);
        });
        var boundsW = Math.max(maxX - minX, 1);
        var boundsH = Math.max(maxY - minY, 1);
        var padding = 56;
        state.fitScale = Math.min(
            (size.w - padding * 2) / boundsW,
            (size.h - padding * 2) / boundsH
        );
        state.zoomLevel = 1;
        var cx = (minX + maxX) / 2;
        var cy = (minY + maxY) / 2;
        state.viewPanX = size.w / 2 - cx * state.fitScale;
        state.viewPanY = size.h / 2 - cy * state.fitScale;
        updateZoomLabel();
    }

    function drawMap() {
        if (!ctx || !canvas) return;
        var size = getCanvasSize();
        var w = size.w;
        var h = size.h;
        var scale = getViewScale();
        ctx.clearRect(0, 0, w, h);
        if (!state.mindNodes.length) return;
        ctx.save();
        ctx.translate(state.viewPanX, state.viewPanY);
        ctx.scale(scale, scale);

        state.mindEdges.forEach(function(edge) {
            if (!edge.source || !edge.target) return;
            ctx.beginPath();
            ctx.moveTo(edge.source.x, edge.source.y);
            ctx.lineTo(edge.target.x, edge.target.y);
            ctx.strokeStyle = edge.source.depth === 0
                ? 'rgba(13,148,136,0.45)'
                : 'rgba(120,113,108,0.35)';
            ctx.lineWidth = (edge.source.depth === 0 ? 2.5 : 1.5) / scale;
            ctx.stroke();
        });

        state.mindNodes.forEach(function(node) {
            var r = mindNodeRadius(node);
            var selected = node.id === state.selectedMindNodeId;
            if (node.isRoot) {
                ctx.beginPath();
                ctx.arc(node.x, node.y, r, 0, Math.PI * 2);
                ctx.fillStyle = node.color || '#0d9488';
                ctx.fill();
                if (selected) {
                    ctx.strokeStyle = '#6366f1';
                    ctx.lineWidth = 3 / scale;
                    ctx.stroke();
                }
                ctx.font = 'bold ' + (14 / scale) + 'px sans-serif';
                ctx.fillStyle = '#fff';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                wrapMindMapLabel(node.label, node.x, node.y, r * 1.5, 14 / scale, '#fff', 'center');
            } else {
                ctx.beginPath();
                ctx.arc(node.x, node.y, r, 0, Math.PI * 2);
                ctx.fillStyle = selected ? '#6366f1' : (node.color || '#0d9488');
                ctx.fill();
                if (scale > 0.2) {
                    ctx.font = (11 / scale) + 'px sans-serif';
                    ctx.fillStyle = '#1c1917';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'top';
                    var label = node.label.length > 14 ? node.label.slice(0, 14) + '…' : node.label;
                    ctx.fillText(label, node.x, node.y + r + 6 / scale);
                }
            }
        });

        ctx.restore();
    }

    function wrapMindMapLabel(text, x, y, maxWidth, fontSize, color, align) {
        ctx.fillStyle = color;
        ctx.textAlign = align || 'center';
        ctx.textBaseline = 'middle';
        var chars = String(text).split('');
        var line = '';
        var lines = [];
        chars.forEach(function(ch) {
            var test = line + ch;
            if (ctx.measureText(test).width > maxWidth && line) {
                lines.push(line);
                line = ch;
            } else {
                line = test;
            }
        });
        if (line) lines.push(line);
        var lineHeight = fontSize * 1.2;
        var startY = y - ((lines.length - 1) * lineHeight) / 2;
        lines.forEach(function(ln, idx) {
            ctx.fillText(ln, x, startY + idx * lineHeight);
        });
    }

    function resizeCanvas() {
        if (!canvas) return;
        var rect = canvas.getBoundingClientRect();
        var ratio = window.devicePixelRatio || 1;
        canvas.width = rect.width * ratio;
        canvas.height = rect.height * ratio;
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        if (state.mindNodes.length) {
            computeFitView();
            drawMap();
        } else {
            drawMap();
        }
    }

    function resetMapView() {
        computeFitView();
        drawMap();
    }

    function zoomMapAt(screenX, screenY, factor) {
        var world = screenToWorld(screenX, screenY);
        state.zoomLevel = Math.max(0.2, Math.min(6, state.zoomLevel * factor));
        var newScale = getViewScale();
        state.viewPanX = screenX - world.x * newScale;
        state.viewPanY = screenY - world.y * newScale;
        updateZoomLabel();
        drawMap();
    }

    function showMapDetailNode(node) {
        var detail = document.getElementById('mapDetail');
        if (node.isRoot) {
            detail.innerHTML =
                '<h5><i class="fas fa-sitemap"></i> ' + escapeHtml(node.label) + '</h5>' +
                '<p class="text-muted small">文档中心节点</p>' +
                (state.mindMapMeta && state.mindMapMeta.document_id
                    ? '<a href="/documents/?doc=' + state.mindMapMeta.document_id +
                      '" class="kb-btn kb-btn-secondary btn-sm mt-2">打开文档</a>'
                    : '');
            return;
        }
        var html = '<h5><i class="fas fa-lightbulb"></i> ' + escapeHtml(node.label) + '</h5>' +
            '<p class="text-muted small">层级 ' + node.depth + ' · 知识要点</p>';
        if (state.mindMapMeta && state.mindMapMeta.document_id) {
            html += '<a href="/documents/?doc=' + state.mindMapMeta.document_id +
                '" class="kb-btn kb-btn-secondary btn-sm mt-2">查看来源文档</a>';
        } else {
            html += '<p class="small text-muted">该节点为文档内容的结构化要点。</p>';
        }
        detail.innerHTML = html;
    }

    function hitTest(worldX, worldY) {
        for (var i = state.mindNodes.length - 1; i >= 0; i--) {
            var n = state.mindNodes[i];
            var r = mindNodeRadius(n) + (n.isRoot ? 8 : 6);
            var dx = worldX - n.x;
            var dy = worldY - n.y;
            if (dx * dx + dy * dy <= r * r) return { type: 'node', node: n };
        }
        return null;
    }

    function bindCanvasEvents() {
        if (!canvas) return;
        canvas.addEventListener('mousedown', function(e) {
            var rect = canvas.getBoundingClientRect();
            var sx = e.clientX - rect.left;
            var sy = e.clientY - rect.top;
            var world = screenToWorld(sx, sy);
            var hit = hitTest(world.x, world.y);
            if (hit && hit.type === 'node') {
                state.panning = null;
                state.selectedMindNodeId = hit.node.id;
                showMapDetailNode(hit.node);
            } else if (e.button === 0) {
                state.panning = { startX: sx, startY: sy, panX: state.viewPanX, panY: state.viewPanY };
            }
            drawMap();
        });
        canvas.addEventListener('wheel', function(e) {
            e.preventDefault();
            var rect = canvas.getBoundingClientRect();
            var factor = e.deltaY > 0 ? 0.9 : 1.1;
            zoomMapAt(e.clientX - rect.left, e.clientY - rect.top, factor);
        }, { passive: false });
        window.addEventListener('mousemove', function(e) {
            if (!state.panning) return;
            var rect = canvas.getBoundingClientRect();
            var sx = e.clientX - rect.left;
            var sy = e.clientY - rect.top;
            state.viewPanX = state.panning.panX + (sx - state.panning.startX);
            state.viewPanY = state.panning.panY + (sy - state.panning.startY);
            drawMap();
        });
        window.addEventListener('mouseup', function() {
            state.panning = null;
        });
        window.addEventListener('resize', resizeCanvas);
        var btnResetZoom = document.getElementById('btnResetMapZoom');
        if (btnResetZoom) btnResetZoom.addEventListener('click', resetMapView);
    }

    function loadInsights() {
        return apiFetch('/api/cognition/insights/?min_strength=0.3&limit=40').then(function(data) {
            state.insights = data.insights || [];
            renderInsights();
        });
    }

    function showEnrichProgress(current, total, label) {
        var pct = total ? Math.round((current / total) * 100) : 0;
        document.getElementById('enrichProgressText').textContent = label ||
            ('正在解析 ' + current + ' / ' + total + ' 条联系...');
        document.getElementById('enrichProgressBar').style.width = pct + '%';
        $('#enrichProgressModal').modal('show');
    }

    function hideEnrichProgress() {
        $('#enrichProgressModal').modal('hide');
    }

    function renderInsights() {
        var grid = document.getElementById('insightsGrid');
        var empty = document.getElementById('insightsEmpty');
        document.getElementById('insightsCount').textContent = state.insights.length;
        if (!state.insights.length) {
            grid.innerHTML = '';
            empty.hidden = false;
            return;
        }
        empty.hidden = true;
        grid.innerHTML = state.insights.map(function(item) {
            var body = item.explanation
                ? '<p class="kb-insight-explanation">' + escapeHtml(item.explanation) + '</p>'
                : '<p class="kb-insight-pending">' + escapeHtml(item.reason || '仅有基础关联，点击解析获取具体联系说明。') + '</p>';
            var bridge = item.bridge_concept
                ? '<div class="kb-insight-bridge"><i class="fas fa-link" aria-hidden="true"></i> ' + escapeHtml(item.bridge_concept) + '</div>' : '';
            return '<div class="kb-insight-card">' +
                '<div class="ws-insight-topline"><span>文档之间的联系</span><span class="ws-neutral-pill">' + escapeHtml(item.link_type_label || '内容相关') + '</span></div>' +
                '<div class="ws-insight-documents"><a href="/documents/?doc=' + item.source_id + '"><i class="far fa-file-alt" aria-hidden="true"></i>' + escapeHtml(item.source_title) +
                '</a><i class="fas fa-arrows-alt-v" aria-hidden="true"></i><a href="/documents/?doc=' + item.target_id + '"><i class="far fa-file-alt" aria-hidden="true"></i>' + escapeHtml(item.target_title) + '</a></div>' +
                bridge + body + '<div class="ws-insight-footer"><span>' + (item.has_insight ? '已生成联系解析' : '等待进一步解析') + '</span>' +
                '<button type="button" class="kb-btn kb-btn-secondary btn-sm btn-enrich" data-link-id="' + item.id + '">' +
                '<i class="fas fa-magic"></i> ' + (item.has_insight ? '重新解析' : '深度解析') + '</button></div></div>';
        }).join('');
        grid.querySelectorAll('.btn-enrich').forEach(function(btn) {
            btn.addEventListener('click', function() {
                var item = state.insights.find(function(i) {
                    return i.id === parseInt(btn.dataset.linkId, 10);
                });
                enrichLink(parseInt(btn.dataset.linkId, 10), !!(item && item.has_insight));
            });
        });
    }

    var enrichAbort = null;
    var enrichHeartbeat = null;
    var ENRICH_TIMEOUT_MS = 90000;

    function cancelEnrich() {
        if (enrichAbort) enrichAbort.abort();
        if (enrichHeartbeat) {
            clearInterval(enrichHeartbeat);
            enrichHeartbeat = null;
        }
        hideEnrichProgress();
        showNotification('已取消深度解析', 'info');
    }

    function startEnrichHeartbeat(baseLabel) {
        var elapsed = 0;
        if (enrichHeartbeat) clearInterval(enrichHeartbeat);
        enrichHeartbeat = setInterval(function() {
            elapsed += 3;
            var bar = document.getElementById('enrichProgressBar');
            var text = document.getElementById('enrichProgressText');
            if (bar && bar.classList.contains('progress-bar-animated')) {
                bar.style.width = Math.min(90, 20 + elapsed * 2) + '%';
            }
            if (text) {
                text.textContent = baseLabel + '（已等待 ' + elapsed + ' 秒）';
            }
        }, 3000);
    }

    function enrichLink(linkId, force) {
        if (enrichAbort) enrichAbort.abort();
        enrichAbort = typeof AbortController !== 'undefined' ? new AbortController() : null;
        showEnrichProgress(force ? 1 : 0, 1, 'Agent 正在深度解析该知识联系...');
        startEnrichHeartbeat('Agent 正在深度解析该知识联系');
        apiFetchTimeout('/api/cognition/insights/' + linkId + '/enrich/', {
            method: 'POST',
            body: JSON.stringify({ force: !!force }),
            signal: enrichAbort ? enrichAbort.signal : undefined,
        }, ENRICH_TIMEOUT_MS)
            .then(function() {
                hideEnrichProgress();
                showNotification(force ? '联系洞察已重新解析' : '联系洞察已更新', 'success');
                loadInsights();
            })
            .catch(function(err) {
                hideEnrichProgress();
                if (err.message !== '已取消生成') {
                    showNotification(err.message, 'error');
                }
            })
            .finally(function() {
                enrichAbort = null;
                if (enrichHeartbeat) {
                    clearInterval(enrichHeartbeat);
                    enrichHeartbeat = null;
                }
            });
    }

    function enrichAllInsights() {
        var targets = state.insights.filter(function(i) { return !i.has_insight; });
        if (!targets.length) targets = state.insights.slice(0, 15);
        if (!targets.length) {
            showNotification('暂无需要解析的关联', 'warning');
            return;
        }
        var btn = document.getElementById('btnEnrichAllInsights');
        if (btn) btn.disabled = true;
        if (enrichAbort) enrichAbort.abort();
        enrichAbort = typeof AbortController !== 'undefined' ? new AbortController() : null;
        showEnrichProgress(0, targets.length, '准备深度解析...');
        var chain = Promise.resolve();
        var done = 0;
        targets.forEach(function(item) {
            chain = chain.then(function() {
                if (enrichAbort && enrichAbort.signal.aborted) {
                    return Promise.reject(new Error('已取消生成'));
                }
                showEnrichProgress(done, targets.length, '正在解析 ' + (done + 1) + ' / ' + targets.length + ' 条联系...');
                return apiFetchTimeout('/api/cognition/insights/' + item.id + '/enrich/', {
                    method: 'POST',
                    body: JSON.stringify({ force: false }),
                    signal: enrichAbort ? enrichAbort.signal : undefined,
                }, ENRICH_TIMEOUT_MS);
            }).then(function() {
                done += 1;
            });
        });
        chain.then(function() {
            hideEnrichProgress();
            showNotification('已解析 ' + done + ' 条联系', 'success');
            loadInsights();
        }).catch(function(err) {
            hideEnrichProgress();
            if (err.message !== '已取消生成') {
                showNotification(err.message, 'error');
            }
        }).finally(function() {
            enrichAbort = null;
            if (btn) btn.disabled = false;
        });
    }

    function refreshMemoryStats() {
        return apiFetch('/api/memory/overview/').then(function(data) {
            renderMemorySidebar(data);
            if (state.overview) {
                state.overview.memory = data;
                renderStats(state.overview);
            }
        });
    }

    function loadNextDueBatch() {
        return apiFetch('/api/memory/due/?limit=20').then(function(dueData) {
            state.dueCards = dueData.cards || [];
            state.sessionBatchTotal = state.dueCards.length;
            state.sessionReviewed = 0;
            state.currentCardIndex = 0;
            state.answerShown = false;
            renderFlashcard();
        });
    }

    function loadMemory() {
        return Promise.all([
            apiFetch('/api/memory/overview/'),
            apiFetch('/api/memory/due/?limit=20'),
        ]).then(function(results) {
            var overview = results[0] || {};
            var dueData = results[1] || {};
            renderMemorySidebar(overview);
            state.dueCards = dueData.cards || [];
            state.sessionBatchTotal = state.dueCards.length;
            state.sessionReviewed = 0;
            state.currentCardIndex = 0;
            state.answerShown = false;
            renderFlashcard();
        }).catch(function(err) {
            showNotification(err.message, 'error');
        });
    }

    function renderMemorySidebar(data) {
        var el = document.getElementById('memorySidebarStats');
        el.innerHTML = reviewStat('记忆卡片', data.total_cards || 0) + reviewStat('待复习', data.due_count || 0) +
            reviewStat('平均掌握度', formatMasteryPercent(data.avg_mastery) + '%') + reviewStat('已精通（≥75%）', data.mastered_count || 0);
    }

    function reviewStat(label, value) {
        return '<div class="ws-review-stat"><span>' + escapeHtml(label) + '</span><strong>' + escapeHtml(String(value)) + '</strong></div>';
    }

    function renderFlashcard() {
        var total = state.sessionBatchTotal || state.dueCards.length;
        document.getElementById('memorySessionLabel').textContent = total ? '本轮已复习 ' + state.sessionReviewed + ' / ' + total : '当前没有待复习卡片';
        document.getElementById('memorySessionProgress').style.width = (total ? Math.min(100, state.sessionReviewed / total * 100) : 0) + '%';
        var card = state.dueCards[state.currentCardIndex];
        var front = document.getElementById('flashcardFront');
        var back = document.getElementById('flashcardBack');
        var meta = document.getElementById('flashcardMeta');
        var showBtn = document.getElementById('btnShowAnswer');
        var ratings = document.getElementById('flashcardRatings');

        if (!card) {
            front.innerHTML = '<div class="ws-empty-state"><span class="ws-empty-icon"><i class="far fa-check-circle" aria-hidden="true"></i></span><h3>' +
                (state.sessionReviewed > 0 ? '这一轮，已经完成' : '此刻没有待复习卡片') + '</h3><p>' +
                (state.sessionReviewed > 0 ? '本轮已复习 ' + state.sessionReviewed + ' 张卡片，给自己一点消化的时间。' : '可以生成新卡片，或留待下一次复习。') + '</p></div>';
            back.hidden = true;
            meta.textContent = state.sessionReviewed > 0
                ? '本轮进度 ' + state.sessionReviewed + '/' + (state.sessionBatchTotal || state.sessionReviewed)
                : '';
            showBtn.disabled = true;
            ratings.hidden = true;
            var addWrongBtn = document.getElementById('btnAddCardToWrongbook');
            if (addWrongBtn) addWrongBtn.disabled = true;
            return;
        }

        var sessionTotal = state.sessionBatchTotal || state.dueCards.length;
        var sessionCurrent = (state.sessionReviewed || 0) + 1;
        meta.textContent = card.document_title + ' · 掌握度 ' + card.mastery + '% · 第 ' +
            sessionCurrent + '/' + sessionTotal + ' 张';
        front.innerHTML = '<div><div class="kb-insight-bridge">' + escapeHtml(card.concept) + '</div><p>' +
            escapeHtml(card.front) + '</p></div>';
        back.innerHTML = escapeHtml(card.back);
        back.hidden = !state.answerShown;
        showBtn.disabled = state.answerShown;
        ratings.hidden = !state.answerShown;
        var addWrongBtn = document.getElementById('btnAddCardToWrongbook');
        if (addWrongBtn) addWrongBtn.disabled = false;
    }

    function addCurrentCardToWrongbook() {
        var card = state.dueCards[state.currentCardIndex];
        if (!card) return;
        var btn = document.getElementById('btnAddCardToWrongbook');
        if (btn) btn.disabled = true;
        apiFetch('/api/wrongbook/add/', {
            method: 'POST',
            body: JSON.stringify({ concept_card_id: card.id }),
        }).then(function(data) {
            showNotification(
                data.message || (data.created ? '已加入错题本' : '该卡片已在错题本中'),
                data.created ? 'success' : 'info'
            );
            if (state.overview) {
                return apiFetch('/api/wrongbook/overview/').then(function(wb) {
                    state.overview.wrongbook = wb;
                    renderStats(state.overview);
                });
            }
        }).catch(function(err) {
            showNotification(err.message, 'error');
        }).finally(function() {
            var card2 = state.dueCards[state.currentCardIndex];
            if (btn && card2) btn.disabled = false;
        });
    }

    function submitCardReview(rating) {
        var card = state.dueCards[state.currentCardIndex];
        if (!card) return;
        document.querySelectorAll('#flashcardRatings .kb-rating').forEach(function(btn) { btn.disabled = true; });
        apiFetch('/api/memory/review/', {
            method: 'POST',
            body: JSON.stringify({ card_id: card.id, rating: rating }),
        }).then(function() {
            state.dueCards.splice(state.currentCardIndex, 1);
            state.sessionReviewed = (state.sessionReviewed || 0) + 1;
            if (state.currentCardIndex >= state.dueCards.length) {
                state.currentCardIndex = 0;
            }
            state.answerShown = false;
            renderFlashcard();
            return refreshMemoryStats();
        }).then(function() {
            if (state.dueCards.length === 0 && state.sessionReviewed > 0) {
                return loadNextDueBatch();
            }
        }).catch(function(err) {
            showNotification(err.message, 'error');
        }).finally(function() {
            document.querySelectorAll('#flashcardRatings .kb-rating').forEach(function(btn) { btn.disabled = false; });
        });
    }

    function showCardGenProgress(done, total, label) {
        var modal = document.getElementById('cardGenProgressModal');
        if (!modal) return;
        var pct = total ? Math.round((done / total) * 100) : 0;
        document.getElementById('cardGenProgressText').textContent = label;
        document.getElementById('cardGenProgressBar').style.width = pct + '%';
        $('#cardGenProgressModal').modal('show');
    }

    function hideCardGenProgress() {
        $('#cardGenProgressModal').modal('hide');
    }

    var cardGenAbort = null;

    function generateMemoryCards() {
        var btn = document.getElementById('btnGenerateCards');
        if (!btn || btn.disabled) return;
        btn.disabled = true;
        var initialRemaining = null;
        var rounds = 0;
        var maxRounds = 30;
        cardGenAbort = typeof AbortController !== 'undefined' ? new AbortController() : null;
        showCardGenProgress(0, 1, '正在生成记忆卡片...');

        function runBatch(accumulated) {
            accumulated = accumulated || 0;
            rounds += 1;
            if (rounds > maxRounds) {
                return Promise.reject(new Error('生成轮次过多，请刷新页面后重试'));
            }
            if (cardGenAbort && cardGenAbort.signal.aborted) {
                return Promise.reject(new Error('已取消生成'));
            }
            var options = {
                method: 'POST',
                body: JSON.stringify({ count: 3, batch_size: 12, use_llm: true }),
            };
            if (cardGenAbort) {
                options.signal = cardGenAbort.signal;
            }
            return apiFetchTimeout('/api/memory/generate/', options, 120000).then(function(data) {
                accumulated += data.created_cards || 0;
                var remaining = data.remaining_documents || 0;
                var totalCards = data.total_cards || 0;
                if (initialRemaining === null) {
                    initialRemaining = remaining + (data.processed_documents || 0);
                }
                if (data.done || remaining === 0) {
                    return {
                        accumulated: accumulated,
                        total_cards: totalCards,
                        already_done: !accumulated && rounds === 1,
                    };
                }
                if (data.stalled || (data.processed_documents === 0 && remaining > 0)) {
                    return Promise.reject(new Error('部分文档未能生成卡片，请刷新后重试'));
                }
                var doneDocs = Math.max(0, initialRemaining - remaining);
                showCardGenProgress(
                    doneDocs,
                    initialRemaining,
                    '已处理 ' + doneDocs + ' / ' + initialRemaining + ' 篇，共 ' + totalCards + ' 张卡片...'
                );
                return runBatch(accumulated);
            });
        }

        runBatch(0).then(function(result) {
            hideCardGenProgress();
            if (result.already_done && !result.accumulated) {
                showNotification('所有文档已有记忆卡片，共 ' + (result.total_cards || 0) + ' 张', 'info');
            } else {
                showNotification(
                    '记忆卡片已就绪，共 ' + (result.total_cards || 0) + ' 张（本次新增 ' +
                    (result.accumulated || 0) + ' 张）',
                    'success'
                );
            }
            loadMemory();
            loadOverview();
        }).catch(function(err) {
            hideCardGenProgress();
            if (err.message !== '已取消生成') {
                showNotification(err.message, 'error');
            }
            loadMemory();
            loadOverview();
        }).finally(function() {
            cardGenAbort = null;
            btn.disabled = false;
        });
    }

    function cancelCardGeneration() {
        if (cardGenAbort) {
            cardGenAbort.abort();
        }
        hideCardGenProgress();
        loadMemory();
        loadOverview();
        var btn = document.getElementById('btnGenerateCards');
        if (btn) btn.disabled = false;
    }

    function refreshWrongbookStats() {
        return apiFetch('/api/wrongbook/overview/').then(function(data) {
            renderWrongbookSidebar(data);
            if (state.overview) {
                state.overview.wrongbook = data;
                renderStats(state.overview);
            }
        });
    }

    function selectWrongItem(itemId) {
        if (!itemId) return Promise.resolve();
        state.selectedWrongId = itemId;
        state.wrongAnswerShown = false;
        return apiFetch('/api/wrongbook/detail/?id=' + itemId).then(function(data) {
            state.selectedWrongItem = data.item || null;
            renderWrongbookList(state.wrongItems);
            renderWrongFlashcard();
        }).catch(function(err) {
            showNotification(err.message, 'error');
        });
    }

    function pickInitialWrongItem(items) {
        if (!items.length) return null;
        var prev = state.selectedWrongId;
        if (prev && items.some(function(i) { return i.id === prev; })) {
            return prev;
        }
        var due = items.find(function(i) { return i.is_due; });
        return due ? due.id : items[0].id;
    }

    function loadWrongbook() {
        return Promise.all([
            apiFetch('/api/wrongbook/overview/'),
            apiFetch('/api/wrongbook/list/?limit=100'),
        ]).then(function(results) {
            var overview = results[0] || {};
            var listData = results[1] || {};
            state.wrongItems = listData.items || [];
            renderWrongbookSidebar(overview, state.wrongItems);
            renderWrongbookList(state.wrongItems);
            var initialId = pickInitialWrongItem(state.wrongItems);
            if (initialId) {
                return selectWrongItem(initialId);
            }
            state.selectedWrongId = null;
            state.selectedWrongItem = null;
            state.wrongAnswerShown = false;
            renderWrongFlashcard();
        }).catch(function(err) {
            showNotification(err.message, 'error');
        });
    }

    function renderWrongbookSidebar(data) {
        var el = document.getElementById('wrongbookSidebarStats');
        if (!el) return;
        el.innerHTML = reviewStat('收藏错题', data.total || 0) + reviewStat('待复习', data.due_count || 0) +
            reviewStat('平均掌握度', formatMasteryPercent(data.avg_mastery) + '%') + reviewStat('已精通（≥75%）', data.mastered_count || 0);
    }

    function renderWrongbookList(items) {
        var el = document.getElementById('wrongbookList');
        if (!el) return;
        if (!items.length) {
            el.innerHTML = '<p class="text-muted small mb-0">还没有收藏的错题。可以从记忆训练或学习助手中添加。</p>';
            return;
        }
        el.innerHTML = items.map(function(item) {
            var active = item.id === state.selectedWrongId ? ' is-active' : '';
            var dueBadge = item.is_due
                ? '<span class="kb-wrongbook-due-badge">待复习</span>'
                : '';
            return '<div class="kb-wrongbook-item' + active + '" data-id="' + item.id + '" role="button" tabindex="0">' +
                '<div class="kb-wrongbook-item-body">' +
                '<div class="kb-wrongbook-item-front">' + escapeHtml(item.front.slice(0, 80)) +
                (item.front.length > 80 ? '…' : '') + dueBadge + '</div>' +
                '<div class="kb-wrongbook-item-meta">' +
                escapeHtml(item.source_label || '') + ' · 掌握度 ' + item.mastery + '%' +
                (item.is_due ? '' : ' · 下次 ' + escapeHtml(item.next_review_at || '')) +
                '</div></div>' +
                '<button type="button" class="kb-wrongbook-delete" data-id="' + item.id + '" title="删除">' +
                '<i class="fas fa-trash-alt"></i></button></div>';
        }).join('');
    }

    function renderWrongFlashcard() {
        var item = state.selectedWrongItem;
        var meta = document.getElementById('wrongFlashcardMeta');
        var front = document.getElementById('wrongFlashcardFront');
        var back = document.getElementById('wrongFlashcardBack');
        var showBtn = document.getElementById('btnWrongShowAnswer');
        var ratings = document.getElementById('wrongFlashcardRatings');
        if (!meta || !front || !back || !showBtn || !ratings) return;

        if (!item) {
            front.innerHTML = state.wrongItems.length
                ? '<p class="text-muted">请从左侧目录选择一道错题</p>'
                : '<p class="text-muted">暂无错题。可从记忆训练或内容生成中添加。</p>';
            back.hidden = true;
            back.innerHTML = '';
            meta.textContent = '';
            showBtn.disabled = true;
            ratings.hidden = true;
            return;
        }

        var dueLabel = item.is_due ? ' · 待复习' : '';
        meta.textContent = (item.source_label || '错题') + ' · 掌握度 ' + item.mastery + '%' +
            dueLabel + ' · 下次复习 ' + (item.next_review_at || '');

        var optionsHtml = '';
        if (item.options && item.options.length) {
            optionsHtml = '<ul class="kb-wrongbook-options">' + item.options.map(function(opt) {
                var label = opt.key ? (opt.key + '. ' + (opt.text || '')) : (opt.text || '');
                return '<li>' + escapeHtml(label) + '</li>';
            }).join('') + '</ul>';
        }
        front.innerHTML = '<div><div class="kb-insight-bridge">' +
            escapeHtml(item.question_type_label || item.question_type || '') + '</div><p>' +
            escapeHtml(item.front) + '</p>' + optionsHtml + '</div>';

        var backHtml = '<p><strong>答案：</strong>' + escapeHtml(item.back) + '</p>';
        if (item.explanation) {
            backHtml += '<p class="text-muted small mt-2"><strong>解析：</strong>' +
                escapeHtml(item.explanation) + '</p>';
        }
        back.innerHTML = backHtml;
        back.hidden = !state.wrongAnswerShown;
        showBtn.disabled = state.wrongAnswerShown;
        ratings.hidden = !state.wrongAnswerShown;
    }

    function submitWrongReview(rating) {
        var item = state.selectedWrongItem;
        if (!item) return;
        document.querySelectorAll('[data-wrong-rating]').forEach(function(btn) { btn.disabled = true; });
        apiFetch('/api/wrongbook/review/', {
            method: 'POST',
            body: JSON.stringify({ item_id: item.id, rating: rating }),
        }).then(function(result) {
            state.wrongAnswerShown = false;
            if (state.selectedWrongItem) {
                state.selectedWrongItem.mastery = result.mastery;
                state.selectedWrongItem.next_review_at = result.next_review_at;
                state.selectedWrongItem.ebbinghaus_stage = result.ebbinghaus_stage;
                state.selectedWrongItem.is_due = false;
            }
            renderWrongFlashcard();
            return refreshWrongbookStats().then(function() {
                return apiFetch('/api/wrongbook/list/?limit=100');
            });
        }).then(function(listData) {
            if (listData) {
                state.wrongItems = listData.items || [];
                renderWrongbookList(state.wrongItems);
            }
            if (state.selectedWrongId) {
                return selectWrongItem(state.selectedWrongId);
            }
        }).catch(function(err) {
            showNotification(err.message, 'error');
        }).finally(function() {
            document.querySelectorAll('[data-wrong-rating]').forEach(function(btn) { btn.disabled = false; });
        });
    }

    function deleteWrongItem(itemId) {
        if (!itemId) return;
        apiFetch('/api/wrongbook/delete/', {
            method: 'POST',
            body: JSON.stringify({ item_id: itemId }),
        }).then(function() {
            state.wrongItems = state.wrongItems.filter(function(i) { return i.id !== itemId; });
            if (state.selectedWrongId === itemId) {
                state.selectedWrongId = null;
                state.selectedWrongItem = null;
                state.wrongAnswerShown = false;
            }
            renderWrongbookList(state.wrongItems);
            showNotification('已删除错题', 'success');
            return refreshWrongbookStats().then(function() {
                if (state.wrongItems.length) {
                    return selectWrongItem(state.wrongItems[0].id);
                }
                renderWrongFlashcard();
            });
        }).catch(function(err) {
            showNotification(err.message, 'error');
        });
    }

    function loadPaths() {
        return loadWrongbook();
    }

    function renderPaths() {
        /* 已替换为错题本 */
    }

    function refreshAll() {
        return loadOverview()
            .then(loadInsights)
            .then(loadMemory)
            .then(loadPaths);
    }

    document.querySelectorAll('.kb-cognition-tab').forEach(function(btn) {
        btn.addEventListener('click', function() { setTab(btn.dataset.tab); });
    });
    document.getElementById('btnRefreshCognition').addEventListener('click', function() {
        refreshAll().then(function() { showNotification('已刷新', 'success'); });
    });
    document.getElementById('btnEnrichAllInsights').addEventListener('click', enrichAllInsights);
    var btnCancelEnrich = document.getElementById('enrichProgressCancel');
    if (btnCancelEnrich) {
        btnCancelEnrich.addEventListener('click', cancelEnrich);
    }
    document.getElementById('btnGenerateCards').addEventListener('click', generateMemoryCards);
    var btnCancelCardGen = document.getElementById('btnCancelCardGen');
    if (btnCancelCardGen) {
        btnCancelCardGen.addEventListener('click', cancelCardGeneration);
    }
    document.getElementById('btnShowAnswer').addEventListener('click', function() {
        state.answerShown = true;
        renderFlashcard();
    });
    var btnAddCardToWrongbook = document.getElementById('btnAddCardToWrongbook');
    if (btnAddCardToWrongbook) {
        btnAddCardToWrongbook.addEventListener('click', addCurrentCardToWrongbook);
    }
    document.querySelectorAll('#flashcardRatings .kb-rating').forEach(function(btn) {
        btn.addEventListener('click', function() { submitCardReview(btn.dataset.rating); });
    });
    var btnWrongShowAnswer = document.getElementById('btnWrongShowAnswer');
    if (btnWrongShowAnswer) {
        btnWrongShowAnswer.addEventListener('click', function() {
            state.wrongAnswerShown = true;
            renderWrongFlashcard();
        });
    }
    document.querySelectorAll('#wrongFlashcardRatings [data-wrong-rating]').forEach(function(btn) {
        btn.addEventListener('click', function() { submitWrongReview(btn.dataset.wrongRating); });
    });
    var wrongbookList = document.getElementById('wrongbookList');
    if (wrongbookList) {
        wrongbookList.addEventListener('click', function(e) {
            var delBtn = e.target.closest('.kb-wrongbook-delete');
            if (delBtn) {
                e.stopPropagation();
                deleteWrongItem(parseInt(delBtn.dataset.id, 10));
                return;
            }
            var row = e.target.closest('.kb-wrongbook-item');
            if (row) {
                selectWrongItem(parseInt(row.dataset.id, 10));
            }
        });
    }

    bindCanvasEvents();
    document.querySelectorAll('[data-open-cognition-tab]').forEach(function(button) {
        button.addEventListener('click', function() { setTab(button.dataset.openCognitionTab); });
    });
    document.querySelectorAll('.kb-cognition-tab').forEach(function(button, index, buttons) {
        button.addEventListener('keydown', function(event) {
            if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].indexOf(event.key) < 0) return;
            event.preventDefault();
            var target = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 :
                (index + (event.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length;
            setTab(buttons[target].dataset.tab); buttons[target].focus();
        });
    });
    if (wrongbookList) wrongbookList.addEventListener('keydown', function(event) {
        if (event.target.classList.contains('kb-wrongbook-item') && (event.key === 'Enter' || event.key === ' ')) {
            event.preventDefault(); event.target.click();
        }
    });
    bindMindmapComposer();
    var initialTab = new URLSearchParams(location.search).get('tab');
    setTab(['map', 'insights', 'memory', 'wrongbook'].indexOf(initialTab) >= 0 ? initialTab : 'map');
    setMindMapEmpty(true);
    refreshAll();
})();
