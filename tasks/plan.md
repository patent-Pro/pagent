# Pagent R13 LangGraph 文书生成迁移实施计划

## 1. 范围与权威来源

`SPEC.md` 是 R13 实施的唯一权威来源。本文档只用于后续实现前的计划与任务拆解；本轮仅生成 / 更新 `tasks/plan.md` 与 `tasks/todo.md`，不修改源码、测试、依赖或配置。

R13 目标：将 `patent_drafting` 从 R12 Leader 顺序编排迁移到 LangGraph `StateGraph`，并满足以下要求：

- 默认使用 graph 链路，保留旧链路回退。
- 使用轻量 `DraftState`，避免在 state 中传递长正文。
- 绑定 `project_id`、workspace 与 checkpoint `thread_id`。
- 引入 `stage_check` 做阶段产物检查、重试与降级出口。
- 支持附图 / 摘要等可并行分支，并通过配置顺序退化。
- 支持 checkpoint 与 resume。
- 输出 graph updates，用于 `/agent` 进度流和 observability。

---

## 2. 当前代码探索结论

- drafting 入口位于 `app/services/agent_dispatch_service.py` 的 `AgentDispatchService._run_patent_drafting(...)`，适合作为 graph / 旧链路分流接入点。
- 旧链路核心位于 `app/nodes/drafting_leader.py`，包含 `DraftingLeaderNode`、`DRAFTING_ALLOWED_TOOLS`、`DRAFTING_STAGE_OUTPUTS`、`DRAFTING_ARTIFACT_FIELDS` 等迁移对照信息。
- 子代理位于 `app/tools/subagents/__init__.py`，当前已有 9 个子代理工具、短 observation 契约、禁止 inline content，以及 `markdown_merger` 固定合并顺序。
- workspace 位于 `app/tools/draft_workspace.py`，已有 project 隔离、内存 / 磁盘模式和路径安全；但默认 `project_id="default"`、磁盘路径 `temp_{project_id}` 与 SPEC 中 `temp_[uuid]` 的命名策略需要统一。
- 配置落点为 `app/core/config.py`，新增 `PAGENT_GRAPH_*` 时必须同步默认值、环境变量读取、`to_public_dict()` 与配置测试。
- 相关测试包括：`tests/test_drafting_leader.py`、`tests/test_patent_drafting_workflow.py`、`tests/test_subagent_tools.py`、`tests/test_draft_workspace.py`，后续新增 graph 专项测试时应与这些旧链路回归并行存在。

---

## 3. 目标架构

建议新增 `app/graph/` 模块，集中 LangGraph 迁移代码：

```text
app/graph/
  drafting_state.py   # DraftState 类型、artifact 常量、轻量状态工具
  drafting_nodes.py   # StateGraph node 包装：调用既有子代理工具并更新 state
  stage_check.py      # 阶段产物检查、重试计数、降级出口判断
  drafting_graph.py   # StateGraph 构建、配置分支、checkpoint 接入
```

`DraftState` 只保留轻量字段：

- `project_id`：workspace 项目隔离 ID。
- `artifacts`：阶段名到 artifact key / metadata 的映射，不保存长正文。
- `stage_retries`：阶段重试次数。
- `drafting_incomplete`：达到降级出口或缺失产物时的显式标记。
- `trace_thread_id`：checkpoint / observability 关联 ID。

默认 DAG：

```text
input_parser
  -> patent_searcher
  -> outline_generator
  -> claims_writer
  -> description_writer_part1
  -> description_writer_part2
  -> [abstract_writer, diagram_generator]
  -> markdown_merger
  -> final_check
```

当 `PAGENT_GRAPH_PARALLEL=false` 时，附图 / 摘要分支按确定顺序退化为串行执行，便于本地测试和故障排查。

---

## 4. 依赖图

```text
SPEC.md
  -> Phase 1 配置与依赖基础
      -> Phase 2 workspace / project-aware 子代理契约确认
          -> Phase 3 线性 StateGraph 最小迁移
              -> Phase 4 service graph / 旧链路分流
                  -> Phase 5 stage_check、重试与降级出口
                      -> Phase 6 并行分支
                          -> Phase 7 checkpoint 与 resume
                              -> Phase 8 observability 与 graph updates
                                  -> Phase 9 端到端回归与发布检查
```

说明：

- 配置与依赖必须先落地，否则 graph 默认开关、并行开关和 checkpoint 开关无法测试。
- 线性 StateGraph 先复用既有子代理与 workspace，降低一次性迁移风险。
- `stage_check` 依赖 graph node 的 artifact 写入契约稳定后再加入。
- checkpoint / resume 应在 DAG 和阶段检查稳定后接入，避免把未定状态结构固化到持久层。
- observability 最后统一收口，避免在中间阶段反复调整进度事件格式。

---

## 5. 垂直任务切片

### Slice 0 — 文档与决策对齐

确认本文档与 `tasks/todo.md` 是否覆盖 R13 实施边界、开放决策与验证方式。本切片只产生文档，不进入源码实现。

### Slice 1 — 配置与依赖基础

新增 LangGraph 相关依赖与 `PAGENT_GRAPH_*` 配置，覆盖默认值、环境变量读取、公开配置与测试。配置项保持通用作用域，不绑定单个 Node 临时场景。

### Slice 2 — 线性 StateGraph 最小迁移

新增 `DraftState`、node wrapper 与线性 `StateGraph`，按 R12 顺序调用既有 9 个子代理，先不做并行、checkpoint 和复杂重试。

### Slice 3 — `project_id` / workspace / `thread_id` 绑定

确保每次 drafting 运行都有明确 `project_id`，workspace 路径、artifact key、checkpoint `thread_id` 与 trace 关联一致，避免多个任务污染同一 `default` 工作区。

### Slice 4 — `stage_check`、重试与降级出口

将旧 Leader 的阶段产物审查迁移为 graph 节点或 conditional edge，支持缺失产物重试、达到上限后设置 `drafting_incomplete=True` 并走安全降级出口。

### Slice 5 — 附图 / 摘要并行分支

在说明书主体完成后并行执行 `abstract_writer` 与 `diagram_generator`，并支持 `PAGENT_GRAPH_PARALLEL=false` 时顺序退化。

### Slice 6 — checkpoint 与断点续跑

接入 LangGraph checkpoint，优先使用可测试的本地实现；如引入 `langgraph-checkpoint-sqlite`，需明确依赖版本、路径布局与清理策略。

### Slice 7 — 观测性与 graph updates 进度流

将 graph updates 转换为 `/agent` 可消费的阶段进度事件。日志与 trace 只记录 event、阶段、artifact key、长度、状态、耗时和错误摘要，不记录长正文、密钥或隐私数据。

### Slice 8 — 端到端回归与发布检查

运行 graph 专项测试、旧链路回归、全量 pytest 与 compileall，确认默认 graph、旧链路回退、并行退化、checkpoint、observability 均可验证。

---

## 6. 风险与开放决策

| 风险 / 决策 | 说明 | 建议处理 |
| --- | --- | --- |
| LangGraph 依赖版本 | 版本会影响 `StateGraph`、checkpoint 与 updates API。 | Phase 1 固定最小可用版本，并用源码级测试锁定用法。 |
| 是否引入 `langgraph-checkpoint-sqlite` | SQLite checkpoint 可能需要额外依赖。 | 先确认依赖成本；若引入，更新 `requirements.txt` 与配置测试。 |
| `project_id=temp_[uuid]` 与 `temp_{project_id}` | SPEC 命名与现有 workspace 磁盘路径可能冲突。 | Phase 3 统一生成策略，避免双重 `temp_` 或默认目录污染。 |
| `stage_check` 覆盖范围 | 可只检查 artifact 存在，也可检查最小内容长度 / 必需章节。 | 先实现存在性 + 非空检查，复杂质量审查留给后续。 |
| SQLite checkpoint 路径布局 | 需要兼顾项目隔离、清理和本地测试。 | 使用配置项控制根目录，按 `project_id` / `thread_id` 分区。 |
| `/agent` updates 进度格式 | 新 graph updates 需兼容既有 UI / 调用方。 | Phase 7 先保留既有事件字段，再新增 graph 字段。 |
| 旧链路回退 | graph 默认开启后仍需可切回旧 Leader。 | 使用配置门控，旧测试持续保留。 |

---

## 7. 本文档步骤验证

本轮只需人工审阅：

- `tasks/plan.md` 包含依赖图、任务切片、验收标准、验证命令、检查点、风险与开放决策。
- `tasks/todo.md` 按可独立验证的垂直切片组织。
- 未修改任何源码、测试、依赖或配置文件。

后续实现命令必须使用项目约定的 conda 环境，例如：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py
conda run -n autoGLM pytest tests/test_drafting_graph_review.py
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py
conda run -n autoGLM pytest tests/test_drafting_graph_observability.py
conda run -n autoGLM pytest
conda run -n autoGLM python -m compileall app tests scripts
```
