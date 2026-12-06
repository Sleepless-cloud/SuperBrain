import re


def parse_questions(content: str, question_type: str = 'choice') -> list[dict]:
    """从 Markdown 题目文本解析为结构化数据，供前端交互渲染。"""
    if not content or not content.strip():
        return []

    parts = re.split(r'(?=##\s*第\s*\d+\s*题)', content.strip())
    blocks = [p.strip() for p in parts if p.strip()]
    if not blocks:
        blocks = [content.strip()]
    elif blocks and not re.match(r'##\s*第\s*\d+\s*题', blocks[0]):
        blocks = [content.strip()]

    questions = []
    for i, block in enumerate(blocks, 1):
        q = _parse_block(block, question_type, i)
        if q:
            questions.append(q)
    return questions


def _parse_block(text: str, question_type: str, index: int) -> dict | None:
    text = re.sub(r'^#+\s*.+\n', '', text.strip(), count=1)
    text = re.sub(r'^##\s*第\s*\d+\s*题\s*', '', text.strip())

    stem = _extract_field(text, '题干')
    answer = _extract_field(text, '参考答案')
    explanation = _extract_field(text, '解析')

    if not stem:
        return None

    q: dict = {
        'index': index,
        'type': question_type,
        'stem': stem,
        'answer': answer or '',
        'explanation': explanation or '',
    }

    if question_type == 'choice':
        options = _parse_choice_options(text)
        q['options'] = options
        if answer:
            ans = answer.strip()
            q['answer'] = ans[0].upper() if ans and ans[0].upper() in 'ABCD' else ans
    elif question_type == 'judge':
        q['options'] = [
            {'key': '正确', 'text': '正确'},
            {'key': '错误', 'text': '错误'},
        ]
        ans = (answer or '').strip()
        if ans in ('对', 'true', 'True', 'T', '√', '是', '正确'):
            q['answer'] = '正确'
        elif ans in ('错', 'false', 'False', 'F', '×', '否', '错误'):
            q['answer'] = '错误'
        else:
            q['answer'] = ans
    else:
        q['options'] = []

    return q


def _extract_field(text: str, field: str) -> str:
    stop = r'(?=\n\*\*|\n[A-D][\.．、]\s|\n##|\Z)'
    patterns = [
        rf'\*\*{field}\*\*[：:]\s*(.+?){stop}',
        rf'\*\*{field}[：:]\*\*\s*(.+?){stop}',
        rf'\*\*{field}[：:]\s*(.+?){stop}',
    ]
    for pat in patterns:
        m = re.search(pat, text, re.S)
        if m:
            return m.group(1).strip()
    return ''


def _parse_choice_options(text: str) -> list[dict]:
    """解析选择题选项，同一字母只保留首次出现。"""
    seen: set[str] = set()
    options: list[dict] = []
    for m in re.finditer(r'^([A-D])[\.．、]\s*(.+)$', text, re.M):
        key = m.group(1).upper()
        if key in seen:
            continue
        seen.add(key)
        options.append({'key': key, 'text': m.group(2).strip()})
        if len(options) >= 4:
            break
    return options
