# AI 驱动的通用机械结构平台：开发计划与接续记录

更新日期：2026-10-30（Asia/Shanghai）。状态以本文件和实际验收证据共同为准。

## 当前接续点

- 本次特征选择高亮、P2.12 与 ARM 浏览器验证（2026-10-30）：`fbad0f3` 去除“任一所属特征都整件染橙”，改为按特征 AABB 筛最终网格局部三角面；`836b4b4` 区分根特征和零件实例；`009d74d` 监听原始选择 ID，修正同一 ID 在“根特征↔实例”切换时 Three.js 场景不刷新的问题。169 项 Vitest、类型检查/生产构建、Playwright **1 passed /57.5s** 通过；`009d74d` 已部署 ARM，构建成功、systemd active、health `ok`。现场浏览器发现旧 v19 快照没有 `feature_bounds`，支管因此无局部高亮；点击工作台“重算”保存了 **v20**，没有修改特征参数。v20 的 `feature_bounds` 有12条，`branch_tube_solid` 范围为 X=[−8,8]、Y=[−39,0]、Z=[−8,8] mm。部署后浏览器验证：支管特征只高亮支管段，主管根特征只高亮主管段，实例选择整件高亮；v20 仍为1个有效制造实体。特征表面显示是基于 AABB 的视觉近似，不是精确特征 B-rep；复合操作没有独立 bounds 时仅显示所属零件框。此前提交 `2182a768` 的 P2.12 通道连通、对外端口数和接口名义尺寸检查仍已部署；完整受影响后端 **78 passed /160.44s**，P2.12 版本 Vitest **167 passed**、Playwright **1 passed /57.5s**。备份 `/home/ubuntu/structure-design-backups/pre-root-feature-highlight-20261030-836b4b4` 校验 **82 文件**，现库与备份 SQLite `integrity_check=ok`、表记录数一致。当前无运行中任务、无数据库迁移；`production_validated=false` 保持。未验证制造公差、完整产品标准符合、流量、密封/压接、耐压或专业制造能力。下一步为 P8.1：公开 ARM 仍缺独立持久数据卷，卷接入前该部署验收阻塞。
- 本次 Agent 工作流优化及 ARM 三通续测（2026-10-29，已部署）：实际运行证明 8 轮预算不足，随后把轮数上限与 16 次工具调用预算对齐；几何失败原有 CAD diagnostics 也会安全、限长地传回 Agent；系统提示补充了 Boolean 融合后原生特征必须保持唯一根体依赖的规则。提交 `38c9e29`、`f39d4af`、`3168fac` 均已推送并部署到 ARM，systemd active，3017 health 为 `ok`、`production_validated=false`。`make build`（38c9e29）成功；后续仅改后端，远端 `py_compile backend/app/agent.py` 通过。完整回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py` → **20 passed**；`git diff --check` 通过。实际远程项目推进至 v19：Boolean Fuse 合为 1 个实体；主管/支管通孔切除；三端外部 OD22.2 凸台、ID16.2×23 mm 阶梯孔及 Ø14.4 流道清肩；v19 OCCT B-rep 有效、1 实体、体积 16831.685 mm³、包络 124.4×73.3×22.2 mm，精确干涉列表为空，`geometry.exact_solid` 通过；STEP v19 导出工具返回成功。详见 `docs/validation.md`。未验证：流道连通性专项、承口/标准尺寸独立测量、LS/HS 图5基准、交汇区局部壁厚、密封/压接/耐压/流量及专业制造能力；STEP 导出调用未返回文件大小或摘要。当前无运行中任务、无数据库迁移；工作区 `.codegraph/` 是未跟踪索引，不纳入提交。下一步可补通道连通性和尺寸的自动几何验收，再继续通用 CAD 计划。
- 本次 CI 定向验证与 ARM 部署（2026-10-29）：`5c899c9` 首轮全量 CI `40840616915` 后端 **515 passed /2 failed**，修复 sweep/loft 工程图参数行并推送 `31a7b0b`；对应后端工程图/STEP 回归通过，浏览器流程在120秒总时限超时，本地同流程通过。Playwright 总时限提高至300秒，`74a3aa7` 的浏览器-only CI `40846004600` **成功 /4m31s**，本地 E2E 1 passed/59.5s。公开 ARM 已快进到 `74a3aa7`，SciPy 1.18.1 已安装，`make build` 成功、systemd active、公网首页/health/auth-status HTTP 200。部署前备份56文件并 verify；当前库与备份 SQLite integrity 均为 ok，3项目/1用户/35版本/24任务一致，全部设计版本快照摘要一致。health `production_validated=false` 保持。详见 `docs/validation.md`。下一步继续 P8.1 独立数据卷接入；ARM 登录浏览器 smoke 未做。
- P2.6（2026-10-29）：空白项目可从无依赖的草图 extrude/revolve/sweep/loft 根特征创建独立制造零件，后续通用特征在该零件内融合/切除；项目树、零件定义/实例同步、真实 OCCT 与 STEP 保存、草图 XY/XZ/YZ 前端入口及 Agent 组合建模规则已接通。主管、支管和两路切孔的真实 CAD→STEP 回归通过。单根限制已由下方 P2.7 扩展；流道连通性检查和制造级压接接口校验仍不在该项范围内。
- 本次 P2.7（2026-10-29）：同项目支持多个独立参数化根体和一个现有 shell；特征通过直接依赖一个根体明确归属，跨体依赖/目标会在领域模型与 CAD worker 两层拒绝。各根独立增量重算、同步 PartDefinition/PartInstance、允许重复实例并合并为真实多实体 STEP。前端支持选择现有零件或新建独立零件，Agent 规则已更新。定向后端 72 passed、前端 160 passed、Playwright 1 passed；生产构建成功。未部署 ARM。详见 `docs/validation.md`。
- 本次 P2.8（2026-10-29）：工作台新增独立草图编辑器，支持 XY/XZ/YZ 平面、全局原点、直线/圆弧/圆新增编辑删除、构造几何、当前 schema 的约束增删改；变更经前端 schema 校验后暂存，顶栏统一 CAS 保存，真实 CAD 报告显示状态/自由度/诊断。浏览器通过新建、修改、删除实体和约束及多次真实重算；欠约束可保存、矛盾约束仍由后端拒绝。`test_sketch.py` 4 passed、Vitest 163 passed、Playwright 1 passed/35.5s、生产构建通过。未部署 ARM。详见 `docs/validation.md`。
- 本次 GitHub CI 故障修复（2026-10-29）：连续失败的运行都卡在两个 SQLite 未知版本测试；结构版本已升至6，但测试仍把6当未来版本。测试现在以 DATABASE_VERSION+1 生成未知版本，当前版本检查改为引用 DATABASE_VERSION。提交 3e3a768、43767bf 已推送；本地相关 6 项测试通过，完整 GitHub CI 运行 40813012994 已完成且成功。未修改 CI workflow。
- 本次 P2.9（2026-10-29）：草图可绑定任意零件局部平面 Datum；视口唯一平面 B-rep 面可建立来源绑定 Datum，用于局部平面 cut/hole；圆角/倒角新增单条当前 B-rep 边目标，服务端校验零件/修订，重建按指纹唯一找回，失效则原子失败并保留上一版。定向后端 **15 passed**、Vitest **167 passed**、Playwright **1 passed /39.9s**、类型检查/生产构建通过。未部署 ARM。详见 `docs/validation.md`。
- 本次 P2.10（2026-10-29）：新增原生参数化根体间显式 Fuse/Common/Cut/Split；普通布尔运算更新目标并消耗工具，Split 创建稳定 ID 的独立零件定义/实例。领域层与 CAD worker 同时校验来源、依赖、拆分顺序、工具体/实例状态；拆分件可各自删除/恢复实例，不会在重算时复活。相关后端 **95 passed**、布尔定向 **7 passed**、Vitest **167 passed**、Playwright **1 passed /45.6s**、类型检查和生产构建通过。未部署、提交或推送。详见 `docs/validation.md`。
- 当前接续（2026-10-29）：用户提出的通用 CAD 路线已写入并完成 P2.8→P2.9→P2.10→P2.11→P5.5，逐项实现与验收后勾选；本轮从实际工作树复核后，组合后端回归 `sh scripts/test-backend.sh -q --tb=short backend/tests/test_sketch.py backend/tests/test_sketch_features.py backend/tests/test_cad.py backend/tests/test_assembly.py backend/tests/test_requirements.py` → **111 passed /286.91s**，Vitest167通过、Playwright1通过/56.4s、构建成功，P1.7/P1.8隔离管理回归另9 passed。 修改入口：草图/局部基准/拓扑引用/布尔和通用特征位于 `backend/app/domain.py`、`cad.py`、`service.py` 及 `frontend/src/App.tsx`/`schema.ts`/`store.ts`；装配配合位于 `backend/app/assembly_mates.py`；对应测试、契约、技能和完整限制见下方及 `docs/validation.md`。 未运行真实 Chrono 子进程；未部署、提交或推送。无运行中任务。目标路线无未完成项；仅 P8.1 Linux部署仍缺公开 ARM 独立持久卷。下一条动作：取得并确认独立卷后完成 P8.1 备份/恢复及无显示器运行验证。
- 本次 ARM 端到端验收与网页手册（2026-10-29）：生产工作台新建演示外壳，远程模型生成 v2；首次报告发现尺寸超出项目约束，调整演示约束并保存 v3 后，同版检查为 **25 通过、0 需修改、8 未验证**，操作日志确认下载 STEP v3。演示项目已归档，既有项目未改。项目/用户管理在仅绑定 `127.0.0.1:43018` 的临时 `DESIGN_DATA_DIR` 中验证：创建用户/项目、viewer→editor、归档隐藏/恢复、密码重置撤销旧会话、删除普通用户/项目；测试数据、测试服务和 SSH 隧道已清理。网页手册为 `/manual.html`，含10张现场截图；顶部提供入口。代码 commit `f1513a3` 已部署，ARM `make build` 成功（5.06s）、服务 active，手册/截图/health/auth/status 返回200，`production_validated=false` 未变。验收详见 `docs/validation.md`。
- 本次用户管理增强（2026-10-29）：管理员用户页新增密码重置与普通账户删除；密码重置保留当前管理员会话并撤销目标账户其它会话。删除阻止管理员、项目所有者及有运行中任务/分析的账户，明确提示会移除该用户的成员权限、任务/对话和分析记录，同时清理附件及分析场文件；操作审计中的历史署名保留。项目成员入口改为项目作用域的账户选择框，支持添加及更改现有成员角色。无数据库结构变化；本地构建/语法检查通过，API/浏览器验收尚未运行，待部署 ARM。
- 本次 ARM 用户管理部署（2026-10-29）：提交 `4b44ede` 已推送并部署。迁移/删除能力启用前另存并验证 `/home/ubuntu/structure-design-backups/pre-user-controls-20261029-4b44ede`（56文件，0700）；远端构建成功，服务 active，HTTPS 首页/health/auth/status 返回200，新 bundle 含重置密码、删除用户和项目用户选择入口。未在生产执行账户重置/删除；SQLite仍为结构6，表计数和版本快照与部署前备份一致，`integrity_check=ok`。无自动/API/浏览器功能验收，P1.8 保持未勾选；P8.1 独立卷阻塞仍在。
- 最新接续（2026-10-28）：编辑器现用手动保存：参数/特征/草图/装配/工艺/基准与关节/图纸标注先暂存，顶部“保存版本”用一次 `apply_design_changes` 统一校验并提交一个修订，几何编辑最多真实 CAD 重算一次。失败保留草稿；版本冲突会加载最新项目并保留草稿，提示先放弃再按新基准重做。待保存期间禁用导出、分析、候选搜索和结构检查。AI 持久任务按通过验证的写入步骤提交；导入、历史恢复和候选应用仍是明确事务。P7.6 已完成并勾选：唯一当前修订 B-rep 面/边可保存为图纸位置标注；PDF 仅在同版 STEP 唯一匹配时显示参考坐标引线；元数据修订会重签引用，几何变化后保留旧修订来源索引并需重选，历史版本保持原目标。
- 本次项目管理功能（2026-10-29）：已实现独立项目管理页（成员权限、归档/恢复、永久删除确认）和管理员独立用户管理页；归档项目从工作区隐藏并禁止写入，任务/分析运行期间拒绝归档/删除，删除同时清理版本、候选、操作、成员、任务、分析和受限工件。SQLite 结构升至6，备份工具接受结构5迁移。`npm run build` 成功（1.48s）；后端 `py_compile` 和 `git diff --check` 通过。详见下条 ARM 部署。API/浏览器功能验收与自动测试尚未运行，因此 P1.7 保持未勾选；P8.1 独立卷阻塞仍在。
- 本次 ARM 项目管理部署（2026-10-29）：提交 `29483a9` 已推送并部署到 `/home/ubuntu/structure-design`。迁移前备份 `/home/ubuntu/structure-design-backups/pre-p1.7-20261029-29483a9` 校验 **56 个文件**、目录 `0700`；远端 `make build` 成功（4.71s），systemd 重启后 active。数据库从结构5迁至6，项目/版本/操作/账号/成员/任务/分析等原有表计数一致，所有版本快照逐项摘要一致，SQLite `integrity_check=ok`，归档数为0。公网 HTTPS 首页、health、auth/status 返回200，新 JS bundle 含项目管理和用户管理入口；未归档/删除生产项目，`production_validated=false` 保持。没有运行端到端测试或浏览器功能操作；P1.7 仍待集成验收。
- 本次 ARM 模型不可见修复（2026-10-29）：公开服务项目 v20 的 B-rep 有效，2 个制造实体网格完整；空白是 `Viewport` 懒加载外层 `.viewport-lazy-frame` 未建立 flex 布局，内层画布高度为0。CSS 改为纵向 flex 后以 `413d692` 部署；ARM 生产构建成功，重载登录浏览器确认 canvas 从1108×0恢复为1108×480，壳体/盖板/PCB 可见，控制台无错误，模型数据与版本未修改。CI `40797640238` 全通过（468 backend、0 skip、19 solver、160 frontend、build、Playwright）；代码及后续验证记录见 `docs/validation.md`。
- 仍未完成：P1.7/P1.8 还缺活动任务保护与工件清理边界验收；P8.1 仍未通过最终验收，health 继续返回 `production_validated=false`。x86_64 测试机锁定求解器、静力 API、隔离库备份恢复和独立卷均有实测；本次按用户授权重建 `/dev/sda2` ext4 并挂回原路径，服务 active，但其测试库已清空、`setup_required=true`，回滚归档放在根卷 evidence；`/dev/sda3` 未改动。P8.2 五个真实 Chrono 任务、双槽、取消/超时/崩溃、断线/重启与防重复证据齐全，已验收。P8.3 Actions `40650699680`（GD&T PDF无跳过）、`40676018486` 和 `40797640238` 均成功：468 backend passed/0 skipped、19 solver、160 frontend、生产构建、Playwright 1 passed；已验收。P8.4 同版四工艺/机构/静力交付与 1/2/5 个综合项目资源曲线已完成，已验收；模型结果仍如实包含 `molding.direct_pull=fail`、轨迹 `near` 和未验证项，不构成产品工程合格。公开 Ubuntu ARM64 已使用124包SHA-256锁安装隔离求解器前缀，并从 Chrono 10.0.0 官方 tag 为 Neoverse-N1 编译 PyChrono；当前代码在 ARM64 与 x86_64 锁定 runtime 的动力、机构、静力基线均通过。公开正式服务已接入 Neoverse-N1 锁定 runtime，并以实际服务用户环境完成隔离动力/静力 API 验证；其现有项目库已完成私有备份、校验和新目录恢复，备份与正式库均在根卷。仍缺独立数据卷，因此 P8.1 保持未验收。入口/React/Zod初始 JS 共564.05 kB / gzip约164.91 kB，Three.js chunk 508.45 kB 延迟加载。B-rep 六位小数指纹仍仅在当前修订内有效。
- 本次 Chrono 部署与验证（2026-10-28）：Debian 12 x86_64 测试主机按 Linux-64 锁安装 PyChrono 10.0.0 `py312h98ab86c_0`；力/力矩、四连杆、曲柄滑块、过约束与奇异机构基线通过。隔离 `TestClient` 项目用真实 `run_chrono` 子进程完成版本绑定和结果持久化。后端 systemd 服务已启用，监听 `127.0.0.1:3017`；测试数据目录为0700。详细结果见 `docs/validation.md`；此项不代表 P8.1 或完整 P8 验收通过。
- 本次前端部署与管理员验证（2026-10-28）：同一 systemd 服务通过 host-only `deploy_app.py` 从 `frontend/dist` 提供 UI，API 使用同源 `/api/v1`。前端生产构建成功；资源和 health 返回200；新建 `admin` 管理员后，在浏览器登录并加载工作台，控制台无错误。未创建项目或其他测试数据，管理员凭据只回报给用户、不写入仓库。
- 本次 P8 验证（2026-10-28）：含 `poppler-utils` 的 GitHub Actions `40650699680` 全部成功，P8.3 验收完成；P8.2 任务可靠性和 P8.4 综合项目 1/2/5 并发资源曲线已验收。用户授权后将 x86_64 测试机 `/dev/sda2` 重新格式化并挂载，旧测试库已外置归档；新库等待管理员初始化。公开 ARM64 的锁定 Chrono/Gmsh/CalculiX runtime 已接入 systemd；实际 `ubuntu` 环境隔离动力/静力 API、field 下载、HTTPS health 和来源白名单复验通过。独立数据卷仍缺，P8.1 未验收。详情见 `docs/validation.md`。
- 本次 P8.1 接续（2026-10-28）：提交 `3285b18` 含 ARM64 manifest 校验与124包SHA-256锁；`python3 -m unittest discover -s scripts/solvers -p 'test_baselines.py' -q` **19 passed**，py_compile、`git diff --check` 通过；Actions `40676018486` 的468 backend/0 skipped、19 solver、160 frontend、构建和Playwright全通过；公开 Ubuntu `make build` 成功。正式 systemd drop-in `solver-runtime.conf` 已接入锁定runtime；实际服务用户的隔离API与数据备份/恢复通过。无运行任务；唯一阻塞为公开机没有独立数据卷。下一步接入专用持久卷并在其上验证备份恢复，P8.1 未验收前保持 `production_validated=false`。
- 完整 `make test build` → **466 backend passed /1 Starlette-httpx 弃用提醒 /888.44s、18 solver baseline passed、160 frontend passed /6 files**；构建成功（1.47s）：入口 JS **566.36 kB /gzip 164.93 kB**，延迟加载视口 chunk **524.86 kB /gzip 134.60 kB**，CSS **42.29 kB /gzip 9.81 kB**。Rollup 仍提示两个 JS chunk >500 kB。
- 修改入口：`backend/app/domain.py`/`service.py` 的标注契约、唯一引用验证和元数据修订重签；`backend/app/drawing.py` 的 STEP 指纹唯一映射与 PDF 坐标引线；`frontend/src/schema.ts`、`Viewport.tsx`、`App.tsx` 的选取及暂存入口；`api.ts`/`store.ts` 的手动保存和冲突保护。README、架构、契约、验收矩阵和验证记录同步更新。B-rep PDF 页已用 Poppler 100 dpi 渲染检查。
- 运行/环境：P7.6 已部署到 Ubuntu；浏览器验收使用临时隔离 `DESIGN_DATA_DIR`，完成 B-rep 面/边点击、标注暂存/保存与 PDF 导出后清理测试项目；`.local-data/` 未访问或修改。Chrono 与前端测试部署在独立 Debian x86_64 主机，systemd 仅监听 loopback；其 `/dev/sda2` 已重新格式化为 ext4 并挂载到私有数据卷，服务 active、health 200；数据库为空且 `setup_required=true`，管理员需重新初始化。回滚归档在该机 `/var/lib/structure-design-chrono-test/evidence/data-volume-pre-wipe-20261028.tar.gz`。公开 Ubuntu 上的既有服务与管理员未改。`production_validated=false` 保持。
- 下一条可直接执行动作：为公开 Ubuntu ARM64 主机接入专用持久数据卷；挂载前确认设备与文件系统，完成私有权限和该卷上的备份/恢复，再审计 P8.1 全部条件。代码已推送 `3285b18`，CI 与 runtime/API 均通过。P8.1 未验收前不把 health 的 `production_validated` 改为 true。

- 本次文件附件解析（2026-10-27）：设计助手支持 multipart 上传常见参数文档和图片；后端提取 PDF/Word/PowerPoint/Excel/CSV/JSON/YAML/XML/TXT/Markdown/HTML 文本并保留页/表格/单元格等来源，图片作为视觉输入传给配置的远程模型。请求体、文件数/大小、图片像素和 Office 压缩包均有限制；附件按不可信资料处理，临时文件在持久任务暂停时保留、终态清理。扫描 PDF OCR 和旧版 Office 格式未支持，STEP 继续使用专用导入接口。
- 本次验证：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py backend/tests/test_attachments.py backend/tests/test_tasks.py` → **30 passed /1 Starlette-httpx 弃用提醒**；`cd frontend && npm test -- --run` → **154 passed /6 files**；`cd frontend && npm run build` 成功（保留既有 Zod 注释和 >500 kB chunk 提醒）；`git diff --check` 通过。未运行完整 `make test`。
- 修改入口：`backend/app/attachments.py` 解析/限额/私有附件包，`backend/app/main.py` multipart API，`backend/app/agent.py` 模型消息，`backend/app/service.py` 持久任务清理，前端聊天上传入口及 store，相关测试和 README/架构/契约文档。无运行中的任务；测试通过隔离目录运行，未访问 `.local-data/`。
- 远端部署：Ubuntu `/home/ubuntu/structure-design` 已更新至 `3d98f67`；依赖安装成功，`make build` 成功（4.86s），`structure-design.service` 为 active。本机与公网 `/api/v1/health` 均返回200，公网 bundle 确认包含附件入口，远端 CSV 解析冒烟通过，工作树干净。
- 尚未完成/下一步：附件 P3.5 已部署；扫描 PDF OCR、旧版 `.doc/.xls/.ppt` 仍不支持，完整 `make test` 未运行，也未向真实模型端点发送附件。产品主线继续 P7.6 通用 B-rep 面/边定位与真实 CAD/历史版本回归；`production_validated=false` 保持。
- 本次通用设计能力移植（2026-10-27）：新增 `skills/mechanical-product-design/SKILL.md`，将用途/装配优先、避免无依据添加零件、按用户指定连接结构选型和如实报告验证边界的指导注入所有模型 Agent 系统提示；不扩展工具权限。新建项目的前端与 API 默认改为空白机械结构，电子设备外壳仍可显式选择。
- 远端模型复核：移除不适用于收纳箱的螺丝柱/定位销并增加卡扣结构，当前真实 CAD 精确实体有效；同版检查为 **9 通过、2 需修改、6 未验证**，四项卡扣几何检查通过。注塑直抽/侧抽各有一项失败，保持力、挠度、装配力和循环寿命仍未验证。未导出 STEP，未做实物或专业模具验证。模型和项目数据只留在远端应用。
- 本次验证：`sh scripts/test-backend.sh -q --tb=short backend/tests/test_api.py::test_new_projects_default_to_blank backend/tests/test_api.py::test_local_session_rejects_foreign_origins_and_unauthorized_mutation backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service` → **3 passed /1 Starlette-httpx 弃用提醒**；`cd frontend && npm test -- --run` → **153 passed /6 files**；`cd frontend && npm run build` → 成功；最终 `git diff --check` 通过。未运行完整 `make test`，未部署本轮代码。
- 修改入口：`skills/mechanical-product-design/`、`backend/app/agent.py`、`backend/app/main.py`、默认模板 API 回归和显式 enclosure 测试夹具、前端新建项目默认与空状态、架构/契约/验证文档。无运行中的任务；无外部环境阻塞；未部署远端服务。
- 尚未完成/下一步：继续 P7.6 通用 B-rep 面/边定位与真实 CAD/历史版本回归。P8.1 `production_validated=false` 不变；本轮通用 Agent 指导仅本地工作树生效，远端服务需后续部署才会采用。
- 本次服务器更新（2026-10-27）：Ubuntu `/home/ubuntu/structure-design` 快进到 `0da2f86`；远端 `make build` 成功（4.86s），`structure-design.service` 重启后 active。3017 与公网 HTTPS health 均返回200；公网新 JS bundle `index-BJQHLUzv.js` 包含一键 AI 修复按钮。远端工作树干净，项目数据未改；未触发真实 AI 修复设计任务，`production_validated=false` 保持。
- 本次 UI 改动（2026-10-27）：检查报告新增“AI 修复需修改项”按钮，将当前版本与失败项数量交给现有持久 Agent 任务，失败规则由服务端同版重检；模型仍遵守最多3次修复，缺必要信息时停止并说明。viewer、正在执行任务或忙碌时不可启动；人工接管项目通过已有恢复标志继续。
- 本次验证：`cd frontend && npm test -- --run` → **153 passed /6 files**；`npm run build` → TypeScript/Vite成功（1.48s，JS 1,073.40 kB / gzip 293.81 kB）；`git diff --check`通过。构建保留现有依赖注释提示与 >500 kB chunk 提醒；未运行完整 `make test` 或触发真实模型修复任务。
- 修改入口：`frontend/src/App.tsx` 检查报告按钮调用现有 `state.agent`，`frontend/src/styles.css` 按钮样式。未改服务端规则或跳过既有任务权限/修订检查；无运行中任务。
- 尚未完成/下一步：尚未通过真实在线模型在带失败项的项目上执行端到端修复验收；P7.6 通用 B-rep 面/边定位仍需真实 CAD/历史版本回归。
- 本次 UI 改动（2026-10-27）：检查报告的“通过 / 需修改 / 未验证”计数现在可点击筛选，重复点击或“显示全部”可清除筛选；切换项目会重置。摘要计数保持完整报告总数。
- 本次验证：`cd frontend && npm test -- --run` → **153 passed /6 files**；`npm run build` → TypeScript/Vite成功（1.50s，JS 1,072.42 kB / gzip 293.38 kB）；`git diff --check`通过。保留现有 Zod 注释提示和 >500 kB chunk 提醒；未跑后端全量测试或浏览器手动交互。
- 修改入口：`frontend/src/App.tsx` 添加按检查状态筛选及全部复位，`frontend/src/styles.css` 将三个计数做为可操作的筛选控件。没有改变检查结果或后端规则。
- 尚未完成/下一步：P7.6 通用 B-rep 面/边定位仍需真实 CAD/历史回归；本轮筛选交互尚未手动浏览器验收。
- 本次服务器更新（2026-10-27）：Ubuntu `/home/ubuntu/structure-design` 从 `0b9d64e` fast-forward 到 `212e859`；远端 `make build` 成功（4.72s），`structure-design.service` 重启后为 active。127.0.0.1:3017 与 `https://arm.grandy.fun:8096` health 均返回 200；公网首页引用新 JS bundle `index-CSPeDPxt.js`，资源包含聊天区拖动控件。远端工作树干净，项目数据未修改；`production_validated=false` 仍保持。
- 本次 UI 改动（2026-10-27）：聊天/日志 dock 顶部增加水平拖动分隔条；鼠标和触控可调高度，聚焦后支持上下方向键及 Home/End。桌面调整保留视口最小高度，窄屏按视口高度限幅，浏览器尺寸变化时会重新夹定。设置只保存在当前页面状态，刷新后恢复响应式默认高度。
- 本次验证：`cd frontend && npm test -- --run` → **153 passed /6 files**；本地 `npm run build` 成功（1.48s，JS 1,071.42 kB / gzip 293.15 kB）；远端构建 4.72s；`git diff --check`通过。构建保留 Zod 注释提示和 >500 kB chunk 提醒；未做浏览器手动拖动验收。
- 修改入口：`frontend/src/App.tsx` 的 dock 分隔条、指针/键盘调整与窗口重置，`frontend/src/styles.css` 的响应式 grid 行高及拖动手柄。未改后端或项目数据；无运行中任务。
- 尚未完成/下一步：通用 B-rep 面/边定位与真实 CAD/历史版本回归仍是 P7.6 下一项；聊天区高度偏好刷新后不保留。P8.1 的生产验证状态仍未达成。
- 本次代码修复（2026-10-27）：测试对话暴露出 AI 工具目录永久隐藏 `delete_feature`，因此无法落实用户之前明确提出的“不要电池”；同侧矩形开口也缺少相交检查。现在仅对用户对话中明确排除、且按特征 ID/名称匹配的组件开放删除，服务端再次校验；其它特征仍不能由 AI 删除。新增同侧开口正面积重叠规则，边界相接不算重叠。
- 本次验证：定向后端回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pytest-agent-deletion-overlap-final-real-cad-20261027 backend/tests/test_domain_service.py::test_ai_component_deletion_requires_explicit_current_user_intent backend/tests/test_domain_service.py::test_opening_overlap_rule_checks_same_side_positive_area_only backend/tests/test_domain_service.py::test_delete_requires_confirmation_and_ai_cannot_supply_it backend/tests/test_api.py::test_provider_can_remove_only_component_explicitly_excluded_in_chat backend/tests/test_requirements.py::test_capability_read_lists_only_current_tools_and_features backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service backend/tests/test_requirements.py::test_explicit_ai_component_removal_rebuilds_valid_step` → **7 passed /1 warning**；包含真实 CadQuery/OCP 批量删除重算和 STEP 回读；`git diff --check`通过。未跑完整 `make test` 或真实模型端点。
- 修改入口：`backend/app/agent.py` 的用户意图识别及动态删除 schema，`backend/app/service.py` 的组件类型/授权校验和批量调用传播，`backend/app/rules.py` 的 `opening.overlap`，以及相应后端回归、契约与验证记录。未改测试对话关联的模型项目、远端项目库或 `.local-data/`；没有运行中的任务。
- 尚未完成/下一步：P7.6 仍需实现带版本绑定的通用 B-rep 面/边定位并补真实 CAD/历史回归。P3.4 已验收、没有环境阻塞；显式删除意图目前只匹配用户对话中的组件 ID/名称，不支持未配置别名的同义词。产品主线直接动作仍是继续 P7.6。
- 上一项真实外壳创建（2026-10-27）：通过远端 API 新建了独立项目，使用内置参数化外壳模板和真实 CAD worker；已保存 v1，几何成功且 B-rep 有效，STEP 导出通过头部/实体检查（2 个实体）。未覆盖或改写已有项目；项目标识和专有几何不进入代码仓库。远端 systemd 服务仍 active。
- 前次动作之后的交接：在应用项目列表中打开刚创建的外壳，确认未定材料/防护等级/连接方式后再按需要追加特征；开发主线继续 P7.6 通用 B-rep 面/边定位。
- 最新部署接续（2026-10-27）：提交 `a590ceb` 将 Zod 升到 4.6.7，并为 `STRUCTURE_ALLOWED_ORIGINS` 增加精确 HTTPS Origin/Host 白名单；Ubuntu 24.04 ARM64 已拉取并构建。systemd drop-in `/etc/systemd/system/structure-design.service.d/remote-access.conf` 仅允许 `https://arm.grandy.fun:8096`，应用仍只绑定 `127.0.0.1:3017`。公网首页与 health 返回200；配置来源返回200，未配置来源返回403。最后复查 `/api/v1/auth/status` 为 `setup_required=false`，首次管理员初始化已完成。P8.1 仍未验收，health 保持 `production_validated=false`。
- 当前验证：前端 `npm test` **153 passed /6 files**；`npm run build` TypeScript/Vite通过（1.54s，JS 1,069.26 kB /gzip292.22 kB）；后端 Host/Origin 及 HTTPS 配置边界 **3 passed /1 warning**；`npm audit --omit=dev` **0 vulnerabilities**。远端 `npm ci`、`make build`（4.85s）成功；外部 HTTPS 反代 smoke 通过。P3.4 实际模型两轮变更让真实 CAD 从 v1→v2→v3，25项检查通过、8项保持 not_checked；第二轮无效工具参数被模型纠正后成功提交，临时目录已清理。全量后端/求解器套件未运行；完整 npm 安装摘要仍报告 1 moderate、2 critical（被 `--omit=dev` 排除）。
- 本次修改入口：`frontend/package.json`/lock 与 `schema.ts` 的 Zod 4 迁移，`backend/app/main.py`/`backend/tests/test_api.py` 的来源白名单及回归；运行配置位于上述 systemd drop-in。远端 service active，应用代码为 `a590ceb`，仓库已同步 `origin/main`；项目数据目录仍为 `/home/ubuntu/structure-design-data`（0700）。管理员配置的 `gpt-6-luna` 端点已通过真实模型调用验收；API key 未回显。
- 下一条开发动作：继续 P7.6，设计带版本绑定的 B-rep 面/边标识与通用位置标注，不将网格三角序号当作稳定拓扑引用。管理员初始化及 P3.4 实际模型验收均已完成。
- 首次部署快照（2026-10-27，后由上列配置扩展）：Ubuntu 24.04 ARM64 从 `origin/main` 拉取 `701c6605eebe1e7e020a61e4a7e1b0f4bdaaa496` 并部署到 loopback；当时尚无公网 Origin allowlist，Zod 高危项待修复。systemd `structure-design.service` 与独立 0700 数据目录首次建立；旧验证细节见下方 `validation.md` 部署记录。
- 最新接续（2026-10-27）：P7.5 当前 JSON 导入与 BOM 已完成并勾选。P7.6 已交付网格预览剖切封口、完整设计输入历史差异、0.125 mm 实例定位回归及跨格式修订证据；仍未完成通用 B-rep 面/边定位，该目标在 [工程图验收矩阵](drawing-acceptance.md) 明确归入 P7.6，因此本项保持 `[ ]`。临时预览使用独立 `/tmp` 数据库，已关闭并清理；实际 `.local-data/` 未访问或修改。
- 实际验证：P7.5 最近完整 `make test` **447后端 passed /1 warning、18求解器基线 OK、149前端 passed /5 files**。本次 P7.6 前端 `npm test` **153 passed /6 files /571ms**；`make build` TypeScript/Vite成功（1.42s，JS 1,025.79 kB / gzip 276.45 kB，>500 kB chunk 提醒）；定向后端 `test_instances_use_local_pose_and_rebuild_versioned_assembly` 与 `test_four_manufacturing_processes_share_one_step_assembly_and_revision` **2 passed /1 warning /100.70s**；`git diff --check`通过。未在本次前端改动后重跑完整 `make test`。
- 修改入口：产品改动为 `frontend/src/section-cap.ts`/`Viewport.tsx`、`frontend/src/compare.ts`/`schema.ts`、`frontend/src/App.tsx`、前端测试/fixture、`backend/tests/test_assembly.py` 及 README/架构/契约；远端部署入口为 `/home/ubuntu/structure-design-deploy/deploy_app.py` 和 systemd `structure-design.service`。剖切封口仅由显示网格生成；开口或非流形交线不封口、不写入精确 B-rep 或导出。尺寸标注继续由已验收的 P7.4 提供。远端服务运行中，无本地测试/构建或模型任务。P3.4 仍需管理员配置真实模型端点，不阻塞 P7.6。
- 下一条可直接执行动作：为 PDF/视口设计一个带版本绑定的 B-rep 面/边选择标识，再将它接到一般位置标注；不能把网格三角形序号当作稳定拓扑引用。补齐该项真实 CAD 重建、历史版本与导出回归后再验收 P7.6。

以下接续记录按原文保留；最新状态以以上四项和任务清单为准。

- 本次接续（2026-10-27）：继续完成 XZ/YZ STEP 共面边界两项真实几何验收。相邻不同矩形 profile 共用的内部平壁在布尔切削后从有效单实体 STEP 消失，两个切深和共边长共4项保守退回索引；另一例中多 wire 的5条边矩形被 STEP 合并回4条，切深与未分段 `edge-0` 长度唯一映射，被合并掉的两个3 mm半边长度留索引。另保留 XZ/YZ 多 wire 方向角来源索引的契约边界测试；无生产映射/API/schema 改动。按用户要求，删除 `.artifacts/pdf-qa/` 中修改日期早于2026-10-27的315个目录和189个散落文件，并清除840个 `__pycache__`、`.pytest_cache`、Vite缓存及 `frontend/dist`；中断完整模块后又删除其再生成的 `.pytest_cache` 和215个 `__pycache__`。保留当日 QA 证据、历史验证记录和 `.local-data/`。早期验证结果与 hash 保留，但被清理的旧 QA 文件路径已不可用。
- 验证：共用直壁回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-shared-planar-wall-final-step-20261027 backend/tests/test_drawing.py::test_non_xy_profiles_sharing_a_step_line_wall_stay_source_only` → **2 passed /1 warning /4.82s**；共线分段回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-nonxy-multiwire-collinear-wall-merge-final-20261027 backend/tests/test_drawing.py::test_non_xy_multiwire_cut_and_entity_lengths_map_after_step_merges_collinear_edges` → **2 passed /1 warning /7.92s**。PDF 索引页（共壁第6页、共线合并第7页）经 `pdftotext` 和 Poppler 115 dpi目检。共壁 PDF/STEP SHA 已记入下方验证章节；共线合并 PDF/STEP SHA-256：XZ `df6b1e7df8d4d2ab44566fa2bde811cc0979b83f3adce4d465051d40570ddf30` / `a58d02af4d6d4016d63f1b6fdfeaa6dd414bc4ca640ea425dbe782f3586454b8`，YZ `51aa0ad3eb203ba26c485788666afcd359e5d942f8a16fbc6bccb975ce031193` / `99b76c777d61c33f7b12dcfb8530a718752fa16b3f07f1763aad8b1ec49eb234`。
- 尚未完成/下一步：P7.4 保持 `[ ]`；新会话先重跑完整工程图模块，再继续覆盖其它最终 STEP 壁合并/歧义情形及受支持尺寸的来源索引回退。完整模块命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-after-nonxy-wall-cleanup-20261027 backend/tests/test_drawing.py` 被用户要求中断；pytest 报 **99 passed /1 warning /262.85s 后 KeyboardInterrupt**，模块未完成，不能当作全绿。相关入口 `backend/app/drawing.py::_sketch_multiwire_cut_faces`、`_duplicate_profile_feature`、`_step_dimension_annotations`。本次无运行任务，`.local-data/` 未改，`git diff --check` 通过；磁盘可用17 GiB。完整 `test_step_import.py`、`make test`、`make build` 未运行。P3.4 真实模型端点仍待管理员配置，不阻塞 P7.4。
- 前次接续（2026-10-27，本轮扩展前状态）：P7.4 新增 XZ/YZ 单圆 CNC `cut`/`hole` 投影：深度 `feature.length` 与圆半径约束只在完整 STEP 圆柱壁唯一匹配时出图；XZ 实例绕 Z 轴 30°、YZ 未旋转，以及 `cut`/`hole` 四组合均通过，弧加弦仍只留索引。定向 API/真实 STEP 测试 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-step-import-nonxy-local-axes-regression-20261027 backend/tests/test_step_import.py` → **15 passed /1 Starlette-httpx 弃用提醒 /128.61s**；完整工程图模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-local-axes-regression-20261027 backend/tests/test_drawing.py` → **72 passed /1 warning /216.86s**。XZ/YZ PDF 第3页深度、第4页 R2、第7页来源索引已渲染目检。`git diff --check`通过，测试库隔离、`.local-data/`未改，无运行任务；全量 `make test`/`make build` 最近一次在本次生产改动前通过，本次未重跑。P7.4 仍 `[ ]`，接下来继续其它局部投影与 PDF 交付边界；P3.4 真实模型端点仍待配置且不阻塞。
- 本次接续（2026-10-27）：本工作区全量 `make test` 已通过：后端 **347 passed /1 Starlette-httpx 弃用提醒 /514.41s**，solver 基线 **18 passed**，前端 **142 passed /5 files**；随后 `make build` 成功，TypeScript 检查和 Vite 生产构建通过（1.01 MB 未压缩 JS chunk 触发 >500 KB 体积提醒）。测试数据库按脚本隔离，`.local-data/` 未改；`git diff --check`通过，无运行任务。P7.4 仍 `[ ]`，下一步继续未覆盖的 STEP 局部投影与 PDF 交付边界；P3.4模型端点仍待配置但不阻塞P7.4。
- 本次接续（2026-10-27）：关闭沉孔来源说明生产改动后，重新运行完整工程图模块：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-disabled-counterbore-reason-full-20261027 backend/tests/test_drawing.py` → **72 passed /1 Starlette-httpx 弃用提醒 /212.08s**。无沉孔零值目标、普通/沉孔通孔、盲孔、重复面去重、姿态和完整 PDF 分页均通过；针对新原因的9页真实 PDF 第9页已在上个回归中目检。`git diff --check`通过；无运行任务。未运行全量`make test`/`make build`，也未改前端。P7.4 仍 `[ ]`，下一步继续未覆盖的 STEP 局部投影与 PDF 交付边界；P3.4真实模型端点仍待配置且不阻塞P7.4。
- 本次接续（2026-10-27）：完善关闭沉孔标注的 PDF 回退原因：`counterbore_diameter=counterbore_depth=0` 时，`counterbore_diameter`/`counterbore_depth` 来源索引明确写“沉孔已关闭，没有对应 STEP 圆柱面”，普通通孔的孔径/深度/x/y投影不变。定向真实 STEP/PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-disabled-reason-pdf-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 Starlette-httpx 弃用提醒 /6.45s**；9页A3 PDF第9页来源索引经Poppler 130 dpi目检，STEP/PDF SHA-256 `3aafa57ed2b5d6fd1d528a443de46a153ef0bc3da23e3d82e02f47a92b950ce7` / `97c3dcfbb5ea91476d27a25a398e68f8e493aea489ee28d045693ea7a3364c5a`。仅调整 PDF 回退说明并强化断言，不改变几何、尺寸映射、API或schema。测试库隔离、`.local-data/` 未改，`git diff --check`通过；最近完整绘图模块72项是在本次生产改动前，定向测试覆盖改动分支及同一counterbore用例的盲孔/沉孔通孔/无沉孔/姿态/去重场景；无运行任务，全量`make test`/`make build`未运行。P7.4 保持 `[ ]`；下一步继续未覆盖的投影与PDF交付边界；P3.4模型端点仍待配置且不阻塞P7.4。
- 本次接续（2026-10-27）：在同版工程图回归中再覆盖“关闭沉孔”选项：`counterbore_diameter=0` 且 `counterbore_depth=0` 的真实 Ø4×20 mm全厚通孔 STEP 只有一个小孔圆柱壁；孔径、总深度和x/y定位四项生成PDF尺寸，零值沉孔直径/深度仅留来源索引，不生成沉孔投影。扩展后定向命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-disabled-through-hole-projection-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 warning /6.45s**。A3 PDF共9页，第4页通孔深度、第9页来源索引经Poppler 130 dpi目检；STEP/PDF SHA-256 `1ca99e5bc08f81ae43528ecb742c5fbd71be07a39f8b60ac6730220756d822f0` / `11cd7187e87c1e3aa9d03072e50398fa0bb66aee11bb1fad9fdffef90173735f`。未改产品代码；最近完整 `test_drawing.py` **72 passed /1 warning /209.75s** 在本变体前通过，本次定向测试包含同一用例既有盲孔、带沉孔通孔、姿态和重复目标场景。测试库隔离，`.local-data/` 未改，`git diff --check` 通过，无运行任务；全量`make test`/`make build`未运行。P7.4 仍 `[ ]`，下一步继续未覆盖的投影与PDF交付边界；P3.4模型端点仍待配置且不阻塞P7.4。
- 本次接续（2026-10-27）：复验工程图同版交付 API：`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-integrity-api-20261027 backend/tests/test_drawing_integrity.py` → **4 passed /1 Starlette-httpx 弃用提醒 /14.78s**。包围盒、体积、实体数任一有效 STEP 与修订记录不符时，PDF 导出和批准均拒绝且不写批准记录；恢复原 STEP 后同修订 PDF 内容 SHA/字节恢复一致；v2/v3 PDF 对应各自真实 STEP，v3 批准绑定 v3 STEP SHA，之后仍可下载 v2 原文。此组 API 同版/历史版本回归不在上一轮72项 `test_drawing.py` 模块中。仅复验未改产品代码；`git diff --check` 通过，测试数据库隔离、`.local-data/` 未改，无运行任务；未运行全量 `make test`/`make build`。P7.4 仍 `[ ]`，下一步继续处理其它未覆盖的 STEP 投影与 PDF 交付边界；P3.4模型端点仍待配置但不阻塞P7.4。
- 本次接续（2026-10-27）：扩展 `test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces`，新增 `depth=stock height=20 mm` 的真实通孔加4 mm沉孔 STEP/PDF；最终单实体有效，`hole_diameter` 精确匹配剩余16 mm小孔圆柱壁，`counterbore_depth`匹配4 mm沉孔壁，`depth`映射完整20 mm，并保留孔径/沉孔径/x/y，共六项唯一投影。定向隔离回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-counterbore-through-hole-projection-final-20261027 backend/tests/test_drawing.py::test_cnc_counterbore_dimensions_map_to_unique_step_cylinder_faces` → **1 passed /1 warning /5.67s**；11页PDF第6页深度投影与第11页来源索引经Poppler 130 dpi目检。STEP/PDF SHA-256 `fc3646128ba66f33cf03dfb9c8afc47a4e07e431bee565fb96dfa4eca9029ab0` / `5f7f7b8fc5d938182787c0b3e9cd8f26f00132dca852b247f476f17a5d7ed215`。未改生产映射/API；最近完整绘图模块 **72 passed /1 warning /209.75s** 在本次扩展前通过，本次由包含既有盲孔/姿态/重复目标场景的定向测试覆盖；测试库隔离，`.local-data/` 未改，`git diff --check`通过，无运行任务。未运行全量`make test`/`make build`。P7.4 保持 `[ ]`；下一步继续其余局部投影与PDF交付边界；P3.4真实模型端点仍待配置且不阻塞P7.4。
- 本次接续（2026-10-27）：新增 `test_square_sheet_slot_maps_planar_dimensions_but_not_zero_radius`，用有效矩形钣金槽真实 STEP/PDF 验证零圆角槽的 x/y/length/width 四张平面壁唯一映射，`corner_radius=0` 只列来源索引且不出 R0。定向隔离回归 **1 passed /1 warning /3.39s**；A3 PDF 第7页尺寸投影、第10页来源索引经 Poppler 130 dpi目检，STEP/PDF SHA-256 `6cd22421f78e5086fa0f0af8cc2df7f1cf0fdcf66804f39f9991efaa57bd3234` / `43f61eaf034d901f4a11aea05147b0a697369d953197ac374384792adb26c269`。完整 `test_drawing.py` 命令 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-square-sheet-slot-zero-radius-final-20261027 backend/tests/test_drawing.py` → **72 passed /1 warning /209.75s**。本轮只增真实几何测试并修正文档：零圆角方槽仍可映射唯一平面尺寸，圆角半径留索引；未改生产映射/API。隔离测试未改 `.local-data/`，`git diff --check` 通过，无运行任务；全量 `make test`/`make build` 未运行。P7.4 保持 `[ ]`，下一步继续核对其余局部投影与 PDF 交付边界；P3.4 仍待真实模型端点，不阻塞 P7.4。

- 本次接续（2026-10-27）：扩展 `backend/tests/test_drawing.py::test_tilted_multiwire_circle_and_line_dimensions_project_step_walls`，加入半径 2.5 mm 的第二圆和 `right-radius` 约束；根件与绕任意轴倾斜30°的副本分别唯一映射 R1.5、R2.5 和三角形直边，共六项。真实 STEP/PDF 定向回归 **1 passed /1 warning /5.30s**；完整 `test_drawing.py` `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-tilted-multi-circle-radii-final-20261027 backend/tests/test_drawing.py` → **66 passed /1 warning /190.66s**。11页 PDF 的圆半径投影页与索引页经 Poppler 130 dpi目检；文本确认两种半径、直边长度与索引 ID。STEP/PDF SHA-256 `661a4adb865570f11b24fe5b26b6e0f9841ed4d3f7ee423d198edd2fa60f2ca1` / `ce1ae2f8dbd3a59a272f96e6657371f1d60b361bedd8ad452f20c00616e8c034`；`git diff --check` 通过。仅测试 fixture 和计划/验证记录有本次增量，未改生产映射、API或契约；测试库隔离，`.local-data/` 未改。P7.4 保持 `[ ]`；无运行任务。未运行全量 `make test`/`make build`。下一步继续验收其他曲线 profile 与最终 STEP 局部投影边界；P3.4 仍待管理员配置真实模型端点，此阻塞不影响 P7.4。

- 本次接续（2026-10-27）：修复 `backend/app/drawing.py::_duplicate_profile_feature` 对 cut/hole 深度的精确浮点比较；现采用最终 STEP 面匹配的 `rel_tol=1e-7` 与 `abs_tol=1e-4 mm`，并增加 10,000 mm 尺度的相对容差断言。真实圆孔 STEP 中深度差 0.000005 mm 的两个 profile 现都回退来源索引，避免重复认领同一侧壁；圆心和切深分别差 0.000005 mm 的两个草图独立都能匹配同一 STEP 圆柱，最终四项尺寸均回退并在 PDF 索引注明原因；相邻两个120° D形 profile 共用60°弧段时，只有B弧半径/角度唯一映射，两项切深和A弧半径/角度保留来源索引；不同草图 ID 的同矩形即使一份由4条边、另一份由8条共线线段表达，矩形专用切深/约束快速路径也会拒绝重复认领，纯直线 wire 签名先合并共线分段，十项尺寸均回退来源索引；多圆 profile 再覆盖实体顺序重排与局部原点平移，两个切深和四个半径共六项均回退来源索引；单 wire 纯直线轮廓的共线分段在最终 STEP 合并后仍能唯一映射 `cut.length`；多 wire 纯直线轮廓逐 wire 合并共线段后映射切深；混合弧/弦 wire 仅合并连续共线直边、保留弧段边界，弦分段和独立圆 wire 的最终 STEP 唯一匹配时切深可映射；倾斜多 wire 中若 solver 实体边对应的 STEP 侧壁仍单独存在，则切深与该边方向角均唯一映射；相同圆孔由不同类型的 `hole`/`cut` 特征引用时，双方切深和半径四项均回退；倾斜 XY 单线框矩形 `cut.length` 现经四个唯一 STEP 直壁映射，缺壁时回退来源索引；倾斜单圆 `cut.length` 与半径分别映射同一唯一圆柱壁，A3 PDF 第3页经渲染目检；回归位于 `backend/tests/test_drawing.py::test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole`、`test_duplicate_rectangle_profiles_do_not_double_claim_step_walls`、`test_duplicate_multi_circle_profiles_with_reordered_entities_stay_source_only`、`test_cut_and_hole_features_do_not_double_claim_the_same_step_circle`、`test_mixed_arc_chord_cut_depth_maps_when_chord_segments_merge_in_step`、`test_same_arc_chord_profile_with_different_arc_and_chord_segmentation_is_source_only`、`test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole`。`hole`/`cut` 跨类型重复圆孔 STEP/PDF 定向回归 **1 passed /1 warning /3.41s**；实体顺序重排/局部原点平移的双圆 profile STEP/PDF 定向回归 **1 passed /1 warning /4.05s**；定向去重测试 **2 passed /1 warning /3.34s**；`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-circle-semicircle-duplicate-profile-final-20261027 backend/tests/test_drawing.py` → **65 passed /1 warning /170.86s**；混合弧/分段弦及共享弧/胶囊槽定向回归 **4 passed /1 warning /8.95s**；单 wire 共线分段多边形切深 STEP/PDF 定向回归 **1 passed /1 warning /3.13s**；随后扩展近曲线 fixture 的 STEP/PDF 定向回归 **1 passed /1 warning /3.16s**；相邻弧段共壁 STEP/PDF 回归 **1 passed /1 warning /3.90s**；重复矩形快速路径 STEP/PDF 回归 **1 passed /1 warning /4.04s**；未运行全量 `make test`/`make build`，`.local-data/` 未改。倾斜 D 形/矩形/单圆切深定向回归 **3 passed /1 warning /10.49s**；P7.4 仍进行中；当前无运行任务。下一步继续审计其它重复/相邻轮廓拓扑和未覆盖的最终 STEP 尺寸目标；P3.4 仍等待管理员配置模型端点。

- 本次补验（2026-10-27）：扩展 `backend/tests/test_drawing.py::test_circle_and_two_semicircles_do_not_double_claim_the_same_step_hole`，加入由四段90°圆弧组成的同圆轮廓；整圆/双半圆/四段弧的 wire 边数为 1/2/4、面积与切除体积相等。最终 STEP 只含一个圆孔，三项切深及整圆半径均留在来源索引。定向真实 STEP/PDF 回归 **1 passed /1 warning /3.70s**；完整 `backend/tests/test_drawing.py` **65 passed /1 warning /172.44s**；A3 PDF 第7页经 Poppler 160 dpi目检。PDF SHA-256 `5fb58357e9ed7fc4392efed8ad90be22e9fd21872440d9110060ef11686f3022`，STEP SHA-256 `6701a3b0783b2a434ad67c4b1786908a28887d3b083b2c2f9d327ec27a73cd59`；`git diff --check` 通过。P7.4 保持 `[ ]`，其它曲线/重复 profile 和局部投影边界仍待验收。

- 本次补验（2026-10-27）：扩展 `test_duplicate_single_circle_profiles_do_not_claim_the_same_step_hole`，同一圆轮廓分别切6/10 mm而最终 STEP 仅保留10 mm孔壁；6 mm特征的切深/半径留来源索引，10 mm特征的二者唯一映射。真实 STEP/PDF 回归 **1 passed /1 warning /4.45s**，8页 PDF 第5、8页渲染目检。

- 本次补验（2026-10-27）：扩展 `test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions`，从真实17页PDF文本检查13个零件的封面/续页、40个基准ID、1000字符失效原因及动力学/静力摘要；Poppler 渲染目检封面、第16页基准续页和第17页零件续页。定向隔离回归 **1 passed /1 warning /6.96s**，`git diff --check` 通过；仅增强测试断言，生产代码/契约/API/前端未改。P7.4 保持 `[ ]`；下一步继续其它曲线 profile 与未覆盖的最终 STEP 投影边界。

- 本次补验（2026-10-27）：把 PDF续页集成用例改为先经 API 创建受约束草图与全边 fillet（修订v3），再从同版真实 STEP 导出18页 PDF；原有13零件、40基准、长失效原因及分析摘要仍检查。新增 `pdftotext -raw` 断言实际参数索引含 `edge-treatment.size`、`depends_on[1]` 和 `index-sketch:fixed-line`；第12页 STEP 详图及第15页参数/依赖/草图约束索引经120 dpi目检。定向集成回归 **1 passed /1 warning /12.91s**。

- 本次补验（2026-10-27）：扩展 `backend/tests/test_sketch_features.py::test_shell_edge_treatments_produce_real_geometry_and_reject_bad_sizes`，实际生成/回读 `edge_set=all` 的 fillet 与 chamfer STEP；两种 `size` 标注都进入 PDF 来源索引并明确无 STEP 尺寸映射，不选任意边作引线。超限 size 仍拒绝写入且版本3 STEP 字节不变。隔离 API/CAD/STEP/PDF 回归 **2 passed /1 warning /15.51s**；PDF 第17页 160 dpi目检，`git diff --check` 通过。生产映射逻辑未改，P7.4 仍进行中；一般圆角/曲线投影和其它姿态边界待做。

- 本次补验（2026-10-27）：扩展 `backend/tests/test_drawing.py::test_partially_shared_arc_profiles_map_only_the_unique_step_arc`，让 B 的120°圆弧在与 A 共用的60°端点处分段。原单弧对照仍只映射完整唯一的 B 弧；分段重叠时双方切深和 A 的半径/圆弧角都退回来源索引。真实 STEP/PDF 定向回归 **2 passed /1 warning /5.60s**；完整模块 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-partial-arc-segmentation-final-20261027 backend/tests/test_drawing.py` → **66 passed /1 warning /172.69s**。分段版 PDF 第6页160 dpi目检；不改生产代码，P7.4 保持 `[ ]`。
- 产品版本原则：项目处于开发初期，只维护一套当前 Project 模型、一套 API 契约和一套设计 JSON 结构；功能直接修改当前结构，不增加旧格式读取、转换或双写。当前唯一产品契约为 `schema_version: "1.0"` 与 `/api/v1`。历史记录里的 API/模型 `v1`/`v2` 指已删除的早期原型；`v1`–`vN` 若指某项目或快照，则是设计修订号。`current_version` 只表示项目设计修订号；SQLite 结构号只用于本机运行数据的安全升级，不是第二套产品格式。
- 本轮接续开发（进行中）：继续 P7.4 同版 STEP 几何一致性拒绝、来源局部姿态尺寸映射、完整参数/依赖与草图约束索引和真实最终 STEP 泛用详图。倾斜 mixed-wire cut.length、pocket 长宽/圆角、counterbore 四项尺寸，以及 line/arc/full-circle mixed-wire 的 orientation 唯一映射与缺壁整体回退均经真实 STEP 验收；旋转毛坯长宽高按局部尺寸唯一映射、方形同值长宽保留来源索引。真实 sweep/loft 及导入 STEP 切削件在实例倾斜后的最终 STEP 局部详图保持尺寸与轮廓一致；嵌套导入 STEP CNC 子件的 cut/hole.length 与 hole-radius 在父/子复合姿态下唯一映射，同定义双实例分别出图，重合实体歧义时整项回退来源索引；孔壁被破坏后，hole 深度与半径均精确回退来源索引并在真实 PDF 中保留原因；两个不同草图定义同一单圆孔时，孔深/半径都拒绝重复映射并回退索引；两个不同草图 ID 的圆弧加弦 profile 即使实体 ID 和局部原点不同，切深、圆弧半径/角度也只列来源索引；两个闭合轮廓共享同一圆弧或直线侧壁时不重复认领；相邻120°圆弧轮廓共享60°侧壁时仅完整唯一的B弧映射，切深与A弧尺寸回退；直线副 profile 使用不同局部原点和反向边 ID，并在二次真实切削后的最终 STEP 验收；同径同深的 full-circle/arc-chord 共壁时，仅最终 STEP 唯一弧段投影，整圆尺寸与弧深度回退；同一 120° 圆弧改为双 60° 段但内轮廓不同后，单弧尺寸仍唯一映射、双弧切深回退；完整弧弦 profile 单弧/整弦与双弧/分段弦等价时双方切深和单弧尺寸均回退；整圆、双半圆弧与四段90°象限弧表达同一圆孔时三项切深与整圆半径均回退且不重复认领；相同 profile 的 cut 深度差在 1e-4 mm 内时也按共享 STEP 侧壁保守回退；零拔模 boss 外径/孔径均唯一映射同版 STEP 圆柱面，壳体有拔模时两项保留来源索引。倾斜单 wire XY D 形轮廓的 cut.length、arc radius/arc_angle 唯一映射且缺壁整体回退；倾斜单 wire 矩形的 cut.length 与 line length、distance、angle、orientation（侧壁缺失时回退），胶囊槽 cut.length 和单圆 cut.length/radius 也经最终 STEP 验收；XZ/YZ 单圆 cut/hole 的 feature.length/radius 与单弧加弦 CNC cut 的 feature.length/radius/arc_angle 已完成真实 STEP/PDF 唯一映射验收，两个平面和绕全局 Z 轴旋转均覆盖；其余非 XY profile 与不支持姿态仍只保留索引；XZ 单圆 cut PDF 的批准记录绑定确切工程图 SHA 与 STEP SHA，删除标注形成新修订后不复用旧批准。Revolve 并入单实体 shell 后，详图显示最终所属零件局部 B-rep。四工艺 101 页真实 PDF 已重渲染，参数索引的长 ID/约束标签换行并目检通过。其余工程图详图边界和交付验收仍需逐项完成，P7.4 保持 [ ]。
- 当前阶段：**P0–P2.7、P3.1–P3.5、P4.1–P4.7、P5.1–P5.4、P6.1–P6.4、P7.1–P7.6、P8.2–P8.4 已验收**；P1.7/P1.8 仍需补齐活动任务与文件清理边界验收，P8.1 Linux 部署仍缺独立数据卷，完整版本尚未交付。
- 环境阻塞：公开 Ubuntu 24.04 ARM64 上的 Neoverse-N1 锁定求解器 runtime 已构建并完成隔离 API 验证，已接入正式 systemd 服务，实际服务用户环境的动力/静力 API 已通过；主机没有独立挂载的数据卷。公开项目库已完成私有备份、校验和新目录恢复，备份仍在同一根卷。P8.1 未验收前 `production_validated=false` 保持。
- 本次接续完成：零拔模 `rib.x/y`、`boss.x/y`、CNC `pocket.x/y`、`counterbore.x/y`，导入和根件显式钣金平板 `sheet_blank.length/width/thickness`，以及钣金孔/槽 `sheet_cutout.x/y`、孔径、槽长宽和圆角的同版 STEP 映射经真实几何验收；旋转/任意轴姿态按来源局部坐标恢复，重复/共面/等跨度/缺壁目标回退来源索引。槽尺寸线接触真实轮廓极值，R 引线落在唯一 STEP 圆柱角壁；合并槽边界的十项标注均回退。`component` 是不进入物理 STEP 的器件包络，其长宽高标注明确保留参数索引。P7.4 仍保持 `[ ]`。
- 本次验收：组件包络 source-only 和根平板真实 STEP/PDF 定向回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-component-root-sheet-audit-20261027 backend/tests/test_drawing.py::test_component_envelope_dimensions_remain_in_parameter_index backend/tests/test_drawing.py::test_root_sheet_blank_dimensions_map_unique_step_axes backend/tests/test_cad.py::test_exact_component_interference_including_rounded_wall` → **3 passed /1 warning /4.18s**；sheet_cutout 定向/尺寸 STEP/PDF **1 passed /1 warning /4.81s**；四工艺真实 API/STEP/PDF 集成（孔/槽 x/y 及通孔直径）→ **1 passed /1 warning /73.51s**；最终绘图与相关 CAD 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-component-root-sheet-final-regression-20261027 backend/tests/test_drawing.py backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip backend/tests/test_cad.py::test_exact_component_interference_including_rounded_wall` → **60 passed /1 warning /153.55s**。PDF 经 Poppler 100 dpi 目检；`git diff --check` 通过。全量 `make test`/`make build` 未运行。
- 当前进展：单个 CNC cut 支持混合闭合 XY 直线多边形、圆弧/弦和完整圆 wire。多 wire 的 feature.length、目标 arc 的 radius/arc_angle、目标 full-circle entity 的 radius，以及直线实体 ID 的 length/orientation/distance/angle 公差均已在最终 STEP 的平面/圆柱面唯一匹配后投影；同半径左右圆分别注释时，根件与45°副本的圆心和 STEP 圆柱中心均按各自 entity ID 匹配。倾斜实例可沿真实圆柱轴投影完整圆 radius，映射 line entity-ID 的多wire length/distance/angle，以及在由直线、圆弧和完整圆组成的 wire 中按目标直线 ID 映射 orientation；混合轮廓还覆盖目标线 fixed、目标线中点 fixed_point 和其他 wire fixed 约束。各条线/弧/圆的最终 STEP 侧壁仍须逐一唯一匹配，视图按局部草图平面输出。定位取求解后测点，夹角另验切深两端公共顶点。倾斜混合弧 radius/arc_angle 与方向角均已生成真实 STEP PDF页并渲染目检；orientation 另覆盖世界 XY 投影退化的90°侧向姿态和父子复合姿态；失效命名基准的状态与原因进入可换行索引，40项含最大1,000字符原因的 PDF 可分页排版；10种参数化详图及sheet_cutout孔/槽形式均已渲染验收。局部公差/GD&T 来源行保留完整原文并走统一全角宽度分页；120字符来源引用、100字符特征名/项目名/零件名 PDF 均已验证可读，长标题按行排版，超长材料名在封面标明缩写并在分页索引保留完整值。求解实体/尺寸、STEP 面或多实例任一不唯一仍回退来源索引；重复导出倾斜 STEP 实体时 orientation 与 cut.length 同时整项回退；不同 feature 重复消费同一倾斜三角 profile 时 orientation 也保留来源索引；其它 wire 间冲突会拒绝提交。
- 最近验证：最近全量 `make test` → **347 backend / 18 solver / 142 frontend 通过**（见下方验证记录）。本轮绘图/GD&T/来源/完整性回归 **49 passed /1 warning /112.47s**；固定约束与单 wire 倾斜方向角 **5 passed /1 warning /17.84s**；嵌套/重叠多 wire CAD 拒绝 **3 passed /1 warning /7.93s**；非 XY 多 wire CAD 拒绝 **1 passed /1 warning /4.06s**；四工艺真实 STEP/PDF 集成 **1 passed /1 warning /67.37s**；来源详图全套 **2 passed /1 warning /21.38s**；单件导入 STEP 倾斜局部详图 **1 passed /1 warning /3.33s**；嵌套 STEP CNC 子件 cut/hole、双实例映射及重合歧义回退 **2 passed /1 warning /7.43s**；`sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-drawing-nonxy-source-full-regression-20261026 backend/tests/test_drawing.py backend/tests/test_drawing_gdt.py backend/tests/test_drawing_sources.py backend/tests/test_drawing_integrity.py backend/tests/test_step_import.py::test_imported_descendant_cut_detail_restores_parent_and_child_poses backend/tests/test_step_import.py::test_non_xy_sketch_dimensions_are_kept_in_pdf_source_index` → **62 passed /1 warning /146.82s**，含共享圆弧侧壁回退、GD&T/来源/完整性、嵌套孔姿态和 XZ/YZ source-only API/PDF；随后加入审签与变更失效断言的定向回归 **6 passed /1 warning /12.60s**；共享直线侧壁与局部原点/反向边真实 STEP/PDF 回归 **1 passed /1 warning /7.02s**；full-circle/arc 共壁真实 STEP/PDF 回归 **1 passed /1 warning /3.72s**；单/双弧分段及胶囊槽映射回归 **2 passed /1 warning /5.60s**；完整 `backend/tests/test_drawing.py` **57 passed /1 warning /151.63s**；最终 PDF 签名断言定向复跑 **1 passed /1 warning /4.94s**；boss 外/内径与拔模回退加既有拔模 STEP 回读 **47 passed /1 warning /91.29s**；`revolve` 最终实体详图回归 **1 passed /1 warning /10.52s**。倾斜 sweep/loft、导入装配及 D 形/矩形/胶囊局部详图的 STEP SHA、参数来源和投影页经 PDF 文本及 Poppler 100 dpi检查。前端未改，本轮未另跑全量 `make test` 或生产构建。
- 当前接续：P7.2、P7.3 已标 [x]；P7.4 保持 [ ]。单个 XY cut 支持多个互不重叠且不嵌套的闭合 wire，实体限直线、圆弧和完整圆；每个 cutter 都须与当前目标材料相交，实体 ID 与最终 STEP 平面/圆柱侧壁唯一匹配时才投影；嵌套、重叠及非 XY 多 wire 在 CAD 构建阶段拒绝并保持修订不变。根件已覆盖多wire feature.length、弧 radius/arc_angle、同半径多圆 entity-ID radius、直线 length/orientation/distance/angle；倾斜 CNC 实例已覆盖 mixed-wire cut.length、single-circle cut.length/radius、full-circle radius、混合弧 radius/arc_angle、line entity-ID length/distance/angle、目标直线在 line/arc/full-circle mixed-wire 中的 orientation、单 wire D 形 arc radius/arc_angle/cut.length、单 wire 矩形 cut.length、line length/distance/angle/orientation，并对4边/8边共线分段表达的同矩形 profile 十项尺寸/约束统一回退、单 wire 与多 wire 纯直线轮廓共线分段在 STEP 合并后仍映射 `cut.length`，弧加弦 mixed-wire 仅合并共线直边且保留弧分段后仍可映射切深，倾斜多 wire 中保留的唯一实体侧壁仍支持方向角、胶囊槽 cut.length、单圆 cut.length/radius、revolve 最终所属零件 B-rep 详图、pocket 长宽/圆角/x/y 局部定位及 counterbore 孔径/沉孔径/沉孔深度/总深度/x/y 局部定位。倾斜导入装配子件的 cut/hole.length 与 hole.radius 在父 yaw 和子任意轴倾斜组合后仍按同版 STEP 唯一映射；损坏孔圆柱壁使两项均回退，并在 PDF 来源索引注明原因；两个不同草图定义同一单圆孔时，孔深和半径都拒绝重复映射；双圆 profile 实体顺序重排并平移局部原点后，两个切深和四个半径也都保留来源索引；同圆孔由不同类型的 hole 与 cut 特征引用时，两项深度和两项半径均回退来源索引；两个不同草图 ID 的相同圆弧加弦 profile 即使使用不同实体 ID 与局部原点，切深、圆弧半径和角度也均回退来源索引；不同闭合线框共享同一 STEP 圆弧或直线侧壁时，相关深度/尺寸不重复认领；部分重叠60°弧的例子中只有完整唯一圆柱面对应的B弧半径/角度映射；直线边反向且局部原点平移的 profile 经二次 CAD 切削回读验收；同径同深 full-circle/arc 共壁仅弧半径/角唯一映射，整圆深度/半径及弧深度回退；同一 120° 圆弧在不同内轮廓下以单弧/双弧分段表达时，单弧目标仍可映射、双弧切深回退；完整弧加弦 profile 仅改变弧/弦分段时则按规范化完整轮廓识别为同一 STEP 切削，双方切深及单弧半径/角度均回退；零拔模 CNC boss 外径/孔径分别唯一对应实际 STEP 外圆与孔圆柱侧壁，1° 壳体拔模时两项回退来源索引；`boss.x`/`boss.y` 在内外圆柱中心唯一时由局部 XY 原点映射，重复柱位和1°拔模均回退。`pocket.x`/`pocket.y` 从非零局部 STEP 边界量到腔槽起点，绕 Z 轴及任意轴倾斜后仍使用来源局部坐标；重复腔槽底面不重复认领。零拔模筋肋的 `length`、`height` 已分别唯一映射到两侧最终 STEP 平面壁；相邻共面筋肋合并侧壁时首根筋肋的 `length`/`height`/`thickness`/`x`/`y` 与第二根的 `length`/`thickness`/`x`/`y` 共九项均回退来源索引；单筋肋两个轴向位置尺寸都由同版 STEP 局部 XY 原点唯一恢复。同定义两实例的尺寸分别出图，第三个重合实体使投影与详图回退来源索引。XZ/YZ 单 wire D 形 CNC cut 的切深、半径、圆弧角已在最终同版 STEP 唯一面匹配时投影；XZ/YZ 单圆 cut/hole 的深度和半径也完成唯一投影。其他非 XY profile 仍只列来源索引；XZ 单圆 cut 的同版审批记录绑定工程图/STEP SHA，删除标注产生新修订后不复用旧批准。方向角现在仅在每个最终 STEP 直壁/弧壁唯一映射后出图，破坏侧壁会让整项方向角和切深回退索引。完整圆 wire 方向角已验；含目标线 fixed、fixed_point 及其他 wire fixed 约束的倾斜混合轮廓方向角也通过唯一 STEP 壁映射，缺壁仍回退来源索引。旋转 stock 长宽高沿实例局部轴映射；同值长宽不唯一时留来源索引。真实 sweep/loft 与导入 STEP 切削件倾斜后的泛用最终 STEP 局部详图均已验，仍不推断中间状态或曲面尺寸。混合 101 页真实 PDF 参数索引长 ID/标签换行与来源记录已渲染目检；本轮40项基准跨两页，最大1,000字符失效原因按全角宽度换行且表头/正文均可读。完整 `make test` 最近通过347后端/18求解器/142前端。boss 外径和孔径的同版圆柱侧壁映射及拔模锥面索引回退已验。侧壁缺失、共线合并、圆柱壁切分和重复 STEP 实体回退已验；局部视图已覆盖30°倾斜、90°侧向及父子复合姿态，无法唯一映射仍只列来源索引。 同 profile 深度差 0.000005 mm 的 STEP 共享侧壁也已验证回退来源索引；倾斜矩形 cut.length 在四壁唯一时映射、缺壁时回退，倾斜单圆 cut.length 与半径均唯一映射并经 PDF 目检；下一步继续检查其它重复曲线 profile 和未覆盖的最终 STEP 尺寸目标。
- 真实数据验证：原 `.local-data/` 只读备份到 `.artifacts/p0-verified-backup-20261019`，恢复至 `.artifacts/p0-restored-20261019`；4历史版本STEP真实读回、3候选真实重算、历史原文/候选记录保持。原库及全部文件前后hash相同，未迁移原库。
- 当前应用仍为本机工程工作台；STEP 装配可经界面或受保护 API 创建/追加，原始源文件、层级、名称、位姿和单位绑定设计修订。项目可从需求记录与空白结构开始；Agent 写入前读取当前能力/设计，变更按同版检查提交。装配树支持定位、工艺材料快照与局部命名基准；零件属性面板可建固定/转动/移动关节并查看开链/闭环拓扑，运行 Chrono 后可获得刚体轨迹和关节响应，轨迹再通过同版 B-rep 作离散采样检查。任意拓扑自由度/秩仍未诊断。混合装配可为 CNC 零件添加 +Z 顶面腔槽/沉孔并输出独立 STEP，为 FDM 零件输出定向 STL；钣金零件需用户显式给平板尺寸与匹配折弯来源后可建法兰并输出 DXF。静力结果仅覆盖选定制造零件的线弹性单步求解，区域当前按全局轴对齐包围盒平面选择；云图只可叠加到同版实体。没有工艺原生特征的检查保持 `not_checked`。CNC 源边余量/装夹/刀路、钣金成形能力仍未验证；静力数值证据目前仅覆盖矩形拉杆、单根悬臂和一个三体动力快照，复杂件/薄壁结构/工程强度判定尚未验证。账号和项目角色仅支持本机工作台，TLS 远程部署仍未实现。
- 环境：macOS arm64 / Python 3.13；GitHub 私有仓库 `https://github.com/givenge/structure-design`，当前开发分支 `main`，提交完成后核对 `origin/main`。项目无 `.codegraph/`，不自动创建索引。
- P3.2 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_api.py::test_agent_blocks_writes_until_it_reads_the_current_design backend/tests/test_api.py::test_agent_reads_the_relevant_structure_before_sketch_or_assembly_writes backend/tests/test_api.py::test_agent_stops_after_three_failed_repair_attempts backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service` → **7 passed / 2.13s**；持久任务重放与权限撤销回归 → **2 passed / 0.55s**。
- 当前风险：注塑拔模角、螺钉杆径/头径/长度、孔隙、最小啮合长度、定位销和卡扣尺寸为未按载荷/供应商验证的示例；螺纹强度、防松、疲劳、密封和卡扣保持力未计算。CNC 参数化毛坯和 STEP 零件特征只支持 +Z 顶面加工；导入件切削按源实体局部包围盒定位，源边余量/装夹/刀路碰撞、切削参数、粗糙度与材料数据未验证。钣金为恒厚平板/90°法兰；DXF 依赖用户给的 K 因子来源，孔槽与折弯区距离、回弹、裂纹、成形能力未验证。FDM 用用户阈值，STL 姿态/闭合已验样件；没有支撑生成或切片器验证。P5.3 仅沿求解器输出时刻作线性平移/SLERP 插值和有限采样，不构成连续无碰撞证明；P5.4 只验有限机构样件，不是任意拓扑秩诊断。P6.2–P6.4 静力数值证据限于矩形拉杆与单根悬臂；近固定端最大应力仍可能是奇异值，网格收敛不证明复杂零件强度。P6.3 旋转惯性按体积权重保等效合力矩，不是逐单元体力场；真实样件有限。缺少来源明确的允许应力时安全系数为 null；当前结果不代表强度合格。
- P3.1 需求解析目前只认有限的明确词条，复杂语义、冲突消解和真实模型 CAD 对话尚未验收；P3.4 需配置真实模型端点完成验收。
- 历史环境阻塞（已解除）：P3.4 真实模型端点已于 2026-10-27 配置并完成验收，详见 validation.md；当前无环境阻塞。
- 修改入口：`backend/app/drawing.py` 的 `_sketch_polygon_distance_faces/_sketch_polygon_angle_faces/_sketch_polygon_orientation_faces` 按 solver entity ID 验证倾斜 STEP 侧壁；方向角按 STEP 平面侧壁和圆柱侧壁逐一映射，倾斜圆/弧复用统一曲线壁匹配并以同版 B-rep 生成局部轮廓。`_drawing_schedules/_drawing_schedule_pages` 保留失效基准原因并按全角宽度换行分页；局部公差/GD&T 原文不预先截断，复用相同的按内容分页。参数详图和 STEP 投影页标题在单行超宽时换行并调整说明/视图位置。`_part_instance_location` 区分生成件包围盒枢轴与导入 STEP 层级姿态；`_feature_detail_pages` 为无参数特征生成保守的同版最终 STEP 局部视图；`_duplicate_profile_feature` 比较不同草图共享的无序边签名，以 0.0001 mm 容差拒绝重复单圆孔、圆弧加弦及共享侧壁的深度/尺寸映射；`_boss_diameter_cylinder_face` 按中心、半径、轴向范围和面面积匹配零拔模 boss 内外圆柱壁，拔模件退回来源索引；两弧两线但不满足胶囊槽壁匹配时，索引原因按曲线轮廓描述。`backend/app/domain.py` 允许语义有效的 XZ/YZ CNC cut/hole 草图标注以来源索引保存。`backend/app/cad.py` 将目标定义特征加入对应零件 `geometry.parts[].feature_ids`，供 sweep/loft 最终 STEP 详图归属，并为生成零件保存来源 `local_bbox`。`backend/tests/test_drawing.py` 覆盖 solver 坐标变化、混合圆/弧/线、positions 默认/中间值、reverse、父子复合姿态、STEP 回读、PDF、缺壁/共线回退、单/双弧分段共享曲面及 boss 尺寸 API/PDF 映射；`test_drawing_sources.py` 覆盖 sweep/loft；`test_step_import.py` 覆盖导入 STEP 切削件姿态/多实例及 XZ PDF 审签 SHA 绑定、标注删除后的新修订失效；`test_sketch_features.py` 覆盖 revolve 并入零件后的最终局部详图。契约结构不变。
- 运行状态：无浏览器会话、无运行中任务/服务/求解器。opening、rib、boss、pocket、counterbore、sheet_blank 尺寸与 sheet_cutout 尺寸/定位映射，重复/合并/等跨度/缺壁歧义回退，旋转与任意轴姿态 STEP/PDF 和相关 CAD 回归均通过；修改尚未提交/推送。测试脚本隔离项目库，`.local-data/` 未改动；全量 `make test`/`make build` 未运行。
- 本轮修改入口：`backend/app/drawing.py::_step_dimension_annotations` 将 `component.length/width/height` 明确列为器件包络的参数索引，因为其 `kind=envelope` 且不进入最终物理 STEP；根件 `sheet_blank` 沿用唯一 STEP 跨度映射。`_sheet_cutout_faces` 按孔圆柱面、槽平面壁和四个角部圆柱壁唯一匹配后映射孔槽尺寸/定位，不能唯一匹配时回退索引。`backend/tests/test_drawing.py::test_component_envelope_dimensions_remain_in_parameter_index`、`test_root_sheet_blank_dimensions_map_unique_step_axes`、`test_sheet_cutout_positions_map_unique_hole_and_slot_walls` 与 `backend/tests/test_cad.py::test_exact_component_interference_including_rounded_wall` 覆盖 source-only、真实 STEP/PDF 和物理 STEP 排除器件包络；contract/architecture 已同步，Project/API schema/前端未改。
- 下一条可执行动作：继续 P7.4 清单中尚未验收的重复/同曲线 profile 与局部投影边界；从能由现有线/圆弧/整圆切削构造的最小未覆盖最终 STEP 样例开始，逐项验证唯一映射或来源索引回退。P7.4 保持 `[ ]`。

## 1. 已确认目标与边界

主流程：**自然语言需求 → AI 澄清关键条件 → 生成零件/装配 → 检查与仿真 → 自动修复/比较 → 人工微调 → 工程交付**。

用户已确认：

- 通用参数化机械零件、装配与运动机构；不再限定单个电子外壳。
- 注塑、CNC、钣金和 FDM 四种工艺同属首个完整版本，可在同一装配混用。
- 四工艺基础集：直抽芯注塑、三轴铣削/钻孔、恒厚直线折弯、FDM。
- 刚体动力学与选定零件的线弹性静力分析；本期不含非线性、疲劳与热分析。
- 输入自然语言、参数资料和 STEP；不承诺恢复导入 STEP 的原软件特征历史。
- AI 自动推进并生成可回退版本；人工可暂停、修改和锁定参数。只追问关键缺失、冲突和未授权破坏性操作。
- 5–20 人团队私有部署，最多 5 个活跃设计任务；管理员配置云端或内网模型。

四种工艺、动力学、静力分析和团队部署均完成验收后才交付完整首版。中间阶段保持可运行，不将计划能力显示为已支持。

## 2. 基线与技术决定

### 可复用基线

保留 React/TypeScript/Vite/Three.js/Zustand/Zod 前端，FastAPI/Pydantic/SQLite 业务层，独立进程中的 CadQuery/OCP/OCCT。保留严格参数、DAG、增量重算、版本 CAS、失败回滚、真实 STEP/STL、候选对比及历史。

现有硬限制：注塑项目为单 shell + 至多一个 lid；初始 CNC 仅为单矩形 stock + 顶面腔槽/钻孔，尚无侧向刀路；每项目一个材料配置。AI 逐工具立即提交、无持久会话；CAD jobs 在内存。账号与项目角色已支持本机多用户；默认 loopback，可用 `STRUCTURE_ALLOWED_ORIGINS` 限定可信 HTTPS 反向代理来源，但仍未完成 P8.1 验收。

### 领域与契约

- 设计层次：Project → PartDefinition → 参数化特征；PartInstance 保存独立位姿并支持重复实例。零件分制造件、采购件和参考包络。
- 材料、工艺、规则保存到制造零件级，项目只提供默认值；现有外壳保留为模板。
- 基准点/轴/面/坐标系承载装配、尺寸、关节和载荷引用。修改后不能唯一恢复的引用必须失效并重新指定，禁止裸面序号或静默就近绑定。
- 内部 CAD 使用 mm，输入支持 mm/cm/m/in；Chrono 统一 SI，同时转换密度、质量、惯量、力与力矩。
- 契约只保留一套当前开发模型和接口并随实现直接演进；不为旧 API/设计 JSON 保留适配器，也不并行维护第二套模型。数据库备份和必要的本机结构升级用于保护运行数据，不要求旧产品格式继续可读。
- 新增 PartDefinition、PartInstance、Datum、Joint、DesignTask、AnalysisRun、完整候选引用。材料/工艺目录、导入、任务事件/暂停/取消/恢复、分析及受保护文件成为明确接口。
- apply_design_changes 对关联修改一次校验/重算/提交；所有写入保留 expected_version，任务步骤使用幂等 ID。候选应用和人工修改复用同一变更入口。

### 材料目录

材料记录牌号/状态、适用工艺、密度、弹性数据、强度允许值和来源版本；价格记录币种/日期/来源。项目冻结所选资料快照。用户可补材料，不能根据名称编造物性或专业规则。

| 工艺 | 初始材料 |
|---|---|
| 注塑 | ABS、PC、PC/ABS、PP、PA6、POM |
| CNC | 6061-T6、7075-T6、304、45 钢、POM |
| 钣金 | SPCC、SGCC、304、5052-H32 |
| FDM | PLA、PETG、ABS |

同名塑料在不同工艺下使用对应数据。缺少允许值不输出安全系数；FDM 没有方向相关数据时只能提供明确假设的结果，不能自动判定强度合格。

### AI 与人工协作

- 支持空项目与可选模板，创建入口先收集需求。持久保存需求、已确认条件、假设、对话、工具步骤、发起人和来源版本。
- Agent 固定流程：理解 → 关键澄清 → 方案 → 建模 → 检查/分析 → 修复 → 说明。通过受控工具，不执行任意模型生成代码，不改渲染网格冒充 CAD。
- 关联改动在草案中验证；每个失败步骤最多自动修复 3 次，仍失败则保留诊断。合格后自动提交可回退版本。
- 尺寸/材料/位置/连接锁由服务端验证；AI 不能自行解锁。人工取得编辑权前暂停同项目 AI 写任务；继续时从新版本重新规划。
- 长任务有持久状态、递增事件、暂停/取消/恢复；模型回复及工具参数先记录再执行。提交、审计与步骤完成同一事务。

### 求解器

- CadQuery/OCP/OCCT 继续负责真实几何，复用 Assembly.importStep 的装配读取。
- 动力学选 Chrono/PyChrono 10.0.0 release 的固定 build，独立 Linux Python 3.12 worker；不用自写动力学求解器或多求解器框架。
- 网格选 Gmsh 4.15.2，线弹性静力选 CalculiX 2.23；固定二进制/包版本与校验和，独立目录/进程运行。
- 验证 CPU、无显示器环境；环境隔离是为原生依赖与可复现性，不声称 Python 3.13 必然不兼容。
- 关节首批为固定/转动/移动，开链/闭环，位置/速度/力/力矩驱动、重力、弹簧阻尼。运动只更新实例刚体位姿。
- 沿求解轨迹对 B-rep 做距离/相交并在接近碰撞时细化采样，报告区间/步长；不宣称连续无碰撞证明或已验证摩擦/撞击响应。
- 静力采用二阶四面体 C3D10，选定零件支持固定/分量位移、压力、分布力/力矩。薄板需厚度细化和网格收敛，不以粗网格替代验证。
- 动力到静力保存多个关键时刻的独立载荷快照；关节反力转到零件坐标，映射真实连接区域，保持合力/合力矩并避免重复施加支承反力。所需边界未绑定则停止分析。
- 分析绑定设计/装配/材料/边界条件版本及求解器/网格参数；相关输入改变即过期。缺物性、欠约束、坏网格、未收敛、奇异应力不得显示通过。

### 团队部署

单台 Linux x86_64 服务器、TLS、管理员建号、owner/editor/viewer；服务端会话和写请求 CSRF 验证替换公开共享 token，所有项目数据/文件/任务检查成员权限。AI 按发起人权限执行，撤销权限后不能继续提交。

继续 SQLite WAL + 本机 SSD + 一个持久调度器 + 私有文件卷；最多 5 个活跃设计任务、默认 2 个重计算槽，按 CPU/内存预算排队。模型等待不占计算槽。不预先引入 Redis/Celery/Postgres。CAD/solver 采用独立进程或镜像，真实终止超时进程；不向 solver 暴露模型密钥。

数据库迁移前做验证备份，数据库与关联文件一起恢复到新目录。大型网格/轨迹/分析结果通过版本关联文件索引保存。横向扩容或实测写锁成为瓶颈时再迁移数据库。

## 3. 可勾选实施清单

状态：`[ ]` 未验收；`[x]` 实现且验收通过。进行中/环境阻塞仍保留 `[ ]` 并说明。每项证据写入第 5 节或链接到 validation.md。

### P0 基线与技术验证

- [x] **P0.1 完整计划与接续入口**：本文件、根 AGENTS.md、README 入口齐全，架构与契约区分当前实现和已批准目标，并明确单一开发版本原则。2026-10-16 已检查本地文档链接；当前方向于2026-10-19更新。
- [x] **P0.2 固定并重验基线**：2026-10-18 后端94通过、前端18通过、构建通过；63个后端锁定依赖与已安装前端依赖匹配，原 v4 JSON/STEP 真实读回且未修改，详见 validation.md。
- [x] **P0.3 可验证备份/恢复**：2026-10-19 SQLite一致快照/清单/私密文件权限、新目录恢复、4历史STEP/3候选真实CAD通过；损坏、触发器、路径越界及v2文件索引回归通过。
- [x] **P0.4 数据库版本化迁移基础**：2026-10-19 新库、旧库采纳、重复启动、未知版本拒绝、失败回滚通过；完整schema校验包含sqlite_*对象，恢复库迁移保留历史原文，原库未修改。
- [x] **P0.5 独立求解器环境**：2026-10-19 固定Chrono10.0.0/Gmsh4.15.2/CalculiX2.23与177原生包记录哈希，Linux amd64用户态CPU无显示/无GPU真实启动；Rosetta环境范围见 solver-baseline.md。
- [x] **P0.6 求解技术样例**：2026-10-19 恒力/恒力矩、时间步减半、C3D10拉杆伸长/应力/反力基本检查真实通过；完整机构、悬臂与网格收敛留在P5/P6。

### P1 平台基础（依赖 P0.1–P0.4；不受独立求解器安装阻塞）

- [x] **P1.1 领域模型原型**：2026-10-19 曾试验零件/重复实例/显式基准元数据、文件索引和只读领域契约；真实 HTTP/CAD 及前后端测试通过。该第二套原型已于 2026-10-20 删除；当前功能只沿唯一 Project/API 契约演进。
- [x] **P1.2 零件材料/工艺目录**：2026-10-19 完成18条工艺材料记录、来源版本/SHA、工艺组合校验、冻结项目/零件材料快照、CAD体积/实例数量BOM及前端契约；SGCC缺少可用物性保持未知。真实CAD/HTTP、历史快照与备份恢复回归通过，完整测试213后端/6求解脚本/184前端及构建通过；证据见第5节与 validation.md。
- [x] **P1.3 原子设计变更**：2026-10-19 新增 `apply_design_changes` 受控工具，批量校验后单次 CAD/规则计算、单次版本 CAS；失败清理临时文件且不提交。版本冲突、同键重放、同键不同请求、并发相同请求回归通过；真实HTTP调用后回读STEP，确认几何/版本和原操作回执。详见第5节及 validation.md。
- [x] **P1.4 参数锁与人工接管**：参数锁绑定特征参数路径；用户保存人工修改或调整锁会暂停 AI，未保存草稿期间前端禁止启动/恢复任务；AI 写入受锁与 CAS 保护。恢复请求先保存协作状态新版本，再基于该最新版本运行。真实几何参数编辑仍通过既有 CAD/规则校验。
- [x] **P1.5 账号及项目权限**：首次本机初始化创建首位管理员；管理员创建账户；scrypt 密码摘要、12小时可撤销会话；项目创建者为 owner，可分配 editor/viewer。项目列表、快照、历史、操作、任务、BOM 与工程文件均执行成员/管理员授权；viewer 写入拒绝；Agent 配置仅管理员可读写。AI 工具提交前重查发起人的项目写权限，权限撤销会停止在途任务后续提交。数据库结构1→2迁移保留设计原文并将已有项目授予首位管理员 owner；越权、迁移与备份回归通过。证据见第5节与 validation.md。
- [x] **P1.6 持久任务与事件**：任务/对话/步骤/租约、暂停/取消/继续、单项目写权、设计提交/操作审计/步骤完成原子性；模拟进程中断后重放工具调用不重复修改。证据见第5节与 validation.md。
- [x] **P1.7 项目生命周期管理**：项目管理页支持成员角色、归档/恢复和永久删除；已有 ARM 临时实例 UI/API 验证项目创建、成员选择、viewer/editor、归档隐藏/恢复和删除。新增隔离后端回归覆盖 queued task 与 running analysis 分别阻止归档/删除，归档隐藏且 `update_design_spec` 返回 `project_archived` 并保留版本，恢复后可写；删除后项目/版本/操作/任务/分析/成员/归档 DB 行清除，版本工件、analysis 工件和任务附件目录均移除。验证见 `docs/validation.md`。
- [x] **P1.8 用户安全管理**：管理员可重置密码并撤销目标账户其它会话（保留当前管理员会话），可删除普通账户；保护管理员和项目所有者，并阻止有 queued/running 任务或 running analysis 的账户删除。删除清理成员关系、任务/分析记录与会话、附件包和分析工件目录，同时保留项目操作审计。隔离 API 回归覆盖 reset、admin/owner/activity 拒绝及彻底删除，详见 `docs/validation.md`。

### P2 通用 CAD 与 STEP（依赖 P1.1、P1.3）

- [x] **P2.1 草图/基准/约束**：当前 Project 保存 XY/XZ/YZ 基准平面与origin、线/弧/圆和尺寸/位置约束；隔离 CadQuery worker 报告自由度与开闭轮廓，冲突约束拒绝提交。真实几何、API版本/回滚及前后契约通过。草图到三维实体在 P2.2 完成；P2.5 提供目标 STEP 零件的矩形/圆轮廓入口，一般参数化草图编辑仍未实现。证据见第5节及 validation.md。
- [x] **P2.2 通用实体特征**：拉伸、旋转、切除、圆孔、抽壳、全边圆角/倒角、阵列/镜像、扫掠/放样均经真实 OCCT 构建并回读 STEP；每类都有失败/退化几何保留当前版本与文件的回归。抽壳限定正Z拉伸体顶面；P2.5 提供 STEP 目标零件的基础矩形/圆轮廓入口，独立约束草图编辑由 P2.8 补齐，面基准与选定边目标由 P2.9 扩展。证据见第5节及 validation.md。
- [x] **P2.3 多零件装配**：当前可生成的壳/盖/器件来源可重复实例化；受控工具支持列出、创建、定位、删除和批量设计变更。位姿围绕来源几何包围盒最小点应用；器件包络参与真实精确距离/干涉，制造件检查实体相交，并回读含重复实体的 STEP。几何网格已变换到项目坐标，视口帧循环不重建 CAD。每装配最多128个实例；无来源采购件/导入件由 P2.4 接入，编辑界面由 P2.5 完成。`make test` 257后端/6求解/189前端通过，`make build` 通过；详见第5节与 validation.md。
- [x] **P2.4 STEP导入**：真实 CadQuery/OCP HTTP 回归证明装配组与多实体名称、父子层级/局部位姿、原生英寸单位转mm、原始文件下载与按修订备份恢复；目标采购件定义上真实切除成功，向现有装配追加文件仅生成一个修订，坏文件/50 MiB上传/节点、面资源上限正确失败。证据见第5节与 validation.md。
- [x] **P2.5 编辑器通用化**：完成装配层级树/特征树、视口选取与高亮、所有已支持特征参数与实例参数面板、XYZ 平移/旋转输入及拖动平移预览；点击参数化特征行聚焦其可用的特征范围并绘制高对比包围框。CAD worker 为可独立构造的特征生成绑定实例位置的包围框；无独立中间 B-rep 的复合操作仍聚焦所属零件。拖动释放后加入待保存编辑，顶部“保存版本”以一次 CAS 提交整批修改，几何操作最多真实 CAD 重算一次。STEP 上传/追加已有入口；目标 STEP 零件的矩形/圆局部草图及拉伸/切除/孔通过单次 `apply_design_changes` 同版提交。列表型参数、草图引用和布尔特征参数均可编辑。该项验收时完整草图编辑未实现，后由 P2.8 补齐；任意 face/edge 特征选择由 P2.9 处理。详见 validation.md。
- [x] **P2.6 自由形参数化根实体**：空白项目可用无依赖的 extrude/revolve/sweep/loft 草图特征创建一个独立制造零件；后续通用实体操作依赖并修改该根实体。项目同步生成 PartDefinition/PartInstance，CAD 输出真实单实体 STEP。前端支持首个矩形/圆形拉伸、XY/XZ/YZ 面和反向方向；Agent 规则不再因缺少专用语义特征就拒绝可组合几何。根实体/支管/两路切除、其它三类根特征、旧壳体与 CNC 路径均经真实 CadQuery/OCP 和 STEP 回归。该项不增加专用三通特征，也不验证流道连通、压接配合、密封或承压。详见 validation.md。
- [x] **P2.7 多个原生参数化零件体**：同项目可有多个无依赖自由形根实体，并可与一个现有 shell 共存。根特征 ID 是稳定 PartDefinition 来源；通用实体特征必须直接依赖且只归属一个根，跨根依赖及跨根 `target_feature_id` 在 Project 与 CAD worker 中拒绝。各根独立使用依赖键重算，重建某根不重算其它根；PartInstance 可重复装配，每个实例保持独立几何，整装 STEP 回读为多个有效实体。前端可选择所属零件或“新建独立零件”，Agent/技能规则已同步。真实 CAD→STEP、重复实例、跨根拒绝、局部重算和浏览器流程通过；CNC stock 与钣金 blank 仍保留各自工艺根约束。测试命令与结果见 `docs/validation.md`。
- [x] **P2.8 交互式参数化草图**：工作台独立编辑器支持新建/选择草图、编辑名称/平面/原点及新增/修改/删除 line/arc/circle，设置 construction，新增/编辑/删除现有 schema 的几何和尺寸约束。所有输入先在本地草稿经 Zod 校验，再经 `create_sketch`/`update_sketch` 暂存及顶部 CAS 保存；重算报告仅从当前设计版本读取。真实 Playwright 流程覆盖 XZ 草图的三种实体、约束、构造几何、半径编辑、删除约束与实体并检查求解状态/自由度/轮廓；`backend/tests/test_sketch.py` 4 passed，含矛盾约束拒绝与版本保持。欠约束草图保存成功。该版采用尺寸表单，不支持视口鼠标绘制；任意局部面基准由 P2.9 扩展。验证详见 `docs/validation.md`。
- [x] **P2.9 任意局部基准与面/边驱动特征**：草图可绑定局部 plane Datum，包括以唯一当前平面 B-rep 面创建、并保存 `topology_source` 的 Datum；求解/CAD 按基准局部位姿生成真实平面 frame。真实非标准平面 cut 与 hole 均经 CAD/STEP 回读。fillet/chamfer 可用视口唯一当前 B-rep 边作为目标，每个特征选一条边；存储来源版本、零件、引用 ID 与指纹，零件/目标、修订与引用均由领域/API 校验，CAD 重建只按完全相同指纹唯一恢复。失效/歧义会拒绝写入或重算并保留当前有效版本；边引用不能跨版本猜测恢复。真实几何/历史 API 回归、Playwright 面选择工作流、前端契约与构建均通过。指纹精度沿用当前六位小数实现；不支持曲面 datum、每个特征多边选择或 STEP 导入件的边圆角/倒角。验证详见 `docs/validation.md`。
- [x] **P2.10 多实体布尔与拆分**：`boolean` 特征以 `{operation, target_feature_id, tool_feature_id}` 和双根 `depends_on` 显式绑定原生自由形根体。Fuse/Common/Cut 把结果写入目标体并从装配移除工具体；Split 必须产生至少两个有效实体，生成基于特征 ID/拆分顺序的稳定 PartDefinition/PartInstance。拆分件实例可单独删除，定义仍保留；下一次重算不复活被删除的实例。CAD 失败原子保留当前版本；目标/工具参与特征来源索引。当前工具体须无附加特征并为单一恒等实例；Split 的目标体也须为单一恒等实例且为最后特征；不接受 shell、STEP 导入体或有局部基准/关节的消耗体。真实 OCCT/STEP、无交集拒绝、重复工具/跨根依赖拒绝、独立根不重算、PartDefinition/Instance 同步及浏览器工作流均通过；详见 `docs/validation.md`。
- [x] **P2.11 通用实体操作补全**：抽壳显式使用唯一当前 B-rep 开口面并支持向内/向外；fillet/chamfer 支持全边、唯一选定边及唯一选定面边界；拔模使用选定面和同零件 axis/neutral-plane Datum。revolve/sweep/loft 增加同体切除；pattern 增加局部 plane 矩形阵列与 axis 圆周阵列，复制凸台融合、复制孔/切除作差集。所有写入经过 domain/API 和 CAD worker 两层校验零件归属、依赖、版本与唯一拓扑；失效/歧义/退化/无实际体积变化均原子拒绝。真实 OCCT 与 STEP 回读覆盖选面抽壳（双方向）、面边界圆角/倒角、拔模、3种轮廓切除、矩形/圆周加料阵列和圆周孔阵列；浏览器完成视口选面流程。历史参数继续按 add/inward/linear 与 legacy +Z 顶面默认值读取。定向后端 12、完整草图特征 28、P2.6/P2.9/P2.10 兼容回归15通过；Vitest 167、Playwright 1、生产构建通过。具体命令和限制见 `docs/validation.md`。选面编辑限原生 shell/自由形根，不支持导入 STEP B-rep；不替代模流、侧抽和制造性评估。
- [x] **P2.12 通道切削连通性与接口尺寸验收**：同一原生零件的 `cut`/`hole`/减材 `revolve`/`sweep`/`loft` 可按 `channel_group_id` 汇总实际移除体积，OCCT Fuse 统计连通分量；B-rep 边界交集并对最终实体作外向射线检查，统计仍与外界连通的开口。可设置一次组级目标端口数；各唯一 `channel_port_id` 绑定一个来源特征，只在它唯一映射一个开口时比较目标通径及承口直径/长度，来源索引保留 `feature_id/sketch_id`。同版规则分别报告 `geometry.channel_cut_connectivity`、`geometry.channel_external_port_count`、`geometry.channel_interface_dimensions`；过期版本、内部盲孔、被覆盖开口、歧义的双端 cutter、阵列/镜像副本及无法解析的非圆柱尺寸均为 fail 或 not_checked，不会猜测为通过。真实 CAD/API 覆盖连通/断开、双端开口、内部盲孔、封盖、尺寸匹配/失配、唯一映射与镜像；STEP 回读后尺寸仍一致；Playwright 验证字段入口。结果绑定 `geometry.design_version`，只验证 CAD 名义几何；不代表制造公差、标准符合、流量、密封/压接或耐压。详见 `docs/validation.md`。

### P3 AI 主流程（依赖 P1 与 P2 的基础建模）

- [x] **P3.1 需求创建与持久对话**：空白/外壳模板新建、明确需求提取、澄清问题/答复/用户确认假设的版本化保存、刷新续聊与当前唯一 Project 绑定通过。空白首个壳体经真实 OCCT/STEP 回读。验证见第5节及 validation.md。
- [x] **P3.2 工具编排与自动修复**：Agent 写入前读取动态能力、需求、规格、特征、几何与检查；草图/装配变更读取对应结构。关联修改批量提交，CAD 结果回传同版检查。修复预算最多三次并持久化；达到上限停止后续写入，报告工具代码/规则编号并保留当前有效版本。`make test` 与生产构建通过；详见第5节及 validation.md。
- [x] **P3.3 人工辅助交互**：UI 显示任务阶段、同版修改说明和安全暂停/取消/继续状态；锁定沿用服务端保护；对话仅呈现 user/assistant 文本。前端状态回归与契约构建通过，详见 validation.md。
- [x] **P3.4 真实模型验收**：2026-10-27 使用管理员配置的 `gpt-6-luna` 在隔离临时项目完成真实请求；基于当前需求将壁厚从2.0改为2.7、再改为2.9，经历两次真实 CAD 重建和同版制造检查（各25项 pass、8项 not_checked）。第二轮模型先给出一次无效工具参数，随后纠正并提交成功；项目版本 v1→v2→v3。API key 未回显，测试项目与配置副本均已清理。具体输出见 validation.md。
- [x] **P3.5 参数资料与视觉附件输入**：设计助手接受常见图片、办公文档和参数文件；服务端限量解析并保留可用来源信息，图片作为视觉输入；持久任务暂停/恢复保留附件，任务结束后清理。API、解析器、模型 payload、前端上传和任务生命周期定向回归通过。扫描 PDF OCR 与旧版 Office 格式不在当前支持范围，详见 validation.md。

### P4 四种工艺（依赖 P1.2、P2；四条路径可并行）

- [x] **P4.1 注塑基本结构**：壳/盖/筋/柱按正Z生成几何拔模；盖板从柱位置派生间隙孔，校验孔边界和互相干涉。可编辑的螺钉杆径、头径、长度、最小孔内长度及盖孔径向增量用于配孔/头部覆盖/啮合长度几何检查。默认值只是示例，不代表标准螺钉或材料设计值；螺纹强度、夹紧力、防松、缩水/翘曲和模具验证保持未检查。真实 OCCT/STEP、失败回滚及项目规则测试见 validation.md。
- [x] **P4.2 注塑补全与DFM**：定位销及壳壁配合孔、可选密封槽、简单悬臂卡扣/侧壁窗口和开孔均经真实 CAD；检查壳盖定位配合、卡扣实体干涉、正Z直抽与侧抽/倒扣风险、筋厚不高于壳壁厚。`make test` 282后端/6求解/198前端通过，`make build` 通过；卡扣挠度/疲劳/保持力、密封、材料/纹理拔模适用性仍未检查。证据见 validation.md。
- [x] **P4.3 CNC三轴铣钻**：空白 CNC 项目建立单个矩形毛坯，添加多深度圆角腔槽（可组成台阶）、通孔/盲孔和可选沉孔；真实 OCCT/STEP、同版检查覆盖顶面 +Z 方向、刀具刃长/直径、内角半径、保留壁厚与孔边距。装夹、刀路碰撞、切削参数及表面质量未检查。`make test` 283后端/6求解/199前端通过，`make build` 通过；当前扩展测试另定向通过。证据见 validation.md。
- [x] **P4.4 钣金折弯实体**：空白项目可建恒厚矩形平板，四边生成 90°圆柱弯曲法兰并支持向上/向下；真实 CAD 组合覆盖 L/U/Z、四边带角部避让托盘、板面圆孔和圆角槽，STEP 重读为单一有效实体。当前规则检查角部避让、板边距和同版几何；不验证回弹、裂纹、最小成形半径及具体模具。`make test` 284后端/6求解/200前端通过，`make build` 通过。证据见 validation.md。
- [x] **P4.5 钣金展开**：当前规格可记录 K 因子、牌号、板厚、内弯半径及资料名称/版本/URL/获取日期；牌号去首尾空格并忽略大小写后比较，板厚/半径容差为 1e-7 mm。固定 90°折弯按 BA=π/2×(Ri+K×t) 生成平面轮廓及 BEND_UP/BEND_DOWN 折弯线，DXF 用毫米单位并含 CUT/BEND_UP/BEND_DOWN 图层。同板边法兰展开区间重叠时检查失败且不生成 DXF。文件大小/SHA256 与设计修订绑定，下载校验记录；缺来源 not_checked、不生成文件，参数不匹配或法兰重叠 fail。真实 OCCT 项目、DXF 图层/单位/孔槽轮廓、来源公式、重叠拒绝、错误阻止导出、备份摘要与历史修订下载均已验收；用户录入的来源资料未独立验证，孔槽与折弯区相交/距离、回弹与成形能力未检查。`make test` 285后端/6求解/201前端通过，`make build` 通过；见 validation.md。
- [x] **P4.6 FDM**：当前 Project 增加用户可配置的 `z_up/x_up/y_up` 打印姿态、设备包络、最小参数化壁厚/细节与最大悬垂角。真实 FDM STL 按姿态旋转并落到 Z=0，STEP 保持设计坐标；参数化壳壁/底板/筋/柱/开孔做阈值检查，打印包围盒与设备比较，网格向下三角面法线估算支撑需求。超包络、薄于阈值或需要支撑会失败；缺参数显示 not_checked。不生成支撑或 G-code。代表壳体经真实 CAD 和二进制 STL 闭合边检查；悬空桥接样件检测出支撑需求。壁厚/细节不扫描任意 B-rep，悬垂不替代切片器；材料各向异性、收缩、翘曲、层高及打印质量仍未验证。`make test` 287后端/6求解/202前端通过，`make build` 通过；见 validation.md。
- [x] **P4.7 四工艺集成验收**：零件级工艺/材料快照、目录、版本化 BOM、FDM 定向 STL、CNC 顶面腔槽/沉孔与独立 STEP，以及 STEP 钣金件显式平板、法兰/孔槽和同版 DXF 已接通。真实混装验收以注塑外壳为根装配，追加 CNC、FDM、钣金 STEP 零件；BOM 包含四工艺，整装 STEP 回读为 5 个有效实体，3 种零件文件可在同版下载。钣金缺来源时不生成文件且为 `not_checked`，半径不匹配时为 `invalid_data` 并拒绝下载；CNC 刀长/刀径不适配显示失败。参数不从 STEP B-rep 推断；工艺原生特征缺失时保持 `not_checked`。装夹/刀路、折弯来源真实性与成形能力仍未验证。证据见 validation.md。

### P5 机构与动力学（依赖 P2.3、P0.5–P0.6）

- [x] **P5.1 关节与驱动**：当前 Project 为 PartDefinition 保存命名 point/axis/plane/frame 基准，在 PartInstance 间定义 fixed/revolute/prismatic 关节；固定两端要求 frame，运动关节用 axis/frame。支持单位受约束的限位和常量位置/速度/力/力矩设定。`list_assembly` 派生图拓扑开链/闭环/孤立实例，明确不是运动学求解。基准或实例删除会将关联关节保留为 invalid，用户可重新绑定；批量写入原子版本提交，几何不重算而同版重绑。前端具备基准/关节创建编辑删除入口，Agent 写入要求先读取装配。API/数据边界、失效和闭环拓扑回归通过；详细边界见 validation.md。
- [x] **P5.2 Chrono任务**：CAD 实体给出纯几何质心/惯量，同版制造材料密度转换为 SI；持久分析绑定设计修订、材料修订与输入摘要。独立 PyChrono 10.0.0 worker 接入重力、fixed/revolute/prismatic 常量驱动、线性/转动弹簧阻尼，输出初始与后续时刻的质心位置/速度/加速度、角运动及关节/弹簧反力；初始未求解反力为 null。Worker 限制 2,000 步、128实体/关节、64弹簧和45 MB结果，并支持取消、120秒容器超时、失败持久化及重启标记。P5.2 的真实 API+OCCT 自由落体、扭矩关节与弹簧响应通过；闭环/奇异与约束响应由 P5.4 单独验收。接触碰撞、复杂机构拓扑及目标服务器部署仍未验证。详见 validation.md。
- [x] **P5.3 轨迹和干涉**：Chrono 完成后从来源设计修订重建同版 B-rep；按质心平移与旋转 SLERP 更新实体位姿，使用精确距离/相交体积和 AABB 下界，并按最大表面位移细化采样。报告近距、采样碰撞时刻、最大重叠、初始穿透、采样数量/覆盖及次数上限；覆盖截断时无碰撞为 `inconclusive`，B-rep 检查失败为单独 `failed`。全套回归234后端、8求解脚本、133前端通过；真实 PyChrono API + CAD 完整覆盖返回同版 `near`，真实 OCCT 两块体穿越检出0.375s采样碰撞，旋转上界/初始穿透/预算截断通过。仅为离散采样结果，不构成连续无碰撞证明。详见 validation.md。
- [x] **P5.4 数值验收**：真实 PyChrono 10.0.0/Python 3.12 worker 对单自由体 F=ma/τ=Iα 在 dt=1/0.5 ms 下通过；四连杆与曲柄滑块在 dt=2/1 ms 下，解析末位姿最大误差分别为 `1.4814e-7 m`/`4.3595e-8 m`，步长减半位置变化 `1.2640e-5`/`4.9581e-6`。无关节自由体正常响应；固定约束与驱动冲突在 0.002 s 返回枢轴残差失败，伸直奇异四连杆在 0.011 s 返回残差失败。生产 worker 用 MINRES 500 次迭代/1e-10 容差，对每个输出时刻限制关节位置残差≤0.1 mm、轴/固定方向偏差≤0.5°，终点转动速度与命令偏差≤max(1e-4 rad/s,2%)；不是任意机构自由度或约束秩诊断。证据及复跑命令见 validation.md。
- [x] **P5.5 装配配合求解**：`Project.mates` 提供版本化点/面重合、同轴、距离、角度配合及明确的父/子实例 Datum 引用；支持 plane-plane、point-plane、point/frame 原点和 frame-frame 重合。用户显式锁定实例作为锚点，SciPy least-squares 以有限差分 Jacobian 报告局部 DOF；位置/角残差超限报冲突，约束冗余报过约束。只有求解成功、残差合格、局部满秩且无冗余才写回未锁实例并重算真实几何/STEP；其它状态完整保留原位姿。报告绑定 source/design version；mate、datum、实例或其它设计修订会清除旧报告，删除引用对象会将 mate 保留并标为 invalid。工作台支持配合 CRUD、显式锁定及状态/残差展示；mate 写入走待保存列表与原子批量 CAS。真实三实体装配 STEP 回读、初始/写回位姿、后续 `prepare_dynamics` 同版输入、点/面/平面重合、同轴/距离/角度欠约束、冲突、重复过约束、锁定保护和失效/CRUD 均通过；Playwright 走通 UI 到真实求解。每次最多16个移动实例和256个 mate；满秩仅表示局部唯一，不是全局唯一；Mate 不作为 Chrono 运动关节。测试命令与限制见 `docs/validation.md`。

### P6 线弹性静力（依赖 P2、P0.5–P0.6；载荷衔接依赖 P5）

- [x] **P6.1 材料/边界/网格**：来源弹性物性与非 bulk 各向同性确认、版本绑定的精确零件 STEP、命名全局平面边界、C3D10 Jacobian/元素预算及实际厚度向边跨距均有真实 Gmsh 验收。定向 8 项后端测试和完整 `make test` 通过；真实拉杆网格证据、命令与范围见 `validation.md`。静力求解/API/结果 UI 不在本项范围。
- [x] **P6.2 CalculiX任务与可视化**：当前唯一 `Project` 新增持久 `analysis_runs.analysis_type=static`，数据库结构为5；静力与 Chrono 共用项目级/全局求解槽。受保护 API 提供提交（202）、摘要/详情、取消和同版 `field.bin` 下载；运行/完成/失败/超时/取消记录冻结设计修订、材料修订、输入摘要及错误，重启时将中断项记为失败。独立 Gmsh 4.15.2 生成 C3D10，CalculiX 2.23 执行线弹性静力单步；支持固定/分量位移、压力、分布力/力矩，校验积分点应力、全节点位移/反力、支承平衡与收敛增量。异常枢轴/奇异矩阵失败；峰值近选定边界时给出细化诊断；没有来源允许应力则不算安全系数。零件面板可配置边界并显示峰值、位移、反力、平衡和同版应力云图；过期结果不覆盖当前几何。真实 HTTP→CAD→Gmsh→CalculiX 拉杆为11,077个 C3D10，力/力矩平衡误差分别 `6.88e-10`/`2.45e-9`；全量 `make test` 为244后端/16求解器/135前端通过，生产构建通过。当前只验一个矩形合成拉杆；边界只按全局轴对齐包围盒面选取，没有网格收敛，不把求解器完成当作强度合格。详见 `validation.md`。
- [x] **P6.3 动力载荷衔接**：当前静力请求支持 `dynamics_snapshot`；用户逐时刻选择完成的同版 Chrono 记录并为目标件的关节反力、力/力矩驱动、线/转动弹簧指定命名 region。服务重验设计、材料修订和 Chrono 输入摘要；同一静力记录冻结精确输出时刻载荷。子侧反力按 Chrono frame 转到世界再转入目标件初始参考坐标，父侧取反。D’Alembert 输入为 `m(g-a)` 与 `-(Iα + ω×(Iω))`；接地关节反力只绑定为支承并省略，由静力支承重算。Gmsh/CalculiX worker 按实际网格面分布连接 wrench 并校验全局平衡。真实三体 HTTP→CAD→PyChrono→Gmsh→CalculiX 算例覆盖接地 fixed joint、非接地 revolute 反力、0.001 N·m 驱动和线性弹簧；452 C3D10，力/力矩误差 `0.005805`/`0.0008893`。同一 Chrono 来源的0.01s和0.02s两份独立静力 run 均完成；旋转惯性/陀螺项、坐标与符号另有定向回归。完整 `make test`：246后端/18 solver/135前端通过，生产构建通过。已验收 P6.3 载荷映射与全局平衡；P6.4 单独负责解析解、网格收敛和等效静载对照。局限：旋转惯性按体积权重保等效合力矩，不是逐单元体力场；样件有限，不代表通用机构工程精度。见 `validation.md`。
- [x] **P6.4 静力数值验收**：真实 C3D10/CalculiX 100×10×10 mm、45钢拉杆在100N轴向载荷下，中段积分点应力1.000MPa与名义值一致，场文件端到端伸长误差0.328%，支反力误差<1e-7；悬臂1N横向载荷的解析端质心位移 `1.94175e-6m`，三档网格结果误差≤0.165%，最后两档变化0.074%。网格为452/1,592/3,604 C3D10；远离夹持边界的截面积分点应力按其实际采样坐标对照 Euler–Bernoulli 误差≤2.36%，最后两档归一化应力变化0.302%；表面节点平均场仅用于显示，不替代积分点应力。三个载荷算例的力/力矩平衡均<1%。真实动态三体快照与等总力/力矩的直接静载比较，支承反力差0.066%/0.010%；两者均未给无来源的材料允许应力，安全系数为 null。范围仅为矩形拉杆/悬臂和一个动态快照，不能外推复杂零件工程强度；结果见 `validation.md`。

### P7 优化与工程交付（依赖相应 CAD/工艺/分析能力）

- [x] **P7.1 完整方案候选**：候选 run 保存 `project_id/design_version/source_project_sha256/input_sha256`、变量、约束、指标定义/权重、种子/数量及完整候选 `Project` 设计字段快照摘要；CAD preview 与同版检查单独保留。输入 SHA 覆盖来源、搜索范围、种子/数量、约束和目标权重；不可行方案不评分。`apply_candidate` 核验候选来源与摘要、当前版本、可行性、参数锁；随后复用 `apply_design_changes` 的 expected_version CAS、CAD/规则重算和幂等事务，操作历史绑定候选 run/id/SHA。前端应用按钮使用该入口。真实 workflow 产生12个候选、应用有效候选、重导出STEP验证实体/体积、同请求重放及旧 run 拒绝通过；确定性回归与全量套件通过。候选搜索范围仍限 shell，联合变量由 P7.2 扩展；不支持由记录的候选 preview 直接覆盖生产几何。详见 `validation.md`。
- [x] **P7.2 联合参数搜索**：候选变量覆盖 shell、component XY、boss、rib、opening；用户选择当前同版动力 run 后才加入有界 `joint.<id>.drive.value` 搜索。可选 Chrono 约束对每个可行候选重跑动力与同版轨迹，要求完整 `clear`；可选 CalculiX 约束用所选静力 run 的边界/载荷模板重跑候选网格并检查用户 MPa 限值。约束来源/限值/预算参与输入摘要；分析失败、超时、超预算、碰撞/近距、采样不完整或应力超限均不可行且不评分。仿真约束最多2个候选，共享300秒求解预算；没有显式选择不启动求解器。`apply_candidate` 通过原批量 CAS 入口同时提交特征与关节，并返回变更关节 ID。真实隔离 API/CAD/Chrono/CalculiX 回归中2个候选均完成完整11点 `clear` 轨迹及100N静力重算；von Mises 0.004843/0.004280 MPa，均低于100MPa上限。候选2驱动值0.1→-4.031，应用到版本8，STEP 回读有效且体积一致。服务模拟失败门槛回归和全套验证通过；真实样件与复跑命令见 `validation.md`。
- [x] **P7.3 可解释比较**：候选对比显示估算质量、原料成本、空间利用率、非器件参数化特征数量和综合评分；run 可展开查看每个指标口径、权重和硬约束。复杂度明示不等于制造难度/关节复杂度，当前搜索不增删特征时此值在 run 内恒定；不虚构完整制造报价。`make test` 和 `make build` 通过，界面具体内容及限制见 `validation.md`。
- [x] **P7.4 工程图与PDF**：2026-10-27按已确认的设计评审级契约验收：同版真实 STEP 三视图/尺寸/纸面比例、十类参数详图、材料/工艺/检查和同版分析摘要、完整参数/草图/基准来源索引、局部线性/角度公差和四种有限 GD&T 来源、唯一 STEP 局部投影与歧义回退、账户/修订/STEP/PDF SHA绑定批准。修复同版有效分析被最近20项截断的问题，封面三视图纸面比例数值校核通过。实际条件、全部支持边界、历史条目与完成证据见 [工程图验收矩阵](drawing-acceptance.md) 和 validation.md；保留来源未自动核验、GD&T不作几何验算、未支持目标只列索引及仅设计评审的限制。
- [x] **P7.5 当前JSON导入和BOM**：导出/导入使用当前严格 `schema_version: "1.0"` Project；STEP 原始源以 base64 内嵌并按 ID/大小/SHA-256 核验。导入新建 v1、重新运行真实 CAD 与检查，并经同版结构化/CSV BOM 核验实例数量、零件材料/工艺和未知采购件质量；未知字段、凭据字段、任意路径、无效来源/CAD均拒绝，失败不写入部分项目或更改来源。测试与限制见 `validation.md`。
- [x] **P7.6 编辑与交付完善**：尺寸标注（P7.4 已验收）、显示网格剖切封口、精细实例坐标、全设计输入历史差异及 STEP/STL/DXF/PDF/JSON/BOM 修订绑定已有实现/证据。2026-10-28 完成 B-rep 定位闭环：真实 CAD 为每个零件生成修订/零件绑定的面/边引用与 mesh 映射；重复签名拒绝唯一选择。编辑器可把唯一当前引用保存为位置标注；元数据修订同步重签引用，几何重算后标注留作旧修订来源索引。PDF 从同版 STEP 唯一匹配目标并生成参考坐标引线；历史版本继续指向原实体。真实 CAD、PDF、歧义、修改失效、历史快照、手动保存批次及临时浏览器中的面/边选择与图纸 PDF 导出回归通过。指纹仅供当前修订使用，不自动跨版本重绑定；浏览器验收数据已清除。详见 `validation.md`。

### P8 私有部署与发布（依赖 P1–P7全部对应功能验收）

- [ ] **P8.1 Linux部署**：TLS、私有卷、秘密配置、固定运行环境、迁移/备份恢复、无显示器CPU运行。
- [x] **P8.2 任务可靠性**：五个真实 Chrono 任务同时提交、双重计算槽；真实取消/超时、进程崩溃隔离、断线/重启状态恢复与重复请求拒绝均有实测，详见 `docs/validation.md`。
- [x] **P8.3 自动化全流程**：GitHub Actions 完整测试/构建/Playwright 浏览器关键流程及 GD&T PDF 文本读回均通过；后端套件覆盖权限与旧库迁移，详见 `docs/validation.md`。
- [x] **P8.4 性能与发布验收**：同版四工艺+机构+静力完整交付以及 1/2/5 项目并发下的排队和资源曲线完成；报告保留真实失败/未验证状态，未伪报产品工程合格，详见 `docs/validation.md`。

P8 验收进度（2026-10-28）：P8.2–P8.4 已验收，P8.1 仍未完成，因为公开 Ubuntu ARM64 主机没有独立挂载的数据卷。公开 systemd 服务现使用 Neoverse-N1 锁定 runtime；实际 ubuntu 服务用户环境的隔离 API 完成同版 Chrono（6 samples）与 CalculiX（1,480 nodes /747 C3D10），field 下载46,660 bytes。正式库备份与新目录恢复经当前脚本验证，SQLite完整性通过且 project/user/version 记录数相同；备份与正式库均在 /dev/sda1 根卷，不能证明独立磁盘故障恢复。data 目录0700、模型配置0600；HTTPS health与允许/拒绝来源检查通过，production_validated=false 保持。P8.2 五任务/双槽与故障恢复、P8.3 Actions 40676018486（468 backend、19 solver、160 frontend、Playwright通过）及 P8.4 同版综合交付和1/2/5项目资源曲线均有证据，详见 docs/validation.md。

## 4. 统一验收门槛

| 方向 | 通过条件 |
|---|---|
| AI闭环 | 真实模型做四工艺代表件及一个混合机构；含澄清、修复、人工锁定、续聊/续做与导出 |
| CAD | 旧工程迁移、批量回滚、增量重算；STEP实体/体积/边界回读、STL闭合、DXF单位/图层/轮廓 |
| 工艺 | 非法组合、倒扣风险、刀具不可达、展开重叠、打印超包络/薄壁可定位；未知不标通过 |
| 动力 | F=ma、tau=I*alpha基础响应误差≤1%；小角度摆等≤2%；时间步减半峰值变化≤2% |
| 静力 | 拉杆应力/伸长误差≤1%，悬臂位移≤3%；三级网格末两级位移变化≤2%、非奇异应力≤5%，反力平衡误差≤1% |
| 衔接 | 偏心载荷的坐标/单位/力矩守恒，动力快照与直接等效静载结果一致 |
| 一致性 | 过期候选、人工与AI竞争、重复请求、提交前后崩溃不能覆盖新版本或重复修改 |
| 团队 | 所有项目资源隔离；五任务按资源排队；取消/超时/重启正确恢复且互不污染 |

## 5. 完成证据与工作日志

以下内容按原日期保留阶段实施/验证事实。其中出现的 v1/v2 路径、模型或旧数据转换只说明当时源码及验证对象；它们不再形成当前产品契约、兼容目标或后续功能要求。当前只继续维护一套 Project/API 模型。

### 2026-10-19：P0 收尾与 P1.1 验收

- P0.3/P0.4：修复可借 `writable_schema` 将触发器伪装为 `sqlite_hidden` 的过滤绕过，比较完整已知schema并在每次启动验证；新库/旧库/当前版本/拒绝/回滚回归通过。备份与恢复使用新目录，SQLite结构版本1不改变设计原文。
- 真实恢复：`sh scripts/test-backend.sh -q .artifacts/test_p0_recovery_acceptance_20261019.py`，1 passed/5.24s；证据 `.artifacts/p0-recovery-acceptance-20261019.json`。1项目/4版本/6操作/1候选记录不丢失，4 STEP实体/体积正确，3候选真实重算。原库DB/WAL/SHM/文件hash前后一致。
- P0.5/P0.6：`python3 .artifacts/solvers/linux/run-container.py --offline /solver/chrono/bin/python /evidence/verify-linux-20261019-complete.py` 返回0；恒力/恒力矩最大误差0.1%/0.05%、步长减半变化约0.049975%；拉杆998节点/433 C3D10，伸长、应力、反力误差均低于1%。16项证据哈希复核通过，细节及运行范围见 [求解器基线](solver-baseline.md)。
- P1.1：v2元数据/只读API、v1原文和几何来源、文件索引、旧坐标恒等实例、重复实例及显式基准；坏来源/旧版本/不支持的装配/损坏文件拒绝。前端同步严格验证，401重试保留v2历史路径；新schema按需加载，不增加当前v1编辑器启动负担。
- 真实前后契约联验：`sh scripts/test-backend.sh -q .artifacts/test_p1_v2_acceptance_20261019.py`，1 passed/3.61s；再由 Vite SSR 加载实际 `schema_v2.ts` 解析2个真实HTTP响应，字段无丢失、100码点名称/1000码点原因通过。结果 `.artifacts/p1-v2-contract-acceptance-20261019.json`，数据来自新建默认模板，无用户项目/凭据入fixtures。
- 最终 `make test`：177后端/6脚本/83前端通过；`make build`通过。日志 `.artifacts/test-suite-20261019.log`；详细验收、已知提醒和未覆盖范围追加至 validation.md。

### 2026-10-19：P1.2 材料目录、制造快照与BOM验收

- 补齐并核验18条材料记录，覆盖注塑6、CNC 5、钣金4、FDM 3；每条均保存来源 URL、获取日期和SHA256。18个摘要均与 `.artifacts/material-sources/` 中对应的本地资料快照逐项匹配。常见价格和厂家设计允许值无来源时不填。
- 新增 INEOS Terluran GP-35 ABS、Borealis HG385MO PP、45钢研究来源、JFE SGCC目录和 5052-H32 参考数据。PP数值为厂家典型值且不用于规格工作；45钢记录注明数据是研究模型输入；SGCC无指定镀层/基材状态，密度和弹性数据保留为空；5052-H32来源明确标注典型数据不可用于设计。
- 材料/工艺目录和BOM读取都要求会话。制造材料与工艺一致；材料数据作为版本快照保存。BOM从同版零件体积和实例数计算质量，只汇总已知质量，保留采购件/缺失物性未知；FDM全CAD体积估算带有填充警告；成本逐行保留币种并标记为原料估算。
- CadQuery真实STEP样件覆盖重复实例、多个工艺的质量、体积合计和跨币种成本；HTTP集成覆盖材料快照来源、目录鉴权、指定历史版本BOM和旧v1原文保留。备份/恢复后旧材料版本与新版本各自保持不变。
- 验证：`make test` → **213 passed**、求解脚本 **6 tests OK**、前端 **184 passed**；`make build` → TypeScript/Vite通过（1.29s）。保留 1 条 Starlette/httpx 弃用提醒及主包 852.36kB 提示。
- 边界：材料目录不是工艺CAD支持。仅现有注塑外壳模板被标为可用；CNC、钣金、FDM仍未实现。v2仍无HTTP写入器，native CAD体积只能来自可信CAD流程；本阶段没有用户界面材料选择或新的物性来源管理入口。

### 2026-10-19：P1.3 原子设计变更验收

- 在 `/api/v1/projects/{id}/tools` 接入 `apply_design_changes`，允许最多50项已支持的规格/特征写入。复用现有单项变更校验函数；整批参数与最终特征图通过校验后只执行一次CAD/规则计算，再用一次expected_version CAS保存。无新增表或迁移。
- 历史事件保存幂等键SHA256、请求SHA256、来源版本及修改特征ID，不保存原始幂等键。完全相同的请求重试返回当前项目和原版本回执；复用key但修改请求返回409；不同key使用旧expected_version也返回409。并发重复请求即使重复计算，CAS仍只允许一个版本提交。
- AI工具目录与系统提示已加入批量调用；底层仍复用AI不能确认删除的服务端检查。前端参数面板仍是逐项操作，本任务未增加批量编辑控件。
- Fast deterministic regression: `sh scripts/test-backend.sh -q backend/tests/test_domain_service.py backend/tests/test_api.py` → **36 passed**。覆盖一次构建/版本提交、CAD失败回滚与临时目录清理、版本冲突、同键重放/冲突、并发重复请求及批量删除权限。
- 真实验收：HTTP批量修改真实外壳尺寸约束、壳壁和PCB位置；产生单个新版本；CadQuery回读STEP，实体有效、实体数和体积与该版本协议一致。相同请求重放未创建第三版。
- 最终检查：`make test` → **217后端、6求解脚本、184前端通过**；`make build` → TypeScript/Vite通过（1.27s）。保留现有 Starlette/httpx 弃用提醒和主包体积提示。

### 2026-10-19：单一开发版本决策与 P1.4 参数锁/人工接管

- 文档现明确：项目只维护一个正在演进的开发版本，不做旧 API/设计 JSON 向后兼容；`current_version` 仅为设计修订号。该日源码曾有 `/api/v1` 与早期只读 `/api/v2` 路由及旧快照适配；这些原型已在 2026-10-20 删除，当前只有 `/api/v1`。
- `Project` 保存 `locked_parameters` 和 `ai_paused`。`set_parameter_locks` 仅允许用户锁/解锁现有特征参数；锁路径经 Project 模型校验，删除特征会清理对应锁。AI 更新被锁参数返回 `parameter_locked`，未知参数路径在服务端拒绝；AI 仅能删除用户明确排除且能力 schema 指定的 component。
- 人工参数修改、批量修改、恢复和锁调整会暂停 AI。暂停时 `/agent` 拒绝新调用；显式 `resume: true` 先保存协作状态新版本，再从该最新版本运行。恢复及锁调整不重建几何，只把已验证几何/检查绑定到新修订号；真实参数修改仍正常 CAD 重算。前端参数面板支持按特征批量锁定/解锁，并显示人工接管状态。
- 运行中的模型 HTTP 请求不支持主动取消；服务端版本检查和最终快照检查拒绝接管期间的后续写入及陈旧响应。该取消能力留待 P1.6 持久任务。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_domain_service.py backend/tests/test_api.py` → **40 passed**；`cd frontend && npm test` → **185 passed / 6 files**。
- 最终验证：`make test` → **221 backend passed / 1 warning，6 solver tests OK，185 frontend passed**；最终 `make build` → TypeScript/Vite通过（2.44s），JS 853.41kB / gzip 228.76kB。构建保留 bundle >500kB 提醒，后端保留 Starlette/httpx 弃用提醒。
- 没有启动 Web 服务、Podman VM 或后台任务，没有修改 `.local-data/`。本地源码无 Git 元数据和 CodeGraph 索引。

### 2026-10-19：P1.5 账号与项目权限

- 首次管理员初始化只在账号表为空时成功；用户名唯一且不区分大小写，密码至少12字符。密码使用 scrypt 摘要保存，不记录明文；随机会话 token 只以 SHA-256 摘要保存，12小时过期，注销会删除会话。未提供默认管理员或默认密码。
- 管理员可创建普通账户；新建项目的用户同一 SQLite 事务获得 owner。owner 可分配 editor/viewer，owner/editor 可写，viewer 可读。管理员可访问全项目并管理成员，owner 不能从成员管理接口移除或降级。
- 项目快照、历史版本、操作、内存任务、BOM、v2原始快照和工程文件均按成员/管理员授权；viewer 写入被拒绝，Agent 配置仅管理员访问。Agent 请求携带发起人 ID，工具调用与 CAD 提交前重查项目权限；成员被移除后在途模型请求的后续写入被拒绝。
- 前端增加首次管理员/登录页、sessionStorage 会话、管理员账户管理、owner 项目成员管理和退出入口；viewer 可读项目但前端禁止编辑操作。
- SQLite 结构升至2，新增 users/sessions/project_members。迁移只加权限结构，不转换设计 JSON；首次管理员初始化为已有项目赋予 owner。备份工具可先验证并备份结构1数据库，再执行迁移；恢复仍使用新目录。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_auth.py backend/tests/test_store_migrations.py backend/tests/test_api.py backend/tests/test_api_v2.py backend/tests/test_materials.py backend/tests/test_workflow.py` → **87 passed，1 warning**；迁移前备份回归 `sh scripts/test-backend.sh -q backend/tests/test_backup.py::test_version_one_database_can_be_backed_up_before_account_migration` → **1 passed**。
- 最终验证：`make test` → **229 backend passed，1 warning，31.70s；6 solver tests OK，0.029s；186 frontend passed / 6 files，360ms**。`make build` → TypeScript/Vite 通过，1.34s，JS 862.03kB / gzip 230.81kB。
- 未迁移实际 `.local-data/`；所有数据库迁移回归使用隔离测试目录。未启动 Web 服务、Podman VM 或后台任务。

### 2026-10-19：P1.6 持久任务与事件

- SQLite 结构升至3，新增 `design_tasks`、递增 `task_events`、`task_steps` 和每项目单个 queued/running 任务约束。结构1/2迁移只添加任务表，不改已有账号或设计快照；备份程序可识别结构1/2/3。仅测试隔离目录执行迁移，未触碰 `.local-data/`。
- `POST /projects/{id}/agent` 返回202和任务ID；项目成员可轮询任务与递增事件，并暂停、取消、继续。服务启动后会领取排队任务；运行中每5秒续租，租约30秒，正常关闭会释放回队列，异常退出后租约到期会重新领取。权限在任务发起、模型响应检查及每次工具写入前重查。
- 每个工具调用及参数先持久化。版本快照、`operations` 审计行、任务步骤完成和对应事件由同一 SQLite 事务提交。模拟CAD变更已提交而工具响应尚未写回时中断进程，重启后从保存的模型工具调用继续，复用已完成步骤，验证只生成一个新版本和一条写入审计。
- queued/running 任务持有项目写权；同项目第二个任务被拒，人工直接写入在保存时返回 `project_busy`。暂停/取消请求在模型或CAD返回后的安全点生效；若CAD已运行，等待其返回后丢弃未提交结果。人工修改后继续会从最新修订重新规划。此阶段不强杀CAD子进程，真实超时终止留在P8。
- 前端改为提交后轮询任务/事件，支持暂停、取消、继续；刷新页面可重新挂接活动任务并恢复最近一次已完成对话。
- 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_tasks.py` → **6 passed**；另由完整 suite 覆盖 HTTP/真实 CAD workflow、账号越权、备份及迁移。`make test` → **237 backend passed，1 warning，32.19s；6 solver tests OK，0.030s；186 frontend passed / 6 files，354ms**。`make build` → TypeScript/Vite通过，1.21s；JS 868.40kB / gzip 232.30kB。
- 未启动 Web 服务、Podman VM 或后台任务；未迁移 `.local-data/`。下一项 P2.1 草图/基准/约束。

### 2026-10-20：P2.1 草图、基准与约束

- 当前 Project 新增严格校验的 `sketches`。每个草图有标准平面 `XY/XZ/YZ`、全局 mm datum origin、线段/三点圆弧/完整圆及 construction 标记。约束含 fixed/fixed_point/coincident/angle/length/distance/radius/orientation/arc_angle，所有引用校验到同草图的唯一 entity id；当前每草图64实体/128约束、每项目512实体/1024约束上限用于保护数值求解器。
- 新增隔离 CAD worker 求解器复用 CadQuery 2.8.0 的约束优化；有限差分约束 Jacobian 秩给出剩余自由度，OCCT Wire.combine 验证轮廓闭合。闭合矩形+独立圆弧、欠约束圆、开放圆弧和“固定后再改长度”冲突均有真实 CadQuery 验收；冲突/无效草图导致 geometry_failure，保留原项目版本和原 STEP。
- `GeometryResult.sketch_reports` 绑定同一 CAD 设计版本；项目快照加载会校验报告 ID 集合与草图定义相同。`create_sketch/update_sketch/list_sketches` 进入受控项目工具与 AI 工具目录，前端严格解析草图和求解报告。草图已用于 P2.2 实体特征；P2.5 能从 STEP 特征对话框生成局部矩形/圆轮廓，但没有独立通用草图编辑器。
- 定向验证：`sh scripts/test-backend.sh -q backend/tests/test_sketch.py` → **3 passed**（后更新又增加预算回归，全量 suite 一并通过）；前端 `npm test -- --run src/schema.test.ts src/schema_v2.test.ts` → **81 passed**，`npm run build` → TypeScript/Vite通过，1.29s，JS 870.92kB / gzip 233.06kB。
- 最终验证：`make test` → **241 backend passed / 1 warning / 33.51s；6 solver tests OK / 0.029s；187 frontend passed / 6 files / 371ms**。`make build` → TypeScript/Vite通过，1.24s，JS 870.92kB / gzip 233.06kB。保留 Starlette/httpx弃用提醒和 >500kB bundle 提示。
- 未启动 Web 服务、Podman VM 或后台模型任务；未修改 `.local-data/`。下一项 P2.2 通用实体特征。

### 2026-10-20：P2.2 通用实体特征

- 接入受控 `create_feature` 类型：extrude、revolve、cut、hole、hollow、fillet、chamfer、pattern、mirror、sweep、loft。草图依赖通过 ID 引用；CAD worker 把求解后的封闭轮廓映射到标准基准平面，执行真实 CadQuery/OCP 实体构建、融合/切除、实体合法性校验、STEP/STL 导出及 STEP 回读。几何不能融合、切除没有材料、孔截面非完整圆、抽壳太厚、倒圆角/倒角失败、阵列分离、扫掠截面开放、放样截面退化时均拒绝提交并保留前一版及其 STEP。
- 拉伸、旋转、切除、圆孔、抽壳、全边圆角、全边倒角、线性阵列、镜像、扫掠、放样均覆盖真实 CadQuery 结果和 STEP 回读。成功写入通过现有 expected_version、单项目写租约、项目几何保存事务与 Agent 工具入口，未增兼容接口或版本分支。
- 初始验收边界：抽壳只接受正 Z 拉伸实体并移除顶面；圆角/倒角只处理目标零件全部边；阵列/镜像显式引用来源实体，复制必须增加实体材料；扫掠只接受单闭合截面和单路径 wire；放样接受2–8个闭合截面。任意模型内拓扑选择和通用约束草图编辑随后分别由 P2.9/P2.8 补齐。
- 验证：`sh scripts/test-backend.sh -q backend/tests/test_sketch_features.py` → **11 passed**，包含新增/失败回滚及各类真实实体；最后的阵列分离失败路径另跑 `sh scripts/test-backend.sh -q 'backend/tests/test_sketch_features.py::test_pattern_and_mirror_copy_real_features_into_the_body[pattern-parameters0]'` → **1 passed**。`make test` → **252 backend passed / 1 warning / 56.76s；6 solver tests OK / 0.029s；187 frontend passed / 6 files / 363ms**；`make build` → TypeScript/Vite通过，1.28s，JS 870.92kB / gzip 233.06kB。
- 未启动 Web 服务、Podman VM、后台模型任务；未修改 `.local-data/`。下一项 P2.3 多零件装配。

### 2026-10-20：P2.3 多零件装配

- 当前可编辑 `Project` 保存 CAD 来源零件定义与重复实例；`list_assembly` 读取装配，创建/位姿修改/删除实例和批量 `apply_design_changes` 均使用同一写入模型、版本 CAS 和真实 CAD 重算。新实例只接受已有参数化 CAD 来源；无来源采购件/导入件等 STEP 导入后再接入。
- 实例位姿是来源几何局部变换：局部原点取当前来源 B-rep 包围盒最小点，identity 保持原 authored position；局部平移限制在 ±1,000,000 mm，四元数必须为单位长度。每个 Project 最多128个实例，以限制精确几何配对成本；显式可命名 datum 原点留待来源建模扩展。
- 每个实例复制独立 B-rep 拓扑，避免 OCCT 在重复的同位制造件中把相同 TShape 去重；每次重算后验证 STEP 回读实体数/体积/包围盒。制造件对通过包围盒粗筛后做精确布尔相交，涉及器件包络的配对报告精确距离和实体相交。几何成功但存在装配干涉时允许保存，`geometry.exact_interference` 会明确失败，不冒充检查通过。
- 前端当前模型契约严格解析 `PartDefinition`、`PartInstance`、`Datum` 和 `Pose`，检查引用、位姿范围、同版 geometry part/instance 对应。视口收到已放置的 world-space mesh；帧渲染不调用 CAD。P2.5 已接通实例操作界面和拖动平移预览。
- 实际验收：`sh scripts/test-backend.sh -q backend/tests/test_assembly.py` → **5 passed / 7.75s**。覆盖非重叠复制与精确间距、旋转局部位姿、重叠器件包络和制造盖板的真实相交、STEP 三实体回读、单版本批量创建定位、失败输入/删除唯一壳体、128实例上限。
- 全量验证：`make test` → **257 backend passed / 1 warning / 63.25s；6 solver tests OK / 0.030s；189 frontend passed / 6 files / 376ms**。`make build` → TypeScript/Vite通过，1.35s，JS 873.95kB / gzip 233.97kB。过程中发现旧快速服务测试桩无 geometry parts；使其返回当前实例 ID 的协议占位零件后全量回归通过。保留 Starlette/httpx弃用提醒和主包>500kB提示。
- 未启动 Web 服务、Podman VM 或后台任务；未触碰 `.local-data/`。下一项 P2.4 STEP 装配导入。

### 2026-10-16：计划开始实施

- 用户已确认完整计划并授权写入、按项更新和开始实施。
- 规划阶段基线：后端52通过（18.97s）、前端18通过、生产构建通过。存在测试客户端弃用提醒和构建包体积提示，未屏蔽。
- P0.1：根AGENTS.md、完整可勾选计划、README入口、architecture.md与contract.md的当前/目标区分已写入，相关本地链接检查通过。
- 迁移前保护副本：`.artifacts/pre-p0-20261016T103054`，1项目/4版本/6操作/1候选记录，SQLite integrity_check=ok。此副本本身不替代P0.3备份恢复工具验收。
- 增加 `scripts/test-backend.sh` 并接入 `make test`，确保后端测试的默认Store位于临时目录，退出后清理，避免测试导入时迁移真实项目库。

## 6. 后续边界与风险

PWA、SSO、多服务器、复杂自由曲面、CAM、复杂模具/模流、非线性/疲劳/热分析后置。任意STEP不恢复历史、不自动展开；工程能力受已验证几何、规则、物性和工况约束。

主要风险是几何引用稳定性、载荷/坐标/单位映射、材料资料与采样覆盖。数值程序退出成功不是工程通过。求解器、真实模型、目标服务器和实体试制各自有独立验收，不能互相替代。

相关资料：[当前架构](architecture.md)、[当前开发契约](contract.md)、[CAD依据](cad-kernel.md)、[实际验证记录](validation.md)。
