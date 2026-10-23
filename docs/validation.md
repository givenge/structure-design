# 本轮验证记录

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
- P7.4 保持 `[ ]`；倾斜实例的 line `orientation`/`distance`/`angle`、弧半径/角度、其它曲线类型、其它 feature 消费者和完整 GD&T 几何验算尚未完成，完整 `make test` 未运行。下一步评估倾斜实例的 line `orientation`，只在有向 STEP 侧壁与局部视图都唯一时画标注。
