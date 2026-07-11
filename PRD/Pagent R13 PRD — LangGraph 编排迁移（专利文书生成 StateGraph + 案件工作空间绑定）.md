<aside>
 💡

本 PRD 基于 GitHub 仓库 `Chenhaja/Pagent` 当前代码现状编写，承接 R12（专利文书生成工具缺口修复）之后的阶段，沿用项目已有 PRD / [SPEC.md](http://SPEC.md) 结构与 `PAGENT_` 配置规范。核心主张：**将专利文书生成的编排层从自研 `Orchestrator` + `drafting_leader` for 循环迁移到 LangGraph `StateGraph`**，工具层（`draft_workspace`、9 个子代理工具）与 Prompt 层原样复用，不做语义改写。

</aside>

## 1. 背景与目标

### 1.1 背景

R11/R12 已完成专利文书生成链路的工具与 Prompt 落地：

- 9 个子代理工具遵循「读 workspace → 调 LLM → 写回 artifact → 只返回 `{artifact_key, done}` 短结果」模式，长正文不进上下文。
- `draft_workspace` 已支持 `write / read / list / merge` 四个动作，项目根 `temp_[uuid]/` + `01_input … 05_final` 五级逻辑目录、相对路径 key、key 白名单与防路径逃逸、内存/磁盘双模式。
- `drafting_leader` 节点以固定 for 循环按顺序执行 9 个环节并做阶段 review，跑在自研轻量 `Orchestrator` 上。

当前编排层的局限：

- 自研 `Orchestrator` 为线性顺序执行，**无法并行**（参考项目 PatentWriterAgent 中 `diagram_generator` 与 `abstract_writer` 本可并行）。
- **无 checkpoint / 断点续跑**：任一环节失败或进程中断，整个案件从头重跑，长任务（35-55 分钟量级）成本高。
- 阶段 review / 重派逻辑内嵌在 `drafting_leader.run` 的私有方法中，不可复用、不可观测为图结构。
- 后续 human-in-the-loop（如大纲人工确认）没有挂载点。

### 1.2 目标

- 用 LangGraph `StateGraph` 显式建模 9 环节 DAG，每个子代理 = 一个 node，Leader 的「审查/重派」= conditional edge。
- 每个子代理节点内部以**受限 ReAct**（复用 `react_loop.py` 底座）执行 R12 SOP Prompt：按节点配置工具白名单与步数/token/超时预算，Prompt 原文零改写；执行器抽象为统一 `NodeExecutor` 接口，bounded ReAct 为首个实现、LangChain `create_agent` 为预留实现（见 §3.8）。
- State 只承载 `project_id` 与 artifact key，**长正文继续只走 `draft_workspace`**，维持指令/数据分离契约。
- 案件工作空间（`temp_[uuid]/`）与 LangGraph `thread_id` 一一绑定，配合 checkpointer 实现每案件独立的可恢复执行状态。
- `diagram_generator` 与 `abstract_writer` fan-out 并行，合流后进 `markdown_merger`。
- 全程保持：默认测试不触网、R8 观测性事件不缺失、输出明确标注为辅助初稿。

### 1.3 非目标

- 不改动 9 个子代理的 Prompt 语义（R12 §4 原文继续生效，仅允许工具名等价替换）。
- 不改动 `draft_workspace` / `patent_search` / `skill_loader` 的既有契约。
- 不引入自由 Leader-Agent 自主规划模式（见 §3.1 取舍）。
- 不迁移 `qa` / `translation` / `claim_revision` 等其他 workflow（可在后续 R 阶段评估）。

## 2. 现状盘点（基于当前代码）

| 模块                             | 现状                                                         | 本阶段处置                                                   |
| -------------------------------- | ------------------------------------------------------------ | ------------------------------------------------------------ |
| `app/orchestrator/engine.py`     | 自研轻量 `Orchestrator`，按 `workflow_def` 顺序执行 node     | `patent_drafting` 流程改由 LangGraph 承载；其余 workflow 暂不动 |
| `app/nodes/drafting_leader.py`   | for 循环按 `DRAFTING_ALLOWED_TOOLS` 顺序执行 + `_run_stage_with_review` | 拆解为 graph nodes + conditional edges，节点函数复用其内部逻辑 |
| `app/tools/draft_workspace.py`   | `write/read/list/merge`，`temp_[uuid]/` 项目工作区，内存默认、磁盘可选 | **原样复用**                                                 |
| `app/tools/subagents/`           | 9 个子代理工具，短结果契约                                   | **原样复用**，由 node 函数内部调用                           |
| `app/prompts/subagents/`         | R12 规范 Prompt 最终稿                                       | **原样复用**                                                 |
| `app/orchestrator/react_loop.py` | 受限 ReAct（步数/token/超时封顶）                            | 推广为全部子代理节点的标准执行器：每节点独立工具白名单 + 预算（见 §3.8） |
| TodoList 中间件                  | 自研 `write_todos`，为 Leader 提供进度注入                   | 由 graph 节点状态 + `astream(updates)` 替代（见 §3.7）       |

## 3. 方案设计

### 3.1 总体架构取舍：StateGraph（确定性图）而非 Leader-Agent

参考项目 PatentWriterBot 使用 `create_agent` 让 Leader LLM 自主决定子代理调用顺序，灵活但不确定（顺序可能跑偏、环节可能遗漏）。Pagent 的 9 环节顺序是**固定 DAG**，选择确定性 `StateGraph`：

- ✅ 执行顺序、重试策略、并行点全部代码强约束，可测试、可回放。
- ✅ 免费获得 checkpoint、断点续跑、fan-out 并行。
- ⚠️ 失去 Leader 自主规划能力。若后续需要「只重写权利要求」等局部任务，通过**多入口点**（按 `intent_router` 结果选择 entry point）解决，不回退到自由 Leader 模式。

### 3.2 State 契约

State 保持极轻，长正文一律不入 state：

```python
class DraftState(TypedDict):
    project_id: str                 # temp_[uuid]，即案件工作空间根
    artifacts: dict[str, str]       # 阶段名 -> artifact 相对路径 key
    stage_retries: dict[str, int]   # 各阶段重试计数
    drafting_incomplete: bool       # 降级标记
    trace_thread_id: str            # 与 R8 观测性关联的上下文 id
```

约束：

- 节点间只传 artifact key（如 `04_content/claims.md`），读写一律经 `draft_workspace`。
- 任何节点不得将超过阈值（沿用 workspace 内容截断配置）的正文写入 state 或消息历史。

### 3.3 图结构

```mermaid
graph TD
    S(入口: 技术交底书 + project_id=temp_uuid) --> N1[input_parser<br/>→ 01_input/parsed_info.json]
    N1 --> N2[patent_searcher<br/>内部 bounded ReAct: SerpAPI 检索<br/>→ 02_research/*.md]
    N2 --> N3[outline_generator<br/>→ 03_outline/patent_outline.md]
    N3 --> N4[claims_writer<br/>→ 04_content/claims.md]
    N4 --> C4{check: 产物审查}
    C4 -- 缺失/为空且 retry<2 --> N4
    C4 -- 通过 --> N5[description_writer_part1]
    N5 --> N6[description_writer_part2<br/>merge tmp_* → 04_content/description.md]

    N6 --> P1[diagram_generator<br/>→ 04_content/figures.md]
    N6 --> P2[abstract_writer<br/>→ 04_content/abstract.md]

    P1 --> N7[markdown_merger<br/>merge → 05_final/complete_patent.md]
    P2 --> N7
    N7 --> E(输出 + 05_final/summary_report.md)
```

说明：

- 每个 writer 节点后均可挂 check 节点（图中仅示意 `claims_writer` 一处），check 逻辑统一实现为一个可复用的 `stage_check` 节点工厂。
- 每个节点内部是一次**受限 ReAct 运行**（见 §3.8），对外均表现为单个 graph node；`patent_searcher` 预算最大，`markdown_merger` 可退化为纯代码实现。

### 3.4 案件工作空间与 thread 绑定

- 图调用时以 `thread_id = project_id`（即 `temp_[uuid]`）调用，配合 `SqliteSaver` checkpointer。
- 效果：每个案件同时拥有一份文件工作空间（artifact 落盘/内存）与一份可恢复的图执行状态；中断后从最近 checkpoint 续跑，不重复消耗已完成环节的 LLM 调用。
- checkpointer 存储路径受 `PAGENT_GRAPH_CHECKPOINT_DIR` 控制；为空时使用 `MemorySaver`（与 workspace 内存模式对齐，默认测试不落盘）。
- 为 human-in-the-loop 预留：在 `outline_generator` 之后可配置 `interrupt_before`，由用户确认大纲后 resume（本阶段仅预留配置开关，不实现 UI）。

### 3.5 Review 循环与降级

- 每个 writer 节点后的 `stage_check`：调用 `draft_workspace` 的 `list` / `read` 校验目标 artifact 存在且非空。
- 失败 → conditional edge 回到该 writer 节点重跑，`stage_retries[stage] += 1`，封顶 2 次（沿用 `max_loop_count=2` 习惯）。
- 内外分工：节点内 ReAct 只负责按 SOP 产出 artifact（预算耗尽即返回失败），**不做质量重试**；质量/缺失重试统一由外层 conditional edge 负责，避免两层重试嵌套。
- 超限 → 置 `drafting_incomplete = true`，跳转降级出口节点，输出已完成 artifact 清单与失败环节说明，不产出 `complete_patent.md`。
- 所有重试与降级均落 trace（见 §3.7）。

### 3.6 并行分支

- `description_writer_part2` 完成后 fan-out 至 `diagram_generator` 与 `abstract_writer` 两个并行节点，fan-in 至 `markdown_merger`。
- 两个并行节点写入互不相交的 artifact key，无竞争；`markdown_merger` 的 merge 顺序固定为：摘要 → 权利要求书 → 说明书 → 附图。
- 并行开关 `PAGENT_GRAPH_PARALLEL` 默认开启；关闭时退化为顺序执行（用于排查问题与低配额环境）。

### 3.7 观测性与进度衔接（对齐 R8）

- node 函数统一经装饰器发 `node_start` / `node_end` 事件（含 `duration_ms`、`degraded` 等 R8 规范字段）。
- 面向 UI 的进度流：消费 `graph.astream(..., stream_mode="updates")`，逐节点产出进度更新，替代参考项目 TodoListMiddleware 的进度展示职责；自研 `write_todos` 在 drafting 链路中不再使用（其他链路不受影响）。
- 重试事件记 `stage_retry`（附 `stage`、`attempt`），降级记 `drafting_degraded`（附 `failed_stage`、`artifacts_done`）。

### 3.8 节点执行模式：图内受限 ReAct 节点

整体流程固定由图承载，但每个子代理节点的**内部执行**为一次受限 ReAct 运行（复用 `react_loop.py` / `react_policy.py` / `tool_registry.py` 底座）。选择理由：

- R12 SOP Prompt 原文为多步任务流（学习技能 → 读取风格指南 → 撰写 → 保存），天然假设子代理可调工具；单次调用模式需改写 Prompt，违反 R12「照搬不改写」约束。
- 长文档按需读取而非全量预取，避免 `description_writer_part2` 等多输入节点顶爆上下文窗口。
- `description_writer_part2` 的「逐实施例写 `tmp_*` 再 merge」为运行时数据驱动的多步操作，适合循环执行。

每节点配置：

| 节点                                                         | 工具白名单                                            | 步数预算              | 收敛判据                           |
| ------------------------------------------------------------ | ----------------------------------------------------- | --------------------- | ---------------------------------- |
| `input_parser`                                               | `office_to_md`、workspace write                       | 4-6                   | `01_input/parsed_info.json` 已写入 |
| `patent_searcher`                                            | `patent_search`、`skill_loader`、workspace read/write | 8-12                  | `02_research/` 四份文档齐备        |
| `outline_generator`                                          | `skill_loader`、workspace read/write                  | 5-8                   | `patent_outline.md` 已写入         |
| `claims_writer` / `description_writer_part1` / `abstract_writer` / `diagram_generator` | `skill_loader`、workspace read/write                  | 6-10                  | 各自 output key 已写入             |
| `description_writer_part2`                                   | `skill_loader`、workspace read/write/merge            | 12-16                 | `description.md` 已 merge 产出     |
| `markdown_merger`                                            | workspace list/read/merge                             | 3-5（可退化为纯代码） | `complete_patent.md` 已产出        |

规则：

- 收敛判据统一为「目标 artifact 存在且非空」，由代码经 workspace 校验，不采信 LLM 自报 `done`。
- 预算耗尽未产出 → 节点返回失败，交外层 `stage_check` 重试（重开干净的 ReAct 运行）；最坏耗时 = 外层重试上限 × 节点预算，可计算。
- 工具白名单按节点收窄作为安全边界：writer 节点无 `patent_search`，merger 无 LLM 生成类工具。
- 每步照常落 `react_step` / `react_converged` trace（对齐 R7.1/R8/R9）。

**执行器抽象（强制约束）**：节点函数不得直接依赖 `react_loop`，必须通过统一的 `NodeExecutor` 接口调用执行器，为后续切换 LangChain `create_agent` 保留选项：

```python
class NodeExecutor(Protocol):
    def run(self, sop_prompt: str, tools: list[ToolSpec],
            budget: Budget, project_id: str) -> ExecutorResult: ...
```

- P1 交付首个实现 `BoundedReActExecutor`（封装 `react_loop`）。
- 预留第二实现 `LangChainAgentExecutor`（封装 `create_agent`，作为子图嵌入外层 StateGraph）；切换时需补齐 token/超时预算 middleware、降级路径与 R8 trace callback 适配器，用同一套产物级测试验证等价后按配置切换，作为独立 R 阶段切片推进。
- 工具层依赖 `ToolSpec` 已有的 `description` + `input_schema`，切换时只需一次性编写 `ToolSpec → LangChain tool` 转换器，全部节点复用。
- 收敛判据、外层重试、验收测试均在执行器外部，不随执行器切换而变。

## 4. 配置契约（PAGENT_ 前缀，系统级）

| 配置项                                 | 默认值          | 说明                                                         |
| -------------------------------------- | --------------- | ------------------------------------------------------------ |
| `PAGENT_GRAPH_ENABLED`                 | `true`          | drafting 链路是否走 LangGraph；`false` 时回退旧 `drafting_leader`（迁移过渡期保留） |
| `PAGENT_GRAPH_CHECKPOINT_DIR`          | 空              | 非空时使用 `SqliteSaver` 落盘 checkpoint；为空用 `MemorySaver` |
| `PAGENT_GRAPH_PARALLEL`                | `true`          | 附图/摘要并行分支开关                                        |
| `PAGENT_GRAPH_STAGE_MAX_RETRIES`       | `2`             | 单阶段 review 重试上限                                       |
| `PAGENT_GRAPH_INTERRUPT_AFTER_OUTLINE` | `false`         | 大纲后 human-in-the-loop 中断开关（本阶段仅预留）            |
| `PAGENT_GRAPH_NODE_MAX_STEPS`          | `8`             | 节点内 ReAct 步数预算全局默认值                              |
| `PAGENT_GRAPH_NODE_STEP_OVERRIDES`     | 空              | 按节点覆写步数预算，如 `patent_searcher=12,description_writer_part2=16` |
| `PAGENT_GRAPH_NODE_EXECUTOR`           | `bounded_react` | 节点执行器选择：`bounded_react` ｜ `langchain_agent`（预留，待等价验证后开放） |

## 5. 迁移步骤（分阶段垂直切片）

### P1 — 线性平移

- 将 `drafting_leader.run` 的 for 循环 1:1 翻译为线性 `StateGraph`（不做并行、不做 check 节点拆分），节点函数以受限 ReAct 执行现有子代理 Prompt 与工具（§3.8），`markdown_merger` 可先用纯代码实现。
- 定义 `NodeExecutor` 接口并交付 `BoundedReActExecutor`；节点函数只依赖接口，不直接引用 `react_loop`。
- 验收：同一输入下产物 artifact 集合与旧链路一致；`PAGENT_GRAPH_ENABLED=false` 可完整回退。

### P2 — check 节点与重试边

- 抽出 `stage_check` 节点工厂，为全部 writer 节点挂 conditional edge 重试与降级出口。
- 验收：人为构造空产物时触发重试；超限触发降级出口且 `drafting_incomplete=true`。

### P3 — 并行分支

- `diagram_generator` / `abstract_writer` fan-out/fan-in。
- 验收：并行模式产物与顺序模式一致；`PAGENT_GRAPH_PARALLEL=false` 可退化。

### P4 — checkpoint 与断点续跑

- 接入 checkpointer，`thread_id = project_id`。
- 验收：在任意中间节点终止进程后 resume，已完成环节不重复调用 LLM。

### P5 — 观测性与进度流

- node 装饰器事件 + `astream(updates)` 进度流接入 `/agent` 响应。
- 验收：R8 事件表全部字段齐备，UI 可见逐环节进度。

## 6. 验收标准（整体）

- [ ]  默认配置下，输入技术交底书可产出 `05_final/complete_patent.md` 与 `05_final/summary_report.md`，目录结构符合 SPEC §3.1。
- [ ]  state 中不出现长正文；节点间仅传 artifact key。
- [ ]  断点续跑：中断后 resume 不重复已完成环节。
- [ ]  并行分支开启/关闭产物一致。
- [ ]  阶段失败重试封顶后正确降级，trace 完整。
- [ ]  节点内 ReAct 预算耗尽未产出 artifact 时返回失败并由外层重试，不发生内外双层质量重试嵌套。
- [ ]  `PAGENT_GRAPH_ENABLED=false` 时旧链路行为不变（回归测试通过）。
- [ ]  默认测试不触网、不落盘（内存 workspace + MemorySaver）。

## 7. 测试与验证

```bash
# 图结构与线性平移
conda run -n autoGLM pytest tests/test_drafting_graph.py

# 重试与降级
conda run -n autoGLM pytest tests/test_drafting_graph_review.py

# checkpoint 续跑
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py

# 全量编译检查
conda run -n autoGLM python -m compileall app tests
```

建议提交拆分：

```
feat(graph): 专利文书生成迁移至 LangGraph 线性图
feat(graph): 阶段审查重试边与降级出口
feat(graph): 附图/摘要并行分支
feat(graph): checkpoint 断点续跑与案件 thread 绑定
feat(obs): graph 节点观测事件与进度流
```

## 8. 风险与取舍

| 风险                                         | 影响                     | 缓解                                                         |
| -------------------------------------------- | ------------------------ | ------------------------------------------------------------ |
| LangGraph 版本 API 变动较快                  | 升级成本                 | 锁定版本；graph 构建集中在单一模块 `app/graph/drafting_graph.py` |
| 并行节点同时调 LLM 触发限流                  | 并行分支失败             | `PAGENT_GRAPH_PARALLEL=false` 退化开关；节点级重试           |
| 双链路并存期行为漂移                         | 回归困难                 | P1 起以产物对比测试锁定一致性；过渡期结束后删除旧链路        |
| 确定性图丧失局部任务灵活性                   | 「只重写权利要求」类需求 | 多入口点设计，按 `intent_router` 结果选择 entry point        |
| 每节点 ReAct 多次 LLM 决策调用推高成本与耗时 | 整案时长与 token 上升    | 步数预算封顶；`markdown_merger` 等简单节点退化为纯代码；后续可按节点评估降级为预取+单次调用 |

|      |      |      |
| ---- | ---- | ---- |
|      |      |      |
|      |      |      |
|      |      |      |
|      |      |      |