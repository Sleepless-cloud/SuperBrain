# 学习助手：流式对话与停止生成

## 页面

内容生成入口仍为 `/generate/`，导航名称改为「学习助手」。新版统一了侧栏、留白和字体，
将对话正文限制在适合阅读的宽度，底部保留输入区、文档提及和出题快捷操作。
对话支持 Markdown、代码块、来源展开、复制回答、新对话和会话恢复。
上滑阅读历史时不会被新 Token 强制拉回底部，可点击向下箭头回到最新消息。

| 模式 | 行为 |
| --- | --- |
| 自动 | 寒暄、身份问题直接回答；其他任务由调度器选择能力，知识库无可用结果时可转为模型回答 |
| 直接对话 | 跳过检索，使用模型自身知识和有限的对话历史 |
| 知识库 | 优先检索选中文档或全库并核验引用，无可靠依据时转为模型回答并单独标明 |

「你是什么模型」读取当前服务配置，输出配置中的模型名称与提供方，不猜测服务商实际路由的底层模型。
纯配置回答不调用模型，不伪造 Token 用量。
已有历史消息中的「AI 增强」标签在恢复时改为「历史回答」，新回答用实际来源状态标注。

## 流式协议

`POST /api/agent/stream/` 使用与 `/api/agent/run/` 相同的 JSON 请求和 CSRF 校验。
响应类型为 `text/event-stream`，每个事件为独立 JSON，心跳为 SSE 注释。

```json
{
  "type": "auto",
  "mode": "auto",
  "prompt": "你能帮我做什么？",
  "document_ids": [],
  "thinking": false,
  "history": []
}
```

| event | 内容与作用 |
| --- | --- |
| start | run_id，用于取消和查询运行记录 |
| plan | 通过校验后的步骤 ID、任务类型与名称 |
| progress | 阶段开始、完成、失败；不包含内部规划或核验提示词 |
| step_start | 开始执行一个步骤 |
| answer_start | 本轮回答开始；重生成时清空该步骤的上一版草稿 |
| answer_delta | 供应商真实返回的正文增量；配置回答可一次返回完整文本 |
| reasoning_delta | 供应商真实返回的 reasoning_content 增量 |
| step_complete | 该步骤最终内容、来源、核验状态或错误 |
| done | 完整运行快照与最终内容 |
| cancelled / error | 停止或失败的终止事件 |

规划、检索改写和核验的内部 JSON 不作为回答正文显示。
知识库回答在生成时标为「草稿 · 待核验」，以 `step_complete` 中的结果替换草稿并生成最终引用。
重新生成同一步时替换原草稿；不把未通过核验的草稿标为已核验。
前端通过 Fetch 流式读取 UTF-8，处理跨网络分片的字符与 SSE 帧；约每 45 ms 合并更新视图。
这是合并真实增量的渲染节流，不是完整回答生成后的逐字动画。

## 思考输出

折叠区默认显示任务路由、检索、生成、依据核验等实际处理进度。
只有接口返回 `reasoning_content` 时才显示该字段的内容，不要求普通模型编造完整思维链。
实现参考 [DeepSeek 官方 Thinking Mode 文档](https://api-docs.deepseek.com/guides/thinking_mode/)。
不同模型是否支持独立思考字段、是否需要额外参数，以实际供应商及部署配置为准。

深度思考按钮仅对识别到的思考模型开放。当前代码对 DeepSeek/智谱使用兼容的 thinking 参数，
对支持思考的 Qwen 模型使用 enable_thinking；旧版 glm-4-flash 等模型不会被传入这些参数。
模型能力也可通过提供商配置中的 supports_thinking 布尔值覆盖。
没有思考字段的模型仍能流式输出正文，页面只展示处理进度。

## 停止与取消

生成时发送键切换为方形停止键，也可按 Esc。
点击后立即停止接收和渲染，保留已收到的内容，并发送 `POST /api/agent/runs/<run_id>/cancel/`。
取消接口写入 `AgentRun.cancel_requested_at`；运行进程关闭上游客户端与流。
即使取消接口与 SSE 请求落到不同 Gunicorn worker，SSE 进程也会轮询数据库标记并通知本地运行线程。
连接断开同样会设置取消信号，尚未开始的后续步骤不继续执行。

停止属于取消当前生成，不支持在原 Token 位置继续。未完成草稿与错误提示不会作为后续模型历史发送。
记录状态为 cancelled；已完成步骤可保留。关闭客户端连接属于尽力取消，不能保证供应商不计费或立即停止其远端计算。
取消期间没有最终 usage 时，相应 Token 用量保留为空。
取消机制不是持久任务队列，进程重启后不会自动继续任务。

## 更新启动

本地环境：

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

Docker 环境：

```bash
docker compose --env-file .env.docker up -d --build
```

容器入口会自动迁移与收集静态资源，并以 Gunicorn gthread 模式运行，为流式响应和取消请求保留并发处理能力。
启动后强制刷新浏览器加载新 JS/CSS。若前置代理启用了响应缓冲，需为 SSE 路径关闭缓冲；响应已设置 X-Accel-Buffering: no。

本轮没有运行回归测试、浏览器交互或真实 API 调用；Python/JavaScript 语法、Django 系统配置与模板编译检查已通过。
历史评测报告不覆盖本轮新增流式、取消、chat 路由及思考输出功能。
