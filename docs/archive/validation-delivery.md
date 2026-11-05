# 历史验证：工程交付、部署与 P8 边界

归档日期：2026-11-05（Asia/Shanghai）。来源：`docs/validation.md`。以下保留原日期、结论、失败和未验收状态，只调整 Markdown 相对链接；其中的“当前”“下一步”和运行状态均指记录当时。

现行入口见 [文档索引](../README.md) 与 [开发计划](../development-plan.md)。代码、命令和 `.artifacts/` 路径仍相对仓库根目录；归档不代表重新验收或取消未完成任务。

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
- 克隆 Project Chrono 官方 `10.0.0` tag commit `9faf13dd8f1128dd75ed233a9627027b0422c3f7`，以 GCC 13.3.0 对 `aarch64` 构建 core/Python bindings/FEA/robot；配置 `CH_USE_SIMD=OFF`、`-mcpu=neoverse-n1`，Python 3.12.16、NumPy 2.5.4、SWIG 4.4.1。包锁 [chrono-linux-aarch64.lock](../../scripts/solvers/chrono-linux-aarch64.lock) 有124个 conda-forge 包 URL/SHA-256；新 runtime 前缀 `/opt/structure-design/solvers/arm64/runtime` 由锁真实创建，装入源码构建，并写入 mode0644 的本机 manifest，绑定架构、源码 revision、编译器/CPU flags 和版本。安装后 `runtime` 环境的124个 `url#sha256` 与仓库锁完全一致。失败的 `_1198`、`_1197` 测试环境已通过 micromamba 删除。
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
- 登录浏览器测得视口外层 `viewport-lazy-frame` 高 **480 px**，但内层 `.viewport-wrap` 是普通 block，因 `flex: 1` 在非 flex 父级下不生效而高度为 **0 px**；WebGL canvas 因此是 CSS **1108×0 px**。控制台没有 WebGL 错误。修复在 [styles.css](../../frontend/src/styles.css)：让懒加载 frame 成为 column flex 容器，内层视口按剩余高度布局。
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
