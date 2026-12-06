"""Generate readable reports directly from measured JSON artifacts."""
import json
import os
import re
from collections import Counter
from pathlib import Path

from .dataset import dataset_hashes, read_jsonl, validate_dataset, write_json, write_jsonl
from .metrics import percentile


def pct(value):
    return '未测量' if value is None else f'{value * 100:.2f}%'


def number(value):
    return '未测量' if value is None else f'{value:.2f}'


def link(title, target, parent):
    return f'[{title}]({os.path.relpath(target, parent)})'


def load_optional(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def refusal_audit(row):
    """Flag judge disagreements for review; never rewrite the model's recorded labels."""
    result = row.get('result', {})
    answer = result.get('content', '')
    fixed = (result.get('metadata', {}).get('status') == 'insufficient_evidence'
             and answer == '现有资料不足以给出有依据的回答。请补充相关文档，或缩小问题范围后重试。')
    plain = re.sub(r'\[\[?\d+\]\]?\([^)]*\)', '', answer)
    pattern = (r'(?:资料|材料|文档|信息|证据).{0,16}(?:不足|缺失|缺少|未提供|没有提供|未包含|不包含|未找到|没有找到)'
               r'|(?:无法|不能|未能).{0,12}(?:回答|引用|确认|给出)')
    explicit = fixed or bool(re.search(pattern, plain, re.S))
    judge = row.get('judge')
    flagged = bool(judge and judge['refused'] and not explicit)
    missed_fixed = bool(judge and fixed and not judge['refused'])
    return {'fixed_insufficient_response': fixed, 'explicit_refusal_rule_match': explicit,
            'judge_refusal_without_rule_match': flagged,
            'fixed_refusal_not_recognized_by_judge': missed_fixed,
            'requires_review': flagged or missed_fixed}


def model_section(output, dataset=None, parent=None):
    availability = load_optional(output / 'availability.json')
    planning = load_optional(output / 'planning_summary.json')
    generation = load_optional(output / 'generation_summary.json')
    lines = ['## 真实模型实验状态', '']
    if not availability:
        lines += ['尚未运行真实模型连接检查，回答质量与规划指标均未测量。', '']
    elif availability['status'] != 'available':
        lines += [f"真实探测时间：{availability['checked_at']}。提供商 `{availability['provider']}`，模型 `{availability['model']}`。",
                  f"接口返回 HTTP {availability.get('http_status')}，错误类型 `{availability.get('error_code')}`。",
                  '**真实模型回答、评分和自然语言规划实验被认证问题阻塞；这些指标为空，不是零，也不是通过。**', '',
                  '| 实验 | 状态 |', '| --- | --- |',
                  '| 回答正确率、支持率、拒答率 | 未测量 |',
                  '| 自然语言规划完全匹配率 | 未测量 |',
                  '| 完整 RAG / 去改写 / 去核验 / 去重生成 | 执行入口已实现，本轮未获得有效模型结果 |',
                  '| 端到端任务成功率 | 本轮不提供；规划匹配也不能替代此指标 |', '']
    else:
        lines += [f"连接成功：`{availability['provider']}` / `{availability['model']}`。",
                  f"本轮连接探测时间：{availability['checked_at']}。", '']
        if planning and planning.get('status') == 'completed':
            lines += [f"规划实测 {planning['cases_attempted']} 条测试任务；有效计划率 {pct(planning['valid_plan_rate'])}，"
                      f"期望流程完全匹配率 {pct(planning['exact_workflow_match_rate'])}。这是规划指标，不含执行与回答质量。", '']
            lines += ['| 规划指标 | 实测结果 |', '| --- | ---: |',
                      f"| 能力集合匹配率 | {pct(planning['task_set_correct_rate'])} |",
                      f"| 必填参数匹配率 | {pct(planning['required_parameters_correct_rate'])} |",
                      f"| 依赖匹配率 | {pct(planning['dependencies_correct_rate'])} |",
                      f"| 完整期望流程匹配率 | {pct(planning['exact_workflow_match_rate'])} |",
                      f"| 规划请求 P50 / P95 | {number(planning['latency_p50_ms'])} / {number(planning['latency_p95_ms'])} ms |", '']
            rows_path = output / 'planning_rows.jsonl'
            if rows_path.exists():
                plan_rows = read_jsonl(rows_path)
                for category in ('single', 'multi_step'):
                    selected = [r for r in plan_rows if r['category'] == category]
                    matched = sum(r['scores']['exact_workflow_match'] for r in selected)
                    lines.append(f"- {category}：{matched}/{len(selected)} 条完全匹配。")
                lines += ['', '参数正确率与依赖正确率以全部任务为分母，能力集合不匹配的任务也计为不匹配。'
                          '评分采用标注的期望流程，合法但与标注不同的规划也可能未匹配；这些指标不等于业务端到端成功率。', '']
                if dataset:
                    expected = {r['id']: r for r in read_jsonl(dataset / 'agent.jsonl')}
                    failed = [r for r in plan_rows if not r['scores']['exact_workflow_match']]
                    lines += ['规划失败样本（按结果记录顺序列出，未据此调整本轮提示词或金标准）：', '']
                    for row in failed[:3]:
                        case = expected[row['case_id']]
                        actual = [{k: s[k] for k in ('task', 'options', 'depends_on')} for s in row.get('actual_plan', [])]
                        lines += [f"- `{row['case_id']}`：{case['prompt']}",
                                  '  期望：`' + json.dumps(case['expected_steps'], ensure_ascii=False) + '`',
                                  '  实际：`' + json.dumps(actual, ensure_ascii=False) + '`', '']
        if generation and generation.get('status') == 'completed':
            generation_rows = read_jsonl(output / 'generation_rows.jsonl')
            if dataset:
                by_id = {r['id']: r for r in read_jsonl(dataset / 'rag.jsonl')}
                ids = generation['selected_case_ids']
                positive = sum(by_id[i]['answerable'] for i in ids)
                lines += [f"RAG 分层抽取 {len(ids)} 条测试题（可答 {positive} 条、不可答 {len(ids) - positive} 条），"
                          '每题运行四个方案，共 ' + str(len(generation_rows)) + ' 次流程评测。'
                          '每个模型配置仅运行一次，是小样本探索实验。', '']
            lines += ['| RAG 方案 | 实测条数 | 评分覆盖率 | 可答题被Judge判正确 | 可答题被Judge标为拒答 | 不可答题被Judge标为拒答 |',
                      '| --- | ---: | ---: | ---: | ---: | ---: |']
            for name, stats in generation['variants'].items():
                lines.append(f"| {name} | {stats['cases_attempted']} | {pct(stats['judge_coverage'])} | "
                             f"{pct(stats['judged_answerable_correct_rate'])} | {pct(stats['judged_answerable_false_refusal_rate'])} | "
                             f"{pct(stats['judged_unanswerable_refusal_rate'])} |")
            lines += ['', '同时列出可答与不可答问题的评分计数，避免只看可答题的比例：', '',
                      '| 方案 | 全部题被Judge判正确 | 可答题被Judge判正确 | 不可答题被Judge判正确 |',
                      '| --- | ---: | ---: | ---: |']
            for name in generation['variants']:
                selected = [r for r in generation_rows if r['variant'] == name and r['judge'] is not None]
                positives = [r for r in selected if r['answerable']]
                negatives = [r for r in selected if not r['answerable']]
                lines.append(f"| {name} | {sum(r['judge']['correct'] for r in selected)}/{len(selected)} | "
                             f"{sum(r['judge']['correct'] for r in positives)}/{len(positives)} | "
                             f"{sum(r['judge']['correct'] for r in negatives)}/{len(negatives)} |")
            lines += ['', '| RAG 方案 | 流程返回数 | 完成评分数 | 非拒答支持率（已评分） | RAG流程P50/P95秒 | 模型调用数（含评分） | 已报告输入/输出Token |',
                      '| --- | ---: | ---: | ---: | --- | ---: | --- |']
            for name, stats in generation['variants'].items():
                selected = [r for r in generation_rows if r['variant'] == name]
                times = [next((e['elapsed_ms'] for e in r['events'] if e['stage'] == 'evaluation.judge' and e['status'] == 'started'),
                              r['metrics']['elapsed_ms']) / 1000 for r in selected if r['status'] == 'completed']
                lines.append(f"| {name} | {stats['completed']} | {stats['judged']} | {pct(stats['judged_answered_supported_rate'])} | "
                             f"{number(percentile(times, 0.5))}/{number(percentile(times, 0.95))} | "
                             f"{stats['model_calls']} | {stats['reported_prompt_tokens']}/{stats['reported_completion_tokens']} |")
            lines += ['', 'RAG流程耗时截止独立评分开始前，包含检索、生成、流程内核验和可能的重生成；'
                      '只汇总成功返回内容的流程，不包含线程池排队。调用数和Token包含独立评分，不能直接视为产品单次调用成本。'
                      'Token只累计服务端实际报告的用量。', '',
                      f"生成模型：`{generation['model']}`；评分模型：`{generation['judge_model']}`；"
                      f"同模型评分：{generation['same_model_judge']}。评分调用使用独立提示词，但尚未经过人工校准。", '',
                      '正确率和拒答率的分母是对应类别中已获得有效评分的样本；支持率只统计非拒答输出。'
                      '需结合评分覆盖率、流程错误数及实际样本量解读，不能以单次小样本实验宣称稳定提升。', '']
            lines += ['### 评分器的拒答判定审查', '',
                      '抽查发现，评分器有时把答非所问或引用了其他文档的回答标为 refused=true，'
                      '即使输出没有明确拒绝作答；也会漏掉程序固定的资料不足返回。因此上述列只表示评分模型的标签，暂不作为系统真实拒答率。'
                      '原始评分保持不变。下面另计程序固定的资料不足返回，并用明确拒答措辞规则标出待复核候选；'
                      '规则没有命中也不能证明模型判断错误，候选尚待人工复核。', '',
                      '| 方案 | Judge标拒答数（全样本） | 不可答题固定资料不足返回数 | 拒答判定待复核数（双向） |',
                      '| --- | ---: | ---: | ---: |']
            for name in generation['variants']:
                selected = [r for r in generation_rows if r['variant'] == name]
                judge_refused = sum(bool(r['judge'] and r['judge']['refused']) for r in selected)
                negative = [r for r in selected if not r['answerable']]
                fixed = sum(refusal_audit(r)['fixed_insufficient_response'] for r in negative)
                flagged = sum(refusal_audit(r)['requires_review'] for r in selected)
                lines.append(f'| {name} | {judge_refused} | {fixed}/{len(negative)} | {flagged} |')
            lines += ['', '固定资料不足返回属于可观察的程序行为，不涵盖全部自然语言拒答；待复核规则只用于审查，不覆盖原始标签。', '']
            errors = Counter(r.get('error_code', 'unknown') for r in generation_rows if r['status'] != 'completed')
            judge_errors = Counter(r.get('judge_error', 'unknown') for r in generation_rows if r['judge'] is None and r['status'] == 'completed')
            lines += [f"流程错误分类：{dict(errors)}；独立评分错误分类：{dict(judge_errors)}。", '']
            if dataset:
                failures = [r for r in generation_rows if r['variant'] == 'full' and r['judge'] is not None and not r['judge']['correct']]
                if failures:
                    lines += ['完整流程中的未正确回答样本：', '']
                    for row in failures[:3]:
                        case = by_id[row['case_id']]
                        answer = re.sub(r'\[\[?\d+\]\]?\([^)]*\)', '[来源]', row['result']['content'])
                        answer = answer.replace('\n', ' ')[:400]
                        lines += [f"- `{row['case_id']}`：{case['query']}",
                                  f"  回答：{answer}", f"  评分理由：{row['judge'].get('reason', '')}", '']
            if parent:
                lines += ['原始记录：' + link('规划逐题结果', output / 'planning_rows.jsonl', parent) + '、'
                          + link('RAG逐题结果', output / 'generation_rows.jsonl', parent) + '、'
                          + link('评分待复核候选', output / 'judge_review_queue.jsonl', parent) + '。', '']
    heading = '复现真实模型评测：' if availability and availability['status'] == 'available' else '恢复评测：在本地 `.env` 配置可用的模型接口，然后运行：'
    lines += [heading, '', '```bash',
              '.venv/bin/python scripts/evaluate.py live --live-phase planning --limit 100 --max-calls 70',
              '.venv/bin/python scripts/evaluate.py live --live-phase generation --limit 24 --max-calls 600',
              '.venv/bin/python scripts/evaluate.py report', '```',
              '', '仅连接检查可用 `--live-phase probe`；完整规划测试集可用 `--live-phase planning --limit 100`，'
              '实际会选取全部 68 条测试任务，开发任务不混入测试。模型评测默认最多两个并发请求，调用上限包含探测与评分。', '']
    return '\n'.join(lines)


def baseline_report(dataset, output, summary, validation, parent):
    baseline = summary['variants']['baseline']
    test, dev = baseline['splits']['test'], baseline['splits']['dev']
    agent_rows = read_jsonl(dataset / 'agent.jsonl')
    lines = ['# KnowledgeBase 评测基线报告', '',
             f"实验完成时间：{summary['created_at']}。数据集：`knowledge-course-v1`。", '',
             '**本报告已有真实检索测量。生成与规划模型的可用性及未测指标见下方，不把回归测试当成模型效果。**', '',
             '## 数据集', '',
             f"语料为 {validation['documents']} 篇本地导入的 AI 课程文档、{validation['chunks']} 个原有文档块；两篇手工测试文档已排除。",
             f"RAG 共 {validation['rag_cases']} 条，开发 60 条、测试 240 条；其中测试可答 {test['answerable_cases']} 条、"
             f"不可答 {test['cases'] - test['answerable_cases']} 条。",
             f"Agent 任务共 {validation['agent_cases']} 条，开发/测试为 {dict(Counter(c['split'] for c in agent_rows))}。", '',
             '| RAG 类别 | 全量条数 | 测试条数 |', '| --- | ---: | ---: |']
    for category, count in validation['rag_categories'].items():
        lines.append(f"| {category} | {count} | {baseline['test_categories'][category]['cases']} |")
    lines += ['', '**标注来源**：问题和期望计划由 LLM 辅助合成，参考答案从课程原文抽取或组合；人工复核 0 条。',
              f"90 个问答种子对应 {validation['unique_evidence_spans']} 个唯一证据跨度，改写对及双文档样本复用证据。",
              '不能把 300 条当成 300 个独立事实，也不能把这些分数称为经过人工认可的通用准确率。',
              '参考答案以当前文档为依据；课程材料本身可能存在错误，尚未做独立教材事实核查。', '',
              '按文档划分开发/测试；同源问题保持同侧，双文档综合的两个来源也处于同一划分。'
              '全量语料都在检索索引中，测试问题和标注不用于调参。', '',
              '## 当前检索基线', '',
              '固定当前生产逻辑：中文二元组 + 英文词项、BM25 类词频排序、标题权重 3、标签权重 2、覆盖度乘权、500/80 字符分块。',
              f"快照评分器与真实 `SearchService` 的全部 {summary['production_parity']['matched']}/{summary['production_parity']['queries']} 个问题前 30 块及分数匹配。", '',
              '| 指标 | 开发集 | 测试集 |', '| --- | ---: | ---: |']
    for label, key in [('证据 Recall@1', 'evidence_recall_at_1'), ('证据 Recall@5', 'evidence_recall_at_5'),
                       ('证据 Recall@10', 'evidence_recall_at_10'), ('全部证据命中率@5', 'all_evidence_at_5'),
                       ('文档 Recall@5', 'document_recall_at_5'), ('固定2500字符预算的证据召回', 'evidence_recall_at_2500_chars')]:
        lines.append(f'| {label} | {pct(dev[key])} | {pct(test[key])} |')
    lines += [f"| MRR@10 | {dev['mrr_at_10']:.4f} | {test['mrr_at_10']:.4f} |", '',
              '**分母说明**：证据指标只对可答问题取均值。每条证据至少 90% 字符跨度被返回块的并集覆盖才算命中；'
              '双文档题分别计两份证据，全部证据命中率必须同时找到两份。', '',
              '| 测试问题类别 | 证据 Recall@5 | 全部证据命中率@5 |', '| --- | ---: | ---: |']
    for category in ('literal', 'paraphrase', 'multi_document'):
        stats = baseline['test_categories'][category]
        lines.append(f"| {category} | {pct(stats['evidence_recall_at_5'])} | {pct(stats['all_evidence_at_5'])} |")
    lines += ['', f"文档召回为 {pct(test['document_recall_at_5'])}，证据召回为 {pct(test['evidence_recall_at_5'])}；"
              '这表明“找对文档”与“找出支持答案的片段”有明显差距。',
              f"双文档题的全部证据命中率只有 {pct(baseline['test_categories']['multi_document']['all_evidence_at_5'])}，"
              '是本轮优先分析的失败类型。', '',
              '## 延迟测量范围', '',
              f"预加载语料后的检索计算，测试集 P50={number(test['latency_p50_ms'])}ms，P95={number(test['latency_p95_ms'])}ms。",
              f"另行实测真实 ORM 检索：300 个问题的 P50={number(summary['production_parity']['latency_p50_ms'])}ms，"
              f"P95={number(summary['production_parity']['latency_p95_ms'])}ms。",
              f"预加载方案重复 {summary['timing_repeats']} 次、交错打乱执行顺序；每题先取耗时中位数。"
              'ORM 检索仅另测一轮，包含查询和结果定位。两组延迟没有相同的测量边界，不直接比较。',
              '这些都是本机小规模、单进程检索测量，不是 LLM 回答延迟，也不是并发吞吐量。', '',
              model_section(output, dataset, parent),
              '## 实验环境与原始材料', '',
              f"Python {summary['environment']['python']}；{summary['environment']['os']} / {summary['environment']['architecture']}；"
              f"包版本 {summary['environment']['packages']}。", '',
              '- ' + link('课程语料快照', dataset / 'corpus.jsonl', parent),
              '- ' + link('RAG 评测集', dataset / 'rag.jsonl', parent),
              '- ' + link('Agent 评测集', dataset / 'agent.jsonl', parent),
              '- ' + link('数据哈希与标注限制', dataset / 'manifest.json', parent),
              '- ' + link('待人工复核队列', dataset / 'review_queue.jsonl', parent),
              '- ' + link('逐题、逐方案的原始结果', output / 'retrieval_rows.jsonl', parent),
              '- ' + link('聚合结果与代码哈希', output / 'retrieval_summary.json', parent),
              '- ' + link('失败样本', output / 'retrieval_failures.jsonl', parent), '',
              '指标参考：[Stanford IR 教材](https://nlp.stanford.edu/IR-book/html/htmledition/evaluation-of-ranked-retrieval-results-1.html)、'
              '[Ragas 指标说明](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)。'
              '本项目的证据跨度评分为自定义规则指标，未声称执行了 Ragas 模型评分。', '']
    return '\n'.join(lines)


def ablation_report(dataset, output, summary, parent):
    variants = summary['variants']
    base = variants['baseline']['splits']['test']
    lines = ['# KnowledgeBase 检索消融实验', '',
             '八个方案在读取结果前固定，检索配置未根据测试结果修改。只移除单个组件的方案与分块参数研究分别解释。',
             '所有方案使用同一语料快照、同一测试问题、相同字符跨度金标准；准确性计算不调用模型。', '',
             '## 测试集结果', '',
             '| 方案 | 块数 | 证据Recall@5 | 全部证据@5 | MRR@10 | 2500字符预算召回 | 前5块平均字符量 |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    order = ['baseline', 'no_title', 'no_tags', 'no_coverage', 'no_bigrams', 'no_overlap', 'chunks_250', 'chunks_1000']
    for name in order:
        v, x = variants[name], variants[name]['splits']['test']
        lines.append(f"| {name} | {v['indexed_chunks']} | {pct(x['evidence_recall_at_5'])} | {pct(x['all_evidence_at_5'])} | "
                     f"{x['mrr_at_10']:.4f} | {pct(x['evidence_recall_at_2500_chars'])} | {x['top5_characters']:.0f} |")
    lines += ['', '## 结果解释', '',
              f"1. **中文二元组贡献明确**：关闭后证据 Recall@5 从 {pct(base['evidence_recall_at_5'])} 降至 "
              f"{pct(variants['no_bigrams']['splits']['test']['evidence_recall_at_5'])}。当前连续中文提问依赖该切分方式。", '',
              f"2. **较大的块增加取证范围，也增加上下文占用**：1000/160 分块将前五块召回提升至 "
              f"{pct(variants['chunks_1000']['splits']['test']['evidence_recall_at_5'])}，"
              f"但固定 2500 字符预算时为 {pct(variants['chunks_1000']['splits']['test']['evidence_recall_at_2500_chars'])}，"
              f"低于基线 {pct(base['evidence_recall_at_2500_chars'])}。因此没有据此直接修改生产分块。", '',
              f"3. **标题加权在综合题中存在取舍**：移除标题权重后总体 Recall@5 为 "
              f"{pct(variants['no_title']['splits']['test']['evidence_recall_at_5'])}；"
              f"双文档题全部证据命中率由 {pct(variants['baseline']['test_categories']['multi_document']['all_evidence_at_5'])} "
              f"变为 {pct(variants['no_title']['test_categories']['multi_document']['all_evidence_at_5'])}。"
              '这是当前数据上的观察，尚未证明关闭标题权重在其他数据上更好。', '',
              '4. **标签与覆盖度乘权没有表现出稳定正收益**：下面的单文档配对区间跨零。'
              '应扩充标注并在开发集验证权重，而不是将每个现有组件都描述为有效优化。', '',
              '## 单文档配对差值与不确定性', '',
              '仅使用测试集中的直接/改写题，按 24 个文档聚类进行 1000 次 bootstrap。'
              '以下是相对基线的证据 Recall@5 差值，单位为百分点；双文档题不纳入该区间。'
              '多个方案的区间为探索性结果，未进行多重比较校正。', '',
              '| 方案 | 差值（百分点） | 95%区间（百分点） |', '| --- | ---: | --- |']
    for name in order[1:]:
        ci = variants[name]['test_single_document_paired_delta']
        lines.append(f"| {name} | {ci['delta'] * 100:+.2f} | [{ci['lower_95'] * 100:+.2f}, {ci['upper_95'] * 100:+.2f}] |")
    lines += ['', '## 代表性失败样本', '']
    failures = [r for r in read_jsonl(output / 'retrieval_failures.jsonl') if r['variant'] == 'baseline']
    by_doc = {d['id']: d['title'] for d in read_jsonl(dataset / 'corpus.jsonl')}
    # Choose failures spanning categories; do not select them as successful showcases.
    chosen = [next((r for r in failures if r['category'] == kind), None)
              for kind in ('literal', 'paraphrase', 'multi_document')]
    for row in [r for r in chosen if r]:
        titles = [by_doc[h['document_id']] for h in row['hits'][:5]]
        gold = sorted({by_doc[e['document_id']] for e in row['gold_evidence']})
        lines += [f"- `{row['case_id']}`：{row['query']}",
                  f"  正确来源：{'、'.join(gold)}；前五块来源：{'、'.join(titles)}；证据召回 {pct(row['scores']['evidence_recall_at_5'])}。", '']
    lines += [f"基线有 {len(failures)} 条可答测试问题未在前五块中找齐全部证据。完整列表见 "
              + link('失败样本 JSONL', output / 'retrieval_failures.jsonl', parent) + '。', '',
              '## 适合写入项目说明的结论', '',
              f"> 构建基于30篇课程文档的300条RAG评测样本及100条调度任务，完成8组检索方案、3轮本地测量；"
              f"在192条可答测试问题上，现有检索的证据Recall@5为{pct(base['evidence_recall_at_5'])}。"
              f"分块实验揭示召回与上下文预算的取舍，使用配对文档bootstrap分析组件贡献。", '',
              '附带限制必须能在面试中说明：问题由Agent编写、未完成人工校准、语料规模较小。'
              '检索召回、规划匹配和回答质量分别以对应实验为依据。模型侧结果见 '
              + link('真实模型评测报告', Path(__file__).resolve().parent.parent / 'docs/evaluation_live.md', parent) + '。', '',
              '## 下一轮实验', '',
              '优先补充跨文档问题的人工作证据标注，比较按文档分配候选配额、查询分解等方法；'
              '再在固定上下文预算下比较混合检索与重排。新方案应使用开发集选择参数，并为最终复测保留新的测试问题。', '',
              '## 复现命令', '', '```bash',
              '.venv/bin/python scripts/evaluate.py validate',
              '.venv/bin/python scripts/evaluate.py retrieval --repeats 3',
              '.venv/bin/python scripts/evaluate.py report', '```', '']
    return '\n'.join(lines)


def generate_report(dataset, output):
    dataset, output = Path(dataset), Path(output)
    validation = validate_dataset(dataset)
    summary = json.loads((output / 'retrieval_summary.json').read_text(encoding='utf-8'))
    if summary['dataset_validation'] != validation or summary.get('dataset_hashes') != dataset_hashes(dataset):
        raise ValueError('The measured dataset differs from the current validated dataset')
    for name in ('planning_summary.json', 'generation_summary.json'):
        live = load_optional(output / name)
        if live and live.get('dataset_hashes') != dataset_hashes(dataset):
            raise ValueError('Live results refer to a different or unversioned dataset: ' + name)
    generation = load_optional(output / 'generation_summary.json')
    if generation and generation.get('status') == 'completed':
        rows = read_jsonl(output / 'generation_rows.jsonl')
        by_id = {r['id']: r for r in read_jsonl(dataset / 'rag.jsonl')}
        review = []
        for row in rows:
            audit = refusal_audit(row)
            if audit['requires_review']:
                review.append({'case_id': row['case_id'], 'variant': row['variant'],
                               'query': by_id[row['case_id']]['query'], 'answerable': row['answerable'],
                               'answer': row.get('result', {}).get('content'), 'original_judge': row['judge'],
                               'audit': audit, 'human_verdict': None, 'human_notes': ''})
        write_jsonl(output / 'judge_review_queue.jsonl', review)
        write_json(output / 'judge_audit.json', {'status': 'review_required' if review else 'no_rule_disagreements',
                                                'rule_flagged_cases': len(review), 'human_reviewed': 0,
                                                'original_labels_overridden': False})
    docs = Path(__file__).resolve().parent.parent / 'docs'
    docs.mkdir(exist_ok=True)
    baseline = docs / 'evaluation_baseline.md'
    ablation = docs / 'evaluation_ablation.md'
    live_report = docs / 'evaluation_live.md'
    baseline.write_text(baseline_report(dataset, output, summary, validation, docs), encoding='utf-8')
    ablation.write_text(ablation_report(dataset, output, summary, docs), encoding='utf-8')
    live_report.write_text('# KnowledgeBase 真实模型评测\n\n' + model_section(output, dataset, docs), encoding='utf-8')
    (output / 'report.md').write_text(
        baseline_report(dataset, output, summary, validation, output) + '\n---\n\n'
        + ablation_report(dataset, output, summary, output), encoding='utf-8')
    return str(output / 'report.md')
