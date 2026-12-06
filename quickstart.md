# SuperBrain 快速开始

情境记忆与论文研读 Agent 工作空间。新增功能、队列 worker、Obsidian 导入导出与产品边界，见 [SuperBrain 使用说明](docs/superbrain.md)。

文档管理、SQLite 文档块检索、认知训练、知识优化与 RAG 内容生成仍可使用。

---

## 环境要求

| 组件 | 版本 |
|------|------|
| Docker | 20.10+ |
| Docker Compose | v2+ |
| Python（本地开发） | 3.12+ |
| Agent API Key | **必选**（智谱 / OpenAI / DeepSeek / 通义 / Gemini 任选其一） |

> AI 功能（摘要、出题、思维导图、记忆卡片等）均依赖 Agent。未配置 API Key 时会提示 **「Agent 调用失败，请配置 API Key 后重试」**。

---

## 1. 配置环境变量

```bash
cd Knowledge-main
cp .env.example .env
```

编辑 `.env`，至少完成两项：

1. 填写**当前默认提供商**的 `*_API_KEY`
2. 设置 `LLM_DEFAULT_PROVIDER`（见下方提供商表）

### 支持的 AI 提供商

所有提供商均通过 **OpenAI 兼容接口** 调用，在 `.env` 中配置对应变量即可。

| `LLM_DEFAULT_PROVIDER` | 环境变量前缀 | 默认模型 | API Base |
|------------------------|-------------|----------|----------|
| `zhipu`（默认） | `ZHIPU_*` | `glm-4-flash` | `https://open.bigmodel.cn/api/paas/v4` |
| `openai` | `OPENAI_*` | `gpt-4o-mini` | `https://api.openai.com/v1` |
| `deepseek` | `DEEPSEEK_*` | `deepseek-chat` | `https://api.deepseek.com` |
| `qwen` | `QWEN_*` | `qwen-plus` | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `gemini` | `GEMINI_*` | `gemini-2.0-flash` | `https://generativelanguage.googleapis.com/v1beta/openai/` |

### 切换提供商示例

**使用 DeepSeek：**

```env
LLM_DEFAULT_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-xxxxxxxx
DEEPSEEK_MODEL=deepseek-chat
```

**使用 OpenAI：**

```env
LLM_DEFAULT_PROVIDER=openai
OPENAI_API_KEY=sk-xxxxxxxx
OPENAI_MODEL=gpt-4o-mini
```

**使用通义千问：**

```env
LLM_DEFAULT_PROVIDER=qwen
QWEN_API_KEY=sk-xxxxxxxx
QWEN_MODEL=qwen-plus
```

修改 `.env` 后需重启 Web 服务：

```bash
docker compose --env-file .env.docker up -d --build web
# 或本地：Ctrl+C 后重新 runserver
```

### 验证 Agent 是否就绪

```bash
curl -s http://localhost:8000/api/stats/ | python3 -m json.tool
```

查看返回中的 `llm.active` 字段：

```json
"llm": {
  "active": {
    "id": "zhipu",
    "name": "智谱 AI",
    "model": "glm-4-flash",
    "available": true
  },
  "providers": [ ... ]
}
```

`available: true` 仅表示已填写 API Key，不能证明模型接口调用成功。

---

## 2. 一键部署（Docker，推荐）

```bash
# 1. 配置 .env（见上文）
cp .env.example .env

# 2. 启动 Web（检索与文档共用 SQLite）
docker compose --env-file .env.docker up -d --build

# 3. 查看状态
docker compose ps
```

浏览器访问：**http://localhost:8000**

常用命令：

```bash
# 停止
docker compose down

# 清除全部数据（含 SQLite、上传文件）
docker compose down -v

# 查看日志
docker compose logs -f web
```

---

## 3. 本地开发（不使用 Docker 跑 Web）

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

cp .env.example .env
# 编辑 .env，填写默认模型提供商的 API Key

mkdir -p data uploads
python manage.py migrate
python manage.py seed_defaults
python manage.py collectstatic --noinput
python manage.py runserver 0.0.0.0:8000
```

或使用脚本（无需 Docker 或 ElasticSearch）：

```bash
chmod +x scripts/start-local.sh
./scripts/start-local.sh
```

---

## 4. 功能导览

| 模块 | 路径 | 说明 |
|------|------|------|
| 首页 | `/` | 文档统计与快捷入口 |
| 知识库 | `/documents/` | 文件夹树、Markdown 编辑、上传/导入 PDF·DOCX·MD·TXT |
| 知识检索 | `/search/` | SQLite 文档块词频排序，支持中文问句、分类过滤与高亮 |
| 知识组织 | `/organize/` | 分类管理、智能分类、文档关联分析 |
| 认知中心 | `/cognition/` | 知识地图、联系洞察、记忆训练、错题本 |
| 知识优化 | `/optimize/` | 摘要优化、健康度诊断、重复检测 |
| 内容生成 | `/generate/` | RAG 对话，@ 引用文档，出题/解释/出卷 |

### 认知中心（四个 Tab）

| Tab | 功能 |
|-----|------|
| **知识地图** | 输入 `@文档名` 生成思维导图，Canvas 缩放平移 |
| **联系洞察** | 文档间深层关联，Agent 生成「为什么相关」 |
| **记忆训练** | 自动生成闪卡，间隔复习；「不会 −50% / 会 +25%」 |
| **错题本** | 左侧目录 + 右侧练习；艾宾浩斯复习；可从记忆卡片/出题加入 |

### 内容生成快捷模式

| 模式 | 说明 |
|------|------|
| 出题 | 选择/判断/简答/计算，可交互作答 |
| 解释 | 概念深度讲解 |
| 出卷 | 综合试卷，逐题可加入错题本 |

输入 `@文档标题` 可将文档作为 RAG 上下文。

---

## 5. 典型使用流程

```
上传文档 → 等待「已就绪」→ 知识检索
                ↓
         知识组织（分析关联）
                ↓
    认知中心（导图 + 记忆卡片 + 错题本）
                ↓
         知识优化（摘要 / 去重）
                ↓
         内容生成（RAG 问答 / 出题）
```

### 步骤详解

1. **导入文档** — 知识库右键「从本地导入」，或 API 一键导入人工智能导论：
   ```bash
   docker compose exec web python manage.py import_ai_intro
   ```
2. **编辑** — Markdown 编辑器，支持 `/h1` `/h2` `/eq` `/code` 等快捷命令；保存后自动分块并写入 SQLite。
3. **检索** — 知识检索页输入关键词；结果含 BM25 分数与 `<em>` 高亮片段。
4. **组织** — 知识组织 →「分析关联」/「智能分类」。
5. **认知** — 认知中心生成思维导图、记忆卡片；错题本复习。
6. **生成** — 内容生成页 `@文档` + 提问或选快捷模式。

---

## 6. 带引用的 RAG

内容生成中的问答、解释、出题、出卷，以及 API 支持的摘要、大纲、文章，
均使用 LangGraph 串联文档块检索、生成与引用依据核验。
中文问题通过中文二元组匹配及词频排序检索，不需要额外搜索服务。
当前尚未配置 embedding 向量检索。

- 回答中的编号引用可点击打开原文；展开「引用来源」可查看生成时的原文片段。
- `@文档名` 限定检索范围，不会因未命中而改为搜索其他文档。
- 检索不足时最多改写查询一次；生成未通过引用或依据核验时最多修正一次。
- 应用在没有相关资料或核查仍失败时，重新调用模型自身回答，明确标记未引用知识库。严格评测入口仍保留资料不足状态。
- 引用片段保存为快照，后续编辑文档不会覆盖已有生成记录的引用内容。
- 依据核验由模型完成，不能保证完全准确，阅读原文仍是判断依据的方式。

更新已有环境后，安装新依赖并迁移数据库：

```bash
source .venv/bin/activate  # 若手动创建的是 venv，改用 venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
```

重启服务并刷新 `/generate/` 页面即可使用。数据库迁移为已有生成记录添加空引用字段，
不会自动给历史回答补引用。长文档的概览任务会采样不同位置，摘要可能不完整。

---

## 7. 主要 API

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/stats/` | 系统统计 + LLM 提供商状态 |
| GET | `/api/documents/` | 文档列表 |
| POST | `/api/documents/upload/` | 上传文档 |
| GET | `/api/search/?q=` | 知识检索 |
| GET | `/api/organize/relations/` | 知识关联 |
| POST | `/api/organize/` | 分析关联 |
| POST | `/api/generate/` | 内容生成 |
| GET | `/api/cognition/overview/` | 认知概览 |
| POST | `/api/memory/generate/` | 生成记忆卡片 |
| GET/POST | `/api/wrongbook/*` | 错题本 |

---

## 8. 项目结构

```
Knowledge-main/
├── config/              # Django 配置（含 LLM_PROVIDERS）
├── apps/knowledge/      # 业务逻辑
│   ├── models.py
│   ├── views.py
│   └── services/        # 解析、检索、组织、优化、生成、认知
├── templates/           # 页面模板
├── static/              # 前端 JS/CSS
├── docker-compose.yml
├── .env.example         # 环境变量模板
└── quickstart.md        # 本文档
```

技术栈：Django 5 + SQLite + LangGraph RAG + OpenAI 兼容模型接口 + Bootstrap 4 前端。

---

## 9. 常见问题

### Docker Hub 拉镜像超时

```bash
docker compose --env-file .env.docker up -d --build
```

或在 Docker Desktop → Docker Engine 配置镜像加速：

```json
{ "registry-mirrors": ["https://docker.m.daocloud.io"] }
```

### Agent 调用失败

1. 确认 `.env` 中 `LLM_DEFAULT_PROVIDER` 与对应 `*_API_KEY` 已填写
2. 重启 Web：`docker compose up -d --build web`
3. 检查：`curl http://localhost:8000/api/stats/` → `llm.active.available` 应为 `true`
4. 查看日志：`docker compose logs -f web`

### 搜索无结果

- 确认有相关的已就绪文档，并检查关键词是否匹配原文
- 文档状态需为「已就绪」
- 新上传文档需等待解析完成

### 修改代码后页面未更新

静态/模板改动后重建并强刷浏览器：

```bash
docker compose --env-file .env.docker up -d --build web
# 浏览器 Cmd+Shift+R
```

### 清除所有数据重来

```bash
docker compose down -v
docker compose --env-file .env.docker up -d --build
```

---

## 10. 示例知识库

```bash
# Docker 内
docker compose exec web python manage.py import_ai_intro

# 本地
python manage.py import_ai_intro
```

也可直接上传 `.txt` / `.md` / `.pdf` / `.docx` 测试。
