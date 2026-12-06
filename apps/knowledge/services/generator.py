import re

from django.db import transaction

from apps.knowledge.services.agent_runtime import current_runtime
from apps.knowledge.services.llm import call_llm_required
from apps.knowledge.models import Document, GeneratedContent
from apps.knowledge.services.rag import RAGOptions, run_rag


def normalize_topic(text: str) -> str:
    """去掉 @ 提及前缀，便于检索与 LLM 理解。"""
    cleaned = re.sub(r'@([\u4e00-\u9fff\w\s\-().（）]+)', r'\1', (text or '').strip())
    return re.sub(r'\s+', ' ', cleaned).strip()

EXTRACT_KNOWLEDGE_SYSTEM_PROMPT = (
    '你是专业的知识整理助手，擅长从杂乱的原始笔记、Markdown 文档中提取、归纳并重组有价值的知识点。'
    '你的输出应结构清晰、逻辑连贯，便于阅读与复习。'
    '严格基于原文，不要编造原文没有的信息。'
)

EXTRACT_KNOWLEDGE_USER_PROMPT = """请阅读以下文档「{title}」，对其内容进行知识抽取与整理。

原始文档可能结构混乱、段落零散、信息重复。请你：
1. **去冗余**：合并重复表述，删除无关口水话和空泛内容
2. **提炼要点**：提取核心概念、定义、原理、方法、结论
3. **分层组织**：用 Markdown 标题（# / ## / ###）建立清晰层次
4. **保留精华**：保留关键术语、公式、代码、例子；不要编造原文没有的信息
5. **补充衔接**：在必要时用简短过渡句连接各知识点

输出格式要求：
- 第一行用 `# {title}` 作为文档标题
- 每个主要知识模块用 `##` 二级标题
- 知识点用无序列表 `-` 或有序列表呈现
- 重要定义/结论可用 **加粗** 标注
- 如有公式保留 LaTeX（$...$ 或 $$...$$）
- 文末添加 `## 关键术语`，汇总 3–8 个核心术语及简要解释

只输出整理后的 Markdown 正文，不要输出任何解释性前言或后缀。

---
原始文档内容：

{content}"""

EXPAND_DOCUMENT_SYSTEM_PROMPT = (
    '你是专业的知识笔记写作助手，擅长围绕给定主题撰写结构完整、内容准确、可读性强的学习笔记。'
    '你的写作风格应像教材或高质量科普文章：以连贯的段落叙述为主，逻辑清晰、过渡自然。'
    '避免把正文写成条目堆砌或大纲式列表。'
)

EXPAND_DOCUMENT_USER_PROMPT = """请根据以下信息，撰写一份完整、系统的学习笔记。

文档标题：{title}
文档中的主题/要点提示：
{hint}

内容与结构要求：
1. 围绕上述主题展开，内容详实准确，像一篇可独立阅读的学习文章
2. 建议包含这些模块（按需取舍）：概述、核心概念、原理或方法、典型应用/示例、注意事项或总结
3. 使用 `#` / `##` / `###` 建立标题层次，但**正文以段落为主**

写作格式（非常重要）：
- **每个二级标题下写 2～4 段连贯文字**，用完整句子解释概念、原理和应用，段落之间要有衔接
- **尽量不要使用无序列表 `-`**；不要把每个小点都拆成一条 bullet
- 仅在以下情况可少量使用列表：关键术语汇总（文末）、步骤性流程（3 步以上）、或并列项确实更适合列表呈现
- 重要概念可在段落中用 **加粗** 标注，不要靠列表来堆砌术语
- 如有必要可包含公式（LaTeX）或简短代码块
- 第一行使用 `# {title}` 作为标题
- 文末可添加 `## 关键术语`，用 1～2 段话概括核心术语，或对每个术语写一句完整解释（不要用长列表）

只输出 Markdown 正文，不要输出任何解释性前言或后缀。"""


def _save_generated(*, source_ids, **fields) -> GeneratedContent:
    runtime = current_runtime()
    if runtime:
        runtime.check()
        fields['rag_metadata'] = {
            **fields.get('rag_metadata', {}), 'orchestrator_run_id': runtime.run_id,
            'orchestrator_step_id': runtime.step_id,
        }
    # 事务只覆盖写入，避免在等待模型时持有 SQLite 读写锁。
    with transaction.atomic():
        gen = GeneratedContent.objects.create(**fields)
        gen.source_documents.set(source_ids)
    return gen


def _generate_grounded(document_ids: list[int], query: str, *, title: str,
                       gen_type: str, system_prompt: str, instruction: str,
                       comprehensive: bool = False, saved_prompt: str | None = None,
                       use_retrieval: bool = True) -> GeneratedContent:
    runtime = current_runtime()
    mode = runtime.mode if runtime else 'auto'
    result = run_rag(normalize_topic(query), document_ids, system_prompt, instruction,
                     comprehensive=comprehensive, options=RAGOptions(
                         allow_model_fallback=True,
                         use_retrieval=use_retrieval and mode != 'chat',
                     ))
    return _save_generated(
        source_ids={c['document_id'] for c in result['citations']},
        title=title, gen_type=gen_type, prompt=query if saved_prompt is None else saved_prompt,
        content=result['content'], citations=result['citations'],
        rag_metadata=result['metadata'], used_llm=result['used_llm'],
    )


def generate_summary(document_ids: list[int], custom_prompt: str = '') -> GeneratedContent:
    return _generate_grounded(
        document_ids, custom_prompt, title='知识摘要', gen_type='summary',
        system_prompt='你是个人知识库助手，擅长提炼和组织知识。',
        instruction=custom_prompt or '请基于参考资料生成结构化摘要，突出核心观点和知识关联。',
        comprehensive=True,
    )


def generate_outline(document_ids: list[int], topic: str = '') -> GeneratedContent:
    return _generate_grounded(
        document_ids, topic, title=f'知识大纲 - {topic or "综合"}', gen_type='outline',
        system_prompt='你是知识架构师，擅长构建知识体系大纲。',
        instruction='生成层级清晰的 Markdown 大纲。', comprehensive=True,
    )


def generate_qa(document_ids: list[int], question: str) -> GeneratedContent:
    return _generate_grounded(
        document_ids, question, title=f'问答 - {question[:30]}', gen_type='qa',
        system_prompt='你是知识库问答助手。', instruction='基于参考资料回答用户的问题。',
    )


def generate_chat(document_ids: list[int], prompt: str) -> GeneratedContent:
    return _generate_grounded(
        document_ids, prompt, title='直接对话', gen_type='qa',
        system_prompt='你是个人知识助手。', instruction='直接回答当前问题，按需解释或提供帮助。',
        use_retrieval=False,
    )


def generate_article(document_ids: list[int], topic: str, style: str = 'blog') -> GeneratedContent:
    style_name = {'blog': '博客文章', 'report': '研究报告', 'note': '学习笔记'}.get(style, '文章')
    return _generate_grounded(
        document_ids, topic, title=f'{style_name} - {topic[:40]}', gen_type='article',
        system_prompt=f'你是专业写作者，擅长撰写{style_name}。',
        instruction=f'基于参考资料撰写一篇{style_name}，结构清晰、观点明确。',
        saved_prompt=f'{topic} ({style})',
    )


QUESTION_TYPE_LABELS = {
    'choice': '选择题',
    'judge': '判断题',
    'short': '简答题',
    'calc': '计算题',
}


def generate_questions(
    document_ids: list[int],
    topic: str,
    question_type: str = 'choice',
    count: int = 1,
) -> GeneratedContent:
    if count < 1 or count > 20:
        raise ValueError('题目数量需在 1 到 20 之间')
    if question_type not in QUESTION_TYPE_LABELS:
        raise ValueError('不支持的题型')

    type_label = QUESTION_TYPE_LABELS[question_type]
    prompt = f'针对「{topic}」出 {count} 道{type_label}'
    return _generate_grounded(
        document_ids, topic, title=f'{type_label} · {topic[:24]}', gen_type='question',
        system_prompt='你是专业的出题助手，题目应紧扣参考资料、表述清晰、难度适中。',
        instruction=f'{prompt}。{_question_format_hint(question_type, count)}',
        saved_prompt=prompt,
    )


def _question_format_hint(question_type: str, count: int) -> str:
    base = f'请严格按以下 Markdown 模板输出 {count} 道题，每题以「## 第 N 题」开头：'
    if question_type == 'choice':
        return (
            f'{base}\n'
            '## 第 1 题\n'
            '**题干：** ...\n'
            'A. ...\nB. ...\nC. ...\nD. ...\n'
            '**参考答案：** A\n'
            '**解析：** ...'
        )
    if question_type == 'judge':
        return (
            f'{base}\n'
            '## 第 1 题\n'
            '**题干：** ...\n'
            '**参考答案：** 正确\n'
            '**解析：** ...'
        )
    return (
        f'{base}\n'
        '## 第 1 题\n'
        '**题干：** ...\n'
        '**参考答案：** ...\n'
        '**解析：** ...'
    )


def generate_explanation(document_ids: list[int], topic: str) -> GeneratedContent:
    return _generate_grounded(
        document_ids, topic, title=f'概念解释 · {topic[:30]}', gen_type='explain',
        system_prompt='你是知识讲解助手，擅长用简洁准确的语言解释概念。',
        instruction='用一小段话解释这个概念。', saved_prompt=f'解释概念：{topic}',
    )


def generate_exam_paper(document_ids: list[int], topic: str) -> GeneratedContent:
    return _generate_grounded(
        document_ids, topic, title=f'测试卷 · {topic[:30]}', gen_type='exam',
        system_prompt='你是专业的命题老师，擅长设计结构完整的测试卷。',
        instruction='基于参考资料出一套完整测试卷，包含选择题、判断题、简答题和计算题，'
                    '并给出参考答案及带引用的解析。',
        saved_prompt=f'出卷：{topic}', comprehensive=True,
    )


def extract_knowledge(document_id: int) -> tuple[str, bool, Document]:
    """从单篇文档抽取并整理结构化知识，返回 (content, used_llm, document)。"""
    doc = Document.objects.filter(id=document_id, status='ready').first()
    if not doc:
        raise ValueError('文档不存在或尚未就绪')

    raw = doc.markdown_content or doc.raw_content or ''
    if not raw.strip():
        raise ValueError('文档内容为空，无法抽取知识')

    user_prompt = EXTRACT_KNOWLEDGE_USER_PROMPT.format(title=doc.title, content=raw[:12000])
    extracted = call_llm_required(EXTRACT_KNOWLEDGE_SYSTEM_PROMPT, user_prompt)

    _save_generated(
        source_ids=[doc.id],
        title=f'知识抽取 · {doc.title[:40]}',
        gen_type='summary',
        prompt=f'知识抽取: {doc.title}',
        content=extracted,
        used_llm=True,
    )

    return extracted, True, doc


def expand_document(document_id: int, content_override: str | None = None) -> tuple[str, bool, Document]:
    """根据文档标题/内容提示，由 Agent 撰写完整笔记，返回 (content, used_llm, document)。"""
    doc = Document.objects.filter(id=document_id, status='ready').first()
    if not doc:
        raise ValueError('文档不存在或尚未就绪')

    raw = (content_override or doc.markdown_content or doc.raw_content or '').strip()
    title = (doc.title or '').strip()
    hint = raw or title
    if not hint:
        raise ValueError('文档标题和内容均为空，请先输入主题或关键词')

    display_title = title or hint.split('\n')[0].strip()[:80]
    user_prompt = EXPAND_DOCUMENT_USER_PROMPT.format(
        title=display_title,
        hint=hint[:2000],
    )
    expanded = call_llm_required(EXPAND_DOCUMENT_SYSTEM_PROMPT, user_prompt, max_tokens=4096)

    _save_generated(
        source_ids=[doc.id],
        title=f'完善文档 · {display_title[:40]}',
        gen_type='article',
        prompt=f'完善文档: {display_title}',
        content=expanded,
        used_llm=True,
    )

    return expanded, True, doc
