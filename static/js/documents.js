var allDocuments = [];
var currentDocId = null;
var selectedFile = null;

document.addEventListener('DOMContentLoaded', function() {
    loadDocuments();
    setupDragDrop();
    setupDetailModal();
    var fileInput = document.getElementById('fileInput');
    if (fileInput) {
        fileInput.addEventListener('change', function(e) {
            selectedFile = e.target.files[0] || null;
            updateFileHint();
            if (selectedFile) {
                uploadDocument();
            }
        });
    }
});

function setupDragDrop() {
    var zone = document.getElementById('uploadZone');
    if (!zone) return;

    zone.addEventListener('dragover', function(e) {
        e.preventDefault();
        zone.classList.add('dragover');
    });
    zone.addEventListener('dragleave', function() {
        zone.classList.remove('dragover');
    });
    zone.addEventListener('drop', function(e) {
        e.preventDefault();
        zone.classList.remove('dragover');
        if (e.dataTransfer.files && e.dataTransfer.files.length) {
            selectedFile = e.dataTransfer.files[0];
            updateFileHint();
            uploadDocument();
        }
    });

    zone.addEventListener('click', function(e) {
        if (e.target.id === 'fileInput') return;
        e.preventDefault();
        document.getElementById('fileInput').click();
    });
}

function updateFileHint() {
    var hint = document.getElementById('fileHint');
    if (!hint) return;
    if (selectedFile) {
        hint.innerHTML = '<i class="fas fa-check-circle" style="color:var(--c-accent);"></i> 已选择：<strong>' +
            escapeHtml(selectedFile.name) + '</strong>（' + formatSize(selectedFile.size) + '）';
    } else {
        hint.textContent = '';
    }
}

function setupDetailModal() {
    var modal = $('#docDetailModal');
    if (!modal.length) return;
    modal.on('hidden.bs.modal', function() {
        $('.modal-backdrop').remove();
        $('body').removeClass('modal-open').css('padding-right', '');
    });
}

function openDetailModal() {
    var modal = $('#docDetailModal');
    modal.appendTo('body').modal({
        backdrop: true,
        keyboard: true,
        show: true
    });
}

function closeDetailModal() {
    $('#docDetailModal').modal('hide');
}

function formatSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

function loadDocuments() {
    apiFetch('/api/documents/').then(function(data) {
        allDocuments = data.documents;
        renderDocList(allDocuments);
    }).catch(function(err) {
        showNotification(err.message, 'error');
        var container = document.getElementById('docList');
        if (container) {
            container.innerHTML = '<div class="text-center p-4 text-danger">' + escapeHtml(err.message) + '</div>';
        }
    });
}

function renderDocList(docs) {
    var container = document.getElementById('docList');
    if (!docs.length) {
        container.innerHTML = '<div class="text-center p-4 text-muted">暂无文档，请上传第一个文档</div>';
        return;
    }
    var html = '';
    docs.forEach(function(doc) {
        var tags = (doc.tags || []).map(function(t) {
            return '<span class="tag-pill">' + escapeHtml(t) + '</span>';
        }).join('');
        html += '<div class="doc-list-item" data-title="' + escapeHtml(doc.title.toLowerCase()) + '">' +
            '<div style="flex:1;cursor:pointer;" onclick="showDetail(' + doc.id + ')">' +
            '<div style="font-weight:600;">' + escapeHtml(doc.title) + '</div>' +
            '<div class="doc-meta">' + escapeHtml(doc.file_type) + ' · ' + doc.chunk_count + ' 分块 · ' + doc.updated_at +
            (doc.category ? ' · ' + escapeHtml(doc.category) : '') + '</div>' +
            (tags ? '<div class="mt-1">' + tags + '</div>' : '') +
            '</div>' + statusBadge(doc.status) + '</div>';
    });
    container.innerHTML = html;
}

function filterDocuments() {
    var term = document.getElementById('docFilter').value.toLowerCase();
    document.querySelectorAll('.doc-list-item').forEach(function(el) {
        el.style.display = el.dataset.title.includes(term) ? '' : 'none';
    });
}

function uploadDocument() {
    var btn = document.getElementById('uploadBtn');
    var formData = new FormData();
    var title = document.getElementById('docTitle').value.trim();
    var textContent = document.getElementById('textContent').value.trim();

    if (selectedFile) {
        formData.append('file', selectedFile);
        if (title) formData.append('title', title);
    } else if (textContent) {
        formData.append('content', textContent);
        formData.append('title', title || '手动笔记');
    } else {
        showNotification('请选择文件或输入文本', 'warning');
        return;
    }

    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-inline"></span> 处理中...';

    apiFetch('/api/documents/upload/', { method: 'POST', body: formData })
        .then(function(data) {
            var doc = data.document;
            if (doc.status === 'failed') {
                showNotification('文档解析失败：' + (doc.parse_error || '未知错误'), 'error');
            } else {
                showNotification('文档已添加并解析', 'success');
            }
            document.getElementById('docTitle').value = '';
            document.getElementById('textContent').value = '';
            selectedFile = null;
            document.getElementById('fileInput').value = '';
            updateFileHint();
            loadDocuments();
        })
        .catch(function(err) {
            showNotification(err.message, 'error');
        })
        .finally(function() {
            btn.disabled = false;
            btn.innerHTML = '<i class="fas fa-plus"></i> 添加到知识库';
        });
}

function showDetail(docId) {
    currentDocId = docId;
    apiFetch('/api/documents/' + docId + '/').then(function(data) {
        var doc = data.document;
        document.getElementById('detailTitle').textContent = doc.title;
        var html = statusBadge(doc.status) +
            '<p class="doc-meta mt-2">' + escapeHtml(doc.file_type) + ' · ' + doc.chunk_count + ' 分块</p>';
        if (doc.summary) html += '<p><strong>摘要：</strong>' + escapeHtml(doc.summary) + '</p>';
        if (data.suggestions && data.suggestions.length) {
            html += '<p><strong>建议：</strong></p><ul>';
            data.suggestions.forEach(function(s) { html += '<li>' + escapeHtml(s) + '</li>'; });
            html += '</ul>';
        }
        if (data.links && data.links.length) {
            html += '<p><strong>关联文档：</strong></p><ul>';
            data.links.forEach(function(l) {
                html += '<li><a href="#" onclick="showDetail(' + l.target_id + ');return false;">' +
                    escapeHtml(l.target_title) + '</a> (' + l.strength.toFixed(2) + ')</li>';
            });
            html += '</ul>';
        }
        html += '<div class="gen-output mt-2">' + escapeHtml(data.content_preview || '') + '</div>';
        document.getElementById('detailBody').innerHTML = html;
        openDetailModal();
    }).catch(function(err) {
        showNotification(err.message, 'error');
    });
}

function deleteDoc() {
    if (!currentDocId || !confirm('确定删除此文档？')) return;
    apiFetch('/api/documents/' + currentDocId + '/delete/', { method: 'DELETE' })
        .then(function() {
            showNotification('文档已删除', 'success');
            closeDetailModal();
            loadDocuments();
        })
        .catch(function(err) { showNotification(err.message, 'error'); });
}

function reprocessDoc() {
    if (!currentDocId) return;
    apiFetch('/api/documents/' + currentDocId + '/reprocess/', { method: 'POST' })
        .then(function() {
            showNotification('重新解析完成', 'success');
            showDetail(currentDocId);
            loadDocuments();
        })
        .catch(function(err) { showNotification(err.message, 'error'); });
}
