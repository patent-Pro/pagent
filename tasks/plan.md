# Pagent R13 LangGraph 编排迁移实施计划

## 1. 范围与权威来源

本计划基于根目录 `SPEC.md` 生成，`SPEC.md` 是 R13 实施的唯一权威来源。本轮只生成 / 更新：

- `tasks/plan.md`
- `tasks/todo.md`

不进入源码实现，不修改测试、依赖或配置。

R13 目标：将 `patent_drafting` 专利文书生成编排层，从自研 `Orchestrator` + `drafting_leader` 固定 for 循环迁移到 LangGraph `StateGraph`。工具层、Prompt 层和 R12 子代理语义保持不变。

核心交付：

- `StateGraph` 9 环节确定性 DAG。
- `NodeExecutor` 抽象与 `BoundedReActExecutor` 首个实现。
- 轻量 `DraftState`，只传 `project_id` 与 artifact key。
- `project_id=temp_[uuid]` 与 graph `thread_id` 绑定。
- `stage_check` conditional edge，负责 artifact 审查、重试与降级出口。
- `diagram_generator` / `abstract_writer` fan-out 并行与顺序退化。
- MemorySaver / SQLite checkpointer 断点续跑。
- `astream(updates)` 进度流与 R8 观测性事件。
- `PAGENT_GRAPH_ENABLED=false` 旧链路回退。

---

## 2. 当前代码探索结论

### 2.1 service 入口

`app/services/agent_dispatch_service.py`：

- `AgentDispatchService._run_patent_drafting(...)` 当前固定通过 `Orchestrator(nodes={"drafting_leader": DraftingLeaderNode(...)})` 执行旧链路。
- 这是 R13 graph / 旧链路配置分流的最小接入点。
- 返回结构当前为 `{status, ...result.output, trace}`，graph 链路需保持兼容。

### 2.2 旧 R12 Leader

`app/nodes/drafting_leader.py`：

- `DRAFTING_ALLOWED_TOOLS` 当前顺序为：`input_parser` → `patent_searcher` → `outline_generator` → `abstract_writer` → `claims_writer` → `description_writer_part1` → `description_writer_part2` → `diagram_generator` → `markdown_merger`。
- SPEC 的 graph 顺序要求为：`input_parser` → `patent_searcher` → `outline_generator` → `claims_writer` → `description_writer_part1` → `description_writer_part2` → `[diagram_generator, abstract_writer]` → `markdown_merger`。
- `_run_stage_with_review(...)` 与 `_outputs_exist(...)` 是 `stage_check` 的迁移对照：当前用 workspace `list` 只检查存在性，R13 还要求存在且非空。
- `_MAX_REDELEGATIONS=5` 与 SPEC 默认 `PAGENT_GRAPH_STAGE_MAX_RETRIES=2` 不一致，R13 应以 SPEC 配置为准。
- `_write_todo(...)` 是旧进度机制；R13 drafting graph 链路改用 graph updates，其他 workflow 不受影响。

### 2.3 子代理工具

`app/tools/subagents/__init__.py`：

- 已有 9 个 `SubagentDefinition` 与短 observation 契约。
- 当前子代理工具直接调用 LLM / fallback，并通过 `DraftWorkspaceTool(self.settings)` 使用默认 project，未显式绑定 graph state 的 `project_id`。
- `SUBAGENT_DEFINITIONS` 的 `description_writer_part1` 与 `description_writer_part2` 都输出 `04_content/description.md`，后续 graph 需要明确临时 artifact 与 merge 检查策略。
- `markdown_merger` 合并顺序已是摘要 → 权利要求书 → 说明书 → 附图，符合 SPEC。
- 当前 `allowed_tools` 元数据可作为 R13 `NodeExecutor` 工具白名单的初始来源，但需补齐和 SPEC 表格一致的预算 / 白名单约束。

### 2.4 workspace

`app/tools/draft_workspace.py`：

- 支持 `write` / `read` / `list` / `merge`、内存 / 磁盘双模式、路径安全。
- 默认 `project_id="default"`，graph 多案件并发时必须显式传入 `project_id`。
- 磁盘路径当前为 `temp_{project_id}`；若 `project_id` 已是 `temp_[uuid]`，会形成 `temp_temp_[uuid]` 风险。Phase 3 需统一命名策略。
- `read` 的 `sufficient=bool(content)` 可用于 `stage_check` 非空判定。

### 2.5 配置与依赖

`app/core/config.py`：

- 尚未包含 `PAGENT_GRAPH_*` 配置。
- 新增配置需同步：`Settings` 字段、docstring、环境变量读取、`to_public_dict()`、`tests/test_core_config_logging.py`。
- 现有 `requirements.txt` 尚未包含 `langgraph` / checkpoint 相关依赖。

### 2.6 bounded ReAct

`app/orchestrator/react_loop.py`：

- 已有 `ReActBudget`、`ToolObservation`、`ReActOutcome`、`BoundedReActLoop`。
- R13 不应让 graph node 直接依赖 `react_loop`，而应由 `app/graph/node_executor.py` 封装为 `NodeExecutor` / `BoundedReActExecutor`。
- 已有 `react_step` 日志事件，可复用到 graph 节点观测性中。

---

## 3. 目标架构

建议新增 `app/graph/`：

```text
app/graph/
  __init__.py
  drafting_state.py    # DraftState、artifact 常量、并行 reducer / merge 规则
  node_executor.py     # NodeExecutor、Budget、ExecutorResult、BoundedReActExecutor
  drafting_nodes.py    # 9 个 graph node 包装，复用子代理工具与 NodeExecutor
  stage_check.py       # artifact 存在+非空检查、重试计数、降级出口
  drafting_graph.py    # StateGraph 构建、条件边、并行分支、checkpointer
```

### 3.1 `DraftState`

只包含轻量字段：

```python
class DraftState(TypedDict):
    project_id: str
    artifacts: dict[str, str]
    stage_retries: dict[str, int]
    drafting_incomplete: bool
    trace_thread_id: str
```

约束：

- 不保存交底书正文、检索正文、Prompt 全文、完整文书正文。
- 节点间只传 artifact key。
- 并行分支更新 `artifacts` 时不能互相覆盖。

### 3.2 graph 顺序

基础 DAG：

```text
input_parser
  -> patent_searcher
  -> outline_generator
  -> claims_writer
  -> stage_check(claims_writer)
  -> description_writer_part1
  -> stage_check(description_writer_part1)
  -> description_writer_part2
  -> stage_check(description_writer_part2)
  -> [diagram_generator, abstract_writer]
  -> stage_check(diagram_generator)
  -> stage_check(abstract_writer)
  -> markdown_merger
  -> final
```

`PAGENT_GRAPH_PARALLEL=false` 时，将 `[diagram_generator, abstract_writer]` 退化为稳定顺序执行，但最终 artifact 集合和合并顺序不变。

### 3.3 service 分流

`AgentDispatchService._run_patent_drafting(...)`：

- `settings.graph_enabled=True`：调用 R13 graph runner。
- `settings.graph_enabled=False`：保留当前旧 `DraftingLeaderNode` 路径。
- graph 输出需要转换为旧 service 响应结构，避免调用方改动。

### 3.4 checkpoint

- `thread_id = project_id`。
- `PAGENT_GRAPH_CHECKPOINT_DIR=""`：使用 MemorySaver，默认测试不落盘。
- 非空：使用 SQLite checkpointer，路径布局需在实现前确认。
- checkpoint 中不得保存长正文。

---

## 4. 依赖图

```text
SPEC.md
  -> Phase 1 配置、依赖与版本决策
      -> Phase 2 NodeExecutor 与 project-aware 子代理执行
          -> Phase 3 线性 StateGraph 最小链路
              -> Phase 4 service 分流与旧链路回退
                  -> Phase 5 stage_check、重试与降级出口
                      -> Phase 6 并行分支与顺序退化
                          -> Phase 7 checkpoint 与 resume
                              -> Phase 8 graph updates 与观测性
                                  -> Phase 9 端到端回归与发布检查
```

依赖说明：

- 配置和依赖版本必须最先确定，否则 graph 默认开关、节点预算、checkpoint 和并行开关无法稳定测试。
- `NodeExecutor` 应早于 graph node 落地，避免 node 直接耦合 `react_loop`。
- 线性 graph 先复用已有工具链，降低一次性引入并行、checkpoint、conditional edge 的风险。
- `stage_check` 需要在线性 graph artifact 写入契约稳定后再抽出。
- checkpoint 应在 state 结构、project_id 与 stage retry 稳定后接入。
- observability 最后统一收口，避免事件格式在中间阶段频繁变化。

---

## 5. 垂直任务切片

### Phase 0 — 文档与需求对齐

目标：基于 `SPEC.md` 生成 plan/todo 文档，确认 R13 边界和开放决策。

验收标准：

- plan 包含依赖图、目标架构、垂直切片、风险、检查点。
- todo 包含每阶段依赖、任务、验收标准、验证命令、建议提交信息。
- 本阶段不修改源码、测试、依赖或配置。

验证：人工审阅。

检查点：确认是否按本文档进入 Phase 1 实现。

### Phase 1 — 配置、依赖与版本决策

目标：落地 graph 全局配置与 LangGraph 依赖基础。

关键任务：

- 确认 `langgraph` 和 `langgraph-checkpoint-sqlite` 是否引入及版本。
- 更新 `requirements.txt`。
- 在 `Settings` 增加 `graph_enabled`、`graph_checkpoint_dir`、`graph_parallel`、`graph_stage_max_retries`、`graph_interrupt_after_outline`、`graph_node_max_steps`、`graph_node_step_overrides`、`graph_node_executor`。
- 同步环境变量读取、`to_public_dict()`、配置测试。

验收标准：

- 默认 `PAGENT_GRAPH_ENABLED=true`。
- `PAGENT_GRAPH_PARALLEL=false`、`PAGENT_GRAPH_STAGE_MAX_RETRIES=0` 等有效值不会被吞掉。
- `graph_node_executor=langchain_agent` 在未实现时有明确不可用语义。
- 配置不包含敏感字段。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_core_config_logging.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认 LangGraph / checkpoint 依赖版本和 SQLite checkpoint 包是否进入本期。

### Phase 2 — `NodeExecutor` 与 project-aware 子代理执行

目标：建立 graph node 的执行器边界，并确保子代理执行绑定 `project_id`。

关键任务：

- 新增 `app/graph/node_executor.py`。
- 定义 `NodeExecutor`、`Budget`、`ExecutorResult`。
- 实现 `BoundedReActExecutor`，封装现有 bounded ReAct / tool registry 底座。
- 建立节点预算解析：全局默认 + `graph_node_step_overrides`。
- 确保 workspace / 子代理工具可以使用 graph state 的 `project_id`，避免默认 `default` 污染。
- 为 `langchain_agent` 保留配置值但不静默启用未验证链路。

验收标准：

- graph node 后续只依赖 `NodeExecutor` 接口，不直接调用 `react_loop`。
- fake executor 可用于测试，避免真实 LLM。
- 预算耗尽返回失败结果，外层可识别。
- 同一进程内不同 `project_id` 的 workspace artifact 互不污染。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_subagent_tools.py tests/test_draft_workspace.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认是否需要调整 `PatentDraftingSubagentTool` 构造参数以注入 project-aware workspace。

### Phase 3 — 线性 `StateGraph` 最小链路

目标：先不引入并行、checkpoint 和复杂重试，将旧 9 环节编排平移为线性 graph。

关键任务：

- 新增 `app/graph/drafting_state.py`。
- 新增 `app/graph/drafting_nodes.py`，封装 9 个子代理 graph node。
- 新增 `app/graph/drafting_graph.py`，构建线性 `StateGraph`。
- 写入 source artifact 到 `01_input/raw_document.md`。
- 按 SPEC 顺序执行：先 `claims_writer`，再说明书，再并行候选节点串行执行，最后 merger。
- 读取最终 artifacts 并转换为 service 可用输出字段。

验收标准：

- `DraftState` 中无长正文。
- 9 个 node 按 SPEC 顺序执行。
- artifact 集合与 R12 旧链路兼容。
- `markdown_merger` 输出 `05_final/complete_patent.md` 与 `05_final/summary_report.md`。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：人工比对线性 graph artifact 集合与旧链路输出字段是否足够兼容。

### Phase 4 — service 分流与旧链路回退

目标：让 `patent_drafting` 默认走 graph，同时保留旧链路回退。

关键任务：

- 修改 `AgentDispatchService._run_patent_drafting(...)`。
- `graph_enabled=True` 时调用 graph runner。
- `graph_enabled=False` 时保持现有 `DraftingLeaderNode` + `Orchestrator`。
- 保持 service 响应结构兼容。
- 补充 workflow 回归测试。

验收标准：

- 默认配置走 graph。
- 关闭 `PAGENT_GRAPH_ENABLED` 后旧测试通过。
- `qa` / `translation` / `claim_revision` 等非 drafting workflow 不受影响。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_patent_drafting_workflow.py tests/test_drafting_leader.py tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认旧链路仅作为迁移窗口保留，不在本阶段删除。

### Phase 5 — `stage_check`、重试与降级出口

目标：将旧 Leader review / 重派迁移为 graph conditional edge。

关键任务：

- 新增 `app/graph/stage_check.py`。
- 使用 workspace `list` / `read` 检查目标 artifact 存在且非空。
- 失败时递增 `stage_retries[stage]` 并回到对应 writer node。
- 达到 `graph_stage_max_retries` 时设置 `drafting_incomplete=True`。
- 实现降级出口：返回已完成 artifact 清单与失败阶段说明，不产出完整终稿。
- 补充 `tests/test_drafting_graph_review.py`。

验收标准：

- 空 artifact 会触发重试。
- 重试次数以 `PAGENT_GRAPH_STAGE_MAX_RETRIES` 为准。
- 超限后不会继续执行 merger 产出完整终稿。
- `stage_retry` / `drafting_degraded` trace 字段完整且脱敏。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_review.py tests/test_drafting_graph.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认 `stage_check` 覆盖范围是全部 9 节点，还是仅 writer、并行节点与 merger。

### Phase 6 — 附图 / 摘要并行分支

目标：实现 `diagram_generator` 与 `abstract_writer` fan-out / fan-in，并支持顺序退化。

关键任务：

- 在 `description_writer_part2` 后 fan-out 到 `diagram_generator` 与 `abstract_writer`。
- 为并行分支 artifact 更新配置 reducer / merge 规则。
- fan-in 后执行 `markdown_merger`。
- `PAGENT_GRAPH_PARALLEL=false` 时退化为稳定串行执行。
- 补充并行 / 顺序一致性测试。

验收标准：

- 两个并行节点写入互不相交 key。
- 并行更新 `artifacts` 不互相覆盖。
- 并行 / 顺序模式最终 artifact 集合一致。
- `markdown_merger` 只在两个分支均完成后执行。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_review.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认低配额环境默认是否仍保持 `graph_parallel=true`。

### Phase 7 — checkpoint 与断点续跑

目标：将案件 workspace 与 graph checkpoint 绑定，实现中断后 resume。

关键任务：

- 接入 MemorySaver / SQLite checkpointer。
- graph 调用统一使用 `configurable.thread_id=project_id`。
- 设计 SQLite checkpoint 路径布局。
- resume 时复用同一 `project_id`，不重新生成 workspace。
- 补充 `tests/test_drafting_graph_checkpoint.py`。

验收标准：

- checkpoint 关闭或目录为空时使用 MemorySaver，不落盘。
- checkpoint 目录非空时使用 SQLite checkpointer。
- resume 后已完成节点 fake LLM 调用计数不增加。
- checkpoint state 不含长正文。
- 不同 `project_id` checkpoint 隔离。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认 SQLite checkpoint 使用单 DB、按项目分 DB，还是目录内统一 DB。

### Phase 8 — graph updates 与观测性

目标：对齐 R8 观测性，并将 graph updates 转换为 `/agent` 可消费进度。

关键任务：

- 为 graph node 增加统一 `node_start` / `node_end` 事件。
- 保留节点内 `react_step` / `react_converged` trace。
- 将 `astream(..., stream_mode="updates")` 转换为既有 UI / service 可消费字段。
- 确保日志字段结构化并脱敏。
- 补充 `tests/test_drafting_graph_observability.py`。

验收标准：

- 每个关键节点都有 started / completed / failed 或等价事件。
- `duration_ms`、`degraded`、`artifact_key`、`trace_thread_id` 字段稳定。
- 事件 payload 不包含长正文、Prompt 全文、检索正文、API key 或 token。
- drafting graph 链路不再依赖 `write_todos` 做进度展示。

验证命令：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_observability.py
conda run -n autoGLM python -m compileall app tests scripts
```

检查点：确认 `/agent` updates 格式是否需要兼容既有 UI 字段名。

### Phase 9 — 端到端回归与发布检查

目标：完成 R13 graph 迁移的全量验证。

关键任务：

- 运行 graph 专项测试。
- 运行旧链路回归。
- 运行 workspace、subagent、workflow 相关测试。
- 运行全量 pytest 与 compileall。
- 检查 diff，确认无密钥、临时文件、无关重构。

验收标准：

- 默认 graph 可端到端生成完整终稿和评审报告。
- 旧链路可通过配置回退。
- 默认测试不触网、不调用真实 LLM、不落盘 checkpoint。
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

检查点：人工确认是否进入提交 / PR / 后续实现阶段。

---

## 6. 风险与开放决策

| 风险 / 决策 | 影响 | 建议处理 |
| --- | --- | --- |
| LangGraph API 与版本变化 | graph / checkpoint API 可能不稳定 | Phase 1 锁定版本，并把 graph 构建集中到 `drafting_graph.py` |
| 是否引入 `langgraph-checkpoint-sqlite` | 影响依赖与 checkpoint 实现 | Phase 1 先确认，不在实现中临时决定 |
| `project_id=temp_[uuid]` 与 `temp_{project_id}` | 可能出现 `temp_temp_*` 路径 | Phase 2/3 统一 workspace 命名策略 |
| 当前旧 Leader 顺序与 SPEC 顺序不一致 | 线性平移时可能与旧测试冲突 | R13 graph 以 SPEC 顺序为准，旧链路回归保留旧行为 |
| 子代理当前默认 workspace project 为 `default` | 多案件并发污染 artifact | Phase 2 先解决 project-aware workspace 注入 |
| `stage_check` 覆盖范围 | 覆盖过少可能漏产物，过多增加复杂度 | 先覆盖正文 writer、并行 writer、merger；是否覆盖全部节点作为检查点确认 |
| 并行 LLM 限流 | 并行分支失败或变慢 | 保留 `PAGENT_GRAPH_PARALLEL=false` 顺序退化 |
| checkpoint 保存长正文 | 泄露或膨胀状态 | 测试断言 state / checkpoint 不含长正文 |
| updates 兼容 UI | 进度展示可能断裂 | Phase 8 先兼容既有字段，再补充 graph 字段 |

---

## 7. 本文档步骤验证

本轮只需人工审阅：

- `tasks/plan.md` 是否与 `SPEC.md` 一致。
- `tasks/todo.md` 是否按可独立验证的垂直切片组织。
- 是否包含依赖图、验收标准、验证命令、检查点、风险与开放决策。
- 是否未修改源码、测试、依赖或配置文件。
