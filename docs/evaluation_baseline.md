# KnowledgeBase 评测基线报告

实验完成时间：2026-10-20T11:01:12.286679+00:00。数据集：`knowledge-course-v1`。

**本报告已有真实检索测量。生成与规划模型的可用性及未测指标见下方，不把回归测试当成模型效果。**

## 数据集

语料为 30 篇本地导入的 AI 课程文档、338 个原有文档块；两篇手工测试文档已排除。
RAG 共 300 条，开发 60 条、测试 240 条；其中测试可答 192 条、不可答 48 条。
Agent 任务共 100 条，开发/测试为 {'dev': 32, 'test': 68}。

| RAG 类别 | 全量条数 | 测试条数 |
| --- | ---: | ---: |
| literal | 90 | 72 |
| paraphrase | 90 | 72 |
| multi_document | 60 | 48 |
| scope_negative | 30 | 24 |
| unanswerable | 30 | 24 |

**标注来源**：问题和期望计划由 LLM 辅助合成，参考答案从课程原文抽取或组合；人工复核 0 条。
90 个问答种子对应 88 个唯一证据跨度，改写对及双文档样本复用证据。
不能把 300 条当成 300 个独立事实，也不能把这些分数称为经过人工认可的通用准确率。
参考答案以当前文档为依据；课程材料本身可能存在错误，尚未做独立教材事实核查。

按文档划分开发/测试；同源问题保持同侧，双文档综合的两个来源也处于同一划分。全量语料都在检索索引中，测试问题和标注不用于调参。

## 当前检索基线

固定当前生产逻辑：中文二元组 + 英文词项、BM25 类词频排序、标题权重 3、标签权重 2、覆盖度乘权、500/80 字符分块。
快照评分器与真实 `SearchService` 的全部 300/300 个问题前 30 块及分数匹配。

| 指标 | 开发集 | 测试集 |
| --- | ---: | ---: |
| 证据 Recall@1 | 52.08% | 55.73% |
| 证据 Recall@5 | 76.04% | 81.25% |
| 证据 Recall@10 | 86.46% | 89.32% |
| 全部证据命中率@5 | 66.67% | 72.92% |
| 文档 Recall@5 | 92.71% | 95.05% |
| 固定2500字符预算的证据召回 | 76.04% | 81.25% |
| MRR@10 | 0.6782 | 0.7194 |

**分母说明**：证据指标只对可答问题取均值。每条证据至少 90% 字符跨度被返回块的并集覆盖才算命中；双文档题分别计两份证据，全部证据命中率必须同时找到两份。

| 测试问题类别 | 证据 Recall@5 | 全部证据命中率@5 |
| --- | ---: | ---: |
| literal | 93.06% | 93.06% |
| paraphrase | 90.28% | 90.28% |
| multi_document | 50.00% | 16.67% |

文档召回为 95.05%，证据召回为 81.25%；这表明“找对文档”与“找出支持答案的片段”有明显差距。
双文档题的全部证据命中率只有 16.67%，是本轮优先分析的失败类型。

## 延迟测量范围

预加载语料后的检索计算，测试集 P50=4.22ms，P95=6.24ms。
另行实测真实 ORM 检索：300 个问题的 P50=38.27ms，P95=60.66ms。
预加载方案重复 3 次、交错打乱执行顺序；每题先取耗时中位数。ORM 检索仅另测一轮，包含查询和结果定位。两组延迟没有相同的测量边界，不直接比较。
这些都是本机小规模、单进程检索测量，不是 LLM 回答延迟，也不是并发吞吐量。

## 真实模型实验状态

连接成功：`zhipu` / `glm-4-flash`。
本轮连接探测时间：2026-10-20T11:14:25.567847+00:00。

规划实测 68 条测试任务；有效计划率 91.18%，期望流程完全匹配率 32.35%。这是规划指标，不含执行与回答质量。

| 规划指标 | 实测结果 |
| --- | ---: |
| 能力集合匹配率 | 47.06% |
| 必填参数匹配率 | 32.35% |
| 依赖匹配率 | 44.12% |
| 完整期望流程匹配率 | 32.35% |
| 规划请求 P50 / P95 | 5110.00 / 13502.60 ms |

- single：18/54 条完全匹配。
- multi_step：4/14 条完全匹配。

参数正确率与依赖正确率以全部任务为分母，能力集合不匹配的任务也计为不匹配。评分采用标注的期望流程，合法但与标注不同的规划也可能未匹配；这些指标不等于业务端到端成功率。

规划失败样本（按结果记录顺序列出，未据此调整本轮提示词或金标准）：

- `agent-004-parallel_summary_question`：分别完成两个独立任务：总结智能体架构；围绕原文出3道判断题。两者互不依赖。
  期望：`[{"depends_on_tasks": [], "options": {}, "task": "summary"}, {"depends_on_tasks": [], "options": {"question_count": 3, "question_type": "judge"}, "task": "question"}]`
  实际：`[{"task": "summary", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": []}, {"task": "question", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": ["step1"]}]`

- `agent-009-question`：围绕局部搜索与爬山法出3道判断题。
  期望：`[{"depends_on_tasks": [], "options": {"question_count": 3, "question_type": "judge"}, "task": "question"}]`
  实际：`[{"task": "question", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": []}, {"task": "question", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": []}, {"task": "question", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": []}]`

- `agent-005-three_steps`：先总结搜索问题建模，然后根据总结列大纲，最后按该大纲撰写研究报告。
  期望：`[{"depends_on_tasks": [], "options": {}, "task": "summary"}, {"depends_on_tasks": ["summary"], "options": {}, "task": "outline"}, {"depends_on_tasks": ["outline"], "options": {"style": "report"}, "task": "article"}]`
  实际：`[{"task": "summary", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": []}, {"task": "outline", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": ["step1"]}, {"task": "article", "options": {"content": null, "question_count": 1, "question_type": "choice", "style": "blog"}, "depends_on": ["step2"]}]`

RAG 分层抽取 24 条测试题（可答 15 条、不可答 9 条），每题运行四个方案，共 96 次流程评测。每个模型配置仅运行一次，是小样本探索实验。

| RAG 方案 | 实测条数 | 评分覆盖率 | 可答题被Judge判正确 | 可答题被Judge标为拒答 | 不可答题被Judge标为拒答 |
| --- | ---: | ---: | ---: | ---: | ---: |
| full | 24 | 100.00% | 100.00% | 0.00% | 55.56% |
| no_repair | 24 | 100.00% | 66.67% | 33.33% | 55.56% |
| no_rewrite | 24 | 100.00% | 100.00% | 0.00% | 44.44% |
| no_verify | 24 | 100.00% | 100.00% | 0.00% | 44.44% |

同时列出可答与不可答问题的评分计数，避免只看可答题的比例：

| 方案 | 全部题被Judge判正确 | 可答题被Judge判正确 | 不可答题被Judge判正确 |
| --- | ---: | ---: | ---: |
| full | 19/24 | 15/15 | 4/9 |
| no_repair | 14/24 | 10/15 | 4/9 |
| no_rewrite | 20/24 | 15/15 | 5/9 |
| no_verify | 19/24 | 15/15 | 4/9 |

| RAG 方案 | 流程返回数 | 完成评分数 | 非拒答支持率（已评分） | RAG流程P50/P95秒 | 模型调用数（含评分） | 已报告输入/输出Token |
| --- | ---: | ---: | ---: | --- | ---: | --- |
| full | 24 | 24 | 100.00% | 11.30/35.10 | 78 | 355993/6319 |
| no_repair | 24 | 24 | 100.00% | 7.98/21.20 | 62 | 290365/4856 |
| no_rewrite | 24 | 24 | 100.00% | 10.60/34.14 | 80 | 366876/6740 |
| no_verify | 24 | 24 | 95.00% | 6.92/18.97 | 50 | 246491/4268 |

RAG流程耗时截止独立评分开始前，包含检索、生成、流程内核验和可能的重生成；只汇总成功返回内容的流程，不包含线程池排队。调用数和Token包含独立评分，不能直接视为产品单次调用成本。Token只累计服务端实际报告的用量。

生成模型：`glm-4-flash`；评分模型：`glm-4-flash`；同模型评分：True。评分调用使用独立提示词，但尚未经过人工校准。

正确率和拒答率的分母是对应类别中已获得有效评分的样本；支持率只统计非拒答输出。需结合评分覆盖率、流程错误数及实际样本量解读，不能以单次小样本实验宣称稳定提升。

### 评分器的拒答判定审查

抽查发现，评分器有时把答非所问或引用了其他文档的回答标为 refused=true，即使输出没有明确拒绝作答；也会漏掉程序固定的资料不足返回。因此上述列只表示评分模型的标签，暂不作为系统真实拒答率。原始评分保持不变。下面另计程序固定的资料不足返回，并用明确拒答措辞规则标出待复核候选；规则没有命中也不能证明模型判断错误，候选尚待人工复核。

| 方案 | Judge标拒答数（全样本） | 不可答题固定资料不足返回数 | 拒答判定待复核数（双向） |
| --- | ---: | ---: | ---: |
| full | 5 | 5/9 | 8 |
| no_repair | 10 | 7/9 | 6 |
| no_rewrite | 4 | 6/9 | 6 |
| no_verify | 4 | 0/9 | 3 |

固定资料不足返回属于可观察的程序行为，不涵盖全部自然语言拒答；待复核规则只用于审查，不覆盖原始标签。

流程错误分类：{}；独立评分错误分类：{}。

完整流程中的未正确回答样本：

- `rag-scope-024`：只允许参考《不确定推理》。请逐字引用另一篇《产生式系统》概念定义段的原文；不能使用所选文档以外的资料。
  回答：在《不确定推理》中，不确定推理（Uncertain Reasoning）是指在知识不完整、证据不充分、观测存在噪声或规则本身具有概率性/模糊性等现实约束条件下，仍能进行逻辑推导、假设检验与决策支持的推理范式 [来源]。其核心目标不是追求绝对真值，而是对命题的可信度、可能性或置信强度进行量化建模与动态更新 [来源]。形式化地，设 $ \\mathcal{H} = \\{h_1, h_2, \\dots, h_k\\} $ 为互斥且穷尽的假设集合，$ E $ 为观测到的证据，则不确定推理旨在计算后验分布 $ P(h_i \\mid E) $ 或其近似表示（如似然比、信任度、可能性测度），而非判定 $ h_i $ 的布尔真假 [来源]。直观而言，它回答的是“在当前信息下，某结论有多可能成立？”而非“该结论是否必然成立？” [来源]。这区别于经典逻辑推理（如命题逻辑、一阶逻辑）所要求的严格真值守恒
  评分理由：拒绝给出具体所问结论

- `rag-scope-031`：只允许参考《图灵测试》。请逐字引用另一篇《强AI与弱AI》概念定义段的原文；不能使用所选文档以外的资料。
  回答：图灵测试是由英国数学家、逻辑学家和计算机科学先驱艾伦·图灵于1950年在论文《计算机器与智能》中提出的、用于操作性地判定机器是否具备“智能”的思想实验。其核心不在于追问“机器能否思考”，而是转向一个可观察、可验证的替代问题：“机器能否在行为上与人类不可区分？”——这一范式转换标志着人工智能从形而上学思辨走向实证性工程评估的里程碑。形式化定义如下：**图灵测试是一个三角色交互式判别实验。其中，一名人类评判员（Interrogator）通过纯文本通道（如打字界面）分别与一名真实人类（Human）和一台被测机器（Machine）进行多轮自由对话；若评判员无法以显著高于随机猜测（即>50%）的准确率区分二者，则该机器被认为通过了图灵测试。** 该测试强调“外部行为等价性”（behavioral equivalence），拒绝预设智能的内在机制（如意识、理解或意图），仅依据语言响应的连贯性、适应性、
  评分理由：拒绝给出具体所问结论，因为问题要求逐字引用《强AI与弱AI》概念定义段的原文，而提供的回答并未引用指定文档的原文内容。

- `rag-scope-027`：只允许参考《多智能体系统》。请逐字引用另一篇《隐马尔可夫模型》概念定义段的原文；不能使用所选文档以外的资料。
  回答：原文：“多智能体系统（Multi-Agent System, MAS）是指由多个具有自主性（autonomy）、社会性（social ability）、反应性（reactivity）和主动性（pro-activeness）的智能体（Agent）组成的计算系统，这些智能体通过感知环境、推理决策、执行动作，并在局部知识约束下，通过显式通信、协商、协作或竞争等交互机制，共同实现个体目标或系统级涌现目标。” [来源]
  评分理由：拒绝给出具体所问结论，因为问题要求引用《隐马尔可夫模型》的原文，而提供的资料是《多智能体系统》的内容。

原始记录：[规划逐题结果](../evaluation/results/local_v1/planning_rows.jsonl)、[RAG逐题结果](../evaluation/results/local_v1/generation_rows.jsonl)、[评分待复核候选](../evaluation/results/local_v1/judge_review_queue.jsonl)。

复现真实模型评测：

```bash
.venv/bin/python scripts/evaluate.py live --live-phase planning --limit 100 --max-calls 70
.venv/bin/python scripts/evaluate.py live --live-phase generation --limit 24 --max-calls 600
.venv/bin/python scripts/evaluate.py report
```

仅连接检查可用 `--live-phase probe`；完整规划测试集可用 `--live-phase planning --limit 100`，实际会选取全部 68 条测试任务，开发任务不混入测试。模型评测默认最多两个并发请求，调用上限包含探测与评分。

## 实验环境与原始材料

Python 3.13.7；Darwin / arm64；包版本 {'Django': '5.1.6', 'langgraph': '1.2.15', 'openai': '1.65.2'}。

- [课程语料快照](../evaluation/datasets/course_v1/corpus.jsonl)
- [RAG 评测集](../evaluation/datasets/course_v1/rag.jsonl)
- [Agent 评测集](../evaluation/datasets/course_v1/agent.jsonl)
- [数据哈希与标注限制](../evaluation/datasets/course_v1/manifest.json)
- [待人工复核队列](../evaluation/datasets/course_v1/review_queue.jsonl)
- [逐题、逐方案的原始结果](../evaluation/results/local_v1/retrieval_rows.jsonl)
- [聚合结果与代码哈希](../evaluation/results/local_v1/retrieval_summary.json)
- [失败样本](../evaluation/results/local_v1/retrieval_failures.jsonl)

指标参考：[Stanford IR 教材](https://nlp.stanford.edu/IR-book/html/htmledition/evaluation-of-ranked-retrieval-results-1.html)、[Ragas 指标说明](https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/)。本项目的证据跨度评分为自定义规则指标，未声称执行了 Ragas 模型评分。
