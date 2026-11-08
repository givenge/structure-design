# 当前阶段验证记录

本文件保留直接支撑接续的持久圆弧实现、回归问题与当前验收。2026-11-06圆弧曲线边界原失败、持久支撑调查、三点创建规范研究及2026-11-07普通圆角原验收全文见[原日期归档](validation-p95-arc-fillet-20261106-07.md)；初失败、原字面输入、stdout/XML和证据路径保留。继续开发见[当前计划](../development-plan.md)，其它历史入口见[归档索引](README.md)。

## 2026-11-07：P9.5 持久实际圆支撑实施与验收中

圆弧曲线边界子阶段仍未收尾，P9.3/P9.5主项仍 `[ ]`。正式arc required support_circle及精确三点创建已接入；实际圆心/半径是圆的权威，三个作者点是有向见证，加载/preview/JSON/保存不重新拟合。solver保原5DOF和through的有向参数角色，显式gp_Circ建边；唯一交点、正h²双根、hypot伪切、同圆与退化拒绝门保留。没有旧JSON适配器、新依赖、数据库迁移或正式项目库读写。

实际已完成的初轮证据（frontend命令在frontend目录，其余在repo root；每轮stdout保存在本轮目录，不把前轮改写为最新结果）：

| 实际命令/范围 | 实际结果 |
| --- | --- |
| `npm test -- src/sketchArc.test.ts`，原独立107输入逐位参考；`npm test -- src/sketchArcIntegration.test.ts` | 最初54数学与7持久联验通过；原字面CW三操作和逐步JSON成功。全部前端最初808/37files通过；原source保全22文件快照、57原三点表达式及unit/browser匿名测试调用序列 |
| 微角modulo审查与最小修复后 `npm test` / `npx tsc --noEmit` | 首轮新case 54passed/1failed保留；最终当轮57数学、全前端811/37files/3.03s、typecheck exit0。108独立有理参考全部binary64一致（102accept/6reject），原107输入没有替换；新增共享near-start case |
| `npm run build` | 当轮build exit0/Vite1.94s；既有Zod与500kB chunk warning保留，最新完整build另列下节 |
| `sh scripts/test-backend.sh -q backend/tests/test_arc_support.py ...`，core初轮 | 49passed/182.01s：26共享case、strict支撑、六大小方向弧、原5DOF、offset/Translation/Rotation与三平面×reverse的五轮preview/JSON/save/reopen/CAS/history/STEP；追加kernel/共圆绘图6passed/3.53s。这些是各自初轮范围，不以重复运行相加 |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts --grep 'a finite arc boundary' --output=../.artifacts/p95-persistent-arc-20261107/playwright-initial` | 原冻结CW browser初轮1passed/41.8s（总47.1s），原输入/三操作不改；真实preview/采用/保存v2重开/拉伸v3/CAS409/JSON与STEP下载完成 |
| `ARC_BROWSER_OUTPUT=playwright-initial sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p95-persistent-arc-20261107/step-initial.xml .artifacts/p95-persistent-arc-20261107/test_downloaded_step.py -k sector` | 实际下载CW 1passed/1deselected/2.08s；valid/1solid，独立R10 cylinder∩−60°wedge双向材料差0。只验收这个实际下载，不将尚未运行的CCW计入 |
| 8file transforms-initial、7file drawing-consumers-initial，逐字command JSON保留 | 283passed/510.41s，67passed/151.21s。前者含mirror/offset/三阵列/原arc_boundaries/fillet/chamfer；后者含图纸来源与尺寸消费者 |
| 18file topology-initial | 93failed/85passed/23errors/116.29s，原shared arc内存shape与同配方expected同错，STEP回读invalid、assembly invalid_solid与来源失败；最小shared STEP diagnostic也失败。日志与初源码不覆盖，不能将错误内存shape的双差0当正确材料 |
| gate-seam初轮→v2 targeted | 首轮2failed/5passed/66deselected/4.55s：CQ arclength求值把极小through压到start导致重复点，以及新拒绝测试的1e-9 binary64超过精确预算。改用实际OCP curve参数求值；测试改8e-10以确实通过输入门，不改生产预算。v2 11passed/4.16s：原shared extrusion正/反完整STEP/material/source、巨大支撑精度拒绝、shifted真实输出检测、tiny through和尺度/共圆绘图 |
| solver-initial（14files） | 4failed/334passed/856.43s，四个midpoint样件在测试中将r5三点缩放至r8却保留旧support r5，preview输入正确拒绝；独立真实curve.positionAt(0.5)断言尚未执行且保留不改。fixtures正在同步相同缩放和镜像支撑并复验；初失败保留，不能算最终通过 |

STEP根因及修复：显式gp_Circ原以世界+X固定seam，shared弧修面导致错误材料与无效STEP；将周期seam放在作者start、局部参数0→abs(sweep)，保实际center/radius/sense。生产输入与输出均检查实际OCP curve点及拓扑端点，对对应原见证或原5DOF求解点绝对距离≤1e-9mm，无法证明时报invalid_geometry，不将径向见证预算用于合并正h²交根。上述初轮时精确creator与domain/完整Zod/arcGeometry的重复浮点area门尚在统一；现已统一并复验共享阈值，最终结果见下节。

全工件在[本轮目录](../../.artifacts/p95-persistent-arc-20261107)；frontend-math/frontend-fixtures/modulo-review/area-review、backend-core/backend-fixtures分别保逐字命令、stdout、XML、初失败与SHA。当前唯一未收尾验收为50file完整稳定后端回归；shared raw-loft拒绝及API保护、正式精确area/kernel、CW/CCW和旧操作浏览器、五轮采用、两下载独立STEP与四截图均已通过，见下节。当前子任务与下一动作见[接续点](../development-plan.md#当前接续点)，本记录不替代完整103项清单。

### 正式前端、浏览器与实际下载收尾（2026-11-07）

前端数学59项及原107+新增2输入的独立有理参考完成：109case（103数学接受/6拒绝）全部binary64一致；共享28case（23数学接受/5拒绝）。重复float面积判定已删除，domain/Zod用同一精确>1e-9mm²门；正1e-16 modulo保持跨语言一致。root补越界失败准确诊断及拒绝保草稿test后，`npm test > ../.artifacts/p95-persistent-arc-20261107/frontend-final.log 2>&1` **814passed/37files/3.31s/exit0**，`npm run build > ../.artifacts/p95-persistent-arc-20261107/frontend-build-final.log 2>&1` **exit0/Vite1.75s**（含类型检查）。新越界test首1failed/7skipped保在coordinate-diagnostic-before.log；未改原范围/退化门或原旧拒绝断言。

后端正式core最终`sh scripts/test-backend.sh backend/tests/test_arc_support.py -q --basetemp=.artifacts/p95-persistent-arc-20261107/backend-core/final-data --junitxml=.artifacts/p95-persistent-arc-20261107/backend-core/final.xml > .artifacts/p95-persistent-arc-20261107/backend-core/final.log 2>&1` **84passed/183.66s/exit0**。覆盖原5DOF、六方向大小弧、非中点through角色，28创建fixture、23数学接受case全部真实preview/kernel（三角度见证及拓扑端点），22接受/最大原点误差1.451974809092896e-11mm，threshold_binary64_above_1e-9明确invalid_geometry/空输出；数学通过不保证实际kernel通过。三平面×反序原CW五轮preview/JSON/save/reopen/CAS/history/STEP中，每一轮对原字面点累计≤1e-9，支撑保持。此轮之后仅shared raw-loft fallback新增自交拒绝门，其专门验收及50file完整稳定回归仍须另记，不能把84称作所有后端通过。

root实际浏览器命令（cwd=frontend）：

| 原轮命令 | 原结果 |
| --- | --- |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts e2e/sketch-trim-extend.pw.ts e2e/sketch-mirror.pw.ts e2e/sketch-offset.pw.ts e2e/sketch-linear-pattern.pw.ts e2e/sketch-circular-pattern.pw.ts e2e/sketch-rectangular-pattern.pw.ts e2e/sketch-fillet.pw.ts e2e/sketch-chamfer.pw.ts e2e/solver-weld-sweep.pw.ts --output=../.artifacts/p95-persistent-arc-20261107/playwright-final > ../.artifacts/p95-persistent-arc-20261107/playwright-final.log 2>&1` | **15passed/4failed/19项/15.5m/exit1**；原300s/60s门不扩大，四个原trace/error-context保留 |
| `npm run test:e2e -- e2e/sketch-arc-curve-boundaries.pw.ts e2e/sketch-circular-pattern.pw.ts e2e/sketch-linear-pattern.pw.ts e2e/sketch-rectangular-pattern.pw.ts --output=../.artifacts/p95-persistent-arc-20261107/playwright-retry-stable > ../.artifacts/p95-persistent-arc-20261107/playwright-retry-stable.log 2>&1` | 固定前端源码后 **8passed/4.9m/exit0**，包含原4失败与同文件4旧通过节点，不把两轮重复项累计为新增数量 |

- 首轮CCW在finish前31.078s出现真实Vite hot updated App/Viewport/SketchCanvas，页状态重置，第二preview等待超过原300s；trace摘录在browser-first-ccw-diagnostic.json。它不能归为kernel/求交失败，也没有删除原timeout或更换原输入。稳定复跑CCW42.1s、CW43.8s，两条冻结匿名测试的原三点与三操作调用序列保全。
- 混合圆周/矩形旧断言把源见证through直接旋转/平移到副本；明确点编辑后源through变为0.5，副本保自身原2/3角色，两者仍同几何5DOF。E2E改比真实参数0.5及支撑圆心/半径/首尾/方向，不改原作者点、操作、实体/约束数量、材料或DOF断言。线性旧非法10000步距明确越界，单实体精确门先返回了泛化退化反馈；只补准确坐标诊断，并加拒绝/输入不变unit，原invalid-draft断言保留。两个稳定混合项及线性均通过，实际下载四/六实体保留。
- CW/CCW关闭前实际执行五次preview→采用，逐轮input与preview都对同一采用前baseline核支撑字面相等、三个见证点累计≤1e-9；各轮JSON原动态ID保留。后续真实保存v2/重开/拉伸4mm/v3、CAS409拒绝保项目、JSON与STEP下载完成。旧镜像/offset/圆角/倒角/trim/solver-weld sweep的首轮通过仍各有原结果，四file复跑不声称十file全集同次全绿。
- `ARC_BROWSER_OUTPUT=playwright-retry-stable sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p95-persistent-arc-20261107/step-retry-stable.xml .artifacts/p95-persistent-arc-20261107/test_downloaded_step.py > .artifacts/p95-persistent-arc-20261107/step-retry-stable.log 2>&1` **2passed/1.84s/exit0**，回读两实际下载同版v3项目/JSON/STEP及全部五轮JSON。独立quarter cylinder∩正XY Box与−60°wedge：valid/1solid，extra=missing=0mm³，支撑[0,0]/R10。quarter V314.1592653589885、bbox[0,0,0]→[10,10,4]；sector V209.43950870405143、bbox[0,−8.66025402139504,0]→[10,1.939668e-12,4]。sector相对解析200π/3体积差约−1.53527e-6mm³，在原abs1e-5验收内；不写成名义字面相等，也不把OCP的1e-9点门外推为STEP的同等误差保证。五轮最大累计点误差quarter6.123234e-16mm、sector1.069508e-14mm，源/图纸/版本关系来自实际工件。
- root逐张目检稳定复跑四截图：两闭合草图/两构造边界和固定标签清楚、工具未裁掉；v3实体为quarter/60°sector，读数10×10×4与10×8.66×4可辨。默认实体比例较小，视觉证据只支撑实际形状与状态，不替代STEP。截图在playwright-retry-stable两目录，前轮CW截图及失败截图保留。
- browser/unit/build/下载回读均终态；shared-loft质量门另有下节专门终态，50file最终旧回归仍由后端子任务继续。没有真实模型、部署或正式库/凭据操作，P9.3/P9.5仍 `[ ]`；最终主状态与下一动作见当前计划。

### shared raw-loft真实自交拒绝与旧拓扑细节核验（2026-11-07）

原mixed retained/discarded三截面r5/r6/r7、z0/4/8、中间inner-b through `[0,3.25]` 的raw回退体，实际memory存在10个BOPAlgo_SelfIntersect，STEP回读7个。BRepCheck-valid、两份STEP DATA字节一致及同配方expected不能证明可交付；fresh/prior-fail/bypass检查排除输入污染，clean/ShapeFix/fuzzy不能修。仅shared raw-loft fallback新增 `BRepAlgoAPI_Check(fallback.wrapped, False, True).IsValid()`，失败以 `invalid_solid: shared loft fallback has self-intersections` 原子拒绝，正常loft路径保持。具体诊断、原源码/SHA和真实STEP见 [core交接](../../.artifacts/p95-persistent-arc-20261107/backend-core/handoff.json)。

`sh scripts/test-backend.sh backend/tests/test_shared_loft_fallback.py -q --basetemp=.artifacts/p95-persistent-arc-20261107/backend-core/shared-loft-guard-final-data --junitxml=.artifacts/p95-persistent-arc-20261107/backend-core/shared-loft-guard-final.xml > .artifacts/p95-persistent-arc-20261107/backend-core/shared-loft-guard-final.log 2>&1` **4passed/8.36s/exit0**。保原mixed输入和membrane history门；验证memory及STEP实际自交、生产拒绝、API422 geometry_failure保current/history及所有原STEP字节，baseline独立cylinder可交付；合法rectangle/circle raw fallback仍BOP有效、memory/STEP独立材料双向差0。初轮3passed/1failed/7.07s是blank manufacturing不接受CNC stock测试基线，改为普通circle extrusion后v2 4passed/8.32s；生产guard未再改，全部初日志保留。

旧偶然拓扑细节按独立证据最小同步，原输入、材料与版本保护仍保留：反序shared arc真实为1合法wire，独立R5 cylinder∩120°wedge∩y≥1.5拉伸5的解析V111.41412231442486，memory/STEP双向材料差0、原外4/inner missing；pointtouch为两个D轮廓，各独立解析体积约4.07637331677，原origin[30,30,40]/reverse5 API仍422 invalid_cut并保原版本/history/STEP；merged loft左侧两对作者沿Generated→ReShape→Sewing映射同一最终edge、保两个key/ambiguous，原6faces/4tracks、右unique及内部removed保持，独立cone/wedge/cutoff及STEP材料差0。三原节点稳定 **3passed/15.14s**，另raw独立节点及三个只读probe的原命令、来源SHA、材料证据见 [独立核验](../../.artifacts/p95-persistent-arc-20261107/topology-review/README.md) 与 backend-fixtures/regression-index.json。

原topology-final的pytest临时loft STEP在复制前已被pytest清理，manifest明确available=false；之后mixed-loft-material-diagnostic的5.33s实际重跑才固定两份STEP。不把这两份文件当作原435.49s运行下载，原测试快照与失败stdout/XML仍保留。最终完整旧回归正在同一稳定源码上分三组覆盖50个不同files；最终计数与结果待XML终态后追加。

### 最终50文件稳定回归与子阶段收尾（2026-11-07）

shared raw-loft guard稳定后，实际以 `sh scripts/test-backend.sh -q` 分三组运行全部50个不同后端files。各组逐字argv、独立basetemp、开始/结束时间、前后24个backend源码SHA、stdout/result/XML均保留：

| 完整命令与范围 | 实际终态 |
| --- | --- |
| [all-final-solver-features.command.json](../../.artifacts/p95-persistent-arc-20261107/backend-fixtures/all-final-solver-features.command.json)，15files | **377passed/1305.82s/exit0** |
| [all-final-transforms-import.command.json](../../.artifacts/p95-persistent-arc-20261107/backend-fixtures/all-final-transforms-import.command.json)，9files | **322passed/1100.67s/exit0** |
| [all-final-topology-drawing.command.json](../../.artifacts/p95-persistent-arc-20261107/backend-fixtures/all-final-topology-drawing.command.json)，26files | **372passed/1077.71s/exit0** |

root独立读取三XML，以classname+name去重：**1071个不同passed节点，0失败/错误/跳过/重复**；50file清单及所有测试源码SHA与开跑matrix一致，三组backend开末SHA与当前源码均一致，见 [root-final-backend-check.json](../../.artifacts/p95-persistent-arc-20261107/root-final-backend-check.json) 和 [回归索引](../../.artifacts/p95-persistent-arc-20261107/backend-fixtures/regression-index.json)。旧六初轮1068test及失败日志保留；新增质量/材料检查后的节点数按这次XML计数，不把前轮或4guard等重叠项累加。

据814前端/构建、109精确参考、84核心范围、稳定8browser、两下载独立STEP/五轮累计检查、4guard与1071最终回归的各自实际证据，**持久实际圆支撑及圆弧目标对圆/有限圆弧边界子阶段完成**。84核心实跑在guard之前，1071最终回归在guard之后；不称二者为同次全后端全集，也不把十file browser首轮15/4改写成全绿。原冻结输入/动作、22旧快照、57三点表达式保全；最后只读trace复审见 [root-final-review.md](../../.artifacts/p95-persistent-arc-20261107/root-final-review.md)。

完整103项主状态未改变，P9.3/P9.5仍 `[ ]`；其它曲线/多段修剪、模型关联投影/交线和真实单Vertex多直接后代仍未完成。后端、浏览器、unit/build和STEP回读均终态；8000/5173无监听。下一子阶段已完成只读范围准备：有限LINE、同native Definition、明确extrude root输出阶段、唯一父edge与两个endpoint、同阶段可恢复或独立有效plane Datum；投影还未实现或验收。第一动作是冻结专用model_projection与source-aware preview合同，复用现有DAG/cache延迟求解，完成20→24的独立box-minus-notch API/STEP链，再接入按钮与统一几何锁定；详细准备见 [后端范围](../../.artifacts/p95-persistent-arc-20261107/next-projection-scope.md) 与 [前端调用链](../../.artifacts/p95-persistent-arc-20261107/next-projection-frontend.md)。

没有本轮外部阻塞、正式库/凭据读取、新依赖、迁移、部署、提交或推送。旧JSON arc缺support_circle按唯一当前合同拒绝；P8.1 ARM64独立卷/P8.5综合验收及production_validated=false保留，真实模型与部署没有在本轮重验。
