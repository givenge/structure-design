# 开发接续规则

本项目是 AI 主导、人工微调的通用机械结构设计平台。用户已经批准按开发计划分阶段实施；新会话无需重新确认已经确定的产品范围。

## 项目开发技能

- [project-maintenance](.agents/skills/project-maintenance/SKILL.md)：开发中涉及行为/契约变更、架构与工具链取舍、非显然修复或文档整理时读取，按规则、当前事实、决策原因分开维护。
- `.agents/skills/` 用于开发本项目的编码智能体；根目录 `skills/` 供产品内 CAD 设计智能体使用。

## 每次开始工作

1. 先读 `docs/development-plan.md` 的“当前接续点”和任务清单，再读与本次任务相关的架构、契约及代码。
2. 核对实际文件、运行状态和最近验证结果，不把计划中的目标当成已实现能力。
3. 从第一个依赖已满足的未完成项继续。某项依赖外部环境时，记录具体阻塞与解除方法，再继续可独立推进的任务；不要把阻塞项标为完成。
4. 保留现有 CadQuery/OCP/OCCT、React/Three.js、FastAPI 和版本保障，按最小完整改动演进。

## 每完成一项

- 对照该项验收条件运行必要检查；只有实现与验收都完成后，才将 `[ ]` 改成 `[x]`。
- 同步更新 `docs/development-plan.md` 的当前接续点、完成证据、问题和下一步；详细结果追加到 `docs/validation.md`。
- 历史交接、已收尾验证流水和过期说明归入 `docs/archive/`，在 `docs/README.md` 与归档索引保留入口；当前计划保留完整任务清单、未完成项、阻塞和下一动作，当前验证保留直接支撑下一步的证据。归档时保留原日期、失败结论与证据路径，并修正相对链接。
- 契约或行为变化同步更新文档、调用者、测试和 fixtures。历史验证记录保留，不能覆盖成新日期假装重新验证。
- 后端测试通过 `sh scripts/test-backend.sh ...` 或 `make test` 运行；测试脚本会隔离默认项目库，避免 `app.main` 导入时打开真实 `.local-data/`。
- 日常开发与 GitHub CI 默认只跑受改动影响的验证。先用 `make test-plan` 查看范围，`make test` 执行；单项任务优先用 `make test FILES='本次修改的文件列表'`，避免把工作区其它任务的改动一起重验。后端可精确到 pytest 节点，前端使用相关测试，浏览器只选对应场景。
- 定向验证通过后即停止，不例行补跑全后端、全前端、全部浏览器或历史大矩阵。全量只在用户明确要求或已明确排定的阶段/发布验收时使用 `make test-full`；有失败或影响面证据才扩大范围，并记录原因。同一源码已有合格证据时不重复验证。
- `scripts/ci_changed_tests.py` 的共享模块映射是边界回归集合，不代表覆盖全部传递依赖。行为变化须同时修改/增加对应测试并纳入本次验证；新模块、辅助文件或未知路径先补充映射，禁止自动回退全量。依赖、测试配置变化可扩大到受影响子系统，但不得连带其它子系统。
- 一次任务只占一个主状态；进行中/阻塞仍使用 `[ ]`，在条目中注明原因。禁止以“接口存在”“脚本写好”替代真实 CAD、模型或求解器验收。

## 每次结束或交接

在计划顶部写清：已完成什么、尚未完成什么、实际测试命令和结果、修改入口、是否有运行中的任务、环境阻塞、下一条可直接执行的动作。不要把唯一接续信息留在聊天记录里。

现有项目数据和模型凭据不进入源代码、测试 fixtures 或日志。迁移前先建立可验证备份；恢复使用新目录，不覆盖现有项目库。参数、实体、检查和分析必须绑定同一版本；几何/仿真失败不能伪装成功。

## 前端 UI 文案克制原则（Minimal UI Copy）

设计和实现所有前端页面时，严格遵循以下规则：

### 1. 默认不添加解释性文案

- 不要为了让页面显得完整而添加描述性文字。
- 不要在页面标题下方自动添加副标题、介绍或说明。
- 不要在表单、按钮、卡片、菜单和设置项旁边添加不必要的解释。
- 不要重复解释用户通过页面标题、字段名称、按钮文字或图标已经能够理解的信息。
- 不要为了填补页面留白而增加文字内容。
- 如果没有明确的文案需求，默认不生成辅助说明。

### 2. 禁止 AI 式填充文案

避免以下类型的内容：

- “欢迎使用 XXX 平台”
- “在这里，您可以……”
- “使用管理员分配的账户登录”
- “轻松管理您的设备”
- “通过以下操作完成配置”
- “请根据实际需求进行选择”
- “为您提供便捷、高效的管理体验”

以上只是示例，不是固定禁用词。任何没有实际信息价值的类似表达都应删除。

### 3. 每一段文案必须有存在的理由

添加任何可见文字之前，先判断：

- 是否提供了用户无法从现有界面直接理解的信息？
- 是否解释了重要限制、操作后果或安全风险？
- 是否能够帮助用户避免错误操作？
- 是否是完成当前操作所必需的信息？

如果以上均不成立，删除这段文案。

### 4. 保留真正有价值的信息

不要为了极简而牺牲可用性。

以下内容应当保留：

- 必要的字段标签和输入格式要求。
- 用户容易忽略的重要限制。
- 权限不足、操作失败等必要反馈。
- 删除、支付等具有重要后果的确认信息。
- 用户无法通过界面结构直接理解的必要提示。

### 5. 视觉设计优先于文字解释

- 使用布局、间距、分组、图标和控件状态传达信息。
- 使用清晰的字段标签代替冗长的字段说明。
- 使用具体的操作名称代替功能介绍。
- 使用 Tooltip 或按需展开的帮助信息承载非必要说明。
- 不要通过增加文字来弥补糟糕的布局设计。

### 6. 实施前端任务时的检查

完成页面后，主动检查所有可见文案：

- 删除没有实际信息价值的副标题。
- 删除重复的解释性文字。
- 删除为了填充空间而生成的描述。
- 检查是否存在未经需求确认而擅自添加的产品规则或业务说明。

最终目标：让界面通过结构、控件和交互表达功能，而不是依靠大量文字解释界面。

**核心原则：没有必要说的话，就不要出现在 UI 中。**

<!-- CODEGRAPH_START -->
## CodeGraph

In repositories indexed by CodeGraph (a `.codegraph/` directory exists at the repo root), reach for it BEFORE grep/find or reading files when you need to understand or locate code:

- **MCP tool** (when available): `codegraph_explore` answers most code questions in one call — the relevant symbols' verbatim source plus the call paths between them, including dynamic-dispatch hops grep can't follow. Name a file or symbol in the query to read its current line-numbered source. If it's listed but deferred, load it by name via tool search.
- **Shell** (always works): `codegraph explore "<symbol names or question>"` prints the same output.

If there is no `.codegraph/` directory, skip CodeGraph entirely — indexing is the user's decision.
<!-- CODEGRAPH_END -->
