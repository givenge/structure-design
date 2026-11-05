# 开发接续规则

本项目是 AI 主导、人工微调的通用机械结构设计平台。用户已经批准按开发计划分阶段实施；新会话无需重新确认已经确定的产品范围。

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
- 一次任务只占一个主状态；进行中/阻塞仍使用 `[ ]`，在条目中注明原因。禁止以“接口存在”“脚本写好”替代真实 CAD、模型或求解器验收。

## 每次结束或交接

在计划顶部写清：已完成什么、尚未完成什么、实际测试命令和结果、修改入口、是否有运行中的任务、环境阻塞、下一条可直接执行的动作。不要把唯一接续信息留在聊天记录里。

现有项目数据和模型凭据不进入源代码、测试 fixtures 或日志。迁移前先建立可验证备份；恢复使用新目录，不覆盖现有项目库。参数、实体、检查和分析必须绑定同一版本；几何/仿真失败不能伪装成功。

<!-- CODEGRAPH_START -->
## CodeGraph

In repositories indexed by CodeGraph (a `.codegraph/` directory exists at the repo root), reach for it BEFORE grep/find or reading files when you need to understand or locate code:

- **MCP tool** (when available): `codegraph_explore` answers most code questions in one call — the relevant symbols' verbatim source plus the call paths between them, including dynamic-dispatch hops grep can't follow. Name a file or symbol in the query to read its current line-numbered source. If it's listed but deferred, load it by name via tool search.
- **Shell** (always works): `codegraph explore "<symbol names or question>"` prints the same output.

If there is no `.codegraph/` directory, skip CodeGraph entirely — indexing is the user's decision.
<!-- CODEGRAPH_END -->
