---
name: knowledge-support-agent
description: Use when an agent must build, refresh, query, or improve a lightweight local evidence-backed knowledge support agent from configured repositories, documents, collected web material, or an optional LLM-maintained wiki.
compatibility: Agent Workflow Hub spec 1.0; requires Python 3.11+, one agent-local LanceDB directory, optional loopback Ollama embedding, and host-managed optional knowledge providers.
metadata:
  spec-version: "1.0"
  workflow-version: "0.2.2"
  display-name: "Knowledge Support Agent"
  execution-modes: '["single-agent"]'
  no-multi-agent-fallback: "serial"
  multi-agent-consent: "not-applicable"
  multi-agent-write-policy: "main-agent-only"
  approval-owner: "main-agent"
  required-capabilities: '["python.lancedb"]'
  config-templates: '{}'
  config-requirements: '{}'
  entrypoints: '{"health":"python <HUB_ROOT>/workflows/knowledge-support-agent/scripts/knowledge_support_agent.py health --config <ABSOLUTE_JSON>","build":"python <HUB_ROOT>/workflows/knowledge-support-agent/scripts/knowledge_support_agent.py build --config <ABSOLUTE_JSON>","query":"python <HUB_ROOT>/workflows/knowledge-support-agent/scripts/knowledge_support_agent.py query --config <ABSOLUTE_JSON> --request <ABSOLUTE_JSON>","refresh":"python <HUB_ROOT>/workflows/knowledge-support-agent/scripts/knowledge_support_agent.py refresh --config <ABSOLUTE_JSON>","feedback":"python <HUB_ROOT>/workflows/knowledge-support-agent/scripts/knowledge_support_agent.py feedback --config <ABSOLUTE_JSON> --request <ABSOLUTE_JSON>"}'
  supported-hosts: '["codex","openclaw","claude-code","hermes","opencode"]'
---
# 知识解答 Agent

## 用途与触发条件

当用户要把一个或多个已授权知识源构建为可持续更新、能给出来源的本地答疑 Agent 时使用。适用于代码仓库与内部文档组合，也适用于只有产品文档的客服场景；领域能力只由该 Agent 配置决定，不把某个测试、电商或研发场景写成通用前提。

## 非目标

- 不实现 HTTP 服务或 MCP 服务，不安装、启动或部署 Hermes、DeepSeek Harness 等宿主。
- 不复制 Git、网页采集、Jenkins、禅道或其他领域系统的协议和实现。
- 不重写 LLM Wiki 或代码图工具；只读取标准产物或把调用请求交给宿主。
- 不建立 Ontology、正式关系类型或业务概念约束；等知识库形成稳定概念后再单独选型。
- 不全量向量化原始源码，不用云 Embedding，不在模型缺失时停止主流程。
- 不提供知识库删除、批量经验删除、OCR、图片/音视频解析或复杂登录网页采集。

## 输入

唯一权威输入是绝对路径 Agent JSON 配置。一个 Agent 一个独立 LanceDB，固定写入 `<workdir>/knowledge-support/lancedb`；同一 Agent 可有多个 `git`、`local-file` 或 `collected-document` 来源。Windows 下该数据库根路径不得超过 170 字符，以便 LanceDB 内部文件保持在可写范围。配置不保存账号、密码、Token、Cookie 或连接串。

Git 来源只读取当前 HEAD 已提交的树和 Blob。URL/Wiki 先由 `information-collection` 采集为本地材料，再作为 `collected-document` 输入。补充工作流按 Agent 配置显式列出，不存在默认 Jenkins、禅道、商品或订单能力。

可选 `wiki` 只接受 `karpathy-llm-wiki`，指向该工具使用的绝对路径 workspace。Hub 不执行或复制该 Skill；宿主用已安装的外部 Skill 完成 Ingest/Lint，Hub 只增量索引 `<workspace>/wiki` 中除 `index.md`、`log.md` 外的 Markdown 页面。可选 `code_graph` 只接受 `codegraphcontext` 与 `off|auto|on`；缺省为 `off`，因此默认运行时不增加图数据库、CLI、MCP 或常驻服务。

## 输出与命名规则

CLI 每次只在 stdout 输出一个 UTF-8 JSON 对象。构建和刷新返回来源版本、索引数量、降级状态、Wiki 状态与缺失材料；查询返回证据候选、检索模式、过期状态、Wiki 原始来源核实候选、代码核实候选、条件式代码图请求、按需摘要请求和已配置补充工作流。最终答复由宿主 Agent 先给结论，再列 1–3 个来源，并区分原始证据、LLM Wiki 衍生知识、代码推断和用户确认经验；不得向用户展示内部检索分数。

## 依赖和运行前检查

### 运行入口与部署验证

`scripts/knowledge_support_agent.py` 是 Hub 包 `agent_workflow_hub.knowledge_support_agent` 的命令入口，不是独立 RAG 服务或 MCP 服务。需要项目支持的 Python、可导入的 Hub 包及 `python.lancedb` 声明的私有运行时；包依赖以所部署版本的 `pyproject.toml`、能力的兼容要求为准。可自主准备专用 Python 包，哈希锁用于复现已验证的组合。完整 Hub 中脚本会定位 `src`，只迁移 Skill 目录不包含该实现。

按输入选择依赖：Git 来源还需 `git-operations` 的运行条件；DOCX 用 `python-docx`、PDF 用 `pypdf`，纯文本不要求这两项；向量增强需要本地 Ollama 服务和已准备的指定模型，不是全文检索的前置条件。数据库目录还需目标 Agent 可访问的本地存储权限，文件存在不等于已完成索引。`karpathy-llm-wiki` 和 `CodeGraphContext` 都由宿主管理安装与调用，不进入本工作流默认锁文件；未配置时不得探测或安装。

首次使用或环境变化时，用实际解释器执行脚本 `--help` 和配置对应的 `health`。health 检查依赖，并探测配置的本地 Ollama，模型存在时会执行小型 embedding 探测；不代表知识已入库或查询结果正确。`build`、`refresh`、`feedback` 会写数据库，`query` 也可能自动建库或刷新，不能作为默认无写入连通探测。实际入库后再用已知问题核对引用与来源版本。

先运行 `health`。LanceDB 缺失时按 `python.lancedb` 能力契约准备工作流私有运行时；普通查询不得偷偷切换其他数据库。Ollama 与 `qwen3-embedding:0.6b` 是可降级增强：可用时做全文与向量混合检索，不可用时自动降级全文检索。DOCX/PDF 解析依赖只在配置实际使用相应格式时需要。

### 查询就绪快速路径（不降低证据质量）

脚本 `--help`、完整配置审阅和显式 `build` 属于首次初始化、运行时变化、知识源配置变化或用户要求构建/刷新时的动作，不是每个普通问题的固定前置步骤。宿主已经持有可信的绝对配置路径时，不要为了查询而打印包含大量来源的完整 `agent.json`；CLI 会自行读取并校验配置。普通问题先运行一次 `health`，状态为 `ready` 或 `ready_degraded` 时直接运行一次 `query`。`query` 会在索引为空时自动构建、在来源版本变化时自动增量刷新，因此普通查询不得在 `query` 前再次显式运行 `build`。

`query --request` 只接受绝对路径 UTF-8 JSON 文件，内容必须恰好为 `{"text":"<用户问题>"}`；不得把问题文本直接当成 `--request` 参数，也不需要通过读取 CLI 源码来发现这个固定结构。请求文件写入该 Agent 的 workdir 或任务临时目录，不写知识源仓库。

单次查询后按以下“证据充分停止条件”判断，不以减少工具调用为由降低质量：回答中的每项实质结论都被至少一条直接相关的权威原始证据覆盖，或被两条相互一致的非权威原始证据覆盖；证据带可核对的来源路径和版本/Commit；`stale=false`；Wiki 事实已回到可用 `source_refs`；候选之间没有未解释冲突。满足条件后立即作答，只列最相关的 1–3 个来源，不再执行同义二次查询、全库 grep、泛化目录探索或无关实现扫描。

只有在索引或来源过期、证据缺失或冲突、原始来源不可达、代码关系无法由现有证据建立、查询返回条件式补充请求，或用户明确要求深挖时才升级到完整路径。简单文档或历史问题最多读取命中最高的 1–2 个原始来源片段；精确代码行为只对返回的 Commit 和目标路径做一次定点 `git-operations show-file`，除非该文件仍不能覆盖结论。降级检索可以回答，但必须如实标记；`stale=true` 时不得把旧证据表述成当前事实。

## 系统修改与权限影响

构建、刷新和反馈只写该 Agent 的 workdir。Git 读取由 `git-operations` 的 `head-sha`、`list-tree`、`show-file` 提供，不 checkout、不读取 working tree、不改目标仓库。Hub 对 Wiki workspace 只读；只有用户要求收录或维护知识时，宿主才按外部 `karpathy-llm-wiki` Skill 的权限边界写 `raw/`、`wiki/`。CodeGraphContext 的索引和数据库由该工具自行管理。普通查询与来源版本检查只读；补充工作流和部署仍受各自权限边界控制。

## 执行步骤

1. 首次初始化、环境变化或知识边界变化时读取完整配置并运行 `health`；普通查询已有可信绝对配置路径时只运行 `health`，不展开全部来源清单。配置歧义会改变知识边界时，简述询问原因后再向用户澄清。
2. 用户要求收录、整理或维护 Wiki 且配置了 `wiki` 时，宿主直接调用外部 `karpathy-llm-wiki` 的 Ingest/Lint；完成后再运行 `refresh`。若未安装，按实际需要检查外部 Skill 来源，涉及宿主注册先核对授权，原始 RAG 仍可工作。
3. 创建新知识库、用户明确要求预构建/刷新或部署前准备索引时运行 `build`。Git 只索引精确 HEAD 的允许文档与代码事实；Wiki 页面标记 `knowledge_kind=wiki`、`generated_by`、页面 `revision` 和可解析的 `source_refs`。收集网页缺本地材料时交回 `information-collection`，不在本工作流自行抓取。
4. 收到普通问题后按“查询就绪快速路径”运行一次 `query`，不预先显式 `build`。来源变化时 `query` 自动增量刷新；刷新失败继续查询上一次有效索引并标记 `stale=true`。Wiki 只用于导航、归纳和互链，承载结论的事实应回到 `source_refs` 或其他原始证据核实。
5. `code_graph.mode=auto` 时，只有调用链、继承、依赖、引用或影响范围等结构问题才返回候选 `code_graph_request`；宿主先检查现有 RAG 证据，不能建立所需关系时才调用 CodeGraphContext。`off` 不调用，`on` 由配置强制请求。CLI/MCP 不可用或失败时回退现有 RAG，不改用 Graphify 或另一套图工具。
6. 按“证据充分停止条件”判断；达到门槛立即按来源作答，不做重复检索。代码事实不足时按返回的 Commit SHA 定点核实原始 Blob，必要的代码用途摘要按需生成、标记推断并通过 `refresh --enrichment` 缓存。
7. 证据不足时，仅调用配置中显式选择的补充工作流；仍无可靠答案才向用户询问，不发明未配置能力。
8. 用户提供答案时，先复述用户答案并确认正确；确认后调用 `feedback`，直接写入该 Agent 的 LanceDB。纠正生成新版本并 `supersedes` 当前版本，旧版本保留追溯但不参与检索。
9. 用户要求部署时转交用户指定且当前可用的宿主部署能力；知识构建与宿主部署是两个独立阶段。未提供部署能力时只交付已验证的知识库和 Agent 配置，不发明部署步骤。

## 人工确认门

普通只读查询、来源检查、增量刷新、全文降级和已确认经验写入不增加确认门。反馈只保留“复述用户答案并确认正确”这一业务确认，不再追加写入 token。普通 Python 依赖、必要官方仓库和普通 CLI 可在工作区按需准备。约 639 MB 模型下载、批量删除、全局安装或宿主部署需对应明确授权。

## 失败恢复

Embedding 不可用时返回 `fts_degraded` 并继续回答。Wiki 尚未生成时返回 `wiki_status=needs_ingest`，但不阻塞原始 RAG 构建；Wiki Skill 或 CodeGraphContext 不可用时都回退 RAG。来源刷新失败时保留旧索引并标记过期；本地采集材料缺失时返回 `needs_materialization`；LanceDB 缺失时返回 `needs_dependency`。不得通过读取脏工作树、调用云 Embedding、把 Wiki 冒充原始证据、跳过来源标记或复制外部工具实现来掩盖失败。

## 重跑、幂等与覆盖策略

索引按来源记录生效版本。读取时先在 LanceDB 中筛选版本，再按来源核对，避免载入全部历史快照。激活失败时继续读取旧索引。清理失效行后，旧版本仍可能占用磁盘。维护现有大库前请先备份，并保留知识源。

相同来源版本和内容哈希不重建；HEAD 变化时仅读取变化 Blob，Wiki 只重建变化页面，未变化内容复用。降级构建在 Embedding 恢复后可补齐向量。按来源复用已发布的索引，内容相同的文本块复用本地向量。只追加有变化的来源，原子切换来源指针后回收失效行。每 20 个来源状态版本维护一次知识表和来源表，保留近 7 天版本并保留 LanceDB 对未验证文件的保护。新版本成功前保留旧索引；相同确认经验重放不新建版本，纠正必须指向当前有效版本。不得同时启用 CodeGraphContext 与 Graphify；未来改选时是替换提供器，不是叠加。

## 验收标准

- Git 脏工作树不进入知识库，证据绑定完整 Commit SHA。
- 文档可全文命中；Embedding 可用时混合检索，不可用时全文检索仍返回结果。
- 未说明用途的代码只返回结构事实和摘要请求，不编造业务含义。
- Wiki 命中明确标记为衍生知识，并给出页面 revision 与可用的原始 `source_refs`；Wiki 缺失不阻塞普通知识库。
- CodeGraphContext 默认关闭；`auto` 只对结构问题产生调用请求，调用失败仍返回 RAG 结果。
- 用户确认经验立即可检索，纠正后旧版本不再参与结果。
- 纯产品文档 Agent 不要求代码、Jenkins 或禅道；测试 Agent 也只使用配置选择的补充能力。
- 构建结果可独立交给部署工作流，不修改宿主配置。

## 清理方式

第一版没有删除命令。若用户明确要求清理，先列出精确 Agent workdir、数据库大小和影响，确认目标不是仓库、用户目录或其他 Agent 数据，再由通用文件操作执行；不得删除知识源、模型、宿主配置或其他 Agent 的 LanceDB。
