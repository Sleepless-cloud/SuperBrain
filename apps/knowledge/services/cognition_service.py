import json
import logging
import re
from collections import defaultdict

from django.db.models import Avg, Count, Q

from apps.knowledge.models import Category, CategoryMindMap, Document, DocumentMindMap, Folder, KnowledgeLink, MemoryReview
from apps.knowledge.services.category_service import UNCATEGORIZED_NAME
from apps.knowledge.services.llm import AGENT_FAILED, call_llm_required, llm_available, require_llm
from apps.knowledge.services.memory_service import get_memory_overview
from apps.knowledge.services.organizer import get_knowledge_relations

logger = logging.getLogger(__name__)

LINK_TYPE_COLORS = {
    'prerequisite': '#6366f1',
    'application': '#0d9488',
    'contrast': '#d97706',
    'extension': '#0284c7',
    'related': '#78716c',
    'reference': '#8b5cf6',
    'similar': '#ec4899',
    'parent': '#059669',
}

ENRICH_LINK_SYSTEM = (
    '你是知识认知专家，擅长解释两个学习主题之间的具体联系，'
    '帮助学习者理解「为什么相关」以及「如何互相支撑」。'
)

ENRICH_LINK_USER = """请解释以下两篇文档之间的知识联系：

文档 A：《{source_title}》
摘要：{source_summary}

文档 B：《{target_title}》
摘要：{target_summary}

当前关联类型：{link_type}
简要原因：{reason}

请以 JSON 输出：
{{
  "link_type": "prerequisite|application|contrast|extension|related 之一",
  "bridge_concept": "连接两者的核心概念（10字以内）",
  "reason": "一句话概括（25字以内）",
  "explanation": "具体说明两者如何联系、在学习中如何互相支撑（100-180字）"
}}

只输出 JSON。"""


def _doc_course_name(doc: Document) -> str:
    if not doc.folder:
        return '未分类'
    parts = doc.folder.path.split('/')
    return parts[1] if len(parts) >= 2 else parts[0]


def _link_to_dict(link: KnowledgeLink) -> dict:
    return {
        'id': link.id,
        'source_id': link.source_id,
        'source_title': link.source.title,
        'target_id': link.target_id,
        'target_title': link.target.title,
        'strength': round(link.strength, 2),
        'strength_pct': int(round(link.strength * 100)),
        'link_type': link.link_type,
        'link_type_label': link.get_link_type_display(),
        'link_color': LINK_TYPE_COLORS.get(link.link_type, '#78716c'),
        'reason': link.reason or '内容相关',
        'bridge_concept': link.bridge_concept or '',
        'explanation': link.explanation or '',
        'has_insight': bool(link.explanation),
    }


def get_knowledge_map(min_strength: float = 0.3) -> dict:
    data = get_knowledge_relations(min_strength=min_strength, link_limit=200, doc_limit=300)
    doc_map = {d['id']: d for d in data['documents']}

    nodes = []
    for doc in data['documents']:
        doc_obj = Document.objects.filter(id=doc['id']).select_related('folder').first()
        nodes.append({
            **doc,
            'course': _doc_course_name(doc_obj) if doc_obj else '未分类',
            'folder_path': doc_obj.folder.path if doc_obj and doc_obj.folder else '',
        })

    edges = []
    seen: set[tuple[int, int]] = set()
    for item in data['links']:
        pair = (min(item['source_id'], item['target_id']), max(item['source_id'], item['target_id']))
        if pair in seen:
            continue
        seen.add(pair)
        link = KnowledgeLink.objects.filter(
            Q(source_id=pair[0], target_id=pair[1]) | Q(source_id=pair[1], target_id=pair[0]),
        ).order_by('-strength').first()
        if link:
            edges.append(_link_to_dict(link))

    return {
        'nodes': nodes,
        'edges': edges,
        'stats': data['stats'],
        'link_type_legend': [
            {'type': k, 'label': dict(KnowledgeLink.LINK_TYPES).get(k, k), 'color': v}
            for k, v in LINK_TYPE_COLORS.items()
            if k in dict(KnowledgeLink.LINK_TYPES)
        ][:6],
    }


def get_insights(min_strength: float = 0.3, limit: int = 30) -> dict:
    links = KnowledgeLink.objects.filter(
        strength__gte=min_strength,
    ).select_related('source', 'target').order_by('-strength')[: limit * 2]

    items = []
    seen: set[tuple[int, int]] = set()
    for link in links:
        pair = (min(link.source_id, link.target_id), max(link.source_id, link.target_id))
        if pair in seen:
            continue
        seen.add(pair)
        items.append(_link_to_dict(link))
        if len(items) >= limit:
            break

    enriched = sum(1 for i in items if i['has_insight'])
    return {
        'insights': items,
        'total': len(items),
        'enriched': enriched,
        'pending': len(items) - enriched,
    }


def enrich_link_insight(link_id: int, *, force: bool = False) -> dict:
    link = KnowledgeLink.objects.select_related('source', 'target').filter(id=link_id).first()
    if not link:
        raise ValueError('关联不存在')

    if not force and link.explanation and link.bridge_concept:
        return _link_to_dict(link)

    require_llm()
    source_summary = (link.source.summary or link.source.raw_content or link.source.title)[:400]
    target_summary = (link.target.summary or link.target.raw_content or link.target.title)[:400]
    raw = call_llm_required(
        ENRICH_LINK_SYSTEM,
        ENRICH_LINK_USER.format(
            source_title=link.source.title,
            source_summary=source_summary,
            target_title=link.target.title,
            target_summary=target_summary,
            link_type=link.get_link_type_display(),
            reason=link.reason or '内容相关',
        ),
        temperature=0.3,
        max_tokens=1024,
    )

    text = (raw or '').strip()
    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        text = match.group(0)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError('Agent 解析联系说明失败')

    link_type = str(payload.get('link_type', link.link_type))
    valid_types = {t[0] for t in KnowledgeLink.LINK_TYPES}
    if link_type not in valid_types:
        link_type = link.link_type

    link.link_type = link_type
    link.bridge_concept = str(payload.get('bridge_concept', ''))[:100]
    link.reason = str(payload.get('reason', link.reason))[:255]
    link.explanation = str(payload.get('explanation', ''))[:2000]
    link.save()

    return _link_to_dict(link)


def enrich_all_insights(min_strength: float = 0.4, limit: int = 20) -> dict:
    require_llm()
    links = KnowledgeLink.objects.filter(
        strength__gte=min_strength,
        explanation='',
    ).select_related('source', 'target').order_by('-strength')[:limit]

    enriched = 0
    errors = 0
    for link in links:
        try:
            enrich_link_insight(link.id)
            enriched += 1
        except Exception:
            logger.exception('enrich link %s failed', link.id)
            errors += 1

    return {'enriched': enriched, 'errors': errors, 'remaining': KnowledgeLink.objects.filter(explanation='').count()}


def get_learning_paths() -> dict:
    """按课程文件夹生成学习路径，结合关联与掌握度排序。"""
    course_folders = Folder.objects.filter(
        parent__isnull=False,
        parent__parent__isnull=True,
    ).select_related('parent').order_by('parent__name', 'name')

    paths = []
    for course_folder in course_folders:
        docs = list(
            Document.objects.filter(folder=course_folder, status='ready')
            .prefetch_related('concept_cards')
            .order_by('title')
        )
        if not docs:
            continue

        mastery_map = {}
        for doc in docs:
            reviews = MemoryReview.objects.filter(card__document=doc)
            if reviews.exists():
                mastery_map[doc.id] = round(float(reviews.aggregate(v=Avg('mastery'))['v'] or 0), 1)
            else:
                mastery_map[doc.id] = 0.0

        prereq_map: dict[int, set[int]] = defaultdict(set)
        for link in KnowledgeLink.objects.filter(
            link_type__in=('prerequisite', 'parent'),
            target__in=docs,
        ).select_related('source', 'target'):
            if link.source_id in {d.id for d in docs} and link.target_id in {d.id for d in docs}:
                prereq_map[link.target_id].add(link.source_id)

        ordered = _topo_sort_docs(docs, prereq_map)
        steps = []
        for idx, doc in enumerate(ordered, 1):
            m = mastery_map.get(doc.id, 0)
            status = 'mastered' if m >= 80 else ('learning' if m > 0 else 'pending')
            steps.append({
                'order': idx,
                'document_id': doc.id,
                'title': doc.title,
                'mastery': m,
                'status': status,
                'card_count': doc.concept_cards.count(),
                'summary': (doc.summary or doc.title)[:120],
            })

        completed = sum(1 for s in steps if s['status'] == 'mastered')
        paths.append({
            'course': course_folder.name,
            'domain': course_folder.parent.name if course_folder.parent else '',
            'path': course_folder.path,
            'document_count': len(steps),
            'completed_count': completed,
            'progress_pct': int(round(completed / len(steps) * 100)) if steps else 0,
            'avg_mastery': round(sum(s['mastery'] for s in steps) / len(steps), 1) if steps else 0,
            'steps': steps,
        })

    return {'paths': paths, 'total_courses': len(paths)}


def _topo_sort_docs(docs: list[Document], prereq_map: dict[int, set[int]]) -> list[Document]:
    doc_by_id = {d.id: d for d in docs}
    indegree = {d.id: 0 for d in docs}
    for doc_id, prereqs in prereq_map.items():
        for p in prereqs:
            if p in indegree and p != doc_id:
                indegree[doc_id] += 1

    queue = sorted([doc_by_id[i] for i, deg in indegree.items() if deg == 0], key=lambda d: d.title)
    result = []
    visited = set()

    while queue:
        doc = queue.pop(0)
        if doc.id in visited:
            continue
        visited.add(doc.id)
        result.append(doc)
        for other_id, prereqs in prereq_map.items():
            if doc.id in prereqs and other_id in doc_by_id and other_id not in visited:
                indegree[other_id] -= 1
                if indegree[other_id] <= 0:
                    queue.append(doc_by_id[other_id])
                    queue.sort(key=lambda d: d.title)

    for doc in docs:
        if doc.id not in visited:
            result.append(doc)
    return result


def get_cognition_overview() -> dict:
    from apps.knowledge.services.wrong_question_service import get_wrongbook_overview

    memory = get_memory_overview()
    relations = get_knowledge_relations(min_strength=0.3, link_limit=50)
    wrongbook = get_wrongbook_overview()
    insights = get_insights(min_strength=0.3, limit=10)

    return {
        'memory': memory,
        'relations': relations['stats'],
        'wrongbook': wrongbook,
        'insights': {
            'total': insights['total'],
            'enriched': insights['enriched'],
            'samples': insights['insights'][:5],
        },
        'llm_available': llm_available(),
    }


MINDMAP_SYSTEM = (
    '你是知识结构专家，擅长为学科分类构建层次清晰、便于记忆的思维导图。'
    '你会按课程与主题归纳文档，形成由中心向外展开的树形结构。'
)

MINDMAP_USER = """请为「{category_name}」分类构建思维导图。

该分类下共有 {doc_count} 篇文档，按课程/文件夹分组如下：
{doc_catalog}

要求：
1. 中心主题 root 必须是「{category_name}」
2. 一级分支：主要课程或知识模块（若只有一门课程，可再按章节/主题拆分）
3. 二至四级分支：归纳文档主题；每个叶子节点尽量对应一篇文档并填写 document_id
4. 所有 document_id 必须来自上方列表，且每篇文档最多出现一次
5. 标签简洁（2-12 字），结构平衡、层次清晰

只输出 JSON：
{{
  "root": "{category_name}",
  "children": [
    {{
      "label": "一级主题",
      "children": [
        {{"label": "子主题", "document_id": 123, "children": []}}
      ]
    }}
  ]
}}"""


def _doc_course_label(doc: Document) -> str:
    if not doc.folder:
        return '其他'
    parts = doc.folder.path.split('/')
    return parts[-1] if parts else doc.folder.name


def _build_doc_catalog(docs: list[Document]) -> str:
    groups: dict[str, list[Document]] = defaultdict(list)
    for doc in docs:
        groups[_doc_course_label(doc)].append(doc)
    lines = []
    for course in sorted(groups.keys()):
        lines.append(f'【{course}】')
        for doc in sorted(groups[course], key=lambda d: d.title):
            summary = (doc.summary or doc.title)[:80].replace('\n', ' ')
            lines.append(f'- id={doc.id} 《{doc.title}》：{summary}')
    return '\n'.join(lines)


def _normalize_mindmap_node(node: dict, valid_doc_ids: set[int]) -> dict | None:
    if not isinstance(node, dict):
        return None
    label = str(node.get('label', '')).strip()
    if not label:
        return None
    doc_id = node.get('document_id')
    if doc_id is not None:
        try:
            doc_id = int(doc_id)
        except (TypeError, ValueError):
            doc_id = None
        if doc_id is not None and doc_id not in valid_doc_ids:
            doc_id = None
    children = []
    for child in node.get('children') or []:
        normalized = _normalize_mindmap_node(child, valid_doc_ids)
        if normalized:
            children.append(normalized)
    return {'label': label[:80], 'document_id': doc_id, 'children': children}


def _collect_tree_doc_ids(node: dict) -> set[int]:
    ids: set[int] = set()
    doc_id = node.get('document_id')
    if doc_id:
        ids.add(int(doc_id))
    for child in node.get('children') or []:
        ids.update(_collect_tree_doc_ids(child))
    return ids


def _append_missing_docs(tree: dict, docs: list[Document]) -> dict:
    used = _collect_tree_doc_ids(tree)
    missing = [d for d in docs if d.id not in used]
    if not missing:
        return tree
    groups: dict[str, list[Document]] = defaultdict(list)
    for doc in missing:
        groups[_doc_course_label(doc)].append(doc)
    extra_children = []
    for course in sorted(groups.keys()):
        extra_children.append({
            'label': course,
            'document_id': None,
            'children': [
                {'label': doc.title, 'document_id': doc.id, 'children': []}
                for doc in sorted(groups[course], key=lambda d: d.title)
            ],
        })
    tree['children'] = (tree.get('children') or []) + extra_children
    return tree


def _build_rule_mindmap(category: Category, docs: list[Document]) -> dict:
    groups: dict[str, list[Document]] = defaultdict(list)
    for doc in docs:
        groups[_doc_course_label(doc)].append(doc)
    children = []
    for course in sorted(groups.keys()):
        children.append({
            'label': course,
            'document_id': None,
            'children': [
                {'label': doc.title, 'document_id': doc.id, 'children': []}
                for doc in sorted(groups[course], key=lambda d: d.title)
            ],
        })
    return {
        'root': category.name,
        'category_id': category.id,
        'children': children,
    }


def _generate_mindmap_with_agent(category: Category, docs: list[Document]) -> dict:
    require_llm()
    raw = call_llm_required(
        MINDMAP_SYSTEM,
        MINDMAP_USER.format(
            category_name=category.name,
            doc_count=len(docs),
            doc_catalog=_build_doc_catalog(docs),
        ),
        temperature=0.35,
        max_tokens=4096,
    )
    text = (raw or '').strip()
    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        text = match.group(0)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError('Agent 解析思维导图失败') from exc

    valid_ids = {d.id for d in docs}
    children = []
    for child in payload.get('children') or []:
        normalized = _normalize_mindmap_node(child, valid_ids)
        if normalized:
            children.append(normalized)
    root_label = str(payload.get('root') or category.name).strip() or category.name
    tree = {
        'root': root_label[:80],
        'category_id': category.id,
        'children': children,
    }
    if not tree['children']:
        raise ValueError(AGENT_FAILED)
    tree = _append_missing_docs(tree, docs)
    return tree


def get_category_mindmap(category_id: int) -> dict:
    category = Category.objects.filter(id=category_id).first()
    if not category:
        raise ValueError('分类不存在')
    if category.name == UNCATEGORIZED_NAME:
        raise ValueError('请选择有效分类')

    docs = list(
        Document.objects.filter(category=category, status='ready')
        .select_related('folder')
        .order_by('title')
    )
    cached = CategoryMindMap.objects.filter(category=category).first()
    if cached and cached.tree:
        return {
            'category_id': category.id,
            'category_name': category.name,
            'category_color': category.color,
            'document_count': len(docs),
            'tree': cached.tree,
            'used_llm': cached.used_llm,
            'cached': True,
            'updated_at': cached.updated_at.strftime('%Y-%m-%d %H:%M'),
        }

    if not docs:
        return {
            'category_id': category.id,
            'category_name': category.name,
            'category_color': category.color,
            'document_count': 0,
            'tree': None,
            'used_llm': False,
            'cached': False,
            'updated_at': None,
        }

    raise ValueError('该分类尚未生成思维导图')


def generate_category_mindmap(category_id: int, *, use_llm: bool = True) -> dict:
    category = Category.objects.filter(id=category_id).first()
    if not category:
        raise ValueError('分类不存在')
    if category.name == UNCATEGORIZED_NAME:
        raise ValueError('无法为「未分类」生成思维导图')

    docs = list(
        Document.objects.filter(category=category, status='ready')
        .select_related('folder')
        .order_by('title')
    )
    if not docs:
        raise ValueError('该分类下没有可用文档')

    if not use_llm:
        raise ValueError(AGENT_FAILED)
    require_llm()
    tree = _generate_mindmap_with_agent(category, docs)
    used_llm = True

    obj, _ = CategoryMindMap.objects.update_or_create(
        category=category,
        defaults={'tree': tree, 'used_llm': used_llm},
    )
    return {
        'category_id': category.id,
        'category_name': category.name,
        'category_color': category.color,
        'document_count': len(docs),
        'tree': tree,
        'used_llm': used_llm,
        'cached': False,
        'updated_at': obj.updated_at.strftime('%Y-%m-%d %H:%M'),
    }


def list_mindmap_categories() -> list[dict]:
    cats = Category.objects.exclude(name=UNCATEGORIZED_NAME).annotate(
        doc_count=Count('documents', filter=Q(documents__status='ready')),
    ).order_by('name')
    cached_ids = set(CategoryMindMap.objects.values_list('category_id', flat=True))
    return [
        {
            'id': c.id,
            'name': c.name,
            'color': c.color,
            'doc_count': c.doc_count,
            'has_mindmap': c.id in cached_ids,
        }
        for c in cats
    ]


DOC_MINDMAP_SYSTEM = (
    '你是知识结构专家，擅长从单篇学习材料中提炼层次清晰的思维导图，'
    '帮助学习者把握文档的核心概念与逻辑结构。'
)

DOC_MINDMAP_USER = """请为以下文档构建思维导图。

文档标题：《{title}》
文档内容：
{content}

要求：
1. 中心主题 root 必须是「{title}」（与文档标题一致）
2. 一级分支：3-8 个核心模块/章节主题
3. 二至三级分支：细化概念、要点或方法，层级 2-4 层
4. 标签简洁（2-12 字），结构平衡、逻辑清晰
5. 不要引用其他文档，只基于本文内容

只输出 JSON：
{{
  "root": "{title}",
  "children": [
    {{
      "label": "一级主题",
      "children": [
        {{"label": "子要点", "children": []}}
      ]
    }}
  ]
}}"""


def _document_content_excerpt(doc: Document, limit: int = 3500) -> str:
    text = doc.markdown_content or doc.raw_content or doc.summary or doc.title
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


def _headings_to_mindmap_children(content: str) -> list[dict]:
    children: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for match in re.finditer(r'^(#{1,3})\s+(.+)$', content or '', re.MULTILINE):
        level = len(match.group(1))
        label = match.group(2).strip()[:80]
        if not label:
            continue
        node = {'label': label, 'document_id': None, 'children': []}
        while stack and stack[-1][0] >= level:
            stack.pop()
        if not stack:
            children.append(node)
        else:
            stack[-1][1]['children'].append(node)
        stack.append((level, node))
    return children


def _build_rule_document_mindmap(doc: Document) -> dict:
    content = doc.markdown_content or doc.raw_content or ''
    children = _headings_to_mindmap_children(content)
    if not children:
        text = doc.summary or doc.raw_content or doc.title
        parts = [p.strip() for p in re.split(r'[。；\n]', text) if len(p.strip()) > 6]
        for part in parts[:8]:
            children.append({'label': part[:40], 'document_id': None, 'children': []})
    if not children:
        children = [{'label': '核心内容', 'document_id': None, 'children': []}]
    return {
        'root': doc.title,
        'document_id': doc.id,
        'children': children,
    }


def _normalize_concept_node(node: dict) -> dict | None:
    if not isinstance(node, dict):
        return None
    label = str(node.get('label', '')).strip()
    if not label:
        return None
    children = []
    for child in node.get('children') or []:
        normalized = _normalize_concept_node(child)
        if normalized:
            children.append(normalized)
    return {'label': label[:80], 'document_id': None, 'children': children}


def _generate_document_mindmap_with_agent(doc: Document) -> dict:
    require_llm()
    raw = call_llm_required(
        DOC_MINDMAP_SYSTEM,
        DOC_MINDMAP_USER.format(
            title=doc.title,
            content=_document_content_excerpt(doc),
        ),
        temperature=0.35,
        max_tokens=4096,
    )
    text = (raw or '').strip()
    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        text = match.group(0)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError('Agent 解析思维导图失败') from exc

    children = []
    for child in payload.get('children') or []:
        normalized = _normalize_concept_node(child)
        if normalized:
            children.append(normalized)
    root_label = str(payload.get('root') or doc.title).strip() or doc.title
    if not children:
        raise ValueError(AGENT_FAILED)
    return {
        'root': root_label[:80],
        'document_id': doc.id,
        'children': children,
    }


def resolve_document_from_mention(text: str) -> Document:
    text = (text or '').strip()
    match = re.search(r'@([\u4e00-\u9fff\w\s\-().（）]+?)(?=\s|$|@)', text)
    name = match.group(1).strip() if match else text
    if not name:
        raise ValueError('请使用 @文档名称 指定文档')
    doc = Document.objects.filter(status='ready', title=name).first()
    if not doc:
        matches = list(Document.objects.filter(status='ready', title__icontains=name).order_by('title')[:2])
        if len(matches) == 1:
            doc = matches[0]
        elif len(matches) > 1:
            raise ValueError(f'文档「{name}」不唯一，请输入更完整的名称')
    if not doc:
        raise ValueError(f'未找到文档「{name}」')
    return doc


def search_mindmap_documents(query: str = '', limit: int = 12) -> list[dict]:
    qs = Document.objects.filter(status='ready').select_related('category').order_by('title')
    q = (query or '').strip()
    if q:
        qs = qs.filter(title__icontains=q)
    return [
        {
            'id': d.id,
            'title': d.title,
            'category': d.category.name if d.category else '未分类',
        }
        for d in qs[: max(1, min(limit, 20))]
    ]


def get_document_mindmap(document_id: int) -> dict:
    doc = Document.objects.filter(id=document_id, status='ready').select_related('category').first()
    if not doc:
        raise ValueError('文档不存在或未就绪')
    cached = DocumentMindMap.objects.filter(document=doc).first()
    if not cached or not cached.tree:
        raise ValueError('该文档尚未生成思维导图')
    color = doc.category.color if doc.category else '#0d9488'
    return {
        'document_id': doc.id,
        'document_title': doc.title,
        'center_color': color,
        'tree': cached.tree,
        'used_llm': cached.used_llm,
        'cached': True,
        'updated_at': cached.updated_at.strftime('%Y-%m-%d %H:%M'),
    }


def generate_document_mindmap(document_id: int, *, use_llm: bool = True) -> dict:
    doc = Document.objects.filter(id=document_id, status='ready').select_related('category').first()
    if not doc:
        raise ValueError('文档不存在或未就绪')

    if not use_llm:
        raise ValueError(AGENT_FAILED)
    require_llm()
    tree = _generate_document_mindmap_with_agent(doc)
    used_llm = True

    obj, _ = DocumentMindMap.objects.update_or_create(
        document=doc,
        defaults={'tree': tree, 'used_llm': used_llm},
    )
    color = doc.category.color if doc.category else '#0d9488'
    return {
        'document_id': doc.id,
        'document_title': doc.title,
        'center_color': color,
        'tree': tree,
        'used_llm': used_llm,
        'cached': False,
        'updated_at': obj.updated_at.strftime('%Y-%m-%d %H:%M'),
    }
