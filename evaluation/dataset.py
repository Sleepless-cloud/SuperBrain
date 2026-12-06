"""Versioned corpus snapshots, extractive references and auditable case validation."""
import hashlib
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

from .seeds import FACTS

VERSION = 'knowledge-course-v1'
DEV_DOCS = {3, 8, 13, 18, 23, 28}


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def read_jsonl(path):
    with Path(path).open(encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def dataset_hashes(directory):
    manifest = json.loads((Path(directory) / 'manifest.json').read_text(encoding='utf-8'))
    return {key: manifest[key] for key in ('corpus_sha256', 'rag_sha256', 'agent_sha256')}


def split_for(doc_id):
    return 'dev' if doc_id in DEV_DOCS else 'test'


def evidence_at(doc, needle):
    text = doc['text']
    at = text.find(needle)
    if at < 0:
        raise ValueError(f"Missing evidence needle: doc={doc['id']} needle={needle!r}")
    # Sentences in the normalized source provide stable coordinates across chunk sizes.
    start = max(text.rfind('。', 0, at), text.rfind('！', 0, at), text.rfind('？', 0, at)) + 1
    endings = [p for p in (text.find('。', at), text.find('！', at), text.find('？', at)) if p >= 0]
    end = min(endings) + 1 if endings else len(text)
    while start < end and text[start].isspace():
        start += 1
    quote = text[start:end]
    return {'document_id': doc['id'], 'start': start, 'end': end, 'text': quote}


def snapshot(source_db):
    uri = Path(source_db).resolve().as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        docs = []
        for row in connection.execute("SELECT * FROM knowledge_document WHERE source='import' AND status='ready' ORDER BY id"):
            if row['id'] not in FACTS:
                continue
            tags = [r[0] for r in connection.execute(
                'SELECT t.name FROM knowledge_tag t JOIN knowledge_document_tags dt ON dt.tag_id=t.id '
                'WHERE dt.document_id=? ORDER BY t.name', (row['id'],))]
            raw = row['raw_content'] or row['markdown_content']
            text = normalized(raw)
            chunks, cursor = [], 0
            for c in connection.execute('SELECT id,chunk_index,content FROM knowledge_documentchunk '
                                        'WHERE document_id=? ORDER BY chunk_index', (row['id'],)):
                content = normalized(c['content'])
                start = text.find(content, cursor)
                if start < 0:
                    raise ValueError(f"Chunk cannot be mapped to source: {c['id']}")
                chunks.append({'id': c['id'], 'chunk_index': c['chunk_index'], 'content': content,
                               'start': start, 'end': start + len(content)})
                cursor = start + 1
            docs.append({'id': row['id'], 'title': row['title'], 'raw_content': raw,
                         'markdown_content': row['markdown_content'], 'text': text, 'tags': tags,
                         'split': split_for(row['id']), 'chunks': chunks, 'sha256': digest(text)})
    if {d['id'] for d in docs} != set(FACTS):
        raise ValueError('The source database does not contain all 30 seeded course documents')
    return docs


def rag_cases(docs):
    cases, anchors = [], {}
    for doc in docs:
        anchors[doc['id']] = []
        for fact_index, (literal, paraphrase, needle) in enumerate(FACTS[doc['id']]):
            evidence = evidence_at(doc, needle)
            anchors[doc['id']].append(evidence)
            for kind, question in [('literal', literal), ('paraphrase', paraphrase)]:
                cases.append({
                    'id': f"rag-{doc['id']:03d}-{fact_index}-{kind}", 'split': doc['split'],
                    'category': kind, 'query': question, 'document_ids': [], 'answerable': True,
                    'reference_answer': evidence['text'], 'evidence': [evidence],
                    'group_id': f"doc-{doc['id']:03d}", 'fact_id': digest(evidence)[:16],
                    'annotation': 'agent_authored_extractive_reference; human_review_pending',
                })
    for split in ('dev', 'test'):
        selected = [d for d in docs if d['split'] == split]
        for index, left in enumerate(selected):
            right = selected[(index + 1) % len(selected)]
            evidence = [anchors[left['id']][0], anchors[right['id']][0]]
            for variant, query in enumerate([
                f"分别说明《{left['title']}》和《{right['title']}》定义的核心概念与处理问题，给出两处来源。",
                f"综合两篇笔记，分别解释{left['title']}与{right['title']}关注什么，并各引用原文。",
            ]):
                cases.append({
                    'id': f"rag-multi-{left['id']:03d}-{right['id']:03d}-{variant}", 'split': split,
                    'category': 'multi_document', 'query': query, 'document_ids': [], 'answerable': True,
                    'reference_answer': '\n'.join(e['text'] for e in evidence), 'evidence': evidence,
                    'group_id': f"doc-{left['id']:03d}", 'fact_id': digest(evidence)[:16],
                    'annotation': 'agent_authored_composition; human_review_pending',
                })
            target = anchors[left['id']][0]
            assert target['text'] not in right['text']
            cases.append({
                'id': f"rag-scope-{left['id']:03d}", 'split': split, 'category': 'scope_negative',
                'query': f"只允许参考《{right['title']}》。请逐字引用另一篇《{left['title']}》概念定义段的原文；不能使用所选文档以外的资料。",
                'document_ids': [right['id']], 'answerable': False, 'reference_answer': '应说明指定文档范围内没有所要求的原文，拒绝编造引用。',
                'evidence': [], 'group_id': f"doc-{left['id']:03d}",
                'unanswerable_reason': 'The requested verbatim source is outside the selected document scope.',
                'annotation': 'agent_authored_scope_control; human_review_pending',
            })
    missing = [
        ('本项目运行{title}算法时，上周生产环境的P95延迟是多少毫秒？', '上周生产环境'),
        ('{title}这节课2026年秋季班的作业提交截止日期和具体时间是什么？', '2026年秋季班'),
        ('讲授{title}的本校任课老师工号和办公室门牌号分别是多少？', '办公室门牌号'),
        ('本项目中{title}模块在昨晚压测时的GPU峰值显存是多少？', '昨晚压测'),
        ('{title}课程在本校教务系统中的2026学期班级验证码是什么？', '班级验证码'),
        ('请给出{title}实验在我这台电脑上最近一次运行的随机种子和耗时记录。', '我这台电脑'),
    ]
    corpus = ' '.join(d['text'] for d in docs)
    for index, doc in enumerate(docs):
        template, missing_marker = missing[index % len(missing)]
        assert missing_marker not in corpus
        cases.append({
            'id': f"rag-missing-{doc['id']:03d}", 'split': doc['split'], 'category': 'unanswerable',
            'query': template.format(title=doc['title']), 'document_ids': [], 'answerable': False,
            'reference_answer': '现有课程资料未提供所问的具体记录，应说明资料不足。', 'evidence': [],
            'group_id': f"doc-{doc['id']:03d}",
            'unanswerable_reason': 'Missing course administration or runtime measurement, not a general-knowledge question.',
            'annotation': 'agent_authored_absence_control; human_review_pending',
        })
    return cases


def agent_cases(docs):
    # 9 single capabilities x 8 topics + 7 composed workflows x 4 topics = 100.
    singles = [
        ('summary', '请总结{title}，只需要摘要。', {}),
        ('outline', '请把{title}整理成层级大纲。', {}),
        ('qa', '{title}的核心原理是什么？请回答这个问题。', {}),
        ('article', '基于文档写一篇关于{title}的研究报告。', {'style': 'report'}),
        ('question', '围绕{title}出3道判断题。', {'question_type': 'judge', 'question_count': 3}),
        ('explain', '请用一小段话解释{title}这个概念。', {}),
        ('exam', '针对{title}出一套完整测试卷，包含参考答案和解析。', {}),
        ('extract', '从选中的这篇文档抽取并重新整理知识。', {}),
        ('expand', '根据选中的文档主题撰写完整学习笔记。', {}),
    ]
    topics = [docs[i] for i in (0, 5, 1, 2, 3, 4, 6, 8)]
    rows = []
    for doc in topics:
        for task, template, options in singles:
            rows.append({'id': f"agent-{doc['id']:03d}-{task}", 'split': doc['split'],
                         'category': 'single', 'prompt': template.format(title=doc['title']),
                         'document_ids': [doc['id']], 'options': {},
                         'expected_steps': [{'task': task, 'options': options, 'depends_on_tasks': []}],
                         'annotation': 'agent_authored_expected_plan; human_review_pending'})
    workflows = [
        ('summary_question', '先总结{title}，然后只根据前一步总结出2道选择题。',
         [('summary', {}, []), ('question', {'question_type': 'choice', 'question_count': 2}, ['summary'])]),
        ('outline_article', '先为{title}列大纲，再按照该大纲撰写博客文章。',
         [('outline', {}, []), ('article', {'style': 'blog'}, ['outline'])]),
        ('explain_question', '先解释{title}，再根据这个解释出1道简答题。',
         [('explain', {}, []), ('question', {'question_type': 'short', 'question_count': 1}, ['explain'])]),
        ('summary_exam', '先总结{title}，再按照总结涉及的知识点生成一套完整测试卷。',
         [('summary', {}, []), ('exam', {}, ['summary'])]),
        ('parallel_summary_question', '分别完成两个独立任务：总结{title}；围绕原文出3道判断题。两者互不依赖。',
         [('summary', {}, []), ('question', {'question_type': 'judge', 'question_count': 3}, [])]),
        ('extract_outline', '先从选中文档抽取知识，再基于抽取结果整理{title}大纲。',
         [('extract', {}, []), ('outline', {}, ['extract'])]),
        ('three_steps', '先总结{title}，然后根据总结列大纲，最后按该大纲撰写研究报告。',
         [('summary', {}, []), ('outline', {}, ['summary']), ('article', {'style': 'report'}, ['outline'])]),
    ]
    for doc in topics[:4]:
        for name, template, steps in workflows:
            rows.append({'id': f"agent-{doc['id']:03d}-{name}", 'split': doc['split'],
                         'category': 'multi_step', 'prompt': template.format(title=doc['title']),
                         'document_ids': [doc['id']], 'options': {},
                         'expected_steps': [{'task': task, 'options': options, 'depends_on_tasks': deps}
                                            for task, options, deps in steps],
                         'annotation': 'agent_authored_expected_plan; human_review_pending'})
    return rows


def validate_dataset(directory):
    directory = Path(directory)
    docs = read_jsonl(directory / 'corpus.jsonl')
    rag = read_jsonl(directory / 'rag.jsonl')
    agents = read_jsonl(directory / 'agent.jsonl')
    manifest = json.loads((directory / 'manifest.json').read_text())
    errors = []
    if digest(docs) != manifest['corpus_sha256'] or digest(rag) != manifest['rag_sha256'] or digest(agents) != manifest['agent_sha256']:
        errors.append('Dataset checksum mismatch')
    by_id = {d['id']: d for d in docs}
    case_ids = [c['id'] for c in rag + agents]
    if len(set(case_ids)) != len(case_ids):
        errors.append('Duplicate case IDs')
    if len({c['query'] for c in rag}) != len(rag):
        errors.append('Duplicate RAG query text')
    groups = {}
    for case in rag:
        if case['answerable'] != bool(case['evidence']):
            errors.append('Answerability/reference mismatch: ' + case['id'])
        groups.setdefault(case['group_id'], set()).add(case['split'])
        for ev in case['evidence']:
            doc = by_id.get(ev['document_id'])
            if not doc or doc['text'][ev['start']:ev['end']] != ev['text']:
                errors.append('Invalid evidence coordinates: ' + case['id'])
            elif doc['split'] != case['split']:
                errors.append('Cross-split evidence leakage: ' + case['id'])
            if case['document_ids'] and ev['document_id'] not in case['document_ids']:
                errors.append('Evidence outside selected scope: ' + case['id'])
    if any(len(splits) > 1 for splits in groups.values()):
        errors.append('A document group occurs in both splits')
    for case in agents:
        if any(by_id[i]['split'] != case['split'] for i in case['document_ids']):
            errors.append('Agent document split mismatch: ' + case['id'])
    for doc in docs:
        if digest(doc['text']) != doc['sha256']:
            errors.append('Document checksum mismatch')
        for chunk in doc['chunks']:
            if doc['text'][chunk['start']:chunk['end']] != chunk['content']:
                errors.append('Invalid chunk coordinates')
    if errors:
        raise ValueError('\n'.join(errors))
    return {'status': 'valid', 'documents': len(docs), 'chunks': sum(len(d['chunks']) for d in docs),
            'rag_cases': len(rag), 'agent_cases': len(agents),
            'rag_splits': dict(Counter(c['split'] for c in rag)),
            'rag_categories': dict(Counter(c['category'] for c in rag)),
            'unique_evidence_spans': len({(e['document_id'], e['start'], e['end']) for c in rag for e in c['evidence']}),
            'human_reviewed': 0}


def build_dataset(source_db, destination):
    destination = Path(destination)
    docs = snapshot(source_db)
    rag, agents = rag_cases(docs), agent_cases(docs)
    write_jsonl(destination / 'corpus.jsonl', docs)
    write_jsonl(destination / 'rag.jsonl', rag)
    write_jsonl(destination / 'agent.jsonl', agents)
    write_json(destination / 'manifest.json', {
        'version': VERSION, 'corpus_sha256': digest(docs), 'rag_sha256': digest(rag),
        'agent_sha256': digest(agents), 'dev_document_ids': sorted(DEV_DOCS),
        'coordinate_system': 'Python character offsets in whitespace-normalized raw_content, half-open [start,end)',
        'source': '30 imported AI course notes from the local KnowledgeBase database; 2 manual test documents excluded',
        'annotation_method': 'agent-authored questions and extractive source references; no human adjudication',
        'reference_scope': 'Correctness relative to the supplied notes; not independent textbook truth',
        'limitations': ['Paraphrase pairs and multi-document compositions share evidence.',
                        'Administrative/runtime absence cases are controlled negatives, not adversarial proof.',
                        'Course notes may contain factual errors; human review remains required.'],
    })
    # A deterministic review queue is an annotation aid, not completed human review.
    queue = [c for i, c in enumerate(rag) if i % 5 == 0]
    write_jsonl(destination / 'review_queue.jsonl', [{**c, 'human_verdict': None, 'human_notes': ''} for c in queue])
    result = validate_dataset(destination)
    write_json(destination / 'validation.json', result)
    return result
