# 本轮验证记录

## 2026-10-29：ARM 三通 Agent 草图工具故障的本地修复（ARM复测待执行）

- ARM 实测项目 `DN15 双卡压等径三通（Agent 测试）` v5 的规格更新成功，但远程 Agent 写入初始草图时只收到泛化 `invalid_tool_arguments`。本地复现确认两项状态校验阻止该流程：空白项目在无 solid feature 时拒绝保存草图；草图-only 的 `geometry=null` 修订又被 `Store.load` 按缺少求解报告判为快照损坏。Agent 把 Pydantic 校验错误压成通用文本，也无法让模型定位错误。
- 修复：无实体空白项目允许存放草图；只有该合法 sketch-only 状态下不要求 B-rep sketch report；Provider Agent 收到最多8条字段路径/校验消息，错误输入值、context 和 URL 不会包含在反馈中。新增持久任务回归：先提交非法 circle radius，检查反馈含 `sketch.entities.0.circle.radius` 且不含原值，再让模型修正并写入，确认 v2 加载及失败步骤审计数据一致。
- 验证：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py backend/tests/test_requirements.py backend/tests/test_sketch.py backend/tests/test_sketch_features.py` → **73 passed /177.63s**；`git diff --check` 通过。未改前端或数据库 schema。
- ARM 仍运行 `74a3aa7`，服务 active，health HTTP 200；现有 v5 测试项目保留、特征树为空。修复尚未推送/部署，因此不据本地结果声称三通建模完成。下一步推送、部署后，在该项目复跑远程 Agent，并核实草图、OCCT 实体、同版检查及 STEP 导出。

## 2026-10-29：GitHub CI 按改动范围选择回归套件

- 新增变更分类器与单一聚合 `test` job：文档变更跳过代码套件；后端测试文件只跑对应模块，公共夹具/共享领域代码跑完整后端；后端应用源文件还跑浏览器关键流程；solver-only 只跑 solver 基线；前端变更跑 Vitest、生产构建和浏览器流程；仅 E2E 变更跑浏览器流程。工作流、依赖/测试脚本、未知根配置及手动 `workflow_dispatch` 仍执行完整回归。保留名为 `test` 的汇总状态，供现有 branch protection 使用。
- 变更分类器 `python3 -m unittest scripts.test_ci_changed_tests -v` → **13 passed**，覆盖路径分类、push/PR SHA 范围及手动全量；另对 docs-only、frontend、backend materials、共享后端夹具和 solver-only 路径做选择器冒烟检查，结果符合预期；Ruby YAML parser 成功解析 workflow；`py_compile` 与 `git diff --check` 通过。
- 本地实施时未运行全套产品测试；工作流改动本身会触发首轮全量 Actions。首轮实际结果及针对性修正见下一节。

## 2026-10-29：修正首轮全量 CI 的工程图参数行断言

- 首轮 Actions `40840616915` 的后端套件 **515 passed /2 failed /958.76s**。两项是同一个 sweep/loft 参数化用例：新增 `operation=add` 后尺寸表包含新参数，旧断言未更新；参数模型还会为可选 `target_feature_id` 序列化空字符串，工程图因此多了一条空白行。
- `_drawing_schedules` 现在略过 `None`/空字符串参数，保留明确的 `operation=add`；用例同时断言操作行存在、空目标行不出现。定向命令 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing_sources.py::test_real_sweep_and_loft_details_bind_final_step_and_complete_sources` → **2 passed /1 弃用提醒 /34.92s**；`py_compile` 和 `git diff --check` 通过。
- 首轮 CI 在后端失败后未运行 solver、前端、构建或浏览器步骤。修正提交 `31a7b0b` 已推送；后端相关回归通过，但浏览器步骤超出120秒限制（见下一节）。预部署备份 `/home/ubuntu/structure-design-backups/pre-cad-ci-20261029-5c899c9` 已验证（56 文件，目录0700），正式服务仍运行旧版本。

## 2026-10-29：提高慢速 CI 环境的浏览器流程时限

- 提交 `31a7b0b` 的后端工程图/STEP 回归通过；浏览器关键流程在 GitHub runner 的总时限120秒处超时，日志显示执行到草图编辑检查，未得到交互断言失败。相同提交本地 `cd frontend && npm run test:e2e -- --grep 'first-run admin creates a CAD project and downloads STEP and PDF'` → **1 passed /55.7s**。
- 将 Playwright 单用例总时限从120秒提高至300秒，`expect` 单步时限维持60秒。改后本地重复 `npm run test:e2e -- --grep 'first-run admin creates a CAD project and downloads STEP and PDF'` → **1 passed /59.5s**；提交 `74a3aa7` 的 CI `40846004600` 浏览器关键流程通过，job **4m31s**。

## 2026-10-29：推送 CAD/CI 更新并部署 ARM

- 推送提交：`5c899c9`（通用 CAD 与按改动选择 CI）、`31a7b0b`（工程图参数表省略空参数，保留 `operation=add`）及 `74a3aa7`（Playwright 总时限300秒）。首轮全量 CI `40840616915` 后端 **515 passed /2 failed /958.76s**，两项为 sweep/loft schedule 旧断言；修复后定向工程图/STEP 后端回归通过，但当时浏览器流程超时。提高时限后 CI `40846004600` 浏览器流程成功，整轮4m31s；选择器13项本地测试通过。没有因首轮测试失败而部署。
- 部署前将 ARM `/home/ubuntu/structure-design-data` 备份到 `/home/ubuntu/structure-design-backups/pre-cad-ci-20261029-5c899c9`，备份工具 `verify` 显示 **56 files**，目录权限 `0700`、owner `ubuntu`。保留该备份用于回滚。
- ARM `/home/ubuntu/structure-design` 快进至 `74a3aa7`，工作树干净。SciPy 1.18.1 及其余锁定依赖均已安装；`make build` 成功（Vite 4.95s）。使用 `sudo -n systemctl restart structure-design.service` 后服务 active，loopback health、公网首页、`/api/v1/health` 和 `/api/v1/auth/status` 均 HTTP 200；认证仍已初始化（`setup_required=false`），health `production_validated=false` 未改变。生产前端 bundle 已更新。
- 部署后正式库和部署前 SQLite 备份均 `PRAGMA integrity_check=ok`；projects/users/versions/members/tasks/analysis_runs 核心计数分别为 **3/1/35/3/24/0**，所有 `versions(project_id,version,data)` 汇总摘要一致，项目数据未变。未在生产执行设计写入、账户管理或删除操作；未用已登录的公网浏览器再跑 UI smoke，验证范围为 GitHub Playwright 临时库、本地 Playwright 和 ARM HTTP/数据库检查。独立数据卷仍未接入，P8.1 继续未验收。

## 2026-10-29：GitHub Actions 数据库版本断言修复

- 最近连续失败的 CI 运行（40802360199、40802640709、40803600075、40803758336、40807968206、40808620439）都在后端测试阶段失败；466 项通过、2 项失败。两个失败分别来自 test_backup.py 和 test_store_migrations.py：SQLite 当前结构版本为6，旧测试仍把6写死为“不支持版本”，并将当前版本号断言硬编码为6。CI workflow 本身配置正常，失败不是 GitHub runner 或磁盘问题。
- 未移除 CI。将“未知版本”改为 DATABASE_VERSION+1，并把当前版本断言改为引用 DATABASE_VERSION；后续 schema 版本升级不必手工同步这些值。提交 3e3a768、43767bf 已推送到 main。
- 定向命令 sh scripts/test-backend.sh -q --tb=short backend/tests/test_backup.py::test_version_one_database_can_be_backed_up_before_account_migration backend/tests/test_backup.py::test_unknown_database_version_is_not_backed_up backend/tests/test_store_migrations.py::test_unsupported_database_version_is_rejected_without_changes backend/tests/test_store_migrations.py::test_new_database_initializes_current_structure_and_wal backend/tests/test_store_migrations.py::test_shared_schema_module_needs_only_standard_library → **6 passed /3.16s**。
- 第一轮重复执行 40812766506 已请求取消；最终修复提交的完整 GitHub CI 运行 40813012994 已完成且 conclusion 为 success。workflow 仍覆盖完整后端、solver、前端、生产构建和 Playwright 浏览器流程。失败的旧运行约耗时14–15分钟。

## 2026-10-29：通用自由形参数化根实体

- 空白项目可从无依赖的 extrude、revolve、sweep 或 loft 草图特征生成一个制造零件；后续 extrude/cut/hole 等通用操作必须显式依赖该根特征。服务层同步创建 PartDefinition/PartInstance，最终 STEP 回读保持有效单实体。Agent 指引现在要求先检查通用特征能否组合，不会只因缺少“三通”语义特征便宣称无法建模。
- 前端 blank 项目默认提供自由形零件入口，矩形/圆形截面可选择 XY/XZ/YZ 草图面与拉伸方向；已有壳体/CNC/钣金项目入口保留。P2.6 作为通用建模基础能力验收；生产代码无三通/管件专用特征。
- 真实 CAD 回归以主管圆柱、垂直支管和两路圆孔切除组成管件概念体，检查 OCCT 有效、单实体体积变化、PartDefinition 来源特征及 STEP 回读；该回归不计算内部空腔连通性、流体性能或双卡压接口适配。
- 定向命令 sh scripts/test-backend.sh -q --tb=short backend/tests/test_requirements.py::test_blank_project_can_create_a_freeform_part_and_compose_sketch_features backend/tests/test_requirements.py::test_blank_project_first_shell_produces_real_step_geometry backend/tests/test_requirements.py::test_blank_cnc_stock_pocket_and_counterbore_produce_real_step backend/tests/test_sketch_features.py → **19 passed /1 Starlette-httpx 弃用提醒 /114.81s**；根类型回归 sh scripts/test-backend.sh -q --tb=short backend/tests/test_requirements.py::test_blank_project_can_use_each_other_sketch_solid_as_its_root → **3 passed /1 warning /3.31s**；领域和导入回归 sh scripts/test-backend.sh -q --tb=short backend/tests/test_domain_service.py backend/tests/test_step_import.py::test_import_preserves_step_tree_geometry_name_and_original_file → **44 passed /1 warning /3.71s**。
- 前端 cd frontend && npm run build 成功（最终构建 1.46s）；后端相关文件 py_compile 成功，git diff --check 通过。保留现有 Zod 注释提示和 Three.js chunk >500 kB 提示。未部署 ARM、未修改生产项目库。尚未支持同项目多个原生自由形零件体；流道连通、压接配合、密封和承压检查仍未实现。

## 2026-10-29：P2.7 多个原生参数化零件体

- `Project.graph` 与 CAD worker 都按特征依赖建立根体归属：每个自由形根 ID 标识一个制造零件；后续实体操作必须直接依赖且只归属一个根，跨根依赖、跨根 `target_feature_id` 和 STEP 目标与本地根混用都会拒绝。多个原生根允许与一个 shell 同存；CNC stock 和钣金 blank 继续走各自的专用工艺约束，无数据库/API schema 迁移。
- CAD 以每个根独立构建和缓存聚合体，根 A 重算不会让根 B 的 primitive 或聚合特征进入 `recomputed_feature_ids`。生成的 PartDefinition/PartInstance 沿用现有来源 ID 同步；可以追加同一定义的独立实例。隔离集成用例覆盖 shell + 两个原生根、每根自身切孔、跨根拒绝（领域模型与 worker）、B 件副本、整装 STEP 四实体读回，以及只更新 A 根并确认 B 根未重算。
- 前端 AddFeature 提供实体归属选择，可选现有 shell/自由形根、STEP 目标，或“新建独立零件”；默认从当前选中实例推导根体。浏览器关键流程从现有外壳项目通过对话框创建两个新拉伸根，分别保存版本并核对实体数。Agent 与机械设计技能要求每个特征归属单一根、禁止跨根特征引用。
- 验证命令与结果：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_requirements.py backend/tests/test_cad.py backend/tests/test_sketch_features.py backend/tests/test_assembly.py` → **72 passed /1 warning /200.14s**；`cd frontend && npm test -- --run` → **160 passed /6 files**；`cd frontend && npm run build` → 成功（1.46s）；`cd frontend && npm run test:e2e` → **1 passed /21.2s**；`python3 -m py_compile backend/app/cad.py backend/app/domain.py backend/app/service.py backend/app/agent.py backend/app/rules.py backend/tests/test_requirements.py`、`git diff --check` → 通过。构建保留既有 Zod 注释警告和 Three.js >500 kB 提示。
- 定向重跑修复了一个兼容性回归：壳体螺柱盲孔校验要求 edge-treatment 特征按原有顺序先于螺柱融合；每个 body 现在保留该顺序，`test_shell_edge_treatments_produce_real_geometry_and_reject_bad_sizes` 的 fillet/chamfer 两例均通过。
- 仅使用测试脚本隔离数据目录和 Playwright 临时库；未读写 `.local-data/`，未部署或修改 ARM 生产项目。P2.7 已验收；此能力不检查流道连通、压接配合、密封、承压或制造级接口适配。

## 2026-10-29：ARM 全流程验收与网页使用手册

- 生产工作台：创建新的演示外壳项目，不修改既有生产项目。模板生成有效 OCCT 实体。远程模型将下壳参数改为 180 × 120 × 45 mm、壁厚 2.4 mm、外圆角 6 mm，写入 v2；同版报告如实指出装配总高 47.2 mm 超过原项目约束。将演示项目尺寸约束暂存为 200 × 140 × 60 mm 并保存到 v3 后，报告显示 **25 通过、0 需修改、8 未验证**。v3 包含两件制造实体，工程图/强度/密封等未验证项保持未验证。操作日志显示 `已下载 STEP · v3`；没有独立读取/校验下载文件的字节内容。演示项目已归档，原有项目与管理员数据未改。
- 项目/用户管理：ARM 上创建仅绑定 `127.0.0.1:43018` 的临时 FastAPI 实例，`DESIGN_DATA_DIR=/tmp/structure-design-manual-20261029-a1e8a6a`，健康接口返回200。临时数据库中创建管理员、普通用户和空白项目，验证可分配用户选择器、viewer→editor 角色切换、归档后从 `/api/v1/projects` 隐藏、恢复、密码重置和用户/项目删除。密码重置后旧用户会话及旧密码登录均为401，新密码登录200，管理员会话仍有效；删除后剩余一个管理员且没有项目。临时实例、目录及 SSH 隧道已关闭并删除；测试没有访问生产项目库。
- 网页手册：新增 `frontend/public/manual.html`，路径为 `https://arm.grandy.fun:8096/manual.html`；工作台与管理页都增加“使用手册”入口。页面内含10张来自本次实际界面的截图，账户/项目管理截图仅使用合成测试账户和隔离库。HTTP 手册及截图返回200；生产工作台导航可见手册链接。
- 验证：本地 `cd frontend && npm run build` → 成功（Vite 1.46s）；远端 `cd /home/ubuntu/structure-design && make build` → 成功（Vite 5.06s），`structure-design.service` 重启后 active；`git diff --check` 通过。手册及10张截图逐项、公网 health、auth/status HTTP 均为200；health 的 `production_validated=false` 保持。构建保留 Zod 注释提示与 Three.js 508.45 kB chunk 提示。未运行完整自动测试套件。
- 接续状态：P1.7/P1.8 保持 `[ ]`，本轮未覆盖活动任务/分析对归档删除的拒绝、管理员/项目所有者删除保护及关联工件实际清理，不能据此标为完全验收。下一步在隔离目录补齐这些边界，再继续 P8.1 独立持久数据卷上的备份/恢复验收。

## 2026-10-29：ARM 用户管理增强部署

- 提交 `4b44ede` 已推送并部署至 `/home/ubuntu/structure-design`。部署前创建 `/home/ubuntu/structure-design-backups/pre-user-controls-20261029-4b44ede` 并验证 **56 个文件**，备份目录权限 `0700`。
- 远端 `make build` 成功（4.71s），`structure-design.service` 重启后 active。公网 HTTPS 首页、health、auth/status 返回200；生产 bundle 检查到密码重置、用户删除和项目成员选择入口。SQLite 没有迁移，结构仍为6；部署前后旧表计数及版本快照摘要一致，`integrity_check=ok`，归档数0。
- 未在生产账户上调用重置或删除，也未运行自动测试、API/权限回归或浏览器交互。`production_validated=false` 未改变，P1.8 仍待验收；生产删除会级联移除该账户的任务/分析记录，界面有明确确认提示，创建备份后才开放此操作。

## 2026-10-29：用户重置密码、删除与项目成员选择（待验收、未部署）

- 新增管理员 `PUT /api/v1/admin/users/{user_id}/password`，密码至少12位；更新密码并撤销目标用户的其它会话，当前管理员的会话保持可用。新增 `DELETE /api/v1/admin/users/{user_id}`：管理员账户受保护；仍拥有项目或有排队/运行任务、运行中分析的账户拒绝删除。删除普通账户会按当前 SQLite 外键清除成员关系和任务/分析历史，并清理相关 Agent 附件与分析场文件；操作审计保存的是历史 actor 字符串，保留不变。失败文件清理返回 `artifact_cleanup_pending`。
- 新增 owner/管理员限定的 `GET /api/v1/projects/{id}/assignable-users`，仅列普通账户供选择，包含已加入项目的成员以便修改其角色。项目成员表单由用户名自由输入改为选择框。
- 未修改 SQLite 结构；尚未部署 ARM。待运行前端构建、后端语法检查；未运行测试或浏览器/API流程验收。删除操作会永久移除目标账户关联的任务和分析记录，因此界面在确认时明确告知；服务端另外阻止删除项目所有者和活动工作用户。
- 状态：P1.8 保持 `[ ]`，需隔离目录 API 回归及 UI 验收后再部署。部署本身不迁移数据库；实际删除仍需要管理员显式确认。

## 2026-10-29：ARM 项目管理部署与数据库迁移

- 提交 `29483a9` 已推送至 `main` 并部署到 `/home/ubuntu/structure-design`。迁移前使用 `scripts/project_backup.py backup` 创建 `/home/ubuntu/structure-design-backups/pre-p1.7-20261029-29483a9`，再用 `verify` 复验 **56 个文件**；备份父目录和备份目录均为 `0700 ubuntu:ubuntu`。
- 远端 `make build` 成功（4.71s）；`structure-design.service` 重启后 active。SQLite 结构由5升至6；旧表行数与备份一致，所有 `versions(project_id,version,data)` 数据摘要一致，`PRAGMA integrity_check` 返回 `ok`，新归档记录数为0。`/api/v1/health` 保持 `production_validated=false`，`/api/v1/auth/status` 为 `setup_required=false`。
- 公网 `https://arm.grandy.fun:8096` 首页、health、auth/status 均返回200；首页引用的新生产 JS bundle 包含“项目管理”“用户管理”及 `project-management` 入口。远端代码工作树干净，HEAD 为 `29483a9`。未触碰或删除任何现有生产项目。
- 尚未对生产项目调用归档/删除，也未运行浏览器端到端或后端/前端测试；P1.7 保持 `[ ]`，需后续使用隔离项目完成角色越权、归档写保护、活动任务拒绝、删除工件清理及 UI 交互验收。P8.1 独立数据卷缺失仍未解决。

## 2026-10-29：项目管理、归档、删除与独立用户页（实现待集成验收）

- 新增 `/api/v1/project-management`，按当前账号角色返回项目及 `archived_at`；新增 owner/管理员项目归档/恢复和永久删除接口。活动 Agent 任务或分析会阻止归档/删除；归档项目不出现在 `/api/v1/projects` 工作区列表，服务端写入入口也会拒绝，恢复后才可修改。
- SQLite 结构从5升至6，使用 `project_archives` 表保存归档时间；新增结构5识别/迁移，并更新项目备份工具可识别结构5。删除操作在 `BEGIN IMMEDIATE` 中移除设计版本、操作、候选、成员、任务与分析记录；完成事务后只清理经路径约束验证的项目版本目录、分析目录和任务附件。共享工件目录不删除；文件系统清理失败由 `artifact_cleanup_pending` 返回。
- 前端将成员角色分配迁入项目管理整页，按项目所有者/管理员显示可用动作；增加归档/恢复区、删除二次确认和运行任务/待保存草稿保护。账户创建/列表拆到仅管理员可见的用户管理页。现有 `owner/editor/viewer` API 授权语义保留。
- 检查：`npm run build` → 成功（Vite 1.48s；保留既有 Zod 注释提示与 Three.js 508.45 kB chunk 提示）；`python3 -m py_compile backend/app/database.py backend/app/store.py backend/app/main.py scripts/project_backup.py` → 通过；`git diff --check` → 通过。未运行后端/前端测试或浏览器/API验收；本地 `.local-data/` 未打开，数据库迁移未执行，未部署服务。
- 当前状态：P1.7 实现完成但验收未完成，保持 `[ ]`。下一步在独立临时数据目录验证 v5→v6 迁移、归档写保护、角色越权、活动任务拒绝、删除文件清理与浏览器页面，再决定部署；部署前先创建并校验现有库备份。无运行任务；P8.1 独立数据卷仍是另一条未解除的环境阻塞。

> 历史记号说明：2026-10-19 的 `v1`/`v2` 曾指两套 API/模型原型；其中 v2 是扩展装配的只读原型，已于 2026-10-20 删除。记录中的 `v1`–`v4` 若跟在项目、STEP 或快照后面，则表示该项目的设计修订号。当前产品只有 `/api/v1` 和 `schema_version: "1.0"`；SQLite 结构号只表示本机数据库迁移。旧验证记载保留为当时的事实，不构成旧格式兼容目标。

起始验证日期：2026-10-15（Asia/Shanghai）。初始为空目录；本记录按日期追加阶段验收，不覆盖历史结果。后续完整制造交付能力仍按 architecture.md 分阶段实施。

## 已运行

| 验证 | 实际结果 |
|---|---|
| 后端全套 `.venv/bin/python -m pytest -q` | **52 passed**，18.14 s |
| 其中真实 CAD 集成 | **19 passed**，含实体、STEP/STL、间隙、缓存、失败导出保护 |
| 其中真实 HTTP 闭环 | 创建→包络→干涉→修复→壁厚→回滚→导出→恢复→助手→候选→重新加载，通过 |
| 前端 `npm test` | **18 passed**：协议、版本、网格、候选、撤销/重做、错误与会话续期 |
| 前端 `npm run build` | TypeScript 与 Vite 生产构建通过 |
| 启动脚本 | `sh -n scripts/dev.sh` 通过；分别启动的 Vite/FastAPI 在浏览器实际联调 |
| 内核/绑定 | CadQuery 2.8.0 / OCP distribution 7.9.3.1.1 / runtime 7.9.3.1 / OCCT 7.9.3 |
| 运行环境 | Python 3.13.3，macOS arm64，Node 25.2.0 |

FastAPI/Starlette 测试客户端对 httpx 给出一条弃用提醒，当前测试均通过；尚未迁移到其新的测试客户端依赖。没有把提醒过滤掉或当作功能失败。

## 用户要求的测试覆盖

| 要求 | 测试文件与检查点 |
|---|---|
| 参数合法性 | test_domain_service.py / test_api.py：非法范围、类型、NaN、Infinity、额外参数 |
| 特征依赖、循环 | test_domain_service.py / test_cad.py：缺失依赖、循环、稳定ID |
| 增量重算 | test_cad.py / test_workflow.py：组件修改只重算对应特征，壳修改传播下游 |
| 失败回滚 | test_domain_service.py / test_workflow.py：参数/几何错误不提交版本，不替换已有STEP |
| 器件干涉 | test_cad.py：圆角墙面和最终实体的真实距离/相交体积；test_workflow.py：干涉可修复 |
| 几何成功与失败 | test_cad.py：实体有效性、非法柱/筋/孔、未支持特征、I/O错误分类 |
| 制造规则 | test_domain_service.py：尺寸、间隙、壁厚、结构、未执行专业检查 |
| STEP导出 | test_cad.py / test_workflow.py：实际导出后回读，比对实体数量、体积和精确包围盒 |
| 保存、加载、恢复 | test_workflow.py：关闭应用实例后重新加载同一数据库，历史恢复创建新版本 |
| 优化硬约束 | test_domain_service.py / test_workflow.py：seed复现、不可行候选不得评分、真实CAD过滤 |
| 前后端版本 | test_api.py / test_domain_service.py / 前端schema/store测试：旧版本、错误mesh/report、CAS |
| Agent操作边界 | test_api.py / test_domain_service.py：模拟供应商工具响应执行实际工具，破坏性确认保护、严格本地解析 |

## 浏览器实测

本轮在真实本地服务中创建了“工业控制器外壳”，未使用 mock 项目或生成网格替代 CAD。

1. v1：默认 150 × 100 × 40 mm 下壳、独立盖板、两器件和四孔柱。
2. v2：参数面板把壁厚 2.0 改为 2.4 mm，实体、质量、检查与版本同步更新。
3. v3：助手执行“壁厚改为 2.6 mm”，显示 `update_feature_parameters` 调用并保存新版本。
4. 对 v3 运行 seed=42、count=3 的真实候选搜索；查看独立指标和两个实际 CAD 网格的并排视图。
5. 应用候选2得到 v4：下壳 153.69 × 95.375 × 36.53 mm，壁厚 1.713 mm；装配总高 38.73 mm。
6. 通过浏览器实际下载 STEP 和完整项目 JSON，并对下载的文件再次用 CadQuery 校验。

下载文件实测：STEP 131,010 bytes；JSON 527,699 bytes；2个合法制造实体；体积 **88,448.5894049172 mm³**；实体边界 **153.69 × 95.375 × 38.73 mm**；JSON/几何/检查均为 **v4**。0项硬规则失败、4项专业能力未验证。估算 ABS 质量约 **92.0 g**。

本机交付样本保存在 `.artifacts/enclosure-v4.step`、`.artifacts/enclosure-v4.json` 与 `.artifacts/editor-v4.jpg`，这些是运行产物，不是源代码或制造批准。

## 实测发现并修复的问题

- STEP 包围盒：网格化影响默认包围盒计算，产生约0.0028 mm差异。改用 OCCT `AddOptimal` 精确计算，并保留1e-4 mm的回读验证容差。
- 筋/柱填塞盲孔：最终布尔实体可能有合法实体但丢失声明孔。现在检查每个盲孔区域的材料占据体积；填孔返回 `blocked_boss_hole`、相关特征诊断并回滚，缓存命中也不能绕过。
- 非法本地指令：拒绝负号、非毫米单位、否定与歧义句，避免错误修改。
- 前端陈旧数据：校验几何、检查与候选来源版本；失败后保留有效模型；后端重启后可更新会话。

## 尚未验证或未实现

未对外部付费模型端点执行真实请求，仅用协议模拟测试验证适配器与工具调用；默认助手明确是有限的本地解析。没有做 Linux/Windows 部署、长时间负载、大型装配性能、资源超时/取消、多用户认证或专业制造验证。基础制造工程图/PDF/DXF、完整盖板紧固结构、卡扣、密封槽、拔模、模流与有限元不在已完成清单中。

## 2026-10-18：P0.2 基线重验

- `sh scripts/test-backend.sh -q`：**94 passed，1 warning，23.65s**；本轮备份/迁移新增修复之前的测试时点，修复后结果另记。
- `cd frontend && npm test`：**18 passed / 3 files**，391ms。`npm run build`：TypeScript/Vite 通过，1.53s；JS 852.29kB / gzip 228.32kB，保留 >500kB 提示。
- 环境：macOS 27.0 arm64、Python 3.13.3、Node 25.2.0、npm 11.21.0；后端 requirements.lock 的63包全部匹配，额外 pip 25.1.1；前端114个已安装锁定包匹配，51个跨平台 optional 包未安装。未升级依赖。
- CadQuery 2.8.0、OCP distribution 7.9.3.1.1 / runtime 7.9.3.1、OCCT 7.9.3。
- 使用 `.venv/bin/python` 加载旧 `.artifacts/enclosure-v4.json`，经 `Project`/`GeometryResult` 验证；CadQuery 真实回读 `.artifacts/enclosure-v4.step`。设计/几何/检查均为 v4；2个有效制造实体，体积 **88448.5894049172mm³**（与JSON差4.07e-10），精确边界 **153.69×95.375×38.73mm**（最大差7.1e-15mm）。输入文件前后 SHA-256 相同。
- 环境与旧样件详细摘要：`.artifacts/p0-baseline-environment-20261018.json`、`.artifacts/p0-baseline-old-sample-20261018.json`；只记录环境/版本/数值与哈希，不含模型凭据。
- 原始2026-10-15和2026-10-16记录保留；本轮未重做浏览器交互或真实外部模型调用。

## 2026-10-19：P0.3–P0.6 与 P1.1

### 最终完整检查

| 命令 | 实际结果 |
|---|---|
| `make test` → `sh scripts/test-backend.sh -q` | **177 passed，1 warning，27.99s** |
| `make test` → 独立求解器脚本自检 | **6 tests，0.031s，OK** |
| `make test` → `cd frontend && npm test` | **83 passed / 4 files，280ms** |
| `make build` → TypeScript / Vite | **通过，1.39s**；JS852.36kB / gzip228.34kB |
| `sh scripts/test-backend.sh -q backend/tests/test_domain_v2.py backend/tests/test_api_v2.py backend/tests/test_store_migrations.py backend/tests/test_backup.py` | 中间集成时点 **124 passed，11.49s**；后续布尔矩阵回归包含在最终177项中 |

日志：`.artifacts/test-suite-20261019.log`。现有 Starlette/httpx 测试客户端弃用提醒、主包>500kB提示仍保留，没有升级依赖或屏蔽提示。v2客户端契约按需加载，前端现有v1编辑界面不发生切换。

### 备份、恢复与迁移

- 修复了 SQLite `LIKE 'sqlite_%'`/`GLOB 'sqlite_*'` 名称排除不可靠的问题：合法数据库可经 `writable_schema` 将触发器重命名为 `sqlite_hidden`，`integrity_check=ok` 不能证明没有触发器。新增回归先复现7项失败，修复后对完整 `sqlite_master`（含隐式索引）与已知结构比较，并在结构版本已为1时仍验证。
- 后端持久化拒绝坏JSON/非对象、身份或版本错配、旧视图覆写、跳版/复用版本、坏v2文件索引/目录/文件摘要。失败返回明确错误，CAS和事务回滚保留原版本。
- 备份工具保持只依赖标准库，新增v2文件索引和空文件目录支持；新checksum不能掩盖旧快照身份/版本、损坏文件或目录越界，恢复不覆盖已有目标。测试覆盖旧候选/历史、WAL一致快照、失败清理、私密权限、未知schema与迁移回滚。
- 真实验收命令：`sh scripts/test-backend.sh -q .artifacts/test_p0_recovery_acceptance_20261019.py` → **1 passed，5.24s**。原 `.local-data/` 只读备份至 `.artifacts/p0-verified-backup-20261019`，恢复至 `.artifacts/p0-restored-20261019`；仅恢复库从结构版本0采纳为1。原库DB/WAL/SHM及关联文件hash前后完全一致。
- 1项目、4版本、6操作、1候选记录保持；每条版本与候选原文保持。四个历史STEP均为2有效实体，v1–v4体积分别为 **98076.6015351595、105362.10948516415、108990.53779766591、88448.5894049172 mm³**；3个候选用真实CAD重算，全部历史可经v2兼容读取和原文摘要追溯。
- 结果：`.artifacts/p0-recovery-acceptance-20261019.json`。原库没有被迁移；恢复库和备份保留在私有产物目录，不复制真实项目或模型凭据到源代码/fixtures/日志。

### 独立求解器真实运行

- 当日命令：`python3 .artifacts/solvers/linux/run-container.py --offline /solver/chrono/bin/python /evidence/verify-linux-20261019-complete.py` → **退出0**。无网络、无DISPLAY、无GPU设备，独立Linux amd64用户态执行Chrono10.0.0 / Python3.12.15、Gmsh4.15.2、CalculiX2.23。
- Linux Gmsh首次导入缺少libXft/fontconfig，新增33包原生依赖锁后实跑通过；与133包Chrono、11包CalculiX共177安装包的记录SHA256逐项匹配。未修改应用venv、未挂载项目数据/模型配置。
- Chrono恒力/恒力矩粗/细步长最大相对误差 **0.1% / 0.05%**，减半步长变化 **约0.049975%**；均低于基本门槛。Gmsh生成 **998节点/433 C3D10**，拉杆最大伸长相对误差 **4.9999999918171056e-8**、全应力分量误差 **5.069887e-14**、反力平衡误差 **1.4656048535231667e-16**。
- `.artifacts/solvers/linux/sha256-20261019.txt` 的 **16项文件哈希均OK**；系统、锁、日志、数值和命令详见 [solver-baseline.md](solver-baseline.md)。本轮耗时/峰值内存约247MB只对应小样例。
- 运行范围：macOS arm64 的 Podman VM 内由Rosetta转译Linux amd64，证明用户态依赖和基本CPU计算可运行；没有声称原生x86_64服务器性能验收。关节/闭环/小角度摆、悬臂、三级网格、薄板、奇异应力和载荷映射仍属于P5/P6。VM已关闭、无残留求解进程；宿主剩余空间约4.4GB。

### v2 领域、读取与前后契约

- 新领域支持制造/采购/参考零件定义、重复实例的独立位姿、显式基准及失效原因，拒绝重复/缺失引用和非有限/非单位四元数；此项不包含通用参数化特征或HTTP写接口。
- v1适配保留原JSON原文和SHA256、CAD协议1、完整几何附加字段；壳体融合特征用来源引用保留。只在原项目坐标配恒等实例；非恒等或布尔矩阵、错配assembly/feature/part、失败/旧版本几何被拒绝，不臆造局部变换或基准。
- `test_api_v2.py` 用真实独立CAD worker完成创建→修改→读取当前/历史→原文逐字比对→受保护文件下载→STEP回读，验证2实体/体积、hash/版本、会话鉴权、v2只读、v1隔离、缺文件/符号链接/损坏文件拒绝。元数据/文件完整性测试中的文本文件明确不作为真实CAD证据。
- 文件协议在领域、持久化、前端和标准库备份间一致，最多一个STEP/一个STL，basename/版本/size/hash受校验。v1本身没有历史文件hash，兼容视图计算当前文件身份，不证明读取前不存在外部改动。
- 跨栈真实验证：`sh scripts/test-backend.sh -q .artifacts/test_p1_v2_acceptance_20261019.py` → **1 passed，3.61s**，生成公开默认模板真实CAD及原生Unicode边界两份HTTP响应。通过Vite SSR直接加载`schema_v2.ts`解析并逐字段比对，**2份全部通过**，2实体/体积98076.60153515887mm³、100码点名称与1000码点原因均保留。结果 `.artifacts/p1-v2-contract-acceptance-20261019.json`。
- 本轮未重做浏览器UI交互或真实外部模型调用；没有增加团队权限、通用CAD、工艺目录或应用内分析成功占位。后续从P1.2继续。
- 收尾检查：7份README/docs文档的本地链接全部存在，计划勾选与已验收P0/P1.1一致；`podman machine list --format json`确认Running=false，进程检查无测试、求解器、Vite或FastAPI残留任务。子代理改动均经父代理集成回归，所有开发任务已停止。

## 2026-10-19：P1.2 材料、制造快照与BOM

### 材料来源与字段边界

- `backend/app/material_catalog.json` 现包含计划中的18种工艺/材料组合，ID唯一：注塑6、CNC 5、钣金4、FDM 3。所有18条来源 SHA256 均与 `.artifacts/material-sources/` 内对应的本地来源文件匹配。
- 新补齐的条目和物性边界：

| 条目 | 固定数据 | 来源与限制 |
|---|---|---|
| 注塑 ABS / Terluran GP-35 | ρ=1.04 g/cm³，E=2300 MPa | [INEOS Styrolution 产品资料](https://eshop.ineos-styrolution.com/Product/Terluran_Terluran-GP-35_SKU300600120829.html)；典型值，不是设计允许值 |
| 注塑 PP / HG385MO | ρ=0.905 g/cm³，E=1750 MPa | [Borealis Ed.11 数据表](https://www.borealisgroup.com/storage/Datasheets/HG385MO-PDS-REG_WORLD-EN-V11-PDS-WORLD-25650-PDS_HG385MO_11_26032025.pdf)；厂家注明不用于规格工作 |
| CNC 45钢 | ρ=7.8 g/cm³，E=206 GPa，ν=0.3 | [Materials 2020 研究论文](https://mdpi-res.com/d_attachment/materials/materials-13-05818/article_deploy/materials-13-05818-v2.pdf?version=1608630913)；这是 GB/T 699-2015 45钢的研究模型输入，交货/热处理状态未指定，不是厂家认证值 |
| 钣金 SGCC | 密度、弹性数据为空 | [JFE 镀锌钢板目录](https://www.jfe-steel.co.jp/en/products/sheets/catalog/b1e-004.pdf)列出 JIS G 3302 SGCC，但本记录未指定基板厚度/镀层重量，不能给单一复合密度 |
| 钣金 5052-H32 | ρ=2.68 g/cm³，E=70.3 GPa，ν=0.33 | [Protolabs 5052-H32 数据表](https://www.protolabs.com/media/iw0mfa0k/datasheet-sm-aluminum5052-h32.pdf)所列 Aluminum Association 典型数据；来源明确标注不可用于设计 |

- 其余13项来源文件 SHA256 也通过同样的本地摘要匹配。没有可用来源的价格、允许应力和其他物性保持 `null`；未把FDM方向性试样值折算成各向同性弹性模量。

### 领域、HTTP、CAD与备份回归

- 材料快照绑定工艺，来源和允许值成对校验；制造零件可以覆盖项目默认材料。旧 v1 适配保留原文 SHA256、原密度并标记 `legacy_snapshot`，不覆盖历史。
- 受会话保护的材料/工艺目录接口通过成功响应和401拒绝回归。工艺目录明确注塑仅有外壳模板支持；CNC、钣金、FDM仍标记未实现。
- 真实 CadQuery STEP 样件包含3个有效实体和两个定义，分别重复2个与1个实例；BOM质量为6.6 g，实例数、CAD体积总和及两个不同币种的材料成本均通过断言。FDM行明确警告按完整CAD体积估算、没有扣除填充率。
- v1真实项目端点按指定历史版本返回 BOM；非默认密度保留、原 JSON 原文哈希不变。v2 两版材料快照备份并恢复后，旧版本 BOM 与新版本 BOM仍分别按各自数据计算。
- native `PartMassProperties` 校验设计版本及 STEP 摘要引用一致。该阶段仍没有 v2 HTTP CAD 写入器；由用户或普通 API 传入体积不能取代受信任 CAD 流程的真实零件测量。

### 本轮最终验证

| 命令 | 实际结果 |
|---|---|
| `make test` → `sh scripts/test-backend.sh -q` | **213 passed，1 warning，31.46s** |
| `make test` → solver baseline tests | **6 tests，0.032s，OK** |
| `make test` → 前端 Vitest | **184 passed / 6 files，389ms** |
| `make build` → TypeScript / Vite | **通过，1.29s**；JS 852.36kB / gzip 228.34kB |

原有 Starlette/httpx 测试客户端弃用提醒及 Vite 主包超过500kB提示保留。应用前端尚无材料选择界面；P1.2完成时的下一项为P1.3，已在下节验收。本轮没有启动Web服务、Podman VM或后台任务，也未修改 `.local-data/`。

## 2026-10-19：P1.3 原子设计变更

### 批量写入与幂等

- 在现有受会话保护的 `POST /api/v1/projects/{id}/tools` 接入 `apply_design_changes`。每批最多50项，只接受规格更新、特征创建/参数更新/删除和显式重算；所有嵌套参数先按原工具契约校验，最后整体验证依赖图，再走一次 CAD、规则检查与 `Store.save` CAS。单项工具调用改为复用相同的变更函数。
- `expected_version` 仍在工具请求顶层。成功历史仅保存 `idempotency_key_sha256`、`request_sha256`、来源版本和变更特征ID，不保存原始 key。相同 project、actor、来源版本、key、请求体重试时返回当前快照及原操作回执，`replayed=true`；同key不同请求返回409 `idempotency_conflict`；不同key过期写入返回409 `version_conflict`。
- 即使两个相同请求同时重算，SQLite版本CAS仍只接受一个版本，失败方读取已提交幂等记录并返回重放结果。这样保证不重复保存；并发重复请求仍可能浪费一次CAD计算，已在代码和契约中标注。
- 失败的批量候选不会覆盖原始Project，计算失败时清理本次临时CAD目录。批量删除继续走既有用户确认校验，AI不能通过新入口绕过。

### 回归证据

- `sh scripts/test-backend.sh -q backend/tests/test_domain_service.py backend/tests/test_api.py` → **36 passed**。覆盖混合规格/特征变更只构建一次、一次版本递增、失败回滚/清理、旧版本冲突、同key相同请求重放、同key不同请求拒绝、并发相同请求单一提交及AI删除边界。
- HTTP集成使用真实 CadQuery worker 批量修改下壳壁厚、PCB位置和允许外尺寸，得到v2；新版本 STEP 回读后实体有效，实体数、体积与响应中的同版CAD协议一致。对同一请求重放后仍只有两个版本。
- OpenAI-compatible agent 工具目录包含批量工具，系统提示让其合并关联修改；本机有限解析器和当前前端参数面板仍使用既有单项接口。
- 最终 `make test` → **217 passed**、solver tests **6 OK**、前端 **184 passed**；`make build` → TypeScript/Vite通过（1.27s）。保留 Starlette/httpx 弃用提醒及主包 852.36kB 提示。

### 范围

本任务修改现有 v1 写入工具；v2 仍无 HTTP 写入，前端也没有批量编辑控件。批量原子性、版本CAS和幂等重试已通过回归，P1.4 将继续处理服务端参数锁与人工接管。

## 2026-10-19：单一开发版本决策与 P1.4 参数锁/人工接管

- 用户明确当前项目只需要一个持续演进的开发版本，不需要旧 API 或设计 JSON 的向后兼容。开发计划、架构、契约和 README 已更新；`current_version` 仍表示设计修订号。源码里既有双路由和旧快照适配仍被如实记录为历史实现，不再扩展为兼容功能。
- `Project` 新增 `locked_parameters` 与 `ai_paused`。用户可通过 `set_parameter_locks` 锁定/解锁一个特征下指定的参数。模型校验确保锁路径唯一且引用现有参数；删特征清除关联锁。AI 对被锁参数的修改返回 `parameter_locked`。
- 用户参数编辑、锁调整、批量修改和恢复会暂停 AI。暂停时新 Agent 请求返回 `ai_paused`。带 `resume: true` 的用户请求先写入恢复状态的新项目修订，再在该修订上执行。参数锁和恢复只更新几何/检查的版本绑定并复用已验证 CAD 文件；实际参数修改仍执行 CAD 与规则重算。
- UI 在特征参数面板提供锁/解锁控制，并在助手面板标明人工接管状态。发送新指令或显式点“从当前版本继续”都会带恢复标记。
- 并发接管验收模拟模型请求期间发生人工修改，断言陈旧模型响应不会返回或覆盖新项目。P1.4 代码不取消已发出的模型网络请求；持久取消及任务恢复留到 P1.6。
- 定向检查：`sh scripts/test-backend.sh -q backend/tests/test_domain_service.py backend/tests/test_api.py` → **40 passed，1 warning**；`cd frontend && npm test` → **185 passed / 6 files**。
- 完整检查：`make test` → **221 backend passed，1 warning，33.49s；6 solver tests OK，0.032s；185 frontend passed / 6 files，407ms**。最终 `make build` → TypeScript/Vite 通过，2.44s，JS 853.41kB / gzip 228.76kB；构建保留 500kB 主包提醒。
- 未启动 Web 服务、Podman VM 或后台任务；未修改 `.local-data/`。

## 2026-10-19：P1.5 账号与项目权限

- 首次设置创建唯一管理员；管理员创建普通账户。密码以 scrypt 摘要保存，会话 token 只保存 SHA-256 摘要，12小时过期且可主动注销。测试覆盖首位管理员只初始化一次、大小写不敏感登录、密码错误、session 到期清理和注销。
- 新项目保存时同步建立 owner 关系；首位管理员初始化时接管迁移前已有项目。owner 可管理 editor/viewer，editor 可写、viewer 只读，管理员可以访问全项目。owner 不可通过成员入口降级或移除。
- 越权回归覆盖项目列表、项目数据、历史、操作、任务、导出、BOM、v2文件/原始快照、Agent配置和账户管理。viewer 可读取授权文件但写入被拒；无成员关系的用户列表为空，项目/历史/文件请求返回404。首位管理员可继承既有项目 owner 关系。
- 在远端 Agent 模型等待期间移除 editor 成员，模拟模型返回修改工具调用；服务端提交前重新检查成员角色，返回403 `permission_revoked`，设计版本和参数均未改变。
- 数据库结构升至2，新增 users/sessions/project_members。隔离测试验证结构1和未标记的旧表能够无损增加权限表，原始设计版本、操作、候选记录保持不变。备份工具在迁移前验证并备份结构1数据库，恢复至新目录后再由 Store 迁移到结构2。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_auth.py backend/tests/test_store_migrations.py backend/tests/test_api.py backend/tests/test_api_v2.py backend/tests/test_materials.py backend/tests/test_workflow.py` → **87 passed，1 warning**；迁移前备份回归 `sh scripts/test-backend.sh -q backend/tests/test_backup.py::test_version_one_database_can_be_backed_up_before_account_migration` → **1 passed**。
- 最终验证：`make test` → **229 backend passed，1 warning，31.70s；6 solver tests OK，0.029s；186 frontend passed / 6 files，360ms**。`make build` → TypeScript/Vite 通过，1.34s；JS 862.03kB / gzip 230.81kB，保留 bundle >500kB 提醒。
- 所有数据库回归均通过 `scripts/test-backend.sh` 在隔离目录运行；未迁移 `.local-data/`，未启动服务、Podman VM 或后台任务。

## 2026-10-19：P1.5 账号与项目权限

- 首次设置创建唯一管理员；管理员创建普通账户。密码以 scrypt 摘要保存，会话 token 只保存 SHA-256 摘要，12小时过期且可主动注销。测试覆盖首位管理员只初始化一次、大小写不敏感登录、密码错误、session 到期清理和注销。
- 新项目保存时同步建立 owner 关系；首位管理员初始化时接管迁移前已有项目。owner 可管理 editor/viewer，editor 可写、viewer 只读，管理员可以访问全项目。owner 不可通过成员入口降级或移除。
- 越权回归覆盖项目列表、项目数据、历史、操作、任务、导出、BOM、v2文件/原始快照、Agent配置和账户管理。viewer 可读取授权文件但写入被拒；无成员关系的用户列表为空，项目/历史/文件请求返回404。
- 在远端 Agent 模型等待期间移除 editor 成员，模拟模型返回修改工具调用；服务端提交前重新检查成员角色，返回403 `permission_revoked`，设计版本和参数均未改变。
- 数据库结构升至2，新增 users/sessions/project_members。隔离测试验证结构1和未标记的旧表能够无损增加权限表，原始设计版本、操作、候选记录保持不变。新备份工具在迁移前验证结构1备份，恢复至新目录后再由 Store 迁移到结构2。
- `sh scripts/test-backend.sh -q backend/tests/test_auth.py backend/tests/test_store_migrations.py backend/tests/test_api.py backend/tests/test_api_v2.py backend/tests/test_materials.py backend/tests/test_workflow.py` → **87 passed，1 warning**；`sh scripts/test-backend.sh -q backend/tests/test_backup.py::test_version_one_database_can_be_backed_up_before_account_migration` → **1 passed**。
- 最终验证：`make test` → **229 backend passed，1 warning，31.70s；6 solver tests OK，0.029s；186 frontend passed / 6 files，360ms**。`make build` → TypeScript/Vite 通过，1.34s；JS 862.03kB / gzip 230.81kB，保留 bundle >500kB 提醒。
- 所有数据库测试都通过 `scripts/test-backend.sh` 隔离目录运行；未迁移 `.local-data/`，未启动服务、Podman VM 或后台任务。

## 2026-10-19：P1.6 持久任务与事件

- SQLite 结构3增加持久 Agent task、事件、步骤及每项目一个 queued/running 写任务约束；结构1和2的迁移保留快照/账号原文。备份检查接受已知结构1/2/3。所有迁移与备份回归由 `scripts/test-backend.sh` 放在隔离目录执行，没有打开或修改 `.local-data/`。
- Agent HTTP 提交返回202及 task ID。任务详情、摘要和递增事件都受项目成员授权。worker 启动时恢复队列，30秒写租约每5秒续期；正常退出释放任务，崩溃后可在租约过期后重新领取。任务对话与模型回复/工具调用先写入 SQLite，工具参数和步骤回执与结果一起保存。
- 成功写入的 SQLite 单事务包含项目版本 CAS、版本快照、`operations` 审计、任务步骤完成回执和任务事件。事件插入失败测试使用 SQLite authorizer 拒绝 `task_events` 写入，确认项目版本、审计和步骤状态全回滚。取消请求中途到达保存事务时确认设计版本与审计保持原样；queued/running 写权阻止同项目并发任务或人工提交。
- 恢复测试使用本地模型协议模拟：在工具修改成功、工具回执写回对话之前中断；领取恢复任务后复用已完成步骤和保存的模型工具调用。最终只有一个新版本、一条成功修改审计，且模型没有重新发起修改响应。另有真实 CadQuery workflow 验证 Agent 任务修改 STEP 后实体、体积及版本一致。
- 前端状态轮询任务和事件，展示安全点暂停/取消及从最新版本继续。刷新会重新挂接运行/暂停任务，并读回最近完成任务的对话。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_tasks.py` → **6 passed**。完整回归：`make test` → **237 backend passed / 1 warning / 32.19s；6 solver tests OK / 0.030s；186 frontend passed / 6 files / 354ms**。`make build` → TypeScript/Vite通过，1.21s；JS 868.40kB / gzip 232.30kB。
- 已知范围：暂停/取消需等待当前模型 HTTP 响应或 CAD 计算到安全点；CAD 结果在提交前再次检查任务状态，避免中断后写入，但目前不会强杀 CAD 进程。P8 才验收进程超时终止。没有实际调用外部模型或凭据，没有启动 Web 服务或 Podman VM。

## 2026-10-20：P2.1 草图、基准与约束

- 后端快照保存当前唯一 Project 的草图定义：XY/XZ/YZ 标准基准平面、origin(mm)、线段/圆弧/完整圆、construction 线和约束。约束支持 fixed、fixed point、coincident、angle、length、distance、radius、orientation、arc angle。模型边界检查 ID/引用/参数/平面、同项目草图总量，并拒绝无效线段和三点共线圆弧。
- 新增 CadQuery sketch solver，运行在现有隔离 CAD worker 中。复用 CadQuery 2.8.0/NLopt solver；计算满足度残差及约束 Jacobian 的有限差分秩，从可动坐标中得出剩余自由度；通过 OCCT 生成求解后的实体并合并真实 wire，报告 wire 数与闭合数。无效/矛盾草图阻断该项目提交；欠约束、开放轮廓保留报告且不会冒充封闭轮廓。
- 三类真实 CAD 结构通过：闭合尺寸矩形 0自由度/1封闭 wire、固定圆弧开放 wire、仅给半径的圆剩余2自由度。冲突案例把直线全固定后再强制改长度，返回 contradictory。HTTP 创建草图新版本时，项目/几何版本同为2，STEP 真实导入后实体有效；冲突草图 HTTP 返回422并保留版本2和STEP原始字节。
- 同版 `sketch_reports` 在前端严格契约校验中被测试；草图 CRUD/list 经 `/tools` 及 `expected_version`。没有草图编辑 UI，没有将轮廓用于三维实体构建，留给 P2.2/P2.5。完整圆约束暂不支持点/端点基准，项目限制每草图64实体/128约束及全项目512实体/1024约束以限制数值求解开销。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_sketch.py` → **3 passed**（套件还包括草图总量限制）。前端 schema 回归 `npm test -- --run src/schema.test.ts src/schema_v2.test.ts` → **81 passed**，`npm run build` → TypeScript/Vite通过。
- 最终验证：`make test` → **241 backend passed，1 warning，33.51s；6 solver tests OK，0.029s；187 frontend passed / 6 files，371ms**。`make build` → TypeScript/Vite通过，1.24s；JS 870.92kB / gzip 233.06kB。
- 未启动 Web服务、Podman VM 或后台模型；未修改 `.local-data/`。保留 Starlette/httpx 弃用提醒和 Vite >500kB 主包提示。

## 2026-10-20：P2.2 通用实体特征

- 基于同版 Project sketches 新增 `create_feature`：extrude、revolve、cut、hole、hollow、fillet、chamfer、pattern、mirror、sweep、loft。每类使用严格参数模型/稳定语义 sketch 或 feature ID，不保存 face/edge 序号。变更复用现有项目版本 CAS、单项目持久任务写权及 CAD 隔离 worker；只有几何成功、拓扑合法且 STEP 导出回读通过才提交。
- 真实成功结果：矩形截面拉伸并与下壳融合；XZ截面旋转生成凸台；矩形切除真实减少底板体积；圆形 hole 的体积损失与圆截面积×底板厚度一致；正 Z 拉伸体打开顶面并形成薄壁；壳体全边 fillet/chamfer；复制螺丝柱的线性阵列与镜像；闭合圆截面沿真实3D直线路径 sweep；两个闭合截面 loft。每个结果均通过真实 STEP 导入、实体有效性/数量和体积一致校验。
- 失败/回滚结果：拉伸开放轮廓、切除落在实体外、hole 误用矩形、厚度过大的 hollow、超限 fillet 和 chamfer、镜像不增加材料、阵列后出现分离实体、扫掠开放截面、共面退化 loft 均返回几何错误。HTTP 当前修订号不变，前一有效版本 STEP 原始字节不变。
- 已知特征范围：hollow 仅支持正 Z 拉伸实体且移除顶面；fillet/chamfer 仅支持下壳全部边；阵列/镜像需要显式来源实体且结果要增加材料；sweep 仅接受一个封闭截面和一个路径 wire；loft 有2–8个截面。面/边可选引用、一般特征目标选择和交互编辑留到后续，没有标注为已支持能力。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_sketch_features.py` → **11 passed**；阵列分离失败随后专项重跑 → **1 passed**。完整回归：`make test` → **252 backend passed / 1 warning / 56.76s；6 solver tests OK / 0.029s；187 frontend passed / 6 files / 363ms**；`make build` → TypeScript/Vite通过，1.28s，JS 870.92kB / gzip 233.06kB。
- 未启动 Web 服务、Podman VM 或后台模型任务；未修改 `.local-data/`。保留 Starlette/httpx 测试弃用提醒与 Vite >500kB 主包提示。下一项 P2.3 多零件装配。

## 2026-10-20：P2.3 多零件装配

- 当前可编辑 `Project` 保存 CAD 来源零件定义与重复实例；`list_assembly` 读取装配，创建/位姿修改/删除实例和批量 `apply_design_changes` 均使用同一写入模型、版本 CAS 和真实 CAD 重算。新实例只接受已有参数化 CAD 来源；无来源采购件/导入件等 STEP 导入后再接入。
- 实例位姿是来源几何局部变换：局部原点取当前来源 B-rep 包围盒最小点，identity 保持原 authored position；局部平移限制在 ±1,000,000 mm，四元数必须为单位长度。每个 Project 最多128个实例，以限制精确几何配对成本；显式可命名 datum 原点留待来源建模扩展。
- 每个实例复制独立 B-rep 拓扑，避免 OCCT 在重复的同位制造件中把相同 TShape 去重；每次重算后验证 STEP 回读实体数/体积/包围盒。制造件对通过包围盒粗筛后做精确布尔相交，涉及器件包络的配对报告精确距离和实体相交。几何成功但存在装配干涉时允许保存，`geometry.exact_interference` 会明确失败，不冒充检查通过。
- 前端当前模型契约严格解析 `PartDefinition`、`PartInstance`、`Datum` 和 `Pose`，检查引用、位姿范围、同版 geometry part/instance 对应。视口收到已放置的 world-space mesh；帧渲染不调用 CAD。实例操作 UI 留在 P2.5。
- 实际验收：`sh scripts/test-backend.sh -q backend/tests/test_assembly.py` → **5 passed / 7.75s**。覆盖非重叠复制与精确间距、旋转局部位姿、重叠器件包络和制造盖板的真实相交、STEP 三实体回读、单版本批量创建定位、失败输入/删除唯一壳体、128实例上限。
- 全量验证：`make test` → **257 backend passed / 1 warning / 63.25s；6 solver tests OK / 0.030s；189 frontend passed / 6 files / 376ms**。`make build` → TypeScript/Vite通过，1.35s，JS 873.95kB / gzip 233.97kB。过程中发现旧快速服务测试桩无 geometry parts；使其返回当前实例 ID 的协议占位零件后全量回归通过。保留 Starlette/httpx弃用提醒和主包>500kB提示。
- 未启动 Web 服务、Podman VM 或后台任务；未触碰 `.local-data/`。下一项 P2.4 STEP 装配导入。

## 2026-10-20：P2.4 STEP 装配导入

- 新项目可通过受保护的原始 HTTP 请求体上传 STEP；已有项目可在 `expected_version` 校验后追加 STEP。请求流按块计算大小和 SHA256，文件上限50 MiB、项目总计100 MiB/最多8个文件；原始文件存为安全生成的名称，并随后续每个项目修订复制或硬链接。下载按指定项目修订读取，Project/备份清单均核对原名、单位元数据、大小和摘要。
- CadQuery/OCP 从 STEPCAF 读取装配定义，映射为当前 `PartDefinition`/`PartInstance`。保留装配组、父子引用、零件名和局部变换；ASCII、中文名称真实样件均通过。已声明英寸的单实体 STEP 即使请求假设为英尺，也依声明单位正确转成 mm。声明单位互相冲突或内核不认识时拒绝导入；无单位时保存并使用用户选定的单位假设。
- 有实体的 STEP 节点导为 `purchased` 精确实体，参与当前装配的检查、网格与 STEP/STL 输出。采购件不继承项目默认 ABS 材料；BOM 标为材料未指定。真实切除在目标零件局部坐标中执行，并反映到 CAD 体积与结果特征引用。
- 真实 HTTP/CAD 集成覆盖：中文多层装配及两件实体层级/位姿；原始文件下载字节相等；备份与新目录恢复保留源文件摘要和内容；声明 INCH 单实体转换；对导入实体真实贯穿切除；向已有外壳追加导入文件只提交一个新修订并保留旧版 STEP；损坏文件失败且版本/文件保持；50 MiB请求限制、129节点、超过32层和面数上限拒绝。
- 定向：`sh scripts/test-backend.sh -q backend/tests/test_step_import.py` → **4 passed / 4.33s**；前后端 schema 定向检查 → **85 passed**。
- 全量：`make test` → **261 backend passed / 1 warning / 70.84s；6 solver tests OK / 0.031s；191 frontend passed / 6 files / 370ms**。`make build` → TypeScript/Vite通过，1.28s；JS 877.71kB / gzip 235.11kB。保留 Starlette/httpx 弃用提醒和主包大于500kB提示。
- 范围：API 和当前 Project 契约已接通，未添加 STEP 上传/零件选择 UI；P2.5 继续完成模型树、实例编辑和视口拖动预览。不解析 STEP 内部的源软件参数化特征历史；混合单位文件当前拒绝，不猜测各组件尺度。未启动 Web 服务、Podman VM 或后台代理；未修改 `.local-data/`。

## 2026-10-20：P2.5 通用装配编辑器

- 左侧项目树按 `parent_instance_id` 展示装配组/零件实例，并保留参数化特征列表。树和视口选择使用同一实例标识；选中实体会高亮，装配节点可见但不伪造实体。实例隐藏状态由零件 mesh 的 instance ID 驱动。
- STEP 上传界面支持新建导入项目或将文件追加至当前项目，长度单位选择只作为未声明单位的假设；请求通过受保护原始请求体上传并由当前 Project schema 校验返回值。API 客户端测试断言文件 body 未被 JSON 编码、`application/step`、会话头、文件名 URL 编码和 `expected_version`。
- 实例检查器提供局部 XYZ 平移、XYZ 欧拉角（提交时转换为单位四元数），并显示父级与原 STEP 来源。视口开启“拖动定位”后，选中实体先在本地预览平移；释放时相对父节点旋转换算为局部平移，并经 `update_part_instance_pose` 执行当前修订 CAS 和真实 CAD 重建。后端失败会恢复本地预览；pointer cancel 也会复位。
- 特征检查器已补齐当前所有已支持特征参数，包括动态特征/草图引用、布尔选项和放样截面 ID 列表；前端严格 Project 契约可解析数组型特征参数。
- “添加特征”支持选择有实体 STEP 零件并绘制一个局部 XY 矩形或圆截面，创建拉伸/切除/圆孔。新建草图与目标特征经一个 `apply_design_changes` 批次单次 CAD 重算/规则检查/CAS；实体特征参数可在检查器中继续编辑。定向 HTTP/CAD 回归证明此前 STEP 局部切除仍为真实 OCCT 几何并只提交一个版本。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_step_import.py backend/tests/test_domain_service.py` → **38 passed / 4.53s**。`cd frontend && npm test -- --run src/api.test.ts src/schema.test.ts src/store.test.ts` → **48 passed / 3 files / 340ms**。
- 全量验证：`make test` → **261 backend passed / 1 warning / 70.59s；6 solver tests OK / 0.030s；193 frontend passed / 6 files / 375ms**。随后加入隐藏父装配节点时隐藏全部后代；最新 `cd frontend && npm test` → **193 passed / 6 files / 471ms**，最新 `make build` → TypeScript/Vite 通过，1.15s；JS 894.50kB / gzip 240.04kB。保留 Starlette/httpx 弃用提醒与 Vite 主包超过500kB 提示。
- 边界：视口拖动用于平移，旋转通过属性面板输入；不含任意面/边选取、一般多实体草图/约束编辑、通用运动机构交互。没有使用真实 `.local-data/`、启动常驻 Web 服务或 Podman VM。

## 2026-10-20：P3.1 需求创建与持久对话

- 新建项目支持空白机械项目与电子外壳模板，并将最长12,000字符的原始需求保存到当前 `Project.design_brief`。确定性解析只抽取明确尺寸/单位、已识别工艺/材料词和明确用途提示；未匹配的条件不推断，缺失维度显示为澄清问题。外壳模板的 ABS/尺寸/注塑只作未确认假设。
- 需求面板展示提取条件、未解决问题和模板假设。用户填写回答或显式勾选确认后，`update_design_brief` 创建新修订且不重算 CAD；假设确认由后端限制为用户操作。答复累积保留，已回答问题不再出现。密度/单价可为空，缺少物性不计算质量/成本，优化器会拒绝缺失质量/价格数据的请求。
- 空白 Project 的 geometry 为 null、checks 为空；存储与备份不要求空白版本生成 STEP/STL。前端“添加特征”可建立首个 shell，真实 CadQuery/OCCT 生成实体后再导出。真实 STEP 回读实体有效，实体数与版本体积相符。
- Agent 对话按项目及发起用户续接，任务以最近一次终态对话的最多32条 user/assistant 消息为上下文；前端刷新时过滤 system/tool JSON，并恢复自然语言对话。失败/取消的历史对话也可继续。没有调用外部模型；P3.4 再验收真实模型的端到端需求到 CAD 流程。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_requirements.py` → **6 passed / 2.26s**；其中真实 CadQuery/OCCT 首个壳体与 STEP 回读通过。发现存储迁移测试保存无几何项目时目标空目录尚不存在；Store 仅在项目路径位于 artifacts 下且没有几何/STEP 源时创建空目录。对应原失败的3项测试重跑 → **3 passed**。
- 全量回归：`make test` → **266 backend passed / 1 warning / 70.27s；6 solver tests OK / 0.031s；196 frontend passed / 6 files / 376ms**。最新 `make build` → TypeScript/Vite通过，1.16s；JS 899.92kB / gzip 241.58kB。保留 Starlette/httpx 弃用提醒和 Vite 主包大于500kB 提示。
- 未人工打开浏览器做视觉验收，未调用外部模型或真实凭据，未启动常驻 Web 服务/Podman，也未读取或修改 `.local-data/`。P3.1 的模型理解目前限于明确词条；复杂需求解析与真实模型闭环仍未验收。

## 2026-10-20：P3.2 工具编排与自动修复

- 新增 `get_capabilities`，从当前参数模型和工具目录返回可用特征参数 schema 与 Agent 工具；能力描述随当前唯一实现生成，不保留第二套契约。每个远程模型任务写入前必须先读能力、需求、规格、特征、几何和检查；实例/草图写入分别要求 `list_assembly`/`list_sketches`。未完成读取时服务端拒绝调用写服务并记录 `planning_required`。
- 同组 CAD 修改继续通过 `apply_design_changes` 原子验证/提交。写入结果带新修订的规则检查项，Agent 需要检查并修复失败；连续未解决问题最多修复3次。修复状态和读取状态随持久任务检查点保存，超过上限后清空剩余写调用、保留当前有效 Project/诊断并停止。任务界面只呈现自然语言，不展示工具原始 JSON。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_api.py::test_agent_blocks_writes_until_it_reads_the_current_design backend/tests/test_api.py::test_agent_reads_the_relevant_structure_before_sketch_or_assembly_writes backend/tests/test_api.py::test_agent_stops_after_three_failed_repair_attempts backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service` → **7 passed / 2.13s**。验证包含直接/批量草图和装配写入门禁、有效版本读回、同版规则结果、真实模拟 CAD 几何失败、三次修复上限与任务恢复状态持久化。
- 首轮全量测试发现持久任务的旧模拟模型仍直接发起写入。将该模拟器改为先读当前设计，并使模拟崩溃准确发生在写任务步提交后；权限撤销模拟也改为在读取结束、写入前撤权。针对任务恢复与权限撤销的定向回归通过后重跑全量。
- 全量验证：`make test` → **274 backend passed / 1 warning / 70.80s；6 solver tests OK / 0.030s；196 frontend passed / 6 files / 370ms**。`make build` → TypeScript/Vite通过，1.30s；JS 899.92kB / gzip 241.58kB。保留 Starlette/httpx 测试弃用提醒与 Vite 主包超过500kB 提醒。
- 未调用外部模型或真实凭据；真实模型端到端 CAD 流程仍留在 P3.4。未启动常驻 Web 服务/Podman，未读取或修改 `.local-data/`。

## 2026-10-20：P3.3 人工辅助交互

- 工作台对持久任务显示 queued/running/paused 状态及当前阶段，提供安全点暂停、取消和从当前修订继续；人工编辑/参数锁仍由 P1.4 服务端状态控制。任务完成后显示 Agent 的自然语言变更/检查说明；项目操作日志单独提供审计记录。
- 刷新任务和恢复对话只读取 user/assistant 文本，system prompt 和工具参数 JSON 不渲染到聊天窗口。取消时明确说明已提交步骤仍保留在版本历史。
- 前端定向与全量回归：`cd frontend && npm test` → **198 passed / 6 files / 404ms**；覆盖当前阶段暂停/取消、恢复后的说明呈现和不显示工具 JSON。`make build` → TypeScript/Vite通过，1.19s，JS 899.92kB / gzip 241.58kB。
- 后端锁定/暂停/恢复及任务安全点、持久对话回归已包含在 P3.2 全量结果：`make test` → **274 backend passed / 1 warning / 70.80s；6 solver tests OK / 0.030s**。保留 Starlette/httpx 弃用提醒与 Vite 主包体积提示。
- 未人工打开浏览器做视觉验收；P3.4 的真实模型需求到 CAD 闭环未验收，当前 Agent 配置没有模型端点/模型名/API key。

## 2026-10-20：单一开发模型文档收敛与 P4.1 注塑基本结构

- README、架构、契约和开发计划统一说明：当前只维护一套 Project/API 模型并直接演进；不做旧 API/设计 JSON 读取转换、双写或兼容验收。`current_version` 是项目设计修订。过去的 v1/v2 测试与真实数据结果留在本文件作为历史证据，不再视作后续产品需求。
- Shell 增加 0–10° 正 Z 拔模参数；CadQuery/OCCT 通过下壳外/内轮廓、柱外壁/盲孔、筋和盖板侧壁放样生成真实拔模实体。内腔起始轮廓补偿底板高度上的斜率偏移，保持两侧几何对称。盖板底轮廓匹配下壳顶部并对齐底板螺柱，在项目参数提供螺钉杆径和盖孔间隙后自动开锥形通孔；越界、孔重叠和拔模后截面坍缩会拒绝 CAD 版本。
- 工艺/装配规则检查正 Z 直抽适用范围、侧壁开孔的侧抽需求、盖孔边界与孔间距、螺钉头覆盖、杆径/盲孔关系及由螺钉长度计算的啮合区间。螺钉与角度示例值可由用户编辑但没有映射具体标准/供应商；没有计算螺纹强度、夹紧力、防松或材料/纹理所需拔模角。规则和 CAD 诊断明确保留这些未检查项。
- 新增真实 CAD 回归：壳体、盖板配孔/柱孔和筋拔模后 STEP 重导入，几何有效且实体数/体积一致；对真实截面进行体积采样确认壳体、螺柱和筋沿拔模方向收窄；在盖板孔中放置同轴检验柱确认不干涉。非法参数/布尔和历史 STEP 保持测试继续通过。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_cad.py backend/tests/test_domain_service.py backend/tests/test_requirements.py backend/tests/test_sketch.py` → **66 passed / 1 warning / 12.79s**；修正 CAD 主体对称与测试预期后，新增/关联真实 STEP 定向验证 **23 passed / 1 warning / 19.58s**。
- 全量验证：`make test` → **276 backend passed / 1 warning / 85.16s；6 solver tests OK / 0.030s；198 frontend passed / 6 files / 379ms**。`make build` → TypeScript/Vite 通过，1.25s，JS 900.29kB / gzip 241.73kB。保留 Starlette/httpx 弃用提醒与主包超过500kB提示。
- 未启动服务、Podman VM 或后台模型任务；没有修改 `.local-data/` 或调用外部模型。未进行浏览器视觉验收。P3.4 仍需管理员配置真实模型端点；下一项 P4.2 从定位/简单卡扣与直抽冲突检查继续。

## 2026-10-20：P4.2 注塑补全与 DFM

- 下壳增加前/后定位孔，盖板生成配合销；定位孔受直壁边界、残余壁厚、柱/筋干涉和相互间距约束。盖板密封槽可关闭或以宽/深成对启用；CAD 检查闭合轮廓、不穿透和与螺孔/定位销冲突。
- `snap_fit` 在前/后直壁生成真实悬臂梁、横向挂钩和壳壁配合窗口；窗口需切除受支持壁段，不能与其他连接切口、侧壁开孔、柱/筋冲突。壳体/盖板 STEP 重读后均为有效实体，装配几何干涉为空。
- DFM 检查对侧壁开孔及卡扣横向挂钩报告正Z直抽冲突/侧向机构需求；筋厚与壳壁厚只做几何关系比较。连接规则检查定位销插入/间隙及卡扣几何干涉。梁挠度、装配力、疲劳、保持力、垫圈压缩/密封，以及缩水/翘曲和强度明确保持未检查。
- 定向真实 CAD 与服务回归覆盖：密封槽启用/关闭的体积差、前后定位销和配合孔实体、前后卡扣窗口/挂钩、无效卡扣失败不导出、STEP 重读，以及同版本规则/项目提交。旧只读原型测试使用 P4.2 前的历史模板快照；没有修改或扩展原型转换器。
- 全量验证：`make test` → **282 backend passed / 1 warning / 100.93s；6 solver tests / 0.030s；198 frontend passed / 6 files / 375ms**。`make build` → TypeScript/Vite 通过，1.33s，JS 901.48kB / gzip 242.11kB。保留 Starlette/httpx 弃用提醒和 Vite 主包超过 500kB 提示。
- 未启动常驻服务、Podman VM 或后台模型；未修改 `.local-data/`，未调用外部模型，也未进行浏览器视觉验收。P3.4 仍等待管理员配置真实模型端点；下一项 P4.3 CNC 三轴铣钻。

## 2026-10-20：P4.3 CNC 三轴铣钻（当前首批范围）

- 当前 Project 可将空白项目工艺设为 `cnc`，创建一个矩形 `stock` 根特征，再增加圆角 `pocket` 及 `counterbore` 特征。多个不同深度的圆角腔槽可形成真实台阶；沉孔直径/深度同时为0时是普通钻孔，孔深等于毛坯高时为通孔，小于毛坯高时为盲孔。
- OCCT 对毛坯、多个腔槽/台阶、通孔/沉孔和盲孔构建单一有效实体，导出 STEP 后回读并核对体积。项目层、CAD worker 与界面只接受 CNC 毛坯根特征和依赖毛坯的加工特征；加工方向固定从 +Z 顶面进入。
- 同版规则检查腔槽深度与周边保留材料、刀具刃长、刀径对内角/平面尺寸的限制，以及孔/沉孔的刃长和毛坯边距。回归也将刀径调大、刀刃缩短、最小壁厚/孔边距设为不满足，确认检查失败而真实 CAD 几何结果没有被伪装为强度或可生产通过。
- 定向真实 CAD/服务回归：`sh scripts/test-backend.sh -q backend/tests/test_requirements.py::test_blank_cnc_stock_pocket_and_counterbore_produce_real_step` → **1 passed / 3.57s**。全量验证：`make test` → **283 backend passed / 1 warning / 102.44s；6 solver tests / 0.031s；199 frontend passed / 6 files / 380ms**。`make build` → TypeScript/Vite 通过，1.24s，JS 903.18kB / gzip 242.60kB。
- 未验证刀路碰撞、装夹、进给/转速、材料切削数据、表面粗糙度、毛刺与尺寸公差；目前仅为顶面 +Z 的矩形毛坯工作流。未启动常驻服务、Podman VM 或外部模型，未修改 `.local-data/`，未做浏览器视觉验收。P3.4 仍等待管理员配置真实模型端点；下一项 P4.4 钣金折弯实体。

## 2026-10-20：P4.4 钣金折弯实体

- 空白 `sheet_metal` Project 以恒厚矩形平板作为根实体；四条边均可放置 90°法兰。OCCT 使用内外半径相差板厚的圆弧截面并沿边拉伸，方向支持向上/向下，可组合 L、U、Z 和四边托盘。
- 折弯端部按外弯曲半径检查角部避让。平板支持贯穿圆孔与圆角槽；孔/槽按真实 cutter 切除并重新融合/验证。DFM 与版本绑定检查板边距、折弯端避让和同版实体；K 因子、展开长度、回弹、裂纹、最小成形半径与模具/材料成形能力明确未检查。
- 真实服务/CAD 集成回归覆盖：L → U → Z → 带角部避让托盘的变更序列；单弯新增体积与 `长度 × (板厚 × 法兰高 + π/4 × (外半径² - 内半径²))` 一致；真实圆孔/圆角槽和 STEP 重读为单一有效实体。孔边距不足会返回失败规则；角部避让小于弯曲外半径时 CAD 失败且不提交新版本。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_requirements.py::test_blank_sheet_metal_l_u_z_tray_and_cutouts_produce_real_step` → **1 passed / 4.23s**。全量验证：`make test` → **284 backend passed / 1 warning / 106.06s；6 solver tests / 0.031s；200 frontend passed / 6 files / 383ms**。`make build` → TypeScript/Vite 通过，1.33s，JS 904.57kB / gzip 243.01kB。
- 未验证材料回弹、成形极限、裂纹、折弯表、展开DXF或设备/模具能力；未启动常驻服务、Podman VM 或外部模型，未修改 `.local-data/`，未做浏览器视觉验收。P3.4 仍等待管理员配置真实模型端点；下一项 P4.5 钣金展开。

## 2026-10-20：P4.5 钣金展开与版本绑定 DXF

- 当前 `Specification` 可保存折弯来源牌号、板厚、内弯半径、K 因子、资料名称/版本/URL 和获取日期。URL 必须是无凭据 HTTP(S)，日期必须真实；CAD 只在来源牌号、板厚和内弯半径与当前模型精确匹配时展开。系统不自动填 K，不访问或认证资料 URL。
- 90°圆柱弯的 BA 按 `π/2 × (Ri + K × t)` 计算，直边展开长度为法兰直段高度加 BA。`model.dxf` 使用 `$INSUNITS=4`（毫米），包含 CUT、BEND_UP、BEND_DOWN 图层；CUT 包括外边界、圆孔和圆角槽。DXF 大小/SHA-256 随几何写入同一设计修订，备份索引也记录摘要。
- 真实 OCCT 项目验收覆盖来源缺失时 `sheet.flat_pattern=not_checked`、不创建 DXF、下载返回409；匹配来源时验证公式、闭合轮廓、圆孔/圆角槽、图层、单位和文件摘要；牌号去首尾空格并忽略大小写，板厚/半径容差为 1e-7 mm；来源半径不匹配时检查为 fail 且不导出。旧修订仍可读取它自己的已验证 DXF，当前无效修订不能借用旧文件。
- 测试数据使用清楚标记的合成来源记录与 `.invalid` 示例 URL，不代表供应商折弯表。来源真实性、K 因子试验标定、孔槽与折弯区相交/距离、回弹、裂纹、最小成形半径和设备/模具能力未验证；同板边法兰展开区间重叠已验收为失败且不导出。DXF 不是生产批准。
- 定向验收：`sh scripts/test-backend.sh -q backend/tests/test_requirements.py::test_sheet_metal_dxf_requires_matching_bend_source_and_binds_file_to_version` → **1 passed / 5.35s**；`cd frontend && npm test -- --run src/schema.test.ts` → **21 passed**。
- 全量验证：`make test` → **285 backend passed / 1 warning / 108.10s；6 solver tests OK / 0.031s；201 frontend passed / 6 files / 420ms**。`make build` → TypeScript/Vite通过，1.25s，JS 908.34kB / gzip 244.27kB；保留 Starlette/httpx 弃用提醒与 >500kB 构建提示。
- 测试通过隔离 Store 运行；未启动常驻服务、Podman VM 或后台模型，未修改 `.local-data/`，未访问外网资料或真实模型，也未做浏览器视觉验收。P3.4 继续等待管理员配置真实模型端点；下一项 P4.6 FDM 工艺。

## 2026-10-20：P4.6 FDM 姿态与基础制造检查

- 当前规格保存打印轴向 `z_up/x_up/y_up`、可选设备构建体积、最小参数化壁厚/细节和最大悬垂角。未填的阈值保持 `not_checked`；不会从材料名称推导打印极限。
- CAD 将真实物理实体旋转到所选打印轴向、平移至 Z=0，并仅用该姿态导出 STL；STEP 与项目参数保留设计坐标。几何结果 `fdm_print` 绑定同版打印包围盒和超过阈值的向下三角面计数。完整闭合 STL 由代表样件逐边检查，每条无向网格边必须被两个三角面共享。
- 当前 wall/detail 检查只读取已有参数化特征中的壳壁/底厚、筋、柱和开孔尺寸，不扫描任意 B-rep。悬垂检查按网格三角面法线相对竖直角度估算，超过用户阈值时规则失败并提示外部添加支撑；系统不生成支撑或 G-code。它不替代切片器，也未验证层高、喷嘴、材料方向性、收缩、翘曲或打印质量。
- 真实服务/CAD 样件验证 X 轴朝上后打印包围盒为 15×20×30 mm，而 STEP 几何仍为 30×20×15 mm；实测二进制 STL 三角网格闭合。用户设备包络通过/失败、参数壁厚通过、薄筋高于细节阈值失败/调整阈值后通过、缺陷项 `not_checked` 均有回归。独立悬空桥接 B-rep 的网格悬垂启发式在 45°阈值下检测到需支撑面。
- 定向验收：`sh scripts/test-backend.sh -q backend/tests/test_requirements.py::test_fdm_print_orientation_closed_stl_and_user_threshold_checks backend/tests/test_requirements.py::test_fdm_overhang_triangle_heuristic_detects_bridge_that_needs_support` → **2 passed / 3.28s**；`cd frontend && npm test -- --run src/schema.test.ts` → **22 passed**。
- 全量验证：`make test` → **287 backend passed / 1 warning / 110.38s；6 solver tests OK / 0.031s；202 frontend passed / 6 files / 382ms**。`make build` → TypeScript/Vite通过，1.26s，JS 912.70kB / gzip 245.47kB；保留 Starlette/httpx 弃用提醒与 >500kB 构建提示。
- 测试通过隔离 Store 运行；未启动常驻服务、Podman VM 或后台模型，未修改 `.local-data/`，未调用外部模型，也未做浏览器视觉验收。P3.4 继续等待管理员配置真实模型端点；下一项 P4.7 四工艺集成验收。

## 2026-10-20：单一产品契约收敛与 P4.7 进行中

- 删除 `/api/v2` 只读路由、`ProjectV2` 适配器及其专属测试；当前读写、材料目录和 BOM 只走 `/api/v1` 与唯一 Project。SQLite 自身结构迁移保留，它不构成产品 API 或设计 JSON 版本。
- `PartDefinition.manufacturing` 保存工艺和冻结的材料目录快照。参数化新件仅在项目默认材料能匹配目录时获取快照；用户可在装配零件属性中选择目录材料，工艺由所选材料记录确定。对有 STEP 几何的导入件赋值会转成制造件；清除设置会还原为采购件。元数据改动沿 expected_version 保存并刷新同版检查，不重建实体。
- `/api/v1/catalog/materials`、`/api/v1/catalog/processes`、`/api/v1/projects/{id}/bom?version=N` 已接通；CSV BOM 按每个定义的工艺与材料生成。结构化 BOM 使用当前 `schema_version: "1.0"`。
- 真实 STEP 混合装配回归包含两个独立实体：分别指定 CNC 和 FDM 材料，检查两份快照、BOM、`not_checked` 工艺范围结果，并将提交后的 STEP 重新导入确认仍为两个有效实体。该装配没有 CNC/FDM 原生参数特征，所以不伪称通过对应工艺检查，且不会生成 FDM 定向结果。
- 定向：`sh scripts/test-backend.sh -q backend/tests/test_materials.py backend/tests/test_step_import.py` → **33 passed / 5.54s**；权限、数据库结构、备份/恢复 → **73 passed / 8.28s**。
- 全量：`make test` → **219 backend passed / 1 warning / 101.92s；6 solver tests OK / 0.031s；125 frontend passed / 5 files / 309ms**。`make build` → TypeScript/Vite通过，1.27s；JS 917.64kB / gzip 247.05kB。保留 Starlette/httpx 弃用提醒与主包大于500kB提示。第二套只读原型专属的68项测试随该原型移除；当前数据库迁移、权限、备份、真实 CAD 和单一契约仍由回归覆盖。
- 未修改 `.local-data/`，测试仅用隔离目录；未启动常驻 Web 服务、Podman VM 或后台代理，未调用真实模型，也未做浏览器视觉验收。
- P4.7 尚未完成：项目级 `spec.process` 仍驱动参数化 CAD 主路径；混装 STEP 中指定了不同工艺但没有对应原生特征的零件不能单独得到 CNC 检查、钣金 DXF 或定向 STL。后续需完成零件级特征/输出绑定和四工艺成功/失败样件集成，再勾选 P4.7。

## 2026-10-20：单一产品契约与 P4.7 STEP 混装 CNC 特征

- 产品开发只维护一套 Project/API/设计 JSON 结构，当前唯一产品契约为 `schema_version: "1.0"` 和 `/api/v1`。早期第二套只读原型已删除；本轮未增加旧格式适配或兼容路径。`current_version` 仍表示项目设计修订号，SQLite 结构迁移只服务于本机数据安全。
- 对具有真实 STEP 实体且已指定 CNC 材料快照的 `PartDefinition`，现可添加 `pocket` 与 `counterbore`。腔槽/孔以源实体局部包围盒的最小 X/Y 和最高 Z 定位，从 +Z 面执行 OCCT 实际切除，结果随当前混合装配 STEP 修订导出；修改会经过原子版本提交和重算。前端特征表单与 schema 同步支持该目标约束。
- CNC 零件规则覆盖腔深与刀具刃长、腔内角与刀径、刀径与槽尺寸、沉孔深度关系。导入件源边余量、孔边距、装夹、刀路碰撞、进给/转速、粗糙度和材料切削数据仍为 `not_checked` 或未实现；系统不会把 B-rep 相交成功当成加工可行。
- 真实 STEP CNC/FDM 混装集成覆盖：材料快照、CNC 腔槽切削后零件体积下降、刀具参数通过/失败、不可核查项 `not_checked`、FDM 同版定向 STL、JSON BOM、整装 STEP 回读两个有效实体，以及 FDM 文件备份/恢复摘要。当前不生成单件 CNC STEP；STEP 导入钣金实体仍没有原生平板/折弯特征和零件 DXF，因此 P4.7 继续未验收。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_step_import.py backend/tests/test_requirements.py::test_blank_cnc_stock_pocket_and_counterbore_produce_real_step` → **6 passed / 9.43s** (最终通用 STEP 检查保留回归)；`cd frontend && npm test -- --run src/schema.test.ts` → **22 passed**。
- 全量：`make test` → **219 backend passed / 1 warning / 104.97s；6 solver tests OK / 0.032s；127 frontend passed / 5 files / 353ms**。随后移除混装 STEP 检查的多余早退分支并补跑影响范围定向测试，确保通用几何/材料检查仍在：**6 passed / 9.43s**。`make build` → TypeScript/Vite 通过，1.43s，JS 921.25kB / gzip 247.87kB。
- 保留现有 Starlette/httpx 弃用提醒和主 JS 包超过 500kB 提示。测试使用隔离项目库；未修改 `.local-data/`，未启动常驻服务/Podman/外部模型，未做浏览器视觉验收。下一条直接动作：继续 P4.7，为有已确认板厚/折弯来源的 STEP 零件建立参数化钣金特征和同版 DXF；不得从任意 B-rep 猜测折弯数据。

## 2026-10-20：P4.7 零件级 CNC STEP 输出

- 每个具有真实实体并指定 CNC 材料快照的制造实例，在当前重算目录生成唯一 `part-cnc-{instance_id}.step`。导出时将该 STEP 重新导入，验证有效实体数、体积与包围盒；版本结果记录定义、实例、大小和 SHA-256。顶面腔槽/沉孔切除后的实体同步进入装配 STEP 与零件 STEP；不重算几何的项目修订会同步重绑文件修订号，原始字节由共享版本文件继续校验。
- 新增受保护下载路由 `GET /api/v1/projects/{project_id}/parts/{instance_id}/export/cnc-step?version=N`，逐次核对文件类型、大小与 SHA-256。前端零件属性面板按当前制造快照显示下载入口。项目归档索引/读取也验证 CNC STEP 清单；备份恢复不覆盖现有数据目录。
- 真实 STEP CNC/FDM 混装回归验证：CNC 切除后单件 STEP 重读为有效实体且体积等于同版 CAD 零件体积；未产生 CNC 工艺快照的旧修订下载返回 409；当前 CNC STEP 与 FDM STL 都可下载，混合 BOM、装配 STEP 的两个实体回读及项目备份/恢复后的两种零件文件摘要一致。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_step_import.py::test_real_mixed_process_step_assembly_keeps_per_part_snapshots_and_unchecked_rules` → **1 passed / 4.68s**；`cd frontend && npm test -- --run src/api.test.ts src/schema.test.ts` → **44 passed**。
- 全量：`make test` → **219 backend passed / 1 warning / 104.24s；6 solver tests OK / 0.032s；128 frontend passed / 5 files / 331ms**。`make build` → TypeScript/Vite 通过，1.31s，JS 923.25kB / gzip 248.08kB。
- 保留 Starlette/httpx 弃用提醒和主 JS 包超过 500kB 的 Vite 提示。测试使用隔离项目库；未修改 `.local-data/`，未启动常驻服务、Podman 或外部模型，未做浏览器视觉验收。下一步：仅用用户明确给定的板厚、内半径、K 因子来源，为 STEP 导入钣金件增加零件级原生折弯/展开 DXF，禁止猜测参数。

## 2026-10-20：P4.7 四工艺混装验收

- STEP 钣金制造快照增加 `sheet_metal_bend_data`，冻结用户提供的牌号、板厚、内弯半径、K 因子及来源标题/修订/URL/获取日期，并校验与所选材料一致。STEP 钣金件必须显式添加 `sheet_blank`；该参数化矩形平板在生成装配实体时替换对应来源 B-rep。原始 STEP 文件和层级仍按修订保存，不从导入几何推测板厚或折弯参数。
- 目标零件支持参数化 90°法兰、切孔/槽；有匹配来源和几何参数时，按 BA=π/2×(Ri+K×t) 生成毫米 DXF。`part_sheet_exports` 记录定义、实例、修订和展开文件摘要；受保护下载接口逐次校验文件大小与 SHA-256。元数据-only 修订会重绑记录和嵌套 `flat_pattern` 修订号，文件原始字节保持不变。
- STEP 钣金真实 CAD/API 回归先在缺少来源时确认规则 `not_checked` 且下载返回409，再补上匹配来源，确认法兰实体、BA、DXF 毫米单位、CUT/BEND 图层、同版下载与备份恢复；修改内弯半径造成参数不匹配时输出 `invalid_data` 且拒绝下载。CNC 来源刀具不适配的 `fail` 边界由现有混装测试覆盖。
- 四工艺同一装配回归以注塑外壳为根模型，追加 CNC/FDM/钣金 STEP 实例；经各零件材料快照、CNC 腔槽、钣金平板/法兰与折弯来源更新后，BOM 包含注塑、CNC、FDM、钣金四种工艺。CNC STEP、FDM STL、钣金 DXF 可按最终同一版本下载；总装 STEP 重导入为 5 个有效实体。缺少某工艺原生特征时规则仍为 `not_checked`。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_materials.py backend/tests/test_step_import.py::test_step_sheet_part_uses_explicit_blank_bend_source_and_versioned_dxf backend/tests/test_requirements.py::test_sheet_metal_dxf_requires_matching_bend_source_and_binds_file_to_version` → **31 passed / 7.58s**；`sh scripts/test-backend.sh -q backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 12.52s**；`cd frontend && npm test -- --run src/materials.test.ts src/schema.test.ts src/api.test.ts` → **96 passed / 3 files / 321ms**。
- 最终完整验证：`make test` → **222 backend passed / 1 warning / 115.92s；6 solver tests OK / 0.032s；130 frontend passed / 5 files / 379ms**。`make build` → TypeScript/Vite 通过，1.42s，JS 931.80kB / gzip 249.85kB。保留 Starlette/httpx 弃用提醒与 >500kB bundle 提示。
- 测试经 `scripts/test-backend.sh` 使用隔离项目库；未修改 `.local-data/`，未启动常驻服务、Podman 或外部模型，未做浏览器视觉验收。未验证折弯来源真实性、材料回弹/成形极限、CNC 装夹/刀路或 FDM 切片器行为。下一项 P5.1；P3.4 继续等待管理员配置真实模型端点。

## 2026-10-20：P5.1 命名基准与关节定义

- 当前 Project 增加严格 `Joint` 与 `JointLimits`/`JointDrive`：固定、转动、移动关节通过父/子 `PartInstance` 和所属 `PartDefinition` 的命名 datum ID 锚定。固定关节要求两端 frame；转动/移动使用 axis 或 frame。无效的实体/基准引用、同实例自连接、reference 包络、重复关节 ID、固定关节驱动、与运动类型不符的驱动，以及越界位置设定会被拒绝。
- 转动限位以度表示，移动限位以毫米表示。转动 drive 支持位置/速度/力矩（deg、deg/s、N·m），移动 drive 支持位置/速度/力（mm、mm/s、N）；当前为常量设定，未定义时间曲线。`list_assembly` 返回关节引用、开链/闭环组件、孤立实例和失效关节；闭环只按图边/节点关系分类，不表示运动约束已收敛。
- 新增 `create/update/delete_datum` 与 `create/update/delete_joint`，并纳入 `apply_design_changes`。仅关节/基准的提交不重算 B-rep；几何、检查与制造文件修订号同步重绑。删除仍被引用的基准或实例时，关联 joint 保留原 ID 并标成 `invalid`；重新绑定有效实体基准后才能恢复有效。删除关节和基准要求用户确认；Agent 写入需先读当前装配。
- 前端零件属性面板支持创建/编辑/删除局部基准，选择两实体实例与锚点来创建/编辑/删除关节，录入限位和常量驱动，并按需读取开链/闭环分类。没有把拓扑提示显示成运动仿真结果。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_assembly.py` → **7 passed / 16.66s**；`cd frontend && npm test -- --run src/schema.test.ts` → **23 passed**。
- 全量验证：`make test` → **224 backend passed / 1 warning / 121.85s；6 solver tests OK / 0.032s；131 frontend passed / 5 files / 333ms**。`make build` → TypeScript/Vite 通过，1.32s，JS 944.42kB / gzip 253.25kB。保留 Starlette/httpx 弃用提醒与 >500kB bundle 提示。
- 测试使用隔离项目库；未修改 `.local-data/`，未启动常驻 Web 服务、Podman VM 或外部模型。本轮未做浏览器视觉验收。P5.1 不做运动学闭环求解、时间驱动或 Chrono 响应；下一项 P5.2。

## 2026-10-20：P5.2 PyChrono 动力学任务

- 当前 Project 每个真实 CAD 零件输出关于质心的几何惯量张量和质心。按该零件冻结材料快照密度换算质量 kg、质心 m、惯量 kg·m²；缺密度、CAD质量属性、正体积或同版几何时拒绝分析。参考包络不作为刚体，采购实体因没有可确认材料快照而拒绝整项分析，避免忽略装配内真实零件。
- 新增 `POST/GET /api/v1/projects/{id}/analyses/dynamics`、`GET .../{run_id}` 和 `POST .../{run_id}/cancel`。SQLite结构升至4并新增持久 `analysis_runs`；请求/输入摘要、来源设计修订、每个实体材料修订、结果、错误、终态与stale标记均可查询。分析不改写Project版本；同项目同时只允许一个活动分析，全服务只启动一个Chrono进程。服务重启会把运行中记录置为失败并要求重跑。
- 新增独立 PyChrono 10.0.0 JSON worker 与 Podman 本机执行器：只读锁定求解器卷、无网络、限制2 CPU/1.5 GiB、120秒容器超时；服务层155秒后终止进程组。输入最多128个刚体/关节、64个线性或转动弹簧/阻尼器，最多2000步和预计45 MB结果；Worker仍校验具体结果大小、版本、采样时刻和实体/关节/弹簧集合。Mac arm64 通过本机 Linux amd64 Podman/Rosetta 环境实跑；Linux 要设置 `STRUCTURE_CHRONO_PYTHON` 指向锁定的 Python 3.12 Chrono 环境，目标部署的CPU/内存隔离留待 P8。
- 输入支持重力、选择固定实例、当前 fixed/revolute/prismatic 常量关节驱动、转动限位、线性/转动弹簧和阻尼。双方关节锚点须重合且轴向一致；线性弹簧初始锚点不得重合；转动弹簧轴须一致。不符合条件或 Chrono 非有限发散会以失败/超时记录保存，不返回伪造成功。初始时刻位置/速度等状态被输出；尚未求解的初始关节与弹簧反力返回 `null`，之后各步输出已求解值。身体位置是项目坐标中的质心；四元数描述相对初始CAD对齐刚体坐标的运动。`GetReaction2` 输出的是子侧关节坐标系中的反力，见 [Chrono ChLinkBase](https://api.projectchrono.org/10.0.0/classchrono_1_1_ch_link_base.html)。
- 真实自由落体 API/CAD 验证：默认外壳项目两个实体均送入 Chrono，`duration=0.1s`、`dt=0.001s` 共101个采样点；解析速度 `-0.980665 m/s`、加速度 `-9.80665 m/s²`，实测与解析值匹配。位移实测 `-0.0495235825m`、解析值 `-0.04903325m`，差约1.0%，时间步收敛还需 P5.4 完整验收。证据 `.artifacts/solvers/linux/chrono-p52-gravity-api-20261020.json`。
- 真实机构 API/CAD 验证：同版两个制造实体，shell 固定，lid 通过真实转动关节接受 `0.001 N·m` 常量力矩并连接有非零初始长度的线性弹簧/阻尼器；`duration=0.1s`、`dt=0.0001s` 输出1001个时刻。完成记录绑定设计v7及两份 `2026-10-19.1` 材料修订；末时刻关节力矩为 `0.001 N·m`，弹簧力约 `-0.292987N`。证据 `.artifacts/solvers/linux/chrono-p52-api-final-20261020.json`。此前实测发现两个线性弹簧锚点重合会造成发散，现入口和worker都明确拒绝此输入；该修复有直接求解器回归。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_store_migrations.py backend/tests/test_backup.py backend/tests/test_dynamics.py` → **75 passed / 1 warning**；`python -m unittest discover -s scripts/solvers -p 'test_baselines.py' -v` → **8 checks passed**；`cd frontend && npm test -- --run src/schema.test.ts src/store.test.ts` → **33 passed**；`make build` → TypeScript/Vite通过，1.29s，JS 956.33kB / gzip 256.43kB。
- 最终全量验证：`make test` → **232 backend passed / 1 Starlette/httpx warning / 124.19s；8 solver checks / 0.030s；133 frontend passed / 5 files / 315ms**。`make build` → TypeScript/Vite通过，1.29s，JS 956.33kB / gzip 256.43kB；保留现有 >500kB 警告。
- 局限：真实数值案例只有自由落体和一个简单两实体驱动/弹簧样件；没有验证闭环机构/过约束/奇异位置、不同步长收敛、连续碰撞、接触/摩擦或目标 Linux 服务器性能。取消/超时终态使用隔离测试worker验证；没有等待真实求解耗满120秒。P5.3 接续轨迹干涉，P5.4 接续解析机构/收敛验收。测试使用隔离数据库及 `.artifacts` 样例；没有修改 `.local-data/`。Podman VM 已停止，无后台求解任务。
- P5.2 完整验证后又将零件面板的结果区补齐角度、角速度和角加速度显示。回归：`cd frontend && npm test && npm run build` → **133 passed / 5 files / 360ms；TypeScript/Vite 通过 / 1.30s，JS 956.63kB / gzip 256.53kB**。后端与求解器源码未因此修改。

## 2026-10-20：P5.3 轨迹与 B-rep 干涉

- `DesignService` 在 Chrono 完成后读取其 `design_version` 对应的历史 Project，按既有文件摘要校验/链接 STEP 源，再通过同一个隔离 CAD worker 重建精确 B-rep。运动实体以 Chrono 质心作为旋转中心，使用当前/初始四元数差更新形状；运行分析不改变 Project/文件版本。输入 SHA-256 包含求解器和轨迹采样参数。
- 每个采样时刻先用精确 B-rep 包围盒间距排除不可能接近的零件对，再由 OCCT 计算精确距离；接触时用布尔相交体积区分接触与正体积穿透。相邻求解样本之间按质心线性插值、姿态 SLERP，并用八个 B-box 角点到质心的最大半径计算保守表面位移上界。默认近距阈值/最大表面位移均为1 mm。
- 预算明确为每个求解区间最多16段、最多20,000个检查时刻及1,000,000次零件对采样比较。任一上限造成覆盖不全且没有采样碰撞时返回 `inconclusive`；已观察到碰撞仍返回 `collision`。记录首次采样碰撞时刻、最大/初始重叠体积、最近采样距离与时刻、检查数、位移上界和诊断。离散采样“完整”不证明两个采样之间连续无碰撞；参考包络不参与 Chrono，因此不在本轨迹报告内。
- 新增真实 OCCT 回归：1 mm 方块从静止方块前方穿过至其后方，两个求解端点都没有重叠，但细化样本在 `t=0.375 s` 检出碰撞，最大重叠1 mm³；另验初始穿透0.2 mm³、偏心复合形状的全角点旋转位移上界，以及零件对预算耗尽转为 `inconclusive`。
- 定向命令：`sh scripts/test-backend.sh -q backend/tests/test_cad.py::test_trajectory_refines_between_solver_samples_and_reports_initial_penetration backend/tests/test_cad.py::test_trajectory_uses_all_bbox_corners_and_marks_capped_sampling_inconclusive backend/tests/test_dynamics.py::test_version_bound_analysis_api_persists_real_cad_inputs_and_results` → **3 passed / 5.39s**。
- 真实端到端 API 使用临时 SQLite 项目和真实 PyChrono 10.0.0 + OCCT worker（未替换求解器）：`duration=0.01s`、`dt=0.01s`，分析终态 `completed`，轨迹终态 `near`，来源版本1，两个求解采样时刻均完成检查，零件对1，比较数2，离散覆盖完整，最大相邻表面位移上界0.980665 mm。Podman runner 运行后自动停止 VM；结束时 `podman machine list` 显示 `Running=false`，无 solver/Vite/FastAPI 残留。
- 完整验证：`make test` → **234 backend passed / 1 warning / 124.83s；8 solver checks / 0.031s；133 frontend passed / 5 files / 334ms**。`npm run build` → TypeScript/Vite 通过 / 1.33s，JS 961.18kB / gzip 257.73kB。保留原 Starlette/httpx 弃用提醒和 >500kB bundle 提示。
- 使用新建临时项目库；未修改 `.local-data/`，没有把项目/模型凭据写入测试 fixture 或验证日志。本项没有做浏览器视觉验收。未验证连续无碰撞、Chrono 采样点间真实非线性路径、128实体下耗时或 Linux 目标服务器隔离；这些仍是明确限制。下一项 P5.4 数值验收。

## 2026-10-20：P5.4 Chrono 机构数值验收

- 求解器对含关节的任务固定使用 PyChrono `ChSolverMINRES`，最多500次迭代、容差1e-10。真实运行显示默认设置在闭环样件上会留下可见枢轴残差；改用 MINRES 后四连杆与滑块曲柄各关节在全部求解输出时刻均满足位置残差≤0.1 mm、轴/固定方向偏差≤0.5°。偏差越界或转动速度电机终点响应误差大于 `max(1e-4 rad/s, 2%)` 时，worker 返回错误，由持久分析记录保存为 `failed`。Chrono 电机的正方向是 frame1(parent) 相对 frame2(child)，所以对 child 观察的角速度符号相反；这是当前唯一契约中的明确约定。
- 新增 `chrono_mechanism_baseline.py`，直接调用生产 `chrono_worker.validate_input/run`，而不是另一套仿真实现。真实环境为固定 PyChrono 10.0.0 build / Python3.12.15，容器隔离、无显示/网络/GPU，runner 结束时关闭 Podman VM。证据 JSON：`.artifacts/solvers/linux/p54-mechanism-20261020-rerun.json`。
- 欠约束自由刚体（1实体、0关节）恒力/恒力矩案例通过：粗/细步长下加速度、速度、角加速度和角速度误差约为浮点精度；位移误差分别0.1%和0.05%，步长减半变化0.049975%。
- 四连杆使用4个转动关节、一个速度驱动；曲柄滑块使用3个转动关节、1个移动关节和一个转动驱动。dt=2 ms/1 ms 的闭环终点位置与解析解对照：四连杆最大误差 `1.481357e-7 m`、滑块曲柄 `4.359533e-8 m`；各自步长减半相对位置变化 `1.263999e-5` 和 `4.958126e-6`，均低于2%门槛。
- 过约束样件在同一刚体上施加固定约束和转动速度驱动，真实 worker 在0.002 s发现 `0.000298694 m` 枢轴残差并失败。伸直位形的四连杆在驱动穿越 toggle 时于0.011 s发现 `0.000126073 m` 枢轴残差并失败；没有把有限但约束不满足的轨迹记为成功。
- 定向自检：`.venv/bin/python -m unittest discover -s scripts/solvers -p 'test_baselines.py' -v` → **11 checks passed / 0.031s**；覆盖 payload 边界、速度驱动符号/丢步拒绝、运行时关节残差与奇异几何构造。真实算例通过上述隔离 runner 实跑。
- 最终全量验证：`make test` → **234 backend passed / 1 warning / 125.05s；11 solver checks / 0.031s；133 frontend passed / 5 files / 349ms**。保留 Starlette/httpx 弃用提醒。P5.4 没改前端，未重跑生产构建。
- 范围：仅验收一个欠约束自由体、一个平面四连杆常规姿态、一个曲柄滑块、一个冲突约束组合及一个伸直 toggle；没有通用自由度/雅可比秩分析、空间机构奇异性分类、关节位置/力/力矩/移动速度驱动的结果门槛、接触或真实 Linux 服务器验收。约束残差仅在离散求解时刻检查。未修改 `.local-data/`，没有把项目/模型凭据写入 fixture 或报告。下一项 P6.1。

## 2026-10-21：P6.1 材料、边界与 C3D10 网格

- 当前 Project 的内部 `StaticAnalysisRequest` 要求当前版本、制造零件、有效精确 CAD、来源杨氏模量/泊松比和材料来源；非 bulk 材料需用户确认各向同性假设。边界只接受固定、三分量位移、压力、分布力和力矩；请求至少含一个支承与一个载荷，每个命名区域都要使用，支承和载荷不能共用 region。无设计允许应力或无独立允许值来源时不产生安全系数。
- CAD worker 可按实例导出 `static-part.step`；结果绑定 `design_version`、`instance_id`、固定文件名、大小和 SHA256。真实 CadQuery/OCP 回归确认回读实体数/体积与选定零件一致，摘要与字节一致。
- 静力区域按项目全局 mm 坐标里的 `{region_id,name,origin_mm,normal}` 平面定义；法向必须为单位向量。真实 STEP 导入时，CadQuery 导出的平面也可能被 Gmsh 标记为 B-spline 面，因此 worker 用 3×3 UV 采样的零曲率与面法向识别；不匹配或同一面被多个区域重复选择会失败。该几何判定使用 Gmsh 4.15 的 `getCurvature` 接口，见 [Gmsh 官方 API 文档](https://www.gmsh.info/doc/texinfo/gmsh.html)。
- 厚度细化以全局轴和用户指定厚度为条件，将目标网格尺寸压到 `thickness/(2×layers)`；worker 要求所选实体的投影跨度至少达到该厚度，并验证所有 C3D10 四角节点边在该轴的最大投影跨度不超过 `thickness/layers`。此前单纯统计整个 3D 网格的不同节点投影层会把面内节点误计为厚度层，已删除此判据。单个合成拉杆实测跨度10 mm，轴向最大单元边投影3.1073 mm，低于3层门槛3.3333 mm。
- Gmsh worker 固定 4.15.2、复核 STEP SHA256、材料输入和区域边界，生成二阶四面体 C3D10；检查所有元素的 scaled Jacobian 为有限正数，并限制估算≤500,000 C3D10、实际≤500,000 C3D10、节点≤1,000,000。估算按每个实体的 AABB 分格，稀疏实体可能被保守拒绝；只对合成拉杆验收了预算与网格结果。
- 真实 CAD→Gmsh 输入生成自临时工程模型与 `stock` 特征：100×10×10 mm 矩形杆、45钢目录快照、固定 x=0 端、x=100 端100 N轴向力。输入、来源 STEP、C3D10 网格和报告保存在 `.artifacts/solvers/linux/p61-mesh-20261021/`。真实结果：Gmsh 4.15.2、11,077个 C3D10、18,382个节点、估算71,736个单元、最小 scaled Jacobian `0.9999999999995433`；两个端面各映射一个 B-rep 面，面积各 `1.0e-4 m²`。真实 worker 的 `static_solver` 为 `not_run`，`static_baseline_passed` 为 false。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_static_analysis.py backend/tests/test_cad.py::test_static_mesh_source_is_the_selected_current_exact_manufactured_part` → **8 passed / 3.94s**。覆盖完整/不完整支承载荷、SI转换、不同边界类型、版本/材料/各向同性检查、源修订与厚度校验、数值布尔值拒绝、估算预算及真实 CadQuery STEP来源。
- 最终完整回归：`make test` → **242 backend passed / 1 warning / 125.46s；11 solver checks / 0.032s；133 frontend passed / 5 files / 315ms**。Starlette/httpx 弃用提醒仍在；本轮没有前端改动，未跑生产构建。
- 真实锁定环境复跑命令：

```sh
python3 .artifacts/solvers/linux/run-container.py --offline /bin/sh -ec 'env -u DISPLAY CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LD_LIBRARY_PATH=/solver/calculix/lib:/solver/gmsh-native/lib /solver/gmsh/bin/python /scripts/static_mesh_worker.py --input /evidence/p61-mesh-20261021/input.json --output /evidence/p61-mesh-20261021/mesh-verified'
```

- 首次真实运行暴露了平面 B-spline 匹配和厚度投影统计两个误判，最终修正后重新生成 `mesh-verified/mesh-report.json`；锁定 Gmsh 环境还需 `LD_LIBRARY_PATH=/solver/calculix/lib:/solver/gmsh-native/lib`。Podman VM 在 runner 结束后已停止。
- 范围：还没有 CalculiX 分析、静力 API/数据库任务、位移/应力/反力结果、奇异应力诊断、三级网格收敛或动力载荷衔接。命名 region 当前仅支持全局平面，厚度层数/预算仅验收一个长方体样件；不把网格生成报告当作静力计算成功。没有修改 `.local-data/`。

## 2026-10-21：P6.2 CalculiX 静力任务与结果可视化

- 静力记录并入当前唯一 `analysis_runs` 表，以 `analysis_type=static` 区分现有动力记录；SQLite 结构从4增至5，v4→v5 定向迁移验证通过，保留既有行和材料/项目数据。它是本机运行库结构升级，不新增产品 JSON/API 版本或旧格式兼容路径。空白 CNC 根 `stock` 和钣金根 `sheet_blank` 此前未生成制造 `PartDefinition/PartInstance`，导致零件没有材料入口；`_sync_part_instances` 已将二者按其他根制造件同步，真实项目回归验证实例和来源。
- 新增静力提交/摘要/详情/取消 API：`POST/GET /api/v1/projects/{id}/analyses/static`、`GET .../{run_id}`、`POST .../{run_id}/cancel`；完成后允许成员经受保护 `GET .../{run_id}/field` 下载场文件。owner/editor 提交和取消，项目成员只读。静力/Chrono 共用一个活动任务索引和同一个求解槽，项目最多一个 running 分析。记录冻结来源设计修订、所选实例的材料修订与输入 SHA-256；设计变化保留历史结果并标记 stale。worker 失败、CalculiX 奇异/超时、取消和服务中断都写终态诊断；临时 mesh/deck/solver output 随任务清理，只保留受保护场文件。
- 当前请求一次选择一个制造实例及命名全局平面区域，要求来源杨氏模量/泊松比；非 bulk 材料要求确认各向同性。支承支持 fixed 和逐分量位移，null 表示自由；载荷支持全局分布力、压力与力矩。压力正值按 `-p·normal` 朝向表面内侧。C3D10 的均布力/压力按二阶面形函数一致分布到面中节点；力矩使用面节点六自由度最小二乘分布，核对请求合力/力矩，区域不具备完整力矩自由度时拒绝。Gmsh 重新验证同版 STEP SHA-256、region 几何匹配、C3D10 Jacobian、厚度投影与 500,000 单元/1,000,000 节点上限。
- CalculiX 2.23 worker 必须确认固定版本、Job finished、静力 STA 增量和当前版本输出；检查每个节点位移/反力、每个元素4个积分点的有限应力、singular/zero-pivot 错误及支承反力合力/合力矩≤1%误差。结果保留积分点 von Mises 峰值和节点平均云图值、最大位移、支承区域反力、网格与材料来源。峰值离任何 region ≤1.5 个目标单元尺寸会发出需细化提示；这不是完整奇异识别。只有有独立来源的材料允许应力才计算安全系数。
- `field.bin` 使用 SDF1：表面坐标（m）、位移（m）、节点平均 von Mises 应力（Pa）与二阶面三角细分索引；大小最多50 MiB，下载逐次检查文件大小与 SHA-256。前端当前提供固定/分量位移、分布力/压力/力矩输入，显示求解状态、峰值应力、最大位移、反力和平衡、诊断与蓝低红高表面云图；stale 结果仍可查看摘要，但禁止覆盖另一个设计修订的实体。
- 真实直接 runner 命令：`python3 scripts/solvers/run_static_container.py --workdir .artifacts/solvers/linux/p62-static-final-20261021`。证据 `.artifacts/solvers/linux/p62-static-final-20261021/output/result.json`、同目录 `static_analysis.inp/.dat/.frd/.sta`、`static.msh` 和 `field.bin`。合成 100×10×10 mm、45钢、固定 x=0、x=100 分布100 N拉杆真实生成11,077个 C3D10/18,382节点；CalculiX 2.23 单步完成。最大积分点应力1.381701 MPa，位移 `4.84022e-7 m`；支承力/力矩相对平衡误差 `6.8849e-10` / `2.4523e-9`。材料没有来源允许应力，安全系数为 null。近固定面1.11 mm处出现峰值，当前网格不能区分边缘集中与数学奇异。
- 真实 HTTP 全链路使用临时 SQLite 项目，CadQuery→Gmsh→CalculiX 未替换 solver；终态 `completed`、设计v4、11,077个 C3D10，API报告 `.artifacts/solvers/linux/p62-static-api-final-20261021/api-report.json`。验证 field 下载大小371,556字节且 SHA-256 `206311ccad0293c667d0e203d8077980caa5b604d46e76aa4288c27ed63dc799`；实际API结果经 `StaticAnalysisResult` 校验。Podman runner 结束后 `podman machine inspect --format '{{.State}}'` 返回 `stopped`。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_static_analysis.py backend/tests/test_store_migrations.py::test_version_four_database_adds_analysis_kind_without_changing_existing_rows backend/tests/test_requirements.py backend/tests/test_step_import.py backend/tests/test_dynamics.py` → **36 passed / 38.95s / 1 Starlette 弃用提醒**。`.venv/bin/python -m unittest discover -s scripts/solvers -p 'test_baselines.py' -v` → **16 passed**；`cd frontend && npm test` → **135 passed / 5 files / 436ms**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.21s。
- 完整回归：`make test` → **244 backend passed / 1 warning / 125.54s；16 solver checks / 0.035s；135 frontend passed / 5 files / 436ms**。生产构建如上通过，保留 Starlette/httpx 弃用提醒及主 JS 包超过500kB提示。没有启动常驻服务或后台分析；测试数据库均隔离，未修改 `.local-data/`、未写项目/模型凭据。
- 范围：真实数值只验单个矩形拉杆、固定端及轴向分布力，不能据此证明复杂装配/载荷下工程精度；没有三级网格收敛或解析悬臂对照。边界 region 仍按全局平面识别，工作台只用轴对齐包围盒外侧面，未提供任意面/局部 datum 选择。支承附近峰值提示需细化，不是奇异性分类；无来源允许应力不输出安全系数。动力反力、旋转惯性和连接区域映射待 P6.3，P6.4负责收敛及动力对照。


## 2026-10-21：P6.3 动力快照到静力载荷衔接

- 静力请求可带一个 Chrono `run_id`、精确输出时刻和来源绑定。服务从当前项目历史修订重建 Chrono 输入并核对 completed 状态、设计修订、输入 SHA、目标件材料修订及样本时间；缺少边界绑定时在创建静力 run 前拒绝。每次固定一个时刻，多个关键时刻分别保存为静力 run。服务将来源 SHA、时刻、目标实例、惯性力/力矩、连接载荷/作用点和省略的接地关节 ID 冻结在该静力结果中。
- 连接反力按 Chrono 子侧 frame 转到世界坐标，再变换到目标零件初始参考坐标；父侧取反。驱动器与弹簧按轴向正负和作用点转换；接地 joint reaction 绑定为支承并从外载荷删除，避免重复施加。惯性 wrench 为 `m(g-a)` 与 `-(Iα + ω×(Iω))`。真实面网格上的分布力矩与合力由 CalculiX worker 检查；旋转惯性目前按体积权重分布并校正整体合矩，不代表逐单元旋转体力场。
- 真实多时刻 API→CAD→PyChrono→Gmsh→CalculiX 使用隔离库 `.artifacts/solvers/linux/p63-dynamic-static-e2e-final-20261021/app-data/`。同一个 completed Chrono 记录 `82d58a97-d1b4-4c5c-b704-48de2a34aded`（设计修订8，输出 `0.01s/0.02s`）各自提交并保存独立静力 run：`1f38d6a3-e6b4-47a8-ba63-048e807abf3d` 和 `96ced0b9-832a-4ab0-ba9d-96d49c199212`。两次各生成452个 C3D10；力平衡误差均为 `0.0088814`，力矩误差为 `0.0008893`。完整报告 `multi-snapshot-report.json`。
- 真实非接地传载样件为三根100×10×10 mm CNC 45钢杆：首杆接地，首/次杆 fixed，次/末杆以转轴相连；Chrono 加入 `0.001 N·m` 转矩驱动及 `10 N/m` 线弹簧/阻尼，在 `0.02s` 取样。静力目标为中间杆，固定 joint 反力映射到支承并省略；非接地铰链反力、驱动矩与弹簧力映射到另一命名面。生产 solver 真实完成452个 C3D10；铰链 child reaction 的 `z=+0.7649187 N` 转到 parent 后为 `z=-0.7649187 N`，驱动矩 `0.001 N·m` 与弹簧力 `3.6720e-7 N` 均出现在保存的连接载荷中。支承合力/力矩误差分别 `0.00580525`/`0.000889300`，均低于1%。报告 `connected-transfer-report.json`。首次用 `dt=0.01s` 的试跑出现非有限 Chrono 状态；将步长改为 `0.0001s` 后真实任务完成，失败记录只在隔离测试库。
- 保留的重力接地细网格样件 `.artifacts/solvers/linux/p63-dynamic-static-e2e-final-20261021/refined-api-report.json` 有3,604个 C3D10，力/力矩误差 `0.00685014`/`0.000685851`。转换单元测试还覆盖旋转坐标、父子反力符号、线/转动弹簧方向以及 `Iα + ω×Iω`。该角惯性/陀螺项目前由合成状态回归验证，尚未以真实旋转体静力算例独立核对。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_static_analysis.py` → **10 passed / 0.47s / 1 Starlette 弃用提醒**；`.venv/bin/python -m unittest discover -s scripts/solvers -p 'test_baselines.py' -v` → **18 passed / 0.035s**。全量：`make test` → **246 backend passed / 1 warning / 124.63s；18 solver checks / 0.035s；135 frontend passed / 5 files / 0.408s**。生产构建：`cd frontend && npm run build` → TypeScript/Vite通过 / 1.33s，主包 986.01 kB / gzip 263.75 kB，保留现有 >500 kB 警告。
- 结束时 Podman VM 为 stopped；测试项目和数据库均在 `.artifacts/`，未修改 `.local-data/`。P6.3 验收了真实连接、驱动、弹簧传载及多时刻保存；不代表其他机构/姿态均正确。旋转惯性体积加权近似、真实角惯性覆盖有限。P6.4 接续悬臂解析位移与非奇异应力、三档网格收敛以及动力快照和等合力/等合矩静载对照。


## 2026-10-21：P6.4 静力解析与网格收敛验收

- 所有样件均通过当前 `/api/v1`、真实 CadQuery/C3D10 Gmsh 4.15.2 与 CalculiX 2.23 worker，在隔离项目库上运行；没有替换 CAD、网格或求解器。重复使用 P6.3 测试工程的当前 `bar` 零件（100×10×10 mm、45钢、设计修订10），没有改动 `.local-data/`。
- 100N轴向拉杆、2.5mm目标网格生成3,604个 C3D10/6,651节点。场文件自由端截面拟合伸长 `4.83845070e-7m`，解析值 `4.85436893e-7m`，相对误差 **0.328%**。取远离固定/加载边界的 x=150mm 截面侧边积分点，von Mises均值1,000,000Pa，与 `F/A=1MPa` 相同；力/力矩平衡误差 `8.61e-9`/`3.03e-8`。全局积分点最大von Mises为1.219MPa，发生于局部端部区域，不拿它替代名义轴向应力；由于材料无来源允许应力，安全系数为null。报告 `.artifacts/solvers/linux/p64-static-convergence-20261021/tension-baseline-report.json`。
- 1N悬臂三档网格目标尺寸为5.0/3.5355339/2.5mm，对应452/1,592/3,604个 C3D10。由自由端表面位移对截面坐标拟合中性轴位移，Euler–Bernoulli值 `1.94174757e-6m`；三档实测 `1.93854966e-6`/`1.93986828e-6`/`1.94130016e-6m`，解析误差0.165%/0.0968%/0.0230%，末两档变化 **0.0738%**。固定 x=160mm 截面的表面节点平均应力末两档变化 **3.81%**。报告 `.artifacts/solvers/linux/p64-static-convergence-20261021/cantilever-convergence-report.json`。
- 为核对应力而非只看云图节点平均，再用生产 worker 保留每档的 `.dat/.inp` 积分点结果；选取实际单元质心靠近 x=160mm 中性高度侧面的非奇异截面，并用该质心坐标计算梁解析应力。三档积分点均值相对局部解析值误差2.355%/0.154%/0.147%；中/细网格末两档归一化应力比变化 **0.302%**。其中粗网格最近单元中心距目标截面2.79mm，细网格距0.75mm；截面积分点详细记录 `.artifacts/solvers/linux/p64-static-convergence-20261021/cantilever-integration-stress-report.json`，真实 deck/`.dat`/网格保留在同目录 `cantilever-integration-<尺寸>mm/`。表面场节点平均值仅用于可视化；此处解析核对使用 CalculiX 积分点数据。
- 动力→静力直接对照使用 P6.3 三体 Chrono 快照 `76b971ab-ad47-4b0b-b61b-98e0bfddf460` 的 t≈0.02s 结果。将同一目标件的体惯性力与连接力/力矩合成为同一个总力/总力矩，分别作为底面分布力和自由端纯力偶，再真实求解静力。动态快照静力 run `60cc682f-5876-4084-97ba-e74ae1eaae23` 与等效手工载荷 run `d43ad05a-4f9f-4a0e-b614-7773fef887f2` 的支承反力相对差为 **0.0656%（力）/0.0100%（力矩）**；各自内部平衡误差均低于1%，安全系数均null。第一次把力偶加载在贯穿夹持边的长侧面，反力平衡误差2.738%而失败；改用自由端力偶、底面合力后通过，失败记录只留在隔离数据库。报告 `.artifacts/solvers/linux/p64-static-convergence-20261021/equivalent-wrench-report.json`。
- 全套代码验证采用 P6.3 完成后的 `make test` → **246 backend passed / 1 warning / 124.63s；18 solver checks / 0.035s；135 frontend passed / 5 files / 0.408s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.33s，保留主包 >500kB 警告。P6.4 只增加了隔离 `.artifacts/` 求解报告与本验证记录，没有修改产品源码。
- P6.4 通过计划的拉杆伸长/应力、悬臂位移、三级网格末两级变化、整体力/力矩平衡和动力快照等效静载门槛。数值证据仅涵盖该拉杆、悬臂与一个动态快照；固定边局部最大应力、其他几何/载荷、薄壁收敛与工程强度判定仍需各自验证。Podman VM 结束时为 stopped，无后台任务。

## 2026-10-21：P7.1 完整候选快照与同版应用

- 候选 run 现在保留来源 `project_id/design_version/source_project_sha256`、搜索输入 SHA-256、种子/数量、变量上下界、确定性硬约束、各指标定义/权重。输入摘要覆盖来源项目/修订和全部搜索配置。每个候选保存其完整 Project 设计字段（CAD派生几何单独作为 preview）、shell 完整参数、候选快照SHA、CAD preview、同版规则、可行/失败原因、目标值/评分；不可行项不评分。参数范围仍只涉及参数化 shell，指标是估算而非强度/制造报价。
- 新增受控 `apply_candidate {run_id,candidate_id}`。用户面板和 Agent 写工具均沿当前唯一工具 API；服务验证项目来源摘要、候选快照摘要、候选 run/设计修订、可行性和目标特征。Agent 还受用户写授权与参数锁保护。成功后把候选 shell 参数变化转换为一项 `apply_design_changes`，走相同 CAD/规则重算、expected_version CAS 与幂等保存；Project history 绑定候选 run/id/SHA。重复提交返回原修订回执，过期 run、被篡改/来源不匹配或不可行候选拒绝。前端 apply 控件直接调用该入口，不自行发送参数 patch。
- 真实集成回归 `sh scripts/test-backend.sh -q backend/tests/test_workflow.py` → **1 passed / 22.94s / 1 Starlette/httpx 弃用提醒**。该流程在隔离目录创建真实 CadQuery 外壳、执行12个真实候选；选取可行且改变 shell 参数的候选，提交后新设计修订、规则和 CAD 一致，下载STEP重导入有效且体积匹配；相同候选请求重放不重复创建修订，旧候选 run 返回409 `stale_candidates`。候选种子可复现回归与端到端：`sh scripts/test-backend.sh -q backend/tests/test_domain_service.py::test_optimization_is_seeded_reproducible_and_never_scores_infeasible backend/tests/test_workflow.py` → **2 passed / 24.16s**。
- 完整验证（最后一层摘要校验后）：`make test` → **246 backend passed / 1 warning / 133.59s；18 solver checks / 0.035s；135 frontend passed / 5 files / 0.437s**。生产构建 `cd frontend && npm run build` → TypeScript/Vite通过 / 1.35s；主包986.33kB/gzip263.81kB，保留既有 >500kB bundle 警告和 Starlette/httpx 测试客户端弃用提醒。
- P7.1 验收了完整设计候选的来源/摘要/约束/目标记录及同版真实CAD应用。当前随机搜索只调 shell 参数；布局、孔柱、筋条联合搜索和仿真作为目标/硬约束仍由 P7.2 继续。测试仅使用隔离项目/数据库和 `.artifacts/`，未写 `.local-data/`，无运行中服务/任务/Podman VM。


## 2026-10-21：P7.2 多特征参数搜索第一段（进行中）

- 在 P7.1 来源修订/输入 SHA 的有种子 run 上，把变量扩展为特征 ID 路径：shell 长/宽/高/壁厚/底厚/圆角；component XY；boss XY/高度/外径/孔径；已有 rib XY/长/宽/厚；已有 opening X/Z/宽/高。只将当前值位于确定范围内且上下界非退化的变量加入采样；组件尺寸、螺钉杆/头/长度、Snap-fit、locator 和 joint 暂不自动改。输入摘要包含全部路径/范围，候选保留全路径值与完整设计字段摘要。
- 每个候选经真实 CadQuery 重建及当前错误级几何/装配/工艺硬规则；失败候选保留错误、不评分。应用服务验证逐路径候选值与冻结快照一致，并拒绝任何未列入搜索输入的参数变化；之后把多个 feature patch 合并为一个 `apply_design_changes`，一次 CAD/检查重算和一次版本 CAS。Candidate 面板显示实际变化的 `feature.parameter: current → candidate`，查看 CAD preview 后再应用。候选没有跑 Chrono/CalculiX；在用户没有定义并等待同版 solver 约束时不启动仿真，也不宣称动态/强度可行。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_domain_service.py::test_optimization_is_seeded_reproducible_and_never_scores_infeasible backend/tests/test_domain_service.py::test_optimization_with_smaller_maximum_keeps_ordered_bounds_and_filters_failures backend/tests/test_workflow.py` → **3 passed / 23.04s / 1 Starlette 弃用提醒**。集成测试要求一个可行候选同时修改 shell 与非 shell 特征，并回读完整设计版本 STEP。前端 `cd frontend && npm test` → **135 passed / 5 files / 0.644s**；`npm run build` → TypeScript/Vite通过 / 1.30s，主包986.82kB/gzip263.99kB。
- 完整回归：`make test` → **246 backend passed / 1 warning / 133.00s；18 solver checks / 0.035s；135 frontend passed / 5 files / 0.408s**。保留 Starlette/httpx 测试客户端弃用提醒和 Vite >500kB bundle 提醒。Podman VM stopped；隔离测试数据未触及 `.local-data/`。
- **验收范围仍未完成**：候选尚未搜索关节 drive / 机构参数；没有用户可选的 Chrono/CalculiX 求解硬约束入口，也没有为此类候选设置等待状态和分析预算。P7.2 保持 `[ ]`，不得把未运行仿真记为通过。

## 2026-10-21：P7.2 关节驱动候选与显式求解约束（未验收）

- 候选现在只在请求明确携带当前动力学分析 run 时纳入 `joint.<joint_id>.drive.value`；采样范围围绕当前 drive 值有界，转动位置/速度受角度单位约定，移动位置/速度受 mm 单位约定，位置值进一步夹在已有 joint limits 内。候选快照、变量值和输入 SHA 包含关节值；`apply_candidate` 验证 joint 以外的字段未变，再把 `update_joint` 与 feature patch 合并进同一 `apply_design_changes`/版本 CAS。回执和历史分别记录 `changed_joint_ids`。
- `generate_candidate` 可由用户选取同版、已完成且未过期的动力/静力 run。服务端重算动力输入 hash/材料修订；静力 run 仅作为边界和载荷模板，候选会重新生成对应网格并重新求解。动力轨迹需同版 B-rep 检查 `clear` 且覆盖完整；静力候选最大积分点 von Mises 需低于用户输入 MPa 限值。静力模板引用动力快照时要求同时选择对应动力 run。来源失败、候选求解失败/超时/超预算、动力碰撞/近距/覆盖不足或静力应力超限都会保持不可行且不评分。求解约束最多2个候选，共享300秒预算；没有显式选约束不会启动求解器。Agent 不可自行指定分析硬约束。
- 定向回归 `sh scripts/test-backend.sh -q backend/tests/test_domain_service.py` → **40 passed / 0.97s**；覆盖有/无动力来源下 joint 变量路径、限位范围、候选应用版本提交、求解失败不评分及2候选上限。前端 `cd frontend && npm test -- --run` → **136 passed / 5 files / 0.406s**；Zod 会拒绝缺失所选求解证据却声称可行的候选。生产构建 `make build` → TypeScript/Vite通过 / 1.33s，主包992.19kB/gzip265.49kB，保留 >500kB 提醒。
- 完整检查 `make test` → **250 backend passed / 1 Starlette/httpx 弃用提醒 / 134.01s；18 solver checks / 0.034s；136 frontend passed / 5 files / 0.406s**。
- 本轮新候选 solver 链路使用显式 stub 检查状态门槛；**没有**启动真实 Chrono/CalculiX 候选重跑，也没有验证这条新管线的实际用户态时长/文件生命周期。因此 P7.2 仍为 `[ ]`。后续必须在隔离项目上运行真实同版 dynamics→trajectory 与静力模板→mesh→CalculiX 候选，然后再考虑验收。
- Podman VM stopped；没有运行服务/后台分析，隔离测试未读取或修改 `.local-data/`。

## 2026-10-21：P6.4 静力 mm/SI 边界复验

- 修正 Gmsh 读取 STEP 时把毫米坐标再缩放一次的问题：网格仍在原生 mm 下生成，传给 CalculiX 前统一把节点位置转成 m。以真实生产 worker 对解析样件重算，没有改写历史验证记录。
- 100 N 拉杆使用 3,614 个 C3D10；自由端伸长相对解析值误差 **0.328%**，中段积分点名义应力误差 **0%**，力/力矩平衡误差 `1.35e-8` / `2.49e-8`。
- 悬臂网格为433/1,614/3,614个 C3D10，端部位移误差 **0.1568% / 0.0969% / 0.0249%**，中/细网格位移差 **0.0721%**。为应力比较另取433/1,614/3,614/9,322网格的实际积分点，最细样本相对该坐标处梁解析应力误差 **0.0155%**；采样质心会随网格变化，不把不同位置应力差称为网格收敛。
- 动态快照与等合力/力矩静载的支承反力差 **0.0656%（力）/0.00999%（力矩）**。真实 solver 报告仅存于被忽略的 `.artifacts/solvers/linux/p64-static-unit-check-20261021/`。

## 2026-10-21：P7.2 / P7.3 最终候选验证

- 在隔离真实项目中，两个候选分别走 API→CadQuery→Chrono→同版 B-rep 轨迹检查及 API→Gmsh→CalculiX 静力重算；动力轨迹均 `clear` 并覆盖完整11个采样点，静力最大 von Mises 为 **0.004842636 / 0.004279978 MPa**，低于用户给出的100 MPa约束。
- 应用候选2将转轴驱动值从 `0.1` 改为 `-4.031`，走 expected-version CAS 应用到设计修订8；导出的 STEP 重读为有效实体，体积 `875881.2085795368 mm³`。原版本为7。完整隔离报告在 `.artifacts/solvers/linux/p72-candidate-e2e-20261021/candidate-e2e-report.json`。
- P7.3 对比界面列出估算质量、材料成本、空间利用率、非器件参数化特征数和综合分；可展开检查指标定义、权重与本次硬约束。复杂度不声称制造难度，材料成本也不是完整报价；特征数量在不增删特征的搜索中保持不变。

## 2026-10-21：P7.4 工程图 PDF 初段（进行中）

- 只读 API `GET /api/v1/projects/{id}/export/pdf?version=N&tolerance_mm=...` 校验项目读取权限、指定历史修订与真实同版 STEP 完整性后，在内存生成 A3 PDF，不写数据库或项目文件。输入一般公差只接受 `(0,100] mm`；不提供旧格式或双写路径。
- PDF 使用该 STEP 的 OCCT 正投影生成三视图和总包围盒尺寸，附修订号、STEP SHA-256、零件工艺/材料表、规则失败与未检查项、同版最新有效动力/静力摘要和范围提示；零件超过12项时分页。还没有参数化局部尺寸、基准/形位公差、独立零件详图比例或工程签审，不能用于制造放行。
- `sh scripts/test-backend.sh -q backend/tests/test_drawing.py` → **3 passed**，覆盖真实 HTTP 导出/公差边界、无有效实体拒绝、长零件续页与同版分析摘要。前端 `cd frontend && npm test -- --run` → **137 passed / 5 files / 0.410s**，包括 PDF URL 与公差请求。
- 最新完整回归 `make test` → **254 backend passed / 1 Starlette/httpx 弃用提醒 / 141.13s；18 solver checks / 0.035s；137 frontend passed / 5 files / 0.410s**。`make build` → TypeScript/Vite通过 / 1.32s，主包993.55kB / gzip265.99kB；保留既有 >500kB 提醒。
- 样例 `.artifacts/pdf/engineering-drawing-preview.pdf` 经 `pdfinfo` 确认为1页 A3（1190.88 × 841.68 pt，116,163 bytes），渲染 PNG 后人工检查中文、三视图、尺寸箭头与材料/检查摘要可读。多页样例分支通过 API 测试。
- P7.4 保持未验收。下一步按几何参数的真实语义增加有界局部尺寸/基准参考，并在多零件和同版分析 PDF 中验证标注/分页；不推断没有来源支持的 GD&T 或制造公差。

## 2026-10-21：P7.4 参数尺寸与命名基准索引（进行中）

- 同版 PDF 新增独立索引页：特征数值参数附完整 feature ID 和 mm/°/数量单位；显式草图 `length/distance/radius/angle/orientation/arc_angle` 约束附 sketch/constraint ID 与实体 ID。只列模型中现存的值，不从 B-rep 反推设计意图或分配公差。
- 基准索引读取 PartDefinition 已有 datum 的名称、ID、类型、有效状态和零件局部平移/xyzw 姿态；无基准时明确显示空状态。多实例按实例名重复引用，姿态仍保持定义局部坐标，不假装为装配公差。PDF 尺寸/基准条目总数限5000，超过后拒绝生成，避免无界分页。
- 定向测试 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py` → **5 passed / 1 Starlette/httpx 弃用提醒 / 24.36s**；覆盖显式特征参数、草图尺寸约束与局部 datum 来源、5000条目上限、HTTP 公差边界、长材料表分页/同版分析摘要。人工 A3 PDF 检查：默认示例4页（汇总、两页尺寸索引、无基准状态），注入单条基准样例仍4页，单行基准表按内容收紧而非撑满页面；输出和图像仅在忽略目录 `.artifacts/pdf-qa/`。
- 本轮完整 `make test` → **256 backend passed / 1 Starlette/httpx 弃用提醒 / 159.94s；18 solver checks / 0.064s；137 frontend passed / 5 files / 0.486s**。`make build` → TypeScript/Vite通过 / 1.41s，主 JS 993.55kB / gzip 265.99kB；保留 >500kB 提醒。
- 视图中仍只有总体长宽高尺寸引线；参数索引不是图面局部尺寸引线。缺少多视图比例、来源明确的 GD&T/制造公差和签审，复杂多实例+有效分析组合也未完整验收，因此 P7.4 仍为 `[ ]`，PDF 只用于方案审阅。

## 2026-10-21：P7.4 参数详图、页面比例与一般公差标注（进行中）

- 总页的三个 STEP 正投影现显示按当前 A3 页面几何算出的比例；同版参数详图覆盖 shell、component、boss、rib、opening、stock、sheet_blank、pocket、counterbore、sheet_cutout。详图按实际参数画比例轮廓并标出局部尺寸、孔径/深度及参数坐标；各投影视图独立选取可放入页面的常见比例值，比例按 PDF 纸面长度与参数长度对应，而不是只把标签改成目标值。示意明确不是局部 STEP B-rep 投影。草图 sweep/loft 等复杂类型暂只列源参数/显式约束，不画猜测轮廓。
- `tolerance_mm` 的用户输入明确作为一般线性尺寸公差标在总页和详图说明；不补角度公差、GD&T 或默认数值，也不生成签审/放行记录。
- 定向 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py` → **6 passed / 1 Starlette 弃用提醒 / 11.99s**，覆盖尺寸/基准来源、特征详图和比例页计数、普通沉孔截面、条目上限、长材料续页与分析摘要。最终全套 `make test` → **257 backend passed / 1 Starlette/httpx 弃用提醒 / 145.33s；18 solver checks / 0.034s；137 frontend passed / 5 files / 0.471s**。`make build` → TypeScript/Vite通过 / 1.64s，主 JS 993.55kB / gzip 265.99kB，保留 >500kB 提醒。
- 最终样例 `.artifacts/pdf-qa/drawing-with-datum.pdf` 经 `pdfinfo` 检为11页 A3（1190.88 × 841.68 pt，196,440 bytes）；全页渲染为 PNG 联系表并人工逐页检查，放大复核总页、壳体截面、螺柱详图和基准页。主视图显示实算比例1:1.76 / 1:1.76 / 1:1.18；局部详图样例含1:1、2:1、5:1。用户输入的0.2 mm线性公差在样例详图标出。所有 PDF 与 PNG 仍在 `.gitignore` 的 `.artifacts/`。
- P7.4 保持 `[ ]`：当前参数详图只覆盖列明的参数特征类型，不给导入装配任意 B-rep 反推细节；局部角度公差、来源记录、GD&T结构、审签入口/记录以及多实例有效动力/静力组合仍未实现或验收。当前输出仍只供方案审阅。

## 2026-10-21：P7.4 实际比例与参数详图回归（进行中）

- 总图标题按当前图页中的投影实体范围、尺寸标注占位和 Matplotlib 最终绘图区反算每个正投影视图的纸面比例。局部参数详图将图形轴范围直接设为“模型参数 × 纸面比例”的范围，A3 物理页面上验证后标出比例；两个局部视图可以使用不同比例。页面不把一个比例套用到全部视图。
- 局部详图覆盖壳体剖面与壁/底厚、器件盒三视图尺寸和项目坐标、螺钉柱外径/孔径/锥度/高度、筋条平面尺寸与横截面、开口墙面尺寸/位置、毛坯三视尺寸、CNC 腔槽和沉孔尺寸/深度、钣金孔/槽。输入一般公差在总页和各详图说明中限定为用户本次导出的线性尺寸值；角度和 GD&T 未指定时明确写明未指定。复杂草图/扫掠/放样仍只列显式约束/参数，不从网格或 B-rep 猜造轮廓。
- 同版 11 页 A3 样例：总页 1、受支持特征详图 7、尺寸索引 2、命名基准页 1。`pdfinfo` → 1190.88 × 841.68 pt、11页、196,440 bytes。渲染所有页面到 `.artifacts/pdf-qa/final-page-*.png` 并组成联系表逐页检查；放大检查总图比例/总体尺寸、公差说明、壳体剖面壁厚/底厚、boss 外径/孔径与多种比例、命名基准表；页码连续到11/11。样例不进入版本控制。
- 定向 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py` → **6 passed / 1 Starlette 弃用提醒 / 11.99s**。最终完整 `make test` → **257 backend passed / 1 Starlette/httpx 弃用提醒 / 145.33s；18 solver checks / 0.034s；137 frontend passed / 5 files / 0.471s**。`make build` → TypeScript/Vite通过 / 1.64s，主 JS 993.55kB / gzip 265.99kB，保留 >500kB 提醒。
- P7.4 仍未验收：局部详图是由参数绘制的示意，尚未对导入 STEP 多实例 CNC/钣金形状和有效动力/静力组合做完整核验；角度公差/GD&T来源、签审记录流程、复杂 sketch/sweep/loft 的实际局部 B-rep 标注仍缺失。

## 2026-10-21：P7.4 导入装配/实例/分析摘要回归（进行中）

- 扩展真实 STEP 集成用例：导入的 CNC 件添加顶面腔槽，钣金件添加圆孔并保留折弯来源；为 CNC 定义增加重复实例。导出 STEP 后读回为有效装配，共6个实体。PDF 详图映射到 CNC 两个实例和钣金件，孔尺寸与页面数量符合当前索引/详图分页规则。
- 在隔离项目库直接插入同一设计修订的已完成动力/静力记录，检查 `_same_version_analysis` 筛选并通过真实只读 PDF API。分析结果是为路径回归注入的测试数据；本项未重跑 Chrono 或 CalculiX，也不把测试记录当作工程结果。
- `sh scripts/test-backend.sh -q backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 16.71s**。完整 `make test` → **257 backend passed / 1 Starlette/httpx 弃用提醒 / 153.53s；18 solver checks / 0.036s；137 frontend passed / 5 files / 0.517s**。`make build` → TypeScript/Vite通过 / 1.36s，主 JS 993.55kB / gzip265.99kB，保留 >500kB 提醒。
- P7.4 保持 `[ ]`。仍需有来源的局部角度公差/GD&T字段及审签记录；复杂草图/扫掠/放样暂不生成局部 B-rep 标注。分析摘要路径的真实求解器输出组合尚未在本回归中重跑。

## 2026-10-21：P7.4 来源化局部公差与设计评审批准（进行中）

- 当前唯一 Project 结构增加 `drawing_annotations`，不改变 `schema_version: "1.0"` 或 `/api/v1`。线性（mm）、角度（°）和有限 GD&T 符号记录绑定当前 feature.parameter；几何公差还需引用其零件定义上的有效 datum ID。每条记录必填 source kind/reference；缺字段、单位与参数不匹配、过期参数/基准、重复目标标注均拒绝。新增/移除通过版本 CAS 保存新 Project 修订，不重建 CAD；仅编辑者可写。
- A3 PDF 新增局部公差/GD&T来源索引页。标注值以 ± 显示，位置、来源和基准 ID 按源记录输出。响应 `X-Drawing-Content-SHA256` 提供固定修订 PDF 内容摘要。批准端点要求调用者先下载 PDF，再明确确认并提交相同摘要和一般公差；服务端重新生成并校验摘要与同版 STEP 后，将登录用户名、时间、修订、PDF/STEP SHA、公差写入现有不可由 API 修改的 operation 记录。后续同内容导出才附批准页；换修订、公差、分析摘要或其他 PDF 内容不会复用批准。
- 批准页明确范围是设计评审，签署身份是登录账户和操作记录，不是数字签名或制造放行。来源由用户录入而未自动核对；GD&T 符号/参数/基准仅作来源索引，不识别真实 STEP 曲面、不创建 B-rep 尺寸引线、不验算几何公差。
- 后端回归覆盖 source/parameter 保存、CAD 不重建但 Project 与几何修订绑定、错误单位/重复目标/过期版本拒绝、来源索引续页、SHA 可重复生成、错误摘要拒绝、同人幂等批准、签署页输出、不同一般公差不匹配旧批准。`sh scripts/test-backend.sh -q backend/tests/test_drawing.py` → **8 passed / 1 Starlette 弃用提醒 / 26.06s**。前端 `cd frontend && npm test` → **139 passed / 5 files / 0.461s**；完整 `make test` → **259 backend passed / 1 Starlette/httpx 弃用提醒 / 171.03s；18 solver checks / 0.036s；139 frontend passed / 5 files / 0.461s**。`make build` → TypeScript/Vite通过 / 1.43s，JS 1002.24kB / gzip268.28kB，保留 >500kB 提醒。
- 用隔离项目生成13页A3批准样例 `.artifacts/pdf-qa/drawing-source-approval.pdf`；`pdfinfo` 确认纸张1190.88×841.68 pt、13页、221,950 bytes。渲染第12页来源索引和第13页批准记录复核文字、两组完整SHA、页码与布局。样例不进入源代码。
- P7.4 仍为 `[ ]`：local GD&T 属用户源记录，不形成完整标准特征控制框或几何验算；参数标注还没有唯一映射到 B-rep 子形状，导入 counterbore/复杂草图等真实局部几何详图未验收。保持方案/设计评审用途，不输出制造放行结论。

## 2026-10-21：P7.4 CNC 腔槽/沉孔 STEP 映射（进行中）

- 将可投影的参数标注限制在可证明唯一的当前 STEP 形状：shell/stock/sheet_blank 总体尺寸需唯一匹配同版 STEP 实体及唯一包围盒轴；导入 CNC pocket 的 `length`/`width` 要求实体通过体积/包围盒匹配，腔槽底面只有一个平面候选且高度、XY 范围和面积与特征参数相符。导入 CNC counterbore 的 `hole_diameter`、`counterbore_diameter` 和 `counterbore_depth` 分别匹配钻孔/沉孔圆柱面，核对半径、位置、轴向范围及圆柱面积。目标零件及其所有父级只允许平移；任何旋转祖先均拒绝映射。
- A3 实投影从最终 STEP 的 Face 生成，标有实例、特征 ID、同版 STEP SHA、公差来源、关联横/纵向尺寸及实算比例。合成 box/cutter STEP 导出再读回覆盖 pocket 底面、沉孔圆柱壁和由两段圆柱壁组成的总钻孔深度投影，重复特征拒绝映射；真实混合导入装配回归加入 pocket 与 counterbore，为两种特征添加尺寸公差后，两个 CNC 平移实例分别映射到自己的几何面，并通过完整 PDF API 和分页验收。方形腔槽、多个实体/面、重复 cutter，以及旋转祖先或其他不唯一情况只保留参数来源索引。
- 定向 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **14 passed / 1 Starlette/httpx 弃用提醒 / 46.13s**；覆盖真实多工艺 STEP 导入、重复 CNC 实例 pocket/counterbore 子形状和完整 PDF 输出。`git diff --check` 通过。完整 `make test` → **264 backend passed / 1 warning / 167.39s；18 solver checks / 0.035s；139 frontend passed / 5 files / 0.418s**。`make build` → TypeScript/Vite通过 / 1.30s，主 JS 1002.24kB、gzip 268.28kB，保留既有 >500kB 提醒。
- `.artifacts/pdf-qa/cnc-pocket-bottom.pdf` 是单页 A3（1190.88×841.68 pt、51,493 bytes）；`.artifacts/pdf-qa/cnc-counterbore-cylinder.pdf` 是单页 A3（1190.88×841.68 pt、54,530 bytes）；`.artifacts/pdf-qa/cnc-counterbore-depth.pdf` 是单页 A3（1190.88×841.68 pt、52,729 bytes）。三页均转成 PNG 并人工检查实际 B-rep 轮廓、尺寸箭头、来源、SHA/修订信息、比例与排版；PDF/PNG/STEP 均由忽略规则排除在 Git 之外。合成 STEP 用例不代表所有导入件拓扑、圆角或工艺细节都已验证。
- P7.4 保持 `[ ]`。复杂 sketch/sweep/loft、完整 GD&T 控制框和几何公差计算尚未实现/验收；局部 CNC 圆柱映射只验证当前 +Z、圆柱面唯一的受支持特征。歧义时继续只列来源索引。

## 2026-10-22：P7.4 CNC 圆形草图孔 STEP 映射（进行中）

- 为导入 CNC 零件的 `cut`/`hole` 单圆草图添加 `length` 映射。仅支持一个非 construction circle、XY 草图、实例与所有父级无旋转；将圆心、草图平面和切深按实例累计平移变换到最终装配坐标，并要求同版 STEP 中只有一个匹配的竖直圆柱壁，其半径、XY 位置、Z 端点和侧面积都与草图/特征参数一致。重复 cutter 或圆柱壁长度与 `feature.length` 不相等时只保留参数索引。
- A3 局部页从最终 STEP 圆柱壁生成侧投影，分别显示 `feature.length` 与 STEP 圆孔直径、公差来源、实例/特征 ID、修订和 STEP SHA。真实混合装配回归包含两个 CNC 平移实例、参数 pocket、counterbore 和圆形草图通孔；三类特征各自映射至两个实例的实体，共6张 STEP 局部页，并通过完整 PDF 导出及分页验收。
- 定向 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **14 passed / 1 Starlette/httpx 弃用提醒 / 49.19s**；`git diff --check` 通过。完整 `make test` → **264 backend passed / 1 warning / 170.49s；18 solver checks / 0.062s；139 frontend passed / 5 files / 0.409s**。`make build` → TypeScript/Vite通过 / 1.30s；JS 1002.24kB、gzip268.28kB，保留既有 >500kB 提醒。
- `.artifacts/pdf-qa/cnc-sketch-hole.pdf` 为单页 A3（1190.88×841.68 pt、51,017 bytes），已渲染检查孔壁侧投影、Ø2 直径标识、10 mm 长度箭头、来源、SHA/修订和比例。PDF/PNG/STEP 样件由忽略规则排除在 Git 之外。
- P7.4 保持 `[ ]`。当前只验证匹配最终圆柱壁的单圆 XY 草图孔；非圆轮廓、多轮廓、XZ/YZ 草图、旋转祖先、重复相同切削及完整 GD&T 几何验算尚未支持/验收。下一步研究四条直线闭合矩形 XY 草图切削的直壁唯一映射，拒绝圆角或其他无法唯一绑定的情况。

## 2026-10-22：P7.4 矩形草图切削 STEP 映射（进行中）

- 为 CNC `cut`/`hole` 的 feature.length 映射增加一类受限矩形轮廓：XY 草图无约束，恰有四条非 construction 直线，端点形成两个 X、两个 Y 坐标的四个角，四条线各自只连接相邻角组成的四条边。目标最终 STEP 必须含四个唯一的直壁面；逐面核对平面法向、XY 位置、轮廓边长、Z 起止和面面积，合并四个真实 STEP Face 作侧投影。
- 只有圆孔/矩形槽的草图 profile 和 feature.length 所描述的轴向壁长与同版 STEP 面完全吻合才出图。特征、草图经两个平移 CNC 实例复制后分别映射到两组实体；真实混合装配回归在 pocket、counterbore、圆孔之外新增矩形槽尺寸，共生成并验证8张局部 STEP 投影页及完整 PDF 分页。非矩形轮廓、圆角/多个轮廓、草图约束会改变求解实体、旋转祖先、重复 cutter 或切深不一致均只保留参数索引。
- 定向 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **14 passed / 1 Starlette/httpx 弃用提醒 / 52.51s**；`git diff --check` 通过。完整 `make test` → **264 backend passed / 1 warning / 173.18s；18 solver checks / 0.035s；139 frontend passed / 5 files / 0.450s**。`make build` → TypeScript/Vite通过 / 1.27s；JS 1002.24kB、gzip 268.28kB，保留既有 >500kB 提醒。
- `.artifacts/pdf-qa/cnc-sketch-rectangle.pdf` 为单页 A3（1190.88×841.68 pt、50,471 bytes），已渲染检查四直壁 STEP 投影、切削长度、横向宽度、来源、公差、SHA/修订和比例；样例由忽略规则排除在 Git 之外。
- P7.4 仍为 `[ ]`。目前没有从四边反推高度/宽度作为新公差目标；无约束矩形槽页仅直接标注 feature.length 和真实 STEP 截面宽度。下一步须为 profile 宽高加入明确的 sketch constraint 目标来源，并验证约束值与最终 STEP 唯一几何对应；不能唯一匹配继续只列索引。

## 2026-10-22：P7.4 草图约束来源及宽高公差投影（进行中）

- 当前 `DrawingAnnotation` 目标支持两种互斥引用：`feature_id + parameter` 或 `sketch_id + constraint_id`。没有新增 API 路径、schema 版本或兼容适配；同一单一 Project 直接保存目标。草图引用当前仅允许绑定一条线长约束，且 sketch 必须由唯一的 CNC `cut` 使用；重复同一目标返回 422，不创建新修订。草图目标只接受线性公差，不接受角度/GD&T datum。
- PDF 公差来源索引显示草图名、约束 ID、实体 ID 和名义尺寸。对四条直线构成、所有已存线长约束均与源线段长度一致的矩形 XY 草图，从 STEP 最终几何中匹配四个平面侧壁，并将宽度/高度约束分别投影到矩形 profile 的 X/Y 方向；两个平移 CNC 实例都得到独立页面。其他草图约束保留索引状态。
- 前端同一对话框现在可选“特征参数”或“CNC 草图线长度约束”；候选目标只从当前被一个 CNC cut 使用的矩形草图中列出。Project Zod 和 Pydantic 都验证唯一目标、当前 sketch/constraint 和线性单位。原有 feature.parameter 目标继续使用同一个对象与接口，不引入旧 API/第二模型。
- 定向 `sh scripts/test-backend.sh -q backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **14 passed / 1 Starlette/httpx 弃用提醒 / 52.80s**；重复约束目标回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 25.69s**。完整 `make test` → **264 backend passed / 1 warning / 174.72s；18 solver checks / 0.034s；140 frontend passed / 5 files / 0.408s**。`make build` → TypeScript/Vite通过 / 1.29s；JS 1006.26kB、gzip269.43kB，保留既有 >500kB 提醒；`git diff --check` 通过。
- `.artifacts/pdf-qa/cnc-sketch-constraint-rect-width.pdf` 与 `...-rect-height.pdf` 分别为单页 A3（1190.88×841.68 pt，52,282 / 51,368 bytes），均已渲染并复核约束目标、公差箭头方向、另一轴 STEP 尺寸、来源、SHA/修订和比例；PDF/PNG/STEP 均由忽略规则排除在 Git 之外。
- P7.4 保持 `[ ]`。草图约束映射当前只覆盖四直边矩形的 `length`；圆/弧半径、distance、其他轮廓、其他特征消费者和完整 GD&T 控制框/几何验算尚未实现/验收。下一步评估单圆 XY CNC 孔的半径约束，只有能够从最终 STEP 面绘制真实径向引线时才显示。

## 2026-10-22：P7.4 CNC 草图圆半径 STEP 径向引线（进行中）

- `DrawingAnnotation` 草图目标扩展到单圆 XY CNC `cut`/`hole` 的 `SketchConstraint.radius`。约束必须引用唯一非 construction circle；草图只能包含该圆上取值一致的半径约束；切削草图只能由一个 CNC 特征使用。半径约束允许改变源圆输入半径，但工程图只在最终 STEP 圆柱的半径、圆心 XY 位置、Z 起止和侧面积均与约束/特征吻合且候选面唯一时才映射。圆孔切深页也读取已验证的约束半径，因此求解后的 STEP 直径与尺寸比例保持一致。
- A3 标注页使用 STEP 圆柱俯视轮廓，在最终投影圆弧上绘制径向箭头和 `R` 半径值，不将半径目标替换成直径标注。真实混合装配集成回归将源圆半径 1 mm 求解到约束半径 1.5 mm，两个平移 CNC 实例均生成半径页；同孔切深、矩形约束页和其余特征页仍通过完整只读 PDF 导出及页数核对。回归还断言 PDF 页中的 `R1.5 ±0.1 mm` 注记带有箭头。
- 定向 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **13 passed / 1 Starlette/httpx 弃用提醒 / 30.30s**；真实多工艺 STEP 与完整 PDF `sh scripts/test-backend.sh -q backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 27.42s**。`cd frontend && npm test -- --run` → **141 passed / 5 files / 0.418s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.36s，主 JS 1007.21kB / gzip269.68kB，保留既有 >500kB 提醒。`git diff --check` 通过；本次未重跑完整 `make test`。
- `.artifacts/pdf-qa/cnc-sketch-radius.pdf` 为 1 页 A3（1190.88×841.68 pt，52,326 bytes），从最终 STEP 单圆柱投影生成；转为 PNG 后复核 R1.5 ±0.1 mm 径向箭头、圆弧落点、来源、公差、SHA/修订与排版。PDF、PNG、STEP 均在忽略的 `.artifacts/pdf-qa/`。
- P7.4 仍为 `[ ]`。目前只映射 XY 单圆 CNC 孔；旋转祖先、重复 cutter、不同位置/半径无法唯一匹配、弧半径、其他草图约束和完整 GD&T 几何验算未支持。不能匹配时仍只显示来源索引，不生成近似引线。下一步评估矩形 XY profile `SketchConstraint.distance` 的定位尺寸投影。

## 2026-10-22：P7.4 矩形草图定位间距 STEP 尺寸线（进行中）

- 草图公差目标现在也接受 CNC `cut` 所用矩形 XY profile 的 `SketchConstraint.distance`。只有约束两端都落在 profile 直线上、指定曲线位置之间的距离与约束值吻合，且方向严格水平或垂直时才候选投影。映射再次要求最终同版 STEP 的四个唯一侧壁与矩形坐标、边长、切削深度和实体范围完全匹配；实例层级只允许累计平移。斜向距离、无法满足的约束值或不能唯一对应实体的目标仅显示来源索引。
- PDF 用最终 STEP 侧壁的俯视投影，在约束两端点外延绘制双向尺寸箭头，注明 `constraint_id`、实体 ID、公差来源、实例、修订与 STEP SHA。混合装配集成回归在已有宽/高 length 约束矩形上增加两侧线段中点的 5 mm 定位距离；两个 CNC 实例均得到定位尺寸页，完整只读 PDF 的页数与来源索引通过。回归检查实际点坐标、`5 ±0.1 mm` 标签和箭头；负向单测确认 5×4 mm 矩形的对角 6.403… mm 约束不进入轴向尺寸投影。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **14 passed / 1 Starlette/httpx 弃用提醒 / 29.90s**；真实多工艺 STEP 与完整 PDF `sh scripts/test-backend.sh -q backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 27.71s**。`cd frontend && npm test -- --run` → **141 passed / 5 files / 0.538s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.21s，主 JS 1008.16kB / gzip270.03kB，保留既有 >500kB 提醒。`git diff --check` 通过；本次未重跑完整 `make test`。
- `.artifacts/pdf-qa/cnc-sketch-distance.pdf` 为 1 页 A3（1190.88×841.68 pt，50,148 bytes）。PNG 目视复核两条实测草图端点、尺寸界线、双向箭头、5 mm、公差、来源、STEP SHA/修订、比例和排版；样例 PDF/PNG/STEP 仅在忽略的 `.artifacts/pdf-qa/`。
- P7.4 仍为 `[ ]`。当前不支持斜向草图距离、旋转祖先、不同 profile 类型、圆弧半径或完整 GD&T 几何验算；不能证明唯一映射时只保留来源索引。下一步评估矩形 XY profile `SketchConstraint.angle` 的角度公差投影。

## 2026-10-22：P7.4 矩形草图夹角 STEP 内角弧（进行中）

- 草图公差目标支持唯一 CNC `cut` 使用的矩形 XY profile `SketchConstraint.angle`。仅接受共用一个端点的两条 profile 直线；有向角按当前 sketch solver 的方向约定校验，且草图全部 length/distance/angle 约束须可验证。映射到 STEP 前仍需四个侧壁唯一对应矩形边界、面积、切深和实例坐标。其他线对、弧、无法满足的角度和多轮廓目标不生成角弧。
- A3 页从已匹配的 STEP 矩形俯视轮廓出发，在共用 STEP 角点画内角弧与双箭头，并显示几何内角度数/用户给定角度公差。测试草图的有向约束为 −90°，输出几何内角为 90°；两个平移 CNC 实例分别映射，PDF 完整导出和页数校验通过。来源索引仍显示原始有向约束值，工程尺寸页显示物理内角。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **15 passed / 1 Starlette/httpx 弃用提醒 / 29.86s**；真实多工艺 STEP 与完整 PDF `sh scripts/test-backend.sh -q backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 26.70s**；`cd frontend && npm test -- --run` → **141 passed / 5 files / 0.528s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.28s，主 JS 1009.18kB / gzip270.35kB，保留既有 >500kB 提醒。`git diff --check` 通过；本次未重跑完整 `make test`。
- `.artifacts/pdf-qa/cnc-sketch-angle.pdf` 为 1 页 A3（1190.88×841.68 pt，50,198 bytes）。PNG 目视检查弧位于实际 STEP 矩形角点，双箭头、90° ±1°、来源、公差、STEP SHA/修订与比例均可辨识；样例文件仅在忽略的 `.artifacts/pdf-qa/`。
- P7.4 仍为 `[ ]`。目前只映射相邻直边的矩形内角；圆弧半径、多轮廓、旋转祖先、其他 profile 与完整 GD&T 几何验算未支持。下一步评估 XY CNC 草图弧半径是否能由唯一 STEP 圆柱面可靠映射。

## 2026-10-22：P7.4 CNC 草图圆弧半径 STEP 径向引线（进行中）

- `DrawingAnnotation` 草图半径目标现在支持 XY CNC `cut` 使用的单圆弧加弦线闭合轮廓。只接受一个 `SketchConstraint.radius` 和两条弧/弦 `coincident` 约束；约束值可改变源圆弧半径。由源三点确定圆心与有向扫角，在最终同版 STEP 中逐项验证圆柱面的半径、轴向、中心 XY、弧角对应面积、包围盒和切削 Z 范围；任何条件不符或候选面不唯一时保留来源索引，不画引线。
- 前端草图目标选择与 Pydantic/Zod Project 校验均覆盖该受限轮廓。工程图以 STEP 圆柱俯视投影绘制 R 半径引线，落点取圆弧中角的半径位置。真实混合工艺装配回归将源半径 2 mm 求解到约束半径 3 mm；两个平移 CNC 实例均生成唯一匹配页，完整 PDF 汇总为39页并校验标注来源/状态。
- 定向后端 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **16 passed / 1 Starlette/httpx 弃用提醒 / 31.20s**；真实多工艺 STEP、双 CNC 实例和完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-arc-radius backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 30.15s**。`cd frontend && npm test -- --run` → **141 passed / 5 files / 0.615s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.34s，主 JS 1010.81kB、gzip270.80kB，保留既有 >500kB 提醒；`git diff --check` 通过。本轮未重跑完整 `make test`。
- `.artifacts/pdf-qa/pytest-arc-radius/test_four_manufacturing_proces0/four-process-arc-radius.pdf`：39页 A3（1190.88×841.68 pt，329,008 bytes）。渲染并检查第31页，确认 STEP 半圆弧投影、落在弧中角的 `R3 ±0.1 mm` 箭头、公差来源、修订、STEP SHA 和比例。输出样例与 PNG 均在忽略目录。
- P7.4 继续保持 `[ ]`。支持范围不包含弧/弦以外实体、额外草图约束、旋转祖先、重复切削或完整 GD&T 几何验算；不能唯一匹配 STEP 圆柱时仍只列参数来源，不说明该用户公差已被验证为制造要求。

## 2026-10-22：P7.4 CNC 草图圆弧角 STEP 扫角标注（进行中）

- 同一 XY 单圆弧加弦 CNC `cut` 现在可将 `SketchConstraint.arc_angle` 设为线性单位类型中的角度公差目标（±°）。圆心、半径、端点和扫角从当前 sketch solver 重建的闭合线框读取，避免用未求解输入点猜测中心；若轮廓约束超过最多一个 radius、一个 arc_angle 和两个端点 coincident，或闭合求解失败，保留来源索引。
- 只有求解弧与唯一 STEP 圆柱面的半径、中心 XY、扫角对应面积、弧包围盒和切削 Z 范围全部吻合时生成俯视局部页。图面在弧内绘制同心角度弧、端点延长线、箭头和物理扫角；索引正确显示 `圆弧角 120°`。真实混合装配将源半径2 mm约束到3 mm，并约束扫角120°；两份平移 CNC 实例各唯一映射，完整 PDF 共41页。
- 定向后端 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **16 passed / 1 Starlette/httpx 弃用提醒 / 31.47s**；真实多工艺 STEP、双 CNC 实例、圆弧半径/角度来源索引和完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-arc-angle-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 32.20s**。`cd frontend && npm test -- --run` → **141 passed / 5 files / 0.522s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.21s，主 JS 1011.37kB、gzip270.96kB，保留既有 >500kB 提醒；`git diff --check` 通过。本轮未重跑完整 `make test`。
- `.artifacts/pdf-qa/pytest-arc-angle-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf`：41页 A3（1190.88×841.68 pt，335,133 bytes）。渲染第33页并目视复核 STEP 圆弧、120° ±1° 内部角弧、两端箭头与延长线、来源、公差、修订及 STEP SHA；文本索引验证两个实例均状态为“已唯一映射”，角度行显示 `圆弧角 120 °`。输出样例与 PNG 在忽略目录。
- P7.4 继续保持 `[ ]`。当前扫角标注限 XY 单弧加弦 profile；其他 profile、旋转祖先、重复切削和完整 GD&T 几何验算仍未覆盖，未知目标不画近似角度标注。

## 2026-10-22：P7.4 矩形草图 orientation STEP 方向角（进行中）

- 草图公差目标支持唯一 CNC `cut` 使用的矩形 XY profile `SketchConstraint.orientation`。约束角必须和草图直线的有向角（局部 +X 为零）一致；矩形四条直壁通过现有 STEP 唯一匹配后，A3 俯视页从线起点画基准方向角弧，注记 constraint ID、±°、来源、修订和 STEP SHA。方向值与线方向不一致、矩形/STEP 匹配失败时只保留来源索引。
- 后端 Project/Pydantic、前端 Zod 和标注对话框均校验角度单位并只列当前支持的矩形草图目标。真实混合装配集成回归在有向 top line 上设置180°方向约束，两个平移 CNC 实例都唯一映射；PDF 来源索引显示“方向角 180 °”。
- 定向单测 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py::test_rectangle_orientation_requires_the_directed_line_angle` → **1 passed / 1 Starlette/httpx 弃用提醒 / 2.11s**；绘图后端全量 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **17 passed / 1 warning / 32.45s**；真实 STEP、双实例和 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-orientation-final-2 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 33.80s**。`cd frontend && npm test -- --run` → **141 passed / 5 files / 0.613s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.46s，主 JS 1012.30kB、gzip271.21kB，保留既有 >500kB 提醒；`git diff --check` 通过。本轮未重跑完整 `make test`。前端 Project 校验还覆盖方向 0° 可接受、错向或 ±360° 目标不允许作为 STEP 方向角标注。
- `.artifacts/pdf-qa/pytest-orientation-final-2/test_four_manufacturing_proces0/four-process-arc-radius.pdf`：43页 A3（1190.88×841.68 pt，340,657 bytes）。渲染第31页，检查矩形 STEP profile、180° ±1° 半圆方向弧、边界/箭头、公差来源、修订和 SHA；完整 PDF 文本核对两个实例都报告唯一映射。
- P7.4 仍保持 `[ ]`。方向角投影目前限轴对齐矩形且目标角与有向直线相符；斜放 profile、旋转祖先、其他 profile 和完整 GD&T 几何验算未完成。

## 2026-10-22：P7.4 CNC 草图约束绕 Z 轴 90° 实例 STEP 映射（进行中）

- 同版 STEP 投影现在会组合零件实例及祖先的平移和绕局部 Z 轴整数 90° 旋转。只有全部姿态可映射、最终实体和局部 STEP 子形状唯一时，草图约束尺寸才生成投影；旋转实例上的 pocket/counterbore/草图切削长度等 feature 参数尺寸继续只列来源索引，非整数 Z 旋转、X/Y 倾斜也只列索引。矩形 profile 仍要求草图局部坐标轴对齐。
- 绘图单测覆盖两级祖先的旋转/平移组合、点坐标变换，并拒绝 45° 与 X 轴倾斜。真实多工艺装配回归将第二 CNC 实例改为绕 Z 轴旋转 90°；圆孔半径、矩形宽高/间距/夹角/方向角、单弧加弦切口半径/扫角均在两个实例上唯一匹配 STEP，共16个局部投影。旋转实例上的 pocket、counterbore、圆孔/矩形切削长度明确回退为参数索引。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 29.97s**。真实混合装配与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rotation-90-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 30.71s**。完整 `make test` 与前端测试/构建本轮未重跑；此次无前端代码变更。
- `.artifacts/pdf-qa/pytest-rotation-90-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为35页 A3（1190.88×841.68 pt，321,732 bytes）。`pdftotext -layout` 验证两个实例的支持目标均为“已唯一映射”，旋转实例的 pocket/counterbore/切削长度为“仅参数索引”；渲染并目视检查旋转副本方向角第24页、圆弧半径第26页、圆弧角第28页，轮廓姿态、尺寸弧/引线、标注值和页脚来源/SHA可辨。PDF、STEP和渲染 PNG 留在忽略的 `.artifacts/pdf-qa/`。
- P7.4 仍为 `[ ]`。当前限定整数 90° Z 旋转；任意角旋转、倾斜实例、旋转实例上的特征参数局部映射、其他草图 profile/复杂多轮廓和完整 GD&T 几何验算仍未实现或验收。下一步评估 45° XY 草图实例的最终 STEP 唯一映射，尤其是斜向线长尺寸。

## 2026-10-22：P7.4 CNC XY 草图任意 Z 轴旋转 STEP 映射（进行中）

- 实例位姿投影扩展到绕局部 Z 轴任意角度；按根到叶组合父级旋转和平移。非 Z 轴倾斜或无效 quaternion 继续拒绝投影。矩形轮廓的输入 profile 仍须在草图局部坐标轴对齐；旋转后斜向的线长/定位尺寸从变换后的实际端点绘制，圆心、圆弧起始方向、方向角弧、直壁面法向和全局 profile 包围盒均使用同一累计变换。
- 实例变换单测通过 90° 父级 +45° 子级复合为135°，校验世界点，并拒绝 X 轴倾斜。真实混合装配回归将 CNC 副本设为45° Z旋转；宽/高线长、定位距离、相邻直边角度、方向角、圆孔半径、D形切口半径/扫角均在同版 STEP 唯一匹配，斜向尺寸端点长度分别为4/5 mm。任一所属实例不可映射的共享 feature parameter 注释仍整项回退索引，因此 pocket/counterbore/孔和矩形切削长度没有生成一侧独立页面。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 33.93s**。真实混合装配与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rotation-45 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 34.68s**。完整 `make test` 与前端测试/构建本轮未重跑；本轮仅改后端和文档。
- `.artifacts/pdf-qa/pytest-rotation-45/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为35页 A3（1190.88×841.68 pt，322,561 bytes）。`pdftotext -layout` 核验尺寸索引和各映射状态；渲染并目视检查旋转副本的宽度斜向尺寸（第16页）、高度斜向尺寸（第18页）、定位距离（第20页）、方向角（第24页）、圆弧半径（第26页）和圆弧角（第28页）。标注随 STEP 轮廓旋转，公差和来源/SHA页脚清晰。PDF、STEP和PNG均在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`。任意纯 Z 轴旋转已验45°样例；倾斜姿态、旋转实例的特征参数映射、其他 profile、复杂多轮廓与完整 GD&T 几何验算仍未实现/验收。下一步评估旋转实例的 CNC counterbore/pocket 参数尺寸，并保持共享目标全体 owner 唯一匹配的要求。

## 2026-10-22：P7.4 旋转 CNC pocket/counterbore 局部 STEP 尺寸（进行中）

- 导入 STEP 制造实例的同版 `geometry.parts[].local_bbox` 现在保存来源 B-rep 的局部边界，供工程图按特征参数还原零件局部加工坐标。来源 bbox 缺失时不生成 pocket/counterbore 投影。后端 `GeometryPart` 与前端 Zod 几何契约同步保留该字段；Project/API 仍是唯一 schema 1.0。
- pocket 底面长/宽先在局部坐标计算圆角矩形包围区域、面面积和尺寸端点，再按实例/祖先的纯 Z 轴旋转与平移变换，核对最终 STEP 平面面法向、世界坐标边界、Z 高度和面积。斜放视图沿变换后的实际端点标注。counterbore 孔/沉孔圆柱中心从来源局部 bbox 计算并变换；半径、圆柱面世界包围盒、轴向跨度和侧面积必须匹配。共享特征标注只有所有所属实例都通过时才生成页面。
- 绘图回归包含非零局部原点的 pocket 90° 旋转和 counterbore 45° 旋转；分别核对端点尺寸8/10 mm、孔/沉孔径与深度、STEP 面唯一状态。真实混合工艺 STEP 装配的 CNC 副本绕 Z 轴45°，原实例与副本的 pocket 长度/counterbore 深度都唯一映射，共增加4张局部页面；其他仍不支持的草图切削 `feature.length` 仍按整项索引回退。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 32.08s**；真实混合装配和完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-feature-dim-rotation backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 33.01s**；来源局部 bbox 的层级导入 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_step_import.py::test_import_preserves_step_tree_geometry_name_and_original_file` → **1 passed / 1 warning / 2.77s**。前端 `cd frontend && npm test -- --run` → **142 passed / 5 files / 0.488s**；`cd frontend && npm run build` → TypeScript/Vite通过 / 1.36s，JS 1012.33kB、gzip271.22kB，保留既有 >500kB 提醒。
- `.artifacts/pdf-qa/pytest-feature-dim-rotation/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为39页 A3（1190.88×841.68 pt，333,551 bytes）。`pdftotext -layout` 验证 pocket/counterbore 两实例状态均为“已唯一映射 2 个同版 STEP 子形状”；渲染并检查旋转副本 pocket 长度第14页和沉孔深度第16页，箭头/尺寸值、STEP 轮廓、SHA/修订及页脚来源清楚。
- P7.4 保持 `[ ]`。倾斜姿态、旋转实例上的圆孔/矩形草图切削 `feature.length`、其他 profile/复杂多轮廓、GD&T几何验算仍未完成。下一步评估任意 Z 轴旋转下圆孔与矩形切槽的 feature.length 局部 B-rep 投影。

## 2026-10-22：P7.4 旋转 CNC 单圆/矩形草图切削长度（进行中）

- CNC XY 单圆孔和四直线矩形切槽的 feature `length` 标注现在可覆盖任意纯 Z 轴实例/祖先旋转。先在最终 STEP 中匹配圆柱壁或四个矩形直壁，再将匹配子形状逆变换回零件局部侧视方向投影，使视图中的切削长度/圆径或槽宽保持真实；不匹配的 profile 继续回退到参数索引。
- 真实多工艺装配副本绕 Z 轴45°，同版 STEP 局部映射总数增加为24页目标投影。两个 CNC 实例的单圆孔 `feature.length` 均显示10 mm/Ø3 mm，矩形槽 feature `length` 均显示10 mm/4 mm；两个实例的 pocket、counterbore、草图 radius/distance/angle/orientation/arc radius/arc angle 也保持唯一映射。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 31.38s**；真实混合 STEP 与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rotated-sketch-length-2 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 33.34s**。本次只改后端绘图/断言及文档，前端测试和构建沿用上一接续点验证。
- `.artifacts/pdf-qa/pytest-rotated-sketch-length-2/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为43页 A3（1190.88×841.68 pt，341,978 bytes）；`pdftotext -layout` 核对两个实例的 feature length 都是“已唯一映射 2 个同版 STEP 子形状”，并渲染目视检查旋转副本圆孔长度第18页和矩形槽长度第22页的侧投影、10 mm标注、孔径/槽宽、修订和 STEP SHA。
- P7.4 保持 `[ ]`。单弧加弦 D 形切口 feature `length` 仍不能合并匹配圆柱弧壁与弦线直壁；其他 profile、倾斜实例和完整 GD&T 几何验算仍未完成。下一步评估 D 形切口的复合 STEP 侧投影。

## 2026-10-22：P7.4 CNC D 形切口 feature.length STEP 映射（进行中）

- CNC XY 草图只含一个圆弧和一条弦线、两个端点重合约束，且尺寸约束仅为至多一个 `radius` 和一个 `arc_angle` 时，才尝试映射 `feature.length`。求解器最终圆弧的 STEP 圆柱壁与弦线 STEP 平面分别按半径/位置、端点包围盒、切削轴向范围和面积唯一匹配；两者组成真实侧投影，任一目标不唯一则保留参数索引。
- 最终 STEP 匹配先使用层级实例平移/纯 Z 轴旋转后的弧端点和圆心；局部页将匹配的弧壁/弦壁逆变换至零件侧视方向。标注切深取 `feature.length`，横向宽度取求解后弧的实际包围宽度。
- 真实多工艺 STEP 回归中的两个 CNC 实例（含一个绕 Z 轴45°旋转副本）均将 D 形切口唯一映射，生成两页 `10 ±0.1 mm` 长度和 `1.96795 mm` STEP 切削宽度投影。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 31.41s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-d-profile-length-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 32.49s**。`git diff --check` 随本轮文档复核运行。
- `.artifacts/pdf-qa/pytest-d-profile-length-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为46页 A3（1190.88×841.68 pt，348,658 bytes）；`pdftotext` 确认两个实例的映射状态、长度、公差和实际 STEP 宽度；渲染并目视检查第33/34页的轮廓、10 mm 长度标注、宽度标注、修订号及 STEP SHA。
- P7.4 保持 `[ ]`。此功能仅覆盖受限 XY 单弧加弦切口；其他 profile、倾斜实例、方形 pocket、旋转实例上的其他特征尺寸、复杂多轮廓和完整 GD&T 几何验算仍未完成。下一步评估方形 pocket 底面尺寸的唯一 STEP 映射及重复目标失败回退。

## 2026-10-22：P7.4 CNC 方形 pocket 底面长宽 STEP 映射（进行中）

- 去掉 pocket 长宽相等时无条件拒绝底面映射的分支。仍要求最终 STEP 平面与参数计算的变换后包围盒、底面位置、实际圆角面积唯一匹配；长/宽尺寸端点按零件局部 X/Y 轴分别变换，因此正方形的两个等值尺寸仍保留各自来源方向。
- 单测用非零来源原点、8×8 mm 方形 pocket 和45°父级旋转验证底面唯一映射、两个方向均为8 mm及投影页生成；重复同一 pocket 的方形目标仍返回参数索引。真实混合工艺验收使用圆角半径2 mm的8×8 pocket，在两个 CNC 实例（含45°旋转副本）上分别唯一映射 length/width，共4张局部 STEP 投影页。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 35.70s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-square-pocket-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 34.17s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-square-pocket-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为48页 A3（1190.88×841.68 pt，354,040 bytes）；文本确认两个实例的 pocket length/width 均为“已唯一映射 2 个同版 STEP 子形状”且标注 `8 ±0.1 mm`。渲染并目视检查第13–16页，确认根实例水平/垂直标注和旋转副本两条斜向标注与圆角方形轮廓相符，修订及 STEP SHA 可读。
- P7.4 保持 `[ ]`。此项只扩展 pocket 长宽相等的底面尺寸；`corner_radius` 特征标注、倾斜实例、未支持 profile/复杂多轮廓和完整 GD&T 几何验算尚未覆盖。下一步评估 CNC pocket `corner_radius` 与最终 STEP 圆柱角壁的唯一映射。

## 2026-10-22：P7.4 CNC pocket 圆角半径 STEP 映射（进行中）

- 为 CNC pocket 的正值 `corner_radius` 增加 STEP 投影。四个来源局部角圆心经实例变换后，须分别唯一匹配同一零件的竖向圆柱面；逐面核对半径、圆心、切削 Z 跨度和四分之一圆柱面面积，并唯一匹配同一 pocket 底面轮廓。匹配失败、重复 pocket 或缺少 `local_bbox` 时只列参数来源索引。
- 从匹配的 pocket 底面外边线生成完整顶视轮廓，以其中一个已匹配圆柱壁的真实弧边建立 R 引线。修复半径页坐标范围按单个圆角裁剪轮廓的问题；图面范围现在包含全部 STEP 路径。旋转副本的弧心与引线点使用变换后的世界坐标。
- 真实混合装配的8×8 mm、圆角半径2 mm pocket 在两个 CNC 实例（其中一个绕 Z 轴45°）上均映射；集成回归检查两个 `R2 ±0.1 mm` 页面都含完整轮廓、引线箭头且轴范围包住所有 STEP 投影路径。重复 pocket 角半径仍回退为参数索引。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **18 passed / 1 Starlette/httpx 弃用提醒 / 32.98s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-pocket-radius-acceptance backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 32.67s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-pocket-radius-acceptance/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为50页 A3（1190.88×841.68 pt，360,334 bytes）；`pdftotext` 核实两个实例均显示 `R2 ±0.1 mm` 和同版 STEP SHA；渲染目视检查第17/18页，完整圆角方形轮廓、半径引线、修订号及来源均清楚。
- P7.4 保持 `[ ]`。当前半径映射限 CNC pocket 圆角；其他参数圆角、倾斜实例、旋转实例上的其他特征尺寸、未支持 profile/复杂多轮廓和完整 GD&T 几何验算仍未覆盖。下一步评估导入 CNC 件 `stock.length`/`width` 在纯 Z 轴旋转实例上的局部尺寸投影。

## 2026-10-22：P7.4 单闭合 XY 直线多边形 CNC 切削长度 STEP 映射（进行中）

- 对非圆、非矩形的 CNC `cut`/`hole` `feature.length`，新增一个受限 profile：XY 草图的非 construction 轮廓含至少3条直线且没有草图约束；solver 必须输出唯一闭合 wire，且 wire 的每条边都必须对应同版 STEP 中唯一的平面侧壁。逐面校验法向、XY 边界、切削 Z 范围和“边长×切深”面积；任一侧壁不唯一即保留参数索引。实例/祖先纯 Z 轴旋转后按变换端点匹配，并逆变换到局部 YZ 视图。不同 sketch ID 的相同轮廓若会认领同一组 STEP 侧壁，全部回退到来源索引。
- 真实混合装配加入单三角轮廓（边长6、6、约8.485 mm、切深10 mm），原 CNC 件和45°旋转副本均映射到3个 STEP 直壁；各生成一张 `10 ±0.1 mm` 切削长度页，STEP 的局部侧视投影宽度为 `6 mm`。特征页面继续使用真实侧壁投影，不从参数草图绘制假几何。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **19 passed / 1 Starlette/httpx 弃用提醒 / 32.35s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-polygon-profile-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 38.21s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-polygon-profile-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为52页 A3（1190.88×841.68 pt，365,232 bytes）；`pdftotext` 确认原件/旋转副本的 `10 ±0.1 mm` 与 `STEP 切削宽度 6 mm`；目视检查第39/40页，轮廓投影、尺寸、公差、修订号及 STEP SHA 可读。
- P7.4 保持 `[ ]`。当前仅支持无约束、单闭合、纯直线 XY profile；圆弧/多轮廓、倾斜实例、其他旋转特征参数和完整 GD&T 几何验算仍未覆盖。下一步评估两直线、两半圆弧组成的 XY 胶囊槽 profile，并要求 solver 最终轮廓和 STEP 圆柱弧壁/直壁逐项唯一匹配。


## 2026-10-22：P7.4 XY 胶囊槽切削长度 STEP 映射（进行中）

- 新增无约束单闭合 XY 胶囊槽映射：仅接受两条直线和两个等半径半圆弧；solver 必须输出唯一闭合 wire。两弧分别按圆心、半径、扫角对应面积、变换后包围盒和切深唯一匹配 STEP 圆柱面；两条直线则通过端点、方向、面积和切深匹配唯一 STEP 平面。只有四个侧壁都不同且唯一时生成局部侧投影；倾斜姿态、约束轮廓、重复目标或任一侧壁不唯一均只列参数索引。
- 单测用真实 B-rep 胶囊槽检查两圆柱壁、两平面壁、`10 ±0.1 mm` 切深和 `4 mm` STEP 局部宽度；不同 sketch ID 复用同一轮廓时回退索引。混合 STEP 集成测试在两个 CNC 实例（一个绕 Z 轴45°）中增加胶囊槽，并断言其他标注仍唯一、完整 PDF 页数和内容正确。测试切槽位置避开原 pocket、沉孔及其他轮廓，避免相交切削改变其 STEP 壁面。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **20 passed / 1 Starlette/httpx 弃用提醒 / 30.38s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-capsule-slot-final-2 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 40.10s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-capsule-slot-final-2/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 为54页 A3（1190.88×841.68 pt，373,660 bytes）。`pdftotext -layout` 核对胶囊槽两实例的 `10 ±0.1 mm` 和 `STEP 切削宽度 4 mm`；渲染目视检查第41/42页，侧投影、公差、修订号、STEP SHA 和排版清楚。PDF/PNG/STEP 仅位于忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`。胶囊槽仅支持无约束 XY 两半圆两直线、局部侧投影；含约束的非矩形 profile、多轮廓、倾斜实例和完整 GD&T 几何验算仍未完成。下一步评估含尺寸约束的单闭合 XY 直线多边形切削：要求 solver 最终 wire 逐边唯一匹配 STEP 平面侧壁，并按求解后轮廓回退重复目标。


## 2026-10-22：P7.4 受约束 XY 多边形切削长度 STEP 映射（进行中）

- 直线多边形 `feature.length` 不再要求草图无约束；始终从 solver 的唯一闭合 wire 取最终边，逐边匹配唯一 STEP 平面侧壁的法向、XY 包围范围、切深和面积。轮廓重复检测也对两份 sketch 分别运行 solver，并比较按边类型/几何端点规范化后的最终轮廓；不同 sketch ID 但同一求解后形状会回退到参数索引。
- 单测通过长度约束将三角形来源底边从6 mm改到7 mm，再以 solver 最终 wire 建立测试 B-rep，确认切削长度投影唯一并确认不同 ID 的重复目标仅列索引。真实混合装配回归也把三角切口底边约束到7 mm，CAD worker/STEP/PDF 全链路中两个 CNC 实例（含45°副本）均生成 `10 ±0.1 mm` 切深与 `6 mm` 局部宽度投影；约束 schedule 输出7 mm，其他 D/profile/pocket/capsule 映射仍通过。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **20 passed / 1 Starlette/httpx 弃用提醒 / 30.14s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-constrained-polygon backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 40.44s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-constrained-polygon/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 为54页 A3（1190.88×841.68 pt，373,298 bytes）。文本检查第39/40页的两 CNC 三角切口 `10 ±0.1 mm`/`STEP 切削宽度 6 mm`，第50页列出约束底边7 mm；渲染目视检查第39/40页，两页投影框、尺寸/宽度、公差、修订号和 STEP SHA 清楚。PDF/PNG/STEP 均在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`。多边形尺寸约束只通过最终闭合 wire 和 STEP 侧壁核验；胶囊槽当前仍不接受约束。下一步评估约束胶囊槽，半圆/直边与 STEP 圆柱/平面侧壁必须逐项唯一匹配。


## 2026-10-22：P7.4 受约束 XY 胶囊槽切削长度 STEP 映射（进行中）

- 胶囊槽 `feature.length` 映射现在接受 solver 可满足的 profile 约束；B-rep 仍必须由两个等半径半圆弧面和两条相对直壁唯一组成，四个面分别按弧/直线几何、方向、边界、切削深度和面积匹配最终 STEP。当前回归覆盖两条半径约束、直边长度约束和四个端点重合约束；任何约束造成的最终轮廓不再是胶囊或任一 STEP 面不唯一时仍回退索引。
- 单测检查真实 B-rep 四侧壁和不同 sketch ID 的重复求解后轮廓索引回退。真实混合装配集成在胶囊槽加入半径/长度/重合约束，两个 CNC 实例（含45°副本）依旧唯一映射，原有口袋、沉孔、多边形和 D 形尺寸页均通过。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **20 passed / 1 Starlette/httpx 弃用提醒 / 30.49s**；真实混合装配与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-constrained-capsule backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 40.21s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-constrained-capsule/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 共54页 A3（1190.88×841.68 pt，374,085 bytes）；文本核对两个胶囊槽实例均有 `10 ±0.1 mm`、`STEP 切削宽度 4 mm`，约束索引含长度2 mm与两项R2 mm。已渲染目视复核第41/42页轮廓框、切深、宽度、公差、修订及 STEP SHA。PDF/PNG/STEP 均在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`。槽投影只证明最终 STEP 局部侧壁尺寸，不把约束来源本身作为尺寸引线；下一步评估多边形直线边 `SketchConstraint.length` 的来源实体识别和 STEP 方向尺寸线。


## 2026-10-23：P7.4 约束多边形单边 length 的 STEP 方向尺寸线（进行中）

- 新增带约束 XY 纯直线多边形边长公差投影。只接受非 construction 直线轮廓边；solver 必须给出唯一闭合 wire，全部边都唯一匹配 STEP 平面侧壁；被注释边的 solver 实际长度还须在该轮廓中唯一出现。尺寸页只投影匹配侧壁，并逆变换到零件局部姿态，使实际边长和切深分别落在正确的尺寸轴；不同边等长、重复多边形、姿态/面映射失败均只列来源索引。
- `Project` 校验允许 CNC `cut` 的非 construction 直线多边形长度约束公差目标。真实集成样例把三角底边从来源6 mm约束到7 mm；两个 CNC 实例（含45°副本）都从 STEP 唯一识别目标侧壁，生成 `7 ±0.1 mm` 边长和10 mm切深尺寸页。等边三角形单边长测试因三条 STEP 壁同长而回退索引；不同 sketch ID 的重复轮廓仍整项回退。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **21 passed / 1 Starlette/httpx 弃用提醒 / 30.15s**；真实混合装配与 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-polygon-edge-length-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 40.68s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-polygon-edge-length-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 为56页 A3（1190.88×841.68 pt，379,118 bytes）；文本确认两个实例均显示 `7 ±0.1 mm` 与 `STEP 切削深度 10 mm`，第52页约束索引显示7 mm。已渲染目视检查第41/42页，尺寸方向、箭头、公差、修订号及 STEP SHA 清楚。PDF/PNG/STEP 仅在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`。当前只覆盖轮廓内边长唯一的多边形线长约束。下一步评估非矩形多边形 `SketchConstraint.angle`：两条约束边 STEP 平面和共用顶点/内角都唯一时才画角弧，否则只保留约束索引。


## 2026-10-23：P7.4 多边形 angle 约束的 STEP 角弧（进行中）

- 为单闭合 XY 纯直线多边形增加有限 `SketchConstraint.angle` 投影：仅当两条约束源线的端点在 solver 最终闭合 wire 中各自唯一对应一条边、所有边对应 STEP 唯一平面侧壁、共享角点在 STEP 投影中仍唯一且有向角约束可验证时生成内角弧。受约束边端点一旦被 solver 移动而不能维持源 ID/端点对应，整项仅列索引。重复切削轮廓也回退索引。
- 单元测试用 XY 直角三角切口匹配三面 STEP 直壁和90°角弧，检查 `90° ±1°` 标签；真实混合装配测试加入位于其他加工区之外的独立三角轮廓，根 CNC 件和45°副本均生成角度页。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **22 passed / 1 Starlette/httpx 弃用提醒 / 30.48s**；真实混合装配/PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-polygon-angle-rerun backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 45.40s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-polygon-angle-rerun/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 为59页 A3（1190.88×841.68 pt，385,957 bytes）；文本核对两个多边形角度页为 `90° ±1°`，第54页来源索引保留有向约束 `-90°`。渲染目视检查第43/44页，完整轮廓、共用角点角弧/箭头、公差、修订和 STEP SHA 清楚。PDF/PNG/STEP 仅在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`。多边形 angle 当前要求源线端点保留到 solver 最终边；约束移动端点时回退索引。下一步评估 solver 能否稳定返回 solved edge/entity ID 映射，再覆盖已移动端点的 angle/length 来源目标。

## 2026-10-23：P7.4 多边形求解实体映射与移动端点尺寸（进行中）

- `solve_sketch(..., return_entity_edges=True)` 将求解后的每条边按 Sketch `entity_id` 返回。多边形单边 `length` 从约束实体 ID 取最终边，验证求解长度和唯一 STEP 侧壁；其他边等长时也由实体 ID 消歧。多边形 `angle` 从两条最终边计算有向角和共享点，STEP 两平面侧壁必须各自唯一，且共享点在切削深度两端均形成唯一顶点。尺寸点/角弧按已求解几何而不是源端点定位。
- STEP 侧投影若因屏幕基向量选择把切深/边长轴交换，则旋转二维路径使标注方向与 `STEP 切削深度`/边长文字一致。只有直线多边形、单闭合轮廓和纯局部 Z 轴姿态进入此映射；不能唯一匹配时回退到参数索引。
- 定向回归覆盖受约束后从6 mm移至7 mm的边和等长三角形边。`sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **22 passed / 1 Starlette/httpx 弃用提醒 / 30.35s**；混合装配与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-polygon-solved-identity-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 45.88s**。
- `.artifacts/pdf-qa/pytest-polygon-solved-identity-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为61页 A3（1190.88×841.68 pt，391,396 bytes）。`pdftotext` 检查根件和45°副本的 `90° ±1°`、`7 ±0.1 mm` 及 `STEP 切削深度 10 mm`；渲染并目视检查第43–46页，角弧落在共享顶点，双实例侧壁尺寸标注清楚。PDF/PNG/STEP 仅保存在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`；本轮未运行完整 `make test`。下一步评估多边形 `SketchConstraint.distance` 是否可按 solver 实体 ID 与 `positions` 稳定映射到最终 STEP 投影。

## 2026-10-23：P7.4 多边形 `SketchConstraint.distance` 定位尺寸（进行中）

- Project 校验允许唯一 CNC cut 使用的单闭合 XY 直线多边形 distance 标注。PDF 使用约束 entity ID 与 `positions` 在 solver 最终边上取两个点，验证点距等于约束值；所有 STEP 平面侧壁各自唯一时生成俯视尺寸线。相同多边形被不同草图重复引用时回退到参数索引。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **22 passed / 1 Starlette/httpx 弃用提醒 / 30.87s**；真实混合装配与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-polygon-distance backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 47.29s**。
- `.artifacts/pdf-qa/pytest-polygon-distance/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 为63页 A3（1190.88×841.68 pt，395,739 bytes）。`pdftotext` 可读到45°副本的 `4.5 mm` 距离行；渲染目视检查第43–48页，根件与45°副本的角弧、侧壁边长和两点距离标注清楚。PDF/PNG/STEP 仅在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`；本轮未运行完整 `make test`。下一步评估多边形 `SketchConstraint.orientation` 是否可按 solver 实体 ID 匹配有向 STEP 侧壁。

## 2026-10-23：P7.4 多边形 `SketchConstraint.orientation` 方向角（进行中）

- Project 校验允许唯一 CNC cut 使用的单闭合 XY 直线多边形 orientation 标注。绘图使用约束 entity ID 取得 solver 最终线段，校验有向角与约束一致，再将方向角弧投影到唯一匹配的 STEP 侧壁。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **22 passed / 1 Starlette/httpx 弃用提醒 / 30.70s**；真实混合装配与完整 PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-polygon-orientation-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 47.65s**。
- `.artifacts/pdf-qa/pytest-polygon-orientation-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 为65页 A3（1190.88×841.68 pt，401,587 bytes）。第49/50页文本和渲染显示根件与45°副本的 `30° ±1°` 方向角弧；目视检查第43–50页，既有角弧、边长、两点距离和新增方向角均清楚。PDF/PNG/STEP 仅在忽略的 `.artifacts/pdf-qa/`。
- P7.4 保持 `[ ]`；本轮未运行完整 `make test`。下一步检查多个闭合 XY 轮廓 wire 的实体 ID 到最终 STEP 侧壁对应关系。

## 2026-10-23：P7.4 多个闭合 XY 直线轮廓的 CNC cut STEP 映射（进行中）

- 单个 CNC cut 支持一个或多个互不重叠、不嵌套的闭合 XY 直线多边形 wire。CadQuery 为每个 wire 建立有效有限面积 face，检查任意两面交叠面积；交叠或嵌套时整个项目修订失败。通过后每个 wire 单独拉伸并组成 cutter compound，真实 B-rep 切削仍经现有实体/体积与 STEP 回读校验。
- 工程图使用 solver 返回的 entity ID 映射跨 wire 的最终边，再逐一匹配 STEP 侧壁。约束多边形 angle、length、distance、orientation 和 feature.length 在同一多轮廓草图中均由真实集成样例覆盖；另一独立 wire 同时出现在真实切削及侧投影中。重复轮廓共享 STEP 壁时回退来源索引。多 wire 圆弧/混合曲线、非 XY 轮廓及其他 feature 类型仍未覆盖。
- 定向回归：sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **22 passed，1 warning，31.05s**；sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py → **13 passed，1 warning，43.31s**；多轮廓负例与真实 STEP/PDF 集成：sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py::test_multi_polygon_cut_rejects_nested_or_overlapping_wires backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **3 passed，1 warning，53.15s**。唯一 warning 为 Starlette/httpx 测试客户端弃用提醒；git diff --check 通过。
- .artifacts/pdf-qa/pytest-polygon-multiwire-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共67页 A3（1190.88×841.68 pt，407,025 bytes）。PDF提取确认根件与45°副本均包含多边形 angle/length/distance/orientation 约束页及 multiwire feature.length；第43–52页已渲染目视检查，轮廓、标注、公差、修订号和STEP摘要可读。PDF/PNG/STEP均仅存于忽略的 .artifacts/pdf-qa/。
- P7.4 保持 **[ ]**；本轮未运行完整 make test、未验证圆弧/混合曲线多 wire、非 XY 多 wire 或其他切削类型。隔离测试未修改 .local-data/，未启动服务、Podman VM 或后台任务。下一步评估多 wire 含圆弧/混合曲线时的真实 CAD 切削与 STEP 唯一映射。

### 多轮廓切削的逐轮廓材料相交校验

- 复核发现：若 compound cutter 中一个 wire 完全位于毛坯外、另一个 wire 有效，现有整项总体积变化检查会把部分无效轮廓当成成功。现在在根件和导入 STEP 零件的切除入口分别检查 compound 中每个 cutter solid 与当前目标 B-rep 的交集体积；任一 wire 完全不移除目标材料就拒绝整个修订，不留下部分草图/特征版本。
- 负例覆盖根件的嵌套、面积重叠和完全落在毛坯外，以及导入 STEP CNC 件中一个轮廓有效、另一个完全落在实体外；真实双轮廓 CNC 件仍在完整集成流程通过。
- sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py backend/tests/test_step_import.py::test_declared_units_override_assumption_and_imported_parts_accept_real_cut_features backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **16 passed，1 Starlette/httpx 弃用提醒，94.25s**。绘图回归 sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **22 passed，1 warning，31.05s**；git diff --check 通过。
- 多轮廓完整 PDF 及目视检查证据见本节上方记录：67页 A3，第43–52页视觉检查。完整 make test 未运行；多 wire 圆弧/混合曲线与非 XY 仍未支持，P7.4 保持 [ ]。

### 多 wire 曲线轮廓安全拒绝

- 检查了现有 STEP 投影路径：通用多轮廓 entity-ID matcher 只接受直线侧壁；圆弧投影依赖圆心、半径、扫角/面面积和轴向范围唯一匹配圆柱，D 形与胶囊槽匹配器又各自限定单轮廓。没有这些逐 wire 匹配证据前，继续拒绝多 wire 曲线可避免 STEP 切削已改变、工程图却没有可靠尺寸投影。
- 增加 API 回归：solver 确认双圆 sketch 有两个闭合 wires，但 CNC cut 返回 geometry_failure 且项目修订保持不变。
- sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py::test_multiwire_cut_rejects_curved_profiles_without_step_mapping → **1 passed，1 Starlette/httpx 弃用提醒，5.46s**。这项只验证 fail-closed 边界，没有开放曲线多 wire。
- 下一步仅在能为每个 wire 唯一匹配 STEP 平面/圆柱侧壁并有真实多实例 PDF 回归后再开放曲线多 wire；此前接受范围保持为互不重叠、不嵌套且每个 cutter 实际切入材料的 XY 直线多边形。

## 2026-10-23：P7.4 多闭合 XY 圆轮廓的 STEP 圆柱映射（进行中）

- 在上文多线轮廓支持的基础上，单个 CNC cut 现接受多个互不重叠、不嵌套的完整 XY 圆 wire。CAD 按 wire 分别建面、拉伸并检查每个 cutter 与当前目标实体相交；混合圆/直线和弧/弦 wire 仍拒绝。工程图通过 solver entity ID 找到每个整圆 edge，再以圆心、半径、完整扫角、STEP 圆柱面面积和轴向包围盒唯一匹配侧壁，并将多个柱面作为同一 feature.length 投影。
- 真实混合 STEP 集成加入双圆切削，两个 CNC 实例（原件与绕 Z 轴45°副本）均映射两条 STEP 圆柱侧壁。PDF 页面显示切深10 mm和轮廓总体跨度9 mm。原先用于验证曲线拒绝的双圆负例已改为混合圆/多边形 wire 拒绝回归，单纯多圆 wire 现在走真实 CAD/PDF 成功路径。
- sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-multi-circle backend/tests/test_sketch_features.py backend/tests/test_step_import.py::test_declared_units_override_assumption_and_imported_parts_accept_real_cut_features backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **17 passed，1 Starlette/httpx 弃用提醒，101.20s**。git diff --check 通过。
- .artifacts/pdf-qa/pytest-multi-circle/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共69页 A3（1190.88×841.68 pt，415,474 bytes）；PDF文本确认第53/54页显示根件/45°副本的10 ±0.1 mm与STEP切削宽度9 mm；已渲染目视检查，双圆投影、尺寸、公差、修订与STEP摘要清楚。
- P7.4 保持 **[ ]**。混合圆/直线、多 wire 圆弧/弦线、非 XY 多 wire 和其他特征消费者仍未支持；完整 make test 未运行。下一步评估同一 cut 中完整圆 wire 与直线多边形 wire 的混合投影。

## 2026-10-23：P7.4 同一 CNC cut 混合多wire STEP 映射（进行中）

- 单个 XY CNC cut 可将多个闭合 wire 混合组合；当前实体类型为 line、three-point arc 和 full circle。CAD 对每个 wire 独立生成 cutter compound，并在目标 B-rep 上检查每个轮廓均实际移除材料；wire 间面积重叠/嵌套仍拒绝整项修订。
- 工程图通过 solver 返回的 source entity ID 找到所属 wire edge。直线逐边匹配唯一 STEP 平面壁；完整圆及圆弧分别按 STEP 圆柱面圆心、半径、扫角、轴向包围盒及面积唯一匹配。新增真实 CNC cut 混合两个圆、一个三角直线轮廓和一个 D 形弧/弦 wire；根件与45°旋转副本都生成同版 feature.length 投影，页面显示10 mm切深、18 mm总轮廓跨度。混合轮廓含多个圆弧与直线的曲线交点、其它曲线类型及局部弧约束公差还未扩展。
- sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-mixed-multiwire backend/tests/test_sketch_features.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **16 passed，1 Starlette/httpx 弃用提醒，101.11s**；sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **22 passed，1 warning，31.15s**；git diff --check通过。
- .artifacts/pdf-qa/pytest-mixed-multiwire/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共69页 A3（1190.88×841.68 pt，419,118 bytes）；第53/54页 PDF文本确认根件与45°副本均显示切深10 mm、STEP宽18 mm；已渲染目视检查，两页多wire侧壁轮廓、公差、修订和STEP摘要可读。
- P7.4 保持 **[ ]**。完整make test未运行；PDF/STEP/PNG只在忽略目录.artifacts/pdf-qa/，隔离测试未修改.local-data/。下一步验证多wire中的半径/arc_angle来源目标与最终圆柱面的entity-ID唯一绑定。

## 2026-10-23：P7.4 混合多wire的弧与直线公差投影（进行中）

- 草图契约现在允许一个混合多wire cut 中的圆弧按自身 entity ID 绑定唯一 chord；仅该弧的 radius/arc_angle、两项尺寸至多各一项、恰好两个弧-弦端点 coincident 约束可作为目标，其它wire自己的约束不参与该弧目标校验。solver 最终弧的半径/扫角需符合目标，最终STEP圆柱面仍按圆心、半径、扫角/面积和轴向范围唯一匹配。
- 同一混合 sketch 的直线长度也可按目标 entity ID 唯一匹配一段 STEP 平面壁。集成样例的多wire包含两个完整圆、约束后的3 mm三角底边和约束后的 R2/180°弧/弦；CAD真切削、根件/45°副本 STEP 投影和 PDF schedule 均绑定同一修订。其它直线 target 不会因为草图里含有弧 wire 就被拒绝。
- sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py → **15 passed，1 Starlette/httpx 弃用提醒，50.83s**；sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **23 passed，1 warning，36.87s**；混合 STEP/PDF 集成 sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-mixed-wire-line-length backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **1 passed，1 warning，66.87s**。warning为Starlette/httpx测试客户端弃用提醒；git diff --check通过。
- .artifacts/pdf-qa/pytest-mixed-wire-line-length/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共76页 A3（1190.88×841.68 pt，437,889 bytes）；文本核对根件/45°副本的 R2 ±0.1 mm、180° ±1°、直壁3 ±0.1 mm与多wire总切深10 mm，渲染目检第55–60页，标注和摘要清楚。
- P7.4 保持 [ ]；mixed-wire 直线 distance/angle/orientation、多wire共享顶点唯一性、非 XY 姿态、其他 feature 消费者、完整 GD&T 验算和完整 make test 未完成/未运行。下一步扩展 mixed-wire 的直线实体约束定位/角度/方向引线。

## 2026-10-23：P7.4 混合多wire的直线 orientation STEP 投影（进行中）

- 混合 wire 草图的直线 orientation 目标可按 line entity ID 取得 solver 最终边，并验证其有向角与约束一致；所有 profile wires 的最终 STEP 侧壁唯一后才画方向角弧。方向角页显示同一草图的完整 wire 轮廓，按实例世界坐标选用正确投影比例；若轮廓投影退化、共享壁不唯一或混合几何不能匹配则回退来源索引。
- 真实 STEP/PDF 样例在含两个圆、一个三角形、一个受约束 D 形弧/弦的 mixed-wire 中增加 triangle-bottom 的0° orientation。根 CNC 件与45°副本都唯一映射，PDF第61/62页列出0° ±1°，同时保留 R2半径、180°扫角、3 mm直边和整个混合切口投影。
- sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-mixed-wire-orientation-final-5 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **1 passed，1 Starlette/httpx 弃用提醒，63.75s**；sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **23 passed，1 warning，34.12s**；git diff --check通过。
- .artifacts/pdf-qa/pytest-mixed-wire-orientation-final-5/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共78页 A3（1190.88×841.68 pt，446,641 bytes）；文本确认第61/62页0° ±1°及同版STEP SHA，渲染目视检查通过，页内完整圆、D形、三角 wire 均可见，方向角、公差、修订号和摘要清楚。
- P7.4 保持 [ ]；混合wire distance/angle、非 XY、多实例其它姿态、其他 feature 消费者、完整 GD&T 验算和完整 make test 尚未完成/运行。下一步评估 mixed-wire 的 distance/angle。

## 2026-10-23：P7.4 混合多wire的直线 distance/angle STEP 投影（进行中）

- 混合 sketch 中的 distance 目标按两个 line entity ID 和 positions 从 solver 最终边取点，先验证点距等于约束值，再唯一匹配对应 STEP 平面壁；angle 目标同样按两个 line ID 获取最终边，验证有向约束角与共享顶点，再要求两个 STEP 侧壁在切削深度起止端都包含同一唯一顶点。实例层级旋转按变换后的投影几何校验。
- 集成样例在混合两个圆、三角形及 D 形弧/弦的 sketch 中增加 distance=1.67705 mm 和有向角 -116.565°（纸面内角63.4349°）。根件与45°副本均映射唯一，真实 STEP PDF 第63/64页有定位间距、第65/66页在共用角点画内角弧。
- sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-mixed-wire-distance-angle-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **1 passed，1 Starlette/httpx 弃用提醒，64.92s**；sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **23 passed，1 warning，33.02s**；git diff --check通过。
- .artifacts/pdf-qa/pytest-mixed-wire-distance-angle-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共82页 A3（1190.88×841.68 pt，456,248 bytes），文本确认根件与45°副本的1.67705 mm、63.4349°、STEP SHA和修订；第63–66页渲染目视检查通过。
- P7.4 保持 [ ]；mixed-wire full circle radius、其它曲线、非 XY、其它特征消费者及完整GD&T仍待验收；完整make test未运行。下一步评估完整圆 wire 的 radius 公差到STEP圆柱面的唯一映射。

## 2026-10-23：P7.4 混合多wire full-circle radius STEP 引线（进行中）

- CNC cut 混合多wire中的完整圆 radius 标注现在按 circle entity ID 取 solver edge，验证半径约束与完整圆周一致，再以 STEP 圆柱圆心、半径、轴向范围和面面积唯一匹配；圆柱面引用回到准确圆心，径向引线落在该圆轮廓上。其它圆/弧 wire 的约束不会被误当成当前目标。
- 真实 mixed-wire sketch 包含两个完整圆、直线三角、D形弧/弦；只注释其中一个圆的半径。根件与45°副本在最终 STEP/PDF 均显示各自 R1.5 ±0.1 mm；旧的单圆 CNC 孔半径 annotation 也在同一回归继续唯一通过。重复圆 profile 会先由 canonical profile signature 检出并回退索引。
- sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py → **15 passed，1 warning，50.83s**；sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py → **23 passed，1 warning，33.13s**；真实集成 sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-multiwire-circle-radius-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision → **1 passed，1 Starlette/httpx 弃用提醒，66.35s**。git diff --check通过。
- .artifacts/pdf-qa/pytest-multiwire-circle-radius-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf 共85页 A3（1190.88×841.68 pt，465,157 bytes），文本确认两个实例均有R1.5 ±0.1 mm；渲染目视检查第57/58页，引线目标与圆边重合且 STEP SHA/修订清楚。
- P7.4 保持 [ ]；同半径多圆的目标 ID 消歧、非 XY 姿态、其他 feature 消费者及完整 GD&T 仍未完成，完整make test未运行。下一步验证相同半径多个圆的 annotation entity ID 不会认领错误圆柱壁。

## 2026-10-23：P7.4 同半径多圆的 entity-ID 半径映射（进行中）

- 同一混合 CNC cut 内的 left-circle/right-circle 均为半径1.5 mm，分别添加 radius annotation。集成断言按完整装配实例树变换两圆心，并逐实例核对 `radius_geometry` 和真实 STEP 圆柱面的轴线中心；根件及45°副本的两条标注均只落在各自 circle entity ID 对应的圆柱壁。
- 首次回归暴露测试辅助代码只保留 CNC 实例、漏掉导入装配父节点，导致预期世界坐标无法计算；改用完整实例树后重跑通过。生产映射此前未失败。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-multiwire-circle-id-final backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed，1 Starlette/httpx 弃用提醒，67.21s**；`git diff --check` 通过。
- `.artifacts/pdf-qa/pytest-multiwire-circle-id-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 共87页 A3（1190.88×841.68 pt，471,089 bytes）；文本确认第57–60页的左/右圆与根件/45°副本分别标注 R1.5 ±0.1 mm，四页渲染目检通过，箭头均指向圆边，修订号及 STEP SHA 清楚。
- P7.4 保持 `[ ]`；倾斜实例、其它曲线类型、其它 feature 消费者和完整 GD&T 几何验算仍未完成，完整 `make test` 未运行。下一步评估倾斜实例中 CNC 圆/线目标的实际 STEP 投影视向与唯一匹配；不支持的姿态继续只列来源索引。

## 2026-10-23：P7.4 倾斜实例的混合圆半径正投影（进行中）

- 混合 XY CNC cut 的完整圆 radius 目标现在可在任意实例四元数下映射：按层级组合实例位姿，将 solver 圆心和局部切削轴变换到世界坐标；最终 STEP 圆柱须同时满足目标半径、平行轴线、圆心轴线距离、侧壁面积和两个端圆的轴向范围，只有唯一面才生成标注。工程图沿变换后的圆柱轴投影，并将圆心/径向引线变换到同一正投影视图；其它倾斜草图标注仍回退来源索引。
- 绘图测试以两个同半径圆的 STEP CNC 实体建立根件与绕(1,1,0)轴倾斜30°副本，核对同一 circle entity ID 分别落在两个实例的正确圆柱面，并绘制根件俯视及倾斜副本沿轴视图；两张 PNG 目视检查通过，R1.5 ±0.1 mm 引线均接触目标圆边。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-circle-axis-final backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **25 passed，1 Starlette/httpx 弃用提醒，98.49s**；最新绘图套件 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-tilted-axis-final2 backend/tests/test_drawing.py` → **24 passed，1 warning，34.21s**；`git diff --check` 通过。
- 混合 STEP/PDF 回归文件 `.artifacts/pdf-qa/pytest-tilted-circle-axis-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 共87页 A3（1190.88×841.68 pt，470,776 bytes）；第57–60页的同半径左右圆在根件与45° Z 轴副本均正确显示，中心与 STEP 圆柱已由测试逐项核对。倾斜实例的单件正投影视图保存在 `.artifacts/pdf-qa/pytest-drawing-tilted-axis-final2/test_tilted_multiwire_circle_r0/`。
- P7.4 保持 `[ ]`；倾斜实例的线/弧尺寸、其它曲线类型、其它 feature 消费者和完整 GD&T 几何验算仍未完成，完整 `make test` 未运行。下一步验证倾斜实例的 mixed-wire line entity-ID length 是否能唯一映射 STEP 平面侧壁并沿草图法向生成尺寸视图。

## 2026-10-23：P7.4 倾斜实例的 mixed-wire line length 投影（进行中）

- 倾斜 XY 多wire的直线 `length` 约束按 solver entity ID 取得最终边，变换边端点和切深端点后查找 STEP 平面侧壁；目标面须同时通过法向、面积和四个 B-rep 顶点唯一性检查。绘图轮廓直接从此 STEP 面的四个顶点投影到切深/边长基底，避免把世界轴包围盒尺寸误标为目标尺寸；不唯一或轮廓合并时仅列索引。
- 真实 CadQuery/OCC B-rep 测试以两个完整圆和三角多边形组成混合 CNC cut，给左右同半径圆及三角底边长度添加标注，包含根件和绕 `(1,1,0)` 轴倾斜30°的副本。两实例的 circle radius 和 line length 均唯一映射；底边 STEP 平面面积为50 mm²，两个投影都显示 10 ±0.1 mm 及5 mm切深。根件与倾斜副本 PNG 已目检，尺寸线和标签方向与矩形视图一致。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-line-final backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **25 passed，1 Starlette/httpx 弃用提醒，99.90s**；`git diff --check` 通过。
- 联合回归 PDF `.artifacts/pdf-qa/pytest-tilted-line-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 共87页 A3（1190.88×841.68 pt，471,009 bytes）；第57–60页两同半径圆在根件和45°副本均按 entity ID 映射。倾斜圆/线绘图 PNG 保存在 `.artifacts/pdf-qa/pytest-tilted-line-final/test_tilted_multiwire_circle_a0/`。
- P7.4 保持 `[ ]`；倾斜实例的 line `distance`/`angle`、含弧 wire orientation/弧半径/角度、其它曲线类型、其它 feature 消费者和完整 GD&T 几何验算尚未完成，完整 `make test` 未运行。下一步评估倾斜实例的 line `orientation`，只在有向 STEP 侧壁与局部视图都唯一时画标注。

## 2026-10-23：P7.4 倾斜实例的 mixed-wire line orientation 投影（进行中）

- 倾斜 XY 多wire的 `orientation` 仅接受所有轮廓实体均为直线的草图。按 solver entity ID 映射每条线，逐面验证四顶点 STEP 侧壁唯一；再将这些 STEP 顶点投影到变换后的局部 X/Y 轴，角弧从该局部视图的 X 轴起画。曲线 wire 或任一侧壁不唯一时回退到来源索引。
- 真实 CadQuery/OCC B-rep 回归用两个直线三角 wire 建立根件及绕 `(1,1,0)` 轴倾斜30°副本，目标边方向为30°。两实例均唯一映射；PNG 显示完整两个轮廓和 `30° ±1°` 方向角弧，渲染目检通过。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-orientation-final backend/tests/test_drawing.py backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **26 passed，1 Starlette/httpx 弃用提醒，99.67s**；`git diff --check` 通过。
- 联合回归 PDF `.artifacts/pdf-qa/pytest-tilted-orientation-final/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 共87页 A3（1190.88×841.68 pt，470,742 bytes）。倾斜方向视图 PNG 保存在 `.artifacts/pdf-qa/pytest-tilted-orientation-final/test_tilted_multiwire_orientat0/`。
- P7.4 保持 `[ ]`；倾斜实例 line `distance`/`angle`、含弧草图、其它曲线类型、其它 feature 消费者和完整 GD&T 几何验算尚未完成，完整 `make test` 未运行。下一步评估倾斜实例的 `SketchConstraint.distance`，核验两个 entity ID/positions 点与各自 STEP 侧壁后再投影。

## 2026-10-26：P7.4 倾斜 mixed-wire 定位距离与夹角 STEP 投影（进行中）

- 倾斜 XY 多wire的 `distance` 按两个 line entity ID 获取 solver 最终定向边，使用与 solver 一致的 `positions`（默认第一实体终点到第二实体起点），重新核实距离。两个实际 STEP 平面壁分别通过法向、面积、四顶点唯一匹配，再以完整父子实例位姿逆变换至局部 XY；测点加草图 origin，与真实侧壁在同一坐标系出图。
- 倾斜多wire `angle` 复用同一逐壁匹配，在求解后的两直边共用顶点、有向约束角匹配且 STEP 两侧壁在切深起止端共享对应顶点时生成局部内角弧；保留原约束来源，例如源值 -90°、图中包含角90°。正反切削都按真实切深核实，未增 API/Project 结构、前端字段、兼容格式或依赖。
- 真实 CadQuery/OCC 样例由三角直线 wire、完整圆、半圆/弦组成。长度和方向约束将原始三角变为7/6 mm直边并旋转30°，明确验证标注测点/角点取求解结果；根件和父级绕(1,1,0)轴30°、子级绕Z轴20°的副本均从导出 STEP 回读。两个目标侧壁面积30/35 mm²，局部投影端点范围与 solver 一致。覆盖非端点 positions、默认 positions、偏移 origin、reverse，以及后续圆柱切削破坏副本侧壁时 distance/angle 整项回退；共线定位的零高投影保留索引。
- 初始距离验收：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-distance-20261026 backend/tests/test_drawing.py -k 'tilted_mixedwire_distance or tilted_distance_collinear'` → **3 passed / 25 deselected / 1 Starlette-httpx 弃用提醒 / 5.31s**。
- 距离/夹角联合验收：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-distance-angle-20261026 backend/tests/test_drawing.py -k 'tilted_mixedwire_distance_and_angle or tilted_distance_collinear'` → **3 passed / 25 deselected / 1 warning / 7.55s**；`make build` → TypeScript/Vite通过（1.53s），JS 1,012.33 kB / gzip 271.22 kB，保留 >500kB bundle 提醒。
- `.artifacts/pdf-qa/pytest-tilted-distance-angle-20261026/test_tilted_mixedwire_distance0/` 与 `...distance1/` 各含根件/倾斜副本的 distance/angle 四张单页 PDF，共8页A3（1190.88×841.68 pt，合计442,744 bytes）。用 Poppler 110dpi 渲染后逐页目检通过：2.30489/9.21954 ±0.1 mm定位尺寸和90° ±1°内角弧均连接真实目标轮廓，页内修订v1及 STEP SHA 清楚，无标注裁切或重叠。
- P7.4 保持 `[ ]`；倾斜含弧草图 orientation/弧 radius/arc_angle、其它曲线类型、其它 feature 消费者、复杂 sweep/loft 局部映射及完整 GD&T 几何验算尚未完成。侧壁被 Boolean 合并/切碎、无法唯一匹配或定位视图退化时有意只列来源索引。下一步评估倾斜 mixed-wire 的 arc entity-ID radius 与真实 STEP 圆柱侧壁/局部视图对应。
- 全量验收：`PYTEST_ADDOPTS='--basetemp=.artifacts/pdf-qa/pytest-full-20261026' make test` → **283 backend passed / 1 Starlette-httpx 弃用提醒 / 234.87s；18 solver baseline tests OK / 0.035s；142 frontend passed / 5 files / 450ms**。后端经 `scripts/test-backend.sh` 隔离默认项目库；全套覆盖真实四工艺STEP/PDF集成、现有账号权限、契约和版本一致性。日志 `.artifacts/test-suite-20261026.log`，构建日志 `.artifacts/build-20261026.log`；全套样件保留在 `.artifacts/pdf-qa/pytest-full-20261026/`。`git diff --check`通过。
- 数据与运行状态：原 `.local-data/` 保持未修改；测试脚本使用隔离项目库。倾斜定位/角度实现未增加 API/Project 字段或新依赖；扫描了所有 `build_geometry` 生成零件和 STEP 导入零件的 feature mapping 调用路径。

## 2026-10-26：P7.4 局部坐标恢复、来源索引与 STEP 完整性回归（进行中）

- 修复生成实例倾斜后同版 STEP 逆变换未绕来源几何包围盒最小点的问题：`geometry.parts[].local_bbox` 现在对参数化生成件和导入 STEP 零件都保存本地边界；绘图通过 `_part_instance_location` 对生成实例使用包围盒枢轴位姿、对导入 STEP 实例继续使用层级位姿。生成件缺 local_bbox 或嵌套 generated instance 未覆盖时仍保守回退来源索引。
- 根因追踪发现 CAD 构建最终零件来源时，对由导入 STEP 定义创建的 generated part 只赋 `PartDefinition.source_feature_ids`，漏掉了该 definition 上目标实体的 sweep/loft 等 feature IDs。修正为组合基础 definition source IDs 与其 targeted feature IDs；`geometry.parts[].feature_ids` 与工程图 feature owner 查找保持同版一致。没有更改 aggregate 布尔几何逻辑或篡改 CAD 结果。
- `backend/tests/test_drawing_sources.py` 创建真实 STEP 派生零件并实际执行 sweep、loft，确认 CAD 体积变化、STEP 两实体回读与版本体积一致；对应详图归属到“下壳”，使用最终 STEP 局部投影，参数与草图约束完整进入 schedule，PDF 页数与来源记录一致。`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-source-owner-fix3-20261026 backend/tests/test_drawing_sources.py` → **2 passed，1 Starlette/httpx 弃用提醒，30.11s**。
- 定向终验：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-regression-final-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_integrity.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py` → **39 passed，1 warning，114.90s**。覆盖本地坐标、有限 GD&T 索引、同版 PDF/STEP B-rep 不一致拒绝、sweep/loft、工程图。倾斜 mixed-wire 弧端到端子样本来自 `test_tilted_mixedwire_distance_and_angle_use_solved_points_and_reject_missing_wall`：radius PDF 渲染 `.artifacts/pdf-qa/pytest-final-tree-20261026b/test_tilted_mixedwire_distance0/arc-radius-cnc-tilted-render.png`，可见弧壁轮廓、`R2 ±0.1 mm` 唯一引线与局部视图；arc-angle PDF 渲染在同目录 `arc-angle-cnc-tilted-render.png`，显示真实弧轮廓与 `180° ±1°` 弧角。`pdftotext` 核验 SHA、修订 v1、公差与来源标签。此为倾斜弧已支持目标的 2 页实测，不等于长文本/全组合 PDF 终验。
- 全套验收：在目标定义 feature-owner 修正后再次运行 `PYTEST_ADDOPTS='--basetemp=.artifacts/pdf-qa/pytest-final-tree-20261026b' make test` → **294 backend passed，1 Starlette/httpx 弃用提醒，323.42s；18 solver baseline tests OK，0.039s；142 frontend passed / 5 files / 534ms**。`git diff --check`通过。`make build` 在此最终树通过（TypeScript/Vite 1.50s，bundle 1,012.33 kB / gzip 271.22 kB，保留 >500 kB 警告）；长文本和组合 PDF 尚未重新渲染目检。
- P7.4 保持 `[ ]`：倾斜混合弧 radius/arc_angle 的两个实例分别沿同版 STEP 面匹配并生成局部尺寸视图；Poppler 渲染目检确认 R2 ±0.1 mm 引线接触目标圆弧壁，180° ±1° 角弧贴合真实圆弧，SHA/修订/来源说明可读。含弧 orientation、cut.length、倾斜 pocket/counterbore、旋转总体尺寸、缺壁/无唯一实例回退及组合 PDF 目检仍未完成。下一步继续含弧 orientation 的安全回退验收，不将剩余 P7.4 需求视为通过。

## 2026-10-26：P7.4 倾斜含弧 orientation 来源索引回退验收（进行中）

- 新增真实 CadQuery/OCC 样例：两个 XY wire（直线三角形与圆弧/弦）切入同一毛坯，目标直边方向角随零件绕 `(1,1,0)` 倾斜30°；导出并重新读入最终 STEP 后，倾斜方向角没有生成局部尺寸，`_drawing_annotation_rows` 保留明确的“仅参数索引”状态。
- 同一样例覆盖 feature `cut.length`：根件与倾斜副本均唯一映射到 STEP 混合侧壁；两张标注图页分别输出到 `.artifacts/pdf-qa/pytest-tilted-mixed-cut-length-20261026/test_tilted_mixedwire_orientat0/cnc-root.png` 和 `cnc-tilted.png`，目检确认修订、同版 STEP SHA、5 ±0.1 mm 切深及8 mm切削宽度清楚。对倾斜副本在三角边界打孔后，STEP 侧壁被切分，整项 `cut.length` 回退为来源索引，没有仅保留根件尺寸。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-mixed-cut-length-20261026 backend/tests/test_drawing.py -k tilted_mixedwire_orientation_with_arc_keeps_source_index` → **1 passed / 29 deselected / 1 Starlette-httpx 弃用提醒 / 3.34s**；最终 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-after-tilted-cut-length-20261026 backend/tests/test_drawing.py` → **30 passed / 1 warning / 51.15s**。
- 此项没有修改生产代码或生成完整 PDF；图页复用正式尺寸页绘制逻辑并由测试渲染。下一步验收 CNC pocket/counterbore 在非 Z 轴倾斜实例的最终 STEP 映射与保守回退。测试脚本隔离项目库，`.local-data/` 未修改。

## 2026-10-26：P7.4 倾斜 CNC 局部尺寸、旋转总体尺寸与 PDF 索引换行（进行中）

- 倾斜尺寸统一先用实例完整位姿将同版 STEP 实体逆变换到来源局部坐标，再按既有 `local_bbox` 和精确 B-rep 面匹配 pocket、counterbore、stock 尺寸。新增 `is_overall` 局部姿态入口，使倾斜 stock 长/宽/高以局部尺寸映射；正方形实例长宽相同无法唯一选轴时二项保留来源索引。
- 真实 OCP 几何及 STEP 回归覆盖：圆角半径2 mm的 pocket 长/宽和四圆柱角壁、倾斜 CNC counterbore 的孔径/沉孔径/沉孔深度/总深度、缺 `local_bbox` 后全部回退；单一 feature 带根件与倾斜副本时四工艺 cut.length 已逐实例映射，倾斜副本破坏侧壁后整项回退。倾斜 pocket `R2 ±0.1 mm` 与 counterbore `12 ±0.1 mm` 图页已目检。
- 新增 `_drawing_schedule_pages` 按列宽换行完整实体/约束 ID，并依内容行数分页和设置行高。长 ID 与标签不会裁切，行数/页数计数与最终 schedule 一致。原 100 页四工艺 PDF 重新输出为101页 A3（601,598 bytes）；使用 `pdftotext` 检查索引覆盖1–209项及32条标注来源，用 Poppler逐页目检第87–94页和101页，确认曲线尺寸、参数长表、长 ID 换行、分页页码、来源索引清晰，没有文字裁切或表格重叠。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-cnc-features-20261026 backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **2 passed / 1 Starlette-httpx 弃用提醒 / 3.68s**；旋转尺寸及换行分页断言加入 `backend/tests/test_drawing.py`。`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-source-schedule-wrap-20261026 backend/tests/test_drawing_sources.py` → **2 passed / 18.12s**；四工艺真实 STEP/PDF 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-schedule-wrap-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 71.13s**；最终完整 drawing 套件 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-final-schedule-wrap-20261026 backend/tests/test_drawing.py` → **32 passed / 1 warning / 46.74s**。
- 这次只改后端绘图和其验收代码，无前端/API schema 变化；测试脚本隔离项目库，`.local-data/` 未修改。P7.4 仍未完成：其它姿态/实体组合和退化路径要继续逐项验收。
- 最终全量 `PYTEST_ADDOPTS='--basetemp=.artifacts/pdf-qa/pytest-make-test-final-20261026' make test` → **297 backend passed / 1 Starlette-httpx 弃用提醒 / 284.59s；18 solver tests OK / 0.033s；142 frontend passed / 5 files / 433ms**。完整 PDF 检查页码和渲染见本节记录。

## 2026-10-26：P7.4 倾斜 line/arc mixed-wire 方向角投影

- 倾斜 XY cut 的方向角投影此前只允许 profile 全为直线。现在 local-projection 准入包含 line/arc wire；仍复用 `_sketch_polygon_orientation_faces` 和 `_sketch_multiwire_cut_faces`，每条线以最终 STEP 平面壁面积/顶点匹配，每段圆弧以半径、扫角、中心、轴向范围匹配 STEP 圆柱面。只有完整多wire的所有目标面均唯一时生成方向角页。
- 真实 CadQuery/OCP 样例含受约束30°三角 wire 与半圆/弦 wire，分别建立根件及绕 `(1,1,0)` 倾斜30°副本，导出/读回 STEP 后两个实例均映射方向角。故意用圆柱在三角底边中点切断侧壁后，两实例方向角整体回退来源索引。根件和倾斜件页各保存 `.png` 与 `.pdf`；两份单页 A3 PDF 分别 51,208 和 51,859 bytes，Poppler 渲染目检显示完整三角与圆弧轮廓、30°方向角，未裁切/重叠。
- 定向验收：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-arc-orientation-20261026 backend/tests/test_drawing.py -k tilted_mixedwire_orientation_maps_arc_walls_and_rejects_missing_wall` → **1 passed / 31 deselected / 1 Starlette-httpx 弃用提醒 / 3.56s**。
- 回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-tilted-curved-orientation-20261026 backend/tests/test_drawing.py` → **32 passed / 1 warning / 49.80s**；四工艺 STEP/PDF 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-tilted-curved-orientation-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 69.33s**；`git diff --check`通过。
- 没有更改 schema/API，也未触碰 `.local-data/`。单圆完整 wire 仍不纳入 tilted orientation；因为完整圆没有线方向，该方向角目标目前保守回退。P7.4 仍保持 `[ ]`，其余倾斜特征、复杂 STEP局部详图及更多无唯一实例边界需继续验收。

## 2026-10-26：P7.4 倾斜完整圆 mixed-wire 方向角投影（进行中）

- 倾斜 orientation 现在允许线、圆弧和完整圆 wire 同处一个 XY 多轮廓 cut。直线目标按 entity ID 唯一匹配四顶点 STEP 平面侧壁；圆弧和完整圆按半径、变换后的轴线、圆柱面积及切削两端圆环匹配 STEP 圆柱壁。所有轮廓边都唯一后才投影；从已匹配 B-rep 面逆变换得到局部 XY 曲线，PDF 保留弧线和完整圆轮廓，不以弦线近似。含 `fixed`/`fixed_point` 约束或不支持曲线的倾斜 orientation 继续回退来源索引。
- 真实 CadQuery/OCP 样例由30°三角 wire、半圆/弦 wire、完整圆 wire组成，目标三角线带 orientation、圆带 radius；根件和绕 `(1,1,0)` 倾斜30°副本均导出/读回 STEP 并映射。切断倾斜副本目标直壁后，方向角及同 cut 的切深标注均整体回退。根件/倾斜件单页 A3 PDF 分别 52,838 / 53,483 bytes；`pdftotext` 核验了修订、同版 STEP SHA、30° ±1°及来源。Poppler 110 dpi 渲染两页，目检确认三角、D形弧/弦和完整圆轮廓、方向角引线清楚，无裁切或重叠。QA 文件在 `.artifacts/pdf-qa/pytest-drawing-final-tilted-circle-orientation-20261026/`。
- 定向验收：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-circle-orientation-gate-20261026 backend/tests/test_drawing.py -k 'tilted_mixedwire_orientation_maps_arc_walls_and_rejects_missing_wall or tilted_mixedwire_distance_and_angle_use_solved_points_and_reject_missing_wall'` → **3 passed / 29 deselected / 1 Starlette-httpx 弃用提醒 / 10.58s**。
- 回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-final-tilted-circle-orientation-20261026 backend/tests/test_drawing.py` → **32 passed / 1 warning / 49.37s**；`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-final-tilted-circle-orientation-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 68.74s**。
- 本项只改后端工程图映射和绘图回归，没有改 API/Project schema、前端或依赖；测试脚本使用隔离项目库，`.local-data/` 未修改。P7.4 保持 `[ ]`；重复/相同 profile 的多实例唯一性、其它姿态和无唯一 STEP 子形状时的整项回退及剩余交付边界仍待验收。

## 2026-10-26：P7.4 倾斜 STEP 实体不唯一时尺寸整项回退（进行中）

- 扩展倾斜 mixed-wire 真实 STEP 回归：在根件和目标倾斜实例之外，将同一倾斜 B-rep 作为第二个重合 STEP 实体导出并读回。目标 part 的最终 STEP 匹配由唯一变为两个；`cut.length` 与 orientation 都不产生局部图页，状态同为“仅参数索引：STEP 子形状匹配不唯一”，根件已有匹配不会单独保留，验证了多实例尺寸项的原子回退。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-duplicate-instance-fallback-20261026 backend/tests/test_drawing.py -k tilted_mixedwire_orientation_maps_arc_walls_and_rejects_missing_wall` → **1 passed / 31 deselected / 1 Starlette-httpx 弃用提醒 / 3.76s**。完整绘图套件和四工艺集成在相同生产代码树上分别为 **32 passed / 49.37s**、**1 passed / 68.74s**（见前一节）；本次只新增该歧义夹具断言。
- P7.4 保持 `[ ]`；不同 feature 重复消费相同倾斜 profile、Boolean 合并/切碎的更多边界和局部投影视图退化仍需单独核验。

## 2026-10-26：P7.4 重复倾斜 profile 的局部标注拒绝（进行中）

- 将已有“不同草图重复消费相同三角切削 profile”回归扩展到绕 `(1,1,0)` 倾斜30°的真实 STEP 零件，并为两个重复草图添加相同方向约束。两 feature 共用相同几何 profile 时，orientation 不生成局部尺寸，来源状态为“不同草图引用同一 STEP 多边形方向轮廓”；根件路径已有长度/定位尺寸重复拒绝断言。测试的重复特征只用于验证 PDF 的保守归属，不将重复切削当作有效 CAD 操作。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-duplicate-profile-fallback-20261026b backend/tests/test_drawing.py -k duplicate_polygon_sketch_features_refuse_to_claim_the_same_step_faces` → **1 passed / 31 deselected / 1 Starlette-httpx 弃用提醒 / 2.74s**。
- P7.4 保持 `[ ]`；倾斜 mixed-wire 侧壁被 Boolean 合并/切碎以及局部投影视图退化时的完整回退边界仍待验证。

## 2026-10-26：P7.4 倾斜 mixed-wire STEP 壁合并/切分边界（进行中）

- 倾斜样件上有两类实体退化回归：圆柱切削把目标 STEP 直壁切分后，整组 `cut.length`/orientation 不再投影；新增共线相邻 profile 边在 OCC `.clean()` 后合并为一个较大的 STEP 平面壁，entity-ID 目标短边不再对应唯一四顶点/面积侧壁，方向角与切深同样只保留来源索引。该判定使用导出并重读的真实 STEP。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-merged-wall-fallback-20261026 backend/tests/test_drawing.py -k tilted_orientation_falls_back_when_collinear_step_walls_merge` → **1 passed / 32 deselected / 1 Starlette-httpx 弃用提醒 / 2.37s**。
- 加上前两项针对重复 STEP 实体和重复倾斜三角 profile 的回归后，最终 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-final-ambiguity-boundaries-20261026 backend/tests/test_drawing.py` → **33 passed / 1 warning / 47.99s**。四工艺最终 STEP/PDF 集成在同一生产代码树、仅新增测试夹具之前通过 **1 passed / 68.74s**；本轮没有再改生产代码。
- P7.4 保持 `[ ]`。当前仍需在接近90°及父子复合姿态下核实局部视图比例/角弧位置，并继续验收无效/大量基准和极限长文本；前端、API schema、`.local-data/` 均未改。

## 2026-10-26：P7.4 极端倾斜与复合实例方向角视图（进行中）

- 将同一 line/arc/full-circle mixed-wire orientation 样件一次导出为四个 CNC 实例：根件、绕 `(1,1,0)` 倾斜30°、绕 X 轴90°侧向、以及绕 `(1,1,0)` 父实例再绕局部 Z 轴20°的子实例。最终 STEP 中四件均唯一匹配；方向角与 cut.length 均生成四页。90°实例在世界 XY 的轮廓会压扁，PDF 仍使用局部 XY 并保留完整三角、弧/弦、圆及 `30° ±1°` 方向角；父子实例正确组合两级位姿。侧向/父子页 Poppler 渲染为单页 A3（父子页 53,863 bytes），`pdftotext`核验实例、同版 SHA、修订和尺寸标签。
- 对倾斜副本的完整圆壁增加一处相交圆柱切削，使最终 STEP 圆柱壁不再与来源完整圆轮廓对应；方向角和 `cut.length` 一并回退索引。它与先前目标直壁切分、共线相邻直边合并样例分别覆盖曲面/平面唯一匹配失败。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-circle-wall-fallback-20261026 backend/tests/test_drawing.py -k tilted_mixedwire_orientation_maps_arc_walls_and_rejects_missing_wall` → **1 passed / 32 deselected / 1 Starlette-httpx 弃用提醒 / 5.02s**。包括新增姿态及圆柱壁破坏样例的最终 drawing 全套 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-final-local-view-boundaries-20261026 backend/tests/test_drawing.py` → **33 passed / 1 warning / 49.14s**。
- P7.4 仍为 `[ ]`；其余工程图特征详图、无效/大量基准、极限长文本及同版 PDF SHA 评审记录边界仍需按验收清单完成。此轮只扩充绘图测试和验收文档，没有更改 API/Project schema 或前端，`.local-data/` 未修改。

## 2026-10-26：P7.4 失效基准原因与大量基准分页（进行中）

- 基准索引现在在 `类型/状态` 列明确标注 `invalid`，并在更宽的“局部位置与姿态”列附上保存的 `invalid_reason`；同版数据没有失效原因时不虚构文本。保守缩小 schedule 行的估算字符宽度，避免混排中文与四元数的长单元格越界；行高仍按真实换行数计算。领域/API schema 未变。
- 扩展 PDF 样例为40项命名基准，其中最后一项为 invalid，带来源面无法唯一恢复的原因。真实 A3 PDF 共17页，基准索引第15–16页包含完整40项；Poppler 100 dpi目检第16页未见裁切/重叠，`pdftotext -layout`读取到 `drawing-datum-39`、`plane / invalid` 和完整失效原因。PDF为280,586 bytes，QA 文件在 `.artifacts/pdf-qa/pytest-invalid-many-datums-wrap-final-20261026/`。
- 定向验收：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-invalid-many-datums-wrap-final-20261026 backend/tests/test_drawing.py::test_drawing_schedules_use_explicit_feature_sketch_and_part_datum_sources backend/tests/test_drawing.py::test_drawing_schedule_pages_wrap_long_ids_and_preserve_every_row backend/tests/test_drawing.py::test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions` → **3 passed / 1 Starlette-httpx 弃用提醒 / 6.61s**。
- 回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-schedule-invalid-datum-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_integrity.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py` → **43 passed / 1 warning / 96.18s**；真实四工艺 STEP/PDF 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-invalid-datum-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 69.28s**。
- P7.4 保持 `[ ]`；剩余工程图特征详图、极限长文本、PDF 同版 SHA 评审记录边界仍待逐项验收。测试脚本隔离项目库，`.local-data/` 未修改；前端未改，本轮未重跑全量 `make test` 和生产构建。

## 2026-10-26：P7.4 基准索引全角宽度与极限长文本（进行中）

- 将 schedule 换行改为按 Unicode 全角/半角显示宽度计量，并为表头保留两行等效高度，避免窄列中 CJK 文本溢出和超长行压扁表头。40项基准中的 invalid_reason 使用该模型允许的1,000字符；17页 A3 PDF第16页经 Poppler 100dpi目检无水平越界、表头裁切或行外溢。`pdftotext -layout`保留 `drawing-datum-39` 与 `plane / invalid`；长原因在页面中完整排版。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-long-datum-reason-header-final-20261026 backend/tests/test_drawing.py::test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions` → **1 passed /1 warning /6.71s**；PDF QA 文件为 `.artifacts/pdf-qa/pytest-long-datum-reason-header-final-20261026/test_drawing_pdf_continues_lon0/drawing-many-datums.pdf`（17页 A3，278,180 bytes）。
- 最终相关回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-final-fullwidth-datums-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_integrity.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py` → **43 passed /1 warning /95.60s**；`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-final-fullwidth-datums-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed /1 warning /69.43s**。
- P7.4 保持 `[ ]`；其他字段的极限长文本、剩余工程图特征详图及 PDF 同版 SHA/评审记录边界待继续核验。测试使用隔离项目库，`.local-data/` 未修改；未重跑全量 `make test` 或 `make build`。

## 2026-10-26：P7.4 参数化特征详图版式回归（进行中）

- 对 `shell`、`component`、`boss`、`rib`、`opening`、`stock`、`sheet_blank`、`pocket`、`counterbore` 和 `sheet_cutout` 的 hole/slot 两种参数来源，各绘制并保存独立详图页。所有页面都按可用 A3 面板选择比例，实际 canvas draw 与 scale label 检查通过。11页参数详图 PDF 为94,654 bytes；Poppler `pdftotext`确认类型/ID/参数文字，目视抽查 shell 剖面、boss俯视与径向剖面、pocket俯视/截面、sheet slot平板图，无标签重叠/裁切。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-all-feature-details-20261026 backend/tests/test_drawing.py -k parameterized_feature_details_render_every_supported_feature_family` → **1 passed / 33 deselected / 1 Starlette-httpx 弃用提醒 / 3.01s**。
- 更早的 `backend/tests/test_drawing_sources.py` 真实 STEP sweep/loft 来源详图回归仍通过于本轮 **43项绘图/GD&T/来源/完整性套件**；这次只增加参数详图渲染覆盖，没有改生产代码。
- P7.4 保持 `[ ]`；其他字段的极限长文本、PDF 同版 SHA 和评审记录边界仍待验收。

## 2026-10-26：P7.4 局部公差来源、最大特征名与审批摘要（进行中）

- 局部公差/GD&T 来源行不再提前固定字符数裁切；保留完整目标、基准、来源和 STEP 状态文本，按列宽全角显示宽度复用 schedule 的行高与分页。120 字符最大来源引用通过 PDF 文本层完整回读；A3 第16页以 Poppler 100 dpi 渲染目检，来源列无裁切，其他列及页脚保持分隔。QA 图片：`.artifacts/pdf-qa/long-source-page16.png`。
- 参数详图与 STEP 投影页标题按48字符分行，并随标题行数下移 SHA 说明/视图；100字符（Project Feature.name 上限）特征名 PDF 的 `pdftotext -raw` 回读至少两处完整名称。第2页 Poppler 100 dpi 目检标题、修订标记、STEP SHA 和局部剖面无裁切或相互遮挡。QA 图片：`.artifacts/pdf-qa/long-feature-page2-final-recheck.png`。
- 封面项目名按48字符分行，长项目名不与修订/时间栏或三视图重叠；其余索引页以章节标题和 Project ID 页脚关联修订，避免重复长项目名挤占标题栏。材料表在封面以带省略号的短名提示，另加全宽分页索引列出完整零件名；100字符项目名/零件名样例 PDF 共18页，`pdftotext -raw`从封面读出完整项目名、从封面缩写及第12页索引读出完整零件名。Poppler 100 dpi目检封面和材料索引，三视图、检查摘要和长名称无裁切/重叠。QA 图片：`.artifacts/pdf-qa/long-project-cover.png`、`.artifacts/pdf-qa/long-material-index-page12.png`。
- 批准记录测试核验预览 PDF 内容 SHA、STEP SHA、修订号、一般公差和登录账户绑定；对错误 SHA 返回409，同一操作者同一记录重放幂等，不同公差生成不同内容 SHA。附加记录 PDF 展示两项 SHA 的前后32字符、操作者和“不是数字签名或制造放行”提示。项目进入下一修订后，用旧修订批准返回 `version_conflict`。
- 相关回归：最终树 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-project-material-longtext-final-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_integrity.py` → **46 passed /1 Starlette-httpx 弃用提醒 /103.58s**。最大项目/零件名、最大特征名、来源引用和审批边界定向测试 → **4 passed /1 warning /28.72s**。最终树四工艺真实 STEP/PDF 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-project-material-longtext-final-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed /1 warning /66.98s**。最终文档更新后 `git diff --check` 通过。
- P7.4 保持 `[ ]`；完整几何映射范围与剩余曲线/姿态边界仍待继续验收。本轮未运行全量 `make test` 或 `make build`，前端未改；后端脚本使用隔离项目库，`.local-data/` 未修改。

## 2026-10-26：P7.4 倾斜轮廓 fixed/fixed_point 方向角（进行中）

- 移除倾斜 orientation 候选对同草图中 `fixed`/`fixed_point` 约束的全局拒绝条件；标注仍需由 solver entity ID 得到目标有向线段，且同一轮廓每条线/弧/圆侧壁都要在同版最终 STEP 中唯一匹配。目标侧壁缺失时，方向角和切深仍整项回退来源索引。
- 真实多 wire 样例在方向角目标线分别应用 `fixed` 和中点 `fixed_point(0.5)`，并保留另一 wire 上圆实体的 `fixed`。根实例与倾斜父子实例的 orientation 均映射到最终 STEP，局部视图绘制 `30° ±1°`；破坏 profile 侧壁后对应 orientation 不再产生投影。定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-fixed-constraint-variants-20261026 backend/tests/test_drawing.py::test_tilted_mixedwire_distance_and_angle_use_solved_points_and_reject_missing_wall backend/tests/test_drawing.py::test_tilted_singlewire_orientation_uses_unique_step_sidewalls` → **5 passed /1 Starlette-httpx 弃用提醒 /17.84s**。
- 增加单闭合 XY 三角轮廓倾斜实例回归，确认导出/重读的 STEP 可在局部坐标恢复后唯一映射；PDF 页经 Poppler 100 dpi目检，三角轮廓、方向角引线、`30° ±1°`、比例和 STEP SHA 可读。图片：`.artifacts/pdf-qa/tilted-singlewire-orientation-final.png`。固定约束混合轮廓页也已渲染检查：`.artifacts/pdf-qa/tilted-fixedpoint-orientation.png`。
- 最终绘图回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-fixed-singlewire-final2-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_integrity.py` → **49 passed /1 Starlette-httpx 弃用提醒 /112.47s**。同一生产代码版本的四工艺真实 STEP/PDF 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-tilted-fixed-constraints-final-20261026 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed /1 warning /67.37s**。文档更新后 `git diff --check` 通过。
- P7.4 保持 `[ ]`；本项只解除固定约束导致的过度回退，不降低最终 STEP 唯一映射门槛。其余非 XY 草图、嵌套/重叠轮廓、其它特征和复杂 sweep/loft 局部 B-rep 仍待逐项验收；前端/Project 契约未改，未运行全量 `make test` 或 `make build`，隔离测试未修改 `.local-data/`。

## 2026-10-26：P7.4 多 wire 嵌套、重叠与非 XY 拒绝边界（进行中）

- 从当前代码树重验多 wire 轮廓安全边界：内层 wire 嵌套、相交重叠、完全落在目标材料外时，API/CAD 事务均以 `geometry_failure` 拒绝且版本不变；XZ 平面多 wire cut 同样拒绝。嵌套/重叠由 CAD 阶段在生成 cutter 前检测，因此不产生不完整 STEP/PDF，不进入尺寸投影。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nested-overlap-cut-boundary-20261026 backend/tests/test_sketch_features.py::test_multi_polygon_cut_rejects_overlapping_nested_or_outside_wires` → **3 passed /1 Starlette-httpx 弃用提醒 /7.93s**；`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-multiwire-cut-boundary-20261026 backend/tests/test_sketch_features.py::test_multiwire_cut_rejects_non_xy_profiles` → **1 passed /1 warning /4.06s**。
- P7.4 保持 `[ ]`；这些轮廓边界由建模入口拒绝，而非尝试生成 PDF 引线。下一步检查倾斜实例上的 sweep/loft 最终 STEP 局部详图与来源尺寸归属。全量 `make test`/`make build` 未运行；隔离测试未修改 `.local-data/`。

## 2026-10-26：P7.4 倾斜 sweep/loft 与导入 STEP 局部详图（进行中）

- 真实 CadQuery/OCP sweep 与 loft 样例先生成并重读最终 STEP，再将 shell 实例绕 `(1,1,0)` 倾斜30°并平移，重新重读新修订 STEP。两类详图仍唯一归属到下壳；局部 XY/XZ 最终 B-rep 轮廓与外形宽高相对原位姿保持一致，来源依赖、profile/path 或各 section 草图及显式约束仍在分页索引。PDF 保留当前修订与同版 STEP SHA，注明这是最终实体局部视图，不是特征中间状态且不推断曲面尺寸。
- 完整来源详图回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-sources-tilted-sweep-loft-final-20261026 backend/tests/test_drawing_sources.py` → **2 passed /1 Starlette-httpx 弃用提醒 /21.38s**。Sweep PDF 为16页、loft PDF 为17页；`pdftotext`回读第12页的 feature ID、修订、STEP SHA、局部 XY/XZ 视图与外形尺寸。Poppler 100 dpi 目检两张 A3 详图，无轮廓裁切或尺寸/说明重叠：`.artifacts/pdf-qa/tilted-sweep-detail-page12.png`、`.artifacts/pdf-qa/tilted-loft-detail-page12.png`。
- 扩展实际导入 INCH STEP 的 CNC 切削回归：贯穿孔切削后更改导入件实例为30°倾斜姿态并平移，最终 STEP 读回仍是有效单实体；泛用详图的局部 XY/XZ 外形尺寸为25.4 mm，曲线轮廓的局部范围与原姿态一致。修订 v3 的4页A3 PDF `pdftotext`含 `through-cut`、同版 STEP SHA、局部视图和完整参数索引；Poppler 100 dpi目检第2页的方形和圆孔轮廓、比例与尺寸无裁切/重叠。图像：`.artifacts/pdf-qa/imported-tilted-detail-page2-2.png`。
- 导入件回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-imported-step-tilted-local-detail-final-20261026 backend/tests/test_step_import.py::test_declared_units_override_assumption_and_imported_parts_accept_real_cut_features` → **1 passed /1 Starlette-httpx 弃用提醒 /3.33s**。既有多轮廓落在实体外的失败仍返回 `geometry_failure`，当前修订保持 v3。
- 本项只增加真实 STEP/PDF 回归断言和文档，没有改生产代码、API、Project schema、前端或依赖。验证使用隔离项目库，`.local-data/` 未修改。P7.4 保持 `[ ]`；已验收的是样例的最终实体局部轮廓和外形尺寸，不代表 sweep/loft 中间状态、自由曲面尺寸或所有导入装配层级都可推断。下一步验收有父实例的导入 STEP 零件在新增切削和父/子姿态变更后的局部详图逆变换。

## 2026-10-26：P7.4 嵌套导入 CNC 子件的复合姿态尺寸映射（进行中）

- 从实际 STEP 装配导入齿轮子零件，将其设置为 CNC、添加 XY 圆孔贯穿切削，并为 `nested-through-cut.length` 记录 ±0.1 mm 来源标注。随后将父装配节点旋转15°，再将子零件绕 `(1,1,0)` 倾斜30°并平移；导出/读回的最终 STEP 保持两个有效实体。反变换后的通用局部 XY/XZ 详图宽高、圆孔轮廓范围与原姿态一致，`cut.length=30 mm` 在一个唯一同版 STEP 子形状上映射成功。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nested-import-step-dimensions-final-20261026 backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses` → **1 passed /1 Starlette-httpx 弃用提醒 /4.05s**。修订 v6 PDF 共6页；`pdftotext -layout`核验第2页局部轮廓/外形尺寸、第3页 `零件局部坐标 / 侧视 / YZ 圆孔壁`、`30 ±0.1 mm`、Ø4、特征 ID 与同版 STEP SHA，以及来源索引中的唯一映射状态。Poppler 100 dpi目检第3页，引线清楚且没有裁切或重叠：`.artifacts/pdf-qa/nested-import-projection-page3-3.png`。
- 导入 STEP 子件的 BOM/规则索引仍明确标记导入材料属性、工艺原生特征或未执行分析为未检查；本项只确认工程图几何与来源归属，不表示 CNC 刀路、材料或加工能力通过。
- 本项仅增加隔离 STEP/PDF 回归测试和文档，没有改生产代码、API、Project schema、前端或依赖；`.local-data/` 未改。P7.4 保持 `[ ]`。下一步验证相同导入 STEP CNC 定义的多个实例处于不同父/子姿态时，尺寸按实例分别映射且重复几何歧义会安全回退。

## 2026-10-26：P7.4 导入 STEP 多实例尺寸归属与重合回退（进行中）

- 将嵌套导入子件尺寸回归参数化为 `cut` 与 `hole` 两种 CNC 特征。在父装配 yaw 和子零件 `(1,1,0)` 30°倾斜组合下，同一来源定义的两个分离实例各自唯一映射 `length=30 mm`，PDF 分别生成实例投影页，均绑定同一修订 STEP SHA。
- 随后创建第三个与首件完全重合的实例。最终 STEP 仍能读回4个有效实体，但规则检测到预期的精确干涉体积5623 mm³；因为几何不能唯一归属到某个实例，所有 `cut.length`/`hole.length` 投影被抑制，参数详图改为来源索引，公差索引写明“仅参数索引：STEP 子形状匹配不唯一”。不会将重合实体误作两个唯一尺寸目标。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nested-import-step-cut-hole-final-20261026 backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses` → **2 passed /1 Starlette-httpx 弃用提醒 /7.43s**。两实例分离时的7页 A3 PDF 文本包含每个实例的30±0.1 mm投影与同版 SHA；加入重合实例后最终 v8 PDF 共5页，`pdftotext`确认无尺寸投影页且来源索引保留歧义状态。Poppler 100 dpi目检最终第2页保守详图与第5页来源索引无裁切/重叠：`.artifacts/pdf-qa/nested-duplicate-detail-page2-2.png`、`.artifacts/pdf-qa/nested-duplicate-detail-page5-5.png`。
- 本项只增加参数化真实 STEP/PDF 测试和文档，没有改生产代码/API/schema/前端或依赖；测试使用隔离项目库，`.local-data/` 未修改。P7.4 保持 `[ ]`。下一步继续验证尚未覆盖的倾斜单 wire/草图约束实体类型；只有同版 STEP 目标唯一时才生成尺寸投影。

## 2026-10-26：P7.4 倾斜单 wire D 形尺寸与非 XY 保守回退（进行中）

- 新增真实 CadQuery 单 wire XY D 形切削：圆弧半径3 mm、扫角120°、端点弦线，切深6 mm；实体绕 `(1,1,0)` 倾斜30°并平移后导出/读回 STEP。切深、半径和圆弧角均唯一映射到一个最终 STEP 子形状，投影页使用零件局部坐标并保留同版 STEP SHA；生成的8页 A3 PDF文本回读到 `6 ±0.1 mm`、`R3 ±0.1 mm`、`120° ±1°` 和三项唯一映射状态。Poppler 100 dpi目检第3–5页，圆弧/弦轮廓、引线和角弧均无裁切/重叠：`.artifacts/pdf-qa/tilted-single-d-profile-page-3.png`、`...page-4.png`、`...page-5.png`。
- 在最终 STEP 副本上用相交圆柱破坏圆弧侧壁后，切深、半径和圆弧角三项都停止生成投影并退回参数索引，验证单 wire D profile 的整体归属依赖最终曲面唯一匹配。定向测试 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-single-d-profile-unique-wall-final-20261026 backend/tests/test_drawing.py::test_tilted_single_arc_chord_profile_maps_final_step_radius_angle_and_depth` → **1 passed /1 Starlette-httpx 弃用提醒 /3.69s**；同代码树完整绘图文件 → **40 passed /1 warning /69.66s**。
- 单独验收 XZ 平面的 arc+chord 单 wire。CAD 能构建并读回有效切削实体，但当前工程图只支持 XY 草图的该类约束映射；`feature.length`、arc radius/arc_angle 均没有局部尺寸投影，三项只列来源索引。5页 PDF `pdftotext`回读了完整来源、参数、同版 SHA 和每项回退原因；Poppler 100 dpi目检第5页表格无裁切/重叠：`.artifacts/pdf-qa/xz-single-d-profile-page5-5.png`。定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-xz-single-d-profile-source-only-20261026 backend/tests/test_drawing.py::test_xz_single_arc_chord_dimensions_remain_source_only` → **1 passed /1 warning /2.84s**。
- 本项只增加真实 STEP/PDF 回归测试和记录，没有更改生产 CAD、API、Project schema、前端或依赖；隔离测试未修改 `.local-data/`。P7.4 保持 `[ ]`；已验证倾斜 XY D 形唯一映射和 XZ 保守来源回退，其他倾斜矩形约束尚未覆盖。下一步验收矩形 profile 的 entity-ID length、distance、angle/orientation 映射与缺壁回退。

## 2026-10-26：P7.4 倾斜矩形约束与胶囊槽切深投影（进行中）

- 真实单 wire XY 矩形含 bottom length=10、right length=6、bottom/top distance=6、bottom/right angle=90°、bottom orientation=0°及四条端点关系；实体倾斜30°后导出/读回同版 STEP。四种目标（边长、定位、夹角、方向）各唯一映射到对应 STEP 侧壁/顶点，9页A3 PDF同 SHA 的局部图页分别显示 `10 ±0.1 mm`、`6 ±0.1 mm`、`90° ±1°`、`0° ±1°`；Poppler 100 dpi目检第3–6页，引线、角弧和来源标签无裁切/重叠。对目标底边壁施加圆柱切除后，四项标注全部不再投影，来源索引保留其状态。
- `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-single-rectangle-pre-fix-20261026 backend/tests/test_drawing.py::test_tilted_single_rectangle_maps_entity_dimensions_and_rejects_missing_wall` → **1 passed /1 Starlette-httpx 弃用提醒 /4.02s**。
- 扩展双半圆/双直线胶囊槽回归：将已验收真实 B-rep 轮廓绕 `(1,1,0)` 倾斜30°后重读 STEP，`capsule-cut.length=10 mm` 唯一映射到胶囊侧壁，局部投影页保留 `STEP 切削宽度 6 mm`、±0.1 mm及同版 SHA。单页PDF `pdftotext`核验后经 Poppler 100 dpi目检无裁切/重叠：`.artifacts/pdf-qa/tilted-capsule-cut-page-1.png`。定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-capsule-profile-final2-20261026 backend/tests/test_drawing.py::test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles` → **1 passed /1 warning /2.61s**。
- 加入矩形、XZ来源回退和倾斜胶囊用例后的最终 `backend/tests/test_drawing.py` → **42 passed /1 Starlette-httpx 弃用提醒 /72.19s**，命令：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-rectangle-capsule-final-20261026 backend/tests/test_drawing.py`。D 形、矩形、胶囊都是测试夹具产生并导出/重读的真实 STEP；本轮没有修改生产代码/API/schema/前端/依赖，`.local-data/` 未改。P7.4 保持 `[ ]`；下一步验收 `revolve` 等未显式参数化详图的生成体归属，尤其多 solid 所属零件必须保守回退来源索引。

## 2026-10-26：P7.4 revolve 与单圆 radius 详图（进行中）

- `revolve` 由真实 XZ 闭合矩形旋转生成并融合到下壳；最终 STEP 包含下壳与独立盖板两个有效 solid，revolve 所属的下壳本身仍为单实体。详图据此匹配下壳最终 solid 并绘制整体 B-rep 局部 XY/XZ 轮廓与外形尺寸，标注明确说明不是特征中间状态、不推断曲面尺寸。将下壳实例倾斜30°、平移后重新导出/读回 STEP，逆变换局部轮廓边界、尺寸与原视图一致。`test_revolve_feature_builds_a_real_solid_from_a_closed_profile` → **1 passed /1 Starlette-httpx 弃用提醒 /10.52s**，命令为 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-revolve-final-step-detail-20261026 backend/tests/test_sketch_features.py::test_revolve_feature_builds_a_real_solid_from_a_closed_profile`。修订 v5 PDF共16页；Poppler 100 dpi目检第12页，轮廓、比例、外形尺寸、修订号与同版 STEP SHA 清楚，无裁切/重叠：`.artifacts/pdf-qa/revolve-tilted-detail-page12-12.png`。
- 同轮补测单圆 XY cut 的半径约束：真实圆孔切削件绕 `(1,1,0)` 倾斜30°后重读 STEP，唯一映射圆柱侧壁并生成局部俯视 `R3 ±0.1 mm`。六页 PDF文本层含 `circle-cut`、单圆 sketch/constraint 来源、局部投影、修订和 STEP SHA；第3页经 Poppler 100 dpi目检，完整圆和引线可读：`.artifacts/pdf-qa/tilted-single-circle-page3-3.png`。定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-single-circle-radius-20261026 backend/tests/test_drawing.py::test_tilted_single_circle_cut_radius_maps_final_step_cylinder` → **1 passed /1 Starlette-httpx 弃用提醒 /2.96s**。
- 本轮完整绘图回归（含倾斜 D 形、XZ 来源回退、矩形四约束、胶囊、单圆）：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-revolve-circle-final-20261026 backend/tests/test_drawing.py` → **43 passed /1 Starlette-httpx 弃用提醒 /72.98s**。测试只增加真实 STEP/PDF 检查和文档，没有改生产逻辑/API/schema/前端/依赖；测试数据库隔离，`.local-data/` 未改。P7.4 保持 `[ ]`；下一步检查同圆草图作为 `hole` 特征时半径/切深的姿态投影与唯一性，并继续其他工程图交付边界。

## 2026-10-26：P7.4 嵌套导入孔半径/切深与孔壁损坏回退（进行中）

- 在真实导入 STEP 装配中，将齿轮子件设为 CNC 并添加 XY 单圆 `hole`（半径2 mm、深度30 mm）；父装配 yaw 与子件绕 `(1,1,0)` 倾斜30°并平移后，导出的最终 STEP 重读仍有效。两项来源标注分别唯一映射孔壁和圆柱面；7页 A3 PDF 的第3页显示 `30 ±0.1 mm` 与 STEP Ø4，第4页显示 `R2 ±0.1 mm`，页眉绑定修订 v7 和同版 STEP SHA-256 `23502576cd4cc4947b284045d7d4c799c8aa45bb1a5469b102084caf051a0425`。
- 对孔壁再施加相交的 Ø1 mm 圆柱切除，得到可读回的有效两实体 STEP。映射器分别返回“草图切削不能唯一映射到 STEP 圆柱或多边形直壁”与“圆半径、位置和轴向范围不能唯一匹配 STEP 圆柱”，没有生成尺寸引线；直接以该破坏后 STEP 生成的5页 A3 PDF 中，参数详图只显示最终 B-rep 外形，来源索引第5页保留深度与半径两项及各自回退原因。PDF文本由 `pdftotext -layout` 核对，Poppler 100 dpi目检了孔详图及 cut/hole 来源索引，没有裁切或重叠：`.artifacts/pdf-qa/nested-tilted-hole-damaged-detail-2.png`、`.artifacts/pdf-qa/nested-tilted-hole-damaged-index-5.png`、`.artifacts/pdf-qa/nested-tilted-cut-damaged-index-5.png`。有效孔 PDF 第3/4页也目检通过：`.artifacts/pdf-qa/nested-tilted-hole-valid-3.png`、`.artifacts/pdf-qa/nested-tilted-hole-valid-4.png`。
- 回归命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nested-tilted-hole-damaged-pdf-final-20261026 backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses` → **2 passed /1 Starlette-httpx 弃用提醒 /11.80s**。此前同一用例还验证两个分离实例分别投影，以及重合实例时两项都以“STEP 子形状匹配不唯一”退回来源索引。
- 本项只收紧测试中的回退原因断言，并用实际受损 STEP 生成 PDF；没有改生产代码、API、Project schema、前端或依赖。测试数据库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未重跑。P7.4 保持 `[ ]`。下一步检查两个不同草图定义相同圆孔轮廓时，最终 STEP 的同一圆柱面不能被重复归属，PDF 应保留来源索引。

## 2026-10-26：P7.4 重复单圆孔 profile 回退

- 先用真实 CadQuery 圆柱孔 STEP 重现边界：两个不同草图 ID 的单圆轮廓几何相同，两个 CNC `cut` 特征引用同一零件、相同切深与方向。旧逻辑曾把最终 STEP 的同一孔壁分别认领给两个 `cut.length` 和两个 `radius` 标注，状态错误地显示为四项各自“已唯一映射”。
- 在单圆 profile 的切深和半径分支复用 `_duplicate_profile_feature`；发现同定义的轮廓已被另一特征消费时，两项都不再投影，回退原因均为“仅参数索引：不同草图引用同一 STEP 圆孔切削侧壁”。重新生成的6页 A3 PDF 在第6页来源索引列出全部四项及其来源，Poppler 100 dpi目检排版无裁切/重叠：`.artifacts/pdf-qa/duplicate-single-circle-hole-index-6.png`。真实 STEP 来自测试输出 `.artifacts/pdf-qa/pytest-duplicate-single-circle-hole-pdf-final-20261026/test_duplicate_single_circle_p0/duplicate-single-circle-hole.step`，PDF 为同目录的 `duplicate-single-circle-hole-source-only.pdf`；`pdftotext -raw`核对了四个来源行及回退状态。
- 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-duplicate-single-circle-hole-pdf-final-20261026 backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` → **1 passed /1 Starlette-httpx 弃用提醒 /3.02s**。修改后的完整绘图文件与嵌套导入 cut/hole 姿态回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-singlecircle-duplicates-regression-20261026 backend/tests/test_drawing.py backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses` → **46 passed /1 warning /82.82s**。
- 本项只改 `backend/app/drawing.py` 的单圆重复 profile 归属判断，新增真实 STEP/PDF 回归并更新记录；契约、CAD 建模、前端和依赖未改。测试库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步验收两个不同草图 ID 的相同圆弧加弦 profile，确认切深、半径和圆弧角不会重复映射到同一组 STEP 侧壁。

## 2026-10-26：P7.4 重复圆弧加弦 profile 回退

- 将已验收的倾斜 XY D 形切削 STEP 用作最终 B-rep，新增第二份圆弧加弦草图定义，其 `sketch_id`、实体 ID、约束 ID 均不同，局部原点平移10 mm、局部点相应反向平移，世界几何保持相同。旧签名采用精确元组相等；求解后两份世界轮廓出现约 `2.5e-5 mm` 的微小差异，导致两个 feature 的 `length`、两个 arc radius 和两个 arc_angle 共6项都错误地显示“已唯一映射”。
- 对单 wire 内的边签名改用无序匹配和 `1e-4 mm` 几何容差后，6项全部回退到来源索引，具体原因为“不同草图引用同一 STEP 圆弧加弦切削侧壁”。额外断言将第二份轮廓世界位置偏移 `0.001 mm` 时不视作重复，避免把可区分的相邻轮廓一并拒绝。生成的6页 A3 PDF `pdftotext -raw` 核对了六条来源状态；Poppler 100 dpi目检第6页，六行无裁切或重叠：`.artifacts/pdf-qa/duplicate-d-profile-local-origin-index-6.png`。PDF 中同版 STEP SHA-256 为 `476946889312d966bfc69e080f0f2cb1f1ba7f111ff4bb3f7bcf4ef4dcbf61f9`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-duplicate-d-profile-tolerance-boundary-20261026 backend/tests/test_drawing.py::test_tilted_single_arc_chord_profile_maps_final_step_radius_angle_and_depth` → **1 passed /1 Starlette-httpx 弃用提醒 /5.01s**。随后绘图全文件与嵌套导入 cut/hole 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-curve-profile-duplicate-regression-20261026 backend/tests/test_drawing.py backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses` → **46 passed /1 warning /86.64s**。
- 本项改动限于 `backend/app/drawing.py` 的重复 profile 比较、D 形真实 STEP/PDF 回归和记录；API、Project schema、前端及依赖未改。测试库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步检查不同闭合轮廓共享同一圆弧 STEP 侧壁时的半径/圆弧角重复归属。

## 2026-10-26：P7.4 不同闭合 profile 共享圆弧侧壁回退

- 在真实倾斜 D 形切削最终 STEP 上增加第二个不同闭合轮廓：它复用相同的 120°、R3 圆弧侧壁，但以两段斜线闭合，因而整条 wire 与原 D 形并不相同。旧重复检测只比较完整 wire，仍会对同一实际 STEP 圆柱壁生成尺寸投影；回归确认该风险后，将检测改为对比无序 edge signature，只要两份 profile 共享同一最终侧壁边就按来源索引处理。
- 两个 profile 的孔深、圆弧半径与圆弧角共6项均退回，来源状态为“仅参数索引：不同草图引用同一 STEP 侧壁”。重复轮廓 PDF 与共享圆弧 PDF 均为6页A3；共享圆弧版 `pdftotext -raw` 核对了六项来源状态，Poppler 100 dpi目检第6页表格无裁切/重叠：`.artifacts/pdf-qa/shared-arc-wall-source-index-6.png`。该 PDF 同版 STEP SHA-256 为 `0e1e24d86f1d6bbbea7f924e16a7099df25abb9cbff21f235970bcde4d6e3b47`。
- 完整相关回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-shared-curve-edge-regression-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_integrity.py backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses` → **56 passed /1 Starlette-httpx 弃用提醒 /137.14s**，覆盖绘图、GD&T、来源/完整性和嵌套导入 cut/hole。
- 本项改动了 `backend/app/drawing.py` 的重复边匹配规则并扩展真实 STEP/PDF 回归；API、Project schema、前端和依赖未改。测试使用隔离项目库，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步验证 XZ 平面单圆 cut/hole 不会错误生成 XY 圆柱映射，非 XY 局部尺寸应保留在参数索引。

## 2026-10-26：P7.4 XZ/YZ 草图标注 API source-only

- 实际导入 STEP 的 CNC 齿轮子件分别添加 XZ/YZ 单圆 `cut`、单圆 `hole` 和圆弧加弦 `cut`；每个切削都先从保存几何导出/重读有效 STEP，再通过标注 API 保存切深以及半径/圆弧角来源。此前 PDF 映射器会退回索引，但 Project 校验先拒绝非 XY 草图标注，导致这类来源无法进入真实工程图。现在域校验接受语义有效、由唯一 CNC cut/hole 使用的 XZ/YZ 草图约束，XY-only 映射器仍不从非 XY STEP 面推断局部尺寸。
- 六种平面/轮廓/特征组合均生成5页 A3 PDF，最终 STEP 有效，映射结果无投影，来源索引保留深度/半径/圆弧角和各自“仅参数索引”原因。`pdftotext -raw`核对了所有 source reference 与回退行；Poppler 100 dpi目检 XZ 圆孔和 YZ 圆弧加弦的第5页，无裁切/重叠：`.artifacts/pdf-qa/xz-circle-source-index-5.png`、`.artifacts/pdf-qa/yz-arc-chord-source-index-5.png`。
- 定向 API/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-sketch-source-index-final-20261026 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_are_kept_in_pdf_source_index` → **6 passed /1 Starlette-httpx 弃用提醒 /10.14s**。绘图、GD&T、来源、完整性、嵌套 cut/hole 及非 XY source-only 合并回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-source-full-regression-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_integrity.py backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_are_kept_in_pdf_source_index` → **62 passed /1 warning /145.29s**。
- 本项修改 `backend/app/domain.py` 的草图标注校验，更新 contract/architecture，增加 API/PDF 回归；Project schema 与 STEP 映射能力不变，非 XY 标注只在来源索引出现。测试用隔离项目库，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步将同版 STEP/PDF 审签流程与 XZ/YZ source-only 标注组合验证，确保批准绑定含来源索引的确切 PDF SHA，修订或标注变化后旧批准不会复用。

## 2026-10-26：P7.4 XZ source-only PDF 审签绑定与变更失效

- 在导入 STEP 齿轮的 XZ 单圆 cut 真实 API/PDF 场景中，先生成包含 `cut.length` 与圆半径来源索引的5页 PDF，再按 `tolerance_mm=0.2` 批准当前 v5 工程图。审批记录绑定工程图内容 SHA-256 `383e1701e05bd02fe759e5832d8a00a7ec05bd1528167d95345326314c1595d6` 和实际 STEP SHA-256 `a7e7cf87c13b6576c54d20e0b3ddbedb9d251382e36a492889931a63a119dc44`；重新导出保留相同内容 SHA 并附加批准记录页。签署后删除切深标注，API 生成新修订，PDF 内容 SHA 改变且为5页，不包含旧批准页或旧 SHA；剩余半径仍以 source-only 状态列出。
- 签署 PDF 共6页 A3；`pdftotext -raw` 核对了来源索引、批准人、修订号和两项 SHA。Poppler 100 dpi 目检批准记录页，表格无裁切/重叠：`.artifacts/pdf-qa/xz-source-only-approved-page6-final.png`。原始签署 PDF：`.artifacts/pdf-qa/pytest-nonxy-approval-invalidation-final-20261026/test_non_xy_sketch_dimensions_0/xz-approved-source-only.pdf`；变更后的未签 PDF：同目录 `changed-source-only.pdf`。
- 完整相关回归（最终审批失效断言加入前）`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-source-approval-regression-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_integrity.py backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_are_kept_in_pdf_source_index` → **62 passed /1 Starlette-httpx 弃用提醒 /146.82s**。补上变更失效断言后的定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-approval-invalidation-final-20261026 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_are_kept_in_pdf_source_index` → **6 passed /1 warning /12.60s**。
- 本项仅扩展 `backend/tests/test_step_import.py` 的 API/PDF 审签组合与失效检查；审批服务、项目契约、前端及依赖未改。`git diff --check` 通过，测试库隔离且 `.local-data/` 未变；未跑全量 `make test`/`make build`。P7.4 保持 `[ ]`。下一步为不同闭合 XY profile 共用同一最终 STEP 直线侧壁建立真实 CAD/PDF 回归，检查深度和直线尺寸不会重复认领该壁。

## 2026-10-26：P7.4 不同闭合 profile 共用直线 STEP 侧壁回退

- 在倾斜 D 形 CNC 切削上追加一个共享原弦壁的闭合三角切削。三角轮廓使用不同 `sketch_id`、局部原点平移10 mm，并把共享线实体方向反转；其余顶点位于 D 形切除区域内，执行第二次真实 CAD 切削后体积与原件一致。重新导出并读回有效单实体 STEP，避免只在无几何数据的注释模型上测试冲突。
- 对两份不同 profile 的 `cut.length`、原 D 形圆弧半径/圆弧角，以及三角轮廓的深度/共享弦长共5项均不生成 STEP 投影，全部回退来源索引并标明共享壁歧义。6页 A3 PDF 的 `pdftotext -raw` 核对了来源/回退行；Poppler 100 dpi 目检第6页表格无裁切/重叠：`.artifacts/pdf-qa/shared-line-wall-source-index-6-final.png`。真实 PDF 位于 `.artifacts/pdf-qa/pytest-shared-straight-wall-source-final-20261026/test_tilted_single_arc_chord_p0/shared-line-wall-source-only.pdf`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shared-straight-wall-source-final-20261026 backend/tests/test_drawing.py::test_tilted_single_arc_chord_profile_maps_final_step_radius_angle_and_depth` → **1 passed /1 Starlette-httpx 弃用提醒 /7.02s**。`git diff --check` 通过。测试用隔离目录，`.local-data/` 未改；全量 `make test`/`make build` 未运行。
- 本项扩展 `backend/tests/test_drawing.py` 的既有 D-profile 真实 CAD/PDF 回归；共享边判定沿用 `_duplicate_profile_feature`，产品代码和契约未改。P7.4 保持 `[ ]`。下一步继续核对不同 full-circle/arc 草图目标共同引用同一 STEP 圆柱壁时的保守回退。

## 2026-10-26：P7.4 整圆与圆弧目标共用 STEP 圆柱壁

- 用同轴、同径、同深度的整圆切削与圆弧加弦切削顺序生成最终实体；圆弧轮廓完全落在整圆切除区域内，第二次切削不改变实体体积。导出并重读有效 STEP 后，内圆柱面按真实 B-rep 分成与圆弧对应的局部面。
- 5项标注中，整圆 `cut.length`、整圆半径和圆弧 `cut.length` 留在来源索引：完整圆柱外形已不能由一个 STEP 子形状唯一匹配，圆弧切深也找不到保留的弦壁；圆弧半径/角度则各唯一映射到同一弧段 STEP 面。整圆与圆弧两个 profile 没有重复认领该面。8页 A3 PDF 的 `pdftotext -raw` 核对了5条状态；Poppler 100 dpi目检第4/5页引线/角弧和第8页来源索引，无裁切/重叠。PDF：`.artifacts/pdf-qa/pytest-full-circle-arc-shared-wall-20261026/test_full_circle_and_arc_targe0/full-circle-and-arc-shared-wall.pdf`；渲染页：`.artifacts/pdf-qa/full-circle-arc-shared-wall-page4.png`、`.artifacts/pdf-qa/full-circle-arc-shared-wall-page5.png`、`.artifacts/pdf-qa/full-circle-arc-shared-wall-page8.png`。同版 STEP SHA-256 为 `a31febe38f11ba54de777d8c7a53ab06fbbd1328802c36c8fbcae7cd5a42c0e0`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-full-circle-arc-shared-wall-20261026 backend/tests/test_drawing.py::test_full_circle_and_arc_targets_do_not_both_claim_the_final_step_cylinder` → **1 passed /1 Starlette-httpx 弃用提醒 /3.72s**。`git diff --check` 通过。全量 `make test`/`make build` 未运行；P7.4 保持 `[ ]`。
- 扩展后完整 `backend/tests/test_drawing.py` 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-profile-wall-boundaries-20261026 backend/tests/test_drawing.py` → **45 passed /1 Starlette-httpx 弃用提醒 /79.98s**。
- 本项增加真实 CAD/PDF 的映射边界回归，没有改生产代码或契约。下一步验证一个圆弧由不同草图分段方式表达时，分段弧不会重复认领同一 STEP 曲面。

## 2026-10-26：P7.4 单弧与双弧分段 profile 共用 STEP 曲面

- 从求解后的同一 120°、R3 圆弧构造两条闭合轮廓：第一条以一条弧和弦闭合，第二条把弧拆成两个 60° 段，并用两条不同闭合线收口。第二个 cutter 落在第一个切口区域内，执行两次真实切削后体积不变；STEP 读回仍为单实体并保留同一 120° 圆柱侧壁。
- 两个 profile 的边签名不同，`_duplicate_profile_feature` 不会把单弧误判为双弧副本。当前单弧的深度、半径、角度各映射到一个 STEP 子形状；双弧切深因双弧双线轮廓当前没有唯一侧壁映射而退回来源索引，因此没有两个 profile 同时认领该面。双弧半径/角度约束尚不属于当前受支持的草图标注目标，不能据此宣称该类尺寸已支持；若未来放开双弧映射，重复曲面检测需先覆盖分段边签名。
- 9页 A3 PDF 的 `pdftotext -raw` 核对了3项投影及双弧切深来源行；Poppler 100 dpi目检第4–6页和第9页，尺寸引线与索引表无裁切/重叠：`.artifacts/pdf-qa/split-arc-shared-wall-final-page4.png`、`.artifacts/pdf-qa/split-arc-shared-wall-final-page5.png`、`.artifacts/pdf-qa/split-arc-shared-wall-final-page6.png`、`.artifacts/pdf-qa/split-arc-shared-wall-page9-final2.png`。实际 PDF：`.artifacts/pdf-qa/pytest-arc-segmentation-final-20261026/test_overlapping_curve_profile0/single-and-split-arc-shared-wall.pdf`；STEP SHA-256 `01e9ff1e61efb7dcf0f911bb55c54bc983cf7fce7a7f651c645a9f497d7f0320`。
- 两个相关目标（单/双弧真实 STEP/PDF 和胶囊槽唯一映射）`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-arc-segmentation-reason-regression-20261026 backend/tests/test_drawing.py::test_overlapping_curve_profiles_do_not_double_claim_step_walls backend/tests/test_drawing.py::test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles` → **2 passed /1 Starlette-httpx 弃用提醒 /5.60s**。完整 `backend/tests/test_drawing.py` 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-arc-segmentation-regression-20261026 backend/tests/test_drawing.py` → **45 passed /1 warning /81.30s**。`git diff --check` 通过；全量 `make test`/`make build` 未运行。
- 同步将 `backend/app/drawing.py` 中两弧两线轮廓失败原因从错误的“胶囊槽”改为“双弧双线曲线切削”，避免来源索引误报特征形状。最终加入 PDF 签名断言后的定向复跑 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-arc-segmentation-final-20261026 backend/tests/test_drawing.py::test_overlapping_curve_profiles_do_not_double_claim_step_walls` → **1 passed /1 warning /4.94s**。API/Project 契约不变，P7.4 保持 `[ ]`。下一步审计仍留在参数索引的特征级尺寸，先用无拔模 CNC shell 验证 `boss.outer_diameter` 的同版 STEP 唯一圆柱/锥面映射。

## 2026-10-26：P7.4 零拔模 boss 外径/孔径映射与拔模回退

- 通过项目工具先把标准 CNC 外壳的 `shell.draft_angle` 改为0°，再经工程图标注 API 给 `boss-1.outer_diameter` 和 `boss-1.hole_diameter` 加线性尺寸。CAD 为修订 v4 生成同版真实 STEP，读回 B-rep 后，分别以螺丝柱中心、半径、轴向范围与圆柱面面积唯一匹配外侧壁和内孔壁；四个等径实例中的 boss-1 由 XY 中心唯一选出。两面面积分别符合 `π·D·height`，实测尺寸为 Ø7、Ø3，高9 mm。
- 工程图 API 导出18页 A3 PDF。`pdftotext -layout` 确认第12/13页有 Ø7/Ø3 投影尺寸和 STEP 高度，第18页两条映射状态都为唯一；Poppler 100 dpi目检投影页和索引页无裁切/重叠：`.artifacts/pdf-qa/boss-diameters-v4-page12.png`、`.artifacts/pdf-qa/boss-diameters-v4-page13.png`、`.artifacts/pdf-qa/boss-diameters-v4-page18.png`。签名 PDF：`.artifacts/pdf-qa/pytest-boss-diameters-full-regression-20261026/test_zero_draft_boss_diameters0/boss-outer-diameter.pdf`，STEP SHA-256 `3a1da09ac5ef93399d0c14d0c0349904faecbc279bd3773621e709930fbc39e9`。
- 将相同壳体恢复为1°拔模产生修订 v5 后，最终 boss 内外壁均为锥面；两个尺寸不生成引线，在16页 PDF 来源索引附“壳体拔模会使螺丝柱内外圆柱壁成为锥面”原因。第16页目检通过：`.artifacts/pdf-qa/boss-diameters-drafted-v5-page16.png`。拔模 PDF：同测试目录 `drafted-boss-outer-diameter.pdf`。
- 完整绘图回归和既有真实拔模壳体 STEP 回读 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-boss-diameters-full-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **47 passed /1 Starlette-httpx 弃用提醒 /91.29s**。`git diff --check` 通过；项目数据通过临时测试库隔离，`.local-data/` 未改。全量 `make test`/`make build` 未运行。
- 修改入口为 `backend/app/drawing.py::_boss_diameter_cylinder_face` 与 `_step_dimension_annotations`；真实 API/PDF、STEP B-rep、源索引回退和页面布局覆盖于 `backend/tests/test_drawing.py::test_zero_draft_boss_diameters_map_step_cylinders_and_draft_stays_source_only`。Project/API schema和前端契约未改，P7.4 保持 `[ ]`。下一步检查 `rib.length` 能否由最终 CNC STEP 的两侧平面壁唯一映射；重复或共面筋肋不唯一时须留来源索引。

## 2026-10-26：P7.4 零拔模 CNC rib.length/rib.height 与共面侧壁回退

- 从真实 enclosure fixture 构造零拔模 CNC 外壳和一条轴向为 X 的筋肋（长度80 mm、厚1.2 mm、高6 mm），运行 `build_geometry` 导出 STEP，再导入并检查有效单实体。最终 STEP 中两张侧壁均为平面，面积各为480 mm²、范围80×6 mm；`rib.length` 与 `rib.height` 分别唯一映射到同一组实际侧壁，并生成正确的水平/垂直标注。
- 同一模型加入相邻筋肋（Y=31.2 mm）后，实际 CAD 合并了共面侧壁。两根筋的 `length` 和首根的 `height` 都不产生投影；7页 A3 PDF 的来源索引逐项说明 STEP 平面侧壁无法唯一匹配，未把参数值伪装成已验证尺寸。
- 单筋8页 A3 PDF：`.artifacts/pdf-qa/pytest-rib-dimensions-full-regression-20261026/test_rib_length_and_height_req0/single-rib-length.pdf`；共面回退版7页：同目录 `touching-ribs-source-only.pdf`。`pdftotext -layout` 验证了80±0.1 mm、6±0.1 mm、实测 STEP 尺寸和两条唯一映射状态，以及共面场景的三条回退原因。Poppler 75 dpi目检 `.artifacts/pdf-qa/rib-final-single-4.png`、`rib-final-single-5.png` 和 `rib-final-touching-7.png`，尺寸线和索引表均无裁切或重叠。单筋 STEP SHA-256 `e96c5d2fbe31f2360a9232c784289c359c6945270b963d1fe383c3eb4fa96bee`；共面 STEP SHA-256 `a32bd7a33c61e18fa9c6a283598794ed26af6670e5f9d212a3d92efdef7929ed`。
- 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rib-dimensions-step-map-20261026 backend/tests/test_drawing.py::test_rib_length_and_height_require_two_unique_step_side_walls` → **1 passed /1 Starlette-httpx 弃用提醒 /4.36s**。绘图套件与既有拔模壳体 STEP 回读 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rib-dimensions-full-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **48 passed /1 warning /93.52s**；`git diff --check` 通过。
- 修改入口为 `backend/app/drawing.py::_rib_dimension_side_faces` 与 `_step_dimension_annotations`，回归为 `backend/tests/test_drawing.py::test_rib_length_and_height_require_two_unique_step_side_walls`。同步更新 `docs/contract.md`、`docs/architecture.md` 与 P7.4 接续记录；Project/API schema、前端和依赖未变。测试目录隔离项目库，`.local-data/` 未改；没有重跑全量 `make test`/`make build`。P7.4 保持 `[ ]`。下一步用真实 CNC STEP/PDF 审计 `opening.width`/`opening.height` 的局部边界映射；缺壁或共壁不唯一时保留来源索引。

## 2026-10-26：P7.4 opening.width/opening.height STEP 投影与相邻开口回退

- 从 enclosure fixture 构造实际 CNC 壳体开口（X=45、Z=12、宽20、高10 mm），分别测试 front/back 壁。每个版本由 `build_geometry` 导出并重新导入有效单实体 STEP；开口四张平面侧壁按 X/Z 边界、法向和面积唯一匹配，两侧面面积各20 mm²、上下边界面面积各40 mm²。两个尺寸页均取自同一最终轮廓，`pdftotext` 回读有公差尺寸、对应 STEP 参考尺寸与唯一映射状态。
- 添加第二个相邻开口（X=65 mm）后，CAD 将两个轮廓接成一个开口，原来的共用边和各自的顶部/底部边不能再独立匹配。两项开口各自的 `width`/`height` 共4条标注全部退回来源索引；7页 A3 PDF 保留逐项“STEP 平面侧壁不能唯一匹配”原因。
- Front/back PDF 各8页 A3，合并边界 PDF 7页 A3。前壁文件 `.artifacts/pdf-qa/pytest-opening-dimensions-full-regression-20261026/test_opening_width_and_height_0/opening-front.pdf`，后壁 `opening-back.pdf`，共壁 `touching-openings-source-only.pdf`（均在同一目录）。`pdftotext -layout` 已核对尺寸/状态；Poppler 75 dpi目检 `.artifacts/pdf-qa/opening-verified-front-4.png`、`opening-verified-front-5.png`、`opening-verified-touching-7.png`，轮廓、标注和来源表均无裁切/重叠。STEP SHA-256：front `c2f81b6725c176f63fb493545a7324ebdebe9588ad441f4146b3e368b8898906`；back `6f272b9b25456ee372bd9296e12778e69a4f0041fb19e585ddc69e59a396b07c`；相邻开口 `bf9e1686f4de4cec5541d526a25610aa626d494811ee03d93b0a67c1ae29ab1d`。
- 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opening-dimensions-step-map-20261026 backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings` → **1 passed /1 Starlette-httpx 弃用提醒 /5.62s**。绘图套件与既有拔模壳体 STEP 回读 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opening-dimensions-full-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **49 passed /1 warning /96.71s**；`git diff --check` 通过。
- 修改入口为 `backend/app/drawing.py::_opening_dimension_side_faces`、`_step_dimension_annotations` 和 `_draw_step_dimension_page`；同版前后壁与合并开口 PDF 回归位于 `backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings`。更新了 contract、architecture 与 P7.4 接续点；Project/API schema、前端和依赖未变。测试使用隔离目录，`.local-data/` 未改；未运行全量 `make test`/`make build`。P7.4 保持 `[ ]`。下一步用真实 CNC STEP/PDF 审计 `shell.wall_thickness`/`shell.floor_thickness`；最终 STEP 截面无法唯一匹配时保留来源索引。

## 2026-10-26 补充：P7.4 默认1°拔模下开口尺寸映射

- 将前述开口用例改为壳体默认 `draft_angle=1°` 后复验。STEP 四张开口侧壁仍是平面，但外侧 Y 边界随高度偏移，面积也不等于零拔模矩形；映射器现在按实际拔模偏移和四面面积分别匹配左右边界及上下边界。前/后壁 `opening.width=20 mm` 与 `opening.height=10 mm` 均唯一映射；相邻开口合并后四项仍因边界/面积不唯一回退来源索引。
- 定向测试 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opening-dimensions-step-map-20261026 backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings` → **1 passed /1 Starlette-httpx 弃用提醒 /5.77s**。加入拔模偏移校验后的最终相关回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opening-draft-aware-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **49 passed /1 warning /97.31s**；`git diff --check` 通过。
- 最终8页 front/back PDF 与7页相邻开口 source-only PDF 位于 `.artifacts/pdf-qa/pytest-opening-draft-aware-regression-20261026/test_opening_width_and_height_0/`。`pdftotext -layout` 核对了尺寸和映射状态；Poppler 75 dpi目检 `.artifacts/pdf-qa/opening-draft-front-4.png`、`opening-draft-front-5.png` 与 `opening-draft-touching-7.png`，轮廓/引线/索引行无裁切或重叠。STEP SHA-256：front `388da5b594fb41b7db713fabfb9651d15d697fd6c8afbe394e31fb3ef6bc9ba0`；back `8b30ef79b6af060658a09d3052e95cf03df760886e8bfdb083ba1dcfc1cb0574`；合并开口 `08204fb9647c6c747de308002bdfc31f61e6ce20bd5e18ff9a30f64419d0e233`。
- 生产入口仍为 `backend/app/drawing.py::_opening_dimension_side_faces` 与 `_step_dimension_annotations`；CAD、API schema、前端及依赖未改。测试使用隔离项目库，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`；接续转到 `shell.wall_thickness`/`shell.floor_thickness` 的最终 STEP 截面唯一性审计。


## 2026-10-26：P7.4 壳体墙厚/底厚剖面映射与拔模开口贯穿修复

- `_shell_section_dimension` 从最终 STEP B-rep 在多个 X/Y 位置生成正交截面；`shell.wall_thickness` 在同一截面中匹配外/内壁线，`shell.floor_thickness` 匹配底面与底厚顶面线。1° 拔模 enclosure 的墙厚和底厚均唯一匹配，PDF 中为 2±0.1 mm。另以宽开口破坏前壁截面：墙厚按契约仅保留来源索引，底厚仍唯一投影。
- 同一 STEP 的 A3 PDF 共18页，截面投影位于第12/13页；壳体参数详图和尺寸线位于第2页。文本提取确认两项 2±0.1 mm 尺寸、映射状态与同版 STEP SHA。Poppler 75 dpi 目检 `.artifacts/pdf-qa/shell-final-detail-02.png`、`shell-final-projection-12.png` 和 `shell-final-projection-13.png`，尺寸线、剖面轮廓和标签清晰无裁切。PDF：`.artifacts/pdf-qa/pytest-shell-thickness-final-regression-20261026/test_shell_thickness_annotatio0/shell-thickness-sections.pdf`；STEP SHA-256 `eeb79d663fba84c20a623725ba81ab9db619bf332f6a923e00648d42d0224eba`；PDF SHA-256 `8ac0b5e287a9cf6e3c4e482c98bd6ad99cccdd7bc3ee59610ec729508cdffd4b`。
- 被遮挡用例 PDF 的来源索引第18页明确标注墙厚“最终 STEP 截面不能唯一匹配”，底厚仍显示唯一映射；Poppler 75 dpi 目检 `.artifacts/pdf-qa/shell-final-obstructed-page18-18.png` 通过。文件 `.artifacts/pdf-qa/pytest-shell-thickness-final-regression-20261026/test_shell_thickness_annotatio0/wall-obstructed-source-index.pdf`；遮挡 STEP SHA-256 `4f09b97c9665c05c0357d2781f533a3c38a150ca1d7e0ffef42d72b291a57071`；PDF SHA-256 `d34401a7aee7b9c567e634b79137204b5ec94f217175a2c321c9ab607adf53b3`。
- 修复了 1° 拔模壳体 opening cutter：旧的常深度盒形刀具在内壁拔模后会留下局部残料；新轮廓按高度跟随内壁斜面，并有贯穿余量。前/后壁实际最终 STEP 探针验证 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drafted-opening-through-wall-20261026 backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall` → **2 passed /2.22s**。
- 综合定向回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shell-thickness-and-opening-boundary-20261026 backend/tests/test_drawing.py::test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf backend/tests/test_drawing.py::test_shell_thickness_annotations_map_full_enclosure_step_sections backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall` → **5 passed /1 Starlette-httpx 弃用提醒 /38.55s**。最终绘图和 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shell-thickness-final-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py` → **78 passed /1 warning /136.78s**。
- 修改入口：`backend/app/drawing.py::_shell_section_dimension`、`_step_dimension_annotations`、`_draw_step_dimension_page`，`backend/app/cad.py` opening feature cutter；回归位于 `backend/tests/test_drawing.py::test_shell_thickness_annotations_map_full_enclosure_step_sections` 与 `backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall`。同步更新 contract/architecture；API、Project schema、前端和依赖未改。测试使用隔离项目库，`.local-data/` 未改。P7.4 保持 `[ ]`；本轮未运行全量 `make test` 或 `make build`。下一步审计 `rib.thickness` 在最终 STEP 顶面的唯一映射。


## 2026-10-26：P7.4 零拔模 CNC rib.thickness STEP 顶面映射

- 扩展筋肋详图到 `rib.thickness`：根据筋肋轴向从最终 STEP 中唯一匹配水平顶面，核对平面法向、顶面 Z、完整局部边界与面积。80×1.2 mm 的 X 向和 Y 向筋肋均映射到实际面积96 mm²的 STEP 平面，并各自生成1.2±0.1 mm俯视尺寸及实际 STEP 80 mm 长度；含共面接触结构时不能独立匹配的厚度不生成引线。
- X 向单筋 A3 PDF 共9页，厚度投影第6页；文本提取确认1.2±0.1 mm 与80 mm实测长度。Poppler 90 dpi目检 `.artifacts/pdf-qa/rib-thickness-final-page6-6.png` 和直接视图 `.artifacts/pdf-qa/pytest-rib-thickness-step-map-20261026/test_rib_dimensions_require_un0/rib-thickness-projection.png`，轮廓、标注和比例说明清晰。PDF `.artifacts/pdf-qa/pytest-rib-thickness-step-map-20261026/test_rib_dimensions_require_un0/single-rib-length.pdf`，STEP SHA-256 `399143c32b7940397b3419ca413c02c4b3ec71650c88b6b2b66fdecd7e9e3c0a`，PDF SHA-256 `1a1ad10826aa17d4cb614d9062f0e377dff88f977402e7b842f5fef9756fcb53`。Y 向 STEP SHA-256 `2ec763f12a659d91df65cc61e8f20cbc55f20ff06f38ca63cd6107c0e77d7f5a`，PDF SHA-256 `1390e597ef5a0db047f4a68a871b560dfabc429fcdb13199161ede6353605a0e`。
- 相邻共面筋肋的 STEP 将顶部平面合并；两根筋的 `length`、`height` 与 `thickness` 全部保留在来源索引，5条记录都明确说明 STEP 平面壁不能唯一匹配。7页 A3 PDF 第7页经 Poppler 75 dpi目检 `.artifacts/pdf-qa/rib-thickness-touching-page7-7.png`，索引行完整无裁切；STEP SHA-256 `0e09c34e3fc7650d3b00ba185dfb52f274a2e544889c2bd9ce9ab890904f7cf3`，PDF SHA-256 `909cb50f52db6683deb222b27bf7b383760477bcaa7b0bdc447429795501a859`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rib-thickness-step-map-20261026 backend/tests/test_drawing.py::test_rib_dimensions_require_unique_step_walls_and_top_face` → **2 passed /1 Starlette-httpx 弃用提醒 /6.85s**。最终绘图与拔模壳体回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rib-thickness-final-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **53 passed /1 warning /128.52s**。
- 修改入口为 `backend/app/drawing.py::_rib_dimension_side_faces`、`_step_dimension_annotations` 和 `_draw_step_dimension_page`；测试扩大为 X/Y 两向实际建模、STEP/PDF投影及共面合并回退。同步更新 contract/architecture 与 P7.4 记录；API、Project schema、前端和依赖未改。测试使用隔离项目库，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步审计 `boss.height` 的同版 STEP 圆柱壁唯一映射。


## 2026-10-26：P7.4 零拔模 CNC boss.height STEP 圆柱壁映射

- 零拔模壳体的 `boss-1.height=9 mm` 通过同一最终 STEP 的外圆柱壁映射；该壁以螺丝柱中心、半径、轴向范围和完整侧壁面积唯一匹配。A3 投影页显示 `9±0.1 mm` 与实际 STEP 外径 Ø7 mm；PDF 参数来源索引显示三项 boss 外径、孔径、高度均已唯一映射。将壳体拔模从0°改为1°后，外圆柱变为锥面，外径、孔径和高度都退回索引并分别说明原因。
- 零拔模 A3 PDF 共19页：boss 高度投影第14页，来源索引第19页。文本提取确认 `boss-1.height 9±0.1 mm`、Ø7 mm STEP 参考外径和同版 STEP SHA。Poppler 90 dpi目检 `.artifacts/pdf-qa/boss-height-final-projection-page14.png` 与75 dpi索引页 `.artifacts/pdf-qa/boss-height-final-index-page19.png`，尺寸线和映射说明清晰。PDF `.artifacts/pdf-qa/pytest-boss-height-final-regression-20261026/test_zero_draft_boss_diameters0/boss-outer-diameter.pdf`；STEP SHA-256 `eb6b1bc8f46704b67e4e0f31b06a3b6fcbd600d0ce646b5a36250a4fe1110fd5`；PDF SHA-256 `25d8aaa5cff6f75dcb3ca7efe87dddf288e79e9da7117f3350be4683d5db134b`。
- 拔模版 A3 PDF 共16页，来源索引第16页；文本提取及 Poppler 75 dpi目检 `.artifacts/pdf-qa/boss-height-drafted-index-page16.png` 确认高度原因写明“壳体拔模会使螺丝柱侧壁成为锥面”。最终 STEP SHA-256 `64e4707052aa46f28b6b885d8594964666c8745e4f68ffd30a693b9086b32975`；PDF SHA-256 `7eacd295cc7fd4530a10da87192111612440e7d2bcef75a71025931c86a16501`。
- 定向 API/STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-boss-height-step-map-20261026 backend/tests/test_drawing.py::test_zero_draft_boss_diameters_map_step_cylinders_and_draft_stays_source_only` → **1 passed /1 Starlette-httpx 弃用提醒 /10.79s**。最终绘图与拔模壳体回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-boss-height-final-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **53 passed /1 warning /128.58s**。
- 修改入口为 `backend/app/drawing.py::_step_dimension_annotations` 和 `_draw_step_dimension_page`；沿用 `_boss_diameter_cylinder_face` 按外径匹配完整外圆柱壁，再以其侧投影标注高度。同步更新 contract/architecture 与 P7.4 接续记录；API、Project schema、前端及依赖未改。测试库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步审计 `shell.corner_radius` 在同版最终 STEP 中的唯一曲面匹配。


## 2026-10-26：P7.4 零拔模 shell.corner_radius STEP 圆柱角壁映射

- 对零拔模 enclosure 的四个外圆角，在最终 STEP 中逐个匹配圆柱半径4 mm、角圆心、完整 Z 轴范围0–40 mm和四分之一圆柱面积；只有四处均唯一时才输出同版 STEP 局部俯视页。PDF 的真实圆弧轮廓带 R4±0.1 mm 引线，来源索引标为唯一映射。1° 拔模时外角侧壁转为锥面，标注安全回退索引并说明原因。
- 零拔模 A3 PDF 共6页，shell 圆角投影第3页，Poppler 90 dpi目检 `.artifacts/pdf-qa/shell-corner-radius-final-page3-fixed.png`；引线落在左上外角弧附近，没有遮住轮廓或标签。文本提取确认 R4±0.1 mm、1.93647:1比例和同版 STEP SHA。PDF `.artifacts/pdf-qa/pytest-shell-corner-radius-final-regression-20261026/test_shell_corner_radius_requi0/shell-corner-radius.pdf`；STEP SHA-256 `305bdf13828e23ba80dec5671b8fc14c517ef0ddd14909cc14f922f192f0fed3`；PDF SHA-256 `af73ce6c67959944069ba4ef3d0dce3d169bcbe71a41d5d2fc54eed96d3848f9`。
- 拔模 source-only PDF 共5页，第5页经 Poppler 75 dpi目检 `.artifacts/pdf-qa/shell-corner-radius-drafted-index-page5-fixed.png`，回退原因为壳体拔模使外圆角成为锥面。STEP SHA-256 `6033ddc0447f57b8d1196897707523e3684a4773c501eb345f2afb3096fa8a86`；PDF SHA-256 `9f46236b27672024d5da6abb9c8db6cae962b999c6e8d474e4785f9f6714352b`。
- 定向真实 STEP/PDF `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shell-corner-radius-step-map-20261026 backend/tests/test_drawing.py::test_shell_corner_radius_requires_four_unique_step_cylinders` → **1 passed /1 Starlette-httpx 弃用提醒 /4.06s**。调整引线后 boss、rib、shell corner 对照回归 → **4 passed /1 warning /16.96s**。最终绘图与拔模壳体回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-shell-geometry-final-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **54 passed /1 warning /130.39s**。
- 修改入口为 `backend/app/drawing.py::_shell_corner_radius_faces`、`_step_dimension_annotations` 和 `_draw_step_dimension_page`；新增真实 STEP/PDF 回归 `backend/tests/test_drawing.py::test_shell_corner_radius_requires_four_unique_step_cylinders`。同步更新 contract/architecture 与 P7.4 接续点；API、Project schema、前端和依赖未改。测试库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步审计 `shell.draft_angle` 从最终同版 STEP 外锥面唯一恢复的边界。


## 2026-10-27：P7.4 正拔模 shell.draft_angle STEP 截面映射

- `shell.draft_angle=1°` 使用最终同版 STEP 中前/后外壁线核对；在五个不同 X 位置取截面，要求至少三个截面都各自唯一包含两条从底面到顶面的外壁斜线，且两壁实测角均与参数相符。通过时生成真实截面角标 `1°±0.1°`。大开口遮挡所有采样截面中的外壁后，PDF 仅保留参数索引并写明最终 STEP 斜线无法在多位置截面唯一匹配。零拔模角当前保留来源索引。
- 正常 A3 PDF 共6页，STEP 截面投影第3页；`pdftotext` 确认角度和映射状态。Poppler 90 dpi目检 `.artifacts/pdf-qa/shell-draft-angle-final-page3.png`，剖面轮廓与角标可读，无裁切。PDF `.artifacts/pdf-qa/pytest-shell-draft-angle-step-map-20261026/test_shell_draft_angle_require0/shell-draft-angle.pdf`；STEP SHA-256 `a78ab10d91deefabfac9b4768aad680c7b7197266209c4ab80c6cc41a653de05`；PDF SHA-256 `44937c0421757c75c8e351c7e2a81ad58af7ae712f31b3f9406d23fb35af62d7`。
- 遮挡样例 A3 PDF 共6页，来源索引第6页经 Poppler 75 dpi目检 `.artifacts/pdf-qa/shell-draft-angle-obstructed-index-page6.png`，回退原因无裁切；STEP SHA-256 `4011850e8d8ac1200e19bca6ccad08d9155b0c6458401ed931488c8938726e2d`；PDF SHA-256 `0b400dcb9e2a5afdce9b949fd89d0e5330227e10416c2b1b787ead22ea9ca2fe`。
- 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shell-draft-angle-step-map-20261026 backend/tests/test_drawing.py::test_shell_draft_angle_requires_unique_outer_walls_across_step_sections` → **1 passed /1 Starlette-httpx 弃用提醒 /11.86s**。最终绘图与拔模壳体回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-shell-draft-final-regression-20261026 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **55 passed /1 warning /139.72s**。
- 修改入口为 `backend/app/drawing.py::_shell_section_dimension` 的 `draft_angle` 分支、`_step_dimension_annotations` 和 `_draw_step_dimension_page`；新增 `backend/tests/test_drawing.py::test_shell_draft_angle_requires_unique_outer_walls_across_step_sections`，以实际 CAD/STEP/PDF覆盖正拔模和宽开口遮挡回退。同步更新 contract/architecture 与计划接续点；API、Project schema、前端、CAD生成及依赖未变。测试库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步审计 opening 的 `x`/`z` 定位尺寸与最终 STEP 开口边界的唯一匹配。


## 2026-10-27：P7.4 opening.x/opening.z 最终 STEP 定位尺寸

- 在1°拔模 enclosure 上，将开口设置为 `x=45`、`z=12`、`width=20`、`height=10 mm`，front/back 两个开口面均由同一最终 STEP 唯一匹配四张边界平面壁。PDF 除开口宽/高外，`opening.x` 从局部 X=0 原点量到开口左边界，`opening.z` 从局部 Z=0 底面量到开口下边界；均按局部正视投影生成 45±0.1 mm 与12±0.1 mm定位尺寸。定位投影显示整个最终 shell 轮廓及开口边界，同版 STEP SHA 写入页眉。
- front/back A3 PDF 各10页；定位页为第6/7页。Poppler 90 dpi目检 front `.artifacts/pdf-qa/opening-x-location-page6-final.png`、`opening-z-location-page7-final.png`，以及 back `.artifacts/pdf-qa/opening-back-x-location-page6.png`、`opening-back-z-location-page7.png`；X尺寸水平、Z尺寸垂直，端点与前视完整壳体及开口轮廓一致。Front STEP SHA-256 `d618bc6f4e4b00a663341ef22986a84049cf559c5af9401fe230803e0b5db6b7`，PDF SHA-256 `c855e0d64e536b2434db3783ca560dd83b01ef2b1560de91c68a3c89bca6b200`；back STEP SHA-256 `b810193f5c1fcd82fd1020e5d39edeebbfc255463f0275cc1b71964a9b523df1`，PDF SHA-256 `df701e25a29c4f3c2965361b04db9908af273b7c364754a08aaca4b6968e7386`。
- 两个相邻开口共边后，CAD/STEP 不再保留四张可独立匹配的边界壁；两项开口的 width、height、x、z 共八项全部回退来源索引。7页 source-only A3 PDF 第7页经 Poppler 75 dpi目检 `.artifacts/pdf-qa/opening-position-touching-index-page7.png`，八条回退原因清晰且无裁切。STEP SHA-256 `4b44fb33d9db2abac93cd0096763c5db4eec1c4fb2a70e23c00dd5feed399e01`，PDF SHA-256 `519c829ee0bb3af073b559e63d18ab93fd17ad759e0f66d29facd344e6a25deb`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opening-position-dimensions-20261027 backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings` → **1 passed /1 Starlette-httpx 弃用提醒 /6.80s**。最终绘图和相关壳体 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opening-position-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **55 passed /1 warning /140.87s**。
- 修改入口为 `backend/app/drawing.py::_step_dimension_annotations`、`_draw_step_dimension_page` 与现有 `_opening_dimension_side_faces`；测试扩展 `backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings` 覆盖前/后壁四种尺寸、STEP projection和相邻开口安全回退。Project/API schema、前端及 CAD 生成模型未变；测试数据库隔离、`.local-data/` 未改。P7.4 保持 `[ ]`；未运行全量 `make test`/`make build`。下一步审计 `rib.x`/`rib.y` 定位尺寸的最终 STEP 唯一性。


## 2026-10-27：P7.4 零拔模 CNC rib.x/rib.y 最终 STEP 定位尺寸

- 从 enclosure fixture 分别构建 X 向与 Y 向单筋肋（位置非零），实际导出并重新导入有效单实体 STEP。定位尺寸通过同版 STEP 筋肋顶面边界唯一匹配及完整外壳俯视轮廓，从壳体局部 XY 原点量到参数 x/y；X 向与 Y 向筋肋均核对两组 constraint points、最终尺寸 20/30 mm 或 20/10 mm 和 150×100 mm 局部视图范围。
- 单筋 STEP/PDF：X 向 STEP SHA-256 `6690b4be52eadf1388755ba4734f9dbce85a2b1377d96c2eecea06da86628f70`，PDF SHA-256 `4a5054f2c4b4c7b5e0fd133f88977a17409a4e6a8be0506ebe5a7fc2a3588377`；Y 向 STEP SHA-256 `9fea1113a9233c7d78e7596760b283c2d53f28e5720f61a134a15ec04a61eca1`，PDF SHA-256 `1e3063d872a8628b64146db91a92f7ba21eb6490be871a6cd30ea862bdd5f81b`。两份 A3 PDF 各11页；`pdftotext` 核对五项唯一映射、定位值及公差。Poppler 100 dpi目检 `.artifacts/pdf-qa/rib-position-pdf-07.png`、`rib-position-pdf-08.png`，尺寸箭头分别水平/垂直落到局部原点，轮廓与标注可读。
- 将第二根筋肋贴邻布置后，实际 STEP 顶面合并；首根筋肋的 `length`/`height`/`thickness`/`x`/`y` 加第二根的 `length`/`thickness`/`x`/`y` 共9项均只保留来源索引，PDF逐项写明侧壁或顶面边界不能唯一匹配。两方向的 source-only STEP/PDF 均由真实几何生成：X 向 SHA 分别为 `7b04ea8facac134c063f99b8a1bdbeaa6bfb696bcc4011224d08f95f00228f31` / `cd5ffc95b467ca40a80bfacfc3e7021813ffa19abfa13fdf2eed592513e6d09d`；Y 向为 `ee90dfb484617621c99a7e54ee8a400663056c5bef50d4e2c633cb0407cc1824` / `827dca10f483612d3e99ad3f30c18bc01e2cef5f45fc50417d8bddb781ffc694`。PDF均7页；Poppler 100 dpi目检 `.artifacts/pdf-qa/rib-touching-source-index-7.png`，九行来源索引清晰、无裁切。
- 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rib-position-dimensions-20261027-passed backend/tests/test_drawing.py::test_rib_dimensions_require_unique_step_walls_and_top_face` → **2 passed /1 Starlette-httpx 弃用提醒 /7.83s**。最终绘图及相关 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-rib-position-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **55 passed /1 Starlette-httpx 弃用提醒 /141.63s**。
- 修改入口为 `backend/app/drawing.py::_step_dimension_annotations` 与 `_draw_step_dimension_page`；真实 X/Y STEP、PDF、相邻共面回退断言位于 `backend/tests/test_drawing.py::test_rib_dimensions_require_unique_step_walls_and_top_face`。同步更新 contract、architecture 与 P7.4 接续点；API、Project schema、前端和依赖未变。P7.4 保持 `[ ]`。


## 2026-10-27：P7.4 零拔模 CNC boss.x/boss.y 最终 STEP 定位尺寸

- 扩展 API/PDF 回归为 `boss-1` 添加外径、孔径、高度、X/Y 定位五项标注。零拔模 enclosure 最终 STEP 中，外圆柱面与孔圆柱面都按轴线中心、半径、轴向范围和面积唯一匹配；从同版完整壳体俯视图及局部 XY 原点分别画到螺丝柱中心的 X/Y 定位尺寸。两项均为 10±0.1 mm，PDF 页眉绑定对应修订 STEP SHA，索引记录五项唯一映射。
- 正常 A3 PDF 共21页，X/Y定位页为第15/16页；Poppler 100 dpi目检 `.artifacts/pdf-qa/boss-position-map-15.png`、`boss-position-map-16.png`，尺寸箭头分别水平/垂直落到左下螺丝柱中心，壳体、四柱轮廓与标注无裁切。STEP SHA-256 `6d53163310db737e42a2aacae5b6231ec567cb265bc18bd2779f191d59397fd0`；PDF SHA-256 `9469e28bef492eed370797d6cc5aba069062804e97360abb9ff7da3f9fa66ebf`。
- 将第二个螺丝柱放到相同 X/Y 后，最终 STEP 仍可生成，但两个特征共享同一位置；`boss-1.x`/`boss-1.y` 都回退来源索引。19页 A3 PDF 第19页经 Poppler 100 dpi目检 `.artifacts/pdf-qa/boss-position-duplicate-index-19.png`，两项原因均明确写为重复螺丝柱位置不能唯一对应 STEP 圆柱壁。重复柱 STEP SHA-256 `7e553872d7b9f96a6cec317b1603cf690a692de061748aa664a1175e3f8ba011`；PDF SHA-256 `28bf39e2b52641e303f3892f87e9e559c69337aab1214eec870fe7440606ca96`。
- 壳体拔模改为1°后，内外圆柱变锥面；boss 外径、孔径、高度、X/Y 五项均只保留来源索引。16页 A3 PDF 第16页经 Poppler 100 dpi目检 `.artifacts/pdf-qa/boss-position-draft-16.png`，五条原因清晰无裁切。STEP SHA-256 `f28270cc542c4ad8806b8c1847aaef6cda19b56d1f55c9963e10734ac7307393`；PDF SHA-256 `c0ce4e538a7eb08145ef709f462e85d2bde516e0df2a243f42642e64aa6bbb6a`。
- 定向 API/STEP/PDF回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-boss-position-dimensions-20261027-pdf-check backend/tests/test_drawing.py::test_zero_draft_boss_diameters_map_step_cylinders_and_draft_stays_source_only` → **1 passed /1 Starlette-httpx 弃用提醒 /14.31s**。最终绘图与相关壳体 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-boss-position-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **55 passed /1 Starlette-httpx 弃用提醒 /146.01s**。
- 修改入口为 `backend/app/drawing.py::_step_dimension_annotations` 和 `_draw_step_dimension_page`，回归扩展 `backend/tests/test_drawing.py::test_zero_draft_boss_diameters_map_step_cylinders_and_draft_stays_source_only`。同步更新 contract、architecture 与 P7.4 接续点；Project/API schema、前端和依赖未改。P7.4 保持 `[ ]`。


## 2026-10-27：P7.4 CNC pocket.x/pocket.y 最终 STEP 局部定位

- 使用非零来源包围盒 `[10,20,30]` 的实际 CNC STEP，腔槽参数 `x=1`、`y=2`。同版 STEP 底面通过局部边界、圆角轮廓、范围和面积唯一匹配后，PDF 在完整零件俯视图中从来源边界原点量到腔槽起点，分别标注1±0.1 mm与2±0.1 mm。实例绕局部 Z 轴45°旋转和绕任意轴倾斜后仍恢复零件局部 XY 尺寸；移除局部边界时五项腔槽尺寸均不映射。
- 正常 A3 PDF 共10页；`pocket.x`/`pocket.y`定位页为第6/7页。Poppler 100 dpi目检 `.artifacts/pdf-qa/pocket-position-pdf-06.png`、`pocket-position-pdf-07.png`，X/Y箭头水平/垂直连到腔槽起点，视图比例与标注清晰。STEP SHA-256 `d94bf319255ab0cb2ece5589903e318a178ec88d9458144ce642fc84c3aa68f2`；PDF SHA-256 `80474ffbc3364c6c60c9862b94c26f4137ffeba0ea4dadb5c9a0f63664016128`。
- 给当前 pocket 增加同参数重复特征后，STEP 几何保持等价，但底面被两个特征共同认领；`length`、`width`、`corner_radius`、`x`、`y` 五项全部只列参数索引。6页 A3 PDF 第6页经 Poppler 100 dpi目检 `.artifacts/pdf-qa/pocket-position-duplicate-index-6.png`，五项回退原因明确说明 STEP 底面/圆角侧壁不能唯一对应。STEP SHA 同上；重复 pocket source-only PDF SHA-256 `72517b4ee69b696c88a047497efaf4498d66bf34a36bc9cf2b90ef237fbbd68d`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-pocket-position-final-targeted-passed-20261027 backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces backend/tests/test_drawing.py::test_duplicate_pocket_features_refuse_to_claim_the_same_step_bottom_face` → **2 passed /1 Starlette-httpx 弃用提醒 /4.40s**。最终绘图与相关壳体 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-pocket-position-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **55 passed /1 warning /147.81s**。
- 修改入口为 `backend/app/drawing.py::_step_dimension_annotations` 与 `_draw_step_dimension_page`；测试扩展 `backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces` 和 `test_duplicate_pocket_features_refuse_to_claim_the_same_step_bottom_face`。contract、architecture和P7.4接续点已同步；API/Project schema、前端和依赖未改，`.local-data/` 未改。P7.4 保持 `[ ]`；未运行全量 `make test`/`make build`。


## 2026-10-27：P7.4 CNC counterbore.x/counterbore.y 最终 STEP 定位

- 在非零来源边界 `[10,20,30]` 的真实 CNC STEP 沉孔上增加孔径、沉孔径/深度、总深度及 X/Y 六项标注。X/Y 定位只有同版 STEP 的孔圆柱和启用时的沉孔圆柱都按半径、局部位置、轴向范围与面积唯一匹配后才出图；尺寸从局部 XY 边界原点量到孔轴线中心，数值分别为10±0.1 mm。绕 Z 轴45°旋转和任意轴倾斜后仍由同版 STEP恢复零件局部视图。
- 正常 A3 PDF 共11页，定位页为第7/8页；Poppler 100 dpi目检 `.artifacts/pdf-qa/counterbore-position-pdf-07.png`、`counterbore-position-y-pdf-08.png`，X/Y箭头分别水平/垂直连至沉孔中心。STEP SHA-256 `dc9febc359fffd3391796271f18f6b9906f23699b6fea59d970bfab84dfb945c`；PDF SHA-256 `82803e6e537fc7bed3d814b0dbfa5089d5003bdb26ad7642ae986ba4361e78d2`。
- 添加同参数重复沉孔后，六项标注都只列来源索引，不重复认领孔或沉孔圆柱面。6页 A3 PDF 第6页经 Poppler 100 dpi目检 `.artifacts/pdf-qa/counterbore-position-duplicate-index-6.png`，六条回退说明清晰。重复沉孔 STEP SHA 同上；source-only PDF SHA-256 `1718a440b1f60bb679630fcef0d35a8bfa096fbba717fb2e7705a69b9296c7f3`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-position-dimensions-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /4.53s**。最终绘图与相关壳体 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-position-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **55 passed /1 warning /149.13s**。
- 修改入口为 `backend/app/drawing.py::_step_dimension_annotations` 和 `_draw_step_dimension_page`；真实几何、姿态、完整 PDF及重复沉孔回退覆盖于 `backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces`。contract、architecture和P7.4接续点已同步；API/Project schema、前端和依赖未改，`.local-data/` 未改。P7.4 保持 `[ ]`；未运行全量 `make test`/`make build`。


## 2026-10-27：P7.4 导入钣金显式平板尺寸映射

- 为 `sheet_blank.length/width/thickness` 启用现有同版 STEP 局部跨度唯一匹配。导入 STEP 钣金件以其 `local_bbox` 和实例位姿还原到来源局部轴；100×60×2 mm 平板在任意轴倾斜后仍各自映射一次。60×20×20 mm 平板中，宽和厚同为20 mm，二者回退来源索引，长度60 mm仍唯一。
- 正常 A3 PDF 共8页，尺寸投影第3–5页，来源索引第8页；Poppler 100 dpi目检 `.artifacts/pdf-qa/sheet-blank-dimensions-3.png`、`sheet-blank-dimensions-4.png`、`sheet-blank-dimensions-5.png`、`sheet-blank-source-index-8.png`。STEP SHA-256 `880cbba5c439d5a9894f60ab3462e85b16fd6cea2b6ede8b82d3fb00c9b8e2ee`；PDF SHA-256 `c08b635ab2ab5299ce12ed45759d05a762dc63dbe404d5d8e989ae9b31b9229d`。歧义 A3 PDF 共6页，来源索引第6页目检 `.artifacts/pdf-qa/sheet-blank-ambiguous-index-6.png`；STEP SHA-256 `2973797acf0cc9c842059031e15d32b1555a703e4138d59ee67a94134daeabc4`；source-only PDF SHA-256 `707d9831cb77328d045eee8b21749113c41dd7831c7816fc93f3f4bf371f1166`。
- 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-blank-step-dimensions-20261027 backend/tests/test_drawing.py::test_imported_sheet_blank_dimensions_map_unique_local_step_axes` → **1 passed /1 Starlette-httpx 弃用提醒 /3.57s**。绘图与相关壳体 CAD 回归已被后续 sheet_cutout 最终回归覆盖（见下一节）。契约、架构和开发计划已同步；API/Project schema/前端未改，`.local-data/` 未改，全量 `make test`/`make build` 未运行。


## 2026-10-27：P7.4 钣金 sheet_cutout.x/y 最终 STEP 定位

- `sheet_cutout.x/y` 仅在同版最终 STEP 的孔圆柱壁，或矩形/圆角槽全部平面与角部圆柱侧壁按位置、方向、范围和面积唯一匹配后，从平板局部 XY 原点生成定位尺寸。倾斜姿态先逆变换到零件局部坐标。圆角达到半宽/半长的退化槽暂回退；共边相邻槽使侧壁合并后，两槽的四个定位目标均只保留参数来源索引。
- 实际 STEP/PDF 定向样例包含中心(20,15)的 Ø8 mm 通孔和起点(50,30)的 24×10 mm、R2 mm圆角槽，实例绕任意轴倾斜。槽X/Y定位延长线分别落到圆角外轮廓左、下极值，避免从不存在的包围框角点引线。A3 PDF 共11页，孔/槽 X/Y 投影第5–8页；Poppler 100 dpi目检 `.artifacts/pdf-qa/sheet-cutout-position-05.png`、`sheet-cutout-position-06.png`、`sheet-cutout-position-07.png`、`sheet-cutout-position-08.png`。最终 STEP SHA-256 `77c02b54d1be4653ccf13df26fd594519cb664423b8af1f9bb0764624a9f1b72`；PDF SHA-256 `6a0cae60e173211f7081949b7ae984f1a31adb53a4d2d7be092f26637bf5d22b`。相邻槽 source-only A3 PDF 共7页，索引第7页目检 `.artifacts/pdf-qa/sheet-cutout-touching-index-7.png`；最终 STEP SHA-256 `96fa3f7b417a55a875ff3235d94564fe9fd815cfbcd4979ddddc08b0a1c8b3b6`；PDF SHA-256 `58c420909dc44f0e83fc38a33d6d74fabd0e0ac9bcba8894653bd1ac19c4697c`。
- 四工艺项目级 API/STEP/PDF 回归增加两个 sheet_cutout 公差目标，读回实际装配 STEP 后两项均唯一映射；99页 A3 PDF 中投影为第24/25页，并经 Poppler 100 dpi目检 `.artifacts/pdf-qa/sheet-cutout-api-24.png`、`sheet-cutout-api-25.png`。STEP SHA-256 `80ffecda642c3e1b0acb9e93a06e4dfb19863862bde0a9f73ebd565321733d09`；PDF SHA-256 `b607b1a90b8bd1b34c607f92f410975e2eeb4eb0bcf40de68b6a396c3bfc53f6`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-cutout-position-20261027 backend/tests/test_drawing.py::test_sheet_cutout_positions_map_unique_hole_and_slot_walls` → **1 passed /1 warning /3.99s**；项目 API 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-cutout-api-step-pdf-20261027 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed /1 warning /72.54s**；最终绘图/壳体 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-cutout-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **57 passed /1 Starlette-httpx 弃用提醒 /152.47s**。`git diff --check` 通过；测试库隔离、`.local-data/` 未改。全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。


## 2026-10-27：P7.4 钣金 sheet_cutout 尺寸与定位最终 STEP 映射

- `sheet_cutout.length/width/corner_radius` 与孔槽 `x/y` 仅在同版最终 STEP 侧壁唯一匹配后投影。孔的 `length` 按孔径 Ø 标注，映射唯一通孔圆柱壁；圆角槽的长宽尺寸分别沿轮廓 X/Y 极值，尺寸线端点落在槽外轮廓；R 引线基于唯一圆柱角壁。孔的圆柱面或槽的平面/角部壁被相邻槽合并后，两个槽各自的 x/y/length/width/corner_radius 共10项均只列来源索引。槽 `corner_radius >= width/2` 已由 SheetMetalCutoutParameters 验证器拒绝，无法提交成几何修订。
- 实际 STEP/PDF 定向样例包含中心(20,15)的 Ø8 mm 通孔和起点(50,30)的 24×10 mm、R2 mm圆角槽，实例绕任意轴倾斜。A3 PDF 共15页，位置投影第5–8页、尺寸投影第9–12页；Poppler 100 dpi目检 `.artifacts/pdf-qa/sheet-cutout-position-05.png` 至 `sheet-cutout-position-08.png` 及 `.artifacts/pdf-qa/sheet-cutout-size-09.png` 至 `sheet-cutout-size-12.png`。STEP SHA-256 `36c8a6c7af999353fcfbdb845bbaf62263da9da265355a669410538b01bc01ba`；PDF SHA-256 `da6341cb73513f91821abd35811ca1f9d1a7e3783db3a894fd4fd6c2b704089b`。相邻槽 source-only A3 PDF 共7页，索引第7页经 Poppler 100 dpi目检 `.artifacts/pdf-qa/sheet-cutout-touching-index-7.png`，十项全部保留回退原因；最终 STEP SHA-256 `f68ae62f604720f50bbdb6395379de374551fd6dcce06cf40b9f94bf232e0d9e`；PDF SHA-256 `bde72706b798396de28ad29cec7016f81f7f797dc3bbb64eb881db3cc8e61722`。
- 四工艺项目级 API/STEP/PDF 回归包含孔槽 x/y 和孔径三项公差目标，回读最终装配 STEP 后三项均唯一映射；100页 A3 PDF 中孔径投影为第26页，Poppler 100 dpi目检 `.artifacts/pdf-qa/sheet-cutout-size-api-026.png`。STEP SHA-256 `a19ea1bf75b3ee224848fe7e999596f30e6e6f68d7bb2e2af44ec17a3a97e7a8`；PDF SHA-256 `c8c1e405234d225bcf0e28bb2e6065f9f6324705d3c75a3264bcb97c1adfba40`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-cutout-size-dimensions-20261027 backend/tests/test_drawing.py::test_sheet_cutout_positions_map_unique_hole_and_slot_walls` → **1 passed /1 Starlette-httpx 弃用提醒 /4.81s**；API/STEP/PDF 集成 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-cutout-size-api-step-pdf-20261027 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed /1 warning /73.51s**；最终绘图/壳体 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sheet-cutout-sizes-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip` → **57 passed /1 warning /152.42s**。`git diff --check` 通过；测试库隔离，`.local-data/` 未改。全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。


## 2026-10-27：P7.4 根钣金平板与 component envelope 标注边界

- 根件 `sheet_blank` 同版 STEP 跨度映射以 100×60×2 mm 平板和任意轴姿态实测，length/width/thickness 三项唯一恢复为零件局部 X/Y/Z，并生成同版 PDF 定位尺寸页。A3 PDF 共8页，三项投影第3–5页；Poppler 100 dpi目检 `.artifacts/pdf-qa/root-sheet-dimension-3.png`、`root-sheet-dimension-4.png`、`root-sheet-dimension-5.png`。STEP SHA-256 `5a5b8af4dd4e18d472d8ddfcebe9c9ed0606a4e2973e0fb9590e1598f2c60a1b`；PDF SHA-256 `a05aa820337cfddcb862065b44e0504c8dfc6c2d92b3aedf4fb39e1f452308c1`。
- 审计确认 `component` 是碰撞检查用的 `envelope`；`build_geometry` 把 `kind=envelope` 从最终物理 STEP 的 `physical_shapes` 排除。因此，component 的 length/width/height 不会宣称映射到 STEP，而是在图纸索引中写明“component 是器件包络，不包含在最终物理 STEP”。已有参数详图继续按包络参数展示。定向映射/索引回归与组件干涉、最终 STEP 体积核对共 **3 passed /1 Starlette-httpx 弃用提醒 /4.18s**。
- 最终绘图及壳体/组件 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-component-root-sheet-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip backend/tests/test_cad.py::test_exact_component_interference_including_rounded_wall` → **60 passed /1 warning /153.55s**。`git diff --check` 通过；测试库隔离、`.local-data/` 未改。全量 `make test`/`make build` 未运行。组件包络尺寸保持参数索引，不改变当前 STEP 导出语义；P7.4 仍保持 `[ ]`。

## 2026-10-27：P7.4 近同深度重复 profile 的 STEP 侧壁回退

- `_duplicate_profile_feature` 原先要求重复 cut/hole 的 `length` 精确相等，但 profile 曲线签名用 `abs_tol=1e-4 mm`，最终 STEP 面匹配还结合 `rel_tol=1e-7`。真实 CAD 圆孔导出并回读 STEP 后，两个不同草图的切深 `30` 与 `30.000005` 会让两组孔深/半径标注重复认领同一圆柱面；已复现并将深度比较改为 `math.isclose(..., rel_tol=1e-7, abs_tol=1e-4)`。修复后四项都只进入参数来源索引。
- 测试扩展 `backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_refuse_to_claim_the_same_step_faces` 覆盖 10,000 mm 尺度内/外相对容差边界，并由 `backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` 断言近深度下两组特征都回退且实际生成 source-only PDF。定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-near-depth-profile-relative-final-recheck-20261027 backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_refuse_to_claim_the_same_step_faces backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` → **2 passed /1 Starlette-httpx 弃用提醒 /3.34s**；完整回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-near-depth-profile-relative-final-20261027 backend/tests/test_drawing.py` → **56 passed /1 warning /150.90s**。
- 修改入口：`backend/app/drawing.py::_duplicate_profile_feature`、`backend/tests/test_drawing.py`。`git diff --check` 通过；测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步继续审计其它重复/同曲线 profile 与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 倾斜矩形 cut.length 最终 STEP 映射

- 扩展 `backend/tests/test_drawing.py::test_tilted_single_rectangle_maps_entity_dimensions_and_rejects_missing_wall`：任意轴倾斜的 XY 矩形切削深度 5 mm 在最终 STEP 的四个侧壁唯一时映射为 `sketch-polygon-cut`，投影视图模型尺寸为 5×6 mm；另切穿一处侧壁后，切深和四项约束尺寸全部回退来源索引，切深原因精确为“仅参数索引：草图切削不能唯一映射到 STEP 圆柱或多边形直壁”。实际 A3 PDF 共10页，切深详图第3页，来源索引第10页；`pdftotext` 确认尺寸标注及来源记录，Poppler 160 dpi 目检 `.artifacts/pdf-qa/pytest-tilted-rectangle-cut-depth-final-recheck-20261027/tilted-rectangle-cut-depth-detail-03.png`，尺寸方向、箭头及文字清晰。STEP SHA-256 `9c46ec9fbee7c773305497b624f71b248f9328da269a89a228bcb19a51042fa9`；PDF SHA-256 `1b8a3e3031689ef57ccb801d27f641200e19b9afdee709b8a6b563ee3fc2eeef`。
- 倾斜 D 形、矩形、单圆切深定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-profile-depth-targeted-final-20261027 backend/tests/test_drawing.py::test_tilted_single_arc_chord_profile_maps_final_step_radius_angle_and_depth backend/tests/test_drawing.py::test_tilted_single_rectangle_maps_entity_dimensions_and_rejects_missing_wall backend/tests/test_drawing.py::test_tilted_single_circle_cut_radius_maps_final_step_cylinder` → **3 passed /1 Starlette-httpx 弃用提醒 /10.49s**；完整绘图回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-profile-depth-extensions-rechecked-20261027 backend/tests/test_drawing.py` → **56 passed /1 warning /150.54s**。复用现有映射实现，只扩展验收断言；`git diff --check` 通过，P7.4 保持 `[ ]`。下一步继续审计其它重复曲线 profile 与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 倾斜单圆 cut.length 最终 STEP 映射

- 扩展 `backend/tests/test_drawing.py::test_tilted_single_circle_cut_radius_maps_final_step_cylinder`：同版倾斜 STEP 圆柱壁唯一时，孔深 `cut.length=6 mm` 映射为 `sketch-hole-wall`，半径约束仍映射到同一圆柱，二者模型尺寸各自正确。7页 A3 PDF 的切深详图第3页；`pdftotext` 确认“圆孔切削.length 6 ±0.1 mm”及来源索引，Poppler 160 dpi 目检 `.artifacts/pdf-qa/pytest-tilted-circle-cut-depth-20261027/tilted-circle-cut-depth-3.png`，切深和 Ø6 直径方向正确、标注清楚。STEP SHA-256 `978210d9afdc30881ac80d923b1066c629cc99b9c866985bf3f848057132c265`；PDF SHA-256 `9b89959845ddff66bfae1791c698c0d1964f4e8bf1bf1e8f900e6c4d0dae425e`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-circle-cut-depth-20261027 backend/tests/test_drawing.py::test_tilted_single_circle_cut_radius_maps_final_step_cylinder` → **1 passed /1 Starlette-httpx 弃用提醒 /3.28s**。复用现有映射实现，仅扩展验收断言；`git diff --check` 通过，P7.4 保持 `[ ]`。下一步继续审计其它倾斜 profile 切深、重复曲线和未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 容差内相近圆孔 profile 重复认领回退

- 扩展 `backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole`：两个不同草图的圆心相差 `0.000005 mm`，cut 深度为 `30` 与 `30.000005 mm`；最终导入 STEP 含一个 30 mm 深的圆孔。逐项调用 `_sketch_hole_face` 证明两组来源参数单独都能匹配到同一 STEP 圆柱，随后 `_duplicate_profile_feature` 使两组孔深/半径一并回退来源索引。六页 A3 source-only PDF 的 `pdftotext` 输出确认四行均记录“不同草图引用同一 STEP 圆孔切削侧壁”；第6页经 Poppler 160 dpi 目检 `.artifacts/pdf-qa/pytest-near-curve-and-depth-double-match-20261027/near-curve-source-index-6.png`，表格列宽、换行和原因均清晰。STEP SHA-256 `9a35a0bcf151b9d8135d37c5739ad6b91472b8e6c81de0d549ac84ef4def8ede`；PDF SHA-256 `9a28edfa9a22c50d7b2bb0cad6e58323509cc9f1ec94f462c9ab2a46b7515722`。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-near-curve-and-depth-double-match-20261027 backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` → **1 passed /1 Starlette-httpx 弃用提醒 /3.16s**。仅扩展真实 STEP/PDF 回归，不改变产品代码；`git diff --check` 通过，P7.4 保持 `[ ]`。下一步继续审计分段弧/相邻轮廓等其它重复曲线 profile 与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 部分共壁圆弧 profile 的唯一映射

- 新增 `backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc`。两个各120°的圆弧加弦切口分别覆盖30°–150°和90°–210°，共用60°弧段；第二个 cutter 仍实际移除材料，最终 STEP 为有效单实体。STEP 仅将B轮廓半径/弧角唯一映射；A轮廓半径/弧角以及两个切深均因最终侧壁不对应完整、唯一 profile 而回退来源索引。8页 A3 PDF中B半径/弧角详图为第4/5页，来源索引第8页；`pdftotext` 检查各状态文本，Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-partial-arc-shared-wall-final-20261027/partial-arc-detail-final-4.png`、`partial-arc-detail-final-5.png`、`partial-arc-index-final-8.png`。STEP SHA-256 `119656bfb3252a6c4a3604d8d864b8120fd569f7e3312f70edd5727db919a3b9`；PDF SHA-256 `c7e28365dea6cfb38c5533af62b6405a665bc7f129e108b1c4b0f19d1691a91c`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-partial-arc-shared-wall-final-20261027 backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc` → **1 passed /1 Starlette-httpx 弃用提醒 /3.90s**；完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-partial-arc-final-20261027 backend/tests/test_drawing.py` → **57 passed /1 warning /151.63s**。仅增加验收测试，未改映射器；`git diff --check` 通过，P7.4 保持 `[ ]`。下一步继续审计其它曲线分段、相邻轮廓组合与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 矩形重复 profile 快速路径重复认领修复

- 实际 STEP/PDF 样例包含两个不同 sketch ID、同一 10×6 mm 矩形轮廓和同一 5 mm 切深；最终 STEP 只有一个矩形切口。修复前，两项 `cut.length` 都显示“已唯一映射 1 个同版 STEP 子形状”，同时双方的 length/distance/orientation/angle 约束也均可能认领相同平面壁。已在矩形专用 `cut.length` 和四类草图约束快速路径使用 `_duplicate_profile_feature`，检测到重复轮廓时返回来源索引，不再绕过共享侧壁保护。
- 测试 `backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls` 覆盖10项切深/约束标注，确认全部 source-only。6页 A3 PDF 的第6页索引经 `pdftotext` 验证；Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-drawing-rectangle-duplicate-guard-20261027/duplicate-rectangle-source-index-6.png`，十行状态和换行清晰。STEP SHA-256 `a504e9804a0d78ca878005bb9581d8a7cdddf837c67c3f14186d2fd10dbe5ea6`；PDF SHA-256 `cfe384fb95edb514de0a3c104f8a1ac9a822cb2772dfb415d90bc27e2163ad2e`。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-duplicate-rectangle-fast-path-fixed-20261027 backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls` → **1 passed /1 Starlette-httpx 弃用提醒 /4.04s**；完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-rectangle-duplicate-guard-20261027 backend/tests/test_drawing.py` → **58 passed /1 warning /154.45s**。`git diff --check` 通过；测试库隔离、`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。下一步继续审计其它重复/相同曲线 profile 与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 共线分段矩形 profile 的重复认领回归

- 将 `backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls` 的第二份来源轮廓改为8条共线线段，第一份仍为4条矩形边；二者几何相同但 entity ID 与边分段不同，最终真实 STEP 只含第一份矩形切口。`_sketch_profile_signature` 对纯直线 wire 调用 `clean()` 合并共线分段，因而切深与 length/distance/orientation/angle 约束共10项均拒绝重复认领并保留来源索引。
- 定向 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-duplicate-rectangle-segmented-guard-20261027 backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls` → **1 passed /1 Starlette-httpx 弃用提醒 /4.32s**。6页 A3 source-only PDF 的第6页索引经 `pdftotext` 检查、Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-duplicate-rectangle-segmented-guard-20261027/duplicate-rectangle-segmented-index-6.png`；十行状态、来源和换行清晰。STEP SHA-256 `e6946665dc10dc92f497f02b2429d8212acf5ac76fca988e9af8bfa483221328`；PDF SHA-256 `4f313ee2b4e88e0323c16d39b18deda990bed84e589bb91122d8daa9ff4a0f0f`。
- 修改入口：`backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls` 强化真实 STEP/PDF fixture；复用 `backend/app/drawing.py::_sketch_profile_signature` 的纯直线 wire 共线归一化和矩形快速路径保护。完整 `backend/tests/test_drawing.py` 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-segmented-duplicate-rectangle-final-20261027 backend/tests/test_drawing.py` → **58 passed /1 warning /159.89s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，下一步审计其它重复曲线 profile 与最终 STEP 尺寸目标。

## 2026-10-27：P7.4 多圆重复 profile 的顺序与局部原点回归

- 新增 `backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_with_reordered_entities_stay_source_only`。两份草图使用同一双孔轮廓和切深，第二份将圆实体顺序反转、局部原点平移 10 mm 并调整局部圆心；最终导入 STEP 由一组真实双孔切削构成且为有效单实体。STEP 面映射前两草图均解析为两个闭合圆 wire；最终切深和按各自 entity ID 标注的四个半径共6项全部回退到来源索引，避免同一 STEP 多圆切削壁被重复认领。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-duplicate-reordered-multicircle-20261027-recheck backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_with_reordered_entities_stay_source_only` → **1 passed /1 Starlette-httpx 弃用提醒 /4.05s**。6页 A3 source-only PDF 第6页索引经 `pdftotext` 检查并以 Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-duplicate-reordered-multicircle-20261027-recheck/duplicate-multicircle-index-6.png`；6项状态和换行清楚。STEP SHA-256 `ca717ae77bf51ead6ac14a3774553930f133ce6fbfa9f8d55478359143575803`；PDF SHA-256 `9d1a732a0531ffa68734479495b210fea430d92bd62306b32ef9804614c95737`。
- 修改入口：`backend/tests/test_drawing.py` 增加实体顺序/局部原点变体的同版 STEP/PDF 回归，复用 `backend/app/drawing.py::_duplicate_profile_feature` 多 wire 签名和各尺寸快速路径。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-duplicate-multicircle-order-final-20261027 backend/tests/test_drawing.py` → **59 passed /1 warning /161.49s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 仍保持 `[ ]`，下一步继续审计其它重复曲线 profile 与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 hole/cut 跨类型重复圆孔的 STEP 侧壁回退

- 新增 `backend/tests/test_drawing.py::test_cut_and_hole_features_do_not_double_claim_the_same_step_circle`。一个圆形 `hole` 与一个圆形 `cut` 使用不同草图 ID、相同圆心/半径/深度；最终导入 STEP 只包含一处真实圆孔且为有效单实体。测试分别调用 `_sketch_hole_face` 确认两个来源特征单独都能匹配同一 STEP 圆柱壁，随后 `hole.length`、`cut.length` 和两项半径尺寸全部回退到来源索引。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-duplicate-cut-hole-circle-cross-type-20261027 backend/tests/test_drawing.py::test_cut_and_hole_features_do_not_double_claim_the_same_step_circle` → **1 passed /1 Starlette-httpx 弃用提醒 /3.41s**。6页 A3 source-only PDF 第6页经 `pdftotext` 检查并以 Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-duplicate-cut-hole-circle-cross-type-20261027/duplicate-cut-hole-index-6.png`；四行状态和换行清晰。STEP SHA-256 `0eba0bd6cda2558c563fa1d0e6389202e22ad49199322374c7c9e1a413abe957`；PDF SHA-256 `66ec8e0e25b8a59a374a2898e5d08c67fd4daeac43b9ba7e2d4bd03cb8f973a5`。
- 修改入口：`backend/tests/test_drawing.py` 增加不同 feature type 的同孔真实 STEP/PDF 回归；复用 `backend/app/drawing.py::_duplicate_profile_feature` 对 cut/hole 的共同检查。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-duplicate-profile-matrix-final-20261027 backend/tests/test_drawing.py` → **60 passed /1 warning /163.47s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 仍保持 `[ ]`，下一步继续审计其它重复/同曲线 profile 与未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 共线分段单 wire 多边形的 cut.length 映射

- 新增 `backend/tests/test_drawing.py::test_cut_depth_maps_when_collinear_profile_edges_merge_in_step`。来源草图为8条直线组成的单 wire 10×6 mm 矩形；CadQuery `Wire.clean()` 将相邻共线边合并为4条，而真实切削后的最终 STEP 是有效单实体。修复前，逐一按8条草图边找最终侧壁导致唯一的 `cut.length=5 mm` 回退索引；`_sketch_polygon_faces` 现对单 wire 直线轮廓先按求解 wire 合并共线分段，再匹配最终 STEP 侧壁。修复后切深唯一映射为 `sketch-polygon-cut`，模型尺寸为5×6 mm。实体 ID 对应的约束尺寸仍按源分段单独映射；若 STEP 无法保留该分段壁，则继续回退索引。
- 定向 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-segmented-polygon-cut-depth-20261027-final backend/tests/test_drawing.py::test_cut_depth_maps_when_collinear_profile_edges_merge_in_step` → **1 passed /1 Starlette-httpx 弃用提醒 /3.13s**。6页 A3 PDF 的切深投影第3页、来源索引第6页；`pdftotext` 验证参数、映射状态和来源，Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-segmented-polygon-cut-depth-20261027-final/segmented-rectangle-depth-3.png` 与 `segmented-rectangle-index-6.png`。STEP SHA-256 `5a7db640be4356834949847f9463d62f65daa35ce12e742d1c90d07760e8d2a2`；PDF SHA-256 `b154f57e6267a4252b365ac47e627c594d341f7e8d584d626649546108a0a5e9`。
- 修改入口：`backend/app/drawing.py::_sketch_polygon_faces` 单 wire 直线轮廓在 `_sketch_profile_faces` 匹配前使用已求解 wire 的合并边；`backend/tests/test_drawing.py` 覆盖 solver 8→4边、真实 STEP、投影尺寸及 PDF 文本。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-segmented-polygon-depth-final-20261027 backend/tests/test_drawing.py` → **61 passed /1 warning /164.30s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。当前归一化仅覆盖单 wire 纯直线 profile；多 wire 和混合曲线中的共线分段仍须单独审计。P7.4 保持 `[ ]`，下一步检查这些边界及其它未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 多 wire 共线分段切深与倾斜实体边方向角

- 新增 `backend/tests/test_drawing.py::test_multiwire_cut_depth_maps_when_collinear_edges_merge_in_step`：同一 cut 有两个互不相交的矩形 wire，一个4边、一个8条共线分段；求解 wire 边数为4/8，STEP 清理后最终侧壁按各 wire 合并。最终 STEP 为有效单实体，`cut.length=5 mm` 唯一映射，局部轮廓为5×6 mm。`_sketch_multiwire_cut_faces` 仅对全直线 wire 调用 `clean()`；混有圆/弧的 wire 保持原始分段匹配。
- 修正并强化倾斜多 wire 方向角回归 `backend/tests/test_drawing.py::test_tilted_orientation_maps_when_step_preserves_collinear_entity_wall`：一个三角 wire 的一边由两条共线草图实体表达，另有整圆 wire。真实倾斜最终 STEP 中，完整 cutter 壁唯一匹配，切深映射；目标线实体壁仍作为单独的四顶点侧壁保存在 B-rep 中，因此该实体方向角也能唯一映射至 solver 边。断言同时确认角度为30°；若侧壁被合并，逐边匹配失败会继续保守回退。
- 多 wire 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-multiwire-segmented-polygon-depth-20261027-final backend/tests/test_drawing.py::test_multiwire_cut_depth_maps_when_collinear_edges_merge_in_step` → **1 passed /1 Starlette-httpx 弃用提醒 /3.04s**。6页 A3 PDF 的切深投影第3页、来源索引第6页；`pdftotext` 验证标注状态，Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-multiwire-segmented-polygon-depth-20261027-final/multiwire-segmented-detail-3.png` 和 `multiwire-segmented-index-6.png`。STEP SHA-256 `43b34c5ba296fbdc9222751f36842e8e7a71203b156aabb13af0454593405081`；PDF SHA-256 `a043a2754253244e0005a978b1247ba57ebdb71de3797835e145ff2d264a7dad`。三种单/多 wire 分段定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-multiwire-segmented-orientation-positive-20261027 backend/tests/test_drawing.py::test_tilted_orientation_maps_when_step_preserves_collinear_entity_wall backend/tests/test_drawing.py::test_multiwire_cut_depth_maps_when_collinear_edges_merge_in_step backend/tests/test_drawing.py::test_cut_depth_maps_when_collinear_profile_edges_merge_in_step` → **3 passed /1 warning /4.23s**。
- 修改入口：`backend/app/drawing.py::_sketch_multiwire_cut_faces` 按 wire 对纯直线边做共线合并，再按真实 STEP 平面壁逐个唯一匹配；圆弧/整圆 wire 分段不变。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-multiwire-segmented-orientation-final2-20261027 backend/tests/test_drawing.py` → **62 passed /1 warning /172.66s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。多 wire 混合曲线中的共线分段仍未归一化，必须保留按实体边唯一匹配的约束尺寸规则；P7.4 保持 `[ ]`，下一步继续审计该边界及其它未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 混合弧/弦多 wire 的共线弦段归一化

- 新增 `backend/tests/test_drawing.py::test_mixed_arc_chord_cut_depth_maps_when_chord_segments_merge_in_step`。一个 cut 含120°单圆弧加两段共线弦的 wire，以及一个独立圆 wire；solver 输出边数为3/1。真实切削并回读最终 STEP 后，弦的两个平面壁合并，而圆弧圆柱壁和独立圆柱壁仍各自唯一；完整 `cut.length=5 mm` 唯一映射。`_sketch_wire_edges_with_merged_lines` 按闭合 wire 的顺序只合并相邻共线直边（含跨 wire seam 的首尾直边），不调用混合 wire 的 `Wire.clean()`，因此保持圆弧实体分段不变。模型投影为5×4 mm。
- 定向真实 STEP/PDF 与既有弧共壁/胶囊槽回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-mixed-chord-collinear-cut-depth-20261027-final backend/tests/test_drawing.py::test_mixed_arc_chord_cut_depth_maps_when_chord_segments_merge_in_step backend/tests/test_drawing.py::test_overlapping_curve_profiles_do_not_double_claim_step_walls backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc backend/tests/test_drawing.py::test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles` → **4 passed /1 Starlette-httpx 弃用提醒 /8.95s**。6页 A3 PDF 的切深投影第3页、来源索引第6页；`pdftotext` 验证目标参数和唯一映射状态，Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-mixed-chord-collinear-cut-depth-20261027-final/mixed-chord-detail-3.png` 与 `mixed-chord-index-6.png`。STEP SHA-256 `7f4e47cebf3e75822ab36a769f274ace6b1d43e34c97238388e9e1385bcbe1e9`；PDF SHA-256 `1dcdb0e6d95c1e7f74d6ef0a8e8faf93c84dbf1b5ab2c68f4cf058e12a3997e0`。
- 修改入口：`backend/app/drawing.py::_merge_collinear_line_edges` 与 `_sketch_wire_edges_with_merged_lines` 用于多 wire 切深匹配；`backend/tests/test_drawing.py` 覆盖弧分段保持、真实 STEP/PDF 映射和已有共享弧/胶囊语义。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-mixed-segmented-chord-final-20261027 backend/tests/test_drawing.py` → **63 passed /1 warning /166.71s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`；下一步继续验证共享混合轮廓/重复特征下的最终 STEP 唯一归属与其它未覆盖尺寸目标。

## 2026-10-27：P7.4 完整弧弦轮廓的分段等价重复认领

- 新增 `backend/tests/test_drawing.py::test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only`。两份来源草图表示完全相同的120° D形切口：A用单弧/整弦；B把圆弧拆成两个60°弧，并把弦拆成两条共线边。二者 solver wire 分别为2/4条边、轮廓面积相等；最终真实 STEP 只由A profile 切削一次。修复前 `_duplicate_profile_feature` 返回 false，A的 `cut.length` 错误地唯一认领 STEP 侧壁，B则因双弧轮廓不能完整匹配而回退。现以一次 solver 结果生成原始边签名与弧/直边规范化完整 profile 签名：两份完整几何等价时，两个 feature 的切深以及A的半径/弧角共4项均回退来源索引；规范化签名只用于判断完整 profile 等价，部分共弧但轮廓不同的两个 profile 仍维持B完整唯一弧可映射的既有行为。
- 定向真实 STEP/PDF 回归与共享弧、双弧分段、胶囊槽回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shared-arc-profile-segmentation-dimensions-20261027 backend/tests/test_drawing.py::test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only backend/tests/test_drawing.py::test_overlapping_curve_profiles_do_not_double_claim_step_walls backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc backend/tests/test_drawing.py::test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles` → **4 passed /1 Starlette-httpx 弃用提醒 /9.57s**。source-only A3 PDF 共6页，第6页索引经 `pdftotext` 检查、Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-shared-arc-profile-segmentation-dimensions-20261027/arc-chord-duplicate-index-6.png`；4项标注原因和换行清晰。STEP SHA-256 `edb0d07306db7f93081f0361e6adebb3dc34e2c9010f2c185a207f0af4813659`；PDF SHA-256 `7fbed25b7d673ddb5aea624b10468cc3cd2e7c23c0c60bdcf0fb3deefd803b58`。
- 修改入口：`backend/app/drawing.py::_sketch_profile_signatures` 用一次 sketch solve 同时生成原始边签名与按共线直边/共圆弧合并的完整 profile 签名；`_duplicate_profile_feature` 保留原始完整边共壁检测，并额外拒绝规范化后完整轮廓相同的不同 feature。`_sketch_wire_edges_with_merged_profile_curves` 仅供重复 profile 等价判断，不改变尺寸映射时的弧分段。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-canonical-arc-profile-identity-final2-20261027 backend/tests/test_drawing.py` → **64 passed /1 warning /170.85s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，下一步继续审计其它重复/相邻轮廓组合和未覆盖的最终 STEP 尺寸目标。

## 2026-10-27：P7.4 完整曲线轮廓的分段等价重复认领

- `backend/tests/test_drawing.py::test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only` 覆盖相同完整 D 形轮廓的两种表达：A为单120°弧/整弦，B为双60°弧/分段弦；B从A约束求解后的几何生成，两个闭合 wire 边数分别2/4且面积相等。最终真实 STEP 只由A切削一次。修复前，arc/chord子边均不完全相同，`_duplicate_profile_feature` 漏掉等价关系，A的切深会唯一认领STEP侧壁而B回退；修复后两侧切深及A的半径/弧角共4项都保留来源索引。
- `backend/tests/test_drawing.py::test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole` 覆盖单 circle 与双半圆弧 wire 表达的同一圆孔。两份solver wire边数为1/2、面积相等；各自切削实体体积相同，最终导入 STEP 只有一处真实圆孔。单 circle 的 `_sketch_hole_face` 独立可匹配该STEP圆柱，但组合工程图中的两个切深及 circle 半径共3项均回退来源索引。
- `_sketch_profile_signatures` 由一次 solver 求解同时生成原始边签名和规范化完整profile签名；规范化签名合并共线直边和连续共圆弧，仅用于识别完整轮廓等价。原始签名仍用于检查完整共享边，所以只共享局部弧段、但其余轮廓不同的情况仍允许唯一尺寸投影；`test_partially_shared_arc_profiles_map_only_the_unique_step_arc` 和单弧/双弧不同内轮廓的回归均通过。
- 弧弦分段等价、部分/完整共享弧、胶囊槽定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-shared-arc-profile-segmentation-dimensions-20261027 backend/tests/test_drawing.py::test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only backend/tests/test_drawing.py::test_overlapping_curve_profiles_do_not_double_claim_step_walls backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc backend/tests/test_drawing.py::test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles` → **4 passed /1 Starlette-httpx 弃用提醒 /9.57s**。整圆/双半圆真实STEP/PDF定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-circle-two-semicircle-duplicate-wall-20261027 backend/tests/test_drawing.py::test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole` → **1 passed /1 warning /3.42s**。两个source-only A3 PDF均为6页，第6页分别经 Poppler 160 dpi目检 `.artifacts/pdf-qa/pytest-shared-arc-profile-segmentation-dimensions-20261027/arc-chord-duplicate-index-6.png`、`.artifacts/pdf-qa/pytest-circle-two-semicircle-duplicate-wall-20261027/circle-semicircle-index-6.png`；`pdftotext` 验证所有标注回退。弧弦 STEP/PDF SHA-256：`edb0d07306db7f93081f0361e6adebb3dc34e2c9010f2c185a207f0af4813659` / `7fbed25b7d673ddb5aea624b10468cc3cd2e7c23c0c60bdcf0fb3deefd803b58`；整圆/双半圆 STEP/PDF SHA-256：`99716b3e2952a25dc3ac12962207ffd68b588257211ed5780b53ca1b71c80f14` / `f92eb8ab09a6400c7c92158d54a5e3241233e4a90ec40cc2159d2a0df0bf2110`。
- 修改入口：`backend/app/drawing.py::_sketch_profile_signatures`、`_merge_cocircular_arc_edges`、`_sketch_wire_edges_with_merged_profile_curves` 与 `_duplicate_profile_feature`；测试位于 `backend/tests/test_drawing.py`。完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-circle-semicircle-duplicate-profile-final-20261027 backend/tests/test_drawing.py` → **65 passed /1 warning /170.86s**；`git diff --check` 通过。测试项目库隔离，`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，下一步继续审计其它重复/相邻轮廓拓扑和未覆盖的最终 STEP 尺寸目标。


## 2026-10-27：P7.4 整圆与四段象限弧重复 profile 回退

- 扩展 `backend/tests/test_drawing.py::test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole`，以四段90°共圆弧作为第三种来源轮廓，并与单 circle、双半圆弧比较。三个 solver wire 的边数为1/2/4，面积相同；分别拉伸切除的体积相同，导出的最终 STEP 仅由单圆 cutter 实际加工出一个圆孔。`_duplicate_profile_feature` 将双半圆和四段弧两种 profile 都识别为重复；组合 PDF 中三个切深和单圆半径共四项都只列来源索引。
- 定向真实 STEP/PDF 回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-circle-four-quadrant-duplicate-profile-20261027 backend/tests/test_drawing.py::test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole` → **1 passed /1 Starlette-httpx 弃用提醒 /3.70s**。完整绘图回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-four-quadrant-duplicate-profile-final-20261027 backend/tests/test_drawing.py` → **65 passed /1 warning /172.44s**。`git diff --check` 通过，测试使用隔离项目库，`.local-data/` 未修改。
- 生成 A3 PDF 共7页；第7页含4行来源索引，以 Poppler 160 dpi 渲染至 `.artifacts/pdf-qa/pytest-circle-four-quadrant-duplicate-profile-20261027/circle-segmented-arcs-index-7.png` 并目检，长文本换行和表格均可读。STEP/PDF SHA-256：`6701a3b0783b2a434ad67c4b1786908a28887d3b083b2c2f9d327ec27a73cd59` / `5fb58357e9ed7fc4392efed8ad90be22e9fd21872440d9110060ef11686f3022`。
- 修改入口仅为上述真实几何/PDF回归 fixture 与本计划/验证文档；生产代码、契约、API和前端未改。P7.4 保持 `[ ]`。下一步继续覆盖其它曲线分段及重复 profile 的最终 STEP 唯一归属；全量 `make test`/`make build` 未运行。


## 2026-10-27：P7.4 PDF 超过12个零件与长基准索引续页

- 扩展 `backend/tests/test_drawing.py::test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions`：对真实17页 PDF 运行 `pdftotext -raw` 并检查前12个零件的封面与第13个零件续页、40个基准 ID、1000字符失效原因及动力学覆盖状态/静力峰值摘要。此前分页函数结果和页数检查仍保留；这次把断言推进到最终 PDF 内容。`-layout` 会按表格阅读顺序重排跨行单元格，长字符串检查使用 `-raw`，不代表 PDF 有截断。
- 定向集成回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-pdf-continuation-content-final-20261027 backend/tests/test_drawing.py::test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions` → **1 passed /1 Starlette-httpx 弃用提醒 /6.96s**；PDF 共17页。第1页封面提示剩余1个零件、第17页列出第13个零件；第16页显示最后4个基准及完整超长原因。页面1以100 dpi、16/17以120 dpi经 Poppler 渲染并目检，图片位于 `.artifacts/pdf-qa/pytest-pdf-continuation-content-final-20261027/drawing-many-cover-01.png`、`drawing-many-page-16.png`、`drawing-many-page-17.png`。PDF SHA-256：`50433aefaf65b896aca1a4fb7380378a7647eecb83e75988e75ee6c68fe8cb1d`。
- `git diff --check` 通过，测试数据库隔离，`.local-data/` 未修改。生产代码、Project/API契约、前端未改；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`。


## 2026-10-27：P7.4 通用壳体 fillet/chamfer 尺寸来源索引

- 扩展 `backend/tests/test_sketch_features.py::test_shell_edge_treatments_produce_real_geometry_and_reject_bad_sizes`。实际 API/CAD 分别创建 `size=0.25` 的全边 fillet 与 chamfer，STEP 均能读回为有效两实体几何；为当前 `edge-treatment.size` 添加局部公差后，`_step_dimension_annotations` 对两种特征都返回零投影和“当前没有该参数的 STEP 尺寸映射”，PDF 来源索引保留目标、±0.1 mm、用户来源及回退原因。两种特征的 `size=1000` 仍以 `geometry_failure` 拒绝，版本3及其 STEP 字节保持不变。
- 定向隔离回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-generic-edge-treatment-drawing-source-only-20261027 backend/tests/test_sketch_features.py::test_shell_edge_treatments_produce_real_geometry_and_reject_bad_sizes` → **2 passed /1 Starlette-httpx 弃用提醒 /15.51s**。两份17页 A3 PDF 第17页经 Poppler 160 dpi目检，回退原因完整可读；渲染图为 `.artifacts/pdf-qa/pytest-generic-edge-treatment-drawing-source-only-20261027/fillet-source-index-17.png` 与 `.artifacts/pdf-qa/pytest-generic-edge-treatment-drawing-source-only-20261027/chamfer-source-index-17.png`。fillet STEP/PDF SHA-256：`5ea1bb9697c0e0ae142dd9fb72ac04e798c59462630913191488cceda097df71` / `ba10816200da94d1b942932e29c09c4255dd4016c3f2e05977d2ed6b66af6b52`；chamfer STEP/PDF SHA-256：`f256c46809a30f2076d1ef0a12460475191e990a23c0bbc5466614b836ad85bf` / `ec797cdb0f0f736d9272fef4c4ec3ca772bd283aee22acd431b1b392b00606e8`。
- 修改入口为真实 edge-treatment API/PDF 测试和 contract/development-plan/validation 文档；没有改变 STEP 尺寸映射实现。泛用全边选择未提供唯一边 ID，因此保持 source-only 是当前明确边界。`git diff --check` 通过，隔离测试未改 `.local-data/`；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，下一步继续其它曲线分段和姿态下最终 STEP 唯一投影边界。


## 2026-10-27：P7.4 部分共壁圆弧的分段 STEP 回退

- 扩展 `backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc` 为单弧/单弧与单弧/双弧两种真实几何。A 的120°圆弧为30°–150°；B 为90°–210°，分段变体在150°处拆成两个60°弧，因此只共用90°–150°的 STEP 圆柱壁，内弦区域不同。单弧对照维持既有结果：完整唯一的 B 半径/圆弧角映射，两个切深与 A 半径/角度回退。分段变体的 B 双弧切深无法逐边唯一映射，A 的120°弧面也因共享局部曲面不唯一；双方切深和 A 半径/角度均只列来源索引，不重复认领同一最终 STEP 面。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-partial-arc-segmented-shared-wall-rerun-20261027 backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc` → **2 passed /1 Starlette-httpx 弃用提醒 /5.60s**。完整模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-partial-arc-segmentation-final-20261027 backend/tests/test_drawing.py` → **66 passed /1 warning /172.69s**。分段变体的 PDF 共6页，第6页以 Poppler 160 dpi渲染并目检 `.artifacts/pdf-qa/pytest-partial-arc-segmented-shared-wall-rerun-20261027/segmented-shared-arc-index-6.png`；4项索引回退原因清晰。STEP/PDF SHA-256：`19348214596466f183fbf349c44b6c561a953c622fe74d9914baf61c825f990f` / `e10d09d7d4b72db3781e7a3b1787b457f0c8cbd27b3a86f75ba4c21ab4876e8`。
- 仅扩展回归 fixture 与计划/验证文档，没有修改生产代码、API或 Project 契约；`git diff --check` 通过，隔离测试未改 `.local-data/`。全量 `make test`/`make build` 未运行。P7.4 仍保持 `[ ]`；下一步继续其它曲线 profile 与未覆盖的最终 STEP 尺寸/姿态边界。


## 2026-10-27：P7.4 真实 PDF 参数、依赖与草图约束索引

- 扩展 `backend/tests/test_drawing.py::test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions`，先经受保护 API 创建固定线段草图（修订v2），再创建 `edge-treatment` 全边 fillet（修订v3），以版本3实际 `model.step` 导出 PDF。保留原13零件、40个命名基准、1,000字符失效原因与动力学/静力条件；增加 `pdftotext -raw` 成品断言，确认参数/依赖索引真实包含 `edge-treatment`、`depends_on[1]`、`size 0.25 mm` 和草图约束 ID `index-sketch:fixed-line`。
- 定向隔离回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-pdf-parameter-dependency-constraint-content-final-20261027 backend/tests/test_drawing.py::test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions` → **1 passed /1 Starlette-httpx 弃用提醒 /12.91s**。PDF共18页；第12页是同版 STEP 全边 fillet 的保守局部详图，第15页参数/依赖/约束索引包含新建条目，均以 Poppler 120 dpi渲染目检。渲染图：`.artifacts/pdf-qa/pytest-pdf-parameter-dependency-constraint-content-final-20261027/drawing-index-12.png`、`drawing-index-15.png`。STEP/PDF SHA-256：`aaf6acde3be200ef348fa74f4787363c76eb26a0744694a7a1973fb970f9fed1` / `085aacc2d83c1f36764a260cffea9d868f1d7211940d51756d2ff4f85a734f73`。
- `git diff --check` 通过，测试项目库隔离，`.local-data/` 未修改。仅测试 fixture 和验证/计划文档变更，生产代码与契约未改。完整 `test_drawing.py` 的66项模块回归在这次增补前通过；新增/修改的集成用例随后独立通过。全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`；下一步继续未覆盖的重复曲线目标与局部 STEP 投影边界。


## 2026-10-27：P7.4 同圆孔不同切深的 STEP 轴向归属

- 扩展 `backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole`。两个不同 sketch ID 在同一 XY 原点定义半径2 mm圆孔，切深分别6 mm和10 mm；按短孔后长孔的真实 cutter 顺序建模并导出最终 STEP，结果等于单独10 mm cutter，最终圆柱壁轴向范围为10 mm。`_duplicate_profile_feature` 不把不同切深误判为重复；`_sketch_hole_face` 对6 mm范围拒绝、对10 mm范围唯一匹配。PDF 中6 mm切深/半径只列来源索引；10 mm切深/半径分别唯一映射同一 STEP 圆柱，不重复认领。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-unequal-depth-same-circle-step-ownership-20261027 backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` → **1 passed /1 Starlette-httpx 弃用提醒 /4.45s**。A3 PDF共8页；第5页显示10 mm实体的 R2 引线，第8页索引保留6 mm参数及其回退原因，均经 Poppler 渲染目检。STEP/PDF SHA-256：`d6975977f10a2de39e07f909dcf4d3ab01109ece87c7f73ec18e6033c44dd41e` / `4e6c3bd4434d2bd77f182d02482589a85c61ed02f6963f271c130956c59d614b`。
- 仅扩展真实几何/PDF回归 fixture 和开发/验证记录，无生产映射代码或契约改动。隔离测试未改 `.local-data/`；`git diff --check` 通过。全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，下一步继续剩余重复曲线 profile 与投影边界。


## 2026-10-27：P7.4 倾斜多 wire 的不同圆半径投影

- 扩展 `backend/tests/test_drawing.py::test_tilted_multiwire_circle_and_line_dimensions_project_step_walls`：多 wire profile 包含半径1.5 mm、2.5 mm的两个圆和一条10 mm直边；分别从根件与绕任意轴倾斜30°的同定义副本出图。六项尺寸都按各自 entity ID 唯一匹配到同版 STEP 子形状，圆半径落在各自圆柱壁，直边落在对应平面侧壁；没有按相等值混淆两圆。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-tilted-multiwire-distinct-circle-radii-pdf-final-20261027 backend/tests/test_drawing.py::test_tilted_multiwire_circle_and_line_dimensions_project_step_walls` → **1 passed /1 Starlette-httpx 弃用提醒 /5.30s**。PDF 共11页；`pdftotext -raw` 检查根件/倾斜件的 R1.5、R2.5、直边标注及参数索引 ID。第3–6页圆半径投影和第9页索引经 Poppler 130 dpi渲染目检，图像在 `.artifacts/pdf-qa/pytest-tilted-multiwire-distinct-circle-radii-pdf-final-20261027/radius-page-03.png`、`radius-page-04.png`、`radius-page-05.png`、`radius-page-06.png`、`radius-page-09.png`。STEP/PDF SHA-256：`661a4adb865570f11b24fe5b26b6e0f9841ed4d3f7ee423d198edd2fa60f2ca1` / `ce1ae2f8dbd3a59a272f96e6657371f1d60b361bedd8ad452f20c00616e8c034`。
- 完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-tilted-multi-circle-radii-final-20261027 backend/tests/test_drawing.py` → **66 passed /1 Starlette-httpx 弃用提醒 /190.66s**；`git diff --check` 通过。测试仅使用隔离项目库，`.local-data/` 未改；本次增量没有修改生产映射代码或契约。未运行全量 `make test`/`make build`。P7.4 保持 `[ ]`；下一步继续其它曲线 profile 与最终 STEP 局部投影边界。


## 2026-10-27：P7.4 近似半径圆孔的重复侧壁回退

- 扩展 `backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole`，加入圆心及切深相同、半径2 mm和2.000005 mm的两个来源圆孔。最终 STEP 由较大半径 cutter 实际生成；面面积校验仅让2.000005 mm草图单独匹配圆柱壁，而两 profile 的签名差仍在1e-4 mm共享侧壁容差内。`_duplicate_profile_feature` 因此拒绝重复投影；两项深度、两项半径全部只留来源索引。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-near-equal-circle-radii-duplicate-wall-final2-20261027 backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` → **1 passed /1 Starlette-httpx 弃用提醒 /5.61s**。6页 A3 PDF 第6页经 Poppler 130 dpi目检，四项索引及回退原因均可读；`pdftotext -raw` 确认 `cut-a.length`、`cut-b.length`、`radius-a` 和 `radius-b` 均保留。STEP/PDF SHA-256：`d445bdb99746ca6dde2627cdd28bd2a772c6479d517649f28cbc3ee0df5f858c` / `36d645969abe66ccec788ac909b61d4cea0a35dcabfc8124c7f4a7e545d45eb2`。
- 本次增量只改测试 fixture 与本记录，没有生产代码、API或契约改动。完整绘图模块的 **66 passed /1 warning /190.66s** 在新增本边界前通过；本次新增行为由上方定向 STEP/PDF 回归验证。测试项目库隔离，`.local-data/` 未改；未运行全量 `make test`/`make build`。P7.4 保持 `[ ]`，下一步继续剩余重复曲线 profile 与最终 STEP 局部投影边界。


## 2026-10-27：P7.4 相反方向的同圆孔切削不重复投影

- 在 `_duplicate_profile_feature` 增加反向切削判断：两草图虽位于不同 Z 平面且 `reverse` 相反，只要来源 XY 闭合轮廓签名和归一化轴向范围相同，就认定它们引用同一最终 STEP 侧壁。当前 helper 使用既有规范化签名，覆盖整圆和弧弦轮廓。
- 扩展 `backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole`。同一个 Ø4 mm贯通孔在 z=-10 和 z=+10 两平面分别由 `reverse=false/true`、20 mm 切深的不同 cut 特征引用，最终 STEP 只含一份圆柱壁。每个 cut 深度及两个半径约束都不得重复投影，PDF来源索引保留四项和回退原因。该用例同时保留半径2 mm/2.000005 mm近似重复的单向场景。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opposed-direction-circle-wall-ownership-final2-20261027 backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole` → **1 passed /1 Starlette-httpx 弃用提醒 /6.07s**。PDF共6页，第6页经 Poppler 130 dpi目检；`pdftotext -raw` 检查 `cut-a.length`、`cut-b.length`、`radius-a`、`radius-b` 和四项来源索引。STEP/PDF SHA-256：`5efa1987919525686876f3f90c524784ec3caf874ad5f2d66ea264b700d97450` / `0bd898b47162ae49a4807f9e8a50c9c86d1dda5a6f69611adaf11fb50bc9dd92`。
- 完整绘图模块复验 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-reversed-profile-wall-ownership-final-20261027 backend/tests/test_drawing.py` → **67 passed /1 Starlette-httpx 弃用提醒 /195.88s**；`git diff --check` 通过。测试只用隔离项目库，`.local-data/` 未改；本次增量改动生产 STEP 去重、回归 fixture 和文档，无 API/契约变化。全量 `make test`/`make build` 未运行。P7.4 仍为 `[ ]`，后续继续其他重复曲线 profile 与最终 STEP 投影边界。


## 2026-10-27：P7.4 反向弧弦切削不重复映射侧壁

- 新增 `backend/tests/test_drawing.py::test_reversed_arc_chord_profiles_do_not_double_claim_step_walls`：两个同定义的120°圆弧加弦 profile 位于 z=-10/+10，以相反 reverse 和20 mm 深度加工同一贯通形状。两个单独 cutter 的几何体积等价于最终 STEP；来源轮廓签名与轴向区间一致后，两个 cut 深度、两条半径与两条圆弧角总共6项都只留来源索引。
- 与近似半径重复圆孔组合定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-opposed-direction-curved-profile-ownership-final2-20261027 backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole backend/tests/test_drawing.py::test_reversed_arc_chord_profiles_do_not_double_claim_step_walls` → **2 passed /1 Starlette-httpx 弃用提醒 /8.75s**。弧弦样例 PDF 共6页，第6页以 Poppler 130 dpi目检；`pdftotext -raw` 检查两项 cut length、两条 radius、两条 angle 及来源索引。STEP/PDF SHA-256：`533d52905ae7e9bb34e72351cab4cba7445fb304fcaf70d3d867c14fba5f8314` / `88c076eb5b95fbb006474e9c719e8fa44f27af40dd7349eefdc623507720dcf4`。
- 完整 `backend/tests/test_drawing.py` → **67 passed /1 Starlette-httpx 弃用提醒 /195.88s**。P7.4 仍 `[ ]`；本次只扩展现有同版 STEP 防重复映射和回退行为，不改变 API/Project 契约。隔离测试未改 `.local-data/`；全量 `make test`/`make build` 未运行。下一步继续其余重复曲线 profile 与最终 STEP 投影边界。


## 2026-10-27：P7.4 反向多圆 profile 不重复映射

- 扩展 `backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_with_reordered_entities_stay_source_only`。同一双圆孔轮廓保持实体顺序重排和不同局部原点，第二份草图改在 z=5 并从反方向切削，最终 STEP 与原来的单组双孔 cutter 相同。`_duplicate_profile_feature` 依据完整多 wire 签名和归一化切削区间识别两 feature 共用同一侧壁；两项 cut 深度和四个 radius 标注共六项都保留来源索引。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-reversed-multi-circle-profile-pdf-20261027 backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_with_reordered_entities_stay_source_only` → **1 passed /1 Starlette-httpx 弃用提醒 /6.57s**。PDF共6页，第6页经 Poppler 130 dpi目检；`pdftotext -raw` 确认两个 cut.length、四个 radius 来源行和 STEP 回退原因。STEP/PDF SHA-256：`936e8364ec95f1a51cc42d6ba4b9992e7ae25c083a8bd5678e6f87f2a22ca88b` / `26e7ef4d74ca306312d1bf9be0b0daa043d18846c9ec3676f34f11ce35be97d3`。
- 本次只增加测试 fixture 与文档；生产映射代码未变。包含反向圆孔/弧弦生产修复的完整 `test_drawing.py` 已通过 **67 passed /1 warning /195.88s**；本次新增多 wire 变体用上述定向回归验证。隔离测试未改 `.local-data/`；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，下一步继续其他重复曲线 profile 与最终 STEP 投影边界。


## 2026-10-27：P7.4 反向切削的分段等价圆弧 profile

- 扩展 `backend/tests/test_drawing.py::test_reversed_arc_chord_profiles_do_not_double_claim_step_walls` 为单圆弧与双60°共圆弧两种来源表达。第二个双弧轮廓取自首个已求解圆弧的精确分段点；真实 Boolean 结果与单 cutter 体积相同，避免草图求解小差异造成假重复。规范化 profile 签名合并共圆弧后将两个反向 cut 识别为同一 STEP 侧壁；双弧 cut 深度与单弧来源的半径/圆弧角总共4项只列索引，双弧切深也回退。
- 单弧/单弧及单弧/双弧变体隔离回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-reversed-arc-segmentation-ownership-final3-20261027 backend/tests/test_drawing.py::test_reversed_arc_chord_profiles_do_not_double_claim_step_walls` → **2 passed /1 Starlette-httpx 弃用提醒 /5.63s**。双弧 PDF 共6页，第6页经 Poppler 130 dpi目检；`pdftotext -raw` 检查两个 cut.length、radius-a、angle-a 及来源回退状态。STEP/PDF SHA-256：`e031fbcff0c17a5dc46d116b7f525fe51555b83af3a10a8120a78c7a9aa55b17` / `79d9b8b77f2b531e52bf157b9deff3e2926b75a3881ccf7da731bb22b3781bd8`。
- 生产代码未变；完整绘图模块 **67 passed /1 warning /195.88s** 的结果来自新增参数化变体之前，以上定向测试覆盖该变体两种分段情况。隔离测试未改 `.local-data/`，`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，继续检查其它重复曲线与最终 STEP 尺寸投影边界。


## 2026-10-27：P7.4 反向重复 profile 的轴向区间边界

- 扩展 `backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_refuse_to_claim_the_same_step_faces`：同一双圆 profile、同一10 mm深度，第二份 cut 从 z=10 向反方向加工至 z=0 时会识别为相同侧壁；把反向草图平面移到 z=9 后，区间变为[-1,9]，同签名不再误判为同一最终 STEP 侧壁。
- 定向隔离回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-reversed-profile-interval-boundary-20261027 backend/tests/test_drawing.py::test_duplicate_multi_circle_profiles_refuse_to_claim_the_same_step_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /2.80s**。本次只加断言与文档，生产代码未变；测试库隔离，`.local-data/` 未改。`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，继续检查其它重复曲线及最终 STEP 投影边界。


## 2026-10-27：P7.4 反向切削下的部分共享圆弧侧壁

- 扩展 `backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc`，组合覆盖 B 的120°弧为单段/双60°段，以及切削方向正向/反向。反向时 B 草图位于 z=6、长度6并向 z=0 切削；最终形状仍是两个有60°公共弧段的 D 形切口。单段B弧的半径和弧角仍能唯一映射，两个深度与A弧尺寸留索引；B弧拆分后，两个深度与A半径/角度都只保留索引。
- 四种组合的真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-partially-shared-arc-reversed-cuts-20261027 backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc` → **4 passed /1 Starlette-httpx 弃用提醒 /9.55s**。反向单弧的来源索引第8页与反向双弧的第6页经 Poppler 130 dpi目检，PDF 文本与测试状态均确认未重复映射。反向单弧 STEP/PDF SHA-256：`5c575656a0543df251d59dc0e4f1da1b7cfa50a2b1797832e60367d5dd06482f` / `0867b15ff1e6e42a9b8bd03ccf86a7908a1adc0c49a9ef4accaf0534c247fc07`；反向双弧：`738668665701fcaf4eb5ddd5a7cd0e94ea9944b6fb5ffaf1b0d741299cff9eb5` / `e3fdd022b29d4ef43eed1cf2a1a172ec0ee96a17dce7e714c83bceeb5411aabc`。
- 本次只扩展回归 fixture 与文档；生产映射代码未变。上次完整绘图模块为 **67 passed /1 warning /195.88s**，发生在本次参数化扩展前；本次4种部分共享拓扑与方向组合均由定向 STEP/PDF回归验证。隔离测试未改 `.local-data/`，全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，继续其他重复 profile 和局部 STEP 投影边界。


## 2026-10-27：P7.4 反向等价矩形的分段边界

- 扩展 `backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls`：第二个相同矩形 profile 将四条直边改成八段共线线段，并在 z=5 以 reverse cut 回到 z=0；最终 STEP 与首个同向 cutter 几何一致。规范化直线轮廓签名识别为共享同一 STEP 多边形侧壁；两项切深、两份草图的边长/高度/方向/夹角共10项都只保留来源索引。
- 正向与反向 cutter 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-reversed-segmented-rectangle-duplicate-wall-20261027 backend/tests/test_drawing.py::test_duplicate_rectangle_profiles_do_not_double_claim_step_walls` → **2 passed /1 Starlette-httpx 弃用提醒 /7.83s**。反向样例 PDF共6页，第6页经 Poppler 130 dpi目检；`pdftotext -raw` 确认10条来源索引及 STEP 回退原因。STEP/PDF SHA-256：`d8e2e68c9ff0bfd2e901c6c402b0fca173a51b406d40907170786af5bf671075` / `b560d5bf19bae1329d672334218f234e5bae2550f2206804b24f9915ccb634af`。
- 本次只扩展 fixture/断言与验证文档，没有改生产代码。完整绘图模块最近一次 **67 passed /1 warning /195.88s** 在本轮增加参数化用例前通过；新增矩形变体由上述定向 STEP/PDF 回归覆盖。隔离测试未改 `.local-data/`；`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，后续继续其它同曲线 profile 与最终 STEP 投影边界。


## 2026-10-27：P7.4 反向轮廓拓扑完整绘图回归

- 完整 `test_drawing.py` 将本轮反向拓扑扩展与已有绘图/PDF用例一并运行：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-reverse-topology-matrix-final-20261027 backend/tests/test_drawing.py` → **71 passed /1 Starlette-httpx 弃用提醒 /206.63s**。包含反向圆孔、单弧/双弧分段等价、部分共享弧、纯直线4边/8段等价矩形、区间相同/错开的重复检测及现有缺壁/多实例映射回退；测试项目库隔离，`.local-data/` 未改。
- 本次完整回归未改生产代码；完整套件在新增绘图用例后通过。`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，继续清单中其它局部投影与交付边界。


## 2026-10-27：P7.4 零圆角腔槽不生成虚构半径投影

- 扩展 `backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces`，用真实 square pocket STEP 覆盖 `corner_radius=0`。最终 STEP 中没有角部圆柱壁，因此只让长度、宽度及 x/y 定位共4项唯一投影；`pocket.corner_radius` 明确回退来源索引，PDF 不生成半径引线。原2 mm圆角样例仍验证五项唯一映射和局部坐标旋转/倾斜。
- 定向隔离真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-square-pocket-zero-corner-source-only-20261027 backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /5.31s**。9页 PDF 第9页以 Poppler 130 dpi目检；`pdftotext -raw` 确认4项唯一映射及圆角来源索引原因。STEP/PDF SHA-256：`2fd2e4455e0b37d6313a695adf78bf70bd774b540880527a70c9ddb4ce6693b4` / `d91d255cd066beafd21f9b1b5272e73da51e5f1bbc49bda79c181d4a4d17e72e`。
- 本次只增加测试 fixture /断言和文档，没有生产代码改动。完整绘图模块 **71 passed /1 warning /206.63s** 在本补例前通过；本次零圆角边界已用上述集成回归验证。隔离测试未改 `.local-data/`；`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，继续其它局部尺寸和交付边界。


## 2026-10-27：P7.4 腔槽零定位尺寸保留来源索引

- 扩展 `backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces`，再以 `x=0/y=0` 从非零零件局部边界起始的圆角腔槽建同版 STEP。腔槽 length、width、corner_radius 均唯一映射；零 x/y 定位线与局部原点重合，不能形成可辨识尺寸，故两项均只列参数索引，明确注明无法与零件局部原点区分。
- 定向隔离真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-zero-origin-pocket-position-source-only-20261027 backend/tests/test_drawing.py::test_cnc_rounded_pocket_dimensions_map_to_unique_step_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /6.05s**。PDF共8页，第8页经 Poppler 130 dpi目检；`pdftotext -raw` 确认三项唯一映射与两项零定位回退原因。STEP/PDF SHA-256：`77be54e1a6eda412ef943fdad4917ef4ec5911a1be436bcdae094403f0c9fdf4` / `bee05cc5d4e6ba835e038cd46877ec28af3685b6a3c584b4d715892ec7091a17`。
- 本次只增加 fixture/断言和文档，生产映射未改；完整绘图模块 **71 passed /1 warning /206.63s** 在本次零定位补例前通过，该边界由上述定向 STEP/PDF测试验证。隔离测试未改 `.local-data/`；`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，继续其它局部尺寸与交付边界。


## 2026-10-27：P7.4 零半径外壳角回退来源索引

- 扩展 `backend/tests/test_drawing.py::test_shell_corner_radius_requires_four_unique_step_cylinders`，从真实 enclosure fixture 构建 `corner_radius=0`、零拔模的方角壳体 STEP。几何仍为有效单实体，但没有圆柱角壁；唯一的 `shell.corner_radius` 注释不生成半径投影，保留 PDF 来源索引并写明无法匹配 STEP 圆柱面。已有 `corner_radius=4` 仍映射四个唯一圆柱角壁，拔模壳体仍回退。
- 定向隔离真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-square-shell-zero-corner-source-only-20261027 backend/tests/test_drawing.py::test_shell_corner_radius_requires_four_unique_step_cylinders` → **1 passed /1 Starlette-httpx 弃用提醒 /4.75s**。方角 PDF共5页，第5页经 Poppler 130 dpi目检；`pdftotext -raw` 验证参数 ID 与圆柱面回退原因。STEP/PDF SHA-256：`e3e7263d0361c52704324157110ca1fcb96916cfcfb867af0a819546fc9f01dc` / `71a75ab76dfc8267038c8c1eacf3fa2a6a2a9702e52287f4f5144ffd9232cc5f`。
- 本次只增加真实 fixture/断言和文档，生产代码未改。完整绘图模块 **71 passed /1 warning /206.63s** 早于方角补例；新增边界由定向 STEP/PDF 回归验证。隔离测试未改 `.local-data/`，`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，继续其它局部投影边界。


## 2026-10-27：P7.4 腔槽与外壳退化圆角完整回归

- pocket `corner_radius=0`、`x/y=0` 和 shell `corner_radius=0` 三类真实 STEP/PDF 边界测试加入后，完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-degenerate-radius-boundaries-final-20261027 backend/tests/test_drawing.py` → **71 passed /1 Starlette-httpx 弃用提醒 /209.05s**。新变体与现有圆角正值、坐标旋转/倾斜、STEP 唯一面匹配和索引分页用例均通过；`.local-data/` 未改。
- 本次完整回归只运行验证，没有代码修改。`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍 `[ ]`，下一步继续清单中尚未验证的局部投影与 PDF 交付边界。


## 2026-10-27：P7.4 零圆角矩形钣金槽平面尺寸映射

- 新增 `backend/tests/test_drawing.py::test_square_sheet_slot_maps_planar_dimensions_but_not_zero_radius`。100×60×2 mm真实平板切出 x=12、y=18、长20、宽8、圆角0 mm 的有效单实体矩形槽 STEP；最终 STEP 四张平面侧壁的边界、法向和面积唯一匹配后，`sheet_cutout.x`、`y`、`length`、`width` 均生成局部投影。没有圆柱角壁，因此 `corner_radius=0` 仅留参数来源索引，不生成 R0 标注。
- 定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-square-sheet-slot-zero-radius-final4-20261027 backend/tests/test_drawing.py::test_square_sheet_slot_maps_planar_dimensions_but_not_zero_radius` → **1 passed /1 Starlette-httpx 弃用提醒 /3.39s**。A3 PDF共10页；第7页宽度投影和第10页来源索引经 Poppler 130 dpi渲染目检，文本断言核对四项唯一映射及圆角回退原因。STEP/PDF SHA-256：`6cd22421f78e5086fa0f0af8cc2df7f1cf0fdcf66804f39f9991efaa57bd3234` / `43f61eaf034d901f4a11aea05147b0a697369d953197ac374384792adb26c269`。
- 完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-square-sheet-slot-zero-radius-final-20261027 backend/tests/test_drawing.py` → **72 passed /1 Starlette-httpx 弃用提醒 /209.75s**。只增加真实 STEP/PDF fixture 与断言，并同步 architecture/contract 中零圆角槽的映射范围；生产映射代码、API和 Project 契约字段未变。测试库隔离、`.local-data/` 未改，`git diff --check` 通过；全量 `make test`/`make build` 未运行。P7.4 仍进行中。


## 2026-10-27：P7.4 CNC 沉孔通孔全深投影

- 扩展 `backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces`。50×40×20 mm毛坯上的 Ø4 mm通孔深度等于毛坯全厚20 mm，并有 Ø10×4 mm沉孔。回读有效单实体STEP后，小孔圆柱壁实际长度为16 mm、沉孔壁4 mm；PDF的 `depth` 投影跨完整20 mm并以沉孔直径为外形宽度，`hole_diameter`只标实际剩余小孔侧壁。六项标注（孔径、沉孔径、沉孔深度、总深度、x/y定位）全部唯一匹配同版STEP。
- 定向真实STEP/PDF回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-through-hole-projection-final-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /5.67s**。A3 PDF共11页，第6页总深度投影、第11页来源索引经Poppler 130 dpi渲染目检；文本断言确认完整深度20 mm与六项映射。STEP/PDF SHA-256：`fc3646128ba66f33cf03dfb9c8afc47a4e07e431bee565fb96dfa4eca9029ab0` / `5f7f7b8fc5d938182787c0b3e9cd8f26f00132dca852b247f476f17a5d7ed215`。
- 本次仅增强现有真实几何回归，没有生产映射/API/契约结构改动。最近完整绘图模块 **72 passed /1 warning /209.75s** 在本变体加入前通过；新增通孔场景由包含既有盲孔、旋转/倾斜、重复目标的定向测试覆盖。测试库隔离、`.local-data/` 未改；全量 `make test`/`make build` 未运行。P7.4 继续进行中。


## 2026-10-27：P7.4 PDF 历史修订与 STEP 完整性 API 复验

- `backend/tests/test_drawing_integrity.py` 的 API 集成覆盖三种有效 STEP 但与该修订几何记录不符的情况：包围盒、体积、实体数。三类 `/export/pdf` 均以冲突/校验错误拒绝，不返回 PDF SHA；批准端点也拒绝，且 operation store 中不生成批准记录。恢复原始 STEP 字节后，同一修订的 PDF 内容与 SHA 恢复一致。
- 另一个端到端测试先保留版本2，改动毛坯尺寸生成版本3，分别回读两版 STEP，核实尺寸、SHA 与两份PDF不同；版本3批准记录保存版本3实际 STEP SHA，而之后再次请求版本2仍得到原历史 PDF 字节。
- 复验命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-integrity-api-20261027 backend/tests/test_drawing_integrity.py` → **4 passed /1 Starlette-httpx 弃用提醒 /14.78s**。本次只复验既有 API/数据一致性实现，未改产品代码；测试库隔离、`.local-data/` 未改，`git diff --check` 通过。未运行全量 `make test`/`make build`；P7.4 保持进行中。


## 2026-10-27：P7.4 关闭沉孔选项的普通通孔投影

- 扩展 `backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces`：毛坯为50×40×20 mm，普通通孔由一个 Ø4 mm圆柱切穿全厚，`depth=20 mm`，`counterbore_diameter=counterbore_depth=0`（契约定义为关闭沉孔）。最终STEP为有效单实体，只有一张小孔圆柱壁。孔径和总深度都映射该同版 STEP，长度/孔径显示为20 mm/Ø4 mm；x/y定位也唯一。零值沉孔直径/深度标注保留在来源索引，明确无对应STEP沉孔圆柱，不生成虚构的沉孔尺寸页。
- 定向真实STEP/PDF命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-disabled-through-hole-projection-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /6.45s**。A3 PDF共9页，第4页通孔深度投影和第9页来源索引经Poppler 130 dpi渲染目检；PDF文本核对4项唯一映射和2项零值沉孔索引回退。STEP/PDF SHA-256：`1ca99e5bc08f81ae43528ecb742c5fbd71be07a39f8b60ac6730220756d822f0` / `11cd7187e87c1e3aa9d03072e50398fa0bb66aee11bb1fad9fdffef90173735f`。
- 本次只扩展真实 STEP/PDF 回归，未改生产映射/API/契约；此前完整 `test_drawing.py` **72 passed /1 warning /209.75s** 在新增此变体前通过。本次定向用例还运行原有盲孔、带沉孔通孔、旋转/倾斜与重复目标断言。测试库隔离、`.local-data/` 未改；全量`make test`/`make build`未运行，P7.4继续进行中。


## 2026-10-27：P7.4 关闭沉孔来源索引明确说明

- 调整 `backend/app/drawing.py::_step_dimension_annotations`：当 CNC counterbore 的直径与深度都为0时，针对这两个零值参数的标注保留来源索引，并说明“沉孔已关闭，没有对应 STEP 圆柱面”；其它圆柱面无法唯一匹配时，仍使用通用匹配失败原因。无沉孔的通孔孔径、总深度与定位尺寸行为不变。
- 扩展 `backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` 检查 API 共享 PDF 生成器输出的原文与9页 A3 PDF 索引。定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-disabled-reason-pdf-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /6.45s**；第9页经Poppler 130 dpi目检。STEP/PDF SHA-256：`3aafa57ed2b5d6fd1d528a443de46a153ef0bc3da23e3d82e02f47a92b950ce7` / `97c3dcfbb5ea91476d27a25a398e68f8e493aea489ee28d045693ea7a3364c5a`。
- 只改回退原因文字及断言，没有变更几何、尺寸映射、API或schema。测试库隔离、`.local-data/`未改，`git diff --check`通过；全量 `test_drawing.py`、`make test`及`make build`未在本次代码改动后运行，P7.4仍进行中。


## 2026-10-27：P7.4 关闭沉孔说明的完整工程图回归

- 回退原因更改后完整运行 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-disabled-counterbore-reason-full-20261027 backend/tests/test_drawing.py` → **72 passed /1 Starlette-httpx 弃用提醒 /212.08s**。这包含既有绘图 API/分页、姿态、局部 STEP 投影、盲孔/沉孔、重复目标，以及新增无沉孔普通通孔索引原因场景。
- `git diff --check` 通过，隔离测试库未改 `.local-data/`。本次完整回归无失败；全项目 `make test` 与生产 `make build` 尚未运行，P7.4保持 `[ ]`。


## 2026-10-27：全工作区测试复验

- 执行 `make test`，后端 `sh scripts/test-backend.sh -q` → **347 passed /1 Starlette-httpx 弃用提醒 /514.41s**；Chrono solver 基线 `python -m unittest discover -s scripts/solvers -p 'test_baselines.py'` → **18 passed**；前端 `npm test` → **142 passed /5 files**。该运行在关闭沉孔来源原因的生产改动后完成，各阶段均返回成功，没有测试失败。
- 随后执行 `make build` 成功：TypeScript 检查通过，Vite 完成生产构建；生成 JS bundle 1,012.33 kB（gzip 271.22 kB），Vite 提醒该 chunk 超过500 kB。后端测试使用隔离项目库，`.local-data/` 未改；全项目测试/build 检查后未发现失败。P7.4仍未完成。


## 2026-10-27：P7.4 XZ/YZ 单圆 CNC 草图尺寸投影

- 将 XZ/YZ 局部投影扩展到单圆 CNC `cut`/`hole`：圆半径约束与特征切深仅在最终同版 STEP 的圆柱半径、轴线、圆柱面积、轴向范围和零件局部边界均唯一匹配时出图。XZ 测试实例绕全局 Z 轴旋转 30°，YZ 测试保持基准姿态；每个平面都覆盖 `cut` 和 `hole`。有效圆轮廓的深度与半径均唯一映射，PDF 分别标注深度与 R2；XZ/YZ 单弧加弦 profile 仍保守地只进来源索引。XZ `cut` 场景也复验批准记录绑定当前 PDF/STEP SHA、下载批准页以及标注变更后批准失效。
- 完整 STEP 导入 API 集成模块：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-nonxy-local-axes-regression-20261027 backend/tests/test_step_import.py` → **15 passed /1 Starlette-httpx 弃用提醒 /128.61s**。完整工程图模块：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-local-axes-regression-20261027 backend/tests/test_drawing.py` → **72 passed /1 warning /216.86s**。
- XZ/YZ 两份真实 API 导出 PDF 的第3页切深、第4页 R2 标注与第7页来源索引经渲染目检；圆孔两项显示唯一映射，弧加弦目标显示来源索引。`git diff --check` 通过，测试数据库隔离且 `.local-data/` 未改。全量 `make test` 与 `make build` 最近一次在本次生产改动前通过，本轮未重跑；这两项完整检查应在后续适合的检查批次运行。P7.4 仍进行中。


## 2026-10-27：P7.4 XZ/YZ 单弧加弦 CNC 投影

- 扩展标准 XZ/YZ 平面的单弧加弦 CNC `cut` 映射：求解后的弧几何必须与最终同版 STEP 圆柱弧壁在半径、圆心/轴线、扫角、面面积及轴向范围唯一匹配；弦线平面壁也必须在法向、面积和包围盒唯一匹配。匹配后 `feature.length`、`radius`、`arc_angle` 三项分别生成 STEP 投影；半径/角度页将实际 STEP 面重投影到草图局部平面。支持实例绕全局 Z 轴旋转。其它 profile 和不支持的姿态仍只列来源索引；几何与 STEP 不一致的负例验证整组回退。
- 真实 API/STEP/PDF 参数化回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-arc-chord-yaw-matrix-20261027 backend/tests/test_step_import.py::test_non_xy_single_circle_and_arc_chord_dimensions_map_to_step_faces` → **6 passed /1 Starlette-httpx 弃用提醒 /16.07s**。覆盖 XZ/YZ × 单圆 cut/hole 与单弧加弦 cut，所有六个场景实例均绕 Z 轴旋转 30°；单圆仍映射切深/半径，弧加弦映射切深/R3/120°。
- 完整绘图模块：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-arc-chord-final2-20261027 backend/tests/test_drawing.py` → **72 passed /1 warning /211.27s**；完整 STEP 导入模块：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-nonxy-arc-chord-final2-20261027 backend/tests/test_step_import.py` → **15 passed /1 warning /125.13s**。单元负例 `test_xz_arc_profile_does_not_claim_nonmatching_step_faces` 通过，确认同版 STEP 形状与求解轮廓不匹配时不会误认领尺寸。
- XZ/YZ 导出的真实 PDF 第3页切深、第4页 R3、第5页120°标注经115 dpi渲染目检；第8页索引文本核实三项状态均为唯一 STEP 映射。PDF/STEP SHA-256：XZ PDF `fad572741f4dc6d9ef86fb1411eae15084d0f4d08fb267d467c7464bf5436f16`、STEP `f3b2bca08f57c28d6415003c4143d4c2abb04019fd2aaeba1a615826c6cd5646`；YZ PDF `4586e08c3e3bc56f20b3863343bf50518b9691ae6f3ce4e7c28c972dc0d8d792`、STEP `d5ef65fc954b8edff6bf6fc1a3be5f3c3571f1438ef5899321059a9ce30aaff5`。渲染与 PDF QA 文件位于 `.artifacts/pdf-qa/pytest-nonxy-arc-chord-yaw-matrix-20261027/`。
- 首次并行运行两个完整模块时系统磁盘空间不足，出现 `ENOSPC` 和随后的 SQLite I/O 错误；清理本轮专属 pytest 临时目录后分别串行运行，两模块均完整通过。测试数据库隔离、`.local-data/` 未改。`git diff --check` 通过；全量 `make test`/`make build` 最近一次在本轮生产代码改动前通过，本轮未重跑。P7.4 继续进行中。


## 2026-10-27：P7.4 XZ/YZ 圆弧投影复验

- 将 YZ 单弧加弦场景改为父级和子级各旋转 15°，累计全局 Z 旋转 30°；同版 STEP 的切深、R3 与120°仍分别唯一映射。参数化完整 API 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-arc-chord-parent-child-yaw-final2-20261027 backend/tests/test_step_import.py::test_non_xy_single_circle_and_arc_chord_dimensions_map_to_step_faces` → **6 passed /1 Starlette-httpx 弃用提醒 /16.15s**。XZ/YZ 半径页及 YZ 角度页经115 dpi渲染复核。
- 强化不匹配单测：草图约束半径为 R4，而最终 STEP 圆弧半径为 R3；3项标注均拒绝投影并保留各自明确的索引原因。`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-xz-arc-mismatch-negative-final-20261027 backend/tests/test_drawing.py::test_xz_arc_profile_does_not_claim_nonmatching_step_faces` → **1 passed /1 warning /4.22s**。
- 复合姿态场景 STEP/PDF SHA-256：XZ STEP `3bd97e148d258f53e5b4439f51ec74c11b41fba77bfadce65914fcee2ce55d08`，XZ PDF `55c74a3dfbad3a6fecf288cb4f092f142f267a1190717e8b496cac5f679f2213`；YZ STEP `48f2e0be722a28d11477e1fa536ee279e2655d594b46588b78892ee28af918f4`，YZ PDF `1c75a66e7714a9e3eadf1fe11163b37972d61d7ae2cdedfa4c0dc36cad3f91ea`。QA 文件与渲染图位于 `.artifacts/pdf-qa/pytest-nonxy-arc-chord-parent-child-yaw-final-20261027/`。`git diff --check` 通过；全量 `make test`/`make build`未运行，P7.4继续进行。


## 2026-10-27：P7.4 XZ/YZ 单 wire 直线切削深度投影

- 将 `_sketch_profile_faces` 的平面侧壁匹配推广到标准 XY/XZ/YZ 草图平面：先把 solver 最终边端点按局部平面基向量和实例姿态变换到 STEP 坐标，再逐边核对平面法向、面积、三维包围盒，只有每条闭合线框侧壁均唯一匹配时才生成 `cut.length` 投影。保留原有 XY 行为，并覆盖绕全局 Z 轴旋转的 XZ/YZ 单 wire 三角轮廓；多 wire、非 XY 单边约束仍保留索引。
- 完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-polygon-final-20261027 backend/tests/test_drawing.py` → **72 passed /1 Starlette-httpx 弃用提醒 /211.17s**。完整 STEP 导入模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-nonxy-polygon-final-20261027 backend/tests/test_step_import.py` → **17 passed /1 warning /129.03s**（该次使用四边形 profile）；将 API fixture 改为三角轮廓后，XZ/YZ 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-polygon-api-triangle-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k polygon` → **2 passed /1 warning /5.26s**。
- XZ/YZ PDF 第3页深度尺寸页经 Poppler 115 dpi渲染目检，分别标注20 mm和10 mm切深，索引页状态为唯一 STEP 映射；PDF/STEP SHA-256：XZ PDF `fa0b657f949f631669e0b2c11d544e2aa113c22c2fb801f0166a8a81402b3a12`，同版 STEP `b0792dc2002054db6a78a1e65fb1d206af13de28b587f270ee9f7933e1310850`；YZ PDF `d40d71ce679dd8eb3d41bb0a757d3ee33e162737c070860f5b57a37dddf0d969`，同版 STEP `0adbfe0904ae5b35a436b6fd5c27cdf0ace0116613ee33664f418855334399d5`。QA 文件和渲染图位于 `.artifacts/pdf-qa/pytest-nonxy-polygon-api-triangle-20261027/`。
- 清理了本轮完整模块生成的 pytest basetemp 数据库，保留上述 STEP/PDF/渲染证据；磁盘可用空间恢复到约466 MiB。`git diff --check` 通过，`.local-data/`未改。未重跑全量 `make test`/`make build`；P7.4 继续进行中。


## 2026-10-27：P7.4 XZ/YZ 单 wire 单边长度投影

- 扩展 `_sketch_polygon_line_face` 至 XY/XZ/YZ：对 XZ/YZ 单 wire 纯直线轮廓，按草图 entity ID 读取 solver 最终边，验证约束边长，再用局部草图平面视图投影唯一匹配的最终 STEP 侧壁。侧壁仍须法向、面积和三维包围盒一致；匹配失败时沿用来源索引回退。参数化 API 用例让零件实例绕全局 Z 轴旋转 30°，分别覆盖 XZ、YZ 三角切削；没有改变 schema/API。
- 真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-single-edge-length-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k polygon` → **2 passed /6 deselected /1 Starlette-httpx 弃用提醒 /5.84s**。既有 XY entity-ID 边长回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-single-edge-xy-regression-20261027 backend/tests/test_drawing.py::test_polygon_edge_length_annotation_uses_entity_id_when_sides_share_a_length` → **1 passed /1 warning /2.18s**。PDF 文本确认两项尺寸均唯一映射，切深分别为20 mm和10 mm，选中边长为6 mm。
- 两份真实 PDF 第4页展示 STEP 侧壁矩形、切深和边长标注，第7页索引均记录唯一匹配；第4页以 Poppler 115 dpi 渲染并目检。XZ PDF/STEP SHA-256：`f6a73dc5a9c47726ca5aca55e06b111c6c3abcb756a7d2929688702485df3e91` / `1e6936a9f7fc8241accbd5df1c2971ef53046e8a47efa79b3c774d22c65f9082`；YZ PDF/STEP：`4d49ddc9a588065a724e4f41e52278cd5b3ba713994a9f91af8beecf264248b1` / `1857678410c68227c46c98ea6c849c0f6fa5145ccc48903c04b0ce62328f8edd`。PDF、STEP 和渲染图在 `.artifacts/pdf-qa/pytest-nonxy-single-edge-length-20261027/`。
- `git diff --check` 通过，测试使用隔离数据库，`.local-data/` 未改；无运行任务。完整 `test_step_import.py`、`make test` 与 `make build` 未在本次改动后运行；全量门禁待释放磁盘空间后执行。P7.4 仍进行中，下一步继续非 XY 曲线 profile 与 multi-wire 投影边界。


## 2026-10-27：P7.4 XZ/YZ 双弧胶囊槽投影

- 将现有 XY 双半圆弧/双直线胶囊槽 `cut.length` 匹配器扩展到 XZ/YZ。求解后必须保留单闭合 wire、两段半圆弧、两条平行直边；两个圆柱弧壁与两个 STEP 平面直壁分别按半径/轴线/面积/包围盒唯一匹配，之后将同版 STEP 侧壁变换到草图局部平面投影。支持实例绕全局 Z 轴旋转；不改变 API/schema。
- 参数化真实 API→STEP→PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-capsule-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k capsule` → **2 passed /8 deselected /1 Starlette-httpx 弃用提醒 /5.74s**。XZ/YZ 均生成唯一映射，PDF 第3页切深分别为20 mm、10 mm，槽宽均为4 mm；来源索引状态为唯一 STEP 映射。
- 随后重跑完整非 XY 尺寸参数化函数：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **10 passed /1 warning /23.07s**；XZ/YZ 圆、弧加弦、三角单边约束和胶囊槽全部通过。XY 胶囊槽及重复 profile 防重回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-xy-capsule-nonxy-extension-20261027 backend/tests/test_drawing.py::test_capsule_sketch_cut_maps_unique_step_faces_and_rejects_duplicate_profiles` → **1 passed /1 warning /2.57s**。
- 两份 PDF 第3页以 Poppler 115 dpi 渲染目检。XZ PDF/STEP SHA-256：`6cf6b5e349cb053ff7ccfabc2c6d22594841a48d77e874bad837804dc1034b81` / `964f613bf4cd47b387cb536f1dc527413876e7ba18e482e78515357a494e3efc`；YZ PDF/STEP：`049c9fefe4959a65523fb41047b4d117733a2ceb752274ec08b963939e796105` / `1547c9fde7e0257b3195d7b271c94b289f00b6323ecce8aa0137cfabc07e11f7`。PDF、STEP 与渲染图保存在 `.artifacts/pdf-qa/pytest-nonxy-capsule-20261027/`。
- `git diff --check` 通过，隔离测试未改 `.local-data/`。完整 `test_step_import.py`、`make test` 和 `make build` 未在本次更改后运行；磁盘空间约443 MiB。P7.4 继续进行中，后续处理其它非 XY 曲线、约束及 multi-wire 投影。


## 2026-10-27：P7.4 XZ/YZ multi-wire 圆孔切深投影

- CAD multi-wire `cut` 从 XY 扩至标准 XY/XZ/YZ 平面，保留闭合 line/arc/circle 限制、wire 面积与相交检查、每个 cutter 的目标材料交集检查。真实导入零件 API 回归验证 XZ/YZ 各切除两个互不相交的完整圆 wire，STEP 回读有效；drawing 侧逐一匹配两个圆柱壁，只有全部圆壁唯一时才为 `feature.length` 出图。混合圆与三角线 wire 虽通过真实 CAD/STEP 构建，但 PDF 深度只列来源索引，不生成投影。该混合轮廓负例限定了非 XY PDF 当前只支持完整圆 wire。
- 完整非 XY 尺寸参数化函数 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **14 passed /1 Starlette-httpx 弃用提醒 /29.90s**，覆盖 XZ/YZ 圆 cut/hole、单弧加弦、纯线三角单边约束、双弧胶囊、双圆 wire 唯一映射及混合 wire 来源索引回退。现有 XY multi-wire 控制回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-xy-multiwire-final-20261027 backend/tests/test_drawing.py::test_multiwire_cut_depth_maps_when_collinear_edges_merge_in_step` → **1 passed /1 warning /3.16s**。
- XZ/YZ 双圆 wire 的 PDF 第3页展示两处各宽2 mm的 STEP 侧壁投影、总跨度6 mm与切深20/10 mm；整体三视图保留两圆的真实位置。第3页以 Poppler 115 dpi渲染目检，PDF 索引文本确认切深唯一映射，混合 wire 索引写入“多 wire 轮廓不能逐边唯一映射到 STEP 侧壁”。XZ PDF/STEP SHA-256：`3b55cc9a08e6fb87f80eefa8cf23adb24c26e5e466009b84a6c28b9989bfa35e` / `b66753128b18b28f4cd80fa1d6b398ac7abebadf5c891d52bd4f7942db27cc09`；YZ PDF/STEP：`7bf2b47726ebacde91232988e2481cc7b8c17de996e41cace0ecacc12e7217c0` / `1ba83c0430f6dffe7a84d4365e6bc0866921c1522fd50aacbe86bbd81a8fe62d`。QA 文件和渲染图保存在 `.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027/`。
- `git diff --check` 通过，测试库隔离且 `.local-data/` 未改。完整 `test_step_import.py`、`make test` 与 `make build` 未在本次改动后运行；当前磁盘空间约427 MiB。P7.4 保持进行中；后续继续非 XY 混合 wire 曲线及更多唯一 STEP 视向验收。


## 2026-10-27：P7.4 XZ/YZ line/circle 混合 multi-wire 投影

- 在前一轮 mixed circle+triangle 真实 STEP fixture 上扩展 drawing mapping：XZ/YZ multi-wire 允许闭合 line/circle wire 组合；每条直边壁按最终 STEP 法向、面积和包围盒唯一匹配，每个圆 wire 对应 STEP 圆柱壁按半径、轴线、面积和包围盒唯一匹配。圆弧参与的非 XY multi-wire 保持来源索引，直到补齐真实 STEP/PDF 验收。侧视自动选择局部 x/y 跨度较大的轴，避免分离 wire 沿投影方向重叠。
- 完整非 XY 尺寸参数化函数 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **14 passed /1 Starlette-httpx 弃用提醒 /30.51s**。XZ/YZ 两个 mixed circle+triangle case 均有4个唯一 STEP 侧壁（1 cylinder、3 plane），PDF 深度唯一映射；定向 `-k mixed_multiwire` 回归 **2 passed /12 deselected /1 warning /5.88s**。XY 原有 multi-wire 控制 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-xy-multiwire-final-20261027 backend/tests/test_drawing.py::test_multiwire_cut_depth_maps_when_collinear_edges_merge_in_step` → **1 passed /1 warning /3.16s**。
- XZ/YZ PDF 第3页标注 STEP 侧壁轮廓跨度7 mm、切深20/10 mm；PDF 文本与索引检查通过，第3页以 Poppler 115 dpi渲染目检。XZ PDF/STEP SHA-256：`63f85cce0f274cef2b0092b182c9b83147a6b0c3f0cf8b58f7767d424c68251c` / `a4596eb19be3fafa8fceb6a8f173397a73b989c9e5023adb281fba5e4029228d`；YZ PDF/STEP：`4f00e0bb6a5257010a3cfcd5a2badee64bd21f0e861edb3305f2732e2f4a6e9a` / `08013acea40444abd6ebb209e24c4b8d0492ce56cd48d0f5ec1459d459763f43`。QA 位于 `.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027/`。
- `git diff --check` 通过，测试库隔离且 `.local-data/` 未改。完整 `test_step_import.py`、`make test` 与 `make build` 未在本次改动后运行；磁盘可用空间约421 MiB。P7.4 仍进行中；下一步覆盖非 XY arc multi-wire。


## 2026-10-27：P7.4 XZ/YZ 弧加弦与圆 multi-wire 投影

- 扩展 `_sketch_multiwire_cut_faces` 的 XZ/YZ 匹配：一个闭合 arc+chord wire 与一个分离 circle wire 共用一次 `cut.length` 投影。弧壁按圆柱轴/圆心/半径/扫角/面积/包围盒匹配，弦壁按平面法向/面积/包围盒匹配，圆 wire 逐一匹配圆柱壁；所有目标唯一后才出图。示例包含2个圆柱壁和1个弦线平壁，支持绕全局 Z 轴30°实例姿态。
- 完整非 XY 参数化函数 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **16 passed /1 Starlette-httpx 弃用提醒 /34.02s**。新增定向 `-k multiwire_arc` 回归 → **2 passed /14 deselected /1 warning /5.85s**；API 检查 STEP 有效、四个最终面全部唯一、PDF 深度索引唯一。原 XY multi-wire 控制回归仍为 **1 passed /1 warning /3.16s**。
- XZ/YZ PDF 第3页标注真实 STEP 轮廓跨度7.00035 mm及切深20/10 mm，经 Poppler 115 dpi渲染目检。XZ PDF/STEP SHA-256：`b5d7d81b97dcfa7fb9034f44f4ccb57ee81ee1c968ffd6d02c49875f79531199` / `5672ef571a73bd4aa02a761885a11a2e9e2cc83aeab9ba8dd9fffa9239e34f17`；YZ PDF/STEP：`adee16ce0123300081b961bbb8dade6072c9aef94c29344dfc73a9125e8a1d6a` / `e6d19f88bc20f04001812ee7bfab50d30d5d628d1453112cc876760ff2ae9c3f`。文件与渲染图在 `.artifacts/pdf-qa/pytest-nonxy-profile-matrix-final-20261027/`。
- `git diff --check` 通过，测试库隔离、`.local-data/` 未改。完整 `test_step_import.py`、`make test` 和 `make build` 未运行；磁盘可用空间继续偏低。P7.4 后续继续验证多弧/分段弧和共享曲面边界。


## 2026-10-27：P7.4 XZ/YZ 多弧 multi-wire 切深投影

- 扩展 `backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces`，新增两个分离的 arc+chord D 形闭合 wire，分别包含半径2.5 mm、扫角120°的圆弧。真实 API/CAD 构建后，X/Z 与 Y/Z 草图的同版 STEP 均由2个圆柱弧壁和2个弦线平壁组成；`cut.length` 逐面唯一匹配后才出图。此 fixture 验证多个 wire 中多个 arc 段，不扩大曲线类型/API/schema 支持。
- 新增定向真实 API→STEP→PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-double-arc-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k multiwire_double_arc` → **2 passed /16 deselected /1 Starlette-httpx 弃用提醒 /5.24s**；完整非 XY 参数化函数同命令去掉 `-k` → **18 passed /1 warning /37.21s**。测试断言 STEP 两实体有效、匹配子形状正好4面（2 cylinder、2 plane），PDF 唯一映射及切深分别为20 mm/10 mm。
- XZ/YZ PDF 第3/6页经 `pdftotext` 与 Poppler 115 dpi 渲染目检，显示同版 STEP 投影跨度9.41627 mm、切深20 mm/10 mm，页面比例与尺寸箭头布局正常。PDF/STEP SHA-256：XZ `2033babdd1047b13ec788b08f357c94aecd0e7cf331214fb4b783771f735b1a8` / `419774473c64ac8c3c9dbdb2b0c4b4791d685a2db6d2151dbcc7cf2a99cca50e`；YZ `6bbb3221137ee2a852acd530c31611c396a9d1c2b546fb7f66d659c4d070be99` / `2c9de6ac5438793c2f323c12de41e7086ee9cca89fad1d92cd9d6d6fb0f9cc25`。PDF、STEP 与页面图保存在 `.artifacts/pdf-qa/pytest-nonxy-profile-matrix-double-arc-final-20261027/` 的 `test_non_xy_sketch_dimensions_8` 和 `_17`。
- 本轮仅新增测试 fixture/断言和接续文档，没有生产代码、API 或 schema 变化。隔离测试未改 `.local-data/`，`git diff --check` 通过，无运行任务。完整 `test_step_import.py`、`make test`、`make build` 未运行；磁盘可用空间约382 MiB。P7.4 仍 `[ ]`；下一步测试同一 wire 分段弧及多个 wire 共享最终 STEP 圆柱壁时的唯一匹配/来源索引回退。


## 2026-10-27：P7.4 XZ/YZ 重复圆弧侧壁来源索引

- 修复工程图轮廓签名只接受 XY 的缺口：`_sketch_profile_signatures` 现在按标准 XY/XZ/YZ 草图基向量把 solver 点映射到零件局部三维位置，并将切削法向纳入边签名，避免跨平面误认共享壁。`_same_reversed_profile_cut_wall` 按草图法向比较切深区间，支持相反方向但完整轮廓/区间等价的重复切削。
- 新增 `backend/tests/test_drawing.py::test_non_xy_duplicate_arc_profiles_do_not_double_claim_step_walls`，对 XZ/YZ 各验证同向重复以及反向等价两种真实 arc+chord cut。STEP 回读均为有效单实体；两草图的深度、半径和弧角六项只保留来源索引。轮廓偏移0.001 mm的近似 profile 不会被误判为重复。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-duplicate-arc-wall-20261027 backend/tests/test_drawing.py::test_non_xy_duplicate_arc_profiles_do_not_double_claim_step_walls` → **4 passed /1 Starlette-httpx 弃用提醒 /9.16s**；完整绘图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-duplicate-arc-wall-20261027 backend/tests/test_drawing.py` → **76 passed /1 warning /218.93s**；随后新加的跨平面签名回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-profile-signature-cross-plane-final-20261027 backend/tests/test_drawing.py::test_duplicate_profile_signatures_keep_shared_edges_on_different_planes_distinct` → **1 passed /1 warning /2.54s**；非 XY API→STEP→PDF 参数矩阵 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-signature-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **18 passed /1 warning /39.73s**。
- XZ/YZ PDF 第6/6页通过 `pdftotext` 和 Poppler 115 dpi目检，切深/半径/弧角均显示“不同草图引用同一 STEP 侧壁”的索引回退。PDF/STEP SHA-256：XZ `32ba9302df3ec1e039b71e5c2e3f658a48bde427898a079d1ec5deea62c582d3` / `13da0d7fc67a061061f906ccec31e653ca8a13583d2f24178ca82072fb5e0eb6`；YZ `0d00a5e2c689ba918a292315e782abf293662e9b97093f669f0e9f35dd715c8e` / `dff838a48fef745a1a9c367113b7819133364bd696fd781a0aee6ca3e9f7cb66`。PDF、STEP与渲染图保存在 `.artifacts/pdf-qa/pytest-nonxy-duplicate-arc-wall-20261027/test_non_xy_duplicate_arc_prof0` 和 `...prof2`。
- 架构、契约、计划和验证记录已同步；`.local-data/` 未改，`git diff --check` 通过，无运行任务。完整 `test_step_import.py`、`make test` 和 `make build` 未运行，可用磁盘约351 MiB。P7.4 仍 `[ ]`；接下来覆盖非 XY 部分共弧/分段弧，确认唯一 STEP 子形状映射及重复壁回退。


## 2026-10-27：P7.4 XZ/YZ multi-wire 共圆柱弧归属

- `backend/app/drawing.py::_sketch_multiwire_cut_faces` 现在逐 wire 先将相邻共圆弧合并后匹配同版 STEP 圆柱面；如最终 STEP 保留分段面则按 solver 原始弧段再次尝试，仍需每段都唯一。这样同一 D 形 wire 的双60°弧在 STEP 合成一张120° cylinder face 时能正确映射，同时保留共弧面/弦壁未匹配时的来源索引回退。没有改变 API/schema。
- `backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` 新增 XZ/YZ `multiwire_segmented_arc`：一个双60°弧+弦 D 形 wire 与一独立圆 wire；API 构造并 STEP 回读后，弧壁按合并后的120° trim 唯一匹配，所有三张侧壁映射成功。新增 `multiwire_coaxial_arc`：两段角区间分离、同圆心/半径/轴线的 D 形 wire；STEP 中两弧壁分别具有相同圆柱支撑几何但各自 trim、面积及包围盒唯一，切深仍可映射。另新增 `shared_arc_connected_wire` 负例：两个共弧闭合 loop 共享边后，solver 把输入合为一个闭合 wire，未达到 multi-wire profile 识别条件，PDF 深度留来源索引，不强行拆成 wire。
- 主要回归：完整 `backend/tests/test_drawing.py` 命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-multiwire-arc-grouping-20261027 backend/tests/test_drawing.py` → **87 passed /1 Starlette-httpx 弃用提醒 /236.61s**。完整非 XY STEP/API/PDF 参数矩阵 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-merged-arc-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **24 passed /1 warning /49.97s**。定向 coaxial-cylinder/connected-wire cases 为 **4 passed /18 deselected /1 warning /8.17s**；分段弧 multi-wire 为 **2 passed /22 deselected /1 warning /6.00s**。测试断言 STEP 有效、实体数、面类型/数量、圆柱半径/同轴及面积；PDF 页面切深和唯一/索引状态通过文本检查。
- XZ/YZ 分段弧投影页第3/6页及 connected-wire 回退索引页第5/5页由 Poppler 115 dpi渲染并目检。PDF/STEP SHA-256：XZ 分段弧 `d611333b2af5475105992bae7f2e5221369d12bdc75cc677beaab0368a873eef` / `c268986fddb1bbe52c725c2dd66284bdf6b8c27a94d36db60f4c3d6d5aecfbe2`；YZ 分段弧 `72529e1c5a475ffec16b465822c11e129501e2b06d5e31cce7c0d034e3180a38` / `ae0483aec8a25a5c9056aa1c582f87fb49dfd37058a5ebcc4359cbd5533aa5bb`；XZ connected source-only `e674332afe9ca036dc82e6c26539f8263b1745596ebf80bd81231fd3077184e3` / `20b0d4c5d967a55cae7c0411100dab7e4a93c3ded6d02a8d85c0638f19292b4a`；YZ connected source-only `22d3de4c65bd0ca262201e93a4abad0888370246d3b1163cc90035b3dd876959` / `ab01c975729675c0e16678bb1c366fdc40382c622ad5e4b92cf0248a683617ea`。文件、STEP、页面图位于 `.artifacts/pdf-qa/pytest-nonxy-profile-matrix-merged-arc-final-20261027/`。
- `.local-data/` 未改；`git diff --check` 通过；无运行任务。完整 `test_drawing.py` 与非 XY矩阵均在本轮生产改动后通过，未跑全量 `test_step_import.py`、`make test` 或 `make build`；磁盘可用空间约259 MiB。P7.4 保持 `[ ]`，下一步继续多 wire 混合圆弧/完整圆的共享 STEP 壁和近似 trim 容差验收。


## 2026-10-27：P7.4 分段弧保留 STEP cylinder 面回退

- 为验证 `_sketch_multiwire_cut_faces` 中“共圆弧先合并匹配、失败再按 solver 分段匹配”分支，新增 `backend/tests/test_drawing.py::test_multiwire_segmented_arc_faces_map_when_step_keeps_the_split`。测试为 XZ/YZ 各构建含两段相邻60°弧和弦的 D 形 wire，加一个独立完整圆 wire；用 OCCT 生成两个 cutter 后布尔切除，输出合法单实体 STEP。此 fixture 故意不调用 `.clean()`，让 STEP 回读保留两个独立但同轴、同半径的弧 cylinder face（各面积 `π*6 mm²`）和圆孔壁。合并后的120°弧无法匹配任一单独 STEP 面时，生产映射逐原始弧段找到两张 cylinder 面，剩余弦线平面/圆孔壁也唯一匹配，整体 `cut.length` 保持唯一投影。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-split-cylinder-fallback-20261027 backend/tests/test_drawing.py::test_multiwire_segmented_arc_faces_map_when_step_keeps_the_split` → **2 passed /1 Starlette-httpx 弃用提醒 /4.18s**。验证包括 STEP 回读有效、单实体、两张分段圆弧面、深度尺寸唯一映射、投影子形状含2个弧 cylinder+圆孔 cylinder+弦线 plane；PDF 来源索引也确认唯一映射。
- XZ/YZ PDF 第3页和第6页经 `pdftotext` 与 Poppler 115 dpi目检。PDF/STEP SHA-256：XZ `44507438cb324fbf22b45c4af66f50d45f31b520bc41314075a076c6da86af7a` / `0f42c8c53988985a7811306992d62570b6af7afc7add8555e104fe4d441c6607`；YZ `e40f300330e0ca8593ccff3e8ff7578d87f5f3af258241e749dbe6c47a55094e` / `93e54f498d6f6225e1a0b6ab4a73b29c0471aa8e106d664d491d9c97dbb44099`。文件、页面渲染位于 `.artifacts/pdf-qa/pytest-nonxy-split-cylinder-fallback-20261027/test_multiwire_segmented_arc_f0` 和 `_f1`。
- 本轮新增测试 fixture，无 API/schema 改动；它验证了之前 production+矩阵回归未触发的原弧段匹配 fallback。生产代码已由完整 `backend/tests/test_drawing.py` **87 passed** 和非 XY STEP/API/PDF 矩阵 **24 passed** 覆盖。`.local-data/` 未改，`git diff --check` 通过，无运行任务；未运行全量 `test_step_import.py`、`make test`、`make build`，磁盘可用约254 MiB。P7.4 保持 `[ ]`，下一步覆盖同支撑曲面更多 wire 组合/共享 trim 容差。


## 2026-10-27：P7.4 XZ/YZ 部分共弧与分段轮廓

- 将 `backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc` 从 XY 扩到 XZ/YZ，保留正向/反向切削与 B 弧单段/双段四种组合，共12个真实 OCCT→STEP→PDF 场景。两个 D 形 profile 部分共用60°圆柱弧面：B 保持单弧时，两项切深和 A 的 radius/angle 回退索引，B 的 radius/angle 在最终 STEP 唯一时投影；B 将共弧轮廓拆段时，所有相关目标都只列索引。
- 扩展 `test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only` 到 XY/XZ/YZ：单弧+整弦与两共圆弧+两段弦面积相同，导出并回读最终 STEP 后，两个 feature 深度及单弧 radius/angle 共4项全回退到来源索引。PDF 第6页文字均可见回退原因。
- 定向回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-partial-shared-arc-xy-xz-yz-20261027 backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc` → **12 passed /1 Starlette-httpx 弃用提醒 /24.01s**；`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-same-arc-chord-segmentation-xy-xz-yz-20261027 backend/tests/test_drawing.py::test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only` → **3 passed /1 warning /5.98s**。两个新平面均经 `pdftotext` 核对，代表性的 XZ/YZ 映射页和索引页以 Poppler 115 dpi渲染目检。
- partial shared 单弧 unique 代表 STEP/PDF SHA-256：XZ `e4a94093ab2ac28bac6983c41bb3283b19b5879abb6718c9448bf98bc826f397` / `a0da786388da85ec9680442c4b12965b785ac2c7fa228a77fe9ac398fcb5ca93`；YZ `39bfd09d4e973fa8a9a4d2a3b6a32c1f23e7c61323fa528c4d46fb9a4682052f` / `26ac5943acc5e75e5ac9f1d77b24dee6893be027bce423d11aa3cd251e766bed`。B 弧分段、全索引回退代表：XZ `981799b5e77344682f2da9a0cdda136f787d22797640cfd52f9f0db0c4918d7b` / `d9da335642e7e9339c1548d38b2d49129773d216c6ecc1f991fa920b6561c52d`；YZ `270b31b0fc400aad7ab8dc304ccec129d6ba3e8a2016228d73ba98fbf57e9b30` / `1922e4f9ffc7cef9e5b0c69fc546aa340a7d117fc3d2e9d9467be41757aaca4e`。同一轮廓单弧/分段等价 STEP/PDF SHA-256：XZ `a36c08b40c85ea50dc6ea930d924810483d52c8b36c8a2798490441be41be3f8` / `a09b3de3af6f196a4f3e6c7fe664d8936ef0a82a8f4e3cf90953052173963ba5`；YZ `22a68e5ae201c5e8019e6269013cc530546c656ce5b2c7b1f67ee51b54e6f3ae` / `af109de003ad229bdbe03934d6d1b074797d0677cf91f6d34e2694bd66462f43`。QA 文件和渲染图分别位于 `.artifacts/pdf-qa/pytest-partial-shared-arc-xy-xz-yz-20261027/`、`.artifacts/pdf-qa/pytest-same-arc-chord-segmentation-xy-xz-yz-20261027/`。
- 本轮仅扩展真实 STEP/PDF fixtures 和记录，无生产代码、API 或 schema 变化。`.local-data/` 未改，`git diff --check` 通过，无运行任务。未运行完整 `test_drawing.py`、`test_step_import.py`、`make test` 或 `make build`；P7.4 保持 `[ ]`。下一步验收单次 XZ/YZ multi-wire cut 内不同 wire 共用最终 STEP 圆柱壁的唯一归属与来源索引回退。


## 2026-10-27：P7.4 共轴近半径多 wire 的 trim 区分

- 新增 XZ/YZ `multiwire_near_coaxial_arc` API→CAD→STEP→PDF fixture：两个角区间分离的圆弧 wire 共用圆心/轴线，半径分别为3 mm与3.000001 mm。最终 STEP cylinder 的半径差为1e-6 mm，圆柱面面积差小于1e-4 mm²，但不同角向 trim 的最终包围盒仍可唯一匹配；两张 cylinder 面与各自平弦壁均各自唯一，因此 cut 深度投影唯一。这是近半径正例，不宣称已覆盖两个候选面都落入所有匹配容差的歧义负例。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-near-coaxial-arc-positive-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k multiwire_near_coaxial_arc` → **2 passed /24 deselected /1 Starlette-httpx 弃用提醒 /5.42s**。包含新增正例后的完整 XZ/YZ API→STEP→PDF profile 矩阵 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-profile-matrix-near-coaxial-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **26 passed /1 warning /52.67s**。
- XZ/YZ PDF 第3页由 `pdftotext` 核对唯一映射并经 Poppler 115 dpi目检。PDF/STEP SHA-256：XZ `0f9a4e9b6833048f9d6b3d315c607361798c889e1f01ea2cbd87f8cf6569a9b8` / `31656fa1463ccf20698d9b8bbae500ae33f81829d9c8d5bff6c8f48907238931`；YZ `d9cfa97b47fe6fc8a7716c7e2a435c9612a455a511fcd92e59661a69196db630` / `b64781b6ee07b4057719ec7c940ba6bfc0e461e4faeb614f2d2f57595726866d`。文件和渲染位于 `.artifacts/pdf-qa/pytest-nonxy-profile-matrix-near-coaxial-final-20261027/test_non_xy_sketch_dimensions_10`、`_23`。
- 该项只加测试 fixture，未改变生产代码、API/schema；`.local-data/` 未改、`git diff --check` 通过、无运行任务。P7.4 保持 `[ ]`。仍需构造真正有两个 STEP 面同时命中 radius/area/trim/bbox 容差的负例并确认来源索引回退；未运行完整 `test_step_import.py`、`make test`、`make build`，当前可用磁盘约234 MiB。


## 2026-10-27：P7.4 XZ/YZ 多 wire 圆柱 trim 歧义回退

- 扩展 `backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces`，新增 `multiwire_ambiguous_trim`。两个窄环形扇区 wire 的角度范围相同、半径分别为 `(1.0, 1.00003)` mm 和 `(1.000032, 1.000062)` mm，中间留 `0.000002 mm` 间隙；XZ/YZ API 构建并回读后得到有效 STEP 与预期的两个实体。测试断言4张弧侧圆柱面的半径跨度 `<1e-4 mm`、面积跨度 `<1e-4 mm²`、六个 AABB 坐标跨度各 `<1e-4 mm`、轴向平行误差 `<1e-7`，圆柱轴线径向间距 `<1e-4 mm`，形成同一输入边存在多个容差内候选面的真实歧义。
- cut 深度没有生成 STEP 投影，状态准确回退为“仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁”。XZ/YZ API→STEP→PDF 矩阵命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-matrix-ambiguous-trim-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **28 passed /1 Starlette-httpx warning /55.86s**；定向负例 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-ambiguous-cylinder-trim-proof-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k multiwire_ambiguous_trim` → **2 passed /26 deselected /1 warning /5.17s**。两个 PDF 第5页均经 `pdftotext` 复核且由 Poppler 115 dpi渲染目检，索引原因可见，无“已唯一映射”。PDF SHA-256：XZ `2102a41a13903afe50a756e75fa9556375c73fd0b43ea4d245063e060bdf81d4`；YZ `bac3c5b2ea77a88426367ca6d72376fb3db73ce8ba8ed51914ec87afa52f9e70`。文件在 `.artifacts/pdf-qa/pytest-nonxy-matrix-ambiguous-trim-final-20261027/test_non_xy_sketch_dimensions_11/xz-multiwire_ambiguous_trim-cut.pdf` 与 `.../test_non_xy_sketch_dimensions_25/yz-multiwire_ambiguous_trim-cut.pdf`。
- 本次仅补充真实几何负例和断言、接续/验证记录；未改生产逻辑、API 或 schema。`.local-data/` 未改，`git diff --check` 通过，无运行任务；当前可用磁盘约213 MiB。未运行完整 `test_step_import.py`、`make test`、`make build`。P7.4 仍 `[ ]`；下一步继续混合 line/arc/full-circle wire 的共享 trim 与共享 STEP 壁边界。


## 2026-10-27：P7.4 XZ/YZ 跨 wire 共圆柱面 trim 重叠回退

- `backend/tests/test_drawing.py::test_multiwire_circle_and_arc_shared_trim_stay_source_only` 构造两个闭合 wire：完整半径3 mm圆，以及半径5 mm外弧、半径3 mm内弧与两条径向直线组成的60°环形扇区；再以半径3.000001 mm运行同一容差场景。XZ/YZ solver 均返回2个闭合 wire，OCCT布尔结果导出/回读为有效单实体 STEP。STEP对共享圆柱支撑面保留整圆壁和局部弧壁两张同轴圆柱面，面积分别约 `36π mm²`、`2π*trim_radius mm²`，局部面包围盒落在整圆面范围内。修复前，两个平面都会把这些重叠面分别认领并错误生成切深投影。
- `backend/app/drawing.py::_sketch_multiwire_cut_faces` 现在跨 wire 对圆/弧按圆心与半径 `1e-4 mm` 容差及角度区间正重叠检查；整圆按完整 `2π` 区间参与判断，仅端点接触不构成重叠。命中时整个多 wire 切深只列来源索引，PDF没有“已唯一映射”。此规则覆盖 STEP 将重叠 trim 拆成多张面的情形，同时不拒绝同轴但角区间分离的已验收正例。
- 完整工程图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-multiwire-shared-trim-final-20261027 backend/tests/test_drawing.py` → **91 passed /1 Starlette-httpx warning /239.84s**。新用例与既有未 clean 分段面回退组合 → **4 passed /1 warning /5.47s**；半径容差参数化的新用例 → **4 passed /1 warning /4.97s**；非 XY 共轴分离弧正例 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-exact-coaxial-trim-regression-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k multiwire_coaxial_arc` → **2 passed /26 deselected /1 warning /5.29s**。
- 后续将该 fixture 扩展为起角30°和330°（第二组跨越 `0/2π` seam），并组合半径3 mm/3.000001 mm；定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-circle-arc-shared-trim-seam-final-20261027 backend/tests/test_drawing.py::test_multiwire_circle_and_arc_shared_trim_stay_source_only` → **8 passed /1 warning /7.52s**。此扩展在完整工程图模块91项之后完成，未重跑完整模块。
- XZ/YZ PDF 第5页 `pdftotext` 确认回退原因，并经 Poppler 115 dpi渲染目检。PDF/STEP SHA-256：XZ `aced8ac1d9f206ddac84c7297dbc96f50ad27a56df98cc3a2fe15d43f179fc88` / `ead58ea0f0cba414ad78c5494e11f94a46519fd2bff1772b3910a510caa06424`；YZ `81f8d18fee2be63d0e241b91292a834540719fae6c7e6b6ecb195e357d0ca1e1` / `ed4c09edf113374553d5dad1126f92e32043dd88487a7399eb0b3d22521492b0`。PDF、STEP和页面图位于 `.artifacts/pdf-qa/pytest-drawing-multiwire-shared-trim-final-20261027/test_multiwire_circle_and_arc_0` 与 `_1`。
- 随后尝试 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-multiwire-trim-guard-final-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k 'multiwire_coaxial_arc or multiwire_near_coaxial_arc or multiwire_ambiguous_trim'`，结果 **2 passed /4 failed /22 deselected /1 warning /6.21s**；4项均在 `TestClient` 启动期间 SQLite `recover_interrupted_analysis_runs` 报 `disk I/O error`，未到 mapping assertions。当前可用磁盘约121 MiB，完整 `test_step_import.py`、`make test`、`make build` 未运行；无运行任务，`.local-data/` 未改，`git diff --check` 通过。尝试清理本轮测试生成的 pytest 临时目录以释放空间时，执行审核拒绝了 `rm -rf`（提示该类删除命令不允许），未删任何文件。
- P7.4 保持 `[ ]`。下一步待可用空间恢复后重跑失败的非 XY API 矩阵；随后为端点相接的两个 D 轮廓增加 API/CAD 拒绝回归。探索性 solver/OCCT 探针显示它们被合成单个闭合 wire，直接拉伸 cutter 的体积约 `2.5e-14 mm³`、切后毛坯体积不变；尚未验证 API 是否拒绝请求及是否保持修订不变。之后继续其它共享 STEP 平面壁边界。


## 2026-10-27：P7.4 非 XY 近共面直壁与端点接触 wire 拒绝

- 在 `backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` 新增 `multiwire_near_planar_walls`：两条有效、互不重叠的矩形 wire，长2 mm、高 `5e-5 mm`、间隙 `2e-5 mm`；XZ/YZ 各经真实 API 构造并按局部 Z 轴旋转实例30°。STEP 回读实体有效且特征切削体积下降；同面积、平行法向的多个长侧壁在包围盒 `1e-4 mm` 匹配容差内，导致逐边目标不唯一，深度只留“仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁”。PDF 第5页的 XZ/YZ 索引经 `pdftotext` 和 Poppler 115 dpi目检。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-near-planar-wall-candidate-proof-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k multiwire_near_planar_walls` → **2 passed /28 deselected /1 Starlette-httpx warning /5.74s**。含该 fixture（但未含后续30°实例旋转）的完整非 XY矩阵 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-full-matrix-planar-wall-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` → **30 passed /1 warning /58.62s**。PDF SHA-256：XZ `b68b0a5d6f9a27b3fd9d4c893e21fb04982105d0ebb8bb5a381d87ba05d4fe3c`；YZ `1e8dc57ac0d88e1ea1ecbf0878cf51227ce7ad022b86c9fccf5befc2d35da12f`。文件与渲染图位于 `.artifacts/pdf-qa/pytest-nonxy-near-planar-wall-candidate-proof-20261027/test_non_xy_sketch_dimensions_0` 和 `_1`。
- 新增 `backend/tests/test_sketch_features.py::test_point_touching_d_profiles_reject_empty_cut_without_advancing_revision`：两个相邻 D 轮廓仅在端点相接，solver 把输入合成一个闭合 wire，真实拉伸 cutter 体积不超过 `1e-6 mm³`。API 拒绝切削并返回 `geometry_failure`；修订保持2，草图仍在，失败 feature 不存在，几何体积和修订2 STEP 字节完全不变。定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-point-touching-d-profile-rejection-20261027 backend/tests/test_sketch_features.py::test_point_touching_d_profiles_reject_empty_cut_without_advancing_revision` → **1 passed /1 warning /4.06s**。
- `test_sketch_features.py::test_multiwire_cut_rejects_non_xy_profiles` 与当前已支持的 XZ/YZ 多圆切削契约冲突，改为 `test_multiwire_cut_accepts_non_xy_profiles`，断言版本递增、真实 STEP 有效且体积下降；定向回归 **1 passed /1 warning /4.89s**。随后完整 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-sketch-features-nonxy-point-touch-final-20261027 backend/tests/test_sketch_features.py` → **16 passed /1 warning /61.05s**。
- `git diff --check` 通过，`.local-data/` 未改，无运行任务。`python3 -m pip cache purge` 清理404.1 MB可再生HTTP缓存后，API/SQLite测试恢复；当前可用磁盘约221 MiB。完整 `test_step_import.py`、`make test`、`make build` 未运行。P7.4 保持 `[ ]`；下一步覆盖 XZ/YZ multi-wire 的 solver entity-ID 直线长度/方向角与圆弧半径/扫角约束投影，再继续其它最终 STEP 共面合并与共享壁边界。


## 2026-10-27：P7.4 XZ/YZ 多 wire 方向角回退边界

- 扩展 `backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces` 的 `mixed_multiwire` API→CAD→STEP→PDF 场景，在 XZ/YZ 多 wire 三角形直边 `edge-0` 上增加方向角 `0°` 约束及 `±1°` 来源标注。两平面中 `cut.length` 与 solver entity-ID `length=2 mm` 仍分别唯一映射到同版 STEP；方向角状态为“仅参数索引：多边形方向线不能唯一匹配 solver 边和 STEP 侧壁”，PDF保留来源和明确回退原因。现有契约将 XZ/YZ 多 wire 的方向角列为未覆盖的非 XY 目标，因此本项锁定保守回退行为，不扩大映射支持范围。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-multiwire-orientation-index-fallback-20261027 backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_map_to_step_faces -k mixed_multiwire` → **2 passed /28 deselected /1 Starlette-httpx warning /6.98s**。新增断言所在 XZ/YZ 两项均走完整 API→真实 STEP→PDF 验收；此前加入圆弧半径/扫角与直线长度后的非 XY profile 矩阵 **30 passed**，当前仅重跑本变更影响的两项。
- XZ/YZ 两份7页PDF第7页经 `pdftotext` 核对并以 Poppler 115 dpi渲染目检，索引表列宽和多行回退原因均可读。PDF SHA-256：XZ `f54504f57f57550ab955b026378bc22f18d9f4c48c314808e0b33431c14bf025`，YZ `df49f9d8ae8d359e234a3051adf4f1b0c3c12491738cbb6ba785aaf5f9e2cc28`。PDF及页面图位于 `.artifacts/pdf-qa/pytest-nonxy-multiwire-orientation-index-fallback-20261027/test_non_xy_sketch_dimensions_0/`、`test_non_xy_sketch_dimensions_1/`。
- 本项只增加测试和记录，未改生产映射/API/schema；`.local-data/` 未改，`git diff --check` 通过，无运行任务。当前可用磁盘约181 MiB；完整 `test_step_import.py`、`make test`、`make build` 未运行。P7.4 保持 `[ ]`；下一步继续检查最终 STEP 共面合并和共享侧壁边界。


## 2026-10-27：P7.4 XZ/YZ 共用直壁的最终 STEP 回退

- 新增 `backend/tests/test_drawing.py::test_non_xy_profiles_sharing_a_step_line_wall_stay_source_only`，分别对 XZ/YZ 生成两个相邻的 `4 × 4 mm` 矩形 wire，以同一真实毛坯依次切削5 mm。solver 对每张草图各解析出一个闭合 wire；最终 OCCT 结果有效且仅一个实体，体积由8000降至7840 mm³；导出/回读 STEP 后，x=0（XZ）或 y=0（YZ）的两轮廓之间内部直壁不存在。
- 由于两个不同 sketch ID 的 profile 共用该 STEP 直壁，两个 `cut.length` 以及两侧共享边 `edge-1`/`edge-3` 的 solver `length=4 mm` 共4项全部回退来源索引；断言 PDF 索引明确写“不同草图引用同一 STEP 多边形切削侧壁/多边形侧壁”，没有“已唯一映射”。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-shared-planar-wall-final-step-20261027 backend/tests/test_drawing.py::test_non_xy_profiles_sharing_a_step_line_wall_stay_source_only` → **2 passed /1 Starlette-httpx warning /4.82s**。XZ/YZ 两份6页PDF第6页由 `pdftotext` 核对，并经 Poppler 115 dpi渲染目检；四项来源行、回退原因和表格列均可读。PDF/STEP SHA-256：XZ `b857443bacbd3f259a048496057559ffd5156c8b79e3f8f4b7ee9ac6093acc3d` / `f1ffe8ad1cbe61222636d1acc7012030757df57b7fea2601593389d33c9f43ff`；YZ `2e9013c83bdcd3977b3d88f52a6540c7909eba2594b64cc010c352c9b6a7b7cb` / `338c266b0f35a9aad80859a67cae3ad5a85eddec877ff57b120a96ca36203c8b`。文件和页面图分别位于 `.artifacts/pdf-qa/pytest-nonxy-shared-planar-wall-final-step-20261027/test_non_xy_profiles_sharing_a0/`、`test_non_xy_profiles_sharing_a1/`。
- 本项仅增加真实 CAD/STEP/PDF 回归和文档，没有生产代码/API/schema 改动；`.local-data/` 未改，`git diff --check` 通过，无运行任务；当前可用磁盘约177 MiB。完整 `test_drawing.py`、`test_step_import.py`、`make test` 和 `make build` 未运行；P7.4 保持 `[ ]`。下一步覆盖 XZ/YZ 共线边被 STEP 合并后的唯一/歧义边界。


## 2026-10-27：P7.4 XZ/YZ 多 wire 共线直壁合并

- 新增 `backend/tests/test_drawing.py::test_non_xy_multiwire_cut_and_entity_lengths_map_after_step_merges_collinear_edges`，使用两个不相交的矩形 wire：左 wire 4条直边，右 wire 的6 mm底边由两个3 mm实体组成。XZ/YZ solver 均报告2个闭合 wire；右 wire `clean()` 后从5条边合并为4条。两 cutter 对真实20 mm立方毛坯执行5 mm切削，结果有效、单实体，体积7520 mm³；STEP 回读后，右侧原分段底边对应一张面积30 mm²完整壁，两个面积15 mm²半壁不存在。
- `cut.length=5 mm` 能映射所有8张最终侧壁，左侧完整 `edge-0` 的 `length=6 mm` 也唯一映射；右侧原 `edge-4/edge-5` 各长3 mm，但 STEP 已合并成6 mm单壁，二者均仅列来源索引，并在 PDF 说明“多边形边长不能唯一映射到 STEP 直壁”。这验证 STEP 边合并不会让切深映射失败，也不会把一个合并壁误认作两个源实体尺寸。
- 定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-multiwire-collinear-wall-merge-final-20261027 backend/tests/test_drawing.py::test_non_xy_multiwire_cut_and_entity_lengths_map_after_step_merges_collinear_edges` → **2 passed /1 Starlette-httpx warning /7.92s**。XZ/YZ PDF 第7页经 `pdftotext -raw` 核对并由 Poppler 115 dpi渲染目检；索引原因和列宽清楚。PDF/STEP SHA-256：XZ `df6b1e7df8d4d2ab44566fa2bde811cc0979b83f3adce4d465051d40570ddf30` / `a58d02af4d6d4016d63f1b6fdfeaa6dd414bc4ca640ea425dbe782f3586454b8`；YZ `51aa0ad3eb203ba26c485788666afcd359e5d942f8a16fbc6bccb975ce031193` / `99b76c777d61c33f7b12dcfb8530a718752fa16b3f07f1763aad8b1ec49eb234`。文件和页面图位于 `.artifacts/pdf-qa/pytest-nonxy-multiwire-collinear-wall-merge-final-20261027/test_non_xy_multiwire_cut_and_0/`、`test_non_xy_multiwire_cut_and_1/`。
- 本项只增加真实 solver/CAD/STEP/PDF 回归和记录，没有生产代码/API/schema 改动；`.local-data/` 未改。完整 `test_drawing.py`、`test_step_import.py`、`make test`、`make build` 未运行；P7.4 保持 `[ ]`。下一步继续检验其它最终 STEP 侧壁合并、共享边界与尺寸索引回退。


## 2026-10-27：QA 产物清理与接续状态

- 按用户要求清理可重建的旧测试产物：从 `.artifacts/pdf-qa/` 删除修改日期早于2026-10-27的315个目录和189个散落文件；保留10月27日所有 QA 目录/文件、源代码、验证日志与 `.local-data/`。另清除840个 Python `__pycache__`、`.pytest_cache`、`frontend/node_modules/.vite` 和 `frontend/dist`。这些文件均可由测试/构建重建；旧验证记录与 SHA-256 未删，但其中早期 QA 产物路径现已不可用。
- 清理前 `df -h .` 可用约5.1 GiB；旧 QA 目录 `du` 合计约12.05 GiB，清理后 `df -h .` 可用17 GiB。后续完整工程图测试重新生成了当日 QA 输出。
- 按用户要求启动 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-after-nonxy-wall-cleanup-20261027 backend/tests/test_drawing.py`，并在其明确要求停止后发送中断。pytest 当时报 **99 passed /1 Starlette-httpx warning /262.85s 后 KeyboardInterrupt**；这不是完整模块通过，下一会话需重跑整模块。进程已退出；无其它运行测试。
- 停止时状态：完整测试进程已退出；随后再次清除该测试生成的 `.pytest_cache` 与215个 `__pycache__`。`git diff --check` 通过，`.local-data/` 未改，当前可用磁盘17 GiB；无运行中的 pytest/make 任务。P7.4 保持 `[ ]`；下一会话首项为重新运行完整 `test_drawing.py`，再继续剩余 STEP/PDF 边界验收。


## 2026-10-27：P7.4 同版分析选择、三视图比例与阶段验收

- 原接续点要求先重跑被中断的完整工程图模块。命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-resume-complete-20261027 backend/tests/test_drawing.py` → **101 passed /1 Starlette-httpx warning /259.78s**，已完成上轮中断的整模块验收。
- 独立来源/完整性/GD&T聚合命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-contract-resume-20261027 backend/tests/test_drawing_integrity.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_gdt.py` → **10 passed /1 warning /56.92s**。此结果在随后分析选择生产修复前，不能代替修复后的验证。
- 发现 `drawing.py::_same_version_analysis` 先取最近20条记录再筛选：20条较新失败/取消和一条较新 stale completed，可遮掉仍有效的同版完成结果。修复前定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-analysis-recent-limit-red-20261027 backend/tests/test_drawing_integrity.py::test_pdf_keeps_latest_same_revision_analysis_beyond_recent_failed_runs` → **2 failed /1 warning /8.98s**（dynamics/static均返回None），复现缺陷。
- 生产修复只涉及 `Store.get_latest_completed_analysis_run` 与现有 `_same_version_analysis`：SQL按project_id/design_version/analysis_type/completed/stale=0过滤，再按created_at降序取1条，复用已有类型校验详情读取；列表API仍为最近20项。没有数据库结构、API参数、前端schema或几何映射变化。
- 新回归使用隔离真实 Store/API/CAD/STEP/PDF，分析摘要为明确标注的合成数据，验证选择与PDF，不作为求解器精度证据。两类型均核对最新有效结果、超过20条失败/取消、stale结果、项目/修订/类型隔离、缺项、历史v2字节保持；更新同版v3有效摘要会改变PDF内容SHA，旧批准不复用，旧内容SHA批准返回409 drawing_changed。
- 修复后完整integrity命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-analysis-selection-green-20261027 backend/tests/test_drawing_integrity.py` → **6 passed /1 warning /28.50s**。批准扩展的首轮测试业务断言已通过，但最后错误体断言写成error而实际为detail，造成2 failed /16.68s；修正测试后，根任务再次运行 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-analysis-selection-final-20261027 backend/tests/test_drawing_integrity.py` → **6 passed /1 warning /32.90s**。
- 聚合 `make test > .artifacts/test-suite-drawing-analysis-20261027.log 2>&1` 返回0：后端 **403 passed /1 warning /638.82s**，求解器基线 **18 tests OK /0.034s**，前端 **142 passed /5 files /442ms**。涵盖完整工程图、STEP导入、草图特征及其他后端模块。`make build` 返回0：TypeScript/Vite通过，**1.71s**，JS 1,012.33 kB /gzip271.22 kB，保留既有>500 kB chunk提醒。
- 聚合测试之后补上封面比例和项目隔离证据：`test_pdf_cover_view_scales_match_the_printed_step_dimensions` 从真实20×12×8 mm毛坯STEP导出PDF，读取保存前最终三视图实际纸面毫米数，逐视图校核横/纵尺寸与标签比例（rel_tol=1e-5，容纳6位有效数字比例字符串舍入）；同时核对三视图名、六项模型尺寸标签。最终命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-analysis-cover-scale-final-20261027 backend/tests/test_drawing_integrity.py` → **7 passed /1 warning /31.54s**。该次新增一个测试，生产源码未再改；未宣称重跑了完整404项make test。
- 最新QA目录 `.artifacts/pdf-qa/pytest-drawing-analysis-cover-scale-final-20261027/`：毛坯封面（第1页）、更新动力摘要封面（第1页）、静力摘要对应批准页（第5页）由Poppler 115 dpi渲染目检，三视图比例、摘要、列宽、内容/STEP SHA及页码可读；测试还用pdftotext检查v2结果12.345、stale结果98.765不出现，以及v3结果23.456。
- 最新PDF SHA-256：`test_pdf_cover_view_scales_mat0/stock-cover-scale.pdf` **ff100f4e322edbe081c6d8bfa57df650600f140fd9d3c8a7fb17a13e2f99ca6a**（127,942字节）；`test_pdf_keeps_latest_same_rev0/dynamics-v3-new-analysis.pdf` **c807339d5d16afebdce4dfbd8f8def7178e77882921d6725d562336552fda488**（138,658字节）；`test_pdf_keeps_latest_same_rev1/static-v3-approved.pdf` **2ab07a4598d8840fa99b408727a17f75dca1b2549a2580a0cd4fd1c0cfa1a57e**（150,698字节）。同目录PNG为渲染证据。
- P7.4按当前已确认契约的14组显式条件验收并勾选；`docs/drawing-acceptance.md`集中保存矩阵和收尾前原条目，历史验证与早期接续记录仍保留。未支持曲线/姿态尺寸保留来源索引，GD&T来源不自动核验或几何验算，批准为账户设计评审记录；这些明确限制仍保留，未标为工业制造放行。更新README、架构、契约和计划顶部接续点。
- 测试脚本隔离默认项目库，实际 `.local-data/`未执行写入或迁移。只读核对 `.local-data/agent-config.json`不存在，仍为本地解析默认值；P3.4需管理员配置真实模型服务，仍保留环境阻塞。当前无运行测试/构建/Web/模型任务，`git diff --check`通过，约16 GiB可用空间。
- 下一条直接动作：P7.5当前格式JSON安全导入，复用Project严格验证、版本保障、真实CAD重建及BOM；拒绝凭据/任意服务器文件路径，导入创建新项目，不覆盖现有项目库。P7.6与P8尚未验收，完整产品目标保持进行中。

## 2026-10-27：P7.5 当前 JSON 导入与同版 BOM

- 新增当前格式文档 `{schema_version: "1.0", project, step_files}`。JSON 项目快照排除服务端几何/检查/审计历史；STEP 原始字节以 Base64 内嵌，按 `import_id` 配对并校验大小与 SHA-256。单文档限 150 MiB，STEP 来源沿用每文件 50 MiB、项目合计 100 MiB 限制。
- 受保护 `POST /api/v1/projects/imports/json` 只接受严格当前 Project；拒绝未知字段、凭据字段、路径式文件名、缺失/重复/多余来源、非法 Base64、大小/SHA 不符和不支持的 schema。来源文件只写入随机临时目录，CAD 重建成功且定义/实例与来源一致后，才由 Store 原子保存为调用者 owner 的新项目 v1。历史 STEP `source_version` 重置到新修订1；提交记录绑定原文档 SHA。CAD/验证/保存失败会清理产物，不创建半成品、不修改源项目。
- `backend/tests/test_project_document.py` 使用真实 CadQuery/OCP 构造和读回 STEP，覆盖历史与当前参数化修订、MM/INCH 多层 STEP 装配、跨独立 Store 导入、局部位姿、重复实例、关节/基准、材料工艺快照、采购件与同版 BOM。核对实体数、实体有效性、体积/包围盒、来源字节/SHA、所有权、同版 JSON/CSV BOM 数量/质量/成本完整度，以及坏文件、CAD 失败和 Store 保存失败不落库。
- 首轮完整模块暴露两个类别篡改缺陷：生成的 component 可在 JSON 改为 manufactured，生成的 manufactured part 可改为 reference，造成 BOM 语义偏差。修正在公共 `Project.graph` 校验按根特征强制类别：`component → reference`，其他生成实体根（shell/lid/stock/base sheet blank）→ `manufactured`。两条定向回归 **2 passed /1 warning /4.86s**；最终模块命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pytest-p75-resume-final-20261027 backend/tests/test_project_document.py` → **43 passed /1 Starlette-httpx warning /16.89s**。
- 聚合 `make test` 返回0：后端 **447 passed /1 warning /646.50s**，solver 基线 **18 tests OK /0.034s**，前端 **149 passed /5 files /474ms**。`make build` 返回0，TypeScript/Vite通过，**1.34s**；JS 1,014.41 kB /gzip271.59 kB，保留既有 >500 kB chunk 提醒。最初一次 pytest 命令因 basetemp 的父目录不存在而在收集前失败；使用 `.artifacts` 下现存目录重跑后所有用例通过。
- 测试使用 `scripts/test-backend.sh` 隔离默认项目库；本轮未改真实 `.local-data/`。本轮没有重新生成/渲染工程图 PDF；其最新目检和契约证据仍以 P7.4 条目为准。`git diff --check`通过。
- P7.5 已验收并勾选。P7.6 现状核对：设计公差/尺寸来源标注（P7.4）、实例数值及视口定位、版本比较控件、显式版本参数导出路由已存在；README 明确标出剖切不生成封口，`compareProjects` 目前只比对需求和特征，尚未覆盖草图/零件定义/实例/关节/来源/标注等设计输入。下一步是补齐截面封口、历史差异范围与跨格式版本绑定证据。P3.4 仍需管理员配置真实模型端点，当前阻塞不影响 P7.6。

## 2026-10-27：P7.6 编辑与交付收尾（进行中）

- Three.js 视口剖切现在从 CAD 显示网格与当前平面求交；闭合轮廓用 ShapeUtils 三角化成中性色预览封口，并识别内孔。非流形/开放交线保守不封口。封口只存在于显示场景，不参加选择/拖动，不写入 Project、精确 B-rep、分析输入或 STEP/STL/DXF/PDF/BOM。UI 提示已说明封口来自显示网格、仅辅助查看。
- `frontend/src/section-cap.test.ts` 用真实 Three.js 几何断言：4×4×4 立方体截面面积16、带贯穿孔的环形实体截面面积84、开放平面不生成假封口。剖切开关在隔离本地项目中目检；临时数据目录 `/tmp/structure-design-p76-qa-20261027` 已清理，8000/5173端口已确认关闭，`.local-data/`未访问。
- `compareProjects` 按稳定 ID 比较需求说明/规格/规则、特征、草图、零件定义与基准、实例位姿、关节、STEP来源、图纸标注和参数锁；忽略修订号、CAD/检查/审计结果、特征/草图重算时间。新增 Project `rule_set` Zod 校验，避免当前 API 已返回的制造规则在前端解析时丢失。`schema.test.ts` 增加全字段差异及派生元数据排除回归。
- 精细实例定位保留当前数值输入（毫米输入允许小数）和视口拖动预览；`test_instances_use_local_pose_and_rebuild_versioned_assembly` 将旋转副本平移设为160.125 mm，并核对 STEP 回读前的包围盒为 `[128.125,18,7]` 至 `[178.125,100,17]`。
- 同版导出证据组合覆盖所有格式：`test_four_manufacturing_processes_share_one_step_assembly_and_revision` 同修订验证总装 STEP、单件 CNC STEP、FDM STL、钣金 DXF 与 BOM；P7.5 参数化历史 JSON/BOM 回归覆盖所选历史修订；P7.4 PDF 回归覆盖明确修订、同版 STEP SHA 和历史 PDF。当前导出路径均要求 `version`，各结果来自所选版本快照。
- 验证：`cd frontend && npm test` → **153 passed /6 files /571ms**；`make build` → TypeScript/Vite通过，**1.42s**，JS 1,025.79 kB /gzip276.45 kB，保留既有 >500 kB chunk 提醒；定向后端 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pytest-p76-integration-20261027 backend/tests/test_assembly.py::test_instances_use_local_pose_and_rebuild_versioned_assembly backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **2 passed /1 warning /100.70s**。`git diff --check`通过。P7.5 后最近完整 `make test` 为447后端/18 solver/149前端通过；本次未在前端改动后重新跑整套 `make test`。
- P7.6 仍为 `[ ]`：`docs/drawing-acceptance.md` 将通用 B-rep 面/边定位列为下一阶段。本轮未把显示网格三角索引伪装成稳定拓扑目标。下一步先定义可跨重建拒绝陈旧引用的面/边身份与回退契约，再实现一般位置标注并用真实 CAD/历史版本回归验收；P3.4真实模型端点仍待管理员配置，不阻塞该项。

## 2026-10-27：ARM64 loopback 部署冒烟

- 远端 `ubuntu@arm.grandy.fun` 为 Ubuntu 24.04/aarch64。在 `/home/ubuntu/structure-design` 克隆 `origin/main` 的 `701c6605eebe1e7e020a61e4a7e1b0f4bdaaa496`；`make setup` 成功，CadQuery/OCP 可导入。远端 `make build` 成功：TypeScript/Vite 4.34s，JS 1,025.79 kB / gzip 278.45 kB，保留 >500 kB 提示。
- 用 `/home/ubuntu/structure-design-deploy/deploy_app.py` 将已构建的 `frontend/dist` 挂到现有 FastAPI app；启用 systemd `structure-design.service`，绑定 `127.0.0.1:3017`。`/home/ubuntu/structure-design-data` 为独立新目录，权限 0700；没有接触其它项目库或现有 OpenResty 配置。
- 远端冒烟：`curl http://127.0.0.1:3017/` 返回 SPA HTML；`curl http://127.0.0.1:3017/api/v1/health` 返回 `status=ok`；设置外部 Host 或 Origin 时均返回 403；`ss` 确认端口只监听 `127.0.0.1`。未运行完整测试套件或模型求解，health 仍报告 `production_validated=false`。
- 安装输出报告前端依赖共 4 项公告（1 moderate、1 high、2 critical）；`npm audit --omit=dev` 确认生产依赖 Zod 存在 1 项 high（`zod <4.6.6`，升级修复需进入 Zod 4 主版本）。此次未改依赖。P8.1 仍 `[ ]`：无 TLS/公网入口、备份恢复和目标 Linux 求解器验收；此部署仅用于 SSH 隧道或服务器本机访问。

## 2026-10-27：Zod 4 与可信 HTTPS 反向代理

- 升级 `frontend/package.json`/lock 到 `zod@4.6.7`；按 Zod 4 的 key/value API 将 `schema.ts` 中单参数 `z.record(value)` 改为 `z.record(z.string(), value)`。`npm test` → **153 passed /6 files**；`npm run build` → TypeScript/Vite通过，**1.54s**，JS 1,069.26 kB / gzip 292.22 kB，保留 >500 kB 提示。`npm audit --omit=dev` → **0 vulnerabilities**；`npm ci` 摘要仍报告 1 moderate、2 critical 的非生产依赖公告。
- `backend/app/main.py` 增加 `STRUCTURE_ALLOWED_ORIGINS`：仅接受 HTTPS Origin 配置，Host 必须匹配配置的 authority/hostname，Origin 必须精确匹配，跨站 Fetch Metadata 仍拒绝。定向回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py::test_local_session_rejects_foreign_origins_and_unauthorized_mutation backend/tests/test_api.py::test_configured_https_reverse_proxy_origin_is_exact backend/tests/test_api.py::test_remote_origin_configuration_requires_https_origin` → **3 passed /1 Starlette-httpx warning /3.67s**。
- 远端已 fast-forward 到 `a590ceb6c439ea75537b33fc4a0a5f6f84670c84`，执行 `npm ci` 与 `make build` 成功；systemd drop-in 配置 `STRUCTURE_ALLOWED_ORIGINS=https://arm.grandy.fun:8096` 并重启服务。`https://arm.grandy.fun:8096/` 与 `/api/v1/health` 从公网返回200；同源 Origin 请求返回200，`https://attacker.example` Origin 返回403。后端端口仍只绑定 `127.0.0.1:3017`，数据仍留在 0700 私有目录。
- 开放时 `/api/v1/auth/status` 为 `setup_required=true`；最后复查已变为 `false`，首次管理员初始化现已完成。health 的 `production_validated` 仍为 false，未运行完整后端/求解器套件，也未完成 P8.1 的备份恢复、登录限速和目标 Linux 求解器验收；本次公网可达仅表示用户管理的 TLS 反代和来源白名单通过冒烟。

## 2026-10-27：P3.4 真实模型端点验收

- 使用管理员登录远端 `/api/v1/auth/login`，再读取受保护的 `/api/v1/agent/config`；确认 `mode=openai_compatible`、模型 `gpt-6-luna`、`api_key_configured=true`，响应不包含 `api_key`。配置仍保存在服务器权限为 0600 的文件中。
- 从服务端读取同一 `AgentConfig`，复制到 `/home/ubuntu/structure-design-data` 下权限受限的一次性临时目录，使用真实 `DesignService`/CAD worker 和实际外部模型执行 `run_agent`。项目包含明确的控制器壳体需求；连续请求将壁厚从2.0 mm调到2.7 mm，再调到2.9 mm。真实几何/检查随同版修订提交，版本 v1→v2→v3；每轮均为25项 pass、8项 not_checked。第二轮模型首次返回一次 `invalid_tool_arguments`，后续调用修正并成功提交；首轮六个必需读取工具均成功。
- 测试项目和 API key 配置副本位于隔离的临时目录，执行结束自动删除；远端复查没有残留 `.p34*` 临时目录，正式项目库没有写入，systemd 服务仍 active。API key 未输出到命令结果或验证记录。
- P3.4 已按真实端点工具调用、真实 CAD 重建、同版制造检查和二次修改验收并勾选。检查中的 `not_checked` 仍按契约显示，不能解释为专业制造验证通过。本次未运行完整 `make test`/求解器套件，也未执行更复杂的空白项目从零建模流程。

## 2026-10-27：真实外壳项目创建

- 经管理员 API 在远端私有项目库创建独立项目，使用应用内置的参数化外壳模板；创建过程由生产 `DesignService`/CAD worker 完成，没有调用假几何 fixture，也未覆盖已有项目。项目身份和详细几何不写入仓库。
- 通过项目读取接口确认 v1 几何状态为 `success`、精确 B-rep `valid=true`、包含2个实体；按 `version=1` 下载 STEP，文件头为 `ISO-10303-21;`，大小167,856字节。服务器 systemd 服务保持 active。
- 本轮无源代码修改；未运行完整测试套件。STEP 校验只证明实体可导出，不代表材料、防护等级、接口、密封或实物制造条件已确认。

## 2026-10-27：显式组件移除与侧壁开口重叠检查

- 测试对话审查发现：Agent schema 永久隐藏 `delete_feature`，服务层也一律拒绝 AI 删除；用户明确表示“不需要电池”后，模型仍无法移除旧组件。现在 Agent 只扫描服务端持久化的 user-role 对话，对按组件 ID/名称明确排除的 `component` 暴露受限删除 schema；服务端在直接工具和 `apply_design_changes` 两条路径再次校验授权 ID 与组件类型。有依赖仍拒绝，模型消息不能自授权限，普通用户删除仍需 `confirm: true`。意图匹配只识别显式词句和当前名称/ID，不猜未声明的同义词。
- 原测试几何的 I/O 与 PCIe 矩形落在同一侧壁且投影重叠；此前规则只分别检查开口是否位于壁段范围内。新增 `opening.overlap`，仅报告同一侧矩形区域的正面积重叠；边界相接与相对侧开口不判重叠。现有 OCCT 干涉检查和侧抽/直抽诊断维持原义。
- 定向回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pytest-agent-deletion-overlap-final-real-cad-20261027 backend/tests/test_domain_service.py::test_ai_component_deletion_requires_explicit_current_user_intent backend/tests/test_domain_service.py::test_opening_overlap_rule_checks_same_side_positive_area_only backend/tests/test_domain_service.py::test_delete_requires_confirmation_and_ai_cannot_supply_it backend/tests/test_api.py::test_provider_can_remove_only_component_explicitly_excluded_in_chat backend/tests/test_requirements.py::test_capability_read_lists_only_current_tools_and_features backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service backend/tests/test_requirements.py::test_explicit_ai_component_removal_rebuilds_valid_step` → **7 passed /1 Starlette-httpx 弃用提醒**；最后一项通过 `apply_design_changes` 做 CadQuery/OCP 重算并读回 STEP，确认实体有效且已移除电池包络。
- 未运行完整 `make test`、真实模型端点或部署。没有改动测试对话相关的远端项目和项目数据，`.local-data/` 未访问；没有运行中任务。`git diff --check`通过。

## 2026-10-27：聊天区高度拖动

- `frontend/src/App.tsx` 为底部聊天/日志 dock 加入水平分隔条：鼠标和触控拖动改变 dock 高度；键盘聚焦后可用上下方向键按 16 px 微调，Home/End 跳到边界。滚动/拖动不影响 CAD 状态。
- `frontend/src/styles.css` 将桌面和窄屏的固定 dock 行高改为 CSS 变量。桌面拖动至少为视口保留 250 px（宽屏 300 px）；窄屏 dock 高度限制在视口高度的 65% 以内。窗口缩放后重新夹定；高度只在当前页面保持，刷新恢复响应式默认值。
- 验证：`cd frontend && npm test -- --run` → **153 passed /6 files**；`cd frontend && npm run build` → TypeScript/Vite成功（1.48s，JS 1,071.42 kB /gzip293.15 kB）；`git diff --check`通过。构建报告依赖包注释提示和既有 >500 kB chunk 提醒；未做浏览器手动拖动验收。
- 初次本地验证后尚未部署；随后服务器更新见下一节。无运行中任务。

## 2026-10-27：Ubuntu 服务更新至聊天区拖动版本

- 远端 `/home/ubuntu/structure-design` 起始于 `0b9d64e`，工作树干净；快进到 `212e859`，未运行 `npm ci`（依赖锁无变化），远端 `make build` 成功（4.72s，JS 1,071.42 kB / gzip 294.79 kB）。保留 Zod Rollup 注释提示和 >500 kB chunk 提醒。
- 重启 `structure-design.service` 后状态为 active；`http://127.0.0.1:3017/api/v1/health` 与 `https://arm.grandy.fun:8096/api/v1/health` 均返回 200。公网首页引用 `index-CSPeDPxt.js`，下载该资源并确认包含“调整聊天区高度”控件文本；远端 Git 工作树仍干净。
- 未迁移或写入项目数据库，`DESIGN_DATA_DIR=/home/ubuntu/structure-design-data` 未修改。没有手动在浏览器拖动验收；health 仍报告 `production_validated=false`，本次不改变 P8.1 状态。

## 2026-10-27：检查报告状态筛选

- 检查面板的通过、需修改、未验证三个计数可筛选列表；再次点击当前状态或点“显示全部”可还原。计数始终展示当前版本的全部检查，项目切换时重置筛选。没有更改后端检查逻辑或数据。
- 本地验证：`cd frontend && npm test -- --run` → **153 passed /6 files**；`cd frontend && npm run build` → TypeScript/Vite成功（1.50s，JS 1,072.42 kB / gzip 293.38 kB）；`git diff --check`通过。构建保留既有依赖注释和 >500 kB chunk 提醒；未运行完整 `make test` 或手动浏览器交互。

## 2026-10-27：一键让 AI 修复失败检查

- 检查报告新增“AI 修复需修改项”，点击后通过现有 Agent 持久任务提交当前设计版本和失败项总数；复用写权限、人工暂停恢复、必需读取、工具校验、版本 CAS 与检查失败自动重试，不增加修改接口。
- 提示要求只处理与当前失败直接相关的设计，保留已确认需求和锁定参数；每次提交按同版规则重检，最多修复3次，缺尺寸/来源/约束时停止并询问；UI 对只读成员、忙碌状态和在途任务禁用。
- 本地验证：`cd frontend && npm test -- --run` → **153 passed /6 files**；`cd frontend && npm run build` → TypeScript/Vite成功（1.48s，JS 1,073.40 kB / gzip 293.81 kB）；`git diff --check`通过。保留 Zod Rollup 注释和 >500 kB chunk 提醒。
- 尚未在真实在线模型上对带失败项的项目执行端到端修复；本地项目库与线上项目数据未改。
- 随后部署到 Ubuntu：远端从 `bf79b7e` 快进至 `0da2f86`，`make build` 成功（4.86s），重启后服务 active。3017 与公网 HTTPS health 均为200；公网首页加载 `index-BJQHLUzv.js`，该 bundle 确认包含按钮文本。远端 Git 工作树干净，项目数据库未写入；未触发真实 AI 修复任务，health 的 `production_validated=false` 保持。

## 2026-10-27：通用产品设计指导与远端结构复核

- 根据通用机械产品设计需求，将 GitHub 上 AgentCAD 的 enclosure / snap-fit Skill 作为研究参考，按本项目的工具、schema 和 OCCT 检查重新编写为 `skills/mechanical-product-design/SKILL.md`。上游 build123d 代码和数值表未移植；来源及 Apache-2.0 许可记录在 `skills/mechanical-product-design/SOURCES.md`。
- Agent 指引覆盖产品用途与装配优先、模板不代表需求、按功能选择连接结构、遵守特征删除授权，以及按实际检查区分几何通过与保持力/材料/制造验证。远端测试设计移除电子设备模板中不适用的螺柱/定位销并采用卡扣；当前精确 B-rep 有效，同版检查为 **9 通过、2 需修改、6 未验证**，四项卡扣几何检查通过。两项注塑脱模检查因横向倒扣需侧向机构而失败；卡扣保持力、挠度、装配力和循环寿命未验证。检查结果绑定当前模型修订。
- 本地 API 与界面新建项目默认改为空白通用结构，电子设备外壳保留为显式可选模板。API 省略 `template_id` 的回归验证已加入 `test_api.py`。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py::test_new_projects_default_to_blank backend/tests/test_api.py::test_local_session_rejects_foreign_origins_and_unauthorized_mutation backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service` → **3 passed /1 Starlette-httpx 弃用提醒**；`cd frontend && npm test -- --run` → **153 passed /6 files**；`cd frontend && npm run build` → TypeScript/Vite 生产构建成功（保留现有 chunk 体积提醒）；`git diff --check` 通过。未运行完整 `make test`。
- 未导出远端 STEP；未做实体注塑、强度、密封或专业模具验证。本轮未部署本地代码，远端 Agent 尚未加载新 Skill；`production_validated=false` 不变。远端项目专有参数和凭据不进入仓库。

## 2026-10-27：设计助手常见文件附件解析

- `/api/v1/projects/{id}/agent` 保留原 JSON 请求，并支持 multipart 文件上传。服务端解析 PDF、DOCX、PPTX、XLSX、CSV、JSON、XML、YAML、TXT、Markdown 和 HTML；PDF 页码、Excel 工作表/单元格及 CSV 行号作为来源随文本进入模型上下文。PNG/JPEG/WebP 和静态 GIF 以视觉输入发送至已配置的 OpenAI-compatible 模型。文件内容以不可信参考资料传递，不执行附件内代码；依赖按格式选用专用解析器，没有引入 MarkItDown 的 ONNX Runtime 栈。
- 每次最多5个文件、单个10 MiB、合计20 MiB；multipart 实际请求流即使缺少 `Content-Length` 也会限长。文本、PDF 页数、工作簿范围、Office ZIP 解压规模及图片像素有限额。仅远程模型模式接受附件；扫描版 PDF 无文本时返回 OCR 提示，动画 GIF、旧版 `.doc/.xls/.ppt` 和 STEP 普通附件会被拒绝。附件包在私有数据目录中供持久任务暂停/重启使用，完成/失败/取消后清理。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py backend/tests/test_attachments.py backend/tests/test_tasks.py` → **30 passed /1 Starlette-httpx 弃用提醒 /9.97s**，包含 multipart 授权/排队、无 `Content-Length` 限流、解析来源、图片视觉 payload、无远程模型拒绝、附件暂停/恢复/终态清理及持久任务回归；`cd frontend && npm test -- --run` → **154 passed /6 files /0.93s**；`cd frontend && npm run build` → 成功（1.58s，既有 Zod 注释和 >500 kB chunk 提醒）；`git diff --check` 通过。
- 此记录是部署前的本地验证；后续服务器部署结果见下一节。未运行全量 `make test`，未对公网端点发送真实附件。扫描图纸 OCR 和旧版 Office 文件仍需另行评估解析器与依赖。

## 2026-10-27：文件附件功能部署到 Ubuntu

- 提交 `3d98f67` 已推送到 `origin/main`。Ubuntu `/home/ubuntu/structure-design` 从 `2894ebc` 快进到 `3d98f67`；使用现有 `.venv` 安装锁定依赖，新增的 `et-xmlfile`、`lxml`、`openpyxl`、`pypdf`、`python-docx`、`python-multipart`、`python-pptx`、`xlsxwriter` 安装成功。
- 远端 `make build` 成功（4.86s；保留既有 Zod Rollup 注释和 >500 kB chunk 提醒），重启 `structure-design.service` 后为 active。`http://127.0.0.1:3017/api/v1/health` 与 `https://arm.grandy.fun:8096/api/v1/health` 都返回200、`status=ok`；公网主页加载 `assets/index-DW74h2o3.js`，bundle 中附件入口和上传说明存在。远端隔离临时目录的 CSV 解析冒烟通过；部署后 Git 工作树干净。
- 项目库和模型配置目录未迁移或改写；未对真实在线模型发送附件。`production_validated=false` 保持，P8.1 仍需独立验收。

## 2026-10-28：P7.6 首个 B-rep 面/边引用与视口选取切片

- CAD worker 对每个零件的精确 B-rep 面/边生成几何指纹引用，引用 ID 同时绑定 `design_version`、`part_id`、子形状类型和指纹。面三角与边预览线段分别携带当前 GeometryPart 内的临时索引映射；这些 mesh 序号不作为拓扑身份或跨修订引用。六位小数几何描述发生重复时该引用标为 `selectable=false`，视口会说明无法安全唯一定位。
- 显式“面/边定位”模式通过三维射线命中临时映射，显示当前修订、零件、B-rep 子形状类型、精确 CAD 参考点、面面积/边长度和引用 ID。CAD 不重算但保存了新设计修订时，服务用同一指纹重签 ID；Project/前端拒绝引用修订与几何不一致的快照。已有旧几何无引用目录时禁用选取，下一次真实 CAD 重建后提供目录，不自动改写历史数据。
- 真实 CadQuery 盒体回归验证 6 个面、12 条边，验证同修订重算的标识一致、修订变化时 ID 更新、面/边显示映射类型正确；包含两个重合盒体的歧义样例，所有重复拓扑签名均不可唯一选取。真实外壳 CAD/STEP 重建和图纸标注非重算提交回归覆盖 v1→v2→v3 引用重签及历史快照 ID 保持。
- 验证：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_cad.py::test_brep_references_bind_to_revision_and_ambiguous_faces_are_not_selectable backend/tests/test_cad.py::test_exact_step_roundtrip_and_real_preview backend/tests/test_drawing.py::test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf` → **3 passed /1 Starlette-httpx 弃用提醒 /22.48s**；`cd frontend && npm test -- --run` → **155 passed /6 files**；`cd frontend && npm run build` → TypeScript/Vite 成功（1.49s，JS 1,082.61 kB / gzip 296.95 kB，保留既有 Zod 注释和 >500 kB chunk 提醒）；`git diff --check` 通过。
- 当时尚未验收的范围：未手动在真实浏览器点击不同曲面/棱；指纹只用于当前设计修订选择，不用于跨修订自动重绑定；可保存的 B-rep 位置标注、PDF 引线/坐标及修改后失效回归在下一节完成，因此该首个子项记录结尾时 P7.6 仍为 `[ ]`。本次未运行完整 `make test`、未部署或启动常驻服务；`.local-data/` 未访问/修改，根目录 `.codegraph/` 仅查询未写入。

## 2026-10-28：编辑器改为手动保存设计版本

- 前端的参数/特征/草图/装配/工艺/基准与关节/图纸标注编辑先写入当前页面的待保存队列。顶部“保存版本”将整批提交给现有 `apply_design_changes`，一个版本 CAS 统一保存；批次内几何类修改至多触发一次 CAD 重建，元数据类修改复用同版实体。错误批次不改变已保存版本且保留草稿。
- 版本冲突会重新读取当前 Project 和版本列表，保留草稿并让界面识别基准版本已过期，避免继续以旧版本重复提交。待保存期间导出、分析、候选搜索和制造检查被拦截。加载/切换项目、导入、历史恢复和退出会提示放弃草稿；浏览器关闭/刷新也会警告。草稿只在页面内存中，浏览器崩溃仍可能丢失。
- AI 持久任务继续按每个通过验证的写入步骤建立版本，以保留暂停、崩溃恢复和幂等回执语义；STEP/JSON 导入、历史恢复和候选应用也仍为独立显式事务。没有改变数据库 schema、版本文件格式或 HTTP 路由。
- 后端真实 CAD/服务验证：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing_gdt.py::test_manual_save_batches_geometry_and_drawing_changes_into_one_revision backend/tests/test_domain_service.py::test_batch_design_changes_commit_once_and_idempotent_retry_does_not_recompute backend/tests/test_domain_service.py::test_failed_batch_preserves_version_and_artifacts` → **3 passed /1 Starlette-httpx 弃用提醒 /11.42s**。前端 `cd frontend && npm test -- --run` → **159 passed /6 files**。生产构建 `cd frontend && npm run build` 成功（1.50s，JS 1,089.34 kB / gzip 298.69 kB）；保留依赖注释和 >500 kB chunk 提醒。`git diff --check` 通过。
- 未手动完成浏览器点击验收：本地首次运行进入管理员初始化，需要人工设置账户凭据；未在自动化浏览器输入。启动期间使用隔离临时 `DESIGN_DATA_DIR`，随后关闭服务并删除临时目录；没有访问 `.local-data/`。未部署、未运行完整 `make test`，当前没有运行中的服务或任务。

## 2026-10-28：P7.6 B-rep 位置标注与 STEP 引线闭环

- 图纸位置标注新增三元目标 `brep_part_id / brep_reference_id / brep_design_version`，服务端只接受当前修订中唯一、可选且属于指定零件的 B-rep 面/边。视口选中面/边后可打开标注入口；标注先按手动保存规则暂存，点击“保存版本”时与其它草稿一起进入原子批次。有效几何公差若引用基准，还要属于该零件定义并处于有效状态。
- 元数据修订重签面/边 ID 时，关联的当前 B-rep 标注同步更新到新引用；几何重算不会猜测新拓扑身份，旧标注保留原设计修订和来源信息，并在 PDF 索引提示重新选择。历史快照及其 STEP 仍使用原引用。
- 工程图从指定修订的 STEP 按 B-rep 指纹查找目标。唯一匹配后为该面/边生成代表性参考点坐标和位置引线；匹配不到、签名重复或引用来自旧修订时，只列来源索引，不生成伪造引线。扫描子形状签名按引用类型批量计算并缓存，降低多条标注的重复匹配成本。
- 回归：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pytest-p76-brep-final-20261028 backend/tests/test_cad.py::test_brep_references_bind_to_revision_and_ambiguous_faces_are_not_selectable backend/tests/test_drawing_gdt.py::test_brep_position_annotation_projects_same_revision_and_goes_stale_after_recompute backend/tests/test_drawing_gdt.py::test_manual_save_batches_geometry_and_drawing_changes_into_one_revision backend/tests/test_drawing.py::test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf backend/tests/test_drawing.py::test_duplicate_step_solids_refuse_to_select_an_annotation_target` → **5 passed /1 Starlette-httpx 弃用提醒 /32.76s**；完整 GD&T/标注回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing_gdt.py backend/tests/test_drawing.py::test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf` → **7 passed /1 warning /54.01s**；PDF/历史专项 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pytest-brep-position-pdf-20261028 backend/tests/test_drawing_gdt.py::test_brep_position_annotation_projects_same_revision_and_goes_stale_after_recompute` → **1 passed /1 warning /11.44s**。专项真实 PDF 以 Poppler 提取目标坐标与重签后的引用 ID，并用 `pdftoppm` 100 dpi 渲染检查位置引线。`cd frontend && npm test -- --run` → **160 passed /6 files**；`cd frontend && npm run build` → 成功（1.71s，JS 1,092.59 kB / gzip 299.50 kB）；`git diff --check` 通过。
- 测试 PDF 临时存放于 `.artifacts/` 并在验证后清理；本节记录当时尚未部署、也未手动点选的状态。后续部署与临时隔离浏览器面/边验收见下节。

## 2026-10-28：部署 P7.6 并进行 P8 验证（部分）

- P7.6 提交 `d802ec2` 已推送并部署到 Ubuntu `/home/ubuntu/structure-design`。远端 `make build` 成功（4.91s）；重启后 `structure-design.service` 为 active。应用只监听 `127.0.0.1:3017`，TLS 证书验证通过；公网与本机 health 返回200，公网前端 bundle `assets/index-Dgrf8w3a.js` 包含 B-rep 选取、位置标注和手动保存入口。允许 Origin 返回200、外部 Origin 返回403、无会话的项目 API 返回401；远端 Git 工作树干净。
- P7.6 在服务器的无显示 Ubuntu 24.04 ARM64 环境执行真实 B-rep CAD 回归：`test_brep_references_bind_to_revision_and_ambiguous_faces_are_not_selectable` → **1 passed /2.26s**。另对同一小型外壳/拓扑样本做3次隔离运行，端到端 elapsed **3.22–3.32s**，子进程最大 RSS **492,844–492,888 KiB**；这是小样本测量，不代表五任务或全工艺性能。
- P7.6 浏览器交互在临时本机隔离 `DESIGN_DATA_DIR` 中手动通过：建立一次性管理员和空白项目、添加外壳、暂存后一次保存到 v2；在当前 v2 中分别选中唯一 B-rep 平面和边，新增面位置标注并保存到 v3，标注保留引用 ID/参考坐标，v3 工程图 PDF 导出请求返回200。临时账号、项目和数据库均已清理；测试未使用生产项目或模型密钥。
- P8.1 核验：Ubuntu 24.04.4 LTS/aarch64，4 vCPU、约24 GiB RAM；systemd 以 `ubuntu` 运行；应用 loopback 绑定、TLS、HTTPS Origin 白名单已核实。`DESIGN_DATA_DIR=/home/ubuntu/structure-design-data` 为0700，SQLite 与 agent-config 为0600；Python 3.12.3，锁定环境 `uv pip check` 确认72包兼容。数据库为 schema v5。上线前执行验证备份，备份清单 **56个文件**；恢复到全新目录后 SQLite integrity_check 通过，3个项目/38个版本全部可加载；恢复临时副本已清理，校验备份留在服务器私有备份目录。部署前后项目/版本计数不变，未迁移或重写生产项目。
- P8.2 局部核验：隔离 Store 冒烟可让5个不同项目同时处于持久排队状态，领取后为1个 running、4个 queued；完整后端回归包含暂停/恢复、lease/replay 幂等、模拟求解器超时和权限撤销检查。但真实的两槽并行、进程崩溃/强制超时和断网后求解恢复尚未验收。当前 Agent 工作循环为单 worker，CAD ProcessPool 为1；真实第二个 Chrono 槽不能在服务器验证。
- P8.3 局部核验：全量后端回归覆盖权限和旧 SQLite 迁移，CAD/STEP/PDF 读回测试通过；上面的隔离浏览器流程通过。但仓库没有 CI workflow，浏览器流程也尚未自动化，因此本项不勾选。
- P8.4 局部测量仅为上述默认外壳/拓扑样本。前端构建仍有 >500 kB 提醒，主 JS 为 **1,092.59 kB / gzip 299.50 kB**；未跑五任务负载、内存/排队曲线或四工艺+机构+静力综合交付样件。
- 全量修正后的 `make test` → **464 backend passed /1 Starlette-httpx 弃用提醒 /881.73s，18 solver baseline tests OK，160 frontend passed /6 files**。首次全量运行发现4个旧测试在默认模板改为空白后仍假定外壳；将这些测试改为明确选择 `template_id: "enclosure"` 后，4个定向用例通过并重跑全量通过。`cd frontend && npm run build` 在 P7.6 部署前通过（1.53s）；`git diff --check` 通过。
- P8.1–P8.4 均保持 `[ ]`，server health 继续 `production_validated=false`。关键阻塞：Ubuntu 目标为 ARM64，而当前锁定的 Chrono/Gmsh/CalculiX 包面向 Linux x86_64，服务器没有配置 `STRUCTURE_CHRONO_PYTHON`、Gmsh/CalculiX；因此 Linux 动力学/静力真实求解、两重计算槽和发布规模验证未完成。私有数据目录与代码同在根文件系统，未验证独立数据盘故障恢复。仓库缺 CI workflow；尚未验证真实 CAD worker 的强制超时杀进程。生产账号/项目库未用于浏览器验收，`production_validated=false` 不得手工改为 true。

## 2026-10-28：Debian x86_64 Chrono 运行与服务冒烟（部分）

- 在独立 Debian 12 x86_64 测试主机部署当前 `main` 提交 `f998c6b`；主机 glibc 2.36、Linux 6.1、20 CPU、约32 GiB RAM。应用源码位于 `/opt/structure-design-chrono-test/repo`，没有复制或迁移其他服务的数据。
- 使用 micromamba 2.9.0 Linux x86_64（安装包 SHA-256 `8761c382127e6363bd9e0a2451aa3ef90d071a79133f736e2f759a3bf13040dd`）按 `scripts/solvers/chrono-linux-64.lock` 离线安装133个锁定包；锁定 PyChrono 10.0.0 build `py312h98ab86c_0`、Python 3.12.15 从隔离前缀导入成功。应用依赖从 `backend/requirements.lock` 安装到单独 venv（71包）；systemd 通过 `LD_LIBRARY_PATH=<Chrono 前缀>/lib` 加载与该 Python 匹配的 Expat/运行库。
- 以低权限服务用户、移除 `DISPLAY`、禁用 CUDA、`OMP_NUM_THREADS=1` 运行真实求解：

  - `chrono_baseline.py` → **通过**。自由刚体恒力/恒力矩满足 F=ma、τ=Iα，粗细步长的最大相对变化为位置 `4.998e-4`，其他量低于 `1.3e-12`。
  - `chrono_mechanism_baseline.py` → **通过**。四连杆最大位置误差 `1.4814e-7 m`，曲柄滑块 `4.3595e-8 m`；步长减半变化分别 `1.2640e-5`、`4.9581e-6`；冲突约束与奇异 toggle 均按预期给出诊断并拒绝。
  - 两份 JSON 证据保存在 `/var/lib/structure-design-chrono-test/evidence/chrono-baseline.json` 和 `chrono-mechanism-baseline.json`。

- 应用层使用临时隔离数据库和 `TestClient(create_app(..., build=build_geometry))` 提交 enclosure 分析。为隔离 API/worker 链路，两个刚体固定、重力为零，运行 `duration=0.01s`、`dt=0.005s`；真实 `run_chrono` 子进程返回 PyChrono 结果，含2个刚体和3个采样点。分析版本匹配 v1、`input_sha256` 存在，轨迹为 `near` 且 coverage 完整，重读持久化结果与返回值一致。临时管理员凭据和项目数据库均已清理；API 冒烟使用 `httpx` TestClient，出现一条 Starlette 关于 `httpx2` 的弃用提醒。
- systemd 单元 `structure-design-chrono-test.service` 已启用且 active，服务用户无登录 shell，监听仅为 `127.0.0.1:3017`；重启后 health 与 auth/status 均返回200。项目数据目录 `/var/lib/structure-design-chrono-test`、`app`、`evidence`、`runtime` 权限均为0700；部署数据为空，`setup_required=true`。需要从外部访问时使用 SSH 本地端口转发；没有修改反代或防火墙。
- 这仅证明锁定 Chrono runtime、机构基线和一个隔离 API 子进程流程可在 Linux x86_64 工作。没有在 systemd 服务上创建持久账户/项目，没有部署前端，没有验证 Gmsh、CalculiX、独立数据盘备份恢复、两槽并行或真实进程故障注入；原 Ubuntu ARM64 部署也未改动。P8.1–P8.4 仍保持 `[ ]`，health 的 `production_validated=false` 保持不变。

## 2026-10-28：Chrono 测试服务部署前端并创建管理员

- 在远端 `/opt/structure-design-chrono-test/repo/frontend` 执行 `npm ci --no-audit --no-fund` → 114 packages；`npm run build` → 成功（1.91s），JS **1,092.59 kB / gzip 301.32 kB**、CSS 42.05 kB。保留现有 Zod Rollup 注释提示和 >500 kB chunk 提醒。
- 前端请求使用同源 `/api/v1`。在远端加入部署专用 `backend/deploy_app.py`，把 `frontend/dist` 挂载到现有 FastAPI app 根路径；API 路由保持在静态挂载之前。更新 `structure-design-chrono-test.service` 启动入口并重启，服务仍只监听 `127.0.0.1:3017`，未改 Nginx、反代或防火墙。
- HTTP 冒烟：`GET /`、生成的 JS/CSS、`/api/v1/health` 与 `/api/v1/auth/status` 均返回200；JS 1,092,593 bytes、CSS 42,050 bytes。首次管理员创建后 `setup_required=false`，管理员登录、`/auth/me` 管理员权限、空项目列表及18项材料目录均通过。
- 浏览器验收通过 SSH 隧道访问同一 localhost 服务：管理员登录成功，工作台主界面、权限入口、项目空状态及材料信息均正常；浏览器控制台无错误。没有创建项目或设计数据。初始管理员密码未写入仓库或服务日志，并通过本会话交付给用户。
- 当前为该测试主机的手工部署；`deploy_app.py` 是远端部署专用文件，没有并入 `main` 提交。服务只允许 loopback 访问，需 SSH 本地端口转发。此项不改变 `production_validated=false`；Gmsh、CalculiX、双槽并行、故障注入及独立数据卷备份恢复仍未验证，P8.1–P8.4 仍保持 `[ ]`。

## 2026-10-28：P8.1 Linux 静力求解与私有备份恢复；P8.2 计算槽和进程故障（部分）

- 在 Debian 12 x86_64 测试机以无显示器、低权限服务用户运行锁定求解器。Gmsh 4.15.2 生成二次四面体网格，CalculiX 2.23 求解 SI 单轴拉伸；998 节点、433 个 C3D10 单元，最小 scaled Jacobian `0.9999999999998089`。解析伸长相对误差 `4.99999999e-8`、轴向应力误差 `5.069887e-14`、支承力平衡误差 `1.46560485e-16`。完整 `result.json`、网格、CalculiX 输入/输出及日志保存在测试机 `/var/lib/structure-design-chrono-test/evidence/tensile-2026-10-28/`。命令按 `docs/solver-baseline.md` 的锁定 Linux 环境执行，并设置 `LD_LIBRARY_PATH` 指向独立 CalculiX/Gmsh 原生依赖目录。
- 对测试服务私有库 `/var/lib/structure-design-chrono-test/app` 执行 `scripts/project_backup.py backup`、`verify`、`restore`；校验清单1个文件，恢复到全新目录后 SQLite `integrity_check=ok`，项目数0、版本数0，恢复副本随后清理，私有备份保留，权限为目录0700/清单0600。该测试机的 `app` 数据目录位于 `/dev/nvme0n1p2` 根文件系统；没有独立挂载卷，因此不能证明数据盘故障隔离与恢复。
- P8.1 应用层静力验证：隔离 `TestClient(create_app(..., build=build_geometry))` 通过真实 blank CNC 项目、100×60×20 mm 毛坯 CAD、Gmsh 4.15.2 与 CalculiX 2.23 静力分析；结果为15,091节点、9,262个C3D10单元，设计版本4，力/力矩平衡相对误差 `5.7640e-9` / `2.3212e-9`，同版 288,356 字节 `field.bin` 下载通过。管理员、项目与运行文件都在临时私有数据目录中，TestClient 退出后清理。该 API 冒烟明确设置 `STRUCTURE_STATIC_PYTHON`、`STRUCTURE_CALCULIX_CCX` 及静力/Chrono 原生库路径，尚未将这些环境变量写入 systemd 服务。
- P8.2 实现：`DesignService.analysis_slot` 和 CAD `ProcessPoolExecutor` 均从1扩大到2。`backend/tests/test_dynamics.py` 新增 API 双任务并发上限回归，以及真实操作系统子进程非零退出时兄弟进程存活、取消和缩短时限后的超时能杀掉整个 worker 进程组的验证。定向 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_dynamics.py` → **9 passed /1 Starlette-httpx 弃用提醒 /22.17s**；静力 worker 真实子进程取消/超时测试另 **2 passed**。`git diff --check` 通过。并发 API 回归使用受控假 Chrono；测试机双真实 Chrono 与服务进程重启仍待验。
- P8.3 已新增 `.github/workflows/ci.yml`，Linux Actions 执行锁定后端依赖安装、完整 `make test` 和生产前端构建。首轮云端运行失败：Ubuntu runner 缺少 `NotoSansCJK-Regular.ttc`，图纸 PDF 测试及下游用例级联为133项失败（334 passed /1 skipped）；workflow 加入 `fonts-noto-cjk` 后，第二轮已排除字体问题，但暴露 Linux STEP 导入 occurrence label 被 OCCT 返回数字名，导致35项装配名称回归失败（432 passed /1 skipped）。`backend/app/cad.py` 现在在 occurrence label 为纯数字时回退到引用产品名，并串行保护 CadQuery 的临时名称解析适配。此前失败的35个 Linux 定向 STEP/项目文档回归在 Debian x86_64 锁定环境 **35 passed /53.89s**；改动已待提交，完整 Actions 第三轮尚未运行。浏览器关键路径、授权、旧数据库迁移及真实 CAD 文件读回的历史证据仍按前述 P8.3 记录引用。
- P8.2 x86_64 服务器实测：临时隔离 TestClient 为5个不同项目各提交一个真实 PyChrono 10.0.0 worker，5/5 完成；独立进程组时间戳测得最大同时运行 **2** 个 worker，5任务全程约17.809s（含5个项目的真实 CAD 创建）。此为小型 enclosure 与短动力学样本，不代表发布性能。
- P8.2 崩溃恢复/重复请求：在临时应用数据目录的真实 Uvicorn 进程中提交分析并确认状态为 running，SIGKILL 整个 API 进程组；重启同一隔离库后 health 为200、唯一分析状态变为 `failed / worker_interrupted`，记录数仍为1，未自动重放或重复提交。测试结束时清理孤立 solver 进程组和隔离数据库。
- P8.2 TCP 断线恢复：临时真实 Uvicorn API 接受 dynamics POST 后，客户端未读取响应即关闭 TCP 连接；待 Chrono worker 启动后从新连接查询，持久记录仍为单条且状态 `running`，随后经重连的 cancel 请求终止进程组并保存 `cancelled`。临时用户、项目和数据库在验证后清理。
- P8.4 小型性能样本：在独立数据卷的临时隔离目录创建5个真实 enclosure 项目并并发提交5个0.5 s / 0.005 s dynamics run，5/5 completed，真实 Chrono 最大并行数2；总耗时33.82 s（含服务及5次 CAD 项目创建），进程树峰值7个进程、RSS求和峰值1.87 GiB、采样进程树 CPU 总量187.17 s。目标机20 CPU、31.16 GiB RAM。RSS求和会重复计算共享库页；该样本不是发布负载，未覆盖四工艺/机构/静力综合交付。私有指标 JSON 保存在 `/var/lib/structure-design-chrono-test/evidence/p8-five-task-resource-sample-20261028.json`。
- P8.2 请求重试：同一项目已有 dynamics run 为 running 时重复 POST 返回 **409 / analysis_busy**，数据库仍只有首个 run；随后取消原 run，真实 Chrono worker 进程组已退出。此验证模拟服务端已接受首个请求、客户端重试的场景。
- P8.1 测试机静力运行配置：`structure-design-chrono-test.service` 增加本机私有 drop-in `/etc/systemd/system/structure-design-chrono-test.service.d/static-solvers.conf`，显式绑定 Gmsh Python、CalculiX `ccx` 和 Chrono/CalculiX/Gmsh 原生库路径。systemd restart 后服务 active，health 返回200且 `production_validated=false`。服务同 UID/固定环境下的真实静力 API 由上述隔离 TestClient 流程完成。
- P8.1 候选数据盘只读检查：`/dev/sda2` 与 `/dev/sda3` 均属于同一块 WDC WD20EARX-008FB0 SATA 硬盘，OS 根卷在另一块 Samsung NVMe。只读挂载的顶层目录显示两个分区均有既有软件/个人文件与产品设计资料；查看后卸载，没有打开文件正文。
- 用户随后明确授权清空 `/dev/sda2`。格式化前对旧服务库重新执行 `scripts/project_backup.py backup`、`verify` 与独立目录 `restore` 演练；manifest 校验通过，恢复副本 SQLite `integrity_check=ok`、项目0、版本0、用户1。随后仅对 `/dev/sda2` 创建 ext4（label `structure-data`），挂载到 `/var/lib/structure-design-chrono-test/data-volume`；fstab 以新文件系统 UUID 持久挂载。`/dev/sda3` 保持 NTFS、未改动。
- 把验证备份恢复为 `/var/lib/structure-design-chrono-test/data-volume/app`，并增加 systemd drop-in `/etc/systemd/system/structure-design-chrono-test.service.d/data-volume.conf`：`DESIGN_DATA_DIR` 指向新卷，`RequiresMountsFor` 确保卷挂载后服务才启动。旧 `/var/lib/structure-design-chrono-test/app` 目录和迁移前私有备份继续保留作回滚。切换后服务 active、health200、`auth/status.setup_required=false`；mount 核验为 `/dev/sda2 ext4 rw`，可用空间约901 GB。数据卷及 app 目录为0700，数据库0600，服务账号持有；迁移后重新备份并 verify 通过。无项目或版本记录被更改。
- P8.4 包体改进：`Viewport` 改为 `React.lazy`，并把 Three、React、Zod 供应商分为独立 chunk。最终本地 `cd frontend && npm run build` 成功（1.43s），输出入口 `index-BCX-MHwC.js` **241.49 kB / gzip 67.54 kB**、React **223.22 kB / gzip 69.18 kB**、Zod **99.34 kB / gzip 28.19 kB**、视口 **16.73 kB / gzip 7.29 kB**、Three **508.45 kB / gzip 127.85 kB**、CSS **42.29 kB / gzip 9.81 kB**。初始 JS 三包合计564.05 kB / gzip164.91 kB，Three 仅在视口加载时下载；Rollup 仅剩 Three chunk >500 kB 提醒。供应商切分不降低完整视口启用后的总 JS 字节。
- 完整 `make test build`（供应商拆包前）：**466 backend passed /1 Starlette-httpx 弃用提醒 /888.44s，18 solver baseline passed，160 frontend passed /6 files**；最终供应商拆包的 TypeScript/Vite 生产构建另行通过；静力 worker 新增的2项真实进程取消/超时测试此前单独通过。
- 限制与接续：测试机独立卷现已验证，但公开 Ubuntu 24.04 ARM64 服务仍使用根卷且不支持当前 Linux-64 求解锁，整体 P8.1 未完成。P8.3 CJK 字体修复后的 GitHub Actions 正在运行。P8.4 发布规模样本、资源峰值曲线和四工艺+机构+静力综合交付尚缺。所有 P8 项保持 `[ ]`，`production_validated=false` 不变。

## 2026-10-28：P8.3 CI 通过；Playwright 浏览器流程与 P8.4 同版综合交付

- GitHub Actions 第三轮 `40641469244`（提交 `8a941e8`）完整通过：后端/集成回归 **467 passed /1 skipped /1 warning**；Linux 求解器基线 **18 tests OK**；Vitest **160 passed /6 files**；Vite 生产构建成功（入口241.49 kB /gzip 68.20 kB、React 223.22/69.24、Zod 99.34/28.22、Three 508.45/128.49、CSS 42.29/9.76）。仍保留 Zod 注释提示、Three chunk >500 kB 提示和 Actions Node 20 弃用警告。
- 新增 `frontend/e2e/critical-flow.pw.ts` 与 Playwright 配置：首次管理员创建/登录→新建外壳项目→真实 CAD 生成→STEP/PDF 浏览器下载→刷新后验证会话和所选项目。Uvicorn 使用自动创建并退出清理的临时 `DESIGN_DATA_DIR`，Vite 将 `/api` 同源代理到本地 API；不接触 `.local-data/`。本机 `npm run test:e2e` → **1 passed /14.7s**；依赖 Chromium 本机安装。更新后 GitHub Actions 将运行同一浏览器流程，尚待推送后的云端结果。
- P8.4 同版综合演练：隔离 TestClient 创建含注塑壳体/打印上盖、CNC、FDM、钣金实体的项目并设置驱动铰链；项目版本 **16**，OCCT 精确几何有效，5 个 STEP 实体回读仍为5个。真实 PyChrono 10.0.0 API 分析完成51个时点、轨迹 coverage 完整但状态为 **near**；真实 CalculiX 2.23 API 静力分析完成，网格 **4,166 nodes /2,322 elements**，力/力矩平衡误差 `5.8827e-9` / `5.0567e-9`，保护 field 下载大小 **108,020 bytes** 且 SHA-256 匹配。真实同版 assembly STEP、STL、source JSON、10页PDF、CNC STEP、FDM STL、sheet DXF 和 BOM 均经 API 下载；各文件大小/摘要保存在测试机私有 `/var/lib/structure-design-chrono-test/evidence/p8-integrated-delivery-20261028-v2.json`（0600）。
- 验收边界：实际检查报告仍含 `molding.direct_pull=fail`，动力轨迹为 `near`，FDM 参数化工艺限制和若干工程强度/成型项目为 `not_checked`；这证明流程返回了真实未通过/未验证结果，不代表样件可生产。钣金 K 因子0.4使用 [Xometry 通用规则](https://www.xometry.com/resources/sheet/how-to-avoid-an-out-of-spec-angle-bend-in-sheet-metal/)作为验证输入，不是针对供应商/该批 SPCC 的认证折弯表。另有旧的5个小 enclosure/短动力 run 资源测量，但完整综合工程的5项目并发队列与CPU/RSS曲线仍未测，P8.4不勾选。
- 当前阻塞与接续：P8.1 公共 Ubuntu ARM64 仍缺兼容求解器且数据目录在根卷；测试机 `/dev/sda2` 数据卷保持挂载，`/dev/sda3` 未改。P8.3 的完整新 workflow（包含 Playwright）待 CI；P8.4 待完整综合工程5项目并发资源/队列样本。P8.1–P8.4 均保持 `[ ]`，health `production_validated=false`。

## 2026-10-28：P8.1 测试机数据卷重建、P8.4 综合负载曲线

- 用户授权清空 `/dev/sda2` 后，先核对分区 UUID `f97786b7-a216-4dde-bca8-393c57a2288e`、WDC WD20EARX-008FB0 磁盘序列号和原挂载路径。执行前该卷已是 ext4 并挂载在 `/var/lib/structure-design-chrono-test/data-volume`，含 `app` 与 `diag-default` 两个 SQLite 库；服务正在使用 `app`。先停止服务并对两个数据库运行 `PRAGMA integrity_check=ok`，再将两目录归档到根卷 evidence。归档 `/var/lib/structure-design-chrono-test/evidence/data-volume-pre-wipe-20261028.tar.gz` 权限0600、大小7,324字节、SHA-256 `854f3410b783fb2acf5f1229a90eb34e1c70441795ca7b4d3507eef3a257a1eb`，已验证 tar 可读。
- 按原 UUID 重建 `/dev/sda2` 为 ext4（label `structure-design`），沿原 `/etc/fstab` 挂载至同一路径；创建属服务账号的0700 `app` 目录并启动 `structure-design-chrono-test.service`。`findmnt` 确认 `/dev/sda2 ext4 rw`，health 返回200且 `production_validated=false`，服务 active；`/api/v1/auth/status` 返回 `setup_required=true`，旧测试数据库/管理员已清除，后续需重新初始化。`/dev/sda3`（NTFS）未改动，根卷 evidence 及此前迁移备份保留。
- 完整综合工程的资源样本在同一隔离项目副本上分别测量1、2、5个项目；每项目各执行一次真实 Chrono 动力和 CalculiX 静力分析。由于同项目第二种分析在第一种仍运行时会被 `analysis_busy` 拒绝，先完成一波所有动力任务，再运行静力波；这仍能测出全局2槽上限和不同项目的队列曲线。1/2/5项目分别完成2/4/10个任务，用时3.85/6.75/16.66秒；最大进程数4/6/6，进程树RSS求和峰值857.53/926.92/924.67 MB，CPU秒14.78/21.64/38.72，Chrono与静力各自最大并发均为1/2/2。RSS总和会重复计共享页，不等同物理内存峰值。副本构建1.43秒；机器20 CPU、31.16 GiB RAM。完整私有报告 `/var/lib/structure-design-chrono-test/evidence/p8-integrated-delivery-20261028-v3.json` 权限0600、SHA-256 `cb318354aadc506ede211b9f91c6c429c3bf5bd05416bef9fc6ac956119dec8d`，JSON校验通过，应用服务仍 active。
- 新增完整工程5项目资源曲线和前一节四工艺/机构/静力同版交付证据后，P8.4 达到当前计划范围；真实检查的 `molding.direct_pull=fail`、动力轨迹 `near` 和 `not_checked` 项保留，属于测试样件的未通过/未验证结果。
- GitHub Actions `40646991315`（提交 `e2f6ff0`）已通过：后端/集成 **467 passed、1 skipped、1 warning /936.94秒**，solver baselines **18 tests OK**，Vitest **160 passed /6 files**，生产构建成功，Playwright 首次建号→真实 CAD 项目→下载 STEP/PDF→刷新流程 **1 passed /40.6秒**。唯一 skip 来源为 `test_gdt_pdf_contains_four_symbols_sources_and_named_datums` 在 runner 缺少 `pdftotext` 时按设计跳过。为确保 PDF 文本读回也在 CI 实际执行，workflow 已补装 `poppler-utils`；此修改后的新一轮 CI 尚待推送和通过，故 P8.3 当前仍不勾选。
- P8.2 的五任务/双槽、真实取消/超时/进程崩溃、断线后重连/重启和防重复证据已审计；P8.2 与 P8.4 勾选。P8.1 仍未完成：公开 Ubuntu ARM64 主部署的求解器运行环境及独立数据卷尚待验证。P8.1–P8.4 完成前，health `production_validated=false` 保持。

## 2026-10-28：Neoverse-N1 锁定 Chrono runtime 与 ARM64 应用层分析

- 公开 Ubuntu 24.04 ARM64 主机 CPU 为 Neoverse-N1（4 vCPU，glibc 2.39）。从 Project Chrono 官方 Linux-aarch64 channel 独立安装 PyChrono 10.0.0 build `_1198` 和较早 `_1197` 后，两者 `import pychrono.core` 都触发 SIGILL。GDB 的静态初始化回溯定位到 `libChrono_core.so`，故障指令 `cntd` 属于该 CPU 不支持的 SVE。没有把这些预编译二进制接入服务。
- 克隆 Project Chrono 官方 `10.0.0` tag commit `9faf13dd8f1128dd75ed233a9627027b0422c3f7`，以 GCC 13.3.0 对 `aarch64` 构建 core/Python bindings/FEA/robot；配置 `CH_USE_SIMD=OFF`、`-mcpu=neoverse-n1`，Python 3.12.16、NumPy 2.5.4、SWIG 4.4.1。包锁 [chrono-linux-aarch64.lock](../scripts/solvers/chrono-linux-aarch64.lock) 有124个 conda-forge 包 URL/SHA-256；新 runtime 前缀 `/opt/structure-design/solvers/arm64/runtime` 由锁真实创建，装入源码构建，并写入 mode0644 的本机 manifest，绑定架构、源码 revision、编译器/CPU flags 和版本。安装后 `runtime` 环境的124个 `url#sha256` 与仓库锁完全一致。失败的 `_1198`、`_1197` 测试环境已通过 micromamba 删除。
- 以 runtime Python 导入源码版 `pychrono.core`，真实刚体力/力矩样例通过：2 kg、6 N、1 N·m、1 s；dt=0.001/0.0005 s 位移误差0.10%/0.05%，速度/加速度和转动分量误差小于 `2e-12`，步长减半位移变化0.050%。机构基线通过：四连杆/曲柄滑块末端位置误差 `1.4814e-7 m`/`4.3595e-8 m`，步长变化 `1.2640e-5`/`4.9581e-6`；过约束和奇异机构按约束残差拒绝。
- 复用同一运行前缀跑 Gmsh 4.15.2→CalculiX 2.23 SI 单轴拉伸基线：1011 nodes、444 C3D10，最小 scaled Jacobian `0.9999999999998902`；伸长/应力/反力误差 `4.99999999e-8`/`5.1630e-14`/`9.99999983e-9`。
- 从本地当前源码临时复制 app/solver worker 到 `/tmp`，以远端现有 Python venv 启动隔离 TestClient，设置 `STRUCTURE_CHRONO_PYTHON`、`STRUCTURE_STATIC_PYTHON`、`STRUCTURE_CALCULIX_CCX`、`PYTHONPATH` 与 `LD_LIBRARY_PATH` 指向锁定 runtime。真实项目同版 v4 的 Chrono API 动力完成11 samples /0.05 s；另一个隔离临时项目中的同版 CNC 100×60×20 mm 毛坯完成 CalculiX 静力 API，2644 nodes/1361 elements、力平衡误差 `1.0352837e-8`，field 下载81,188 bytes，SHA-256 `f628dcfcb0d9cb9fc39fc8a08acde9c96d55d5b417b5f06cac7af9668174862a`。静力项目和所有临时数据库/文件在运行结束后移除。模型各自都绑定分析设计版本；没有写入正式 `/home/ubuntu/structure-design-data`。
- 实际服务未切换：公开 `structure-design.service` 保持 active，公网反代及 app 数据目录未改；health仍为 `production_validated=false`、`auth/status.setup_required=false`。该主机只有根卷 `/dev/sda1`，没有独立挂载的数据卷。接入服务前还须将仓库分支中 worker 的 architecture manifest 验证更新推送并部署，在 systemd 配置 runtime 路径后以实际服务用户重跑，再完成独立卷与备份恢复验收；因此 P8.1 仍保持 `[ ]`。

## 2026-10-28：P8.3 无跳过 CI 完成；ARM64 PyChrono 指令集诊断

- 更新后的 GitHub Actions `40650699680`（提交 `b77d4de`）完整成功：后端 **468 passed /0 skipped /1 Starlette-httpx deprecation warning /766.68秒**，solver baselines **18 tests OK**，Vitest **160 passed /6 files**，前端生产构建成功；Playwright 首次管理员建号/登录→真实 CAD 项目→STEP/PDF 下载→刷新流程 **1 passed /28.1秒**。安装 `poppler-utils` 后 GD&T PDF 文本读回不再跳过。P8.3 验收条件已满足并勾选。
- 在公开 Ubuntu 24.04 ARM64 主机隔离安装 Project Chrono PyChrono **10.0.0** builds `py312h9a8919f_1198` 与 `_1197`，两者导入都会 SIGILL。GDB 回溯定位到 `/opt/structure-design/solvers/arm64/all-1197/lib/libChrono_core.so` 的 `std::vector::_M_default_append`，故障指令为 `cntd`（SVE）；主机 CPU 为 Neoverse-N1，`/proc/cpuinfo` 无 SVE 能力。更换旧 build 也未解决，故该 ARM64 预编译件不能用于此主机。
- 同一隔离环境中的 conda-forge Gmsh 4.15.2 + `python-gmsh` 4.15.2 成功无显示生成3D网格，300 mm³盒体返回301 nodes /937 tetrahedra；CalculiX 2.23 已启动并报告版本。conda-forge `chrono` C++ core 可以载入，但该包不提供 `pychrono` Python API，不能替代应用 worker。测试主机的 `structure-design.service` 仍 active，health 200、`setup_required=false`、`production_validated=false`；求解器试验没有接入或重启该服务。
- 已浅克隆官方 Chrono tag `10.0.0`（commit `9faf13dd8f1128dd75ed233a9627027b0422c3f7`）到服务器独立路径 `/opt/structure-design/solvers/arm64/chrono-src`。源码 CMake 已配置 Python3.12/SWIG 4.4.1、`CH_ENABLE_MODULE_PYTHON=ON`、`CH_USE_SIMD=OFF`、`-mcpu=neoverse-n1` 和仅 core 必需模块；目标 build tree `/opt/structure-design/solvers/arm64/chrono-build-neoverse`。编译/真实 API 基线尚未完成，未更新 systemd 求解器路径。
- P8.1 仍阻塞：公开 ARM 主机暂无独立私有数据卷，且可用的预编译 PyChrono 要求该 CPU 不支持的 SVE。先完成隔离源码构建和数值/API 验证，再决定是否部署；不得据此把测试机 x86_64 数据卷或 ARM Gmsh/CalculiX 冒烟宣称为完整 P8.1。

## 2026-10-28：P8.1 ARM64 runtime 接入准备和公开库备份恢复

- 运行时架构改动验收：当前 `chrono_worker.py` 在公开 Neoverse-N1 runtime 上验证源码 manifest、导入 PyChrono 并运行力/力矩及机构基线；Gmsh/CalculiX 拉杆基线也在同一 runtime 前缀通过。测试机 x86_64 的锁定 Chrono runtime 力/力矩、机构和显式指定 Gmsh/Python 与 CalculiX 的静力基线通过。服务器上的临时测试脚本和结果分别位于 `/tmp/structure-design-p8-arm-current-20261028`、`/tmp/structure-design-p8-x86-current-20261028`。
- 本地回归 `python3 -m unittest discover -s scripts/solvers -p 'test_baselines.py' -q` → **19 passed**；三个修改过的 Chrono 脚本 `py_compile` 成功，`git diff --check` 通过。架构清单校验要求 Linux/Python 3.12，并分别绑定 x86_64 conda build metadata 或 aarch64 源码 revision/CPU/SIMD manifest。
- 公开服务现有库 `/home/ubuntu/structure-design-data`（约102 MiB）在改动服务前使用项目备份脚本复制到 `/home/ubuntu/structure-design-evidence/public-data-pre-p8-20261028`；备份目录权限 `0700`、owner `ubuntu`，大小102 MiB，manifest SHA-256 `81e2df42e2df9e1f4dffba61fda8d1e4dabd3ed3c307e78289e103376d8a3040`。`verify` 成功；恢复到新 `/tmp` 目录后 SQLite `PRAGMA integrity_check=ok`，恢复副本已删除。正式服务、数据库、管理员和认证状态未改变。
- 当前公开 `structure-design.service` 仍 active，`health` 为200、`auth/status.setup_required=false`、`production_validated=false`；Ubuntu 服务 UID/GID 均为 `ubuntu`。运行时前缀可在 Neoverse-N1 通过显式 `PYTHONPATH`/`LD_LIBRARY_PATH` 导入 PyChrono；systemd 仍未配置此运行环境。本机只有根卷 `/dev/sda1`，没有独立数据卷；此备份与正式库处于同一根卷，因此仅提供部署回滚，不满足数据盘故障隔离。P8.1 保持未验收。

## 2026-10-28：P8.1 ARM64 systemd runtime 部署；独立数据卷仍缺

- 提交 `3285b18` 已推送到 `main`，Actions `40676018486` 成功：后端 **468 passed /0 skipped /1 Starlette-httpx deprecation warning**，solver baselines **19 tests OK**，Vitest **160 passed /6 files**，前端构建成功，Playwright 浏览器关键流程 **1 passed /26.7s**。`make build` 在公开 Ubuntu ARM64 成功（5.04s）；公网 HTML 实际引用 `/assets/index-BCX-MHwC.js`，内容 SHA-256 `ad4822b0c5fe132f1386a1f90d470c0a199a3b5dbd26336f80b61300b77992c2`，包含当前“保存版本”界面。
- `/etc/systemd/system/structure-design.service.d/solver-runtime.conf`（SHA-256 `af93beb7c8b7615da5cb342ca708eb962dc408ac8249e2103e0a47313363c602`）将 Chrono、静力 Python 和 CalculiX 指向 `/opt/structure-design/solvers/arm64/runtime`；`PYTHONPATH`/`LD_LIBRARY_PATH`、`OMP_NUM_THREADS=1`、`OPENBLAS_NUM_THREADS=1` 已按 runtime 配置，`DISPLAY` 从服务环境移除。实际运行中的 systemd 进程环境已直接核实，原 HTTPS 来源白名单保持 `https://arm.grandy.fun:8096`。systemd 服务 active，公网 HTTPS health 返回200，`auth/status.setup_required=false`；允许来源为200，未授权来源403。
- 以 `ubuntu` 用户、正式 checkout `/home/ubuntu/structure-design` 与上述相同运行环境，在独立临时 `TestClient` 数据目录完成真实 CAD/Chrono/CalculiX API 验证：同版 CNC 毛坯 Chrono 返回6个时点；CalculiX 返回1,480 nodes /747 C3D10，保护 field 下载46,660 bytes。临时管理员、项目、数据库和文件在验证后删除，没有向正式项目库写入测试项目。
- 当前正式库与此前私有备份均通过 SQLite `PRAGMA integrity_check=ok`，projects/users/versions 记录数一致；当前备份脚本重新 `verify` 并恢复到全新目录成功，恢复副本随后删除。正式数据目录权限0700、`agent-config.json` 权限0600、备份目录0700且 manifest 0600。备份 `/home/ubuntu/structure-design-evidence/public-data-pre-p8-20261028` 与正式库都在 `/dev/sda1` 根卷。
- 主机当前只有根卷 `/dev/sda1`，没有独立挂载的数据卷。因此尚未验证数据盘故障隔离，也未在独立卷上完成迁移/恢复；测试机 `/dev/sda2` 是另一台 x86_64 主机的卷，不能替代公开 ARM64 主机的独立卷。P8.1 保持 `[ ]`，公开 health `production_validated=false`；需先为公开主机接入专用持久卷，再完成挂载、权限、备份恢复和最终验收。

## 2026-10-29：ARM 生产视口高度修复

- 调查公开 ARM 页面“模型消失”问题时，SQLite 只读核对及 API 页面确认项目 **通用工业控制器外壳（真实CAD）v20** 仍有有效 B-rep（2 个制造实体）；壳体网格含 **42,984** 个三角形，盖板网格含 **19,662** 个三角形，包围盒与体积均正常。
- 登录浏览器测得视口外层 `viewport-lazy-frame` 高 **480 px**，但内层 `.viewport-wrap` 是普通 block，因 `flex: 1` 在非 flex 父级下不生效而高度为 **0 px**；WebGL canvas 因此是 CSS **1108×0 px**。控制台没有 WebGL 错误。修复在 [styles.css](../frontend/src/styles.css)：让懒加载 frame 成为 column flex 容器，内层视口按剩余高度布局。
- 提交 `413d692` 已推送并部署到 ARM 服务；本机 `cd frontend && npm run build` 成功（1.42s），远端 `make build` 成功（4.96s），systemd restart 后 active，health 200。已登录 Chrome 页面刷新后 canvas 为 **CSS 1108×480 px / backing 2216×960 px**，实际能看见下壳、盖板和 PCB 包络；仍是原保存设计 **v20**，未修改模型数据，控制台没有错误。
- GitHub Actions `40797640238` 成功：后端 **468 passed /0 skipped /1 warning**、solver baselines **19 tests OK**、Vitest **160 passed /6 files**、前端构建及 Playwright **1 passed /30.7s**。

## 2026-10-29：P2.8 参数化草图编辑器

- 工作台工具栏新增“草图”入口。独立编辑器可新建/选择草图，编辑名称、XY/XZ/YZ 基准面与全局 mm 原点，新增/修改/删除直线、三点圆弧和圆，切换构造几何，并新增/编辑/删除 schema 已支持的固定、点、重合、角度、长度、间距、半径、方向角和圆弧角约束。圆不提供后端不支持的点约束；删除被约束引用的实体时会确认并一并移除关联约束。
- 输入留在本地草稿，前端 `sketchSchema` 按后端模型校验标识、点/半径范围、弧退化、约束值、数量和实体引用；有效草图经 `create_sketch`/`update_sketch` 进入既有待保存队列。暂存后编辑器自动关闭，顶栏“保存版本”以原有 `expected_version` CAS 一次提交并由真实 CAD worker 重建。编辑器只显示 `geometry.design_version === project.current_version` 的求解报告；草稿/待保存时明确标记报告仍对应已保存修订。
- 浏览器端到端验收 `cd frontend && npm run test:e2e` → **1 passed /35.5s**。流程创建 XZ 草图，添加 line/arc/circle 和 construction 状态，修改尺寸与实体引用，保存版本并核对 solver 的欠约束状态、3 个自由度及闭合轮廓数；重新打开修改圆半径，删除约束及圆实体，验证关联约束同步移除并再次保存。真实求解器独立定向结果为 **underconstrained /3 DOF /2 wires /1 closed wire**。
- 后端既有草图契约/冲突测试 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch.py` → **4 passed /1 Starlette-httpx deprecation warning /7.29s**，含矛盾约束拒绝和当前修订保持。`cd frontend && npm run typecheck` 通过；`cd frontend && npm test -- --run` → **163 passed /6 files**；`cd frontend && npm run build` 成功（1.58s）。构建保留 Zod 注释位置提醒和 Three.js chunk **508.45 kB** 的既有体积提醒。`git diff --check` 通过。
- 范围限制：编辑器使用坐标表单，不支持在 3D 视口直接绘制；只支持 XY/XZ/YZ 平面，不支持任意 datum 或 face/edge 绑定；未保存草稿不预先运行求解器。任意局部基准与面/边驱动特征列为下一项 P2.9。代码未提交，也未部署 ARM。

## 2026-10-29：P2.9 局部 Datum 与修订绑定的面/边特征

- 草图可引用 `(datum_definition_id, datum_id)`，关联一个物理 `PartDefinition` 内有效的 plane datum；worker 将草图坐标按基准局部位姿变换为世界平面 frame。工作台可在视口选择当前唯一平面面并创建带 `topology_source` 的 plane datum；基准与草图进入同一待保存队列。面基准创建现在只暂存 Datum，不隐式修改当前草图，避免把已有特征引用的草图意外改绑到另一零件定义。
- 后端真实 API/CAD 回归 `test_local_face_datum_drives_real_sketch_cut_and_requires_reselection_when_face_changes` 覆盖 `cut` 与 `hole`：从壳体底面唯一平面 B-rep 建立 Datum，经元数据修订后重签引用；局部圆草图输出非标准平面 frame，两种特征均造成精确体积下降并生成可由 CadQuery 读回的有效 STEP。切除改变来源面的 fingerprint 后，基准及报告如实失效；新草图再用失效 datum 返回409，版本保持不变。
- 全边 fillet/chamfer 继续支持；新增 `edge_set="selected"`，每个特征绑定一条可选的当前 B-rep 边，记录 reference ID、fingerprint、零件和来源修订。创建时服务端确认来源修订当前、边唯一可选、目标是该零件根且特征直接依赖该根；CAD 重建在操作前的目标实体上按精确指纹唯一取回，不依赖边序号。编辑已有选边特征的尺寸会保留原选择来源；如果上游几何使该 fingerprint 消失或变为歧义，CAD 明确失败并保留上一版/STEP。
- `test_selected_brep_edge_drives_real_edge_treatment_and_rejects_stale_reference` 通过真实 shell 上的 fillet 与 chamfer、保存后更新尺寸、STEP 有效性/实体数、过期引用409，以及上游 corner radius 改动使旧边失配时的原版本/STEP 字节保持。完整定向后端 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch.py backend/tests/test_assembly.py` → **15 passed /1 Starlette-httpx deprecation warning /56.46s**。
- 浏览器 Playwright `cd frontend && npm run test:e2e` → **1 passed /39.9s**；在隔离临时项目中实际视口选面、创建基准、将新草图绑定到该 Datum、统一保存并检查真实 worker 的全局平面原点/法向。`cd frontend && npm test -- --run` → **167 passed /7 files**；`npm run typecheck`、`npm run build`、`.venv/bin/python -m py_compile backend/app/domain.py backend/app/cad.py backend/app/service.py backend/tests/test_sketch.py`、`git diff --check` 均通过。构建保留既有 Zod 注释定位提示和 Three.js **508.45 kB** chunk 提醒。
- 限制：选定边每个特征一次一条；只对参数化 shell/自由形根开放该目标，STEP 导入件边操作及曲面 datum 尚未实现。当前六位小数拓扑指纹仅用于精确唯一重获，不做近似重绑定；用户应在失效后重新选择。没有修改/部署 ARM，没有提交或推送。

## 2026-10-29：P2.10 原生根体布尔运算与拆分

- `boolean` 参数显式绑定两个独立的原生自由形根体。Fuse/Common/Cut 将真实 OCCT 结果写入目标体并从装配中消耗工具体；Split 使用差集切分目标，要求至少两个有效实体，并将每个实体生成为稳定 ID 的独立 `PartDefinition`/`PartInstance`。相同根外的零件不参与运算，局部参数变化只重算其目标/布尔依赖链。删除某个拆分件实例后，重算不恢复该实例；其来源定义保留，用户仍可重新实例化。
- 领域模型和 worker 都验证布尔操作只能依赖两个不同的原生根；拒绝无相交差集、重复消耗工具和第三根体跨接。工具体必须没有后续特征且只有一个恒等位姿实例；Split 的目标体也要求单个恒等实例、不能拥有局部 datum 或有效装配关节，并且 Split 之后不得再修改目标体。当前不支持 shell/STEP 目标、已附加特征的工具、重复/已放置工具或跨体合并局部基准。
- `backend/tests/test_cad.py` 用实际 CadQuery/OCP 建立圆柱和分割刀，分别完成 Fuse/Common/Cut/Split；四种结果均验证实体有效、实体数与 STEP 回读体积一致。另测无材料相交失败、工具重复/错误跨根依赖拒绝、独立第三根体保持不变、受影响特征重算以及 Split 实例删除后的重复重建。
- 后端回归：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_cad.py backend/tests/test_domain_service.py backend/tests/test_assembly.py backend/tests/test_sketch.py` → **95 passed /1 Starlette-httpx deprecation warning /102.25s**；最终 P2.10 定向复验 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_cad.py -k 'native_boolean or boolean_consumption or boolean_rejects or boolean_rebuild'` → **7 passed /4.95s**。

## 2026-10-29：P2.11 通用实体操作补全

- **选面实体操作**：CAD worker 使用修订/零件绑定的面指纹唯一恢复抽壳开口面；向内和向外厚度均生成真实 OCCT 壳体。向内壁厚无法保留实体时拒绝；向外操作要求包围盒确实扩张。fillet/chamfer 可处理唯一选定面的全部边界；保留 P2.9 单边模式和全边模式。选面拔模通过 OCP `BRepOffsetAPI_DraftAngle` 使用同一零件的局部 +Z axis datum 与 neutral plane datum，OCCT Add/Build 失败或结果无变化拒绝。领域/API/CAD worker 均检查目标零件、依赖、当前可选拓扑引用、指纹和版本；参数/几何错误原子失败。
- **轮廓切除**：revolve、sweep、loft 默认仍为 additive，旧参数通过默认值兼容；`operation=cut` 必须显式引用同一目标根体并直接依赖。最终目标体执行真实 cutter 差集；轮廓未移除材料、切到其它体或退化时拒绝。三个特征的单实体真实 STEP 均已回读并核对体积。
- **阵列**：保留旧线性全局轴模式；增加同一零件局部 XY 平面 datum 矩形阵列、局部 +Z datum 轴圆周阵列。圆周默认360°，数量包括原件；矩形总数限制100。阵列目标须是该零件内已有实体特征；加料副本融合，孔/切除副本执行差集。真实 OCCT/STEP 回归覆盖矩形、圆周加料与圆周孔切除，错误 datum 类型、重复/无实体变化会拒绝。
- **版本/兼容与界面**：新参数经严格 domain schema 进入 capability，CAD worker 对手工/旧 payload 做相同边界校验。历史 revolve/sweep/loft 使用 `operation=add`；旧 hollow 保持原正 Z 拉伸体顶面；旧 pattern 保持 linear；旧 edge treatment payload 自动补空 face refs。工作台增加拓扑选择、阵列类型、datum 选择和切除模式。浏览器验证新选面圆角流程。
- 定向 CAD 回归：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py -k 'selected_opening_face or face_edge_treatment or selected_face_draft or current_face_target or revolve_sweep_and_loft or datum_rectangular or circular_datum_pattern'` → **12 passed**；完整 `backend/tests/test_sketch_features.py` → **28 passed /1 Starlette-httpx deprecation warning /111.90s**。
- 兼容/依赖回归：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_cad.py::test_native_boolean_operations_are_valid_and_round_trip_step backend/tests/test_cad.py::test_boolean_consumption_syncs_definitions_and_split_creates_stable_parts backend/tests/test_cad.py::test_boolean_rejects_noop_cut_and_reused_tool backend/tests/test_cad.py::test_boolean_rebuild_is_local_and_preserves_unrelated_native_body backend/tests/test_requirements.py::test_blank_project_can_create_a_freeform_part_and_compose_sketch_features backend/tests/test_requirements.py::test_blank_project_can_use_each_other_sketch_solid_as_its_root backend/tests/test_sketch.py::test_selected_brep_edge_drives_real_edge_treatment_and_rejects_stale_reference backend/tests/test_sketch.py::test_local_face_datum_drives_real_sketch_cut_and_requires_reselection_when_face_changes` → **15 passed /1 warning /29.84s**。
- 前端 `cd frontend && npm test -- --run` → **167 passed /7 files**；`cd frontend && npm run build` → 成功（Vite 1.64s）。Playwright `cd frontend && npm run test:e2e` → **1 passed /47.1s**，验证真实视口面选择并打开选面边界圆角编辑。`python3 -m py_compile backend/app/domain.py backend/app/cad.py backend/app/service.py backend/app/rules.py backend/tests/test_sketch_features.py`、`git diff --check` 通过。
- 既有 Starlette/httpx 弃用提醒、Zod PURE 注释提醒和 Three.js 508.45 kB chunk 提示仍存在。选面/边操作当前只面向原生 shell/自由形零件，不支持 STEP 导入 B-rep；拔模支持单面与单 axis/neutral-plane datum，不能替代模流/侧抽/制造性检查。Topo 指纹沿用当前六位小数签名，仅能在重建后唯一匹配时恢复。未部署、未提交或推送；隔离测试库已由测试脚本清理，未访问 `.local-data/`。
- 前端：`cd frontend && npm test -- --run` → **167 passed /7 files**；`npm run typecheck` 通过；`npm run build` 成功（1.57s）。构建仍提示 Zod 源码注释位置及 Three.js chunk 508.45 kB。Playwright `cd frontend && npm run test:e2e` → **1 passed /45.6s**；浏览器真实创建两个参数化根并提交 Fuse，确认装配实例从6降为5且精确 STEP 实体仍为4（两个不相连的实体保留为同一结果零件中的两实体 Compound）。布尔选择框增加明确 aria-label 供辅助技术读取。
- `.venv/bin/python -m py_compile backend/app/domain.py backend/app/cad.py backend/app/service.py backend/tests/test_cad.py` 与 `git diff --check` 通过。`docs/contract.md`、机械产品设计 skill、开发计划已同步。未提交、未推送、未部署 ARM。下一条按依赖顺序为 P2.11 通用实体操作补全。

## 2026-10-29：P5.5 装配配合求解

- `Project` 增加版本化 `AssemblyMate` 与 `MateSolveReport`；支持 plane-plane、point-plane、point/frame 原点、frame-frame 重合，以及同轴、距离和角度。领域模型与前端 Zod 对实例、基准所有权/类型、配合参数、报告版本做一致校验。`create_mate/update_mate/delete_mate` 支持直接工具和 `apply_design_changes` 批量 CAS；前端三种写入加入统一“保存版本”草稿队列。删除基准/实例会保留并失效相关 mate；所有配合/基准/实例变更及其它设计版本提交都会清除旧解报告。
- SciPy `least_squares` 对最多16个移动实体/256个约束求解，使用有限差分 Jacobian 计算局部自由度与冗余。点面重合以有符号法向距离作单一约束；角度残差用 `atan2(|a×b|,a·b)`，避免平行初始轴下 `acos` 有限差分失去梯度。只有优化成功、位置误差≤1e-4 mm、角误差≤1e-4°、局部满秩且无冗余时写回未锁实例；欠约束/过约束/冲突时保持所有原位姿。未知锁定实例和超限输入返回422。
- 后端定向 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_assembly.py -k 'mate'` → **12 passed、7 deselected /61.92s**（含 Starlette/httpx 弃用提醒）。覆盖 direct/batch CRUD、批量 CAS、点面两种方向、点/平面/框架重合、同轴/距离/角度欠约束、求解位姿与锁定保护、冲突/重复约束、坏锁定输入、删除 Datum 失效，以及新解的 `prepare_dynamics` 同版输入；求解后的三实体 STEP 可由 CadQuery 回读。`prepare_dynamics` 只验证输入构造，未运行 Chrono 子进程。
- 前端 `cd frontend && npm test -- --run` → **167 passed /7 files**；`npm run build` 成功（1.50s）。Playwright `cd frontend && npm run test:e2e` → **1 passed /56.4s**，从基准创建、框架配合、固定锚点到求解成功，并继续完成原有 CAD/STEP 浏览器流程。`python3 -m py_compile backend/app/assembly_mates.py backend/app/domain.py backend/app/service.py backend/tests/test_assembly.py`、`git diff --check` 通过。构建保留已有 Zod 注释位置及 Three.js 508.45 kB chunk 提示。
- `docs/contract.md`、`skills/mechanical-product-design/SKILL.md` 和 `docs/development-plan.md` 已更新。局部满秩不证明非线性约束全局唯一；mates 只求初始装配位姿，Chrono 运动仍由 `Project.joints` 定义。未部署、提交或推送；未执行真实 PyChrono 任务。

## 2026-10-29：P1.7 项目生命周期边界验收

- 已有 ARM 临时实例/UI 记录覆盖项目创建、成员角色选择、viewer/editor、归档隐藏、恢复和项目删除。本轮补充隔离 `TestClient` 后端测试 `backend/tests/test_project_management.py`：queued task 与 running analysis 分别使归档及删除返回 `project_busy`；归档项目从列表隐藏，工具写入返回 `project_archived` 且版本不变，恢复后允许写入。
- 删除测试创建版本 CAD 文件、失败分析工件和任务附件包；删除 API 返回 `artifact_cleanup_pending=false`，并确认工程目录、analysis 目录、附件目录及项目/versions/operations/tasks/analysis/members/archive 数据均已清理。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_project_management.py` → **4 passed /4.54s**（Starlette/httpx 弃用提醒）。测试只使用临时数据目录和 fake geometry；未读取或修改 ARM/`.local-data/` 数据。P1.7 验收完成；P1.8 仍待账户删除边界测试，P8.1 独立卷阻塞未变。

## 2026-10-29：P1.8 用户安全管理边界验收

- 隔离 `TestClient` 回归覆盖管理员删除拒绝、项目所有者账户删除拒绝、queued task/running analysis 期间删除拒绝。密码重置后目标用户旧 session 立即失效，新密码可登录，执行重置的管理员 session 仍有效。
- 普通 editor 账户删除后，其 project membership、sessions、tasks/task events/task steps、analysis runs 及分析工件目录、任务附件包均移除；项目仍可读取且版本工件保留，项目级 operations 记录数不变。
- `sh scripts/test-backend.sh -q --tb=short backend/tests/test_project_management.py backend/tests/test_user_management.py` → **9 passed /3.31s**（Starlette/httpx 弃用提醒）；两个新增测试文件 `py_compile` 和 `git diff --check` 通过。全部使用临时 `TestClient` 数据库及 fake geometry，未读写 ARM 生产数据。P1.7/P1.8 已验收；仅 P8.1 独立持久卷仍受外部环境限制。

## 2026-10-29：Agent 工作流优化及 ARM DN15 三通实际测试

- 实际 Agent 任务在 8 轮内仅完成两个外形根体，因达到轮数限制停止。将 `MAX_AGENT_TURNS` 对齐到已有 `MAX_TOOL_CALLS=16`，系统提示也同步显示 16/16；回归测试用 9 轮工具调用确认模型仍可收尾。
- 后续 ARM 运行显示，CAD 重算的 `DesignError` 带有 OCCT `diagnostics`，但 Agent 只转发通用错误文本。`_tool_error_message` 现仅对 `geometry_failure` 转发最多 8 条、每条 240 字符的诊断，并标注其为数据而非指令。另补充 Boolean 结果之后的原生特征依赖说明，避免错误填写仅适用于导入 STEP 零件的 `target_definition_id`。
- 本地 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py` → **20 passed /9.72s**（后续仅系统提示增加一项断言后再次运行 **20 passed /10.16s**）；`git diff --check` 通过。ARM 已更新至 `3168fac`，服务 active，health `status=ok`、`production_validated=false`；`make build` 于 `38c9e29` 成功，之后的纯后端提交均通过远端 `py_compile backend/app/agent.py`。
- ARM 测试项目从 v10 的两个相交根体开始。Agent 在 v12 创建了 `tee_fused_body`，OCCT 得到 1 个实体、精确相交消失；v17 增加主管/支管 Ø14.4 流道切除；v18 增加三端外部凸台；v19 增加三端半径8.1、长度23 mm承口孔及主管/支管流道清肩切除。最终 v19 有效 B-rep 1 个实体，体积 **16831.685 mm³**，包络 **124.4×73.3×22.2 mm**，精确干涉列表为空；同版制造检查 **1项通过、0项需修改、2项未验证**。STEP 导出工具返回 v19 的成功 URL，但未返回文件大小或摘要。
- 工具和现有报告没有专项流道连通性或独立孔径/长度测量，因此不能把单实体与有效 B-rep 等同为通道连通已验证，也不能声称标准尺寸全项符合。模型采用直角管交汇和阶梯肩部概念近似；LS/HS 图5基准、交汇区局部壁厚、密封/O形圈、压接、耐压、流量、材料性能及专业制造能力仍未验证。v19 仍保留 `material.imported_properties` 与 `simulation.mechanical_thermal` 两项未验证，未修改 brief/spec，未做数据库迁移。

## 2026-10-30：特征列表选择聚焦与高亮

- 左侧参数化特征列表点击后，视口按 feature ID 查找 CAD worker 输出的 `feature_bounds`，相机聚焦其几何范围并绘制橙色包围框；所属零件同步以橙色表面、边线高亮。CAD worker 从可独立构造的特征 B-rep 取得包围框，按同一实例变换映射到装配位置。复合操作没有独立形状时没有 `feature_bounds`，仍聚焦所属零件并显示其包围框。列表按钮提供 `aria-pressed` 状态。
- CAD 定向回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_cad.py::test_feature_bounds_locate_primitive_feature backend/tests/test_cad.py::test_feature_bounds_follow_instance_rotation_and_translation` → **2 passed /5.13s**，确认默认外壳螺柱的特征级位置框比整件精确，并验证旋转/平移实例坐标。`cd frontend && npm run typecheck` 通过；隔离浏览器流程 `cd frontend && npm run test:e2e` → **1 passed /58.5s**；`cd frontend && npm run build` 成功（Vite 1.49s）；`git diff --check` 通过。
- `feature_bounds` 只提供子形状包围框，不含表面选择或三角网格；对 pattern、mirror、boolean、fillet/chamfer 等没有独立中间 shape 的操作会回退到整件范围。未部署、未提交或推送，未修改数据库/项目数据。
- 下一项 P8.1 仍需公开 ARM 接入独立持久数据卷。本次未实现 DN15 三通测试揭示的通道连通性与尺寸自动 B-rep 验收；它是当前最先可独立推进的开发项。

## 2026-10-30：P2.12 通道切除体积连通性首阶段

- 参数化减材特征可用 `channel_group_id` 归为一个通道组。OCCT 在每次切除前计算目标实体与 cutter 的精确交集，累积实际移除体积，再按原生根体和组 Fuse 并统计连通实体数；同版 `geometry.channel_cut_connectivity` 报告 pass/fail/not_checked。pattern/mirror 复制已分组特征时会降为 not_checked，避免报告没有覆盖副本的确定结论。
- 后端真实 CAD/API 回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py backend/tests/test_cad.py` → **69 passed /1 Starlette-httpx deprecation warning /158.27s**。新增反例覆盖两段切除在实体内连通（1个分量/pass）及彼此断开（2个分量/fail）；检查消息明确提示端口与外界的连通性尚未检查。
- `cd frontend && npm test -- --run` → **167 passed /7 files**；`cd frontend && npm run typecheck` 通过；`cd frontend && npm run build` 成功（Vite 1.57s）；`cd frontend && npm run test:e2e` → **1 passed /约1分钟**，包含点击左侧特征并验证选中状态。额外定向运行 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py::test_circular_datum_pattern_repeats_cutting_features` → **1 passed /5.10s**，证明阵列复制后报告为 not_checked。构建仍有既有 Zod 注释位置提示及 Three.js **508.45 kB** chunk 提示；`git diff --check` 通过。
- 通道组仅测量同一实体上本组切除体积的互相连通；没有验证该空腔是否开通到外表面、入口/出口数量、孔径、承口阶梯或长度/位置标准，也不验证密封、压接、耐压和流量。不能据此确认完整 DN15 三通流路或标准尺寸。STEP 回读专项仍待后续完整验收。未部署、提交或推送，无数据库迁移，没有访问正式项目数据。

## 2026-10-30：P2.12 通道对外开口与接口尺寸验收完成

- OCCT 以同根实体的正向材料包络和最终 B-rep 识别端口：切除组与包络边界求交得到开口候选，再沿外法向检测最终实体遮挡；内部盲孔不计为外部端口，后续加料封住的孔口会被排除。CAD 仅在尺寸目标来源特征唯一映射到一个外部开口时测量；两端贯穿的单一 cutter、非圆柱/无法恢复的 B-rep 目标返回 `not_checked`。
- `channel_group_id` 保留切除体连通检查；新增组级 `channel_expected_port_count`（每组一次）和端口级 `channel_port_id`、目标通径、目标承口直径/长度。当前 B-rep 圆柱面给出实际口径与承口轴向长度，采用 `max(0.0001 mm, target × 1e-7)` CAD 数值容差。唯一来源索引为 `feature_id/sketch_id`，所有检查只读取 `geometry.design_version == project.current_version` 的报告。
- 同版制造规则增加 `geometry.channel_external_port_count` 与 `geometry.channel_interface_dimensions`，与 `geometry.channel_cut_connectivity` 分别报告。错配尺寸为 fail；内盲孔、封盖、歧义来源、过期修订和阵列/镜像副本不误报通过。Agent 提示、机械设计技能、参数编辑表单、Pydantic/CAD worker 双层校验、Zod 报告契约和接口文档已更新。Playwright 首次暴露特征专用草图表单漏接通道字段，修复后浏览器流程检查了通道组、端口数/ID、通径和承口字段。
- 真实 OCCT/API 与 STEP 回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py backend/tests/test_cad.py` → **78 passed /1 Starlette-httpx deprecation warning /160.44s**。包含原生实体连通/断开、圆柱双端口、内部盲孔零外口、后续实体盖住一个端口、目标尺寸匹配与失配、一个 cutter 对两个开口的歧义降级、镜像副本降级、错误目标拒绝和旧几何版本不通过；STEP 导出后重读并重新提取两端 Ø4 通道和 Ø6×3 mm 承口，结果一致。
- 定向通道回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch_features.py::test_grouped_channel_cuts_report_exact_removed_volume_connectivity backend/tests/test_sketch_features.py::test_channel_ports_dimensions_and_step_roundtrip_are_version_bound backend/tests/test_sketch_features.py::test_internal_blind_channel_is_not_reported_as_an_external_port backend/tests/test_sketch_features.py::test_channel_port_target_is_not_guessed_for_a_two_ended_cutter backend/tests/test_sketch_features.py::test_channel_port_target_rejects_incomplete_or_invalid_targets backend/tests/test_sketch_features.py::test_mirrored_channel_feature_is_not_reported_as_fully_checked` → **11 passed /1 warning /16.14s**。`cd frontend && npm test -- --run` → **167 passed /7 files**；`npm run build` 成功（Vite 1.63s，内含 TypeScript 检查）；`npm run test:e2e` → **1 passed /57.5s**；`git diff --check` 通过。保留既有 Starlette/httpx、Zod 注释位置及 Three.js **508.45 kB** chunk 提示。
- 限制：只测量解析出的 CAD 名义孔径与承口尺寸，绝不是制造公差或产品标准认证；不能证明端口用途、通流能力、流量、密封、压接、耐压或寿命。对阵列/镜像、非圆柱接口、无法唯一映射的来源和无法重建的边界明确 not_checked。未部署、提交或推送，无数据库迁移，未修改正式项目数据。

## 2026-10-30：P2.12 发布到 ARM

- 提交 `2182a7684ad921a086fdc7c4968747b59abb936a` 已推送至 `origin/main` 并快进部署到 `/home/ubuntu/structure-design`。部署前远端工作树干净；先在 `/home/ubuntu/structure-design-backups/pre-p2.12-20261030-83fa8ea` 备份项目数据，`project_backup.py verify` 验证 **80 个文件**。
- 服务器 `make build` 成功，systemd `structure-design.service` 为 active。服务重启后第一次立即探测早于 3017 端口就绪而失败；等待重试后本机 health 和 auth-status 均成功，公网 `https://arm.grandy.fun:8096/` 及 `/api/v1/health` 返回 HTTP 200，health `status=ok`、`production_validated=false`，`setup_required=false`。
- 备份库和现库 SQLite `integrity_check=ok`，所有表记录数一致：3 个项目、53 个版本、31 个设计任务；未做 schema 迁移。只验证服务健康、管理员状态和静态首页，没有在生产项目中运行 Agent/CAD 工作流。
- 远端构建有既有 Zod 注释位置和 Three.js **508.45 kB** chunk 提醒。P8.1 独立持久数据卷仍未接入，数据目录当前仍与系统盘同卷；生产数据故障隔离/独立卷恢复能力尚未验收。

## 2026-10-30：ARM 浏览器特征高亮复核与修复

- 刷新 ARM 标签页后选中“支管外形拉伸”，当时的 v19 快照 `geometry.feature_bounds` 为空；旧前端因此把融合根体当成整件选中，新前端则没有可用的局部范围。经普通“重算”保存一个 **v20**：操作记录为一次重算写入，13 个特征及全部参数不变，OCCT 几何仍为一个实体。此重算更新项目版本号，但没有修改设计特征。
- v20 CAD 报告含 **12 条 feature_bounds**；`branch_tube_solid` 范围为 X=[−8,8]、Y=[−39,0]、Z=[−8,8] mm。ARM 浏览器确认支管特征只将支管管段局部染橙、承口与主管保持灰色；`main_tube_solid` 根特征只高亮主管；项目结构中的 `instance:main_tube_solid` 则整件高亮。切换同一根特征与实例时，场景均能刷新。
- 代码提交 `fbad0f3`、`836b4b4`、`009d74d` 已推送部署。最终本地 `cd frontend && npm test -- --run` → **169 passed /8 files**；`npm run build` 成功（内含 TypeScript 检查）；`npm run test:e2e` → **1 passed /57.5s**；`git diff --check` 通过。ARM `make build` 成功、systemd active，本机 health 为 `ok`、`production_validated=false`。最后一次部署前备份 `/home/ubuntu/structure-design-backups/pre-root-feature-highlight-20261030-836b4b4` 校验 **82 个文件**；服务版本切换未触碰项目数据。
- 视口按 CAD 特征 AABB 筛最终网格三角面质心并叠加颜色；这不是逐面 B-rep 特征归属，边界重叠时可能包含邻近表面。Boolean 等没有独立几何范围的复合操作仍以零件框定位。此次只验证了浏览器选择显示，没有运行新的 Agent 建模流程；`production_validated=false` 保持。
