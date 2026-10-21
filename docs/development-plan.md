# AI 驱动的通用机械结构平台：开发计划与接续记录

更新日期：2026-10-22（Asia/Shanghai）。状态以本文件和实际验收证据共同为准。

## 当前接续点

- 产品版本原则：项目处于开发初期，只维护一套当前 Project 模型、一套 API 契约和一套设计 JSON 结构；功能直接修改当前结构，不增加旧格式读取、转换或双写。当前唯一产品契约为 `schema_version: "1.0"` 与 `/api/v1`。历史记录里的 API/模型 `v1`/`v2` 指已删除的早期原型；`v1`–`vN` 若指某项目或快照，则是设计修订号。`current_version` 只表示项目设计修订号；SQLite 结构号只用于本机运行数据的安全升级，不是第二套产品格式。
- 本轮接续开发：P7.4 同版 STEP 局部映射覆盖外壳总体尺寸、CNC pocket 底面长/宽、counterbore 直径/深度、圆形和矩形 XY 草图切削长度、矩形草图 `SketchConstraint.length` 宽/高约束、轴向 `SketchConstraint.distance` 定位尺寸、相邻直边 `SketchConstraint.angle` 角度、矩形 XY profile `SketchConstraint.orientation` 方向角、单圆 XY CNC 孔半径，以及单圆弧加弦 CNC 切口的 `SketchConstraint.radius`/`arc_angle`。圆弧维度从 sketch solver 的最终闭合线框取值；圆心、半径、端点/扫角及 STEP 圆柱面位置、面积、包围盒和切削 Z 范围必须唯一匹配。矩形距离、夹角和方向角也必须和最终 STEP profile 唯一对应；方向角当前只映射轴对齐矩形，并校验有向线与目标角完全一致。A3 页从 STEP 圆柱俯视投影绘制 R 半径引线与扫角尺寸，从矩形直壁投影绘制定位尺寸、夹角弧和方向角弧。标注可指向唯一特征参数或 `sketch_id + constraint_id`，并标明来源、公差和摘要。平移层级可映射；旋转祖先、重复 cutter、方形腔槽、带圆角/多轮廓/无法匹配的约束草图继续只显示参数索引。真实混合装配回归覆盖两个 CNC 实例的 pocket、counterbore、圆孔、矩形槽、D 形切口、草图宽/高/半径/定位间距/夹角/方向角/圆弧角约束和完整 PDF 路径。之前完成的 **P7.2 关节驱动联合搜索与同版 Chrono/CalculiX 硬约束**、**P7.3 候选指标和评分口径** 均已验收。P7.4 来源未自动核验，GD&T不作几何验算，评审批准不等于数字签名或制造放行。
- 当前阶段：**P0–P2.5、P3.1–P3.3、P4.1–P4.7、P5.1–P5.4、P6.1–P6.4、P7.1–P7.3 已验收**；当前推进 **P7.4 工程图与 PDF（进行中）**。P3.4 等待管理员配置真实模型端点；P7.4–P8 尚未完成，完整版本尚未交付。
- 当前进展：候选比较显示估算指标、权重和硬约束。工程图 PDF 汇总页有同版 STEP 三视图、精确包围盒尺寸及比例；参数详图继续明确标为按参数绘制的示意。真实局部投影支持外壳总体尺寸、CNC pocket 底面长宽、counterbore 孔/沉孔直径/深度、单圆孔/矩形槽/D 形切口切削长度、矩形 profile 宽高与方向角、轴向定位间距/夹角、单圆孔与 D 形切口半径，以及 D 形切口圆弧角约束。Project drawing annotation 保持一条记录只指向一个特征参数或一个草图约束；草图目标限唯一 CNC cut/hole consumer 的矩形 XY 线长/轴向间距/相邻直边夹角/有向方向角、单圆 XY 半径或单圆弧加弦线半径/圆弧角。定位间距只接受与最终矩形 STEP profile 相符的水平/垂直端点距离，斜向或歧义目标仅保留来源索引；夹角仅在有向两条草图直线共用一个顶点且最终 STEP 矩形直壁唯一匹配时生成内角弧；方向角只有有向直线角与矩形 STEP profile 对应时生成弧；圆/圆弧半径和圆弧角只在最终 STEP 圆柱面与求解后中心、半径、扫角、面积和轴向范围唯一匹配后生成标注。完整 GD&T 控制框和几何验算仍未实现；分析记录仍是测试注入，不代表本轮重跑求解器。
- 最近验证：本次矩形草图方向角开发后，`sh scripts/test-backend.sh -q --tb=short backend/tests/test_drawing.py` → **17 passed / 1 Starlette/httpx 弃用提醒 / 32.45s**；真实混合装配与完整 PDF 回归 `sh scripts/test-backend.sh -q --tb=short --basetemp=.artifacts/pdf-qa/pytest-orientation-final-2 backend/tests/test_step_import.py::test_four_manufacturing_processes_share_one_step_assembly_and_revision` → **1 passed / 1 warning / 33.80s**；前端 `cd frontend && npm test -- --run` → **141 passed / 5 files / 0.613s**。`cd frontend && npm run build` → TypeScript/Vite 通过 / 1.46s，主 JS 1012.30kB、gzip 271.21kB，保留既有 >500kB 提醒；`git diff --check` 通过。`.artifacts/pdf-qa/pytest-orientation-final-2/test_four_manufacturing_proces0/four-process-arc-radius.pdf` 经 `pdfinfo` 确认为 43 页 A3（1190.88×841.68 pt，340,657 bytes），渲染第31页并检查 180° ±1° 方向角页、两个实例的同版状态和来源索引。
- 当前接续：P7.2、P7.3 已标 `[x]`；P7.4 保持 `[ ]`。草图约束投影当前支持轴对齐矩形直线 `length`/水平或垂直 `distance`/相邻直边 `angle`/有向 `orientation`、单圆 `radius`，以及单弧加弦 CNC 切口的 `radius`/`arc_angle`；无法和最终 STEP 局部几何唯一匹配的目标继续只留来源索引。斜放矩形、其他 profile、圆角、多轮廓及其他特征上的草图约束尚未映射。
- 真实数据验证：原 `.local-data/` 只读备份到 `.artifacts/p0-verified-backup-20261019`，恢复至 `.artifacts/p0-restored-20261019`；4历史版本STEP真实读回、3候选真实重算、历史原文/候选记录保持。原库及全部文件前后hash相同，未迁移原库。
- 当前应用仍为本机工程工作台；STEP 装配可经界面或受保护 API 创建/追加，原始源文件、层级、名称、位姿和单位绑定设计修订。项目可从需求记录与空白结构开始；Agent 写入前读取当前能力/设计，变更按同版检查提交。装配树支持定位、工艺材料快照与局部命名基准；零件属性面板可建固定/转动/移动关节并查看开链/闭环拓扑，运行 Chrono 后可获得刚体轨迹和关节响应，轨迹再通过同版 B-rep 作离散采样检查。任意拓扑自由度/秩仍未诊断。混合装配可为 CNC 零件添加 +Z 顶面腔槽/沉孔并输出独立 STEP，为 FDM 零件输出定向 STL；钣金零件需用户显式给平板尺寸与匹配折弯来源后可建法兰并输出 DXF。静力结果仅覆盖选定制造零件的线弹性单步求解，区域当前按全局轴对齐包围盒平面选择；云图只可叠加到同版实体。没有工艺原生特征的检查保持 `not_checked`。CNC 源边余量/装夹/刀路、钣金成形能力仍未验证；静力数值证据目前仅覆盖矩形拉杆、单根悬臂和一个三体动力快照，复杂件/薄壁结构/工程强度判定尚未验证。账号和项目角色仅支持本机工作台，TLS 远程部署仍未实现。
- 环境：macOS arm64 / Python 3.13；GitHub 私有仓库 `https://github.com/givenge/structure-design`，当前开发分支 `main`，提交完成后核对 `origin/main`。项目无 `.codegraph/`，不自动创建索引。
- P3.2 定向回归：`sh scripts/test-backend.sh -q backend/tests/test_api.py::test_agent_blocks_writes_until_it_reads_the_current_design backend/tests/test_api.py::test_agent_reads_the_relevant_structure_before_sketch_or_assembly_writes backend/tests/test_api.py::test_agent_stops_after_three_failed_repair_attempts backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service` → **7 passed / 2.13s**；持久任务重放与权限撤销回归 → **2 passed / 0.55s**。
- 当前风险：注塑拔模角、螺钉杆径/头径/长度、孔隙、最小啮合长度、定位销和卡扣尺寸为未按载荷/供应商验证的示例；螺纹强度、防松、疲劳、密封和卡扣保持力未计算。CNC 参数化毛坯和 STEP 零件特征只支持 +Z 顶面加工；导入件切削按源实体局部包围盒定位，源边余量/装夹/刀路碰撞、切削参数、粗糙度与材料数据未验证。钣金为恒厚平板/90°法兰；DXF 依赖用户给的 K 因子来源，孔槽与折弯区距离、回弹、裂纹、成形能力未验证。FDM 用用户阈值，STL 姿态/闭合已验样件；没有支撑生成或切片器验证。P5.3 仅沿求解器输出时刻作线性平移/SLERP 插值和有限采样，不构成连续无碰撞证明；P5.4 只验有限机构样件，不是任意拓扑秩诊断。P6.2–P6.4 静力数值证据限于矩形拉杆与单根悬臂；近固定端最大应力仍可能是奇异值，网格收敛不证明复杂零件强度。P6.3 旋转惯性按体积权重保等效合力矩，不是逐单元体力场；真实样件有限。缺少来源明确的允许应力时安全系数为 null；当前结果不代表强度合格。
- P3.1 需求解析目前只认有限的明确词条，复杂语义、冲突消解和真实模型 CAD 对话尚未验收；P3.4 需配置真实模型端点完成验收。
- 环境阻塞：P3.4 所需真实模型尚未配置；本地状态为 `mode=local`、无模型名/密钥/自定义端点。解除方法：管理员配置可用模型端点后验收 P3.4。此项不阻塞后续 CAD 工艺开发。
- 修改入口：本轮 P7.4 为 `backend/app/domain.py` 草图标注约束、`backend/app/drawing.py` 同版 STEP 子形状映射与 PDF 圆/圆弧径向、定位、直线夹角、圆弧角和矩形方向角标注、`frontend/src/schema.ts` 与 `frontend/src/App.tsx` 目标校验/选择；回归在 `backend/tests/test_drawing.py`、`backend/tests/test_step_import.py`、`frontend/src/schema.test.ts`。接续状态/证据写入 `docs/development-plan.md`、`docs/validation.md`。其余主入口仍为 `backend/app/service.py` 候选来源验证/重算/预算/应用，`frontend/src/App.tsx` 与 `styles.css` 候选/PDF 界面，`backend/app/main.py` 受保护导出路由，`scripts/solvers/static_mesh_worker.py` / `static_analysis_worker.py` Gmsh-mm/solver-SI 边界，`backend/tests/test_domain_service.py` 与 `frontend/src/api.test.ts`。
- 运行状态：本轮定向回归、前端全量测试、构建和 A3 半圆弧半径/角度及矩形方向角页视觉检查均已结束；PDF/PNG/STEP 样例仅在忽略的 `.artifacts/pdf-qa/`。未启动服务、后台分析或 Podman VM；隔离测试未修改 `.local-data/`。
- 下一条可执行动作：评估 CNC `cut` 局部 profile 旋转后对 STEP 直壁/圆柱投影的映射；先限制旋转祖先为绕局部 Z 的 90°整数倍，只有变换后的轮廓、尺寸端点和 STEP 子形状唯一对应时才生成引线，其余保留参数来源索引。P3.4 模型端点阻塞不影响该项。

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

现有硬限制：注塑项目为单 shell + 至多一个 lid；初始 CNC 仅为单矩形 stock + 顶面腔槽/钻孔，尚无侧向刀路；每项目一个材料配置。AI 逐工具立即提交、无持久会话；CAD jobs 在内存。账号与项目角色已支持本机多用户，但部署仍限定 loopback。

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
- [x] **P1.4 参数锁与人工接管**：参数锁绑定特征参数路径；用户人工修改或调整锁会暂停 AI；AI 写入受锁与 CAS 保护。恢复请求先保存协作状态新版本，再基于该最新版本运行。真实几何参数编辑仍通过既有 CAD/规则校验。
- [x] **P1.5 账号及项目权限**：首次本机初始化创建首位管理员；管理员创建账户；scrypt 密码摘要、12小时可撤销会话；项目创建者为 owner，可分配 editor/viewer。项目列表、快照、历史、操作、任务、BOM 与工程文件均执行成员/管理员授权；viewer 写入拒绝；Agent 配置仅管理员可读写。AI 工具提交前重查发起人的项目写权限，权限撤销会停止在途任务后续提交。数据库结构1→2迁移保留设计原文并将已有项目授予首位管理员 owner；越权、迁移与备份回归通过。证据见第5节与 validation.md。
- [x] **P1.6 持久任务与事件**：任务/对话/步骤/租约、暂停/取消/继续、单项目写权、设计提交/操作审计/步骤完成原子性；模拟进程中断后重放工具调用不重复修改。证据见第5节与 validation.md。

### P2 通用 CAD 与 STEP（依赖 P1.1、P1.3）

- [x] **P2.1 草图/基准/约束**：当前 Project 保存 XY/XZ/YZ 基准平面与origin、线/弧/圆和尺寸/位置约束；隔离 CadQuery worker 报告自由度与开闭轮廓，冲突约束拒绝提交。真实几何、API版本/回滚及前后契约通过。草图到三维实体在 P2.2 完成；P2.5 提供目标 STEP 零件的矩形/圆轮廓入口，一般参数化草图编辑仍未实现。证据见第5节及 validation.md。
- [x] **P2.2 通用实体特征**：拉伸、旋转、切除、圆孔、抽壳、壳体全边圆角/倒角、阵列/镜像、扫掠/放样均经真实 OCCT 构建并回读 STEP；每类都有失败/退化几何保留当前版本与文件的回归。抽壳限定正Z拉伸体顶面；边处理限定下壳全边；P2.5 提供 STEP 目标零件的基础矩形/圆轮廓入口，任意 face/edge 选择与完整约束草图仍未实现。证据见第5节及 validation.md。
- [x] **P2.3 多零件装配**：当前可生成的壳/盖/器件来源可重复实例化；受控工具支持列出、创建、定位、删除和批量设计变更。位姿围绕来源几何包围盒最小点应用；器件包络参与真实精确距离/干涉，制造件检查实体相交，并回读含重复实体的 STEP。几何网格已变换到项目坐标，视口帧循环不重建 CAD。每装配最多128个实例；无来源采购件/导入件由 P2.4 接入，编辑界面由 P2.5 完成。`make test` 257后端/6求解/189前端通过，`make build` 通过；详见第5节与 validation.md。
- [x] **P2.4 STEP导入**：真实 CadQuery/OCP HTTP 回归证明装配组与多实体名称、父子层级/局部位姿、原生英寸单位转mm、原始文件下载与按修订备份恢复；目标采购件定义上真实切除成功，向现有装配追加文件仅生成一个修订，坏文件/50 MiB上传/节点、面资源上限正确失败。证据见第5节与 validation.md。
- [x] **P2.5 编辑器通用化**：完成装配层级树/特征树、视口选取与高亮、所有已支持特征参数与实例参数面板、XYZ 平移/旋转输入及拖动平移预览；失败拖动恢复预览，成功写入走当前版本 CAS 和真实 CAD 重算。STEP 上传/追加已有入口；目标 STEP 零件的矩形/圆局部草图及拉伸/切除/孔通过单次 `apply_design_changes` 同版提交。列表型参数、草图引用和布尔特征参数均可编辑；前端 API/界面编译与回归通过。任意 face/edge 选择和一般约束草图编辑仍未实现。详见 validation.md。

### P3 AI 主流程（依赖 P1 与 P2 的基础建模）

- [x] **P3.1 需求创建与持久对话**：空白/外壳模板新建、明确需求提取、澄清问题/答复/用户确认假设的版本化保存、刷新续聊与当前唯一 Project 绑定通过。空白首个壳体经真实 OCCT/STEP 回读。验证见第5节及 validation.md。
- [x] **P3.2 工具编排与自动修复**：Agent 写入前读取动态能力、需求、规格、特征、几何与检查；草图/装配变更读取对应结构。关联修改批量提交，CAD 结果回传同版检查。修复预算最多三次并持久化；达到上限停止后续写入，报告工具代码/规则编号并保留当前有效版本。`make test` 与生产构建通过；详见第5节及 validation.md。
- [x] **P3.3 人工辅助交互**：UI 显示任务阶段、同版修改说明和安全暂停/取消/继续状态；锁定沿用服务端保护；对话仅呈现 user/assistant 文本。前端状态回归与契约构建通过，详见 validation.md。
- [ ] **P3.4 真实模型验收（环境阻塞）**：当前 `.local-data` Agent 配置为本地解析、无模型名/API key/自定义端点；管理员配置真实模型服务后完成需求→CAD→检查修复→微调→再次修改。模拟协议和本地解析不能替代。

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

### P6 线弹性静力（依赖 P2、P0.5–P0.6；载荷衔接依赖 P5）

- [x] **P6.1 材料/边界/网格**：来源弹性物性与非 bulk 各向同性确认、版本绑定的精确零件 STEP、命名全局平面边界、C3D10 Jacobian/元素预算及实际厚度向边跨距均有真实 Gmsh 验收。定向 8 项后端测试和完整 `make test` 通过；真实拉杆网格证据、命令与范围见 `validation.md`。静力求解/API/结果 UI 不在本项范围。
- [x] **P6.2 CalculiX任务与可视化**：当前唯一 `Project` 新增持久 `analysis_runs.analysis_type=static`，数据库结构为5；静力与 Chrono 共用项目级/全局求解槽。受保护 API 提供提交（202）、摘要/详情、取消和同版 `field.bin` 下载；运行/完成/失败/超时/取消记录冻结设计修订、材料修订、输入摘要及错误，重启时将中断项记为失败。独立 Gmsh 4.15.2 生成 C3D10，CalculiX 2.23 执行线弹性静力单步；支持固定/分量位移、压力、分布力/力矩，校验积分点应力、全节点位移/反力、支承平衡与收敛增量。异常枢轴/奇异矩阵失败；峰值近选定边界时给出细化诊断；没有来源允许应力则不算安全系数。零件面板可配置边界并显示峰值、位移、反力、平衡和同版应力云图；过期结果不覆盖当前几何。真实 HTTP→CAD→Gmsh→CalculiX 拉杆为11,077个 C3D10，力/力矩平衡误差分别 `6.88e-10`/`2.45e-9`；全量 `make test` 为244后端/16求解器/135前端通过，生产构建通过。当前只验一个矩形合成拉杆；边界只按全局轴对齐包围盒面选取，没有网格收敛，不把求解器完成当作强度合格。详见 `validation.md`。
- [x] **P6.3 动力载荷衔接**：当前静力请求支持 `dynamics_snapshot`；用户逐时刻选择完成的同版 Chrono 记录并为目标件的关节反力、力/力矩驱动、线/转动弹簧指定命名 region。服务重验设计、材料修订和 Chrono 输入摘要；同一静力记录冻结精确输出时刻载荷。子侧反力按 Chrono frame 转到世界再转入目标件初始参考坐标，父侧取反。D’Alembert 输入为 `m(g-a)` 与 `-(Iα + ω×(Iω))`；接地关节反力只绑定为支承并省略，由静力支承重算。Gmsh/CalculiX worker 按实际网格面分布连接 wrench 并校验全局平衡。真实三体 HTTP→CAD→PyChrono→Gmsh→CalculiX 算例覆盖接地 fixed joint、非接地 revolute 反力、0.001 N·m 驱动和线性弹簧；452 C3D10，力/力矩误差 `0.005805`/`0.0008893`。同一 Chrono 来源的0.01s和0.02s两份独立静力 run 均完成；旋转惯性/陀螺项、坐标与符号另有定向回归。完整 `make test`：246后端/18 solver/135前端通过，生产构建通过。已验收 P6.3 载荷映射与全局平衡；P6.4 单独负责解析解、网格收敛和等效静载对照。局限：旋转惯性按体积权重保等效合力矩，不是逐单元体力场；样件有限，不代表通用机构工程精度。见 `validation.md`。
- [x] **P6.4 静力数值验收**：真实 C3D10/CalculiX 100×10×10 mm、45钢拉杆在100N轴向载荷下，中段积分点应力1.000MPa与名义值一致，场文件端到端伸长误差0.328%，支反力误差<1e-7；悬臂1N横向载荷的解析端质心位移 `1.94175e-6m`，三档网格结果误差≤0.165%，最后两档变化0.074%。网格为452/1,592/3,604 C3D10；远离夹持边界的截面积分点应力按其实际采样坐标对照 Euler–Bernoulli 误差≤2.36%，最后两档归一化应力变化0.302%；表面节点平均场仅用于显示，不替代积分点应力。三个载荷算例的力/力矩平衡均<1%。真实动态三体快照与等总力/力矩的直接静载比较，支承反力差0.066%/0.010%；两者均未给无来源的材料允许应力，安全系数为 null。范围仅为矩形拉杆/悬臂和一个动态快照，不能外推复杂零件工程强度；结果见 `validation.md`。

### P7 优化与工程交付（依赖相应 CAD/工艺/分析能力）

- [x] **P7.1 完整方案候选**：候选 run 保存 `project_id/design_version/source_project_sha256/input_sha256`、变量、约束、指标定义/权重、种子/数量及完整候选 `Project` 设计字段快照摘要；CAD preview 与同版检查单独保留。输入 SHA 覆盖来源、搜索范围、种子/数量、约束和目标权重；不可行方案不评分。`apply_candidate` 核验候选来源与摘要、当前版本、可行性、参数锁；随后复用 `apply_design_changes` 的 expected_version CAS、CAD/规则重算和幂等事务，操作历史绑定候选 run/id/SHA。前端应用按钮使用该入口。真实 workflow 产生12个候选、应用有效候选、重导出STEP验证实体/体积、同请求重放及旧 run 拒绝通过；确定性回归与全量套件通过。候选搜索范围仍限 shell，联合变量由 P7.2 扩展；不支持由记录的候选 preview 直接覆盖生产几何。详见 `validation.md`。
- [x] **P7.2 联合参数搜索**：候选变量覆盖 shell、component XY、boss、rib、opening；用户选择当前同版动力 run 后才加入有界 `joint.<id>.drive.value` 搜索。可选 Chrono 约束对每个可行候选重跑动力与同版轨迹，要求完整 `clear`；可选 CalculiX 约束用所选静力 run 的边界/载荷模板重跑候选网格并检查用户 MPa 限值。约束来源/限值/预算参与输入摘要；分析失败、超时、超预算、碰撞/近距、采样不完整或应力超限均不可行且不评分。仿真约束最多2个候选，共享300秒求解预算；没有显式选择不启动求解器。`apply_candidate` 通过原批量 CAS 入口同时提交特征与关节，并返回变更关节 ID。真实隔离 API/CAD/Chrono/CalculiX 回归中2个候选均完成完整11点 `clear` 轨迹及100N静力重算；von Mises 0.004843/0.004280 MPa，均低于100MPa上限。候选2驱动值0.1→-4.031，应用到版本8，STEP 回读有效且体积一致。服务模拟失败门槛回归和全套验证通过；真实样件与复跑命令见 `validation.md`。
- [x] **P7.3 可解释比较**：候选对比显示估算质量、原料成本、空间利用率、非器件参数化特征数量和综合评分；run 可展开查看每个指标口径、权重和硬约束。复杂度明示不等于制造难度/关节复杂度，当前搜索不增删特征时此值在 run 内恒定；不虚构完整制造报价。`make test` 和 `make build` 通过，界面具体内容及限制见 `validation.md`。
- [ ] **P7.4 工程图与PDF（进行中）**：只读 `GET /api/v1/projects/{id}/export/pdf?version=N&tolerance_mm=...` 从同版 STEP 生成三视图、总体尺寸、逐视图实算比例、用户输入的一般线性公差、修订/STEP SHA、材料/工艺、检查/分析与未检查项；零件超过12项续页。参数详图覆盖 shell、component、boss、rib、opening、stock、sheet_blank、pocket、counterbore、sheet_cutout，并从已存参数绘制局部尺寸示意、按页面尺寸选择比例；PDF 同时列出显式草图约束和已定义命名基准。用户局部线性/角度公差与有限 GD&T 符号保留来源并按 feature.parameter、sketch.constraint ID 或 datum ID 索引；同版 PDF SHA 可由编辑者明确批准并附登录账户评审记录。真实局部映射覆盖 shell/stock/sheet_blank 总体尺寸、CNC pocket 底面长度/宽度、counterbore 孔/沉孔直径与深度、圆形/矩形 XY 草图切削长度、矩形 profile length 宽/高/轴对齐方向角、轴向 distance 定位尺寸、相邻 profile 直边 angle 角度，以及 CNC 单圆孔和单圆弧加弦切口的 radius/arc_angle 约束径向/圆弧角标注。只有最终 STEP 子形状唯一对应时生成引线/角弧；不唯一的目标保留来源索引。API/Project 仍只有 schema 1.0，不增旧格式兼容或并行版本。来源未经自动核实，GD&T不作几何验算；批准不是数字签名或制造放行。方形腔槽、重复目标、旋转祖先、圆角/多轮廓/不支持的草图约束、复杂 sweep/loft 局部 B-rep 尚未支持或验收，因此保持 `[ ]`。
- [ ] **P7.5 当前JSON导入和BOM**：当前格式严格校验、实例数量、材料工艺与采购件；导入不能带入凭据或任意服务器文件路径。
- [ ] **P7.6 编辑与交付完善**：尺寸标注、剖切封口、细粒度定位、历史差异；STEP/STL/DXF/PDF/JSON/BOM同版可验证。

### P8 私有部署与发布（依赖 P1–P7全部对应功能验收）

- [ ] **P8.1 Linux部署**：TLS、私有卷、秘密配置、固定运行环境、迁移/备份恢复、无显示器CPU运行。
- [ ] **P8.2 任务可靠性**：5活跃任务/2重计算槽，真实取消/超时、进程崩溃隔离、断网/重启恢复、不重复提交。
- [ ] **P8.3 自动化全流程**：浏览器关键流程、CI、越权与旧数据迁移、真实几何文件回读。
- [ ] **P8.4 性能与发布验收**：在声明硬件/样件规模下测排队与资源，优化视口/包体；四工艺+机构+静力完整交付，无成功占位。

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
- `Project` 保存 `locked_parameters` 和 `ai_paused`。`set_parameter_locks` 仅允许用户锁/解锁现有特征参数；锁路径经 Project 模型校验，删除特征会清理对应锁。AI 更新被锁参数返回 `parameter_locked`，未知参数路径在服务端拒绝。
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
- 当前边界：抽壳只接受正 Z 拉伸实体并移除顶面；圆角/倒角只针对下壳全部边；阵列/镜像显式引用来源实体，复制必须增加实体材料；扫掠只接受单闭合截面和单路径 wire；放样接受2–8个闭合截面。没有面/边序号或任意模型内拓扑 ID 选择；实体参数面板已接通，通用约束草图编辑仍未实现。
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
