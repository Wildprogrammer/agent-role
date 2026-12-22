---
name: agent-workflow-hub
description: Use when an Agent needs to discover, prepare, diagnose, run, update, or clean portable workflows in this repository.
compatibility: Registered through Codex, OpenClaw, Claude Code, Hermes, OpenCode, or WorkBuddy adapters.
metadata:
  spec-version: "1.0"
  supported-hosts: '["codex","openclaw","claude-code","hermes","opencode","workbuddy"]'
---

# Agent Workflow Hub

## Repository root

Define `HUB_ROOT` once from the canonical source `SKILL.md` location exposed by native registration, or from the source-path exposed by an adapter or shim; resolve and canonicalize it. Verify that `SKILL.md`, `pyproject.toml`, and `src/agent_workflow_hub/` exist under `HUB_ROOT`; stop if any marker is missing.

Resolve every relative workspace, workflow, output, and authoring path documented here against `HUB_ROOT`. Never use a caller's unrelated working directory. A workflow-local configuration parser may document an explicit, narrower path base for values inside that configuration file; this is an exception only for those values and must reject path escape. Run `workflow-hub validate <absolute HUB_ROOT>`; never run validation against `.`.

Only CLI marker mode establishes a Hub repository. Direct library validation without markers is structural fixture mode and cannot establish a runnable Hub.

## Operating rules

1. Read the selected `HUB_ROOT/workflows/<name>/SKILL.md` completely. The selected workflow is authoritative.
2. Unsupported features are not inferred; never infer speaker diarization.
3. Run read-only diagnostics first.
4. 工作流声明所需能力，Agent 根据本机环境选择准备方式。只准备本次任务实际选用的依赖。既有能力先做只读检测和最小功能验证，满足要求就复用。`doctor` 本身不安装。
5. Run 渐进式只读发现 before declaring a capability missing: inspect PATH、注册表、包管理器清单、application aliases、shortcuts、capability-declared locations and Hub workspace locations first; then inspect common installation directories and bounded candidate-name searches. Discovery reads only paths, file metadata and versions. It never reads unrelated user-document contents, credentials directories, `.codex-remote-attachments/`, or user workflow outputs, and reports its searched scope, elapsed time and hits.
6. 工作流必须有 `workflow-version`。依赖的 `version_requirement`（最低兼容版本）、`recommended_version`（建议）和 `locked_version`（技术约束或可复现安装）分别可选。建议版本、历史验证版本和示例命令不作为拒绝兼容环境的理由。需要特定协议、二进制制品或可复现实验时可锁定版本并写明依据。已有环境须满足实际接口与显式运行约束。缺失或不兼容时优先在新目录安装最新稳定兼容版。显式锁定的制品按锁验证，不使用浮动别名冒充锁。
7. `installation.scope` 是建议落点，`methods` 是可省略的示例。按实际作用范围和最高影响执行下方规则。可用 `workflow-hub install-plan --action package --scope workspace-workflow` 只读判断，变更已有共享环境时加 `--changes-shared`。该命令不执行安装或代替授权。
8. 安装仅用官方来源或官方认可的分发渠道，按平台选择 pip、uv、conda、npm、pnpm、npx、官方发行包、Git 或适用的包管理器。校验包身份、平台及官方签名、注册表完整性或可信摘要。`integrity.method: official-release` 要求在解析实际版本时获取并验证对应证据，`reference` 只记录过去核验的特定制品。发现不符或无法核验时停止该安装，不绕过检查。官方 Git 源解析到确切提交后再检出并比对 HEAD。临时运行和安装脚本产生的实际写入同样适用。
9. **按操作影响授权**。只读探测与复用无需确认。无提权、无外部配置改动时，Agent 可自主创建私有环境、安装普通专用依赖、向工作区新目录下载普通 CLI 或克隆必要的官方仓库。全局安装、修改已有共享运行时、升级或降级共享包、大型应用、浏览器内核、模型权重、驱动、服务、提权、系统或宿主配置、删除或卸载须先获对应明确授权。已有授权覆盖相同目标、操作及范围时不重复询问。影响扩大或无法确认隔离边界时先说明影响与回滚方法。安装授权不涵盖业务写入、账号、数据、设备操作或对外发布。
10. Keep `workspace-shared` dependencies only in `workspace/shared/`, `workspace-workflow` dependencies only in `workspace/workflows/<name>/`, and user deliverables in `workflows/<name>/outputs/`. New reusable runtimes default to `<HUB_ROOT>/workspace/shared/runtimes/<runtime-id>/<version>/`; `global-runtime` retains its cross-workflow reuse meaning but not an external default location. Existing legacy runtimes may be detected read-only and used, but are never moved or deleted automatically. Resolve all project paths against `HUB_ROOT`.
11. Adapters and agents must call `load_role_snapshot` immediately before role use and consume the returned snapshot content and digest. Never validate and then re-open a role by path; stop on any identity or digest change.

### 工作流能力归属

单一领域工作流拥有可独立复用的领域能力、输入协议、执行实现、结果契约和回读方式；复合工作流拥有跨工作流编排、阶段状态、业务 Gate、跨域数据绑定和失效关系。仅服务于复合场景的约束不得下沉为单一工作流的通用限制，复合工作流只选用能力子集时也不得据此缩减领域工作流已有或合理应有的能力。

复合工作流不得复制领域协议、参数校验、渲染、传输或回读实现；领域工作流不得反向依赖复合工作流的状态机、Gate 或专属分支规则。只有对该领域独立使用场景普遍成立的规则才能归入单一工作流。能力声明、实现和调用不一致时，优先修复能力所有者，不得在调用方增加替代实现或把缺口固化为限制。

All durable plans, installation guides, decisions, progress records, session handoffs,
and other generated process documents must use the language the user is currently using. Keep commands, paths, identifiers, and version values exact; do not silently
fall back to English or the operating-system locale.

## Workflow catalogue

Dynamic enumeration is authoritative: after `workflow-hub validate <absolute HUB_ROOT>` succeeds, `workflow-hub list <absolute HUB_ROOT>` is the authoritative dynamic source for workflow enumeration. Table rows never override validation or its validated catalogue.

| State | Meaning |
|---|---|
| `catalogued candidate` | Named by Hub only. |
| `structurally valid` | A canonical workflow exists and full repository contract validation passes. |
| `executable on host` | For a specific host when actual capability detection passes for the selected capabilities and all fixed policy and confirmation gates pass. Host compatibility is diagnostic and must not block execution solely because adapter evidence is unverified. |
| `locally ready` | The read-only doctor passes on the current system, tool versions, paths, and permissions. |

Structurally valid never means executable on a host or locally ready. Host compatibility reports `verified`, `conditional`, `unverified`, or `unsupported` evidence independently from actual capability detection and local readiness.

The rows below are catalogued workflows. Dynamic validation determines their current structural state; host execution and local readiness still require the evidence described above.

| Workflow | Purpose |
|---|---|
| `3d-printing` | Catalogued workflow. Confirm manufacturing constraints, model in Blender, validate the mesh, slice with an approved profile, and deliver reviewed G-code without starting a printer. |
| `meeting-notes` | Catalogued workflow. Import or record approved audio, transcribe locally, obtain human review, optionally summarize, and write approved Markdown to Obsidian. |
| `daily-assistant` | Catalogued workflow. Normalize user-supplied daily tasks and explicit progress, propose priority/classification, and produce requested local daily reports or task-tracker drafts without external writes. |
| `bead-pattern` | Catalogued workflow. Convert a user-provided image to a reviewed fixed-palette bead-pattern candidate and deliver one coded PNG chart. |
| `image-ocr` | Catalogued workflow. Extract reading-order plain text from explicitly provided local image files through a selected local OCR engine. |
| `information-collection` | Catalogued workflow. Collect, filter, and summarize explicitly scoped web sources, optionally render a requested file, and deliver through an approved host channel. |
| `jenkins-operations` | Catalogued workflow. Inspect and operate an existing Jenkins Controller through its locally configured typed MCP; Jenkins account/RBAC is the default authorization boundary, explicit policy/confirm_writes settings are optional, and production HTTP writes stay behind a hard gate. Jenkins service changes and host MCP registration require explicit authorization. |
| `knowledge-support-agent` | Catalogued workflow. Build and refresh a local evidence-backed knowledge Agent with hybrid retrieval and full-text fallback, optional `karpathy-llm-wiki` Markdown pages, and optional CodeGraphContext requests for structural code questions. |
| `lan-file-sharing` | Catalogued workflow. Reuse compatible Dufs or install its verified release with its complete native CLI/config behavior, use Python `http.server` as an explicit limited fallback for simple temporary downloads, and optionally expose an approved local HTTP port through authenticated ngrok. |
| `requirements-analysis` | Catalogued workflow. Analyze authorized requirement sources and historical evidence, clarify ambiguity, generate fixed-column use cases, and return a reviewable Gate 1 candidate without changing a repository. |
| `git-operations` | Catalogued workflow and the Hub's single Git workflow. Run general Git status, diff, log, shallow clone, add, commit, branch, checkout, merge, push, exact non-force push, and remote ref queries through a minimal argv-only CLI with strict SHA, branch, ref, remote, and repository-path validation; protect uncommitted user content; Git's own credentials and permissions are the default boundary. |
| `test-reporting` | Catalogued workflow and the Hub's single Python authority for the report model, classification, Markdown renderer, and UTF-8 byte hash (`agent_workflow_hub.test_reporting`). Organize user-provided existing test materials into a canonical Markdown test report; Jenkins/JUnit are an optional input path, not a requirement. |
| `mysql-operations` | Catalogued workflow. Independently inspect one externally configured MySQL target through fixed metadata/read, structured DML, and guarded migration tools. |
| `specialized-agent-deployment` | Catalogued workflow. Assemble one existing primary workflow, its explicitly selected related workflows, and user-named auxiliary Skills into a fixed-snapshot task-specific Agent for an existing supported host, with one deployment review and layered verification. |
| `ssh-operations` | Catalogued workflow. Connect to configured Windows, macOS, or Linux SSH targets to run commands and related steps, manage files through SFTP/SCP, traverse jump hosts, and open explicit port forwarding with TOFU host-key protection and one confirmation only for high-impact operations. |
| `desktop-client-automation` | Catalogued workflow. Use Cua Driver MCP for cross-host Windows/macOS desktop exploration, preserve Codex native Computer Use as a compatibility path, and compose exact-version Windows Airtest components through the shared composition semantics while keeping desktop images and application bindings platform-local. |
| `mobile-device-automation` | Catalogued workflow. Explore Android devices through agent-device or the optional ESP32 HID MCP, and compose Android automation with semantic and conditional Airtest components. |
| `esp32-android-input` | Catalogued workflow. Use the upstream Android workbench and stdio MCP for authorized ADB screenshots and selected ESP32 HID input, independently or with mobile-device-automation. |
| `agent-session-gateway` | Catalogued workflow. Bind Lingxi/Xiaozhi, XiaoAi, and future bounded channels to one explicit Hermes or DeepSeek Harness session without copying or merging host history; provide confirmation, deduplication, attachments, optional device controls, and a pinned Xiaozhi server adapter. |

## WorkBuddy

在 WorkBuddy 的本地任务中选中本仓库作为工作目录，从技能选择器调用 `agent-workflow-hub`。入口、权限与验证范围见 [WorkBuddy 适配器](adapters/workbuddy/ADAPTER.md)。

## Prepare / bootstrap

Select only a structurally valid workflow and read it and its capability contracts completely from `HUB_ROOT`. Run read-only detection first. Require actual capability detection and doctor readiness before execution for the selected capabilities. Host compatibility is diagnostic. Keep workflow-specific safety gates.

安装完成后使用目标解释器或可执行文件验证实际功能，例如导入并读写合成样本、检查 CLI 子命令或完成 MCP 握手和只读调用。只读检测不能触发隐式下载。记录实际版本或提交、官方来源、完整性证据、方法、安装路径、验证结果和回滚办法，隐去凭据。安装或验证失败要报告具体原因和影响范围。可切换同等可信的准备方式，不静默放宽锁或扩大权限。工作流中的旧安装方式示例不构成新的授权门。

## Doctor

Stay strictly read-only. Check the host, OS, architecture, hardware, versions, paths, permissions, official links, locks, and available evidence. Report evidence states and copyable remediation steps; `unverified` does not mean supported.

## Update

Update only the capability, adapter, authoring source, or workflow-local role explicitly named by the user. First show compatibility, license, and behavior changes. Never rewrite workflow-local roles automatically as a side effect of an `agency-agents` source update; user-requested workflow-local role maintenance is allowed. Rerun the affected contract and smoke tests afterward.

## Clean

First produce a dry-run with canonical absolute paths and sizes. The workspace is not automatically disposable. Default cleaning may include only targets explicitly classified by their capability or workflow manifest as rebuildable cache, temporary, or checkpoint state. Preserve unclassified files, credentials, `.env.local`, printer profiles, model profiles, original media, and other non-rebuildable private configuration unless the user separately names an external file operation, which Hub clean must not perform. For `outputs/`, require a named workflow, an exact path list, and second explicit confirmation (二次确认).

Reject empty paths, repository or filesystem roots, home directories, traversal, symlinks, junctions, external Vaults, and original media. Immediately before actual deletion, revalidate every target and reject anything outside the approved scope.

## Authoring roles

`agency-agents` is not preinstalled. While authoring or materially extending a workflow, first decide whether a specialized role significantly improves domain judgment, safety/compliance, or delivery quality; cosmetic wording improvements do not justify sourcing a role. If it may improve a workflow and the local source cache is absent, the Agent may prepare a task-required local clone of the declared official source into `workspace/shared/authoring/agency-agents/` at its fixed commit. Record the official HTTPS source, fixed commit, destination, network use, and expected disk impact. Never use a remote agency-agents source and never make the source catalog a runtime dependency.

The authoring source follows the same impact rules and has a fixed provenance requirement. It must use the declared official HTTPS URL and fixed commit only: run `git clone --no-checkout <source> <destination>`, `git -C <destination> checkout --detach <locked commit>`, then require `git -C <destination> rev-parse HEAD` to equal the declared commit. Never use a branch or tag, and do not automatically pull. Before every reuse, verify that the cache resolves inside `HUB_ROOT/workspace/shared/authoring/agency-agents/`, is not a symlink or junction, origin matches the declared official HTTPS source, HEAD is detached at the declared commit, and the working tree is clean. If any check fails, do not use or overwrite it automatically; report the mismatch and ask the user how to proceed.

If the user declines, the source is unavailable, or no supplied role fits, construct a workflow-local role when it adds practical value. Omit a role when it adds no value; neither outcome blocks the workflow. A selected or constructed role must be a UTF-8 workflow-local `roles/<name>.md` file and must be declared in `metadata.roles`; immediately before use, load its snapshot with `load_role_snapshot` and use the returned content and digest.

Each role adapted from the source records its source URL, fixed commit/version, license, copied concepts, and local modifications. A self-authored role records `source: local`, its purpose, and local modifications; it does not invent external provenance. Existing workflow-local roles never auto-update when the shared authoring source changes.
