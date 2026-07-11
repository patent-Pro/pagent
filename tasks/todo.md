# Pagent R13 LangGraph 编排迁移 Todo

## Phase 0 — 文档与需求对齐

依赖：`SPEC.md`。

任务清单：

- [x] 读取 `SPEC.md`。
- [x] 只读探索 drafting service、旧 Leader、subagents、workspace、config、react_loop、requirements。
- [x] 更新 `tasks/plan.md`。
- [x] 更新 `tasks/todo.md`。
- [ ] 人工审阅 plan / todo 与 `SPEC.md` 是否一致。

验收标准：

- plan 包含依赖图、目标架构、垂直切片、检查点、风险与开放决策。
- todo 按 Phase 0-9 组织，每阶段包含依赖、任务、验收标准、验证命令和建议提交信息。
- 本阶段不修改源码、测试、依赖或配置。

验证命令：

```bash
# 文档阶段只需人工审阅，不运行测试
```

建议提交信息：

```text
docs(graph): 规划 R13 LangGraph 迁移任务
```

---

## Phase 1 — 配置、依赖与版本决策

依赖：Phase 0。

任务清单：

- [ ] 确认 `langgraph` 版本。
- [ ] 确认是否引入 `langgraph-checkpoint-sqlite` 及版本。
- [ ] 更新 `requirements.txt`。
- [ ] 在 `Settings` 增加 `graph_enabled`，默认 `true`，环境变量 `PAGENT_GRAPH_ENABLED`。
- [ ] 在 `Settings` 增加 `graph_checkpoint_dir`，默认 `""`，环境变量 `PAGENT_GRAPH_CHECKPOINT_DIR`。
- [ ] 在 `Settings` 增加 `graph_parallel`，默认 `true`，环境变量 `PAGENT_GRAPH_PARALLEL`。
- [ ] 在 `Settings` 增加 `graph_stage_max_retries`，默认 `2`，环境变量 `PAGENT_GRAPH_STAGE_MAX_RETRIES`。
- [ ] 在 `Settings` 增加 `graph_interrupt_after_outline`，默认 `false`，环境变量 `PAGENT_GRAPH_INTERRUPT_AFTER_OUTLINE`。
- [ ] 在 `Settings` 增加 `graph_node_max_steps`，默认 `8`，环境变量 `PAGENT_GRAPH_NODE_MAX_STEPS`。
- [ ] 在 `Settings` 增加 `graph_node_step_overrides`，默认 `""`，环境变量 `PAGENT_GRAPH_NODE_STEP_OVERRIDES`。
- [ ] 在 `Settings` 增加 `graph_node_executor`，默认 `bounded_react`，环境变量 `PAGENT_GRAPH_NODE_EXECUTOR`。
- [ ] 同步 `Settings` docstring。
- [ ] 同步环境变量读取逻辑。
- [ ] 同步 `to_public_dict()`。
- [ ] 更新 `tests/test_core_config_logging.py` 覆盖默认值、env 覆盖、`false` / `0` 有效值、公开配置。

验收标准：

- 所有 `PAGENT_GRAPH_*` 配置均可从环境变量覆盖。
- `False` / `0` 不会被 `arg or settings.xxx` 类写法吞掉。
- `to_public_dict()` 包含非敏感 graph 配置。
- `graph_node_executor=langchain_agent` 在未实现时有明确不可用语义。
- 依赖文件与配置测试同步。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_core_config_logging.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(config): 增加 LangGraph 文书配置
```

---

## Phase 2 — `NodeExecutor` 与 project-aware 子代理执行

依赖：Phase 1。

任务清单：

- [ ] 新增 `app/graph/__init__.py`。
- [ ] 新增 `app/graph/node_executor.py`。
- [ ] 定义 `Budget`。
- [ ] 定义 `ExecutorResult`。
- [ ] 定义 `NodeExecutor` Protocol。
- [ ] 实现 `BoundedReActExecutor`，封装现有 `BoundedReActLoop`。
- [ ] 实现节点预算解析：默认 `graph_node_max_steps` + `graph_node_step_overrides`。
- [ ] 为 `langchain_agent` executor 预留明确错误路径，不静默执行未验证链路。
- [ ] 梳理 `SUBAGENT_DEFINITIONS` 的 `allowed_tools` 与 SPEC 工具白名单差异。
- [ ] 让 graph 执行路径中的 workspace / 子代理可显式绑定 `project_id`。
- [ ] 增加 fake executor 测试，避免真实 LLM。
- [ ] 增加 project 隔离测试，证明不同 `project_id` artifact 不污染。

验收标准：

- graph node 后续只依赖 `NodeExecutor` 接口，不直接依赖 `react_loop`。
- `BoundedReActExecutor` 能复用现有 bounded ReAct trace / policy 能力。
- 预算耗尽返回失败结果，不抛裸异常。
- fake executor 可驱动后续 graph 测试。
- 同一进程不同 `project_id` 的 workspace 互相隔离。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_subagent_tools.py tests/test_draft_workspace.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(graph): 增加节点执行器抽象
```

---

## Phase 3 — 线性 `StateGraph` 最小链路

依赖：Phase 2。

任务清单：

- [ ] 新增 `app/graph/drafting_state.py`。
- [ ] 定义 `DraftState`。
- [ ] 定义 graph artifact 常量与阶段输出映射。
- [ ] 新增 `app/graph/drafting_nodes.py`。
- [ ] 实现 source artifact 写入节点或入口初始化逻辑。
- [ ] 实现 9 个子代理 graph node 包装。
- [ ] 新增 `app/graph/drafting_graph.py`。
- [ ] 构建线性 `StateGraph`，先不接入并行、checkpoint 和 conditional retry。
- [ ] 按 SPEC 顺序执行：`input_parser` → `patent_searcher` → `outline_generator` → `claims_writer` → `description_writer_part1` → `description_writer_part2` → `diagram_generator` → `abstract_writer` → `markdown_merger`。
- [ ] 实现 graph 输出到旧 service 输出字段的转换函数。
- [ ] 新增或更新 `tests/test_drafting_graph.py` 覆盖线性顺序、artifact key、state 轻量化。

验收标准：

- 线性 graph 可产出 `05_final/complete_patent.md` 与 `05_final/summary_report.md`。
- `DraftState` 不含长正文。
- 9 个节点执行顺序符合 SPEC。
- artifact key 与 R12 workspace 契约一致。
- 默认测试使用 fake executor / fake LLM，不调用真实外部 LLM。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(graph): 专利文书生成迁移至线性图
```

---

## Phase 4 — service 分流与旧链路回退

依赖：Phase 3。

任务清单：

- [ ] 修改 `AgentDispatchService._run_patent_drafting(...)`。
- [ ] `settings.graph_enabled=True` 时调用 R13 graph runner。
- [ ] `settings.graph_enabled=False` 时保留当前 `DraftingLeaderNode` + `Orchestrator` 路径。
- [ ] 保持 service 返回结构兼容：`status`、artifact 字段、`drafting_incomplete`、`trace`。
- [ ] 更新 `tests/test_patent_drafting_workflow.py` 覆盖默认 graph。
- [ ] 保留 `tests/test_drafting_leader.py` 覆盖旧链路回退。
- [ ] 确认 `qa` / `translation` 等非 drafting workflow 不受影响。

验收标准：

- 默认配置下 `patent_drafting` 走 graph。
- `PAGENT_GRAPH_ENABLED=false` 时旧链路回归通过。
- service 调用方不需要调整输入格式。
- 非 drafting workflow 行为不变。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_patent_drafting_workflow.py tests/test_drafting_leader.py tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(graph): 默认接入文书生成图链路
```

---

## Phase 5 — `stage_check`、重试与降级出口

依赖：Phase 4。

任务清单：

- [ ] 新增 `app/graph/stage_check.py`。
- [ ] 实现 artifact 存在且非空检查。
- [ ] 将 writer / merger 后的检查建模为 graph conditional edge。
- [ ] 使用 `stage_retries` 记录每阶段重试次数。
- [ ] 失败且未超限时回到对应 node。
- [ ] 超限时设置 `drafting_incomplete=True`。
- [ ] 实现降级出口输出：失败阶段、已完成 artifact 清单、`drafting_incomplete=True`。
- [ ] 确保降级出口不产出 `05_final/complete_patent.md`。
- [ ] 记录 `stage_retry` 与 `drafting_degraded` trace。
- [ ] 新增 `tests/test_drafting_graph_review.py`。

验收标准：

- 空 artifact 触发重试。
- 重试次数以 `PAGENT_GRAPH_STAGE_MAX_RETRIES` 为准。
- `graph_stage_max_retries=0` 时直接降级。
- 超限后不执行 merger 生成完整终稿。
- trace 字段完整且不含长正文。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_review.py tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(graph): 增加阶段审查重试边
```

---

## Phase 6 — 附图 / 摘要并行分支

依赖：Phase 5。

任务清单：

- [ ] 在 `description_writer_part2` 后 fan-out 到 `diagram_generator` 与 `abstract_writer`。
- [ ] 配置 `artifacts` reducer / merge 规则，避免并行写覆盖。
- [ ] 为 `diagram_generator` 与 `abstract_writer` 分别挂 `stage_check`。
- [ ] fan-in 后执行 `markdown_merger`。
- [ ] 实现 `PAGENT_GRAPH_PARALLEL=false` 顺序退化。
- [ ] 增加并行 / 顺序产物一致性测试。
- [ ] 增加 merger fan-in 后执行测试。

验收标准：

- `diagram_generator` 写 `04_content/figures.md`。
- `abstract_writer` 写 `04_content/abstract.md`。
- 并行分支更新 `artifacts` 不互相覆盖。
- `markdown_merger` 只在两个分支均完成后执行。
- 并行 / 顺序最终 artifact 集合一致。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_review.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(graph): 增加文书并行生成分支
```

---

## Phase 7 — checkpoint 与断点续跑

依赖：Phase 6。

任务清单：

- [ ] 接入 LangGraph MemorySaver。
- [ ] 接入 SQLite checkpointer（若 Phase 1 确认引入）。
- [ ] graph 调用统一设置 `configurable.thread_id=project_id`。
- [ ] 设计 checkpoint 路径布局。
- [ ] `PAGENT_GRAPH_CHECKPOINT_DIR=""` 时不落盘。
- [ ] 非空 checkpoint 目录使用临时目录可测。
- [ ] 实现 resume：复用同一 `project_id`，不重新生成 workspace。
- [ ] 增加 fake LLM 调用计数测试，验证 resume 不重复已完成 node。
- [ ] 增加 checkpoint state 不含长正文测试。
- [ ] 新增 `tests/test_drafting_graph_checkpoint.py`。

验收标准：

- MemorySaver 默认可用且不落盘。
- SQLite checkpointer 可按配置启用。
- `thread_id=project_id`。
- resume 不重复调用已完成阶段。
- 不同 `project_id` checkpoint 互相隔离。
- checkpoint 中不包含长正文。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(graph): 支持文书生成断点续跑
```

---

## Phase 8 — graph updates 与观测性

依赖：Phase 7。

任务清单：

- [ ] 为 graph node 增加统一事件包装。
- [ ] 输出 `node_start`。
- [ ] 输出 `node_end`。
- [ ] 保留节点内 `react_step` / `react_converged` trace。
- [ ] 输出 `stage_retry`。
- [ ] 输出 `drafting_degraded`。
- [ ] 输出 `drafting_completed`。
- [ ] 将 `graph.astream(..., stream_mode="updates")` 转换为 `/agent` 可消费进度。
- [ ] 确保 drafting graph 链路不依赖 `write_todos` 进度展示。
- [ ] 增加日志 / trace 脱敏测试。
- [ ] 新增 `tests/test_drafting_graph_observability.py`。

验收标准：

- 每个关键阶段都有稳定英文事件名。
- 事件字段包含 stage / node、artifact key、duration、状态、trace_thread_id 等必要上下文。
- 事件 payload 不包含交底书正文、检索正文、Prompt 全文、完整文书正文、API key 或 token。
- `astream(updates)` 可产生逐节点进度。
- 既有 UI / service 进度字段兼容或有明确转换层。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_observability.py
conda run -n autoGLM python -m compileall app tests scripts
```

建议提交信息：

```text
feat(obs): 增加图节点观测事件
```

---

## Phase 9 — 端到端回归与发布检查

依赖：Phase 8。

任务清单：

- [ ] 运行 graph 结构与线性链路测试。
- [ ] 运行阶段审查、重试与降级测试。
- [ ] 运行 checkpoint 续跑测试。
- [ ] 运行观测性与进度流测试。
- [ ] 运行旧链路回归测试。
- [ ] 运行 workspace / subagent 相关测试。
- [ ] 运行全量 pytest。
- [ ] 运行 compileall。
- [ ] 检查 `git diff`，确认无密钥、无临时文件、无未要求重构。
- [ ] 人工确认开放决策均已处理或记录。

验收标准：

- 默认配置下 graph 链路端到端产出 `05_final/complete_patent.md` 与 `05_final/summary_report.md`。
- `PAGENT_GRAPH_ENABLED=false` 旧链路回归通过。
- 默认测试不触网、不调用真实 LLM、不落盘 checkpoint。
- 全量测试与编译通过。
- 日志、trace、state、checkpoint 不含长正文或敏感信息。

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
test(graph): 完成 R13 文书图回归验证
```
