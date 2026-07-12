# R14 LangChain 节点执行层迁移计划

## 1. 范围与权威来源

本计划用于 R14：保留 R13 已完成的外层 LangGraph `StateGraph` 编排能力，将 drafting writer 节点内部执行从旧 `BoundedReActExecutor` / 子代理包装工具迁移为 LangChain `create_agent` + 节点 SOP + 真实工具白名单。

本轮只生成 / 更新：

- `tasks/plan.md`
- `tasks/todo.md`

不进入源码实现，不修改测试、依赖或配置，不提交。

## 2. 背景与边界

当前项目已完成 R13 外层 LangGraph 编排：`app/graph/drafting_graph.py` 已具备图节点、条件边、并行分支、checkpoint 与 `stage_check`。但 writer 节点内部仍通过 `BoundedReActExecutor` 调用单一子代理包装工具，`allowed_tools` 未真实生效，prompt 中也残留 `office_to_md`、MCP、子代理等旧语义。

R14 目标：

- drafting writer nodes 内部迁移为 LangChain `create_agent`。
- 建立节点级 SOP prompt 与真实工具白名单。
- 补齐 `file_extract` PDF / HTTPS URL / SSRF 防护。
- 将 progress streaming 改为真实 `graph.astream(..., stream_mode="updates")`。
- drafting 服务入口收口为 graph-only。
- 清理 drafting 旧 ReAct / subagent wrapper 依赖。

重要边界：

- R14 只迁移 drafting writer nodes，不迁移 QA ReAct。
- `react_loop.py` / `react_policy.py` 若仍被 QA import，本阶段不物理删除。
- 共享旧 ReAct 文件物理删除标记为 deferred / ask-first。
- `PAGENT_GRAPH_ENABLED` 的删除只针对 drafting 入口，不影响非 drafting workflow。

## 3. 依赖图

```text
P0 需求边界与 QA ReAct 风险确认
  └─ P1 LangChainAgentExecutor 骨架
      └─ P2 LangChain 工具封装与节点 whitelist
          ├─ P3 file_extract PDF/URL/SSRF
          └─ P4 writer nodes 切换 create_agent
              ├─ P5 真实 graph streaming
              │   └─ P6 服务入口 graph-only + UUID project_id
              ├─ P7 prompt SOP 重写 + markdown_merger 纯代码化
              │   └─ P8 drafting 旧 ReAct/subagent 依赖下线
              └─ P9 全量回归
```

可并行：P2 与 P3 可部分并行；P6 与 P7 可在 P4 后并行。P8 必须等 P4/P7 完成。P9 最后执行。

## 4. 分阶段计划

### P0 — 边界确认与基线检查

修改/产出：

- 生成 `tasks/plan.md` 与 `tasks/todo.md`。
- 明确 R14 只迁移 drafting writer nodes，不迁移 QA ReAct。
- 记录共享旧 ReAct 文件物理删除为 deferred / ask-first。

验收标准：

- 任务拆分清晰，后续每阶段可独立提交。
- QA ReAct 删除风险已明确记录为 deferred / ask-first。
- 不改业务代码。

验证：

```bash
conda run -n autoGLM pytest tests -k "qa or react"
```

### P1 — 新增 LangChainAgentExecutor 骨架

关键文件：

- `app/graph/langchain_executor.py`
- `app/graph/node_executor.py`
- `tests/test_langchain_model.py`

工作内容：

- 新增 `LangChainAgentExecutor`，封装 LangChain `create_agent`。
- 复用 `Budget`、`ExecutorResult`、`parse_node_step_overrides()`、`resolve_node_budget()`。
- 模型初始化使用 `init_chat_model`，读取 OpenAI 兼容 LLM 三件套。
- 缺少 LLM 配置或模型调用失败时显式失败，不生成 fallback artifact。
- 步数预算按 `recursion_limit = 2 * max_steps + 1` 换算。
- 测试中注入 fake / scripted chat model，默认不触网、不调用真实 LLM。

验收标准：

- fake model 下 executor 能返回成功 `ExecutorResult`。
- 失败、空输出、预算边界均有稳定结果。
- 不切换生产 graph 默认路径，不影响旧 graph / QA。

验证：

```bash
conda run -n autoGLM pytest tests/test_langchain_model.py
conda run -n autoGLM python -m compileall app tests scripts
```

### P2 — LangChain 工具封装与节点级 whitelist

关键文件：

- `app/orchestrator/tool_registry.py`
- `app/tools/draft_workspace.py`
- `app/tools/skill_loader.py`
- `app/tools/patent_search.py`
- `app/tools/file_extract.py`
- `tests/test_langchain_tools.py`

工作内容：

- 新增 LangChain tool builder，保留旧 ReAct `ToolSpec` registry 给 QA。
- 为 `draft_workspace`、`skill_loader`、`patent_search`、`file_extract` 提供 LangChain wrapper。
- 按节点生成工具 whitelist，writer 节点只获得必要工具。
- `allow_network=false` 或 SerpAPI key 缺失时，`patent_search` 不进入工具集。
- `patent_search` 规范化输出保留 `pdf` 字段。
- wrapper 复用现有 runner 与路径安全校验，不复制业务逻辑。

验收标准：

- LangChain tools 可被 fake agent 调用。
- 不可用工具不会注入节点工具集。
- QA 旧 registry 测试仍通过。
- 默认测试不访问真实网络。

验证：

```bash
conda run -n autoGLM pytest tests/test_langchain_tools.py tests/test_draft_workspace.py tests/test_skill_loader.py tests/test_patent_search.py
conda run -n autoGLM python -m compileall app tests scripts
```

### P3 — file_extract 增强 PDF、URL 与 SSRF 防护

关键文件：

- `app/tools/file_extract.py`
- `tests/test_file_extract.py`
- `tests/test_attachment_extract.py`
- `requirements.txt`（仅确需新增 PDF 依赖时）

工作内容：

- 保留现有 txt / md / docx / pptx 抽取能力。
- 新增 PDF 文本抽取；扫描件 / 空文本返回 `empty_extraction`。
- 新增 HTTPS URL 来源，受 `allow_network` 门控。
- SSRF 护栏：仅 HTTPS、拒绝私网 / 环回 / 链路本地 / metadata IP、重定向后复校验、限制 content-type / 体积 / 超时。
- URL 下载到系统临时目录，抽取后清理；原始 PDF 不进入 workspace。
- 同一 `project_id` 内按 URL hash 做临时缓存，缓存不跨案件。

验收标准：

- PDF、URL、SSRF 错误码测试覆盖。
- 默认测试使用 mock，不触网。
- 旧附件抽取测试继续通过。

验证：

```bash
conda run -n autoGLM pytest tests/test_file_extract.py tests/test_attachment_extract.py
conda run -n autoGLM python -m compileall app tests scripts
```

### P4 — writer nodes 切换到 LangChain create_agent

关键文件：

- `app/graph/drafting_nodes.py`
- `app/graph/langchain_executor.py`
- `app/orchestrator/tool_registry.py`
- `tests/test_drafting_graph.py`
- `tests/test_drafting_graph_parallel.py`

工作内容：

- `DraftingGraphNodes.run_stage()` 不再构造单个子代理 `ToolSpec`。
- 每个 writer node 构造：节点名 + SOP prompt + LangChain 工具 whitelist + budget。
- 调用 `LangChainAgentExecutor`，输出仍转成 graph state 的 artifact key。
- 保持 `stage_check` artifact 非空收敛机制不变。
- 并行节点使用各自工具集，互不共享消息态。
- 测试改用 fake executor / fake chat model，不依赖真实 LLM。

验收标准：

- drafting graph 单路径和并行测试通过。
- writer nodes 不再依赖 `app/tools/subagents`。
- LLM 配置缺失时显式失败，外层可重试 / 降级。
- QA ReAct 测试仍通过。

验证：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_parallel.py tests/test_langchain_model.py tests/test_langchain_tools.py
conda run -n autoGLM pytest tests -k "qa or react"
conda run -n autoGLM python -m compileall app tests scripts
```

### P5 — 真实 graph streaming 替换 trace replay

关键文件：

- `app/graph/drafting_graph.py`
- `tests/test_drafting_graph_streaming.py`

工作内容：

- 将 `stream_patent_drafting_graph_updates()` 改为消费 compiled graph 的 `astream(..., stream_mode="updates")`。
- 保留现有进度事件格式或提供兼容适配层。
- 不再先完整执行 `run_patent_drafting_graph()` 再回放 trace。
- 覆盖异常流、并行分支更新、checkpoint config 传递。

验收标准：

- 测试能证明事件来自 graph 执行过程，而不是结束后 trace replay。
- graph 旧回归、并行、checkpoint 不退化。

验证：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph_streaming.py tests/test_drafting_graph.py tests/test_drafting_graph_parallel.py tests/test_drafting_graph_checkpoint.py
conda run -n autoGLM python -m compileall app tests scripts
```

### P6 — 服务入口收口：graph only、UUID project_id、workspace 命名

关键文件：

- `app/services/agent_dispatch_service.py`
- `app/graph/drafting_graph.py`
- `app/tools/draft_workspace.py`
- 服务层相关测试

工作内容：

- 移除 drafting 服务对旧 `DraftingLeaderNode` 的 fallback。
- 删除 / 废弃 `PAGENT_GRAPH_ENABLED` 在 drafting 入口的分流语义。
- 未传 `project_id` 时生成纯 uuid，不再固定 `temp_default`。
- workspace 只在 `_build_workspace_dir()` 拼 `temp_` 前缀，避免 `temp_temp_`。
- 成功 final 或降级出口后成对清理 workspace / checkpoint；异常中断时成对保留。

验收标准：

- drafting 服务入口只走 graph。
- 默认 project_id 唯一且不含 `temp_` 前缀。
- 落盘目录不出现 `temp_temp_`。
- 旧 fallback 测试更新或删除。

验证：

```bash
conda run -n autoGLM pytest tests -k "agent_dispatch or dispatch or drafting_graph or draft_workspace"
conda run -n autoGLM python -m compileall app tests scripts
```

### P7 — Prompt 工具名对齐与 markdown_merger 两步化

关键文件：

- `app/prompts/subagents/*.py`
- `app/graph/drafting_nodes.py`
- prompt 相关测试

工作内容：

- Prompt 不做大改，只把 prompt 内工具名对齐为真实注册工具名。
- 移除或替换 `office_to_md`、MCP、subagent wrapper 等不存在或不再注册的旧工具名表述。
- 保留既有 prompt 主体语义，避免借 R14 做大规模 SOP 重写。
- `markdown_merger` 阶段内部分两步：
  1. 代码拼接：按固定顺序合并各章节，落盘 `complete_patent.md`；失败即节点失败。
  2. 只读评审：一次 LLM 调用，读取合并后全文 + 大纲，产出 `summary_report.md`。
- 只读评审报告内容包括：完整性核对、跨节一致性问题清单、给人审的关注点提示。
- 关键约束：只读评审只写报告，永不回写正文；发现问题也不触发自动重写，问题留给人审决断，避免额外质量重试层。

验收标准：

- prompt 中引用的工具名均能对应真实注册工具。
- prompt 中无 `office_to_md`、MCP、旧 subagent wrapper 等无效工具名残留。
- `markdown_merger` 代码拼接失败会使节点失败。
- `markdown_merger` 只读评审只产出 `summary_report.md`，不修改 `complete_patent.md`，也不触发自动重写。

验证：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_langchain_tools.py
conda run -n autoGLM python -m compileall app tests scripts
```

### P8 — drafting 旧 ReAct/subagent 依赖下线

关键文件：

- `app/graph/drafting_nodes.py`
- `app/orchestrator/tool_registry.py`
- `app/tools/subagents/*`
- `app/nodes/drafting_leader.py`
- `app/graph/node_executor.py`

工作内容：

- 清理 drafting 对 `BoundedReActExecutor` / `SourceArtifactPolicy` 的依赖。
- 清理 drafting 对 `app/tools/subagents` 的依赖。
- tool registry 不再为 drafting 注册子代理包装工具。
- 删除或停用旧 `drafting_leader.py`，但不删除 QA 仍使用的共享 ReAct 文件。
- 如果要物理删除 `react_loop.py` / `react_policy.py` / `prompts/react_policy.py`，需先确认 QA 迁移方案。

验收标准：

- drafting 路径不再 import / use 旧 ReAct 或 subagent wrapper。
- QA ReAct 测试仍通过。
- 旧共享 ReAct 文件删除状态记录为 deferred（如仍被 QA 使用）。

验证：

```bash
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_parallel.py
conda run -n autoGLM pytest tests -k "qa or react"
conda run -n autoGLM python -m compileall app tests scripts
```

### P9 — 全量回归与收口

工作内容：

- 全量测试与编译检查。
- 检查默认测试不触网、不调用真实 LLM。
- 检查敏感字段不进入日志 / trace / public config。
- 检查 R14 SPEC 验收项：工具调用 trace、state / checkpoint 无正文、artifact 缺失重试、断点续跑、实时进度流、file_extract URL 安全、workspace / checkpoint 生命周期。
- 如有新增依赖，确认 `requirements.txt` 已同步。

验收标准：

- `pytest` 全绿。
- compileall 通过。
- drafting graph 使用 LangChain `create_agent`。
- QA ReAct 未破坏。
- R14 物理删除共享旧 ReAct 文件若未执行，已记录为 deferred / 需确认项。

验证：

```bash
conda run -n autoGLM pytest
conda run -n autoGLM python -m compileall app tests scripts
```

## 5. 风险与 deferred 项

| 风险 / 决策 | 影响 | 处理方式 |
| --- | --- | --- |
| QA 仍依赖旧 ReAct | 物理删除 `react_loop.py` / `react_policy.py` 会破坏 QA | 本期只解除 drafting 依赖；共享旧 ReAct 删除 deferred / ask-first |
| LangChain `create_agent` API 变化 | executor 封装不稳定 | 集中封装在 `app/graph/langchain_executor.py`，测试使用 fake model |
| LLM 配置缺失 | 生产 writer node 无法执行 | 显式失败，不生成 fallback artifact |
| 工具 whitelist 不严格 | writer 节点可越权调用工具 | P2 引入节点级 whitelist 测试 |
| URL 抽取 SSRF | 安全风险 | P3 必须覆盖 HTTPS、DNS/IP、重定向、体积、类型和超时限制 |
| streaming 伪实时 | 仍可能是 trace replay | P5 测试证明事件来自执行过程 |
| graph-only 入口改动 | 旧 fallback 测试失效 | P6 更新或删除旧 fallback 测试，非 drafting workflow 不受影响 |

## 6. 最终验证汇总

每个阶段提交前运行对应 targeted tests；最终运行：

```bash
conda run -n autoGLM pytest
conda run -n autoGLM python -m compileall app tests scripts
```

所有 Python / pytest 命令必须使用 `conda run -n autoGLM`。
