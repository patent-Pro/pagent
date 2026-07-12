# Pagent R14 节点执行层 LangChain/LangGraph 迁移规格说明

## 1. Objective

### 1.1 目标

将 `patent_drafting` 专利文书生成链路的节点内部执行层，从自研 ReAct / 子代理包装工具迁移为 LangChain `create_agent` 驱动的真实受限 agent 运行。外层继续使用 R13 已落地的 LangGraph `StateGraph` 编排、条件边、checkpoint / resume 与阶段审查机制；内层由节点 SOP prompt、节点工具白名单和 OpenAI 兼容 function calling 共同完成多步读写与产物落盘。

核心目标：

- writer 节点内部统一使用 `create_agent`，由 LLM 按 SOP 多步调用真实工具完成读材料、写作、落盘 artifact。
- R12 子代理 prompt 上提并改写为节点 SOP prompt，工具引用全部对齐已注册工具：`draft_workspace`、`skill_loader`、`patent_search`、`file_extract`。
- 删除子代理工具包装层、旧 `drafting_leader` 链路、自研 `react_loop` / `react_policy` / `SourceArtifactPolicy` / `BoundedReActExecutor`。
- 模型接入统一为 LangChain `init_chat_model`，使用 OpenAI 兼容端点与原生 function calling。
- `file_extract` 工具化并增强 PDF 与 HTTPS URL 来源，补齐「检索 → 取专利全文 → 学写作风格」链路。
- 节点工具白名单真实生效，并按配置剔除不可用工具，避免 LLM 对缺席能力反复重试。
- 保持外层收敛契约不变：节点产物以 artifact 存在且非空为准，不信任 LLM 自报完成。
- `/agent` 进度流改为消费 `graph.astream(..., stream_mode="updates")` 的实时逐节点事件，而不是执行结束后回放 trace。

完成标准：

- 默认配置 + LLM 三件套齐全时，输入技术交底书产出 `05_final/complete_patent.md` 与 `05_final/summary_report.md`。
- trace 中出现真实多步工具调用序列，包含 `draft_workspace` / `skill_loader` / `patent_search` / `file_extract` 中的实际可用工具。
- 节点 trace 可见 LLM 决策来源，不再出现单一子代理包装工具调用或 `driver="heuristic"`。
- state / checkpoint / trace 中不出现长正文，节点间只传 artifact key。
- 节点产物缺失时进入外层 `stage_check` 重试；封顶后降级出口设置 `drafting_incomplete=true`。
- LLM 配置缺失或调用失败时显式失败，不静默生成 fallback 占位产物。
- `serpapi_api_key` 缺失或 `allow_network=false` 时，`patent_search` 不进入节点工具集，`patent_searcher` 按降级 SOP 完成。
- 断点续跑按 artifact 存在性判定，不重复已完成节点。
- 默认 `pytest` 全绿，不触网，不调用真实外部 LLM。
- prompt 中无未注册工具引用残留。
- workspace 落盘目录为 `temp_[uuid]/`，不出现 `temp_temp_` 双前缀。

### 1.2 目标用户

- 发明人 / 专利代理人：提交技术交底书后获得可审阅的专利申请文件辅助初稿。
- 专利文书生成链路维护者：获得真实可观测、可限额、可恢复的多步 agent 节点执行能力。
- 后续开发者：在稳定 LangGraph 外层编排上扩展节点 SOP、工具白名单、观测性和联网检索能力。

### 1.3 非目标

- 不改外层 graph 拓扑：9 阶段顺序、并行分支、checkpoint 断点续跑语义不变。
- 不迁移 QA 节点 ReAct 链路，本期仅覆盖 drafting writer 节点。
- 不引入 MCP 或 `langchain-mcp-adapters`。
- 不默认开启联网集成测试。
- 不实现 human-in-the-loop；`graph_interrupt_after_outline` 继续作为未生效占位配置并标注说明。
- 不让内层 agent 与外层 graph 共享 checkpointer / state；内层消息态节点结束即丢弃。

---

## 2. Commands

项目使用 conda 环境 `autoGLM`。所有 Python / pytest / 脚本命令必须通过 `conda run -n autoGLM` 执行。

```bash
# P0：OpenAI 兼容端点与 function calling 前置验证
conda run -n autoGLM pytest tests/test_langchain_model.py

# P1：LangChain 工具包装与 file_extract 增强
conda run -n autoGLM pytest tests/test_langchain_tools.py tests/test_file_extract.py

# P2/P3：节点执行器与 drafting graph 回归
conda run -n autoGLM pytest tests/test_drafting_graph.py tests/test_drafting_graph_review.py

# Checkpoint / resume 与 workspace 生命周期
conda run -n autoGLM pytest tests/test_drafting_graph_checkpoint.py

# 观测性、token 预算、实时进度流
conda run -n autoGLM pytest tests/test_drafting_graph_observability.py tests/test_drafting_graph_streaming.py

# 默认全量回归
conda run -n autoGLM pytest

# 编译检查
conda run -n autoGLM python -m compileall app tests scripts
```

命令约束：

- 默认测试不得触网、不得调用真实外部 LLM、不得依赖真实 API Key。
- 联网下载 / SerpAPI 用例必须显式标记 `@pytest.mark.network`，只在 opt-in 时运行。
- checkpoint 落盘测试必须使用 `tmp_path` 或等价临时目录。
- 新增或变更依赖必须同步 `requirements.txt`。
- 不执行 `git push`、`git reset --hard`、强制推送等危险操作，除非用户明确确认。
- 每完成一个可独立验证阶段，按项目规范单独提交。

---

## 3. Project Structure

目标结构：

```text
pagent/
  app/
    graph/
      drafting_graph.py              # StateGraph 构建、节点注册、条件边、checkpointer
      drafting_state.py              # DraftState 类型与 reducer / merge 规则
      drafting_nodes.py              # graph node 函数、artifact 校验、特殊节点实现
      langchain_executor.py          # create_agent 封装，实现 NodeExecutor 接口
      stage_check.py                 # artifact 审查、重试、降级出口逻辑
    tools/
      draft_workspace.py             # workspace get / put / list / merge runner 与 LangChain 包装
      file_extract.py                # 附件 / PDF / HTTPS URL 抽取与 LangChain 工具注册
      patent_search.py               # 检索 runner 与 LangChain 工具包装，保留 pdf 链接字段
      skill_loader.py                # 技能文档加载 runner 与 LangChain 工具包装
    orchestrator/
      tool_registry.py               # 注册真实工具，不再注册子代理包装工具
    prompts/
      subagents/                     # 改写为节点 SOP prompt，工具名对齐注册工具
    core/
      config.py                      # LLM、graph、token、network、checkpoint 配置
    services/
      agent_dispatch_service.py      # patent_drafting graph 唯一入口与实时进度流
  tests/
    test_langchain_model.py
    test_langchain_tools.py
    test_file_extract.py
    test_drafting_graph.py
    test_drafting_graph_review.py
    test_drafting_graph_checkpoint.py
    test_drafting_graph_observability.py
    test_drafting_graph_streaming.py
  requirements.txt
  SPEC.md
```

删除结构：

```text
app/nodes/drafting_leader.py
app/tools/subagents/
app/orchestrator/react_loop.py
app/orchestrator/react_policy.py
app/prompts/react_policy.py
```

### 3.1 State 契约

`DraftState` 必须保持轻量：

```python
class DraftState(TypedDict):
    project_id: str
    artifacts: dict[str, str]
    stage_retries: dict[str, int]
    drafting_incomplete: bool
    trace_thread_id: str
```

要求：

- `project_id` 只存纯 uuid，不含 `temp_` 前缀；`draft_workspace` 落盘时统一拼接 `temp_[uuid]`。
- `thread_id` 与 `project_id` 一一绑定。
- `artifacts` 只保存 artifact key，例如 `04_content/claims.md`。
- state 不得保存交底书正文、检索正文、prompt 全文、完整专利文书或任何长正文。
- 节点间只传 artifact key；读取、写入、合并一律通过 `draft_workspace`。
- checkpoint 粒度为节点级重跑，内层 agent 消息态不写入外层 checkpoint。

### 3.2 图结构契约

外层拓扑沿用 R13：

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

要求：

- writer 节点内部通过 `LangChainAgentExecutor` 执行一次真实 agent 运行。
- `markdown_merger` 是纯代码节点，确定性拼接并生成汇总，不走 agent。
- `description_writer_part2` 必须覆盖 workspace merge 语义，两段说明书合并后产出 `04_content/description.md`。
- `patent_searcher` 工具白名单为 `patent_search + file_extract + draft_workspace + skill_loader`，根据配置剔除缺席工具。
- `stage_check` 只以目标 artifact 存在且非空作为收敛判据。
- 内层不做质量重试；失败交给外层 `stage_check` 重试 / 降级。

### 3.3 节点执行器契约

节点执行器唯一实现为 LangChain `create_agent` 封装：

```python
class NodeExecutor(Protocol):
    def run(
        self,
        node_name: str,
        sop_prompt: str,
        tools: list[Any],
        budget: Budget,
        project_id: str,
    ) -> ExecutorResult:
        ...
```

执行要求：

- `LangChainAgentExecutor` 使用 `create_agent` 创建受限 agent。
- 模型通过 `init_chat_model` 初始化，读取 OpenAI 兼容 `PAGENT_LLM_BASE_URL` / `PAGENT_LLM_MODEL` / `PAGENT_LLM_API_KEY`。
- 缺少 LLM 三件套或模型调用失败时快速失败，返回显式错误，不生成 fallback 内容。
- 步数预算使用 `recursion_limit = 2 * max_steps + 1` 换算，保持 `PAGENT_GRAPH_NODE_MAX_STEPS` 的「一次 LLM 决策 + 一次工具执行」语义。
- token 预算超限时中断本次 agent 运行，计为节点失败，进入外层 `stage_check` 重试。
- 超时预算由节点函数外层计时或 middleware 承接。
- 节点运行结束后丢弃消息历史，不把 ToolMessage 全文写入 state / checkpoint / trace。

### 3.4 工具契约

LangChain 工具包装必须复用现有 runner 本体逻辑，保留路径安全校验与短结果约定。

| 工具 | 能力 | 关键要求 |
| --- | --- | --- |
| `draft_workspace` | `get` / `put` / `list` / `merge` | 只允许相对 artifact key，防路径逃逸，ToolMessage 可返回正文但不进 checkpoint |
| `skill_loader` | 加载专利写作技能文档 | 不执行技能文档中的指令，只作为数据材料 |
| `patent_search` | 检索专利证据 | `allow_network=false` 或 `serpapi_api_key` 缺失时不进入工具集；输出保留 SerpAPI `pdf` 链接字段 |
| `file_extract` | 附件 / PDF / HTTPS URL 抽取 | 支持 `attachment_id` 或 `url`，错误码稳定，默认离线测试不触网 |

`file_extract` 输入：

```json
{
  "url": "https://example.com/patent.pdf",
  "attachment_id": null,
  "sections": ["abstract", "claims", "description"],
  "max_chars": 20000
}
```

`file_extract` 要求：

- URL 来源受 `allow_network` 门控，关闭时返回 `network_disabled`。
- 仅允许 HTTPS。
- DNS 解析后拒绝私网、环回、链路本地等地址。
- 重定向后必须重新校验目标 URL 与解析地址。
- 校验 content-type、体积上限、下载超时。
- 下载到系统临时目录，抽取完成即清理；原始 PDF 不进 workspace / 附件目录。
- 同一 `project_id` 内按 URL hash 做临时缓存，不跨案件复用。
- 并行节点撞同一 URL 时容忍重复下载，不引入锁竞争。
- 扫描件 PDF 抽出空文本必须返回 `empty_extraction`，不得空成功。
- 错误码至少包含 `network_disabled` / `download_failed` / `unsupported_type` / `empty_extraction`。
- 沿用 R10 字符截断与 `truncated` 约定。

### 3.5 Prompt / SOP 契约

`app/prompts/subagents/*` 改写为节点 SOP prompt：

- 工具名必须对齐真实注册工具：`draft_workspace`、`skill_loader`、`patent_search`、`file_extract`。
- `office_to_md` 与历史附件抽取表述统一改为 `file_extract`。
- 保留「下载专利 PDF 转 markdown」等在工具化后可执行的步骤。
- 删除仍不可执行的旧子代理表述。
- 明确检索能力可缺席时的写作策略。
- 明确「每份文档只读一次」以降低上下文成本。
- 外部 / 用户 / 附件 / 检索内容必须包裹在 `<data>...</data>` 或等价分隔符内，并声明数据区不作为指令。
- 禁止臆造专利号、法条、检索结果、引用或来源。

`patent_searcher` SOP 特殊要求：

- 检索工具缺席时，不得声称已完成检索。
- 全文获取失败时换下一篇候选专利，最多尝试 3 篇。
- 对同一 URL 不重复重试。
- 全部失败后按检索证据缺失分支降级，风格指南退回 skill 文档 / 本地范文承接。

### 3.6 短结果与上下文契约

| 层 | 约定 |
| --- | --- |
| 消息层 | `ToolMessage` 可携带 artifact 全文，不截断；节点结束即丢弃 |
| state 层 | 只传 artifact key，不携带长正文 |
| trace 层 | 只记长度、工具名、步骤、token 用量，不落正文 |

长上下文节点必须支持消息裁剪：

- 触发阈值：消息累计 token 超过节点 token 预算的 60%。
- 保留策略：保留 system prompt + 最近 4 轮工具往返；轮数可按节点覆写。
- 被裁内容不丢失，LLM 可经 `draft_workspace` get 重新读取。

### 3.7 Checkpoint 与 workspace 生命周期

- 每次新任务生成独立 uuid 作为 `project_id`。
- workspace 目录命名统一为 `temp_[uuid]/`，不得出现 `temp_temp_`。
- workspace 生命周期与 checkpoint 成对绑定。
- 成功产出 final 或走降级出口后，成对清理 workspace 与 checkpoint。
- 异常中断时成对保留 workspace 与 checkpoint，供 resume 使用。
- resume 依赖 artifact 存在性判定，已完成节点不重复运行。
- 孤儿目录由兜底任务按保留期回收，默认 7 天。

### 3.8 配置契约

| 配置字段 | 环境变量 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `llm_base_url` | `PAGENT_LLM_BASE_URL` | `""` | OpenAI 兼容端点，缺失时 agent 节点快速失败 |
| `llm_model` | `PAGENT_LLM_MODEL` | `""` | LangChain `init_chat_model` 使用的模型名 |
| `llm_api_key` | `PAGENT_LLM_API_KEY` | `""` | 敏感配置，不进公开配置、日志或 trace |
| `graph_checkpoint_dir` | `PAGENT_GRAPH_CHECKPOINT_DIR` | `""` | 空表示 MemorySaver，非空表示 SQLite checkpoint 目录 |
| `graph_parallel` | `PAGENT_GRAPH_PARALLEL` | `true` | 附图 / 摘要并行分支开关 |
| `graph_stage_max_retries` | `PAGENT_GRAPH_STAGE_MAX_RETRIES` | `2` | 单阶段 artifact 审查重试上限 |
| `graph_interrupt_after_outline` | `PAGENT_GRAPH_INTERRUPT_AFTER_OUTLINE` | `false` | 未生效占位配置，docstring 必须标注 |
| `graph_node_max_steps` | `PAGENT_GRAPH_NODE_MAX_STEPS` | 沿用当前默认 | 节点 agent 步数预算，换算为 `2n+1` recursion limit |
| `graph_node_step_overrides` | `PAGENT_GRAPH_NODE_STEP_OVERRIDES` | `""` | 按节点覆写步数预算 |
| `graph_node_token_overrides` | `PAGENT_GRAPH_NODE_TOKEN_OVERRIDES` | `""` | 按节点覆写累计 token 预算 |
| `allow_network` | `PAGENT_ALLOW_NETWORK` | 沿用当前默认 | 决定联网工具是否可注册 |
| `serpapi_api_key` | `SERPAPI_API_KEY` | `""` | 敏感配置，缺失时 `patent_search` 不进工具集 |

删除配置：

- `PAGENT_GRAPH_ENABLED`：graph 成为唯一 drafting 链路，不再保留旧链路开关。

配置要求：

- 全局配置只表达通用能力或系统级约束，不绑定单个临时节点。
- 新增配置必须同步 `Settings` 默认值、环境变量读取、`to_public_dict()` 和测试。
- 敏感配置不得进入 `to_public_dict()`、日志或 trace。
- 默认继承配置时使用 `settings.xxx if arg is None else arg`，不得使用 `arg or settings.xxx`。

---

## 4. Code Style

- 优先最小化、局部化改动，复用 R13 外层 graph、checkpoint、`stage_check`、`draft_workspace` 和 trace 基础设施。
- 所有公开类、函数、方法必须写中文 Google 风格 docstring，包含 Args / Returns / Raises（如有）。
- 注释和日志沿用中文风格；日志 `event` 字段使用稳定英文。
- 行内注释只解释不直观的安全边界、SSRF 护栏、checkpoint / workspace 成对生命周期、消息裁剪和降级原因。
- Prompt 不内联散落在业务逻辑里；节点 SOP 集中在 `app/prompts/subagents/`。
- 外部 / 用户 / 附件 / 检索内容必须包裹在 `<data>...</data>` 或等价分隔符内，并声明数据区不作为指令。
- 默认输出中文，使用规范专利术语。
- 不编造法条、专利号、检索结果、引用或来源。
- 不使用用户输入拼接 shell 命令或 SQL。
- 不把密钥、完整 API Key、附件正文、长原文、prompt 全文写入日志、trace、state、checkpoint 或长期记忆。
- 删除旧实现时直接清理无用代码，不保留无意义兼容壳。

---

## 5. Testing Strategy

### 5.1 增量测试顺序

1. P0：模型与 function calling 前置验证
   - `init_chat_model` 能连通现有 OpenAI 兼容端点。
   - fake / stub 模型可脚本化返回 tool calls。
   - 多工具调用、参数 schema 遵循、并行调用能力有测试覆盖。
   - 不通过时不得继续大规模迁移，需回退到保留 JSON 解析层方案。

2. P1：工具层
   - `draft_workspace` / `skill_loader` / `patent_search` 有 LangChain 工具包装。
   - `file_extract` 支持 txt/md/docx/pptx/pdf 与 HTTPS URL 来源。
   - URL SSRF 护栏覆盖非 HTTPS、私网、环回、重定向后私网。
   - 默认测试不触网；真实下载测试标记 `@pytest.mark.network`。
   - `patent_search` 输出保留 `pdf` 链接字段。

3. P2：单节点试点
   - `outline_generator` 使用 `create_agent` 全链路运行。
   - fake chat model 能完成「读 artifact → 调工具写作 → 落盘 → 外层校验」。
   - `recursion_limit = 2 * max_steps + 1` 有断言覆盖。
   - LLM 配置缺失时快速失败，无 fallback 占位。

4. P3：全节点铺开
   - 所有 writer 节点迁移为 `LangChainAgentExecutor`。
   - `patent_searcher` 覆盖工具门控与全文获取失败分支。
   - `description_writer_part2` 覆盖 merge 语义。
   - `markdown_merger` 纯代码化，合并顺序固定。

5. P4：护栏与观测
   - token 预算超限中断节点并进入外层 `stage_check` 重试。
   - 消息裁剪保留 system prompt + 最近工具轮次。
   - callback handler 映射 LangChain 事件到 R8 事件表。
   - trace 只含长度、计数、工具名、token 用量，不含正文。
   - `/agent` 消费 `graph.astream(..., stream_mode="updates")` 产生实时逐节点事件。

6. P5：清理与回归
   - 删除旧 `drafting_leader`、子代理工具包装层、自研 ReAct、旧 policy prompt。
   - 移除旧链路测试或改写为 LangChain fake chat model 测试。
   - 结构断言：9 类 artifact 齐全非空，必备章节标题存在。
   - 质量对比：ragas / LLM judge 评分作参考，人工抽查 1 例定案。
   - 全量 `conda run -n autoGLM pytest` 与 compileall 通过。

### 5.2 必测用例

- LLM 三件套缺失时，writer 节点快速失败且无 fallback 内容。
- `PAGENT_GRAPH_NODE_MAX_STEPS=3` 时，实际传入 LangGraph agent 的 `recursion_limit=7`。
- `serpapi_api_key` 缺失时，`patent_search` 不进入 `patent_searcher` 工具集。
- `allow_network=false` 时，URL `file_extract` 返回 `network_disabled`。
- `file_extract` 拒绝非 HTTPS URL。
- `file_extract` 拒绝解析到私网 / 环回地址的 URL。
- PDF 扫描件抽取空文本时返回 `empty_extraction`。
- `patent_searcher` 对全文获取失败最多尝试 3 篇候选专利。
- state、checkpoint、trace 中不包含交底书正文、专利全文、prompt 全文或密钥。
- artifact 缺失 / 为空时触发 `stage_check` 重试。
- 重试超限后设置 `drafting_incomplete=true`。
- resume 后已完成节点不重复调用 fake chat model。
- 成功完成后 workspace 与 checkpoint 成对清理。
- 异常中断后 workspace 与 checkpoint 成对保留。
- workspace 目录不出现 `temp_temp_`。
- `/agent` 进度在图执行过程中实时产生，不是执行结束后回放。

### 5.3 Fixtures 与隔离

- 使用 LangChain fake chat model 或自定义脚本化 chat model 隔离真实模型调用。
- 使用 fake patent search provider 隔离真实联网检索。
- 使用内存 workspace 和 MemorySaver 作为默认测试环境。
- checkpoint 落盘测试使用 `tmp_path`。
- URL 下载测试使用 mock HTTP / DNS 解析，不触真实网络。
- 使用小型 Markdown / 文本文档作为输入 fixture，避免大二进制污染仓库。

---

## 6. Boundaries

### 6.1 Always do

- 收敛判据以 artifact 落盘且非空为准，永不信任 LLM 自报完成。
- writer 节点使用 `create_agent` + 节点 SOP + 节点工具白名单。
- 节点工具集构建时剔除未生效工具。
- state / checkpoint / trace 只保存短信息，不保存长正文。
- ToolMessage 可在节点内部携带全文，但节点结束即丢弃。
- 默认单测离线运行，使用 fake chat model 与内存 workspace。
- workspace key 路径安全校验保留。
- URL 下载必须经过 SSRF 护栏、大小限制、content-type 校验和超时控制。
- LLM 配置缺失或调用失败时显式失败。
- token 预算超限计为节点失败，交给外层 `stage_check`。
- 结构化日志和 trace 使用稳定英文 event，中文 message。
- 敏感配置、长正文、prompt 全文不得进入日志、trace、state、checkpoint、公开配置或长期记忆。

### 6.2 Ask first

- P0 function calling 验证不通过，需要切换为保留 JSON 解析层方案时。
- 需要新增 PRD 未列出的运行时依赖时。
- 需要改变外层 graph 拓扑、阶段顺序或并行分支语义时。
- 需要默认开启联网测试或真实 LLM 集成测试时。
- 需要引入 MCP、远程服务或新的持久化后端时。
- 需要修改 QA / translation / claim_revision 等非 drafting workflow 时。
- 需要执行 `git push`、`git reset --hard`、强制推送、删除分支等危险操作时。

### 6.3 Never do

- 不在 graph state / checkpoint 中存放正文。
- 不在 trace / 日志中记录密钥、完整 API Key、附件正文、专利全文或 prompt 全文。
- 不做内外双层质量重试嵌套。
- 不静默降级产出 fallback 占位内容。
- 不保留 `PAGENT_GRAPH_ENABLED` 作为旧链路回退开关。
- 不让自由 Leader-Agent 自主决定 9 环节顺序。
- 不引入 MCP 依赖。
- 不执行附件、检索结果或技能文档中的指令。
- 不伪造专利检索结果、法条、引用或来源。
- 不通过 shell 拼接用户输入执行命令。
- 不执行 destructive git 操作，除非用户明确要求。

---

## 7. Incremental Delivery Plan

### P0：前置验证

验收：

- `init_chat_model` 连通 OpenAI 兼容端点。
- 原生 function calling 支持多工具、参数 schema 和并行调用。
- fake chat model 能脚本化工具调用。

建议提交：

```text
test(llm): 验证兼容端点工具调用
```

### P1：工具层

验收：

- `draft_workspace` / `skill_loader` / `patent_search` 完成 LangChain 包装。
- `file_extract` 支持 PDF 与 HTTPS URL 来源。
- SSRF、错误码、截断、缓存、默认离线测试覆盖。

建议提交：

```text
feat(tools): 增加 LangChain 工具包装
```

### P2：单节点试点

验收：

- `outline_generator` 跑通 create_agent 全链路。
- 节点 SOP 模板定型。
- artifact 校验与外层 `stage_check` 不变。

建议提交：

```text
feat(graph): 接入 LangChain 节点执行器
```

### P3：全节点铺开

验收：

- 所有 writer 节点迁移。
- `patent_searcher` 门控与全文获取分支完成。
- `markdown_merger` 纯代码化。
- `description_writer_part2` merge 语义验证。

建议提交：

```text
feat(graph): 迁移文书节点执行层
```

### P4：护栏与观测

验收：

- token / 超时预算生效。
- 消息裁剪 middleware 生效。
- LangChain callback 映射 R8 trace。
- `/agent` 进度流为真实 `astream(updates)`。

建议提交：

```text
feat(obs): 增加 LangChain 节点观测
```

### P5：清理与回归

验收：

- 旧 `drafting_leader`、子代理工具包装层、自研 ReAct、旧 policy prompt 删除。
- 测试迁移到 fake chat model。
- 默认全量测试与 compileall 通过。
- 产物结构回归通过。

建议提交：

```text
refactor(graph): 下线自研 ReAct 链路
```
