- # 1. 背景

  R13 已将专利文书生成迁移到 LangGraph `StateGraph` 外层编排，但节点内部执行层仍是自研实现，且存在架构错位：

  - **Prompt 层级错位**：R12 子代理 prompt（源自参考项目 PatentWriterBot）是为多步 ReAct 运行编写的 SOP（指挥 LLM 调用 `patent_search`、workspace 读写等工具），但实际只被用作子代理工具内部**单发 `generate` 调用**的 system prompt——LLM 没有任何工具句柄，prompt 中的操作步骤不可执行。
  - **节点决策层是假 ReAct**：`BoundedReActExecutor` 的主 policy 与降级 policy 均硬编码为 `SourceArtifactPolicy`（确定性策略，`driver="heuristic"`），与 LLM 配置无关；节点工具集只有子代理包装工具一个。SPEC 定义的每节点工具白名单（`allowed_tools`）为死配置，`graph_node_step_overrides` 差异化步数预算无实际意义。
  - **幽灵工具（核验修正：实为「半幽灵」）**：`app/tools/office_to_md.py` 与 `app/tools/file_extract.py` 是 R10 已落地的附件抽取模块（txt/md 直读、docx=mammoth、pptx=python-pptx），但只被 `attachment_service` 在上传入口内部调用，**从未注册进 `tool_registry` 成为 agent 可调用工具**；且不支持 PDF、不支持 URL 拉取。参考项目「检索 → 取 PDF 全文 → 学写作风格」链路因此断在中间（对照 PatentWriterBot：SerpAPI 检索结果自带 pdf 链接 → markitdown-mcp 转全文）。
  - **LLM 仅出现在一个位置**：子代理工具 `_generate` 的单发调用，失败时静默回退 `_fallback_content`。

  **代码核验补充（基于当前 main）**：外层基座真实可用——`requirements.txt` 已含 `langgraph==1.0.5` / `langgraph-checkpoint-sqlite==3.0.1`；`StateGraph` 条件边（retry / continue / degrade）、`MemorySaver`/`SqliteSaver` checkpointer（`_build_checkpointer` 按 `graph_checkpoint_dir` 切换）、`NodeExecutor` Protocol / `Budget` / `ExecutorResult`、`draft_workspace` 的 list/merge、Markdown 版 `skill_loader` 均已实现，R14 可直接依赖。两处 R13 声称完成但实为半成品，纳入本期范围：

  1. 进度流是伪流：`stream_patent_drafting_graph_updates` 先同步跑完整图、再回放过滤后的 trace_events，并非真 `astream(updates)` 实时流。
  2. SPEC §3.3 节点工具白名单表从未生效：节点实际只持有单一子代理包装工具，白名单为死配置。

  SPEC / R13 PRD 已预留 `LangChainAgentExecutor`（封装 `create_agent`）作为第二执行器方向，本 PRD 将其升级为唯一执行器并全面下线自研 ReAct 循环。

  # 2. 目标

  - 每个 writer 节点内部为一次真实的受限 agent 运行：`create_agent`（LangChain）+ 节点 SOP prompt + 节点工具白名单，LLM 按 SOP 多步调用真实工具完成读材料 → 写作 → 落盘 artifact。
  - R12 子代理 prompt 上提为节点 SOP prompt，工具引用对齐真实注册工具（`draft_workspace` / `skill_loader` / `patent_search` / `file_extract`）。
  - `file_extract` 工具化：为现有 R10 抽取模块补 PDF 分支与 URL 下载来源（受 `allow_network` 门控），注册进 `tool_registry`，复原「检索 → 取专利全文 → 学写作风格」完整链路；`patent_search` 证据规范化输出保留 SerpAPI `pdf` 链接字段。
  - 删除子代理工具包装层与 R12 leader 旧链路，删除自研 `react_loop` / `react_policy` / `SourceArtifactPolicy` 双轨结构。
  - 模型接入统一为 `init_chat_model`（OpenAI 兼容端点），依赖原生 function calling。
  - 保持外层收敛契约不变：节点产物校验（artifact 存在且非空）+ `stage_check` 重试/降级出口。

  # 3. 非目标

  - 不改外层 graph 拓扑（9 阶段顺序、并行分支、checkpoint 断点续跑语义不变）。
  - 不改 `draft_workspace` / `skill_loader` / `patent_search` 的 runner 本体逻辑（仅换工具包装形态）。
  - QA 节点 ReAct 链路暂不迁移（第二批独立切片）。
  - 不引入 MCP / `langchain-mcp-adapters`。
  - 不做联网集成测试默认化（保持默认离线）。

  # 4. 关键设计决策

  ## 4.1 短结果契约拆为三层

  | 层                   | 约定                                                         |
  | -------------------- | ------------------------------------------------------------ |
  | 消息层（节点内部）   | `ToolMessage` 携带 artifact 全文，不截断；节点结束即丢弃，不进 checkpoint |
  | state 层（节点之间） | 仍只传 artifact key，不携带长正文；checkpoint 粒度 = 节点级重跑 |
  | trace 层             | 只记长度 / 工具名 / 步数 / token 用量，不落正文              |

  上下文成本对策：SOP 明确「每份文档只读一次」；长上下文节点（如 `description_writer_part2`）启用消息裁剪 middleware——**触发阈值**：消息累计 token 超过节点 token 预算的 60%；**保留策略**：保 system prompt + 最近 4 轮工具往返（轮数可按节点覆写）；被裁内容不丢失——LLM 可经 `draft_workspace` get 重新读取；token 预算按节点差异化配置。

  ## 4.2 收敛判据外置

  不信任 LLM 自报完成。节点函数在 agent 运行结束后校验目标 artifact 存在且非空；缺失即节点失败 → 外层 `stage_check` 重试，封顶后降级出口置 `drafting_incomplete=true`。内层不做质量重试，避免双层重试嵌套。

  ## 4.3 降级策略变更

  删除 heuristic 静默降级。LLM 配置缺失或调用失败时**快速失败**并显式报错，不再产出 fallback 占位内容。离线测试用 LangChain fake chat model（脚本化 tool_calls）替代 `FakeLLMClient`。

  ## 4.4 工具门控

  构建节点工具集时**剔除未生效工具**（如 `serpapi_api_key` 缺失 / `allow_network=false` 时的 `patent_search`），并在 SOP 中注明检索能力可缺席时的写作策略，避免 LLM 重试不可用工具烧掉步数预算。

  # 5. 范围

  **新增 / 重写**

  - `app/graph/langchain_executor.py`（或等价位置）：`create_agent` 封装，实现 `NodeExecutor` 接口；步数上限用 `recursion_limit` 承接，**换算公式 `recursion_limit = 2 × max_steps + 1`**（LangGraph 按 superstep 计数，一个「步」= 一次 LLM 决策 + 一次工具执行占两个 superstep，直接透传会使预算缩水一半；`STEP_OVERRIDES` 的「步」语义保持不变）；token / 超时用 middleware 或节点函数外层计时承接。
  - 工具层：`draft_workspace`（get / put / list / merge）、`skill_loader`、`patent_search` 用 `@tool` / `StructuredTool` 包装；保留路径安全校验。
  - 模型层：`init_chat_model` 接入 OpenAI 兼容端点；结构化输出场景（`input_parser` → `parsed_info.json`）用 structured output。
  - `app/tools/file_extract.py` 增强并工具化：新增 PDF 解析分支（markitdown 或 pypdf，纯 pip 库，不违反 R11「不引 MCP」约定）与 URL 下载来源（`allow_network` 门控 + **SSRF 护栏**（仅允许 https；DNS 解析后拒绝私网 / 环回地址；重定向后重新校验）+ content-type / 体积 / 超时校验，下载至 `tempfile` 系统临时目录后走既有抽取分派，抽取完成即清理，**PDF 原始文件不进 workspace / 附件目录，只有抽取出的 markdown 经 `draft_workspace` 落为 artifact**（如 `02_research/`，与内存工作区模式兼容）；同 run 内按 URL hash 做/临时缓存，避免 stage 重试重复下载——**缓存作用域 = project_id 级，不跨案件**；并行节点撞同一 URL 时不加锁、容忍重复下载（下载幂等，best-effort 省流量不引入锁竞争））；注册 `ToolSpec(name="file_extract")`，输入 `{url | attachment_id, sections?, max_chars?}`（`sections` 可选 abstract / claims / description，按标题启发式切分、缺省全篇；风格分析场景 SOP 指定 sections，避免整篇专利塞入上下文，也避免 `max_chars` 截断后风格指南只基于开头部分）；错误码 `network_disabled` / `download_failed` / `unsupported_type` / `empty_extraction`（扫描件 PDF 抽出空文本必须显式报错，不得空成功）；沿用 R10 字符截断 + `truncated` 约定与既有 `AttachmentExtractionError` 体系。
  - Prompt：`app/prompts/subagents/*` 逐一改写——工具名对齐注册工具（`office_to_md / file_extract` 统一为注册名 `file_extract`，参数改为传 URL / attachment_id）；「下载专利 PDF 转 markdown」步骤在 `file_extract` 工具化后变为可执行，予以保留；仍不可执行的表述删除；保留写作语义。
  - 观测性：callback handler 将 LangChain 事件映射回 R8 事件表（`react_step` / `llm_call` 等，含 token_usage / driver / fallback_used 语义等价物）。

  **删除**

  - `app/nodes/drafting_leader.py`（R12 旧链路）及 `PAGENT_GRAPH_ENABLED` 开关（graph 成为唯一链路）。
  - `app/tools/subagents/` 子代理工具包装层（`SUBAGENT_DEFINITIONS` 中 `allowed_tools` / 步数预算迁移为节点配置）。
  - `app/orchestrator/react_loop.py`、`app/orchestrator/react_policy.py`、`app/graph/node_executor.py` 中 `SourceArtifactPolicy` / `BoundedReActExecutor`。
  - `app/prompts/react_policy.py` 决策 schema（drafting 链路部分）。

  **特殊节点**

  - `markdown_merger`：纯代码节点（确定性拼接 + 汇总），不走 agent。
  - `description_writer_part2`：验证 workspace merge 工具语义，SOP 覆盖两段合并流程。
  - `patent_searcher`：工具白名单 = `patent_search + file_extract + draft_workspace + skill_loader`；工具门控缺席分支 + 检索证据缺失时的写作降级说明（风格指南退回 skill 文档 / 本地范文承接，不得凭空编造「已检索」结论）；SOP 约定全文获取失败处理：`file_extract` 返回 `empty_extraction` / `download_failed` 时换下一篇候选专利，**最多尝试 3 篇**，全部失败则按检索证据缺失分支降级；禁止对同一 URL 重复重试烧步数预算。

  # 6. 配置

  | 配置                                   | 默认     | 说明                                                         |
  | -------------------------------------- | -------- | ------------------------------------------------------------ |
  | PAGENT_LLM_BASE_URL / MODEL / API_KEY  | 空       | 缺失时节点快速失败（不再静默降级）                           |
  | PAGENT_GRAPH_NODE_MAX_STEPS            | 沿用     | 按 `2n+1` 换算为 recursion_limit（「步」语义不变）           |
  | PAGENT_GRAPH_NODE_STEP_OVERRIDES       | 沿用     | 按节点覆写，迁移后首次真实生效                               |
  | PAGENT_GRAPH_NODE_TOKEN_OVERRIDES      | 新增     | 按节点累计 token 预算（长上下文节点调大）。**超限语义**：中断本次 agent 运行、计为节点失败进外层 `stage_check` 重试；预算按 attempt 重置，总成本由 `graph_stage_max_retries` 封顶 |
  | PAGENT_ALLOW_NETWORK / SERPAPI_API_KEY | 沿用     | 决定 patent_search 是否进入节点工具集                        |
  | PAGENT_GRAPH_ENABLED                   | **删除** | 旧链路下线，graph 为唯一链路                                 |

  `project_id="temp_default"` 硬编码一并修复：每次任务生成独立 uuid，杜绝跨案件 workspace 串数据。**workspace 生命周期与 checkpoint 成对绑定**：仅在成功产出 final 或走降级出口后才成对清理 workspace 与 checkpoint；异常中断态两者成对保留供 resume（resume 依赖 artifact 存在性判定，先清 workspace 会导致全部重跑）；孤儿目录由兜底任务按保留期（默认 7 天）回收。**连带修复目录双前缀 bug（代码核验新发现）**：`draft_workspace._build_workspace_dir` 落盘路径为 `f"temp_{project_id}"`，与入口默认 `project_id="temp_default"` 叠加会生成 `temp_temp_default/`（[plan.md](http://plan.md) 已标注该风险但未修）——统一命名策略：project_id 只存纯 uuid，`temp_` 前缀仅在 workspace 一处拼接。

  另：`graph_interrupt_after_outline` 现为纯占位配置（无任何消费代码），本期不实现 human-in-the-loop，保留占位并在 docstring 标注「未生效」。

  # 7. 分阶段交付

  - **P0 — 前置验证（硬前提）**：`init_chat_model` 连通现有 OpenAI 兼容端点，验证原生 function calling（多工具 / 参数 schema 遵循 / 并行调用）。不通过则整体方案重估（需保留 JSON 解析层）。
  - **P1 — 工具层**：`draft_workspace` / `skill_loader` / `patent_search` 的 LangChain 包装 + `file_extract` 增强（PDF 分支 + URL 来源）与注册 + 单测（fake 注入，不触网不落盘；真实下载用例走 `@pytest.mark.network` opt-in，沿用 R10 测试分层约定）。
  - **P2 — 单节点试点**：`outline_generator`（工具最少）跑通 create_agent 全链路：读 artifact → 多步写作 → 落盘 → 外层校验；SOP prompt 改写模板在此定型。
  - **P3 — 全节点铺开**：其余 writer 节点复制模式；`patent_searcher` 门控分支；`markdown_merger` 纯代码化；`description_writer_part2` merge 验证。
  - **P4 — 护栏**：token / 超时预算 middleware；callback 观测映射；消息裁剪策略。
  - **P5 — 清理与回归**：删除旧链路与自研 ReAct 全部代码；测试迁移 fake chat model；产物级回归——判定分两层：结构断言自动化（9 类 artifact 齐全非空 + 必备章节标题存在），质量对比用 ragas / LLM judge 评分作参考、人工抽查 1 例定案；**进度流转真**——将 `stream_patent_drafting_graph_updates` 从「跑完后回放 trace_events」改为消费 `graph.astream(..., stream_mode="updates")` 的实时逐节点进度。

  # 8. 验收标准

  - [ ]  默认配置 + LLM 三件套齐全时，输入技术交底书产出 `05_final/complete_patent.md` 与 `05_final/summary_report.md`，目录结构符合 SPEC §3.1。
  - [ ]  节点 trace 中出现真实多步工具调用序列（`draft_workspace` / `skill_loader` / `patent_search`），且 LLM 决策来源可见（等价 `driver="llm"`），不再出现单一子代理工具调用。
  - [ ]  state / checkpoint / trace 中不出现长正文；节点间仅传 artifact key。
  - [ ]  节点产物缺失时外层 `stage_check` 重试；封顶后降级出口 `drafting_incomplete=true`；内层无质量重试。
  - [ ]  LLM 配置缺失 / 调用失败时显式报错，无静默 fallback 占位产物。
  - [ ]  `serpapi_api_key` 缺失时 `patent_search` 不进入工具集，`patent_searcher` 节点按降级 SOP 完成且 trace 标注检索缺席。
  - [ ]  断点续跑：中断后 resume 不重复已完成节点（按 artifact 存在性判定）。
  - [ ]  默认 `pytest` 全绿、不触网、不落盘；旧链路代码与测试全部移除。
  - [ ]  prompt 中工具引用全部对齐已注册工具名，无未注册工具引用残留。
  - [ ]  联网 + serpapi 配置齐全时，`patent_searcher` 经 `file_extract` 取到至少 1 篇专利全文，产出基于真实全文的风格指南；trace 可见 `patent_search → file_extract` 工具序列。
  - [ ]  落盘 workspace 目录为 `temp_[uuid]/`，不出现 `temp_temp_` 双前缀。
  - [ ]  `/agent` 进度为图执行过程中的实时逐节点事件，而非执行结束后的回放。
  - [ ]  `file_extract` 拒绝非 https / 私网地址 URL（离线单测覆盖，不触网）。
  - [ ]  token 预算超限中断节点并进入外层 `stage_check` 重试（fake chat model 用例覆盖）。
  - [ ]  异常中断后 workspace 与 checkpoint 成对保留，resume 成功；成功完成后两者成对清理。

  # 9. 风险与取舍

  | 风险                                                       | 应对                                                         |
  | ---------------------------------------------------------- | ------------------------------------------------------------ |
  | 端点不支持原生 function calling                            | P0 前置验证一票否决；不通过则回退「保留 JSON 解析层」方案    |
  | 成本放大（每节点 1 次 → 6-16 次 LLM 调用 × 9 节点 × 重试） | 差异化 token / 步数预算；SOP 约束单次读取；merger 纯代码     |
  | ToolMessage 全文导致节点内上下文膨胀                       | 消息裁剪 middleware；每文档只读一次；长上下文节点单独预算    |
  | 删除 heuristic 降级后可用性下降                            | 快速失败 + 显式错误优于静默垃圾产物；离线测试改用 fake chat model 保障 CI |
  | 删除旧链路失去回退                                         | 产物级回归测试在 P5 删除前完成基线对比；发布前保留一个 tag 可回滚 |
  | 违反 R11「不新增 langchain 系依赖」约定                    | 本 PRD 作为决策记录正式推翻该约定，SPEC 同步更新。核验修正：`langgraph==1.0.5` 已是运行时依赖，`langchain-openai==0.3.35` 已在 requirements（当前仅 ragas 评测脚本使用）；R14 实际新增的是 `langchain`（create_agent）首次进入 app 运行时代码路径 |

  # 10. 边界

  **Always**

  - 收敛判据以 artifact 落盘为准，永不信任 LLM 自报完成。
  - trace 脱敏：只记长度 / 计数 / 工具名 / token 用量。
  - 单测默认离线：fake chat model + 内存 workspace。
  - workspace key 路径安全校验保留。

  **Never**

  - 不在 graph state / checkpoint 中存放正文。
  - 不做内外双层质量重试嵌套。
  - 不静默降级产出占位内容。
  - 不引入 MCP 依赖。
  - 节点内层 agent 不与外层 graph 共享 checkpointer / state：内层以黑盒 invoke 运行，消息态节点结束即弃，不进外层 checkpoint。