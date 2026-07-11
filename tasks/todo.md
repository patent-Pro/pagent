# Pagent R13 LangGraph 文书生成迁移 Todo

## Phase 0 — 文档与需求对齐

依赖：`SPEC.md`。

- [x] 更新 `tasks/plan.md` 为 R13 LangGraph 迁移计划。
- [x] 更新 `tasks/todo.md` 为 R13 垂直切片任务清单。
- [ ] 人工审阅 `tasks/plan.md` 与 `tasks/todo.md` 是否与 `SPEC.md` 一致。

验收标准：

- plan 覆盖依赖图、目标架构、任务切片、检查点、风险与开放决策。
- todo 按可独立验证的 Phase 组织，并包含依赖、任务、验收标准、验证命令和建议提交信息。
- 本阶段不修改源码、测试、依赖或配置。

验证命令：

```bash
# 本阶段只需人工审阅，不运行测试
```

建议提交信息：

```text
docs(drafting): 规划 R13 LangGraph 迁移任务
```

---

## Phase 1 — 配置与依赖基础

依赖：Phase 0。

任务清单：

- [ ] 确认 LangGraph 与 checkpoint 相关依赖版本。
- [ ] 如需新增依赖，同步更新 `requirements.txt`。
- [ ] 在 `Settings` 中新增 graph 通用配置，例如 graph 启用、并行启用、checkpoint 启用、checkpoint 路径等。
- [ ] 同步环境变量读取，统一使用 `PAGENT_` 前缀。
- [ ] 同步 `to_public_dict()`，只公开非敏感配置。
- [ ] 更新配置测试，覆盖默认值、环境变量覆盖和公开配置。

验收标准：

- graph 配置默认值明确，默认走 R13 graph 链路但可回退旧链路。
- `PAGENT_GRAPH_PARALLEL=false` 可用于顺序退化。
- checkpoint 路径配置不泄露敏感信息。
- 新增配置符合项目“全局配置只表达通用能力”的规范。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_core_config_logging.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(config): 增加 LangGraph 文书生成配置
```

---

## Phase 2 — 线性 StateGraph 最小可用链路

依赖：Phase 1。

任务清单：

- [ ] 新增 `app/graph/drafting_state.py`，定义轻量 `DraftState`。
- [ ] 新增 `app/graph/drafting_nodes.py`，将既有 9 个子代理包装为 graph node。
- [ ] 新增 `app/graph/drafting_graph.py`，构建线性 `StateGraph`。
- [ ] 线性顺序复用 R12 子代理顺序，不引入并行和 checkpoint。
- [ ] 新增 `tests/test_drafting_graph.py`，使用 fake LLM / fake tool 验证 node 顺序与 artifact key 更新。

验收标准：

- `DraftState` 只包含 `project_id`、`artifacts`、`stage_retries`、`drafting_incomplete`、`trace_thread_id` 等轻量字段。
- graph node 不在 state 中保存长 Markdown 正文。
- 线性 graph 可完成从 `input_parser` 到 `markdown_merger` 的最小链路。
- 子代理短 observation 契约保持不变。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(drafting): 增加线性 StateGraph 链路
```

---

## Phase 3 — `project_id` / workspace / `thread_id` 绑定

依赖：Phase 2。

任务清单：

- [ ] 明确 `project_id` 生成策略，解决 `temp_[uuid]` 与 `temp_{project_id}` 命名冲突。
- [ ] 确保 service、graph state、workspace 与 trace 使用同一 `project_id`。
- [ ] 为 checkpoint / trace 生成或传入稳定 `trace_thread_id`。
- [ ] 避免默认 `project_id="default"` 导致并发任务污染。
- [ ] 增加 project 隔离测试。

验收标准：

- 两次 drafting 运行不会写入同一默认 workspace。
- artifact key 仍为相对路径，磁盘路径始终位于 workspace 根目录内。
- `trace_thread_id` 可与 graph run、checkpoint 和日志关联。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_draft_workspace.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
fix(drafting): 绑定 graph 项目工作区标识
```

---

## Phase 4 — service 分流与旧链路回退

依赖：Phase 3。

任务清单：

- [ ] 在 `AgentDispatchService._run_patent_drafting(...)` 接入 graph 链路。
- [ ] 使用配置控制默认 graph 与旧 `DraftingLeaderNode` 回退。
- [ ] 保持现有 API 返回结构兼容。
- [ ] 增加 graph 默认链路与旧链路回退测试。
- [ ] 保留旧 Leader 相关回归测试，避免迁移中断。

验收标准：

- 默认配置下 `patent_drafting` 走 graph。
- 关闭 graph 配置后走旧链路。
- `/agent` 或 service 调用方不需要调整输入格式。
- 旧链路回归仍通过。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_patent_drafting_workflow.py tests/test_drafting_leader.py tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(drafting): 默认接入 LangGraph 文书链路
```

---

## Phase 5 — `stage_check`、重试与降级出口

依赖：Phase 4。

任务清单：

- [ ] 新增 `app/graph/stage_check.py`。
- [ ] 将阶段产物检查从旧 Leader 迁移为 graph node 或 conditional edge。
- [ ] 按阶段检查必需 artifact 是否存在且非空。
- [ ] 使用 `stage_retries` 记录阶段重试次数。
- [ ] 达到上限后设置 `drafting_incomplete=True` 并进入安全降级出口。
- [ ] 新增 `tests/test_drafting_graph_review.py`。

验收标准：

- 缺失 artifact 会重试对应阶段，而不是继续合并终稿。
- 超过重试上限时返回明确 incomplete 状态和原因。
- 不在日志 / trace 中输出长正文。
- stage_check 行为可单元测试。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_review.py
conda run -n autoGLM pytest tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(drafting): 增加 graph 阶段检查与降级
```

---

## Phase 6 — 附图 / 摘要并行分支

依赖：Phase 5。

任务清单：

- [ ] 将 `abstract_writer` 与 `diagram_generator` 调整为可并行分支。
- [ ] 在 `markdown_merger` 前增加汇合点。
- [ ] 支持 `PAGENT_GRAPH_PARALLEL=false` 时顺序退化。
- [ ] 增加并行 DAG 与顺序退化测试。

验收标准：

- 并行开启时，摘要与附图分支互不依赖同一可变正文 state。
- 并行关闭时，执行顺序稳定、测试可复现。
- 合并前两个分支产物均经过 stage_check。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_review.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(drafting): 支持摘要附图并行生成
```

---

## Phase 7 — checkpoint 与断点续跑

依赖：Phase 6。

任务清单：

- [ ] 确认是否引入 `langgraph-checkpoint-sqlite`。
- [ ] 接入 checkpoint saver，并由配置控制启用。
- [ ] 设计 SQLite checkpoint 路径布局。
- [ ] 将 `trace_thread_id` 作为 checkpoint thread 关联字段。
- [ ] 增加 resume 测试，覆盖中断后从 checkpoint 继续。
- [ ] 确认测试产生的 checkpoint 文件使用临时目录并可清理。

验收标准：

- checkpoint 关闭时不产生持久文件。
- checkpoint 开启时可按 `thread_id` 恢复。
- resume 不重复已完成阶段的 workspace 写入。
- checkpoint 路径不与不同 `project_id` 冲突。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(drafting): 增加 graph checkpoint 续跑
```

---

## Phase 8 — 观测性与 graph updates 进度流

依赖：Phase 7。

任务清单：

- [ ] 将 LangGraph updates 转换为既有 `/agent` 进度事件。
- [ ] 定义稳定事件名，例如 `drafting_graph_stage_started`、`drafting_graph_stage_completed`、`drafting_graph_stage_failed`。
- [ ] 日志字段保持结构化，包含 stage、event、artifact_key、duration_ms、status、trace_thread_id。
- [ ] 避免记录长正文、密钥、隐私数据或完整外部检索内容。
- [ ] 新增 `tests/test_drafting_graph_observability.py`。

验收标准：

- `/agent` 进度格式兼容既有 UI / 调用方。
- 每个关键阶段都有 started / completed / failed 事件。
- 日志与 trace 可通过 `trace_thread_id` 关联。
- 测试证明长正文不会进入事件 payload。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_observability.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(drafting): 输出 graph 进度观测事件
```

---

## Phase 9 — 端到端回归与发布检查

依赖：Phase 8。

任务清单：

- [ ] 运行 graph 专项测试。
- [ ] 运行旧链路回归测试。
- [ ] 运行 workspace、subagent、workflow 相关测试。
- [ ] 运行全量 pytest。
- [ ] 运行 compileall。
- [ ] 检查 diff，确认无密钥、临时文件、无关重构或未要求改动。
- [ ] 人工检查默认 graph、旧链路回退、并行退化、checkpoint、observability 是否都有测试覆盖。

验收标准：

- R13 graph 链路端到端生成最终 artifact key。
- 旧链路可通过配置回退并保持回归通过。
- 默认测试不依赖真实网络或真实外部 LLM。
- 全量测试与编译通过。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py
conda run -n autoGLM pytest tests/test_drafting_graph_review.py
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py
conda run -n autoGLM pytest tests/test_drafting_graph_observability.py
conda run -n autoGLM pytest tests/test_drafting_leader.py tests/test_patent_drafting_workflow.py tests/test_subagent_tools.py tests/test_draft_workspace.py
conda run -n autoGLM pytest
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
test(drafting): 完成 R13 graph 回归验证
```
