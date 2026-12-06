/** 共享 Markdown 渲染：先保护公式，再 marked 解析，最后 KaTeX 渲染 */
(function(global) {
    'use strict';

    var mathStore = [];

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
        if (!global.katex) {
            return item.display ? '$$' + item.math + '$$' : '$' + item.math + '$';
        }
        try {
            return global.katex.renderToString(item.math, {
                displayMode: item.display,
                throwOnError: false,
                strict: 'ignore',
                trust: false,
            });
        } catch (e) {
            return item.display ? '$$' + item.math + '$$' : '$' + item.math + '$';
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

    function basicMarkdown(text) {
        var lines = (text || '').split('\n');
        var html = [];
        var inList = false;

        function closeList() {
            if (inList) {
                html.push('</ul>');
                inList = false;
            }
        }

        lines.forEach(function(line) {
            var trimmed = line.trim();
            if (!trimmed) {
                closeList();
                return;
            }
            if (/^### (.+)/.test(trimmed)) {
                closeList();
                html.push('<h3>' + trimmed.replace(/^### /, '') + '</h3>');
            } else if (/^## (.+)/.test(trimmed)) {
                closeList();
                html.push('<h2>' + trimmed.replace(/^## /, '') + '</h2>');
            } else if (/^# (.+)/.test(trimmed)) {
                closeList();
                html.push('<h1>' + trimmed.replace(/^# /, '') + '</h1>');
            } else if (/^[-*] (.+)/.test(trimmed)) {
                if (!inList) {
                    html.push('<ul>');
                    inList = true;
                }
                html.push('<li>' + inlineFormat(trimmed.replace(/^[-*] /, '')) + '</li>');
            } else {
                closeList();
                html.push('<p>' + inlineFormat(trimmed) + '</p>');
            }
        });
        closeList();
        return html.join('');
    }

    function inlineFormat(text) {
        if (global.escapeHtml) {
            text = global.escapeHtml(text);
        } else {
            text = text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        }
        return text
            .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
            .replace(/`([^`]+)`/g, '<code>$1</code>');
    }

    function renderMarkdown(text) {
        var source = (text || '').trim();
        if (!source) return '';

        source = source.replace(/^```(?:markdown|md)?\s*\n([\s\S]*?)```\s*$/i, '$1');

        if (global.marked && typeof global.marked.parse === 'function') {
            try {
                global.marked.setOptions({ breaks: true, gfm: true });
                var html = global.marked.parse(protectMath(source));
                return restoreMath(html);
            } catch (e) {
                console.error('marked.parse failed:', e);
            }
        }

        return basicMarkdown(source);
    }

    global.renderRichMarkdown = renderMarkdown;
})(window);
