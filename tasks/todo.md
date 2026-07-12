# R14 Todo

## P0 边界与计划

依赖：R14 需求与 `SPEC.md`。

任务清单：

- [x] 创建 / 更新 `tasks/plan.md` 与 `tasks/todo.md`。
- [x] 确认 R14 只迁移 drafting writer nodes，不迁移 QA ReAct。
- [x] 记录共享旧 ReAct 文件物理删除为 deferred / ask-first。
- [x] 运行 QA / ReAct 基线测试。

验收标准：

- 任务拆分清晰，后续每阶段可独立提交。
- QA ReAct 删除风险已明确记录为 deferred / ask-first。
- 本阶段不修改业务代码。

验证命令：

```bash
conda run -n autoGLM pytest tests -k "qa or react"
```

建议提交信息：

```text
docs(graph): 规划 R14 LangChain 节点迁移
```

---

## P1 LangChain 执行器

依赖：P0。

任务清单：

- [x] 新增 `app/graph/langchain_executor.py`。
- [x] 实现 `LangChainAgentExecutor`。
- [x] 接入 `init_chat_model`。
- [x] 复用 `Budget`、`ExecutorResult`、`parse_node_step_overrides()`、`resolve_node_budget()`。
- [x] 实现 `recursion_limit = 2 * max_steps + 1`。
- [x] LLM 配置缺失 / 调用失败显式失败。
- [x] 空输出返回稳定失败结果，不生成 fallback artifact。
- [x] 新增 `tests/test_langchain_model.py`。
- [x] 用 fake / scripted chat model 覆盖成功、失败、空输出、预算边界。
- [x] 运行 `conda run -n autoGLM pytest tests/test_langchain_model.py`。
- [x] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- fake model 下 executor 能返回成功 `ExecutorResult`。
- 失败、空输出、预算边界均有稳定结果。
- 不切换生产 graph 默认路径，不影响旧 graph / QA。

建议提交信息：

```text
feat(graph): 增加 LangChain 节点执行器
```

---

## P2 LangChain 工具封装

依赖：P1。

任务清单：

- [x] 新增 LangChain tool builder。
- [x] 保留旧 ReAct `ToolSpec` registry 给 QA。
- [x] 包装 `draft_workspace`。
- [x] 包装 `skill_loader`。
- [x] 包装 `patent_search`。
- [x] 包装 `file_extract`。
- [x] 实现节点级 whitelist。
- [x] `patent_search` 保留 `pdf` 字段。
- [x] `allow_network=false` 时剔除 `patent_search`。
- [x] SerpAPI key 缺失时剔除 `patent_search`。
- [x] 新增 `tests/test_langchain_tools.py`。
- [x] 覆盖 LangChain tools 可被 fake agent 调用。
- [x] 覆盖不可用工具不会注入节点工具集。
- [x] 运行 `conda run -n autoGLM pytest tests/test_langchain_tools.py tests/test_draft_workspace.py tests/test_skill_loader.py tests/test_patent_search.py`。
- [x] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- LangChain tools 可被 fake agent 调用。
- 不可用工具不会注入节点工具集。
- QA 旧 registry 测试仍通过。
- 默认测试不访问真实网络。

建议提交信息：

```text
feat(tools): 增加 LangChain 工具白名单
```

---

## P3 file_extract 增强

依赖：P2 可部分并行。

任务清单：

- [x] 保留现有 txt / md / docx / pptx 抽取能力。
- [x] 增加 PDF 抽取。
- [x] 扫描件 / 空 PDF 返回 `empty_extraction`。
- [x] 增加 HTTPS URL 抽取。
- [x] URL 抽取受 `allow_network` 门控。
- [x] 实现仅允许 HTTPS。
- [x] 拒绝私网 / 环回 / 链路本地 / metadata IP。
- [x] 重定向后复校验目标地址。
- [x] 实现 content-type 限制。
- [x] 实现响应体积限制。
- [x] 实现下载超时限制。
- [x] URL 下载到系统临时目录，抽取后清理。
- [x] 原始 PDF 不进入 workspace。
- [x] 同一 `project_id` 内按 URL hash 做临时缓存。
- [x] 确保缓存不跨案件。
- [x] 新增 / 更新 `tests/test_file_extract.py`。
- [x] 保持 `tests/test_attachment_extract.py` 通过。
- [x] 如新增 PDF 依赖，同步更新 `requirements.txt`。
- [x] 运行 `conda run -n autoGLM pytest tests/test_file_extract.py tests/test_attachment_extract.py`。
- [x] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- PDF、URL、SSRF 错误码测试覆盖。
- 默认测试使用 mock，不触网。
- 旧附件抽取测试继续通过。

建议提交信息：

```text
feat(tools): 增强文件抽取安全能力
```

---

## P4 writer nodes 迁移

依赖：P2、P3。

任务清单：

- [x] `DraftingGraphNodes.run_stage()` 改用 `LangChainAgentExecutor`。
- [x] 移除 writer nodes 对单个子代理 `ToolSpec` 的调用。
- [x] 按节点注入 SOP prompt。
- [x] 按节点注入 LangChain 工具白名单。
- [x] 按节点解析和传入 budget。
- [x] 输出继续转为 graph state artifact key。
- [x] 保持 `stage_check` artifact 非空收敛语义。
- [x] 并行节点使用各自工具集，互不共享消息态。
- [x] 更新 graph fake executor / fake chat model 测试。
- [x] 确认 LLM 配置缺失时显式失败，外层可重试 / 降级。
- [x] 确认 QA ReAct 测试通过。
- [x] 运行 `conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_parallel.py tests/test_langchain_model.py tests/test_langchain_tools.py`。
- [x] 运行 `conda run -n autoGLM pytest tests -k "qa or react"`。
- [x] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- drafting graph 单路径和并行测试通过。
- writer nodes 不再依赖 `app/tools/subagents`。
- LLM 配置缺失时显式失败，外层可重试 / 降级。
- QA ReAct 测试仍通过。

建议提交信息：

```text
feat(graph): 迁移文书节点到 LangChain agent
```

---

## P5 真实 graph streaming

依赖：P4。

任务清单：

- [ ] `stream_patent_drafting_graph_updates()` 改用 `graph.astream(..., stream_mode="updates")`。
- [ ] 保持现有进度事件格式兼容，或提供明确适配层。
- [ ] 删除先完整执行 `run_patent_drafting_graph()` 再回放 trace 的逻辑。
- [ ] 覆盖异常流。
- [ ] 覆盖并行分支更新流。
- [ ] 覆盖 checkpoint config 传递。
- [ ] 新增 / 更新 `tests/test_drafting_graph_streaming.py`。
- [ ] 验证事件来自 graph 执行过程，而不是结束后 trace replay。
- [ ] 运行 `conda run -n autoGLM pytest tests/test_drafting_graph_streaming.py tests/test_drafting_graph.py tests/test_drafting_graph_parallel.py tests/test_drafting_graph_checkpoint.py`。
- [ ] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- 测试能证明事件来自 graph 执行过程，而不是结束后 trace replay。
- graph 旧回归、并行、checkpoint 不退化。

建议提交信息：

```text
feat(graph): 使用真实图更新流
```

---

## P6 服务入口收口

依赖：P5。

任务清单：

- [ ] 移除 drafting 服务对旧 `DraftingLeaderNode` 的 fallback。
- [ ] drafting 服务入口 graph-only。
- [ ] 删除 / 废弃 `PAGENT_GRAPH_ENABLED` 在 drafting 入口的分流语义。
- [ ] 未传 `project_id` 时生成纯 uuid。
- [ ] 默认 project_id 不再固定 `temp_default`。
- [ ] 修复 `temp_temp_` workspace 命名问题。
- [ ] workspace 只在 `_build_workspace_dir()` 拼 `temp_` 前缀。
- [ ] 成功 final 后 workspace 与 checkpoint 成对清理。
- [ ] 降级出口后 workspace 与 checkpoint 成对清理。
- [ ] 异常中断后 workspace 与 checkpoint 成对保留。
- [ ] 更新或删除旧 fallback 测试。
- [ ] 运行 `conda run -n autoGLM pytest tests -k "agent_dispatch or dispatch or drafting_graph or draft_workspace"`。
- [ ] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- drafting 服务入口只走 graph。
- 默认 project_id 唯一且不含 `temp_` 前缀。
- 落盘目录不出现 `temp_temp_`。
- 旧 fallback 测试更新或删除。

建议提交信息：

```text
refactor(graph): 收口文书生成服务入口
```

---

## P7 Prompt 工具名对齐与 merger 两步化

依赖：P4，可与 P6 并行。

任务清单：

- [ ] 不大改 prompt 主体语义，仅校正工具名。
- [ ] 盘点 prompt 中引用的工具名。
- [ ] 将 prompt 内工具名对齐真实注册工具。
- [ ] 删除或替换 `office_to_md` 残留工具名。
- [ ] 删除或替换 MCP 残留工具名。
- [ ] 删除或替换 subagent wrapper 旧工具名表述。
- [ ] 为工具名对齐增加 prompt 测试或快照断言。
- [ ] `markdown_merger` 阶段拆成代码拼接与只读评审两步。
- [ ] 代码拼接按固定顺序合并章节。
- [ ] 代码拼接落盘 `complete_patent.md`。
- [ ] 代码拼接失败即节点失败。
- [ ] 只读评审执行一次 LLM 调用。
- [ ] 只读评审读取合并后全文 + 大纲。
- [ ] 只读评审产出 `summary_report.md`。
- [ ] `summary_report.md` 包含完整性核对。
- [ ] `summary_report.md` 包含跨节一致性问题清单。
- [ ] `summary_report.md` 包含给人审的关注点提示。
- [ ] 确保只读评审永不回写正文。
- [ ] 确保只读评审发现问题也不触发自动重写。
- [ ] 确保问题留给人审决断，不引入额外质量重试层。
- [ ] 运行 `conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_langchain_tools.py`。
- [ ] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- prompt 中引用的工具名均能对应真实注册工具。
- prompt 中无 `office_to_md`、MCP、旧 subagent wrapper 等无效工具名残留。
- `markdown_merger` 代码拼接失败会使节点失败。
- `markdown_merger` 只读评审只产出 `summary_report.md`，不修改 `complete_patent.md`，也不触发自动重写。

建议提交信息：

```text
refactor(prompt): 对齐文书节点工具名
```

---

## P8 旧 drafting 链路下线

依赖：P4、P7。

任务清单：

- [ ] drafting 不再依赖 `BoundedReActExecutor`。
- [ ] drafting 不再依赖 `SourceArtifactPolicy`。
- [ ] drafting 不再依赖 `app/tools/subagents`。
- [ ] tool registry 不再给 drafting 注册子代理工具。
- [ ] 删除或停用旧 `drafting_leader.py`。
- [ ] QA 仍使用的共享旧 ReAct 文件不物理删除，除非另行确认。
- [ ] 如需物理删除 `react_loop.py`，先确认 QA 迁移方案。
- [ ] 如需物理删除 `react_policy.py`，先确认 QA 迁移方案。
- [ ] 如需物理删除 `prompts/react_policy.py`，先确认 QA 迁移方案。
- [ ] 运行 `conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_parallel.py`。
- [ ] 运行 `conda run -n autoGLM pytest tests -k "qa or react"`。
- [ ] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。

验收标准：

- drafting 路径不再 import / use 旧 ReAct 或 subagent wrapper。
- QA ReAct 测试仍通过。
- 旧共享 ReAct 文件删除状态记录为 deferred（如仍被 QA 使用）。

建议提交信息：

```text
refactor(graph): 下线文书旧 ReAct 链路
```

---

## P9 全量回归

依赖：P8。

任务清单：

- [ ] 运行 `conda run -n autoGLM pytest`。
- [ ] 运行 `conda run -n autoGLM python -m compileall app tests scripts`。
- [ ] 检查默认测试不触网。
- [ ] 检查默认测试不调用真实 LLM。
- [ ] 检查 state / checkpoint / trace 不含长正文。
- [ ] 检查敏感字段不进日志 / trace / public config。
- [ ] 检查工具调用 trace。
- [ ] 检查 artifact 缺失重试。
- [ ] 检查断点续跑。
- [ ] 检查实时进度流。
- [ ] 检查 file_extract URL 安全。
- [ ] 检查 workspace / checkpoint 生命周期。
- [ ] 如有新增依赖，确认 `requirements.txt` 已同步。
- [ ] 检查 R14 物理删除共享旧 ReAct 文件若未执行，已记录为 deferred / 需确认项。

验收标准：

- `pytest` 全绿。
- compileall 通过。
- drafting graph 使用 LangChain `create_agent`。
- QA ReAct 未破坏。
- 默认测试不触网、不调用真实 LLM。

建议提交信息：

```text
test(graph): 完成 R14 LangChain 迁移回归
```
