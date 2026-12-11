---
name: agent-workflow-hub
description: 在 WorkBuddy 中查找、诊断和使用 agent-role 的工作流，包括专用 Agent 部署。
---

# Agent Workflow Hub

以当前 WorkBuddy 本地任务的工作目录为候选 Hub 根目录，确认其中的 SKILL.md、pyproject.toml 和 src/agent_workflow_hub/ 均存在。完整读取根目录的 SKILL.md，按其约定使用绝对仓库路径校验与列出工作流，再完整读取用户选中的 workflows/<name>/SKILL.md。工作流及其工具仍以仓库中的定义为准。
如果当前工作目录缺少这些标记，请用户在 WorkBuddy 新建本地任务并选择 agent-role 文件夹。
