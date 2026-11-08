# 当前阶段验证记录

当前接续见 [开发计划](../development-plan.md)。本文件保留圆弧目标曲线边界的未完成验收、创建精度研究和两有限直线圆角的现行证据；实际失败、原日期、命令及证据保持，不能据部分CAD成功勾选P9.5/P9.3。

- [矩形阵列基线](validation-p9-20261105-06.md#2026-11-06p95-关联矩形草图阵列验收) / [本轮开始前完整交接](development-history.md#2026-11-06圆弧曲线边界开始前的交接原文)。矩形原验证整节含原暂停记录已归档；历史“当前”、暂停和下一步只指当时。
- [11月5–6日草图与loft/sweep归档](validation-p9-20261105-06.md)：矩形/圆周/线性阵列、单曲线偏移、镜像与多轮廓拉伸、圆弧/直线修剪延伸、椭圆、样条、整圆相切及受限loft/sweep，保留原失败、源码SHA和环境记录。
- [两有限直线倒角原验收](validation-p95-chamfer-20261106.md)：2026-11-06原失败/完整联合/下载STEP，原日期保留。
- [更早P9草图/拓扑验收](validation-p9.md) / [交付部署与P8边界](validation-delivery.md) / [归档索引](README.md)。P8.1 ARM64独立持久卷、P8.5综合验收仍未完成，`production_validated=false`。

## 2026-11-06：P9.5 圆弧目标曲线边界实施与未完成验收

圆弧目标对有限line、整circle和有限arc边界的保守求交已实施，真实最终arc几何、CAD/API和独立STEP材料的已完成范围如下。**冻结CW首修剪→切点首延伸→尾修剪连续链仍失败；圆弧21:00收尾快照的前端全量630passed/1failed/exit1。CCW浏览器完整链与下载STEP已通过，CW完整链真实拒绝且草稿保持；详见下方逐轮证据。本子阶段尚未完成验收，整个子阶段完整交互/STEP验收仍未完成，P9.5/P9.3仍 `[ ]`。**

行为和数值门：

- 曲线边界按支撑圆求交，有限arc再按实际有向扫角过滤；修剪只接受目标严格内部，延伸只接受所点端点的有向缺失角区间。可证明的切线重根只计一次；两可用根、多个边界重复同一点、同圆/近同圆或数值不确定均拒绝，不跳过坏边界选择别根。保持旧line边界行为，ellipse/spline候选仍跳过。
- 求交从较小圆使用稳定a/h²计算，轴向TwoSum或安全整数平方只在可证明时认证切点，不把正h²近双根合为一根。R5000约0.01mm双根、rounded hypot误成零h²、近同圆与重复边界、有限扫角/原目标区间/延伸方向、非有限输出及±10000mm作者坐标门有实际helper测试。arc派生圆心/半径不新增该硬上限。
- 按原支撑圆和方向生成新端点及中点through，保ID/type/construction与未编辑端点；三点浮点重建不承诺下一次重新求圆字面精确相同。失败保草稿并明确诊断，不能隐式缓存support、搜索ULP或放宽唯一性来假装切点链通过。确认删除全部引用草图约束，取消保持；图纸标注不自动级联删除，非法遗留引用由API原子拒绝。
- 未新增独立trim/extend API、schema、数据库字段、依赖、制造/GD&T目标或P9.3作者来源。本轮后端只新增/加强测试；契约、架构、能力差距、frontend README与机械技能已同步实际行为和未验边界。

后端均使用 `sh scripts/test-backend.sh` 隔离默认项目库。下列为真实命令；13轮逐字命令、重定向、session/exit、JUnit与pytest耗时见 `backend-commands.json`，范围/失败/终态见 `backend-handoff.json`：

| 实際命令（仓库根目录） | 覆盖 | 实际结果 |
| --- | --- | --- |
| `sh scripts/test-backend.sh backend/tests/test_sketch_arc_boundaries.py -k actual_directed -q --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-directed.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-directed.log 2>&1` | CW/CCW小弧、大弧、半圆与construction实际edge/支撑圆/有向扫角 | 8passed/4.18s/exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_arc_boundaries.py -k real_step_plane -q --basetemp=.artifacts/p95-arc-curve-boundaries-20261106/backend-cad-retry-data --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-cad-api-retry.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-cad-api-retry.log 2>&1` | XY/XZ/YZ、reverse、非零origin、preview/save/update/CAS/JSON/history真实CAD | 6passed/39.76s/exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_arc_boundaries.py -k invalid_degenerate -q --basetemp=.artifacts/p95-arc-curve-boundaries-20261106/backend-failure-data --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-failure.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-failure.log 2>&1` | 8非法draft与失败batch；原版本、记录和所有既有工件保持 | 1passed/7.11s/exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_arc_boundaries.py -k surviving_drawing -q --basetemp=.artifacts/p95-arc-curve-boundaries-20261106/backend-annotation-import-data --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-annotation-import.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-annotation-import.log 2>&1` | 真实进口CNC零件；删除radius约束后遗留图纸引用422原子拒绝 | 1passed/5.39s/exit0 |
| `sh scripts/test-backend.sh backend/tests/test_coincident_sketch_topology.py::test_raw_shared_entity_reversal_keeps_solver_multiple_wire_rejection -q --basetemp=.artifacts/p95-arc-curve-boundaries-20261106/backend-reversal-retry-data --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-reversal-retry.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-reversal-retry.log 2>&1` | 旧反序共享弧invalid face与geometry_failure；原STEP字节保持 | 1passed/2.53s/exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_interaction.py backend/tests/test_sketch_points_tangent.py backend/tests/test_sketch_points_tangent_references.py backend/tests/test_coincident_sketch_topology.py backend/tests/test_solver_weld_sweep_guards.py backend/tests/test_shared_sweep_profile_guard.py -q --basetemp=.artifacts/p95-arc-curve-boundaries-20261106/backend-regression-retry-data --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-regression-retry.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-regression-retry.log 2>&1` | 六文件interaction/tangent/coincident/shared sweep回归 | 75passed/106.98s/exit0 |
| `sh scripts/test-backend.sh .artifacts/p95-arc-curve-boundaries-20261106/test_backend_helper_link_initial.py -q --basetemp=.artifacts/p95-arc-curve-boundaries-20261106/backend-helper-initial-data --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/backend-helper-initial.xml > .artifacts/p95-arc-curve-boundaries-20261106/backend-helper-initial.log 2>&1` | 真实helper输出→API→STEP；完整CCW链与独立CW尾修剪 | 2passed/8.58s/exit0 |

- `backend-case-coverage.json`核收尾新增16项由通过的分组运行并集全部覆盖，无missing/extra；**未声称收尾16项曾一次完整文件运行**。collect-only不是CAD验收，旧75回归与helper联验含重复范围，不相加成唯一用例总数。
- 六个真实API样件覆盖XY/XZ/YZ、反向拉伸与origin `[7,-11,13]`；preview绑定源版，save/reload/update、JSON导入重构和历史STEP同版，CAS409、非法几何/失败batch原子保护均通过。construction边界保元数据并核实际edge/样点容差，不把正常三点重建约1e-14mm漂移误当字面坐标全等保证。
- 图纸保护使用独立Box20×20×6 STEP进口CNC零件与弧弦cut。删除草图radius约束后仍被图纸标注引用，API返回`422 invalid_parameters`；raw/current/history/版本列表和全部既有工件字节保持，未自动清理图纸。
- 旧反序共享弧夹具产生两个闭合wire且存在invalid finite-area face，现有multiwire路径先拒绝；只修测试旧`exactly one closed`诊断并加强实际face、worker `geometry_failure`、不生成新STEP和原工件字节保护，生产拒绝门未放宽。

独立材料证据：R10弧弦闭合轮廓拉伸4mm，参考为Cylinder∩Box半圆/四分之一圆柱及解析大三角sector，参考不调用生产CAD builder。18份source/edited/JSON-import STEP全部valid，双向actual−reference/reference−actual体积差均0mm³，详见 `backend-material-results.json`。CCW源半圆200π→quarter100πmm³；CW源quarter100π→60°扇区200π/3mm³。

真实helper联验输入和对应关系见 `backend-helper-input-initial.json` / `backend-helper-link-initial.json`，前修复快照未覆盖。完整CCW half→quarter→half→quarter链输出经真实API和STEP双向材料通过；CW原quarter独立尾修剪得到0..−60°也通过材料。**CW连续首修剪后的切点首延伸已经失败，`completeHelperChain=false`/final=null；独立尾修剪成功不能替代该连续链。**

本轮后端初失败保留，原log/XML/data、完整路径/SHA见 `backend-artifact-manifest.json`：

| 原证据 | 实际原结果 | 修正或保留原因 |
| --- | --- | --- |
| backend-cad-api.xml/log | 3failed/3passed/34.87s/exit1 | 测试误用construction arc浮点字面全等；改为严格元数据与实际几何样点容差后6passed，生产未改 |
| backend-annotation.xml/log | 1failed/4.33s/exit1 | 夹具漏已有CNC process；补齐后继续核原进口零件门 |
| backend-annotation-retry.xml/log | 1failed/6.41s/exit1 | native stock不满足既有target physical imported契约；改用独立真实STEP进口后通过 |
| backend-regression.xml/log | 1failed/74passed/115.83s/exit1 | 旧反序共享弧测试预期早期one-wire诊断，实际multiwire先拒绝invalid face；只修测试并加强失败工件保护 |
| backend-reversal.xml/log | 1failed/2.97s/exit1 | 新测试误写worker状态failed，修为现有geometry_failure后通过 |

前端所有下表命令在 `frontend/` 运行。日志逐轮保留，最终命令及收尾SHA见 `geometry-handoff.json`；收尾SHA只证明当前源码，不能重构早期每轮使用的源码字节。

| 实际命令 | 原日志 | 实际结果 |
| --- | --- | --- |
| `npm test -- src/sketchTrimExtend.test.ts` | frontend-geometry-initial.log | 36passed/1failed/398ms/exit1；测试cursor仍保合法侧，修cursor，未放宽坐标门 |
| `npm test -- src/sketchTrimExtend.test.ts` | frontend-geometry-chain-before-fix.log | 37passed/1failed/468ms/exit1；首次实际CW连续链返回数值不确定 |
| `npm test -- src/sketchTrimExtend.test.ts -t 'preserves the real CW'` | frontend-geometry-frozen-cw-before-fix.log | 1failed/37skipped/434ms/exit1；原UI三点字面值冻结，失败保留 |
| `npm test -- src/sketchTrimExtend.test.ts src/sketchGeometry.test.ts src/sketchCircularPattern.test.ts src/sketchLinearPattern.test.ts src/sketchRectangularPattern.test.ts` | frontend-geometry-regression-with-known-chain-failure.log | 150passed/1failed/5files/479ms/exit1 |
| `npm test` | frontend-full-before-chain-fix.log | 628passed/1failed/33files/2.99s/exit1；此历史轮不改写成最新数量 |
| `npm test` | frontend-full-current-with-known-chain-failure.log | **630passed/1failed/33files/3.09s/exit1** |
| `npm run build` | frontend-build-current.log | **exit0/Vite1.67s**；既有Zod annotation/500kB chunk warning保留 |

CW失败的冻结首次修剪三点：

```text
start   [5.000000000000001, -8.660254037844387]
through [2.5881904510252065, -9.659258262890683]
end     [0, -10]
```

只读数值复核 `numeric-review.md`将输入double转精确Fraction并以80位Decimal计算真实支撑圆：center约`[-4.20399e-15,2.43728e-14]`，radius约`10.00000000000002437`。与circle center`[15,0]`、r5的真实外切差约−2.01688e−14mm，数学上已双根，间距约7.33e−7mm；更高精度不会使原三点恢复名义切点。生产明确返回“圆边界交点数值不确定”，原失败测试未改成通过预期。任何后续修复都需要明确、可持久的支撑表示或容差语义及真实冻结链复验，不能用另一个整点夹具、隐式support缓存或任意ULP搜索代替。

浏览器与收尾范围：

- 浏览器命令均在frontend运行，隔离临时项目库和单worker；以下每轮均已终态。首轮两个失败未覆盖为通过。选中手柄移到所有实体路径之后，解决后画边界遮住目标端点；非select工具时标注不拦截指针，与原标注编辑条件一致。作者小数坐标用真实数值字段校准到冻结原值，后续修剪输出未人为修改；同圆拒绝探针改为点击已选择目标的手柄，避免点击后画circle路径并把“请点击直线或圆弧”误当同圆诊断。

| 实际浏览器命令 | 实际结果 | 原证据 |
| --- | --- | --- |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts --output=../.artifacts/p95-arc-curve-boundaries-20261106/playwright-initial` | 2failed/exit1；两项均原300s门限，无确认框，目标被后画路径/标注遮住 | playwright-initial.log / 每项trace.zip/error-context.md；原源码快照arc-boundaries-browser-initial.pw.ts |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts --output=../.artifacts/p95-arc-curve-boundaries-20261106/playwright-handle-layer` | 1passed44.1s、1failed26.4s/共1.3m/exit1；CCW完整链已通过，CW初始小数作者点与命中待修 | playwright-handle-layer.log / 原失败trace/error-context |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts e2e/sketch-trim-extend.pw.ts e2e/sketch-mirror.pw.ts e2e/sketch-offset.pw.ts --output=../.artifacts/p95-arc-curve-boundaries-20261106/playwright-author-fields` | **7passed/1failed/4.5m/exit1**；CCW完整链28.9s、旧trim/extend/mirror/offset六项通过；CW同圆探针误点后画整圆，60s期待正确诊断失败 | playwright-author-fields.log / 原失败trace/error-context；CCW实际v3下载与两图 |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts --grep 'a finite arc boundary' --output=../.artifacts/p95-arc-curve-boundaries-20261106/playwright-frozen-cw` | **1failed33.0s/exit1**；正确目标点击下同圆拒绝、删除探针、finite arc唯一根trim首已执行；随后真实切点extend首无确认框，明确“圆边界交点数值不确定” | playwright-frozen-cw.log / arc-start-trimmed.json / arc-tangent-extend-before.json / arc-tangent-extend-rejected.json / arc-tangent-extend-unaccepted.json/png |

- CCW从R10上半圆，经circle切点trim尾→extend尾→再trim尾，删除固定约束先取消再确认，ID/construction/其它实体约束保持，重建闭合quarter并固定：preview同版、0DOF、1wire、保存v2重开、extrude4 v3、CAS409保项目、JSON/v3 STEP下载均通过。CW单独重跑中反馈为数值不确定，前后实际preview请求草稿严格相等，`draftUnchanged=true`/`completeChain=false`；最终扇区保存/下载仍未发生。测试保失败预期，未替换为expected-failure、skip或另一个简单链。
- 最后生产UI改动后 `npm run build > ../.artifacts/p95-arc-curve-boundaries-20261106/frontend-build-author-fields.log 2>&1` exit0/Vite1.64s；原handle-layer build日志保留。没有因UI图层改动声称全量unit变绿，该圆弧收尾快照的unit仍630passed/1failed；后续倒角全量结果见下一节。
- 只验证实际已下载的CCW：`sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p95-arc-curve-boundaries-20261106/step-readback-author-fields-quarter.xml .artifacts/p95-arc-curve-boundaries-20261106/test_step_readback_author_fields.py -k circle-boundary-quarter > .artifacts/p95-arc-curve-boundaries-20261106/step-readback-author-fields-quarter.log 2>&1` **1passed/1deselected/1.97s/exit0**。读取playwright-author-fields实际v3 STEP及同版项目，独立CylinderR10∩正XY Box：1valid solid、V314.15926535898836≈100πmm³、bbox `[0,−3.706e−16,0]→[10,10,4]`，双向材料差0mm³；construction边界不生成材料、1closed wire。原两项readback脚本仍保留未运行，不以被deselect的CW项声称通过。
- 已逐张目检CCW quarter画布、CCW v3实体、CW真实拒绝截图：前两张闭合quarter/两construction圆、约束标签与实体可辨；实体视图默认比例较小但形状和10×10×4读数清楚。CW图显示短弧/两边界/手柄及数值不确定反馈，因模态滚动顶部工具行被裁，属于失败诊断图而非完整UI验收图。三图仅证明各自实际范围，不存在CW最终solid截图。
- 上述backend与geometry子任务命令均已终态，没有在这两个子任务内启动服务；不据此声称父任务浏览器或全任务已结束。最终运行状态、完整未完成项、环境阻塞和下一动作由[计划接续点](../development-plan.md#当前接续点)记录。
- 本轮修改入口：`frontend/src/sketchGeometry.ts`、`frontend/src/sketchTrimExtend.test.ts`，父任务的`SketchCanvas.tsx`及圆弧browser测试；新增`backend/tests/test_sketch_arc_boundaries.py`、加强`backend/tests/test_coincident_sketch_topology.py`。未读取正式项目库/模型凭据，无迁移、提交/推送或部署；普通模型/solver旧全集及完整多实体下游工程图/仿真未重新验收。
- 当前未完成：冻结CW连续切点链、CW最终交互/STEP和整个子阶段验收；circle目标修剪、其它曲线/跨草图编辑、多交点拆分、草图圆角/倒角、关联投影/交线以及P9.3/P9.5其余未完成范围，仍以完整开发计划为准。

证据在[圆弧曲线边界目录](../../.artifacts/p95-arc-curve-boundaries-20261106)。本轮归档前全文/SHA保全在 `archive-closeout-before/`，矩形整节与开始前整节交接只调整允许的相对链接；归档旧前缀与历史失败/SHA日期保全、现行文档链接核对证据在 `archive-preservation-check.json` / `archive-docs-links.json`。文档检查只验证记录与链接，不替代CAD、模型或浏览器验收。


### 原冻结 CW 链的持久支撑调查（root，2026-11-06）

只读CodeGraph与隔离探针明确：漂移从原quarter作者三点开始；保存现有frontend/OCP派生支撑、首次trim后保存、先采用preview再保存，都不能恢复原名义R10切点。原quarter OCP中心约[-2.58645e−15,2.33002e−15]/r10.000000000000002，trim短弧约[-1.95010e−14,8.20795e−14]/r10.000000000000082；真实free/fixed求解及五轮preview/JSON重载仍漂移。显式gp_Circ圆心[0,0]/r10经真实Fixed及五轮重建可以保持，但生产solved→makeThreePointArc又丢失该支撑。

工件临时copy中另加明确新作者条件[0,0]/R10时，保原三点和三操作的链及显式圆边STEP可行性通过；独立disk∩−60°wedge材料双向差0、1solid、209.43951023935392mm³。**新作者条件不是从原三点恢复出来的，当前strict schema不接受它，不能抵扣原冻结链、生产API或浏览器验收。** 原R5000近切两根和hypot伪切拒绝门仍保持；生产四文件与旧CW测试SHA未改。完整范围、实命令、角度转换和必改调用者见[持久支撑研究](../../.artifacts/p95-arc-curve-boundaries-20261106/numeric-next/persistent-support-proposal.md)及`numeric-next/research-handoff.json`。

下一动作是先验证boundary-independent三点创建精度/几何影响界，再贯通正式实际圆支撑、前端创建/编辑/变换、原5DOF、显式OCP建边和preview/JSON/CAS/重开；不靠ULP搜索、隐藏缓存、吞正h²或更换冻结几何。该候选规范尚在隔离研究，生产未改，CW与完整P9.5继续未完成。

## 2026-11-07：P9.5 三点圆弧创建精度规范研究

已完成隔离规范与探针，**生产合同和原CW连续链仍未通过**。三点binary64按精确有理数求外接圆，q只按精确最大局部chord²选择固定二进制网格，圆心与半径sqrt用nearest-even确定；索引超过53bit后的最终double再以有理数检验。候选E=1e-9mm的圆心/半径门证明完整有限弧的数学影响界≤E，不把支撑圆影响界误当有限弧界，也不承诺Math.atan2/cos、OCP或STEP求值均满足该界。

- `.venv/bin/python .artifacts/p95-arc-support-20261107/creation-spec/probe_exact_creation.py`：exit0，107case，101可接受/6按退化或精度拒绝；多尺度、平移、非中点through、大小弧及病态样件，最大证明界1.37713e-11mm。该计数是研究输入，不是生产测试通过数。
- `frontend/node_modules/.bin/vite-node .artifacts/p95-arc-support-20261107/creation-spec/probe_exact_chain.ts`：exit0，原字面三点一次精确创建+隔离持久支撑的trim首→extend首→trim尾链true，每步JSON支撑不变；同轮生产普通链false。R5000近切两根仍拒绝“多个交点”，hypot伪切仍拒绝“数值不确定”，求交门未改。
- 上轮2026-11-06的baseline180/1、circle与angles179/2失败原工件保留；新规范不改写旧日期、旧夹具或失败。没有新增生产字段、constructor或solver建边；候选落地必须同步正式schema、创建/点编辑/变换、持久实际support、原5DOF、显式OCP圆边与preview/JSON/CAS，并验证实际kernel求值和原冻结browser/STEP。

详见[创建规范与完整弧界](../../.artifacts/p95-arc-support-20261107/creation-spec/creation-spec.md)、[跨路径合同审查](../../.artifacts/p95-arc-support-20261107/contract-audit.md)与`creation-spec/research-handoff.json`。研究进程已终态；没有正式库、凭据、新依赖或生产修改，不能据此勾选P9.5。

## 2026-11-07：P9.5 两有限直线共享角普通几何圆角验收

**两有限直线唯一严格共享端点普通几何圆角子集已实施并验收。** `filletSketchLines`计算r/tan(θ/2)退让、内角平分线圆心及靠角through，复用倒角的完整共享角/支路/预算/约束删除proposal，把connector替换普通小arc。保源ID/type/方向/另一端/construction、其它实体及未引用约束；全部源关联关系先确认删除，取消/Esc/非法输入保完整草稿。没有driving圆角半径、专用API/schema字段、稳定拓扑来源、制造目标或任意轮廓减材保证；后续自由编辑可改变R/G1。半径/拟合圆心及端点G1检查的数值门详见[契约](../contract.md)。P9.5/P9.3仍 `[ ]`，原CW曲线边界连续链仍失败。

实际验收命令与结果（前端命令cwd=`frontend/`，其它为repo root）：

| 命令 | 实际结果与证据 |
| --- | --- |
| `npm test -- --reporter=verbose src/sketchFillet.test.ts src/sketchChamfer.test.ts`；收尾`npm test -- --reporter=dot src/sketchFillet.test.ts src/sketchChamfer.test.ts` | 圆角42新+倒角74共116通过；原工具输出摘录与chunk ID明确保存在frontend observed logs，收尾注释后实际完整stdout另存`frontend/unit-terminal.log`，不假称原运行有redirect |
| `npm test -- --reporter=dot` | 746passed/1failed/35files/2.13s/exit1，唯一为原冻结CW链，`frontend/unit-full.observed.log`保原工具输出；不是全绿 |
| `npm run build` | 初exit1，三个新测试回调返回string触发TS2322；仅改void回调后exit0/Vite1.76s。原两轮工具输出及SHA见frontend交接，初失败未覆盖 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_fillet.py -q --basetemp=.artifacts/p95-sketch-fillet-20261107/backend/final-data --junitxml=.artifacts/p95-sketch-fillet-20261107/backend/final.xml > .artifacts/p95-sketch-fillet-20261107/backend/final.log 2>&1` | 16passed/45.48s/exit0：8方向/construction真实圆边/G1，6三平面×正反向且origin[7,-11,13] API/preview/save/reopen/JSON/CAS/history/STEP，1非法/冲突/open/失败batch，1遗留drawing保护与显式删除后CAD |
| `npm run test:e2e -- e2e/sketch-fillet.pw.ts --output=../.artifacts/p95-sketch-fillet-20261107/playwright-initial > ../.artifacts/p95-sketch-fillet-20261107/playwright-initial.log 2>&1` | 初轮2passed/1.1m/exit0；矩形38.9s、反向线19.0s |
| `npm run test:e2e -- e2e/sketch-fillet.pw.ts e2e/sketch-chamfer.pw.ts e2e/sketch-trim-extend.pw.ts --output=../.artifacts/p95-sketch-fillet-20261107/playwright-final > ../.artifacts/p95-sketch-fillet-20261107/playwright-final.log 2>&1` | 最终6passed/2.7m/exit0；新圆角37.0s/20.5s，旧倒角41.0s/20.5s，旧修剪延伸17.6s/18.7s。旧CW有限line边界测试通过不等于新曲线边界冻结链通过 |
| `sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p95-sketch-fillet-20261107/step-readback.xml .artifacts/p95-sketch-fillet-20261107/test_downloaded_step.py > .artifacts/p95-sketch-fillet-20261107/step-readback.log 2>&1` | 最终两实际browser下载2passed/1.81s/exit0；独立Box−(cornerBox−Cylinder)双向材料比较 |

- 后端最初8低层失败/8deselected/4.49s：夹具继承未编辑right-length冗余，却期望underconstrained；改为被圆角消费的left-length后完整16项通过，生产未改。原`backend/lowlevel-initial.log/xml`及原因保留在[后端交接](../../.artifacts/p95-sketch-fillet-20261107/backend/handoff.json)。后端16是完整文件一次运行，不将分组重复范围相加。
- 浏览器全部真实画布/键盘选择→半径输入→删除关联关系先取消再接受→preview/采用→v2保存重开→拉伸4/v3→CAS409保持→JSON和STEP下载。矩形另测Esc、0/空值/过大半径保草稿；反向源线选择2→1，实际两源方向/未编辑端点与新arc方向对应。source/edited请求与project/preview工件保原动态ID，未人工替换几何，证明真实frontend helper进入API与CAD。
- 后端26份独立材料检查加最终2份实际下载均valid、1solid、extra=missing=0mm³。R2圆角20×10×4期望784+4π=796.5663706143591mm³；实际下载分别796.5663706143614及796.5663706143603mm³，bbox约[0,0,0]→[20,10,4]，ymin约−1.8e-15mm。下载同v3项目与geometry，四line+一arc、5唯一ID、1闭合wire；[普通下载回读](../../.artifacts/p95-sketch-fillet-20261107/fillet-rectangle-readback.json)与[反向下载回读](../../.artifacts/p95-sketch-fillet-20261107/fillet-reversed-readback.json)。不把double尾差写成严格整数或字面全等。
- root逐张目检最终两草图与两实体截图：圆角/三个手柄和固定标签可辨、五段闭合、工具完整；默认实体视图比例较小但v3、20×10×4及圆角实体可辨。视觉结果不代替STEP。独立只读[圆角审查](../../.artifacts/p95-sketch-fillet-20261107/fillet-review.md)无必须修项，720组数值自检370合法/350保守拒绝；这是辅助探针，不加到正式unit计数。
- 修改入口：`frontend/src/sketchGeometry.ts`的filletSketchLines、`SketchCanvas.tsx`的圆角半径/confirm/Esc、新`sketchFillet.test.ts`、新`e2e/sketch-fillet.pw.ts`。旧倒角E2E的相同流程移至`e2e/sketchCornerFlow.ts`复用，旧动作未改并最终联合通过；App/API/schema/生产backend本轮不改。新backend测试复用既有CAD/API/版本helper。契约/架构/gap/frontend README/机械技能同步实际子集。
- 测试及服务均已终态，8000/5173无监听；无本轮环境阻塞。没有读取正式项目库/模型凭据，没有依赖升级、数据库迁移、部署、提交或推送。未重跑全后端/solver/真实模型；ARM64 P8.1独立卷与P8.5综合验收仍未完成，production_validated=false。

[完整圆角工件](../../.artifacts/p95-sketch-fillet-20261107)保命令、源码SHA、初失败、终态与文档搬移验证。已收尾倒角原2026-11-06流水归入[原验收归档](validation-p95-chamfer-20261106.md)，圆弧曲线边界失败与创建规范仍保留在当前文档。下一步按创建规范贯通正式支撑表示/真实OCP与原冻结链；其它曲线圆角/倒角、关联投影、P9.3真实单Vertex多直接后代继续未完成。

收尾文档检查：`.venv/bin/python .artifacts/p95-sketch-fillet-20261107/check_docs.py`与`git diff --check`最终通过，26文档/275本地链接有效，103任务状态不变，倒角正文/接续除相对链接与EOF空行外保全，原CW测试SHA不变。中间EOF空行清理使旧断言比较末尾空行失败，改为仅比较末尾空白规范化后正文，记录保存在docs-check-eof-initial.observed.log，未改历史正文/失败/日期。
