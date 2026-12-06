(function() {
    'use strict';

    var input = document.getElementById('searchQuery');
    var form = document.getElementById('searchForm');
    var results = document.getElementById('searchResults');
    var count = document.getElementById('searchResultCount');
    var meta = document.getElementById('searchResultMeta');
    var submit = document.getElementById('searchSubmit');
    var clear = document.getElementById('clearSearch');
    var requestSequence = 0;
    var initialHtml = results.innerHTML;

    function loadCategories() {
        return apiFetch('/api/categories/').then(function(data) {
            var select = document.getElementById('searchCategory');
            (data.categories || []).forEach(function(category) {
                var option = document.createElement('option');
                option.value = category.name;
                option.textContent = category.name;
                select.appendChild(option);
            });
        }).catch(function() {
            meta.textContent = '分类暂不可用，仍可搜索全部资料';
        });
    }

    function emptyState(icon, title, description, retry) {
        return '<div class="ws-panel ws-search-empty ws-empty-state">' +
            '<span class="ws-empty-icon"><i class="fas fa-' + icon + '" aria-hidden="true"></i></span>' +
            '<h3>' + escapeHtml(title) + '</h3><p>' + escapeHtml(description) + '</p>' +
            (retry ? '<button type="button" class="kb-btn kb-btn-secondary" data-search-retry>重新搜索</button>' : '') + '</div>';
    }

    function setLoading(loading) {
        submit.disabled = loading;
        submit.innerHTML = loading ? '<span class="spinner-inline"></span> 查找中' : '搜索 <i class="fas fa-arrow-right" aria-hidden="true"></i>';
        results.setAttribute('aria-busy', String(loading));
    }

    function resultCard(result, index, query) {
        var params = new URLSearchParams({ doc: result.document_id, q: query });
        if (result.chunk_id != null) params.set('chunk', result.chunk_id);
        params.set('offset', result.char_offset || 0);
        if (result.anchor) params.set('anchor', result.anchor);
        var url = '/documents/?' + params.toString();
        var category = result.category || '未分类';
        var source = '<span class="ws-result-source">' + escapeHtml(category) + ' · 文档原文片段</span>';
        var tags = (result.tags || []).map(function(tag) { return '<span class="tag-pill">' + escapeHtml(tag) + '</span>'; }).join('');
        return '<article class="ws-result-card"><div class="ws-result-card-head">' +
            '<span class="ws-file-icon"><i class="far fa-file-alt" aria-hidden="true"></i></span>' +
            '<div><h3><a href="' + escapeHtml(url) + '">' + escapeHtml(result.title) + '</a></h3>' + source + '</div>' +
            '<span class="ws-result-rank">' + String(index + 1).padStart(2, '0') + '</span></div>' +
            '<p class="ws-result-snippet">' + renderHighlight(result.highlight || result.content || '') + '</p>' +
            '<div class="ws-result-card-foot"><div>' + (tags || '<span class="ws-neutral-pill">' + escapeHtml(category) + '</span>') + '</div>' +
            '<a href="' + escapeHtml(url) + '">定位到原文 <i class="fas fa-arrow-right" aria-hidden="true"></i></a></div></article>';
    }

    function doSearch() {
        var query = input.value.trim();
        if (!query) { input.focus(); return; }
        var sequence = ++requestSequence;
        var started = performance.now();
        clear.hidden = false;
        setLoading(true);
        count.textContent = '…';
        meta.textContent = '正在查找相关内容';
        results.innerHTML = '<div class="ws-search-skeleton" aria-hidden="true"><span></span><span></span><span></span></div>'.repeat(2);
        var params = new URLSearchParams({ q: query, top_k: document.getElementById('searchTopK').value });
        var category = document.getElementById('searchCategory').value;
        if (category) params.set('category', category);
        history.replaceState(null, '', location.pathname + '?' + params.toString());
        return apiFetch('/api/search/?' + params.toString()).then(function(data) {
            if (sequence !== requestSequence) return;
            var items = data.results || [];
            count.textContent = items.length;
            var duration = ((performance.now() - started) / 1000).toFixed(2);
            meta.textContent = '按相关度排序 · 本次检索 ' + duration + ' 秒';
            results.innerHTML = items.length
                ? items.map(function(item, index) { return resultCard(item, index, data.query || query); }).join('')
                : emptyState('search', '暂时没有找到相关内容', '试试更简短的核心关键词，或切换到全部分类再搜索。', false);
        }).catch(function(error) {
            if (sequence !== requestSequence) return;
            count.textContent = '—';
            meta.textContent = '本次检索未完成';
            results.innerHTML = emptyState('wifi', '检索暂时不可用', error.message, true);
        }).finally(function() {
            if (sequence === requestSequence) setLoading(false);
        });
    }

    form.addEventListener('submit', function(event) { event.preventDefault(); doSearch(); });
    input.addEventListener('input', function() { clear.hidden = !input.value; });
    clear.addEventListener('click', function() {
        requestSequence += 1;
        input.value = '';
        clear.hidden = true;
        count.textContent = '—';
        meta.textContent = '输入关键词开始查找';
        results.innerHTML = initialHtml;
        history.replaceState(null, '', location.pathname);
        setLoading(false);
        input.focus();
    });
    ['searchCategory', 'searchTopK'].forEach(function(id) {
        document.getElementById(id).addEventListener('change', function() { if (input.value.trim()) doSearch(); });
    });
    document.querySelectorAll('[data-search-example]').forEach(function(button) {
        button.addEventListener('click', function() { input.value = button.dataset.searchExample; doSearch(); });
    });
    results.addEventListener('click', function(event) { if (event.target.closest('[data-search-retry]')) doSearch(); });
    window.doSearch = doSearch;
    loadCategories().then(function() {
        var params = new URLSearchParams(location.search);
        var query = params.get('q');
        if (!query) return;
        input.value = query.slice(0, 1000);
        if (params.has('category')) document.getElementById('searchCategory').value = params.get('category');
        if (['5', '10', '20'].indexOf(params.get('top_k')) >= 0) document.getElementById('searchTopK').value = params.get('top_k');
        doSearch();
    });
})();
