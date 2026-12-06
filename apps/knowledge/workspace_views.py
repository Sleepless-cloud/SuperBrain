"""One source, its understanding, connected notes, and recall practice."""
import hashlib
import re
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .brain_views import body, guarded
from .models import BrainTask, ConceptCard, Document, KnowledgeLink, MemoryTrace, PaperStudy
from .services import brain_memory, brain_team
from .services.paper_lab import paper_data
from .services.search import SearchService


def resource_query():
    due = Q(concept_cards__review__next_review_at__lte=timezone.now()) | Q(concept_cards__review__isnull=True)
    return Document.objects.select_related('category').annotate(
        card_count=Count('concept_cards', distinct=True),
        due_count=Count('concept_cards', filter=due, distinct=True),
        has_study=Exists(PaperStudy.objects.filter(document_id=OuterRef('pk')).exclude(dossier={})),
        has_memory=Exists(MemoryTrace.objects.filter(document_id=OuterRef('pk')).exclude(structured={})),
        study_summary=Subquery(PaperStudy.objects.filter(document_id=OuterRef('pk')).values('dossier__claims__0__text')[:1]),
        memory_summary=Subquery(MemoryTrace.objects.filter(document_id=OuterRef('pk')).values('structured__claims__0__text')[:1]),
    )


def resource_data(doc):
    summary = doc.memory_summary or doc.study_summary or doc.summary
    summary = re.sub(r'\s+', ' ', re.sub(r'(?m)^\s{0,3}#{1,6}\s*|`', '', summary)).strip()
    return {'id': doc.pk, 'title': doc.title, 'kind': 'paper' if doc.file_type.lower() == 'pdf' else 'note',
            'file_type': doc.file_type, 'summary': summary[:260], 'status': doc.status,
            'category': doc.category.name if doc.category else '', 'cards': doc.card_count,
            'due': doc.due_count, 'studied': doc.has_study or doc.has_memory,
            'updated_at': doc.updated_at.isoformat(), 'url': f'/library/{doc.pk}/'}


def task_index():
    index = {}
    # A brief projection avoids loading source snapshots for the whole library.
    tasks = BrainTask.objects.select_related('run').only(
        'id', 'kind', 'heartbeat_at', 'run__id', 'run__status', 'run__document_ids').order_by('-heartbeat_at')[:500]
    for task in tasks:
        for doc_id in task.run.document_ids:
            index.setdefault(doc_id, {'id': task.pk, 'status': task.run.status, 'kind': task.kind})
    return index


@ensure_csrf_cookie
def page(request, doc_id=None):
    if doc_id is not None:
        get_object_or_404(Document, pk=doc_id)
    return render(request, 'knowledge/workspace.html', {
        'workspace_page': 'resource' if doc_id is not None else ('home' if request.path == '/' else 'library'),
        'resource_id': doc_id or '',
    })


@ensure_csrf_cookie
def guide(request):
    return render(request, 'knowledge/guide.html')


def legacy_collection(request, kind):
    params = request.GET.copy()
    doc_id = params.pop('paper', [''])[0] if kind == 'paper' else ''
    params.pop('task', None)
    if doc_id.isdecimal():
        return redirect(f'/library/{int(doc_id)}/?' + params.urlencode())
    params['type'] = kind
    return redirect('/library/?' + params.urlencode())


def legacy_overview(request):
    return redirect('/')


@require_GET
@guarded
def api_resources(request):
    qs = resource_query()
    query = request.GET.get('q', '').strip()[:300]
    kind = request.GET.get('type', 'all')
    if query:
        for word in query.split()[:8]:
            qs = qs.filter(Q(title__icontains=word) | Q(raw_content__icontains=word) |
                           Q(memory_trace__context__icontains=word) | Q(memory_trace__cues__icontains=word))
    if kind == 'paper':
        qs = qs.filter(file_type__iexact='pdf')
    elif kind == 'note':
        qs = qs.exclude(file_type__iexact='pdf')
    elif kind == 'due':
        qs = qs.filter(due_count__gt=0)
    elif kind == 'studied':
        qs = qs.filter(Q(has_study=True) | Q(has_memory=True))
    offset = max(0, min(int(request.GET.get('offset', 0)), 100000))
    count = qs.count()
    tasks = task_index()
    items = [{**resource_data(doc), 'task': tasks.get(doc.pk)} for doc in qs.order_by('-updated_at', '-pk')[offset:offset + 24]]
    return JsonResponse({'success': True, 'resources': items, 'count': count, 'offset': offset, 'limit': 24})


@require_GET
def api_home(request):
    stats = brain_memory.overview()
    tasks = task_index()
    recent = list(resource_query().order_by('-updated_at', '-pk')[:6])
    due = list(resource_query().filter(due_count__gt=0).order_by('-updated_at')[:4])
    understood = resource_query().filter(Q(has_study=True) | Q(has_memory=True)).count()
    return JsonResponse({'success': True, 'stats': {**stats, 'documents': Document.objects.count(),
        'papers': Document.objects.filter(file_type__iexact='pdf').count(), 'studied': understood,
        'linked': KnowledgeLink.objects.values('source_id', 'target_id').distinct().count(),
        'active_tasks': BrainTask.objects.filter(run__status__in=['queued', 'running']).count()},
        'recent': [{**resource_data(doc), 'task': tasks.get(doc.pk)} for doc in recent],
        'review_sources': [resource_data(doc) for doc in due],
        'tasks': [brain_team.task_data(t, False) for t in BrainTask.objects.select_related('run').order_by('-heartbeat_at')[:3]]})


@require_GET
def api_resource(request, doc_id):
    doc = get_object_or_404(resource_query(), pk=doc_id)
    study = PaperStudy.objects.filter(document=doc).first()
    trace = MemoryTrace.objects.filter(document=doc).first()
    linked = KnowledgeLink.objects.filter(Q(source=doc) | Q(target=doc)).select_related('source', 'target').order_by('-created_at')[:30]
    links = []
    for link in linked:
        other = link.target if link.source_id == doc.pk else link.source
        links.append({'id': link.pk, 'document_id': other.pk, 'title': other.title,
                      'kind': 'paper' if other.file_type.lower() == 'pdf' else 'note',
                      'type': link.get_link_type_display(), 'reason': link.reason,
                      'bridge_concept': link.bridge_concept, 'url': f'/library/{other.pk}/'})
    latest = next((t for t in BrainTask.objects.select_related('run').only(
                      'id', 'run__document_ids', 'heartbeat_at').order_by('-heartbeat_at')[:500]
                   if doc.pk in t.run.document_ids), None)
    cards = [brain_memory.card_data(c) for c in doc.concept_cards.select_related('document', 'document__memory_trace', 'review')]
    dossier = (trace.structured if trace else {}) or (study.dossier if study else {})
    if not dossier and latest and latest.run.status == 'completed':
        dossier = latest.result
    if dossier:
        dossier = {**dossier, 'claims': [claim for claim in dossier.get('claims', []) if claim.get('document_id') == doc.pk],
                   'card_ids': [card['id'] for card in cards if card['id'] in dossier.get('card_ids', [])]}
    return JsonResponse({'success': True, 'resource': {**resource_data(doc),
        'content': doc.markdown_content or doc.raw_content, 'file_url': doc.file.url if doc.file else '',
        'created_at': doc.created_at.isoformat(), 'parse_error': doc.parse_error,
        'context': trace.context if trace else '', 'cues': trace.cues if trace else [],
        'source_url': trace.source_url if trace else '',
        'encountered_at': trace.encountered_at.isoformat() if trace else '',
        'dossier': dossier, 'cards_detail': cards, 'connections': links,
        'connection_count': KnowledgeLink.objects.filter(Q(source=doc) | Q(target=doc)).count(),
        'paper': paper_data(study, detail=True) if study else None,
        'task': brain_team.task_data(latest, False) if latest else None}})


@require_GET
def api_task_brief(request, task_id):
    brain_team.refresh_interrupted()
    task = get_object_or_404(BrainTask.objects.select_related('run'), pk=task_id)
    return JsonResponse({'success': True, 'task': brain_team.task_data(task, False)})


@require_GET
def api_suggestions(request, doc_id):
    doc = get_object_or_404(Document, pk=doc_id)
    study = PaperStudy.objects.filter(document=doc).first()
    trace = MemoryTrace.objects.filter(document=doc).first()
    dossier = (trace.structured if trace else {}) or (study.dossier if study else {})
    claims = dossier.get('claims', [])
    prioritized = [claim for section in ('training', 'architecture', 'core', 'background')
                   for claim in claims if claim.get('section') == section]
    material = ' '.join([doc.title] + [claim.get('text', '') for claim in claims])
    if not claims:
        material += ' ' + doc.raw_content[:1400]
    # Acronyms and named methods are stronger anchors than generic terms such
    # as "algorithm" or the Chinese bigrams used by the full-text retriever.
    anchors = list(dict.fromkeys(re.findall(
        r'(?<![A-Za-z0-9])(?:[A-Z][A-Z0-9]{2,}|[A-Z][a-z]+[A-Z][A-Za-z]*)(?![A-Za-z0-9])', material)))
    anchors = [term for term in anchors if term not in {'PDF', 'HTTP', 'HTTPS', 'API', 'JSON', 'HTML', 'THE'}][:12]
    query = ' '.join(anchors + [doc.title] + [claim.get('text', '')[:180] for claim in prioritized[:4]])
    if not prioritized:
        query += ' ' + doc.raw_content[:600]
    linked = KnowledgeLink.objects.filter(Q(source=doc) | Q(target=doc))
    excluded = {doc.pk} | set(linked.values_list('source_id', flat=True)) | set(linked.values_list('target_id', flat=True))
    candidates = Document.objects.filter(status='ready').exclude(pk__in=excluded)
    candidate_data = {item.pk: item for item in candidates.only('id', 'title', 'raw_content')}
    normalized_material = re.sub(r'\s+', '', material).lower()
    suggestions = []
    search_query = ' '.join(anchors) if anchors else query
    for hit in SearchService().search(search_query, top_k=40, document_ids=list(candidate_data), include_memory_context=True):
        if hit['document_id'] in excluded:
            continue
        target = candidate_data[hit['document_id']]
        body = (target.title + ' ' + target.raw_content).lower()
        matched = [term for term in anchors if re.search(r'(?<![a-z0-9])' + re.escape(term.lower()) + r'(?![a-z0-9])', body)]
        title_anchor = re.sub(r'[\s#（）()·:：]', '', target.title).lower()
        if 3 <= len(title_anchor) <= 40 and re.search(r'[\u4e00-\u9fff]', title_anchor) and title_anchor in normalized_material:
            matched.append(target.title)
        if not matched:
            continue
        suggestions.append({'document_id': hit['document_id'], 'title': hit['title'],
                            'matched_terms': matched[:6], 'excerpt': hit['content'][:160]})
        excluded.add(hit['document_id'])
        if len(suggestions) == 4:
            break
    return JsonResponse({'success': True, 'suggestions': suggestions, 'method': 'keyword_overlap'})


@require_POST
@guarded
def api_link(request, doc_id):
    doc = get_object_or_404(Document, pk=doc_id)
    data = body(request)
    target_id = data.get('target_id')
    if type(target_id) is not int or target_id == doc.pk:
        raise ValueError('请选择另一份资料建立关联')
    target = get_object_or_404(Document, pk=target_id)
    reason = data.get('reason') or '手动关联的学习资料'
    if not isinstance(reason, str) or len(reason) > 255:
        raise ValueError('关联说明最多 255 字符')
    KnowledgeLink.objects.get_or_create(source=doc, target=target, link_type='related', defaults={'reason': reason})
    return JsonResponse({'success': True})


@require_POST
@guarded
def api_context(request, doc_id):
    doc = get_object_or_404(Document, pk=doc_id)
    data = body(request)
    context, source_url, cues = data.get('context', ''), data.get('source_url', ''), data.get('cues', [])
    if not isinstance(context, str) or len(context) > 3000:
        raise ValueError('阅读情境最多 3000 字符')
    if not isinstance(source_url, str) or len(source_url) > 1000 or (source_url and not re.match(r'^https?://[^\s]+$', source_url)):
        raise ValueError('请输入完整的 HTTP(S) 来源链接')
    if isinstance(cues, str):
        cues = re.split(r'[,，;；\n]+', cues)
    if not isinstance(cues, list) or len(cues) > 20 or any(not isinstance(c, str) or len(c) > 100 for c in cues):
        raise ValueError('最多填写 20 个线索，每个 100 字以内')
    trace, _ = MemoryTrace.objects.get_or_create(document=doc, defaults={
        'kind': 'paper' if doc.file_type.lower() == 'pdf' else 'concept',
        'encountered_at': timezone.now().date(),
        'fingerprint': hashlib.sha256(f'document:{doc.pk}'.encode()).hexdigest(),
    })
    trace.context, trace.source_url = context, source_url
    trace.cues = list(dict.fromkeys(c.strip() for c in cues if c.strip()))
    trace.save(update_fields=['context', 'source_url', 'cues'])
    return JsonResponse({'success': True})


@require_POST
@guarded
def api_learn(request, doc_id):
    doc = get_object_or_404(Document, pk=doc_id)
    data = body(request)
    kind = 'paper' if doc.file_type.lower() == 'pdf' and doc.file else 'study'
    if kind == 'paper':
        from .brain_views import _paper_trace
        PaperStudy.objects.get_or_create(document=doc)
        _paper_trace(doc)
    task = brain_team.create_task(kind, {'document_ids': [doc.pk], 'goal': data.get('goal', ''),
                                       'provider': data.get('provider')})
    return JsonResponse({'success': True, 'task': brain_team.task_data(task, False)})


@require_POST
@guarded
def api_note(request):
    data = body(request)
    source_id = data.get('source_document_id')
    source = get_object_or_404(Document, pk=source_id) if type(source_id) is int else None
    with transaction.atomic():
        trace, created = brain_memory.capture(data)
        if source and source.pk != trace.document_id:
            KnowledgeLink.objects.get_or_create(source=source, target=trace.document, link_type='reference',
                                               defaults={'reason': '阅读这份资料时记录的笔记'})
    task = None
    if data.get('build_memory') is True:
        task = brain_team.create_task('encode', {'document_ids': [trace.document_id],
            'goal': '理解这份笔记的核心内容，并生成有原文依据的回忆题。', 'provider': data.get('provider')})
    return JsonResponse({'success': True, 'document_id': trace.document_id, 'created': created,
                         'task': brain_team.task_data(task, False) if task else None})
