import json
import logging

from django.db.models import Count
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import AgentRun, Category, Document, DocumentChunk, Folder, GeneratedContent, KnowledgeLink, Tag
from .services.document_service import process_document
from .services.fs_service import (
    build_fs_tree,
    create_folder,
    delete_folder,
    folder_to_dict,
    list_folder_contents,
    move_document,
    move_folder,
    rename_document,
    rename_folder,
    batch_move_items,
)
from .services.import_service import import_ai_intro_core
from .services.markdown_render import render_markdown
from .services.orchestrator import OrchestrationError, list_agents, run_agent, serialize_run
from .services.category_service import (
    UNCATEGORIZED_NAME,
    assign_uncategorized_if_needed,
    category_dict,
    category_display,
    get_uncategorized_category,
    is_system_category,
)
from apps.knowledge.services.organizer import (
    auto_tag_document,
    build_knowledge_links,
    discover_links_with_agent,
    get_knowledge_relations,
    organize_document_links,
    smart_classify_uncategorized,
)
from apps.knowledge.services.cognition_service import (
    enrich_all_insights,
    enrich_link_insight,
    get_cognition_overview,
    get_insights,
    get_knowledge_map,
    get_category_mindmap,
    generate_category_mindmap,
    list_mindmap_categories,
    get_document_mindmap,
    generate_document_mindmap,
    resolve_document_from_mention,
    search_mindmap_documents,
)
from apps.knowledge.services.memory_service import (
    generate_cards_for_all,
    generate_cards_for_document,
    get_due_cards,
    get_memory_overview,
    submit_review,
)
from apps.knowledge.services.wrong_question_service import (
    add_from_memory_card,
    add_wrong_question,
    delete_wrong_question,
    get_due_wrong_questions,
    get_wrong_question_detail,
    get_wrongbook_overview,
    list_wrong_questions,
    submit_wrong_review,
)
from .services.optimizer import (
    batch_optimize_summaries,
    find_duplicates,
    get_optimize_overview,
    get_or_compute_optimize_snapshot,
    list_optimize_documents,
    optimize_document_summary,
    suggest_improvements,
)
from .services.parser import detect_file_type
from .services.search import SearchService, locate_chunk_in_document

logger = logging.getLogger(__name__)


def _json_body(request):
    try:
        return json.loads(request.body.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _doc_to_dict(doc: Document) -> dict:
    cat_name, cat_id, cat_color = category_display(doc)
    return {
        'id': doc.id,
        'title': doc.title,
        'folder_id': doc.folder_id,
        'file_type': doc.file_type,
        'file_size': doc.file_size,
        'status': doc.status,
        'status_display': doc.get_status_display(),
        'source': doc.source,
        'summary': doc.summary,
        'chunk_count': doc.chunk_count,
        'category': cat_name,
        'category_id': cat_id,
        'category_color': cat_color,
        'tags': list(doc.tags.values_list('name', flat=True)),
        'parse_error': doc.parse_error,
        'created_at': doc.created_at.strftime('%Y-%m-%d %H:%M'),
        'updated_at': doc.updated_at.strftime('%Y-%m-%d %H:%M'),
    }


def _process_document(document: Document) -> None:
    process_document(document)


# ── Page views ──

@ensure_csrf_cookie
def index(request):
    stats = {
        'document_count': Document.objects.count(),
        'ready_count': Document.objects.filter(status='ready').count(),
        'category_count': Category.objects.count(),
        'tag_count': Tag.objects.count(),
        'link_count': KnowledgeLink.objects.count(),
        'generated_count': GeneratedContent.objects.count(),
    }
    recent_docs = Document.objects.select_related('category').order_by('-updated_at')[:6]
    return render(request, 'index.html', {'stats': stats, 'recent_docs': recent_docs})


@ensure_csrf_cookie
def documents_page(request):
    if request.GET.get('manage') != '1' and not request.GET.get('chunk'):
        doc_id = request.GET.get('doc', '')
        return redirect(f'/library/{int(doc_id)}/' if doc_id.isdecimal() else '/library/')
    return render(request, 'knowledge/documents.html')


@ensure_csrf_cookie
def search_page(request):
    return render(request, 'knowledge/search.html')


@ensure_csrf_cookie
def organize_page(request):
    return render(request, 'knowledge/cognition.html')


@ensure_csrf_cookie
def cognition_page(request):
    return render(request, 'knowledge/cognition.html')


@ensure_csrf_cookie
def optimize_page(request):
    return render(request, 'knowledge/optimize.html')


@ensure_csrf_cookie
def generate_page(request):
    from .services.llm import get_active_provider
    return render(request, 'knowledge/generate.html', {'active_provider': get_active_provider()})


# ── API: Documents ──

@require_GET
def api_stats(request):
    from apps.knowledge.services.llm import get_active_provider, list_providers

    return JsonResponse({
        'success': True,
        'stats': {
            'documents': Document.objects.count(),
            'ready': Document.objects.filter(status='ready').count(),
            'categories': Category.objects.count(),
            'tags': Tag.objects.count(),
            'links': KnowledgeLink.objects.count(),
            'generated': GeneratedContent.objects.count(),
        },
        'llm': {
            'active': get_active_provider(),
            'providers': list_providers(),
        },
    })


@require_GET
def api_document_list(request):
    docs = Document.objects.select_related('category').prefetch_related('tags').order_by('-updated_at')
    category = request.GET.get('category')
    status = request.GET.get('status')
    if category:
        docs = docs.filter(category__name=category)
    if status:
        docs = docs.filter(status=status)
    return JsonResponse({
        'success': True,
        'documents': [_doc_to_dict(d) for d in docs[:100]],
    })


@require_GET
def api_document_detail(request, doc_id):
    doc = get_object_or_404(Document.objects.prefetch_related('tags'), id=doc_id)
    chunks = list(doc.chunks.values('id', 'chunk_index', 'content', 'token_count')[:20])
    links = KnowledgeLink.objects.filter(source=doc).select_related('target')[:10]
    content = doc.markdown_content or doc.raw_content or ''
    return JsonResponse({
        'success': True,
        'document': _doc_to_dict(doc),
        'markdown_content': content,
        'content_preview': content[:3000],
        'chunks': chunks,
        'links': [{
            'target_id': l.target_id,
            'target_title': l.target.title,
            'type': l.link_type,
            'strength': l.strength,
            'reason': l.reason,
        } for l in links],
        'suggestions': suggest_improvements(doc),
    })


@require_POST
def api_document_upload(request):
    uploaded = request.FILES.get('file')
    title = request.POST.get('title', '').strip()
    text_content = request.POST.get('content', '').strip()
    folder_id = request.POST.get('folder_id', '').strip()

    if not uploaded and not text_content:
        return JsonResponse({'success': False, 'message': '请上传文件或输入文本内容'}, status=400)

    folder = None
    if folder_id:
        folder = Folder.objects.filter(id=int(folder_id)).first()

    if uploaded:
        file_type = detect_file_type(uploaded.name)
        if f'.{file_type}' not in {'.txt', '.md', '.markdown', '.pdf', '.docx'}:
            return JsonResponse({'success': False, 'message': f'不支持的文件类型: .{file_type}'}, status=400)
        doc = Document(
            title=title or uploaded.name,
            folder=folder,
            file_type=file_type,
            file_size=uploaded.size,
            source='upload',
        )
        doc.file.save(uploaded.name, uploaded, save=False)
        doc.save()
    else:
        doc = Document.objects.create(
            title=title or '手动笔记',
            folder=folder,
            file_type='md',
            markdown_content=text_content,
            raw_content=text_content,
            source='manual',
        )

    _process_document(doc)
    doc.refresh_from_db()
    return JsonResponse({'success': True, 'document': _doc_to_dict(doc)})


@require_http_methods(['DELETE'])
def api_document_delete(request, doc_id):
    doc = get_object_or_404(Document, id=doc_id)
    if doc.file:
        doc.file.delete(save=False)
    doc.delete()
    return JsonResponse({'success': True, 'message': '文档已删除'})


@require_POST
def api_document_reprocess(request, doc_id):
    doc = get_object_or_404(Document, id=doc_id)
    _process_document(doc)
    doc.refresh_from_db()
    return JsonResponse({'success': True, 'document': _doc_to_dict(doc)})


@require_POST
def api_document_update_meta(request, doc_id):
    doc = get_object_or_404(Document, id=doc_id)
    data = _json_body(request)

    if 'title' in data:
        doc.title = data['title'].strip() or doc.title
    if 'category_id' in data:
        cat_id = data.get('category_id')
        if cat_id in (None, '', 0):
            doc.category = get_uncategorized_category()
        else:
            doc.category = Category.objects.filter(id=cat_id).first() or get_uncategorized_category()
    if 'tags' in data:
        doc.tags.clear()
        for tag_name in data['tags']:
            tag, _ = Tag.objects.get_or_create(name=tag_name.strip()[:50])
            doc.tags.add(tag)

    doc.save()
    return JsonResponse({'success': True, 'document': _doc_to_dict(doc)})


# ── API: Search ──

@require_GET
def api_search(request):
    query = request.GET.get('q', '').strip()
    if not query:
        return JsonResponse({'success': False, 'message': '请输入搜索关键词'}, status=400)

    top_k = int(request.GET.get('top_k', 10))
    category = request.GET.get('category', '')
    tags = request.GET.getlist('tags') or []

    search = SearchService()
    results = search.search(query, top_k=top_k, category=category, tags=tags or None)
    return JsonResponse({'success': True, 'query': query, 'results': results, 'count': len(results)})


@require_GET
def api_chunk_location(request, doc_id, chunk_id):
    doc = get_object_or_404(Document, id=doc_id, status='ready')
    chunk = get_object_or_404(DocumentChunk, id=chunk_id, document=doc)
    query = request.GET.get('q', '').strip()
    location = locate_chunk_in_document(doc, chunk, query)
    return JsonResponse({'success': True, **location})


# ── API: Organize ──

@require_GET
def api_categories(request):
    q = request.GET.get('q', '').strip()
    cats = Category.objects.annotate(doc_count=Count('documents'))
    if q:
        cats = cats.filter(name__icontains=q)
    items = [category_dict(c, c.doc_count) for c in cats]
    items.sort(key=lambda x: (0 if x['is_system'] else 1, x['name']))
    return JsonResponse({'success': True, 'categories': items})


@require_POST
def api_category_create(request):
    data = _json_body(request)
    name = data.get('name', '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': '分类名称不能为空'}, status=400)
    if name == UNCATEGORIZED_NAME:
        return JsonResponse({'success': False, 'message': '「未分类」为系统保留名称'}, status=400)
    if Category.objects.filter(name=name).exists():
        return JsonResponse({'success': False, 'message': '分类名称已存在'}, status=400)
    cat = Category.objects.create(
        name=name,
        color=data.get('color', '#0d9488'),
        description=data.get('description', ''),
    )
    return JsonResponse({
        'success': True,
        'category': category_dict(cat),
        'created': True,
    })


@require_http_methods(['PUT', 'PATCH'])
def api_category_update(request, cat_id):
    cat = get_object_or_404(Category, id=cat_id)
    if is_system_category(cat):
        return JsonResponse({'success': False, 'message': '系统分类「未分类」不可修改'}, status=400)
    data = _json_body(request)
    name = data.get('name', cat.name).strip()
    if not name:
        return JsonResponse({'success': False, 'message': '分类名称不能为空'}, status=400)
    if name == UNCATEGORIZED_NAME:
        return JsonResponse({'success': False, 'message': '「未分类」为系统保留名称'}, status=400)
    if Category.objects.exclude(id=cat_id).filter(name=name).exists():
        return JsonResponse({'success': False, 'message': '分类名称已存在'}, status=400)
    cat.name = name
    if 'color' in data:
        cat.color = data.get('color') or cat.color
    if 'description' in data:
        cat.description = data.get('description', '')
    cat.save()
    return JsonResponse({'success': True, 'category': category_dict(cat)})


@require_http_methods(['DELETE'])
def api_category_delete(request, cat_id):
    cat = get_object_or_404(Category, id=cat_id)
    if is_system_category(cat):
        return JsonResponse({'success': False, 'message': '系统分类「未分类」不可删除'}, status=400)
    unc = get_uncategorized_category()
    doc_count = cat.documents.count()
    cat.documents.update(category=unc)
    cat.delete()
    return JsonResponse({'success': True, 'message': f'已删除分类，{doc_count} 篇文档已移入「未分类」'})


@require_GET
def api_tags(request):
    tags = list(Tag.objects.values('id', 'name'))
    return JsonResponse({'success': True, 'tags': tags})


@require_GET
def api_knowledge_relations(request):
    category_id = request.GET.get('category_id', '').strip()
    document_id = request.GET.get('document_id', '').strip()
    tag = request.GET.get('tag', '').strip()
    min_strength = request.GET.get('min_strength', '0')
    cat_filter = int(category_id) if category_id.isdigit() else None
    doc_filter = int(document_id) if document_id.isdigit() else None
    try:
        strength_filter = float(min_strength)
    except ValueError:
        strength_filter = 0.0
    data = get_knowledge_relations(
        category_id=cat_filter,
        document_id=doc_filter,
        tag=tag or None,
        min_strength=strength_filter,
    )
    return JsonResponse({'success': True, **data})


@require_POST
def api_smart_classify(request):
    data = _json_body(request)
    batch_size = data.get('batch_size', 6)
    try:
        result = smart_classify_uncategorized(batch_size=batch_size)
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
    return JsonResponse({'success': True, **result})


@require_POST
def api_auto_organize(request):
    data = _json_body(request)
    doc_id = data.get('document_id')
    try:
        if doc_id:
            doc = get_object_or_404(Document, id=doc_id)
            auto_tag_document(doc)
            links = build_knowledge_links(doc)
            links += discover_links_with_agent([doc] + list(
                Document.objects.filter(status='ready').exclude(id=doc.id)[:39]
            ))
            return JsonResponse({'success': True, 'document': _doc_to_dict(doc), 'links_created': links})

        ready_docs = list(Document.objects.filter(status='ready'))
        for doc in ready_docs:
            auto_tag_document(doc)
        count = organize_document_links(ready_docs)
        return JsonResponse({'success': True, 'links_created': count})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


# ── API: Cognition & Memory ──

@require_GET
def api_cognition_overview(request):
    return JsonResponse({'success': True, **get_cognition_overview()})


@require_GET
def api_cognition_map(request):
    try:
        min_strength = float(request.GET.get('min_strength', '0.3'))
    except ValueError:
        min_strength = 0.3
    return JsonResponse({'success': True, **get_knowledge_map(min_strength=min_strength)})


@require_GET
def api_cognition_mindmap_documents(request):
    q = request.GET.get('q', '').strip()
    limit = int(request.GET.get('limit', '12') or 12)
    return JsonResponse({'success': True, 'documents': search_mindmap_documents(q, limit=limit)})


@require_GET
def api_cognition_mindmap(request):
    document_id = request.GET.get('document_id', '').strip()
    if not document_id.isdigit():
        return JsonResponse({'success': False, 'message': '请指定文档'}, status=400)
    try:
        data = get_document_mindmap(int(document_id))
        return JsonResponse({'success': True, **data})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=404)


@require_POST
def api_cognition_mindmap_generate(request):
    data = _json_body(request)
    document_id = data.get('document_id')
    query = str(data.get('query', '') or data.get('mention', '')).strip()
    use_llm = bool(data.get('use_llm', True))
    try:
        if not document_id and query:
            doc = resolve_document_from_mention(query)
            document_id = doc.id
        if not document_id:
            return JsonResponse({'success': False, 'message': '请使用 @文档名称 指定文档'}, status=400)
        result = generate_document_mindmap(int(document_id), use_llm=use_llm)
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_GET
def api_cognition_insights(request):
    try:
        min_strength = float(request.GET.get('min_strength', '0.3'))
    except ValueError:
        min_strength = 0.3
    limit = int(request.GET.get('limit', '30') or 30)
    return JsonResponse({'success': True, **get_insights(min_strength=min_strength, limit=limit)})


@require_POST
def api_cognition_enrich_link(request, link_id):
    data = _json_body(request)
    force = bool(data.get('force'))
    try:
        insight = enrich_link_insight(link_id, force=force)
        return JsonResponse({'success': True, 'insight': insight})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
    except Exception:
        logger.exception('enrich link %s failed', link_id)
        return JsonResponse({'success': False, 'message': '深度解析失败，请稍后重试'}, status=500)


@require_POST
def api_cognition_enrich_all(request):
    data = _json_body(request)
    try:
        min_strength = float(data.get('min_strength', 0.4))
    except (TypeError, ValueError):
        min_strength = 0.4
    limit = int(data.get('limit', 15) or 15)
    try:
        result = enrich_all_insights(min_strength=min_strength, limit=limit)
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_GET
def api_wrongbook_overview(request):
    return JsonResponse({'success': True, **get_wrongbook_overview()})


@require_GET
def api_wrongbook_list(request):
    limit = int(request.GET.get('limit', '100') or 100)
    return JsonResponse({'success': True, 'items': list_wrong_questions(limit=limit)})


@require_GET
def api_wrongbook_detail(request):
    item_id = request.GET.get('id', '').strip()
    if not item_id:
        return JsonResponse({'success': False, 'message': '缺少 id'}, status=400)
    try:
        item = get_wrong_question_detail(int(item_id))
        return JsonResponse({'success': True, 'item': item})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_GET
def api_wrongbook_due(request):
    limit = int(request.GET.get('limit', '20') or 20)
    return JsonResponse({'success': True, 'items': get_due_wrong_questions(limit=limit)})


@require_POST
def api_wrongbook_add(request):
    data = _json_body(request)
    card_id = data.get('concept_card_id') or data.get('card_id')
    if card_id:
        try:
            result = add_from_memory_card(int(card_id))
            return JsonResponse({'success': True, **result})
        except ValueError as e:
            return JsonResponse({'success': False, 'message': str(e)}, status=400)
    try:
        result = add_wrong_question(
            front=data.get('front', ''),
            back=data.get('back', ''),
            explanation=data.get('explanation', ''),
            question_type=data.get('question_type', 'other'),
            options=data.get('options'),
            source_type=data.get('source_type', 'generated'),
            document_id=data.get('document_id'),
        )
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_POST
def api_wrongbook_review(request):
    data = _json_body(request)
    item_id = data.get('item_id')
    rating = data.get('rating', '')
    if not item_id:
        return JsonResponse({'success': False, 'message': '缺少 item_id'}, status=400)
    try:
        result = submit_wrong_review(int(item_id), rating)
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_POST
def api_wrongbook_delete(request):
    data = _json_body(request)
    item_id = data.get('item_id')
    if not item_id:
        return JsonResponse({'success': False, 'message': '缺少 item_id'}, status=400)
    try:
        delete_wrong_question(int(item_id))
        return JsonResponse({'success': True})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_GET
def api_memory_overview(request):
    return JsonResponse({'success': True, **get_memory_overview()})


@require_GET
def api_memory_due(request):
    course = request.GET.get('course', '').strip()
    limit = int(request.GET.get('limit', '15') or 15)
    return JsonResponse({'success': True, 'cards': get_due_cards(limit=limit, course=course)})


@require_POST
def api_memory_review(request):
    data = _json_body(request)
    card_id = data.get('card_id')
    rating = data.get('rating', '')
    if not card_id:
        return JsonResponse({'success': False, 'message': '缺少 card_id'}, status=400)
    try:
        result = submit_review(int(card_id), rating)
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_POST
def api_memory_generate(request):
    data = _json_body(request)
    doc_id = data.get('document_id')
    count = int(data.get('count', 4) or 4)
    batch_size = int(data.get('batch_size', 12) or 12)
    replace = bool(data.get('replace', False))
    use_llm = bool(data.get('use_llm', True))
    try:
        if doc_id:
            result = generate_cards_for_document(
                int(doc_id),
                count=count,
                replace=replace,
                use_llm=bool(data.get('use_llm', True)),
            )
        else:
            result = generate_cards_for_all(
                count_per_doc=count, batch_size=batch_size, use_llm=use_llm,
            )
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_POST
def api_cognition_build(request):
    """一键构建：关联分析 + 联系洞察 + 记忆卡片。"""
    data = _json_body(request)
    try:
        ready_docs = list(Document.objects.filter(status='ready'))
        for doc in ready_docs:
            auto_tag_document(doc)
        links_created = organize_document_links(ready_docs)
        insights = enrich_all_insights(min_strength=0.35, limit=int(data.get('insight_limit', 12) or 12))
        cards = generate_cards_for_all(
            count_per_doc=int(data.get('cards_per_doc', 3) or 3),
            batch_size=int(data.get('cards_batch_size', 20) or 20),
            use_llm=True,
        )
        return JsonResponse({
            'success': True,
            'links_created': links_created,
            'insights_enriched': insights.get('enriched', 0),
            'cards_created': cards.get('created_cards', 0),
            'message': '知识体系构建完成',
        })
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


# ── API: Optimize ──

@require_GET
def api_optimize_overview(request):
    return JsonResponse({'success': True, 'overview': get_optimize_overview()})


@require_GET
def api_optimize_documents(request):
    return JsonResponse({'success': True, 'documents': list_optimize_documents()})


@require_POST
def api_optimize_summary(request):
    data = _json_body(request)
    doc_id = data.get('document_id')
    if not doc_id:
        return JsonResponse({'success': False, 'message': '请指定文档'}, status=400)
    doc = get_object_or_404(Document, id=doc_id)
    try:
        summary, used_llm = optimize_document_summary(doc)
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
    return JsonResponse({
        'success': True,
        'summary': summary,
        'used_llm': used_llm,
        'document': _doc_to_dict(doc),
    })


@require_POST
def api_optimize_batch_summary(request):
    data = _json_body(request)
    doc_ids = data.get('document_ids') or None
    try:
        result = batch_optimize_summaries(doc_ids)
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
    return JsonResponse({'success': True, **result})


@require_GET
def api_find_duplicates(request):
    threshold = float(request.GET.get('threshold', 0.65))
    pairs = find_duplicates(threshold=threshold)
    return JsonResponse({'success': True, 'duplicates': pairs})


@require_GET
def api_suggestions(request, doc_id):
    doc = get_object_or_404(Document, id=doc_id)
    snapshot = get_or_compute_optimize_snapshot(doc)
    return JsonResponse({
        'success': True,
        'suggestions': snapshot['suggestions'],
        'health_score': snapshot['health_score'],
        'cached': True,
    })


# ── API: Generate ──

@require_POST
def api_generate(request):
    data = _json_body(request)
    if isinstance(data, dict):
        data.setdefault('type', 'qa')
    return _agent_response(data)


def _agent_response(data):
    try:
        run = run_agent(data)
    except OrchestrationError as exc:
        code = exc.run['error']['code']
        status = (504 if code in ('budget_exceeded', 'model_timeout') else
                  409 if code == 'cancelled' else
                  429 if code == 'model_rate_limited' else
                  500 if code == 'orchestration_error' else
                  400 if code in ('model_unavailable', 'planning_error') else 502)
        return JsonResponse({'success': False, 'message': str(exc), 'orchestration': exc.run}, status=status)
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
    except Exception:
        logger.exception('Agent API failed')
        return JsonResponse({'success': False, 'message': 'Agent 调度失败，请稍后重试'}, status=500)

    contents = [{**s['content'], 'content_html': render_markdown(s['content']['content'])}
                for s in run['steps'] if 'content' in s]
    return JsonResponse({
        'success': True, 'content': contents[-1], 'contents': contents, 'orchestration': run,
    })


@require_GET
def api_agent_capabilities(request):
    return JsonResponse({'success': True, 'agents': list_agents()})


@require_POST
def api_agent_run(request):
    return _agent_response(_json_body(request))


@require_POST
def api_agent_stream(request):
    from .services.event_stream import agent_event_stream
    from .services.orchestrator import _request as validate_request

    data = _json_body(request)
    try:
        validate_request(data)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    response = StreamingHttpResponse(agent_event_stream(data), content_type='text/event-stream; charset=utf-8')
    response['Cache-Control'] = 'no-cache, no-transform'
    response['X-Accel-Buffering'] = 'no'
    return response


@require_POST
def api_agent_cancel(request, run_id):
    from .services.agent_runtime import cancel_active_run
    run = get_object_or_404(AgentRun, id=run_id)
    requested = AgentRun.objects.filter(id=run_id, finished_at__isnull=True).update(
        cancel_requested_at=timezone.now(),
    )
    if requested:
        cancel_active_run(str(run_id))
        AgentRun.objects.filter(id=run_id, status='queued').update(
            status='cancelled', finished_at=timezone.now(),
            error={'code': 'cancelled', 'message': '任务在执行前已停止'},
        )
    return JsonResponse({'success': True, 'requested': bool(requested), 'run_id': str(run_id),
                         'status': 'cancelling' if requested else run.status})


@require_GET
def api_agent_run_detail(request, run_id):
    run = get_object_or_404(AgentRun, id=run_id)
    return JsonResponse({'success': True, 'orchestration': serialize_run(run, include_trace=True)})


@require_GET
def api_generated_list(request):
    items = GeneratedContent.objects.order_by('-created_at')[:20]
    return JsonResponse({
        'success': True,
        'items': [{
            'id': g.id,
            'title': g.title,
            'type': g.gen_type,
            'content': g.content[:500],
            'used_llm': g.used_llm,
            'citations': g.citations,
            'rag': g.rag_metadata,
            'created_at': g.created_at.strftime('%Y-%m-%d %H:%M'),
        } for g in items],
    })


# ── API: File System ──

@require_GET
def api_fs_tree(request):
    return JsonResponse({'success': True, 'tree': build_fs_tree()})


@require_GET
def api_fs_contents(request):
    folder_id = request.GET.get('folder_id', '').strip()
    fid = int(folder_id) if folder_id else None
    return JsonResponse({'success': True, **list_folder_contents(fid)})


@require_POST
def api_fs_batch_move(request):
    data = _json_body(request)
    items = data.get('items', [])
    if not items:
        return JsonResponse({'success': False, 'message': '请选择要移动的项目'}, status=400)
    target = data.get('target_folder_id')
    target_folder_id = int(target) if target not in (None, '', '__unset__') else None
    try:
        moved = batch_move_items(items, target_folder_id)
    except (Folder.DoesNotExist, Document.DoesNotExist, ValueError) as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
    return JsonResponse({'success': True, 'moved': moved})


@require_POST
def api_folder_create(request):
    data = _json_body(request)
    name = data.get('name', '').strip()
    parent_id = data.get('parent_id')
    try:
        folder = create_folder(name, parent_id=parent_id)
        return JsonResponse({'success': True, 'folder': folder_to_dict(folder)})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_http_methods(['PUT', 'PATCH'])
def api_folder_update(request, folder_id):
    data = _json_body(request)
    try:
        if 'name' in data:
            folder = rename_folder(folder_id, data['name'])
        elif 'parent_id' in data:
            folder = move_folder(folder_id, data.get('parent_id'))
        else:
            return JsonResponse({'success': False, 'message': '请提供 name 或 parent_id'}, status=400)
        return JsonResponse({'success': True, 'folder': folder_to_dict(folder)})
    except (Folder.DoesNotExist, ValueError) as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_http_methods(['DELETE'])
def api_folder_delete(request, folder_id):
    try:
        delete_folder(folder_id)
        return JsonResponse({'success': True, 'message': '文件夹已删除'})
    except Folder.DoesNotExist:
        return JsonResponse({'success': False, 'message': '文件夹不存在'}, status=404)


@require_POST
def api_document_create(request):
    data = _json_body(request)
    title = data.get('title', '').strip() or '未命名文档'
    folder_id = data.get('folder_id')
    content = data.get('content', '')
    folder = Folder.objects.filter(id=folder_id).first() if folder_id else None
    doc = Document.objects.create(
        title=title,
        folder=folder,
        markdown_content=content,
        raw_content=content,
        file_type='md',
        source='manual',
        category=get_uncategorized_category(),
    )
    if content.strip():
        _process_document(doc)
    else:
        doc.status = 'ready'
        doc.save(update_fields=['status'])
    doc.refresh_from_db()
    return JsonResponse({'success': True, 'document': _doc_to_dict(doc)})


@require_http_methods(['PUT', 'PATCH'])
def api_document_content(request, doc_id):
    doc = get_object_or_404(Document, id=doc_id)
    data = _json_body(request)
    content = data.get('content')
    if content is None:
        return JsonResponse({'success': False, 'message': '请提供 content 字段'}, status=400)
    doc.markdown_content = content
    doc.raw_content = content
    doc.save(update_fields=['markdown_content', 'raw_content', 'updated_at'])
    _process_document(doc)
    doc.refresh_from_db()
    return JsonResponse({
        'success': True,
        'document': _doc_to_dict(doc),
        'markdown_content': doc.markdown_content,
    })


@require_POST
def api_extract_knowledge(request, doc_id):
    return _document_agent_response({'type': 'extract', 'document_ids': [doc_id]})


@require_POST
def api_expand_document(request, doc_id):
    data = _json_body(request)
    if not isinstance(data, dict):
        return JsonResponse({'success': False, 'message': '请求体必须是 JSON 对象'}, status=400)
    return _document_agent_response({'type': 'expand', 'document_ids': [doc_id], 'content': data.get('content')})


def _document_agent_response(data):
    response = _agent_response(data)
    if response.status_code != 200:
        return response
    payload = json.loads(response.content)
    content = payload['content']
    doc = get_object_or_404(Document, id=content['document_id'])
    return JsonResponse({
        'success': True, 'content': content['content'], 'content_html': content['content_html'],
        'used_llm': content['used_llm'], 'document': _doc_to_dict(doc),
        'orchestration': payload['orchestration'],
    })


@require_http_methods(['PUT', 'PATCH'])
def api_document_rename(request, doc_id):
    data = _json_body(request)
    title = data.get('title', '').strip()
    folder_id = data.get('folder_id', '__unset__')
    try:
        doc = rename_document(doc_id, title) if title else get_object_or_404(Document, id=doc_id)
        if folder_id != '__unset__':
            doc = move_document(doc_id, folder_id)
        return JsonResponse({'success': True, 'document': _doc_to_dict(doc)})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)


@require_POST
def api_import_ai_intro(request):
    data = _json_body(request)
    reindex = bool(data.get('reindex', False))
    try:
        result = import_ai_intro_core(reindex=reindex)
        return JsonResponse({'success': True, **result})
    except FileNotFoundError as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=404)
    except Exception as e:
        logger.exception('Import failed')
        return JsonResponse({'success': False, 'message': str(e)}, status=500)
