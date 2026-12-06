# SuperBrain

A local study workspace for papers, notes, and active recall. SuperBrain stores where you encountered a piece of material, checks generated claims back against the source PDF or note, and turns what you read into review cards.

Navigation is organized around four views: **Workspace / Library / Active Recall / Assistant**. Papers, notes, and plain documents live in a single library, so source text, reading breakdowns, linked notes, and recall cards stay together. Markdown import and export work with existing notes and review history.

Further notes on design and boundaries:
- [Unified Workspace & UI Redesign](docs/workspace-redesign.md)
- [Motivation, Architecture, and Scope](docs/superbrain.md)
- [Workflow Evaluation Protocol (unmeasured)](docs/superbrain-evaluation.md)

You can configure Zhipu, DeepSeek, OpenAI, and other compatible endpoints in the settings panel and assign different models to different agent roles. Background collaboration jobs run in a separate worker reading a SQLite queue, so restarting the web server does not interrupt in-flight tasks.

## UI Screenshots

All screenshots below are taken from the latest unified workspace release:

![SuperBrain Workspace](docs/workspace-previews/home.png)

| Library | Paper Reading & Source Backfill |
| :---: | :---: |
| ![Library](docs/workspace-previews/library.png) | ![Paper Reading and Source Backfill](docs/workspace-previews/paper.png) |

| Cross-Document Links & Notes | Active Recall |
| :---: | :---: |
| ![Cross-Document Links](docs/workspace-previews/connections.png) | ![Active Recall](docs/workspace-previews/review.png) |

## Quick Start

### Docker Compose

```bash
cp .env.example .env   # add your LLM API key
docker compose --env-file .env.docker up -d --build
```

Open `http://localhost:8000`. If it is your first run, open the built-in [6-step walkthrough](http://localhost:8000/guide/) from the homepage or top bar to set up a model, add a document, inspect citations, link notes, ask questions, and try active recall.

If Docker Hub pulls time out, check [quickstart.md](quickstart.md) or run `./scripts/start-local.sh`.

### Local Python Setup

```bash
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 0.0.0.0:8000

# In a second terminal, start the collaboration worker
python manage.py brain_worker --concurrency 2
```

## Features

- Document upload and management (`PDF`, `DOCX`, `MD`, `TXT`) with automatic parsing and chunk indexing
- Full-text search stored directly in SQLite (Chinese-friendly tokenization, category filters, snippet highlights; no ElasticSearch or vector DB required)
- Category classification, tagging, relationship graphs, summary optimization, and duplicate detection
- Cognitive center: mind maps, active recall training, and wrong-question notebook
- Citation-backed RAG generation (summaries, outlines, Q&A, articles, quizzes, explanations, practice exams)
- Bounded multi-step agent orchestrator with shared call/time budgets and run inspection
- Streaming assistant (`Auto` / `Direct Chat` / `Knowledge Base` modes) with collapsible reasoning and mid-stream stop/cancel

## RAG & Agent Orchestration

### Verifiable RAG Loop

Generation pages retrieve relevant chunks and attach clickable `[1]`, `[2]` references backed by stored document titles, chunk IDs, and text snapshots captured at generation time. Prefixing a query with `@docname` restricts retrieval to that document.

The LangGraph pipeline runs:

`retrieve -> rewrite query once if needed -> generate -> verify citations -> regenerate once if needed`

- If retrieval returns nothing after one rewrite (or best query coverage stays below `0.2`), the system switches to a fallback answer without citations and explicitly marks it in the UI (`model_fallback`, distinguishing `conversation`, `no_sources`, and `weak_retrieval` in `fallback_reason`).
- In Knowledge Base mode, verification checks both citation numbering and whether claims are supported by the cited chunks. If regeneration still fails verification, it drops unverified citations and flags the response rather than fabricating references.
- Lexical ranking runs on SQLite chunks without embeddings. Overview tasks sample sections across long documents, so coverage on long papers can be partial; users should still check the linked source text.

### Orchestrator & Streaming

Compound prompts (e.g., summarize a document and generate quiz questions from the summary) go through a unified orchestrator covering 10 capabilities (`POST /api/agent/run/`, `GET /api/agent/capabilities/`, `GET /api/agent/runs/<run_id>/`). Short greetings and model-identity queries route directly to chat without hitting the planner or document index. Runs default to at most 4 steps under shared LLM-call and timeout budgets. See [docs/orchestrator.md](docs/orchestrator.md).

The assistant streams tokens over SSE via `POST /api/agent/stream/`. Clicking Stop or pressing `Esc` preserves partial output already received, cancels the backend run, and closes the upstream request. Reasoning panels display `reasoning_content` only when returned by the provider and never synthesize fake reasoning traces. See [docs/chat-interface.md](docs/chat-interface.md).

## Evaluation & Tests

The bundled evaluation suite (`evaluation/`) covers 30 course documents, 300 RAG queries, and 100 planning tasks across 8 lexical retrieval and chunking ablations:

```bash
.venv/bin/python scripts/evaluate.py validate
.venv/bin/python scripts/evaluate.py retrieval --repeats 3
.venv/bin/python scripts/evaluate.py live --live-phase planning --limit 100 --max-calls 70
.venv/bin/python scripts/evaluate.py live --live-phase generation --limit 24 --max-calls 600
.venv/bin/python scripts/evaluate.py report
```

Live evaluation reads API keys from `.env` and uses an isolated temporary database so personal workspace data is untouched. Evaluation scripts enforce strict evidence mode (`allow_model_fallback=False`). Reports and datasets:
- [Baseline Report](docs/evaluation_baseline.md)
- [Ablation Report](docs/evaluation_ablation.md)
- [Live Planning & RAG Ablation Report](docs/evaluation_live.md)
- [Evaluation Protocol](evaluation/PROTOCOL.md)
- Datasets: [rag.jsonl](evaluation/datasets/course_v1/rag.jsonl) · [agent.jsonl](evaluation/datasets/course_v1/agent.jsonl)

Run unit tests (uses mocked LLM responses and a test database):

```bash
python manage.py test apps.knowledge.tests
```

## Documentation & License

See [quickstart.md](quickstart.md) for provider configuration and troubleshooting, and [docs/getting-started.md](docs/getting-started.md) for additional setup notes.

Released under the [MIT License](LICENSE).
