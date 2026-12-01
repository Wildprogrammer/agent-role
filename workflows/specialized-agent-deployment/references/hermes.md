# Hermes Profile 适配范围

核心部署的当前已验证 Hermes Agent 基线为 `0.22.5`；`0.19.0` 继续由既有核心部署回归覆盖，但不提供完整启用。完整启用的最低兼容版本仍为 `0.20.6`；其它版本只有在只读 feature probe 证明所需命令可用，并且当前 Profile 配置能够生成无歧义的 multiplex 路由投影时才能条件式继续，否则输出指导态。

## 核心部署

create 使用隔离 Profile，不创建 alias，不复制默认 Skills。Persona 写入目标 Profile 原生加载的 `SOUL.md`，固定 Skill 快照位于 Profile 的 `skills/`，工作目录通过 Hermes 原生 config 命令设置。`AGENTS.md` 只用于工作目录项目上下文，不承担 Profile 身份。update 只接受带匹配 Agent Workflow Hub 管理标记的 Profile。

`collaborators` 可把业务协作绑定到一个精确对端 Profile，支持两种 Hermes 传输。`hermes-bot-mode`（默认）绑定 Desktop Bot Mode 原生 `message_agent`。`hermes-api-server` 要求 Hermes >= 0.21.0，仅用于 `local_role=consumer` 且对端作为业务提供方时：consumer 在微信/网关等无 `message_agent` 的会话里，通过对端 Profile 暴露的本机 api_server Runs API 做异步咨询——`POST {api_server_base_url}/v1/runs` 提交（请求体 `{"input":...,"session_id":...}`，同一工作流会话的追问复用稳定 `session_id`，头 `Authorization: Bearer ${api_server_key_env}`）得到 `run_id`，再 `GET .../v1/runs/{run_id}` 有界轮询，从 `output` 取 `ANSWERED/NEED_USER/CONFLICT` 三态。轮询在 `completed`、`failed`、`cancelled`、`interrupted` 或 `waiting_for_approval` 停止；最后一种状态需提供方人工介入。`api_server_base_url` 只允许回环 HTTP，路径必须精确为 `/p/<provider-profile>`（multiplex Gateway 由 default 在统一端口服务）；`api_server_key_env` 是 consumer `.env` 中存放提供方 `API_SERVER_KEY` 的变量名，不是明文。部署请求示例：

```json
{
  "id": "test-requirements",
  "agent_id": "business-provider",
  "transport": "hermes-api-server",
  "capability": "business-requirement-support",
  "local_role": "consumer",
  "peer_workflow": "knowledge-support-agent",
  "api_server_base_url": "http://127.0.0.1:8080/p/business-provider",
  "api_server_key_env": "PEER_RUNS_API_KEY"
}
```

将示例中的 Profile、回环端口和变量名替换为实际部署值。Hub 采用两阶段配置：

1. 用不含该 API 协作者的 create 请求建立受管核心 Profile。
2. 运维在 consumer Profile 的 `.env` 设置 `api_server_key_env` 指定的变量，值取自提供方 Profile 的 `API_SERVER_KEY`。在同一个 consumer Profile 的 `config.yaml` 中把该**变量名**追加到 `terminal.env_passthrough`，保留原有列表项。已运行的 Gateway 在下次正常重启后读取该设置。随后用 `mode=update` 加入协作者。

```yaml
terminal:
  env_passthrough:
    - PEER_RUNS_API_KEY
```

发现阶段检查 consumer 变量、提供方 Profile 注册状态、`platforms.api_server.enabled: true` 和提供方的 `API_SERVER_KEY` 是否存在，仅记录布尔结果。Hub 不生成、复制或写入密钥，也不修改终端放行列表。生成的调用示例只访问声明的回环端点，认证头经标准输入传给 curl。写入 consumer 的协作说明禁止直接访问对端 Profile 目录、脚本和工作目录。

通用源 Skill 保持不变，协作规则只写入目标 Profile 的 Skill 副本和 Persona。目标 Profile 同时生成或合并 `profile.yaml`，写入最小 `ui_meta['hermes-bots']` 标题和说明，使该安装进入 Bot Mode 管理态；缺少这份元数据时，即使 CLI 会话标题为 `Bot Chat` 也不会注入 `message_agent`（此 roster 要求与是否选择 api_server 传输无关）。需要同步既有对端时，只更新其 `AGENTS.md` 与请求声明的一个 Skill 副本；两条写入都绑定原 SHA 并进入事务备份，不接管整个 Profile。

预览只运行版本、Profile 列表、必要帮助、配置读取和 Skill 列表等只读命令。apply 才执行预览列出的 create/config/file 动作。行为验证使用一次 `-z` 无工具身份冒烟并将 usage 记录写到 Hub staging。

## 可选微信热切换

Hermes 部署可通过 `host_options.weixin_switch` 选择性安装微信 DM Profile 热切换协议；默认不安装，字段缺省时不改变既有请求、Persona 或部署摘要。该能力只引用宿主上的一份共享脚本，不把脚本复制进 Profile，也不修改业务 Skill：

```json
{
  "host_options": {
    "weixin_switch": {
      "script_path": "<ABSOLUTE_WEIXIN_SWITCH_SCRIPT>"
    }
  }
}
```

preview 要求 `script_path` 为可读的绝对路径，绑定文件 SHA，并且只执行 `python <script_path> list` 做只读协议探测；不读取或保存列表输出。预检通过后，目标 Profile 的 `SOUL.md` 才加入受标记块管理的 `/agent <profile名>` 协议：先用 `list` 验证目标，回复“确认切换到 <目标>？”，且确认仅在当前会话有效；用户明确确认后才执行 `switch --profile <目标> --yes`。执行前告知微信约 30 秒离线，失败或结果未知时直接报告且不重试。

预检失败不会阻断核心 Profile 部署：预览记录 guidance，Persona 不安装切换块，验证结果为 `partially_verified`。预检成功时，Persona 目标字节、唯一标记块和共享脚本 SHA 都参与验证；任一发生漂移即验证失败。路由由已验证脚本按当前 Hermes 配置动态解析，部署请求不固定路由名。

## 可选完整启用

核心部署也支持顶层 `runtime` 的[独立运行副本](standalone-runtime.md)，不必启用模型或 Gateway 迁移。默认由系统 Python 运行源码副本，用户明确要求隔离时才新建私有环境；资源副本先验证，随后才设置 Profile 的 Persona 和 MCP 引用。

`host_options.mcp_servers` 使用与 DSH 相同的显式字段（`workflow`、`server_name`、`command`、`args`、`cwd`），适配器通过 Hermes 原生 `config set mcp_servers.<name>.<key>` 设置 command/args/cwd，并保留旧值用于事务恢复；不整文件替换用户配置。Hub MCP 默认改用系统 Python加版本副本启动器，isolated 模式才改用 runtime 私有 Python；第三方 MCP 不改写。适配器回读映射，不把无工具身份冒烟作为真实工具调用证据；配置了 MCP 时保留 `partially_verified`。既有 Hermes 不会因准备 DSH 部署而被修改。

`host_options.enablement` 缺失或使用 `mode: none` 时，行为与核心部署完全一致。`mode: full` 首版固定使用：

- `source_profile: active`
- `model_strategy: managed-fields`
- `env_strategy: full`
- `gateway_strategy: multiplex-routes`
- `external_resources: check_only`
- `behavior_check: readiness_only`

preview 将活动 Profile 解析为精确名称。活动源 Profile 与目标 Profile 相同时只返回指导，不生成迁移写计划。

模型只迁移 `model.default`、`provider`、`base_url`、`api_key` 和 `api_mode` 等受管理字段；目标未知字段保持原值。宿主在本地过滤源 `.env` 中的平台和 Gateway 入口变量，再按过滤后的摘要写入目标。目标 Profile 的模型环境仍由已确认的源配置提供。秘密值不得进入 WriteIntent、预览、manifest、日志、命令参数、Git 或 Hub staging。

完整启用保留活动 Profile 的单一 Gateway，并设置 `gateway.multiplex_profiles: true`。每个用户选中平台增加确定性的 `gateway.profile_routes` 平台级路由，目标为专用 Agent Profile；不执行 `hermes profile use`，也不启动第二 Gateway。

只使用 Desktop Bot Mode 时允许 `platforms: []`：仍完成模型字段、过滤后的 `.env`、目标平台禁用、目标 `profile.yaml` Bot roster 注册和 `multiplex_profiles` 准备，但不新增外部平台路由。Profile 间通信直接使用 `message_agent`，不要求额外通信 MCP。

目标 Profile 只提供 Agent 运行时。对从源配置、源 `.env` 和用户选择中发现的所有平台，目标配置必须写成：

```yaml
platforms:
  telegram:
    enabled: false
  weixin:
    enabled: false
```

平台连接始终由活动 Gateway 拥有。未知同平台路由、指向其他 Profile 的具体路由、未知路由字段或受管理名称冲突都会阻止 preview；不得静默覆盖或删除。

## 事务与验证

核心部署先完成，完整启用随后执行独立事务。秘密备份只保存在目标 Profile 的 `.agent-workflow-hub-transaction/<plan-sha256>/`，验证通过后清理；启用失败只恢复目标模型/平台配置、目标 `.env` 和活动 Gateway 路由，不删除核心 Profile、Skills 或 Persona。

Gateway 或文件写入结果未知时保留证据并进入 `outcome_unknown`，先回读对账，不盲目重放。就绪验证检查模型摘要、`.env` 摘要、目标平台禁用、路由、Gateway 状态、工作目录和无工具身份；不执行真实业务流程、不发送真实消息。外部资源只调用其所属工作流的只读检查入口，没有入口时记录 `not_checked`。

## 可选 Cron

`host_options.cron_jobs` 可声明由部署管理的 Hermes Cron。每项要求稳定 `id`、`schedule`、自包含 `prompt` 和 IANA `timezone`，可选 `deliver`、`failure_deliver`、`catch_up`、`skills`、`continuity`、`paused`。适配器使用 `agent-workflow-hub-<deployment-id>-<id>` 作为唯一受管名称，发现阶段从目标 Profile 的 `cron/jobs.json` 对账，apply 通过 Hermes 原生 `cron create/edit/pause/resume` 执行，verify 回读结构化存储；不解析终端表格，也不接管同名以外的用户任务。

```json
{
  "host_options": {
    "cron_jobs": [{
      "id": "daily-sync",
      "schedule": "0 4 * * *",
      "prompt": "更新示例知识索引并报告结果。",
      "timezone": "Asia/Shanghai",
      "deliver": "local",
      "catch_up": false
    }]
  }
}
```

update 会按受管名称创建或更新所声明任务；从后续请求中省略某项不会自动删除现有任务，删除仍需独立、明确的破坏性操作授权。
