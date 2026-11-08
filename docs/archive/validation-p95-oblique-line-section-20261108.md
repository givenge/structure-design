# 2026-11-08：P9.5 四 LINE 完整横截斜切 Section 子阶段验收

本轮接续此前公共四 LINE 平行/反平行来源链。正式斜切扩展已完成实现和同源码验收；P9.3/P9.5 与完整开发目标仍未完成。当前状态见[开发计划](../development-plan.md)，来源边界见[Section 契约](../sketch-section-contract.md)。本档案中的命令和证据均为 2026-11-08 的实际执行，旧时点、原失败和开始前接续原文保留在下方。

## 实现与调用范围

- `backend/app/sketch_section.py` 只新增 `_line_axial_intersections`，并扩展 `resolve_line_section_loop`。从四个唯一 fixed native side Face 的实际共同边 `IsSame` 证明恰四条唯一作者轴边，再核有限 LINE trim、稳定横截及每条实际区间的严格内交点。`abs(n·direction)>1e-12` 为横截数值门，区间保留 1e-9 mm 边界余量；没有新增产品角度规则。
- Section 构建仍核四个新 LINE Edge 和四个真实共享新 Vertex，全部 root Face/Edge/Vertex（包括 untracked）的 Generated/Modified、唯一父来源和 actual ancestor、Vertex 两 incident side 与其父轴两实际 side 一致、连通闭环、wire 成员 `IsSame`、trim/UV/world 1e-9 mm 精度；全部通过才附加新 Section 身份。
- 保留 Circle|Loop strict union、四 Face 配对请求、canonical Sketch +4/+1、constraint ID 作为共同 operation、四私有 resolved IDs/精确 Fixed 锁、完整组保护/删除、construction 切换、CAS/history/rollback/JSON/fresh 和绘图。新身份不包含尺寸、坐标、倾角、版本、mesh 或 ordinal。Circle 内核及其它 helper/key AST 与上一公开源相同，Circle 仍只接受轴向平行/反平行。
- 新增 native29、runtime10、API6 和 frontend2/E2E；同步 agent 提示及机械技能。schema、公共 API 结构和前端生产代码无本轮变更。已有草图 Datum、普通 polyline/八 Coincident 和斜向拉伸消费者直接复用。

## 同源码正式回归

| 执行 epoch | 通过节点 | JUnit suite 秒 | testcase 秒合计 | 结果 |
| --- | ---: | ---: | ---: | --- |
| core-final-01 | 384 | 456.452 | 453.676 | 无 failure/error/skipped |
| API oblique-final-01 | 6 | 240.908 | 236.272 | 新斜切公共链 |
| API normal-01 | 45 | 600.033 | 595.379 | 原四 LINE 回归 |
| API circle-01 | 55 | 565.350 | 560.734 | 原 Circle 回归 |
| agent-offline-01 | 24 | 8.106 | 1.724 | 另34 deselected；与 core 重复2 |

根代理独立解析 JUnit 后为 **512 个不同后端通过节点**，即384+106+22；smoke42、runtime-smoke2 和 API-smoke2 与正式节点重复，不累加。独立 artifact-only solver gate **2 项**另列：实际双轴正例通过，将第四条实际 solved cq.Edge 平移0.25mm必须 `invalid_section_precision` 且无可采用实体。该 gate 的源码收据是检查后 SHA，不能称为开闭快照。

core178源开闭、保存副本、current相同；各API177源双时点副本/current相同，三个cohort与core相同；offline177源开闭/current同core。前端994/41文件通过（Loop47，本轮新增2），build通过。unit/build107源开闭相同；之后只修新E2E locator一处，当前差异明示保留，已测试/编译 frontend/src 与unit源码无变化。两个最终browser135源开闭、副本/current全同，26个app源匹配core及API。

前端 oblique browser：实际test59.258s，report63.234721s；Circle：实际test69.852s，report76.757485s；二者各1项、无skipped/flaky/unexpected。不能把runner wall、report、test duration和JUnit suite/testcase合计互相替代。

完整实际 argv（均在仓库根运行；旧证据目录已存在，复跑需另选新 epoch，不覆盖这些目录）：

```sh
sh scripts/test-backend.sh backend/tests/test_sketch_line_section_runtime.py backend/tests/test_sketch_line_section_sources.py backend/tests/test_sketch_section_sources.py backend/tests/test_sketch_section_runtime.py backend/tests/test_sketch_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_line_section_protocol.py backend/tests/test_sketch_line_section_agent.py backend/tests/test_sketch_projection_runtime.py backend/tests/test_sketch_circular_projection_runtime.py backend/tests/test_sketch_line_section_oblique_sources.py backend/tests/test_sketch_line_section_oblique_runtime.py -q --basetemp=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/core-final-01/tmp --junitxml=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/core-final-01/junit.xml
sh scripts/test-backend.sh backend/tests/test_sketch_line_section_oblique_references.py -q --junitxml=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/api-epochs/oblique-final-01/junit.xml --basetemp=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/api-epochs/oblique-final-01/pytest-temp
sh scripts/test-backend.sh backend/tests/test_sketch_line_section_references.py -q --junitxml=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/api-epochs/normal-01/junit.xml --basetemp=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/api-epochs/normal-01/pytest-temp
sh scripts/test-backend.sh backend/tests/test_sketch_model_section_references.py -q --junitxml=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/api-epochs/circle-01/junit.xml --basetemp=/Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/api-epochs/circle-01/pytest-temp
sh scripts/test-backend.sh backend/tests/test_sketch_line_section_agent.py backend/tests/test_domain_service.py backend/tests/test_tasks.py backend/tests/test_attachments.py -q -k 'agent or model or provider or parser or task or attachment' --junitxml=.artifacts/p95-oblique-line-section-20261108/agent-offline-01/junit.xml
sh scripts/test-backend.sh .artifacts/p95-oblique-line-section-20261108/checks/test_oblique_solver_edge_gate.py -q --basetemp=.artifacts/p95-oblique-line-section-20261108/checks/tmp --junitxml=.artifacts/p95-oblique-line-section-20261108/checks/solver-edge-gate.xml
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:e2e -- sketch-oblique-line-section.pw.ts --output /Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/frontend-browser-2/playwright --reporter=list,json
npm --prefix frontend run test:e2e -- sketch-model-section.pw.ts --output /Users/mac/project/structure-design/.artifacts/p95-oblique-line-section-20261108/frontend-circle-browser-1/playwright --reporter=list,json
.venv/bin/python .artifacts/p95-oblique-line-section-20261108/root-audit.py
```

## 实际 native、消费者和材料

- 新native九正例含单/反倾角、双轴、反向拉伸、anti-normal、XZ/YZ、凹四边及root/target offsets；18次memory/STEP薄体比较双向差0。独立reference用作者角点/实际平面方程构造，不从返回UV或solver Edge重建。最大新STEP体积误差4.146727405895945e-11 mm³，native精度误差3.9968028886505635e-15 mm；九正例有468完整父history方法行。旧13native/26比较也在本轮源重验，因此现LINE薄体共44比较。
- 新API6覆盖capture/保存/四私有锁、平行↔斜切身份、ordinary反向四LINE/八Coincident、沿倾斜normal拉伸6、安全倾角/双轴/宽高z跟随、CAS/history/JSON/两个fresh进程/三PDF，以及四类实际valid四Edge反例的拒绝与原版本/历史/文件/材料保全。独立Box角点和保存quaternion平面方程构造斜向prism及真实union；API矩形实例为未嵌套identity，不能外推任意实例。
- 三API cohort合计72材料比较双向差0，30实际HTTP STEP+6fresh STEP、9PDF、90HTTP拒绝+12local drawing拒绝。新6内88实际UV误差最大5.9580819677934555e-15 mm，体积误差1.0663825378287584e-10 mm³、bbox误差4.867217739956686e-13 mm。
- 实际UI创建Datum center[10,5,4]、X8°/Y−6°，选四原生side、完整+4/+1保护，ordinary闭合polyline+八Coincident、拉伸6、保存/重载/JSON；再用UI修改X10°/Y−4°。两实际下载STEP分别2038.6545334078983和2042.5800509363899 mm³，均valid/1Solid/13Faces/28Edges，独立作者polygon+保存quaternion+normal prism+Box union双向材料差0。交叉倾角reference差约33.332/37.257 mm³，可识别旧倾角未跟随。当前Circle R8H8/R10H8两下载亦valid/1Solid/双向材料差0。
- 根代理直接查看两张斜切PNG：构造四线及ordinary消费者、Coincident标注可见；现有内部滚动使顶部控件部分位于截图边界。倾角和锁的实际语义以浏览器断言、preview及STEP材料为证，不能由二维截图独立证明。前端代理另查看两张Circle PNG；未新增产品文案。

## 独立审查和证据完整性

[独立评审](../../.artifacts/p95-oblique-line-section-20261108/review.md)无开放实质性问题。轻量实际native门核1正例+4拒绝：一个/全部同几何非IsSame side复制、vertical与start-cap。七源开闭一致，无app.main/database/store导入。评审独立核core+API490节点，没有重复运行重型矩阵；root再核offline去重为512。此前公共阶段P3父Face/axial角色交叉复用已关闭，原RED/修复证据留在原目录。

[根审计](../../.artifacts/p95-oblique-line-section-20261108/root-final-audit.json)实际SHA/size核core1174、API2290非DB、frontend491工件。API106个测试SQLite仅stat大小，未读内容，不将代理manifest里的DB SHA称为root独立核验。四实际browser STEP/独立reference和材料收据逐核，Circle AST重比此前冻结源；旧root-final-audit未重新运行。103主任务/57已勾选，P9.3/P9.5 `[ ]` 未变。

完整分组交接：[核心](../../.artifacts/p95-oblique-line-section-20261108/core-handoff.md)、[API](../../.artifacts/p95-oblique-line-section-20261108/api-epochs/handoff.md)、[前端](../../.artifacts/p95-oblique-line-section-20261108/frontend-validation.md)。工件是本机忽略目录，仓库文档保存契约和接续，新checkout不保证带这些文件。

## 原失败与源码时点

- 旧native安全斜切拒绝用例明确演进为同一平面完整四轴正例；旧源码快照仍在上一阶段目录，其余旧native测试函数AST相同。旧2026-11-07和此前2026-11-08公共阶段统计未改日期或伪称current重验。
- `frontend-browser-1`使用错误的Datum form作用域locator，Section/CAD前timeout；135源开闭一致。仅修新增E2E为页面精确combobox，重跑browser-2通过。原trace/context/log/源码保留。
- 补充`frontend-e2e-typecheck-1`缺现有`@types/node`对node:fs/promises/process的声明仍失败；无新依赖，官方build和实际Playwright通过。不能将补充typecheck改成通过。
- 初统计checker误比bare/nested SHA形状，原错误JSON保留后修checker；不是源码漂移或几何失败。新smoke/正式矩阵各自时点和日志保留，不重复计数。

## 未完成与直接下一动作

本子集不包括Ellipse/其它Section、多loop、cap-clipped/vertical/touch/rim拓扑、crossDefinition/STEP来源、modified-stage首次绑定、Datum birth和P9.3真实Vertex多直接后代。后续Ellipse先做artifact-only原生研究：圆柱中心斜切、端盖裁切、近圆分类、全部父history与独立conic薄体memory/STEP；生产Circle拒绝门不放宽，研究不等于正式支持。

下一Ellipse研究首轮已实际执行 `.venv/bin/python .artifacts/p95-ellipse-section-research-20261108/checker.py attempt-01`，exit1/0.054s，native cylinder轴参区间fixture断言失败、cases为空、源码无变化；[原failure](../../.artifacts/p95-ellipse-section-research-20261108/attempt-01/failure.json)保留。其actual native参数区间不能直接假定作者0..H；需在真实轴位置/方向下核世界端点，再新epoch重跑。typed链只读审查发现Ellipse fixed-only、Circle-only source、恢复字段与native精度门等触达点，研究和正式接入均未完成。该失败不能影响已完成四LINE斜切验收，也不授予Ellipse能力。

ARM64 P8.1独立卷挂载/权限/迁移/验证备份与新目录恢复仍需实际环境，P8.5综合真实模型/工艺/机构验收仍缺，production_validated=false。无正式项目数据/模型凭据访问，无新依赖/迁移/部署/提交/推送。最终进程/端口和文档检查另见本轮root-document-closure.json及计划顶部；完整目标active。

## 本轮开始前的接续原文（原日期与结论）

以下从本轮before副本搬入，历史“当前/未完成”只代表正式斜切扩展前。

### 原计划当前接续点

- 当前目标：2026-11-08 用户重新启用完整开发目标，active。**公共四 LINE Section 已完成受限子阶段**：Circle|Loop严格union、四Face配对、完整canonical Sketch/+4/+1、四私有ID/精确Fixed锁、全成员保护/组删除、ordinary消费者、保存/CAS/history/JSON/fresh/drawing、frontend/browser/实际下载STEP。103项主状态完整、57已勾选，P9.3/P9.5仍 `[ ]`，不将该子集算作整项完成。
- 已验来源：同native Definition独立单circle或四非construction LINE ordinary extrude root、严格内独立有效plane Datum，法向平行/反平行。首次current Face唯一且root/final实际IsSame、放置世界fingerprint核验；后续declared-root恢复允许consumer消耗final sides。四新Edge唯一side Generated+ancestor，四新Vertex唯一axial Edge Generated，完整history含untracked；wire实际共享、闭合、成员保留。constraint ID为共同operation，所有新key重算，不以坐标/mesh/ordinal命名。范围见[Section契约](../sketch-section-contract.md)。
- 实际验收：**467不同后端**=core345+新API45+Circle API55+offline额外22；另2实际solver-edge正/负控制通过。core175源/API174源开闭/current相同。前端992/41files（新45）、build4、Loop browser1/46.898s及Circle browser1/41.814s通过；Loop134源闭合且26app匹配core。Circle前端早于组删除确认的3处diff及后补Loop-only父角色校验/测试的2处diff明确保留，其单实体分支未变。独立审查发现的Loop父Face/axial角色交叉复用P3已用一行校验和malformed case修复，正负控制独立复核通过。
- 原生证据：当前core13正样件/26memory-STEP材料和ordinary消费者5比较双向差0；API46材料、19HTTP STEP+4fresh、6PDF、81HTTP+12local drawing拒绝，88实际端点误差最大3.66205343881779e-15mm。浏览器Box20×10×8/24×12×8、CylinderR8H8/R10H8四实际下载STEP各valid/1Solid/独立双向材料差0。斜四边/旋转frame共享UV的求解舍入修复由当前epoch覆盖。
- 命令与证据：`.venv/bin/python .artifacts/p95-public-line-section-20261108/core-run.py core-final-01 ...`、API `api-epochs/run.py final-01|circle-01 ...`均实际委托 `sh scripts/test-backend.sh ... -q --basetemp=... --junitxml=...`；offline/gate直接用同隔离脚本。前端 `npm --prefix frontend test`、`npm --prefix frontend run build`、`npm --prefix frontend run test:e2e -- sketch-line-section.pw.ts` 与 `npm --prefix frontend run test:e2e -- sketch-model-section.pw.ts`。完整argv/回归分解/原失败见[本轮档案](../archive/validation-p95-public-line-section-20261108.md)、[当前验证](../validation.md)、[根审计](../../.artifacts/p95-public-line-section-20261108/root-final-audit.json)。
- 修改入口：`domain.py::SketchSectionLoopSource`、`sketch_projection.py`四Face capture/recapture与全部私有成员解析、`sketch_solver.py::solve_sketch`全部ID/四Fixed、`service.py::SketchSectionLoopRequest`与共享保存/采用/预算/HMAC/组guard；frontend schema/API/App/Canvas/topology；新runtime/protocol/API/agent tests、Loop fixture/E2E，agent/机械技能同步。cad/drawing本子阶段没有专用新增框架，已有全部ID消费者通过真实验收；git差异含前阶段累计工作。
- 历史保全：原2026-11-07单圆440/947和内部桥144/171源、停止两文件初稿各保持原epoch/日期，见[单圆](../archive/validation-p95-public-section-20261107.md)、[内部桥](../archive/validation-p95-line-section-bridge-20261107.md)、[停止交接](../archive/validation-p95-section-handoff-20261107.md)。本轮core fixture两失败、API test漂移、初typecheck/build失败、browser早源、统计checker两错误均保留；最终通过不改写它们。所有累计未提交工作与本机工件保留。
- 尚未完成：斜切plane、ellipse/其它Section组件、crossDefinition/STEP、modified-stage首次绑定，以及P9.3其它来源/真实Vertex多直接后代；当前不对这些授予能力。Datum无birth字段，同ID/同位姿原子替换允许。mock-provider只验新schema/prompt，真实模型及历史暂停提示迁移未验。
- 环境阻塞：ARM64 P8.1仍缺独立卷挂载/权限/迁移/验证备份与新目录恢复，解除方式是在独立挂载卷实跑保全/恢复；P8.5综合真实模型/工艺/机构验收仍缺，发布须P8.1/P8.5均过，production_validated=false。无正式项目数据/模型凭据访问，无新依赖/迁移/部署/提交/推送。最终运行状态由根审计记录；公共链测试均终态，8000/5173无监听。
- 下一来源研究已实际完成：Box20×10×8中心斜切的四fixed side/四actual axial父来源、sharedVertex/UV/world及独立薄体memory/STEP双向差0；vertical/cap-clipped/rim三种有效四边反例均不满足同一父来源资格。175源开闭/current匹配本轮core，生产门仍真实unsupported_section_plane；这是实验，不是斜切功能。208完整父history记录和186工件清单见[研究packet](../../.artifacts/p95-oblique-line-section-research-20261108/packet.md)。
- 下一条可直接执行动作：按[来源方案](../../.artifacts/p95-public-line-section-20261108/next-section-scope.md)扩四LINE Prism完整横截斜面的正式桥，先用四fixed侧面的实际共同边证明四axis，再核每轴严格内点和全部Generated/ancestor/共享成员；补反向/双轴/变换/凹轮廓及cap-touch/weld歧义矩阵。正式native与公开消费者联验通过后才扩公共plane范围，当前仍平行/反平行。公共链/审查/实验子任务均终态，无运行中CAD/pytest/server，8000/5173无监听；完整目标继续active。

### 原当前验证

# 当前阶段验证记录

接续见[开发计划](../development-plan.md#当前接续点)。2026-11-08 公共四 LINE Section 完成受限子阶段：严格 Circle|Loop来源和请求、四成员私有解析/精确锁、原子保护/删除、普通消费者、CAS/history/JSON/fresh、drawing、前端和实际下载STEP。完整[契约](../sketch-section-contract.md)、[逐轮档案](../archive/validation-p95-public-line-section-20261108.md)保留范围、命令、源码时点和原失败。

## 2026-11-08：当前冻结证据

- 后端 **467不同JUnit节点通过**：core345、新Loop API45、旧Circle API55、offline24中额外22；另有2项独立实际solver-edge正/负控制通过。core175源、API174源开闭/current一致；checker29项为测试后收据，其中28共享源与最终core冻结源相同，独立checker本身仅核current SHA。
- 前端 **992/41files**通过（新Loop45）、build4通过；独立P3父角色互异漏验已修复、RED和正负复核保留；最终Loop浏览器1项46.898s通过，134源开闭/current和snapshot相同，26app匹配core。Circle浏览器1项41.814s通过，使用最终backend；前端早于组删除确认3diff及Loop-only父角色校验/测试2diff保留，单Circle分支未变。
- 当前源码13native正样件/26薄实体材料比较、core普通consumer内存/STEP/fresh5比较、API46材料比较双向差全0。API19实际HTTP STEP+4fresh、6PDF、81HTTP拒绝+12local drawing拒绝；88实际端点误差最大3.66205343881779e-15mm。
- 最终浏览器实际下载Box20×10×8/24×12×8与CylinderR8H8/R10H8，均valid/1Solid，独立双向材料差0；截图直接查看。验证下载文件与独立几何，不以网页体积或STEP字节相同代替材料证明。

[核心](../../.artifacts/p95-public-line-section-20261108/core-handoff.md)、[API](../../.artifacts/p95-public-line-section-20261108/api-epochs/handoff.md)、[前端](../../.artifacts/p95-public-line-section-20261108/frontend-validation.md)、[根审计](../../.artifacts/p95-public-line-section-20261108/root-final-audit.json)与[独立审查](../../.artifacts/p95-public-line-section-20261108/review.md)保留完整argv/JUnit、源码快照/SHA和工件。必要命令是runner委托的 `sh scripts/test-backend.sh ...`、`npm --prefix frontend test`、`npm --prefix frontend run build`、`npm --prefix frontend run test:e2e -- sketch-line-section.pw.ts` 与 `npm --prefix frontend run test:e2e -- sketch-model-section.pw.ts`；准确参数见逐轮档案，不覆盖原epoch。

## 下一动作和实际边界

P9.5下一来源的实际实验已完成：中心斜切满足四fixed side/四actual axial父来源与共享Vertex，UV最大约3.55e-15mm；独立author薄体memory/STEP双向差0，STEPvolume误差约4.14e-11mm³。vertical/cap-clipped/rim三个有效四边反例均不满足同一来源资格。175源开闭/current与core相同，生产门仍unsupported_section_plane；208history/186源与CAD工件清单、命令及限制见[研究packet](../../.artifacts/p95-oblique-line-section-research-20261108/packet.md)。这不是正式来源或公共功能验收。

下一步按[六正例与拒绝矩阵](../../.artifacts/p95-public-line-section-20261108/next-section-scope.md)扩正式四LINE斜切来源桥，先证四侧面actual共同边和四axis严格内点，复用全部history/ancestor/真实共享member；再补公开预览/保存/重算/消费者/CAS与实际STEP联验。当前公共plane仍须轴向平行/反平行；Ellipse/其它曲线、crossDefinition/STEP、modified-stage首次绑定仍未实现。P9.3真实多直接Vertex后代和其它来源未完，P9.3/P9.5保留 `[ ]`，103项中57完成。

无正式项目库/模型凭据访问，无新依赖、迁移、部署、提交/推送。P8.1 ARM64独立持久卷与权限/迁移/验证备份/新目录恢复、P8.5综合真实模型仍未验；production_validated=false。Datum无birth字段，同ID/同位姿原子替换允许；真实模型及历史暂停提示迁移未验。完整目标active，结束/接续运行状态以计划顶部与最新审计为准。

## 历史证据入口

2026-11-07单圆公共链440后端/947前端、初major-arc/HMAC缺口和修复见[单圆档案](../archive/validation-p95-public-section-20261107.md)；四LINE内部桥144节点/171源/26材料、初fixture/checker失败见[内部桥档案](../archive/validation-p95-line-section-bridge-20261107.md)。当时清除目标后的未验两文件草案与无实跑结论见[停止交接](../archive/validation-p95-section-handoff-20261107.md)。这些是原日期源码时点，不能改写为本轮验证。
