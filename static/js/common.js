function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

function getCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.getAttribute('content')) {
        return meta.getAttribute('content');
    }
    return getCookie('csrftoken');
}

function showNotification(message, type) {
    type = type || 'info';
    const typeMap = { success: 'success', error: 'danger', info: 'info', warning: 'warning' };
    const container = document.getElementById('notification-container');
    if (!container) {
        alert(message);
        return;
    }

    const el = document.createElement('div');
    el.className = 'alert alert-' + (typeMap[type] || 'info') + ' alert-dismissible fade show';
    el.textContent = String(message || '');
    const close = document.createElement('button');
    close.type = 'button'; close.className = 'close'; close.dataset.dismiss = 'alert';
    close.setAttribute('aria-label', '关闭通知'); close.innerHTML = '<span aria-hidden="true">&times;</span>';
    el.appendChild(close);
    container.appendChild(el);
    setTimeout(function() {
        el.classList.remove('show');
        setTimeout(function() { el.remove(); }, 300);
    }, 5000);
}

function apiFetch(url, options) {
    options = options || {};
    options.headers = options.headers || {};
    if (!(options.body instanceof FormData)) {
        options.headers['Content-Type'] = options.headers['Content-Type'] || 'application/json';
    }
    if (options.method && options.method !== 'GET') {
        var token = getCsrfToken();
        if (token) {
            options.headers['X-CSRFToken'] = token;
        }
    }
    return fetch(url, options).then(function(resp) {
        return resp.text().then(function(text) {
            var data = null;
            if (text) {
                try {
                    data = JSON.parse(text);
                } catch (e) {
                    if (resp.status === 403) {
                        throw new Error('CSRF 验证失败，请刷新页面后重试');
                    }
                    throw new Error('服务器响应异常 (HTTP ' + resp.status + ')');
                }
            }
            if (!resp.ok) {
                throw new Error((data && data.message) || ('请求失败 (HTTP ' + resp.status + ')'));
            }
            return data;
        });
    });
}

function apiFetchTimeout(url, options, timeoutMs) {
    var ms = timeoutMs || 120000;
    var controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var timer = null;
    var externalSignal = options && options.signal;
    options = options || {};
    if (controller) {
        if (externalSignal) {
            if (externalSignal.aborted) {
                controller.abort();
            } else {
                externalSignal.addEventListener('abort', function() { controller.abort(); });
            }
        }
        options.signal = controller.signal;
        timer = setTimeout(function() { controller.abort(); }, ms);
    }
    return apiFetch(url, options).finally(function() {
        if (timer) clearTimeout(timer);
    }).catch(function(err) {
        if (controller && controller.signal.aborted) {
            if (externalSignal && externalSignal.aborted) {
                throw new Error('已取消生成');
            }
            throw new Error('请求超时，请刷新页面后重试');
        }
        throw err;
    });
}

function statusBadge(status) {
    const labels = { ready: '已就绪', pending: '待解析', processing: '解析中', failed: '失败' };
    return '<span class="status-badge status-' + status + '">' + (labels[status] || status) + '</span>';
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

/** 安全渲染搜索高亮片段（仅保留 em 标签） */
function renderHighlight(text) {
    if (!text) return '';
    var tags = [];
    var placeholder = text.replace(/<\/?em>/gi, function(tag) {
        tags.push(tag.toLowerCase());
        return '\x00HL' + (tags.length - 1) + '\x00';
    });
    var escaped = escapeHtml(placeholder);
    return escaped.replace(/\x00HL(\d+)\x00/g, function(_, idx) {
        var tag = tags[parseInt(idx, 10)];
        return tag === '<em>' ? '<mark class="search-hit">' : '</mark>';
    });
}
