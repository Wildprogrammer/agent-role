# WorkBuddy 本地工作区部署

在 WorkBuddy 桌面版的本地任务中选用现有目录。请求填写 host 为 workbuddy，workdir 为同一个目录的绝对路径，host_options 为空对象。首次使用 create，更新已受管的同一部署时使用 update，保持 deployment_id、agent_id 和 workdir 一致。选择主工作流、关联工作流和辅助 Skill 的方法与其他宿主相同。

预览会列出 .workbuddy/skills/<agent_id>/ 中的角色入口、固定 Skill 快照和管理标记。确认预览后，沿用本工作流的 apply 和 plan SHA。启用技能前，主工作流与资源会复制到该技能的 references/skills/。引用式部署使用预览中指定的 Hub。若请求了独立运行副本，沿用本工作流的 runtime 约定，并使副本目录与技能目录分开。

更新已有文件时校验上次部署标记中的摘要，遇到本地改动或未受管的同名路径时停止。需要移除旧快照文件时，使用新 Agent ID 创建部署，旧版本可继续使用。

部署后选择目标本地目录，在任务输入区键入 / 并选中 <agent_id>。技能承载人设和固定快照，可在新任务重新调用。此方式的入口位于技能选择器。若希望另外把人设注册到「我的专家」，可使用 WorkBuddy 内置的 expert-manager 按专家包规范单独创建与验证。

首版自动部署范围为工作区技能。选择了声明 MCP 入口的工作流时，预览会给出指导态；WorkBuddy 连接器可单独设置。文件和摘要回读成功时结果为 partially_verified；实际选用技能、读取主工作流和模型行为需在桌面端观察。

[WorkBuddy 创建本地任务](https://www.codebuddy.cn/docs/workbuddy/Create-Task) · [WorkBuddy 技能管理](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market) · [WorkBuddy 专家](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Expert-Center)
