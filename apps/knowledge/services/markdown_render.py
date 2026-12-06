import re

import markdown as md


def render_markdown(text: str) -> str:
    """将 Markdown 转为 HTML（服务端渲染，不依赖前端 CDN）。"""
    if not text:
        return ''

    source = text.strip()
    source = re.sub(r'^```(?:markdown|md)?\s*\n([\s\S]*?)```\s*$', r'\1', source, flags=re.I)

    return md.markdown(
        source,
        extensions=['extra', 'nl2br', 'sane_lists'],
        output_format='html5',
    )
