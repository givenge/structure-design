# P9.5 平行圆与有限圆弧关联投影逐轮验证

日期：2026-11-07（Asia/Shanghai）。以下为各轮原状态、命令、失败与证据，不合并不同源码或重复节点。当前状态见[开发计划](../development-plan.md#当前接续点)。

## 2026-11-07：平行圆/有限圆弧关联投影实施中

本轮复用model_projection/现有solver/DAG/CAS，domain与service接line/circle/arc及0或2真实endpoint合同；完整circle固定中心/半径，有限arc直接保存实际Circle支撑、ordered端点与trim0.5内点。来源仅四LINE、单circle或ARC+chord普通native extrude root；倾斜ellipse/elliptical arc、cross Definition/STEP、modified-edge与真实交线未开放。当前未完成新投影整体验收，P9.3/P9.5仍`[ ]`。

- `sh scripts/test-backend.sh backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_projection_contract.py -q --tb=short --junitxml=.artifacts/p95-curve-projection-20261107/contract-initial.xml`：51passed/2failed/0.18s，两个新fixture缺少PartDefinition.kind；修fixture后同命令XML改`contract-second.xml`，53passed/0.17s。新19/旧34节点不累计重复，未将protocol结果当实际CAD。
- 公开source桥首批9passed/8.34s，六ARC方向/区间+三circle平面，26源码开末一致；18次memory/HTTP STEP材料双向差0。来源agent记录于`.artifacts/p95-curve-projection-20261107/backend-sources/`，变参/placement/身份与后续projection API仍在运行，未宣布source全部收尾。
- frontend阶段919passed/39files/2.71s、build exit0/Vite1.57s（含类型检查）；新增curve53与store4，原LINE46保持。初次新fixture联合typecheck失败及修复保留于[前端进度](../../.artifacts/p95-curve-projection-20261107/frontend/frontend-progress.md)。新browser2test仅list，尚未执行。

下一步核source完整结果与runtime终态，执行真实HTTP ordinary消费者/JSON/历史/STEP及两browser下载独立材料检查，再做受影响的旧LINE/圆弧/拓扑/图纸回归。不能将旧LINE完成证据或前端绿色单测当新曲线实体验收。

## 整合复核发现与修复

- 首次新绑定保存仍只核line的start/end；circle会缺字段，arc的through/support未核。service复用actual几何比较，新增7个字段变异协议节点，修后60passed/2.64s，原53节点不重复累计。最终与原LINE API合组88节点的同源码结果见后文。
- 绘图原始快照的NaN距离比较不能明确拒绝；所有点、半径及support差值现要求finite且≤1e-9。六种raw drawing变异拒绝，30runtime修后44.68s；原helper下108LINE/arc_support节点保留原时点，修后LINEdrawing专项与当前runtime重新验收，不冒称全108同源码。
- 根ordinary首轮166节点148passed/18failed/314.66s，全部失败来自旧test_sketch_circular_relations.py缺必填support_circle。只包既有authored_arc共享创建，原三点表达式、约束、预期与容差未改；41节点修后3.00s通过。原整组日志及唯一projection比较helper变动导致的源码漂移保留于root-regression/ordinary.*，稳定复跑另列。
- 来源source-guards首轮8passed/4failed/17.40s：三项测试块放错位置，另一项完整圆split实际由seam细分成3条同旧key的trim，仍保ambiguous。修fixture位置/实际计数后source-current-23通过，原输入/材料/精度门未放宽。
- API首次3条合法提案均实际200，随后量测fixture将tuple传给CQ Plane.toLocalCoords而3failed/15.93s；只改为cq.Vector，修后主链3passed/98.74s，生产未因该fixture失败改变。

全部原输出、XML、源码开末快照位于[本轮工件](../../.artifacts/p95-curve-projection-20261107/)。未访问正式库或模型凭据，无新依赖/迁移/部署/提交/推送。

## 最终工程图入口复核

只读审查在真实circle browser项目中将保存report.plane_frame.origin_mm[0]改为NaN，原resolve_drawing_projections仍接受；原复现见[整合审查](../../.artifacts/p95-curve-projection-20261107/frontend/frontend-integration-review.md)。root随后同真实项目实证duplicate/contradictory/作者origin错配/entity_count=0报告也被该原始快照入口接受。正常HTTP保存入口原已严格拒绝这些情况，此补丁只加强工程图读取快照：linked须恰一成功报告、同metadata/整数counts及finite物理frame。

先补frame finite门，在c947acd4fa705cccd0efc842225acf6ccffd4fb1e9f761f260547d74dc43e8ca下，30runtime+1旧LINEdrawing+60协议共91passed/44.579s，29源码开末一致；仍未包含随后报告一致性修复，不改写为最终f94源码结果。最终projection.py为f94f44e91b4f90bf7c08bcdae28acb58e833d5a27f895304737d21d075f0261f，仅raw drawing报告门新增，无HTTP/CAD/solver或frontend改动。两kind覆盖18个非finite frame与16个漏/重/failed/metadata/count变异，专项3passed/7.10s；最终完整同源码复验另列。

根ordinary稳定复跑同原9file166passed/330.902s；原LINE API+新/旧protocol同3file88passed/238.911s，各25app和测试文件开末一致。随后仅上述raw drawing门改变，所有其余24app保持；该唯一差异由最终runtime/工程图与协议专项覆盖，不将这些历史轮次冒称全部当前SHA。原108core修前、source桥23及browser48源亦按其实际源码时点保留。

## 子阶段最终验收与接续

2026-11-07：平行圆/有限圆弧关联正投影子阶段完成。同native Definition，独立单circle或ARC+chord普通extrude root，唯一真实parent与有限弧两端点来源；target为有效独立/同root可恢复plane Datum，法向与实际Circle.Axis平行/反平行。有限弧保完整有向trim，support直接读取实际Circle、through取实际参数0.5；完整圆无作者seam端点。倾斜ellipse/elliptical arc、cross Definition/STEP、modified-edge首次绑定、其它来源与真实交线未完成，P9.3/P9.5及整个开发目标保持未完成。

| 最终范围 | 结果与源码时点 |
| --- | --- |
| 公开source桥 | 23passed/29.42s；26源码开末稳定，58memory/HTTP STEP材料双向差0、2fresh STEP也通过，bbox≤3.373e-12mm，Vertex≤7.093e-13mm。原4cd2时点不重签，之后只projection.py原始工程图门改变 |
| 最终实际runtime/LINEdrawing/协议 | 91passed/46.836s（30curve runtime+1原LINEdrawing+60新旧protocol），29源码开末/当前一致，projection.py=f94f44e…；含非finite几何/frame与漏/重/failed/metadata/count快照拒绝。60protocol与下行88有重叠，不相加 |
| 新曲线HTTP API | 31passed/311.283s，31源码开末/当前一致。50实际投影、40材料比较（34memory/HTTP与6fresh），双向差0；17HTTP与3fresh STEP SHA均核，22拒绝回执。bbox≤2.843e-14、Vertex≤6.124e-16、placement≤1.987e-15mm |
| ordinary稳定复跑 | 9file166passed/330.902s；25app和各测试开末一致，原18缺support fixture失败保留，41旧关系只是包原字典的共享author创建 |
| 原LINE API与协议 | 3file88passed/238.911s；25app和各测试开末一致。上述两行结束后只raw drawing门改变，24其它app不变，该唯一差异已由当前91及31API覆盖，不冒称两行全部当前SHA |
| 全前端与build | 923passed/39files/2.40s，build exit0/Vite1.71s，含类型检查。原E2E、arc math、schema/api unit、LINEfixture保全，旧LINE专用46仅必要helper改名 |
| 正式browser | 3passed/2.4m：circle49.1s、ARC44.2s、原LINE46.2s；48源码开末一致，无失败trace。后续仅backend raw drawing门改变；四PNG逐张目检 |
| root实际下载STEP | 4passed/2.09s，Cylinder/halfCylinder R10→12、height6，双向差0、2个实际Circle完整/有限trim正确；bbox≤4.01e-28mm、真实ARC Vertex≤1.225e-15mm。四个物料结果JSON与原STEP字节保留 |

### 逐字命令

公开source桥：

```sh
sh scripts/test-backend.sh -q backend/tests/test_sketch_circular_projection_sources.py --junitxml=/Users/mac/project/structure-design/.artifacts/p95-curve-projection-20261107/backend-sources/source-current-23.xml --basetemp=/Users/mac/project/structure-design/.artifacts/p95-curve-projection-20261107/backend-sources/source-current-23-pytest
```

最终曲线API：

```sh
sh scripts/test-backend.sh -q backend/tests/test_sketch_circular_model_projection_references.py --junitxml=/Users/mac/project/structure-design/.artifacts/p95-curve-projection-20261107/backend-api/api-final-31.xml --basetemp=/Users/mac/project/structure-design/.artifacts/p95-curve-projection-20261107/backend-api/api-final-31-pytest
```

最终runtime/快照/协议：

```sh
sh scripts/test-backend.sh backend/tests/test_sketch_circular_projection_runtime.py backend/tests/test_sketch_projection_runtime.py::test_target_root_plane_follows_height_and_drawing_resolves_saved_snapshot backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_projection_contract.py -q --tb=short --junitxml=.artifacts/p95-curve-projection-20261107/root-regression/final-snapshot-guard.xml
```

ordinary稳定复跑：

```sh
sh scripts/test-backend.sh backend/tests/test_sketch_features.py backend/tests/test_sketch_circular_relations.py backend/tests/test_sketch_points_tangent.py backend/tests/test_sketch_circular_review.py backend/tests/test_authored_endpoint_topology.py backend/tests/test_derived_point_references.py backend/tests/test_derived_point_drawing.py backend/tests/test_topology_history.py backend/tests/test_edge_sampling_drawing.py -q --tb=short --junitxml=.artifacts/p95-curve-projection-20261107/root-regression/ordinary-stable.xml
```

原LINE API与协议：

```sh
sh scripts/test-backend.sh backend/tests/test_sketch_model_projection_references.py backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_projection_contract.py -q --tb=short --junitxml=.artifacts/p95-curve-projection-20261107/root-regression/line-api-contract.xml
```

frontend目录：`npm test`；`npm run build`；`npx playwright test e2e/sketch-curve-model-projection.pw.ts e2e/sketch-model-projection.pw.ts --output=../.artifacts/p95-curve-projection-20261107/frontend/browser-first`。root STEP：`sh scripts/test-backend.sh .artifacts/p95-curve-projection-20261107/test_browser_step.py -q --tb=short --junitxml=.artifacts/p95-curve-projection-20261107/browser-step.xml`。

全部source、API、browser、普通回归和修复复验都保各自XML/日志/源码时点，不重复累计节点或替换原日期。当前所有测试/浏览器进程终态、8000/5173无监听；无正式库/模型凭据、新依赖、迁移、部署、提交或推送。ARM64独立卷与P8.5综合验收未完、production_validated=false保持。

修改入口为domain/service/agent、sketch_projection/sketch_solver、frontend schema/api/topology/App及新unit/E2E/fixtures；cad/drawing原路径复用。普通作者输入保留，来源变参后预览显示新解；circle截图蓝色普通作者R10与投影/绿色解R12共存符合原显式采用规则，实际consumer/REF/STEP为R12，不能冒称作者自动写回。

下一条动作见[只读Section准备](../../.artifacts/p95-curve-projection-20261107/backend-core/next-section-scope.md)：先在公开单圆Prism与同Definition独立内平行plane Datum上验证实际BRepAlgoAPI_Section完整Circle、unique侧壁祖先和独立薄片材料，再冻结专用来源合同；不借原rim key、mesh封盖或近邻坐标冒作交线来源。该准备未运行Section、不计为完成。

## CAD差距记录中的原接续（原日期2026-11-07）

P9.5持久实际圆支撑与曲线边界最终状态（2026-11-07）：子阶段已完成。精确创建/实际OCP、814frontend/build、84core、稳定8browser/五轮采用、2实际下载STEP、shared raw-loft真实自交拒绝与50file最终1071回归各有独立范围证据；不把原失败或重复轮次改写/累加为全集，详见[完整原日期验收](validation-p95-persistent-arc-20261107.md)。上方2026-11-06“未完成”保留当时阶段状态；现行接续已转有限LINE关联正投影，尚未实施/验收，仅消费同native Definition的四LINE extrude root输出及唯一edge/两个endpoint、上游有效plane Datum。其它曲线/多段拆分、圆/圆弧投影与真实交线和P9.3完整来源仍未完成，当前103项主状态保持。
