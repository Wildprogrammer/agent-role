---
spec_version: "1.0"
host: "workbuddy"
official_docs: "https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market"
last_verified: "2026-12-07"
minimum_version: "unverified"
skill_discovery: "verified"
mcp_support: "conditional"
subagent_support: "unverified"
explicit_subagent_consent: true
registration_modes: ["project-native"]
---

# WorkBuddy 适配器

## Detection

本机查找已安装的腾讯 WorkBuddy 桌面端并记录版本与工作目录。在「新建任务」中选择「选择分组 → 选择本地文件夹」，指向 agent-role 根目录，使用本地任务和现有权限模式。

## Official docs and system support

[创建本地任务](https://www.codebuddy.cn/docs/workbuddy/Create-Task)和[技能管理](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)为桌面端操作入口。项目级技能使用 .workbuddy/skills/。首批检查针对 Windows 的个人桌面版；其他系统与最低版本未验证。

## Registration

仓库提供项目级 Agent Workflow Hub 技能。从输入区键入 / 或在技能选择器选择 agent-workflow-hub，再说明要使用的工作流。Hub 根目录与各工作流是实际执行入口。专用部署使用独立的工作区技能目录，详见部署工作流的 WorkBuddy 参考。

## MCP and subagents

MCP 由 WorkBuddy 的连接器配置管理。本适配器仅注册本地技能。工作流声明 MCP 入口时，专用部署会给出指导态。子 Agent 能力未验证。

## Evidence

Windows x64 上的 WorkBuddy 5.12.3 已在 agent-role 本地任务的斜杠菜单发现项目技能。此记录覆盖项目技能发现；MCP、子 Agent 和专用任务的模型行为分别验证。
