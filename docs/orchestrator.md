# Agent 调度

内容生成页默认使用自然语言任务规划；「出题 / 解释 / 出卷」快捷选项直接指定任务，省去规划调用。
自动模式下，简短寒暄与模型身份问题直接建立 chat 单步计划，省去规划与检索调用。
例如选中一篇文档后输入「先总结哈希碰撞，再根据总结出三道选择题」，可得到多个步骤的结果。

## 执行链路

```mermaid
flowchart TD
    A[请求校验与固定文档范围] --> B{路由方式}
    B -->|指定任务或纯寒暄| C[生成单步计划]
    B -->|其他 auto 请求| D[模型生成 JSON 计划]
    D --> E[白名单、参数、步数与依赖校验]
    C --> F[依次执行已满足依赖的步骤]
    E --> F
    F --> G{任务类型}
    G -->|七类内容生成| H[RAG 检索、改写、生成、核验；无可用结果时模型回答]
    G -->|抽取或扩写| I[单文档模型服务]
    G -->|chat| N[直接回答；模型身份读取部署配置]
    H --> J[保存生成内容与引用快照]
    I --> J
    N --> J
    J --> K[保存步骤结果、耗时与模型调用记录]
    K --> L{还有步骤?}
    L -->|是| F
    L -->|否| M[返回完整或部分结果]
```

代码入口是 `apps/knowledge/services/orchestrator.py`。注册表包含十种能力：

| type | 功能 | 文档范围 |
| --- | --- | --- |
| chat | 直接对话、模型身份与通用问答 | 不检索知识库 |
| summary | 摘要 | 指定文档或全库 |
| outline | 大纲 | 指定文档或全库 |
| qa | 问答 | 指定文档或全库 |
| article | 文章 | 指定文档或全库 |
| question | 练习题 | 指定文档或全库 |
| explain | 概念解释 | 指定文档或全库 |
| exam | 测试卷 | 指定文档或全库 |
| extract | 知识抽取 | 必须指定一篇 |
| expand | 笔记扩写 | 必须指定一篇 |

抽取与扩写使用原有直接生成服务，不经过 RAG 核验；返回 `rag.status=not_grounded`，不应作为已核验证据使用。
智能分类、关联发现、思维导图和记忆卡片仍通过各自的服务接口运行。

## 对话与检索回退

应用支持 `mode=auto/chat/knowledge`。chat 不检索；knowledge 优先取证，缺乏可靠依据时允许模型回退；
auto 根据任务选择直接对话或知识库能力。知识库任务检索得到弱结果时可改写重检一次。
自动模式下，重检后没有结果，或最佳结果的查询覆盖度低于 0.2 时，
使用独立的无资料提示词调用模型回答，不向该调用提供弱相关检索片段。
任务中的前置生成结果仅用于衔接，不能作为已核实的文档事实。
用户询问特定文档的内容时，提示词要求说明缺少原文并请求补充，不凭模型知识伪造文档内容。

这类结果正常完成对应步骤，但不表示已经取证：

- 直接对话为 `rag.status=model_answer`，检索无可用结果后的回答为 `model_fallback`；均为 `verification=not_applicable`。
- `rag.fallback_reason` 为 `conversation`、`no_sources`、`weak_retrieval` 或 `verification_failed`。
- `citations=[]`，不会将检索片段保存为该回答的来源。
- 前端分别显示「直接对话」或「模型回答 · 未引用知识库」。

「你是什么模型」等身份问题从部署配置生成准确的模型名称与服务提供方，不让模型猜测。
该回答 `used_llm=false`，模型调用数为零，不伪造推理过程或 Token 用量。

有可用证据的回答继续执行原有引用核验；应用在重试失败后转为不含检索片段的模型回答，严格评测入口仍返回 `insufficient_evidence`。
模型回退调用同样受运行预算约束，记录在 `rag.fallback` 阶段；模型故障不会伪装成资料不足。
RAG 服务的默认选项仍为严格取证，评测入口不启用模型回退，历史基线及消融结果不包含此次产品策略。

## API

`GET /api/agent/capabilities/` 返回可调用能力。

`POST /api/agent/run/` 默认 `type=auto`，也支持直接指定上述十种任务。例如：

```json
{
  "type": "auto",
  "prompt": "先总结哈希碰撞，再根据总结出三道选择题",
  "document_ids": [1],
  "question_count": 3,
  "question_type": "choice"
}
```

将 `document_ids` 替换为真实且已就绪的文档 ID。空数组表示检索整个知识库；最多可指定 50 篇文档。
规划器不能指定文档 ID，所有步骤沿用服务端校验后的同一个文档范围。
指定不存在或尚未就绪的文档会返回 400，不会自动扩大到全库。

请求支持 `prompt`、`topic`、`question_count`（整数 1～20）、`question_type`（choice/judge/short/calc）、
`style`（blog/report/note）。`expand` 的 `content` 参数可提供编辑器中的内容，生成结果由原有前端保存操作写回文档。
还支持 `mode`、`thinking`（布尔值）和 `history`；历史最多 12 条 user/assistant 消息，
每条不超过 2000 字符、总长不超过 12000 字符，只作为直接模型回答的上下文，不作为知识库证据。

流式接口为 `POST /api/agent/stream/`；取消接口为 `POST /api/agent/runs/<run_id>/cancel/`。
事件格式与前端行为见 [对话与流式协议](chat-interface.md)。原 JSON 接口继续保留。

响应包含：

- `content`：最后一个有内容的步骤，兼容原单结果接口。
- `contents`：按执行顺序排列的所有已返回内容，包含资料不足的提示。
- `orchestration`：run_id、plan、steps、status、metrics、error。

`GET /api/agent/runs/<run_id>/` 返回持久化运行记录，额外包含 `trace.events` 和 `trace.model_calls`。
每次模型调用记录所属步骤、阶段、提供商、模型、耗时、状态及可用的 Token 用量。
Token 汇总只覆盖模型实际报告的用量；`usage_reported_calls` 和 `usage_complete` 表明统计是否完整。
未报告用量的调用保留空值，不能将汇总数字直接作为完整账单。

`POST /api/generate/` 接入同一调度层，未传 type 时仍按 qa 处理。
原有 `/api/documents/<id>/extract/` 和 `/expand/` 保持原响应字段，同时增加 orchestration。
生成记录的 rag_metadata 保存对应的 orchestrator_run_id 和 orchestrator_step_id。

## 计划与失败处理

规划 JSON 只能包含 steps，每步包含 id、task、prompt、depends_on 和可选题型、题量、文章风格。
步骤 ID 唯一，依赖只能指向前面的步骤。计划整体校验成功后才开始执行。
后续生成步骤可读取每个前置结果的前 2000 字符；前置结果不能代替原文证据。
有可用原文时生成引用并核验，没有可用检索结果时按上述模型回退规则处理。
extract/expand 直接读取指定文档，不接受依赖。

| 状态 | 含义 |
| --- | --- |
| completed | 所有步骤均成功 |
| insufficient_evidence | 所有步骤均因证据不足而拒答 |
| partial | 已返回部分内容，其他步骤资料不足、失败或被跳过 |
| failed | 没有步骤返回内容，或规划失败 |
| budget_exceeded | 没有步骤返回内容且已耗尽预算 |
| cancelled | 用户停止或连接断开后取消本次运行 |

步骤还可能标为 skipped，原因是前置步骤未成功。独立步骤可以继续执行。
完整运行状态为 partial 时，仍须查看 steps，不能将它计为端到端任务成功。
规划错误、模型缺少配置返回 400；模型超时或预算耗尽返回 504；限流返回 429；其他模型错误返回 502。
失败响应也带有 orchestration，可据 run_id 查看记录。

## 预算与执行边界

`.env` 可设置：

```dotenv
AGENT_MAX_STEPS=4
AGENT_MAX_LLM_CALLS=24
AGENT_TIMEOUT_SECONDS=210
```

步数最高允许配置为 8。规划、查询改写、生成、核验及模型回退共用一次请求的调用预算。
调度内关闭 SDK 自动重试，确保每次实际发起的调用都被计数。
RAG 保留原有的查询改写一次、核验失败后重新生成一次；失败步骤不会被整体重放。
预算在阶段边界、模型调用前和生成记录保存前检查；模型请求 timeout 会缩短为剩余时间。
该时间预算是协作式检查，不是对阻塞网络请求或数据库操作的硬实时中断。

单次流程仍按依赖顺序执行；流式接口在请求内使用有界队列与后台线程转发事件，不是持久工作队列。
停止时设置取消信号并关闭正在进行的上游连接，数据库取消标记支持不同 Gunicorn worker 之间传递。
它不提供任务并行调度、进程重启后续跑或停止后从中间 Token 恢复。
数据库事务只覆盖生成内容及来源关系写入，等待模型期间不持有该事务。
原项目为个人知识库，这些接口沿用原有访问方式，没有新增用户或租户隔离。

## 更新与检查

```bash
source .venv/bin/activate
python manage.py migrate
python manage.py test apps.knowledge.tests
```

迁移 0010_agent_run 添加运行记录表；0011 添加 cancel_requested_at 取消标记。
回归检查使用独立数据库与模拟模型，
不调用真实模型，也不代表回答准确率、延迟、吞吐量或线上成功率的评测结果。
