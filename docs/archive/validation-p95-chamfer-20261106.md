# 两有限直线几何倒角原验收记录

原记录日期：2026-11-06；2026-11-07归档，只修相对链接。现行状态见[开发计划](../development-plan.md)。

## 2026-11-06：P9.5 两有限直线几何倒角实施与初步证据

本节记录倒角已实施行为和已终态初轮范围；最终联合浏览器/STEP与收尾状态由root另追加，不据初轮或普通CAD成功勾选P9.5/P9.3。原冻结CW连续切点链仍失败，不改为expected-failure/skip或通过，倒角不替代该未完成项。

- 同草图两distinct finite line、相同construction且恰有一对端点局部坐标逐分量严格相等。两距离按源选择顺序，从角朝各自另一端退让；有限距离>1e-9mm、严格小于源线长，实际move/两remain/connector>1e-9mm、两角向单位向量叉积abs>1e-10。第三line/arc端点和第三有限line内部/数值不确定支路拒绝；point、circle及arc内部不是本helper的支路扫描范围，不自动拆分或转移约束。
- 原schema同时核输入与完整proposal，±10000mm作者坐标和64实体等预算保持；距离不新增10000mm硬上限。保两源ID/type/construction、方向与另一端，追加第一退让点→第二退让点的新ID普通line，保其它实体/未引用约束。确认删除所有源linked草图约束，取消/Esc保原草稿；图纸遗留非法引用422保当前/历史版本和旧工件，不自动级联删除。
- 无driving倒角距离/连接关系、专用API、schema/数据库字段、新依赖、P9.3作者来源或制造目标。距离只用于本次坐标proposal，改源不自动保持退让或连接；局部helper不能保证任意闭合轮廓倒角都是减材，仍须真实CAD/STEP核最终材料。草图圆角、其它曲线/跨草图倒角与关联投影仍未完成。

新增 `backend/tests/test_sketch_chamfer.py` 的收尾16项由8真实方向/construction edge、6三平面×双向/非零origin API、6非法draft/失败batch合并1项、CNC遗留标注保护1项的通过分组并集完整覆盖，无missing/extra；**未声称一次完整收尾文件或全后端运行**。另有真实frontend helper输出→普通API/STEP联验1项，不拿手写fixture替代实际helper。后端命令全部用隔离默认项目库的 `sh scripts/test-backend.sh`，7轮逐字命令、session/exit/JUnit/耗时见 `backend-commands.json`：

| 真实命令（仓库根目录） | 实际原结果 |
| --- | --- |
| `sh scripts/test-backend.sh backend/tests/test_sketch_chamfer.py -k proposed_lines -q --junitxml=.artifacts/p95-line-chamfer-20261106/backend-lines-initial.xml > .artifacts/p95-line-chamfer-20261106/backend-lines-initial.log 2>&1` | 8 passed, 8 deselected, 1 warning in 4.34s /exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_chamfer.py -k real_preview_cad -q --basetemp=.artifacts/p95-line-chamfer-20261106/backend-cad-initial-data --junitxml=.artifacts/p95-line-chamfer-20261106/backend-cad-initial.xml > .artifacts/p95-line-chamfer-20261106/backend-cad-initial.log 2>&1` | 6 passed, 10 deselected, 1 warning in 39.03s /exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_chamfer.py -k invalid_coordinates -q --basetemp=.artifacts/p95-line-chamfer-20261106/backend-atomic-initial-data --junitxml=.artifacts/p95-line-chamfer-20261106/backend-atomic-initial.xml > .artifacts/p95-line-chamfer-20261106/backend-atomic-initial.log 2>&1` | 1 passed, 15 deselected, 1 warning in 6.73s /exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_chamfer.py -k cnc_drawing -q --basetemp=.artifacts/p95-line-chamfer-20261106/backend-cnc-initial-data --junitxml=.artifacts/p95-line-chamfer-20261106/backend-cnc-initial.xml > .artifacts/p95-line-chamfer-20261106/backend-cnc-initial.log 2>&1` | 1 failed, 15 deselected, 1 warning in 3.22s /exit1 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_chamfer.py -k cnc_drawing -q --basetemp=.artifacts/p95-line-chamfer-20261106/backend-cnc-physical-data --junitxml=.artifacts/p95-line-chamfer-20261106/backend-cnc-physical.xml > .artifacts/p95-line-chamfer-20261106/backend-cnc-physical.log 2>&1` | 1 passed, 15 deselected, 1 warning in 6.44s /exit0 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_chamfer.py --collect-only -q > .artifacts/p95-line-chamfer-20261106/backend-collected.log 2>&1` | 16 tests collected in 3.54s /exit0 |
| `sh scripts/test-backend.sh .artifacts/p95-line-chamfer-20261106/test_backend_helper_link_initial.py -q --basetemp=.artifacts/p95-line-chamfer-20261106/backend-helper-initial-data --junitxml=.artifacts/p95-line-chamfer-20261106/backend-helper-initial.xml > .artifacts/p95-line-chamfer-20261106/backend-helper-initial.log 2>&1` | 1 passed, 1 warning in 7.22s /exit0 |

- 八组低层核bottom/right四种作者方向×construction/solid，真实LINE edge/start/end、保源ID/另一端/方向/属性、18mm/7mm残段、sqrt13mm connector和闭合wire；构造组不生成实体轮廓。源/编辑preview不修改原输入，普通三条改线仍12DOF，不假装新增驱动关系。
- 六API样件覆盖XY/XZ/YZ的normal/reverse extrude4与origin `[7,-11,13]`，source preview绑定v1、edited preview绑定v2，源矩形v2→倒角v3。真实保存、独立重开store/app、CAS409（preview和update）、JSON重构/history旧STEP及全部旧版本raw/列表/关联工件字节保持通过。其它两边和construction guide及未引用约束保持；CAD source800mm³→edited788mm³。
- 六非法draft均实际调用build_geometry并返回geometry_failure且无新model.step；API422和包含后续length99的失败batch原子拒绝，current/history/版本列表/全部旧工件保持。越±10000mm与zero-line在worker输入模型层拒绝；1e-11mm微线与fixed-bottom+原length20冲突在真实solver/CAD失败；缺非构造connector在真实extrude open-profile门失败。未把这些层次全部误称为OCCT实体已生成后失败。
- 合法CNC fixture为独立Box30×20×6 STEP进口物理实体及offset[5,5]的20×10内部贯穿cut。bottom-length20的用户0.1mm线性公差已合法保存；proposal删除两源linked约束而保留图纸引用时，`422 invalid_parameters`原子拒绝并保护所有历史raw/工件。只有显式delete_drawing_annotation+update_sketch批量动作后才允许新CAD：stock3600−source1200=2400mm³→stock3600−edited1182=2418mm³，原图纸/工件仍保历史。未扩制造标注目标。
- 保留CNC初失败：`backend-cnc-initial.xml/log` 1failed/3.22s/exit1，夹具误选进口装配/reference根节点，实际409 `part_geometry_missing`；仅改为`source_has_geometry`实体选择后1passed/6.44s。修前源码 `backend-test-before-cnc-physical-fix.py` 与原XML/log/data保持，未改生产保护门。

30份实际下载/回读STEP独立材料：六API各source/edited/JSON/reopened24、非法保护最终基线1、CNC source/edited2、真实helper source/edited/JSON3。参考独立Box−解析triangle棱柱，按cq.Plane.named转换三平面/原点和拉伸方向，不调用生产builder造参考；所有valid/1solid，双向actual−reference/reference−actual最大体积差均0mm³，见 `backend-material-results-initial.json`。默认XY矩形20×10、退让2/3、extrude4：197mm²/788mm³、bbox `[0,0,0]→[20,10,4]`。

`backend-helper-input-initial.json`为真实`chamferSketchLines`生成器输出的不可覆盖副本；生成命令 `frontend/node_modules/.bin/vite-node .artifacts/p95-line-chamfer-20261106/emit_chamfer_fixtures.ts`，当时源码SHA保留。动态connector ID和全部helper/preview/saved实体严格相等，退让2/3和几何未人工替换；仅将created_at绑定实际保存的源sketch元数据。联验1passed/7.22s、source/edited/JSON三份独立材料通过，详见 `backend-helper-link-initial.json`。普通后端成功不证明editor共享角识别/confirm/cancel。

前端geometry阶段已终态原命令（均在frontend运行），8轮完整说明与收尾SHA见 `geometry-handoff.json`：

| 实际命令 | 原日志 | 实际原结果 |
| --- | --- | --- |
| `npm test -- src/sketchChamfer.test.ts` | frontend-chamfer-initial.log | 67passed/7failed/390ms/exit1；it.each参数数组被展开，测试callback误当数组读取；只修测试数据形状，原门不放宽 |
| `npm test -- src/sketchChamfer.test.ts` | frontend-chamfer-current.log | **74passed/358ms/exit0** |
| `npm test -- src/sketchChamfer.test.ts src/sketchGeometry.test.ts src/sketchTrimExtend.test.ts src/sketchMirror.test.ts src/sketchOffset.test.ts src/sketchRectangularPattern.test.ts` | frontend-geometry-with-known-cw-failure.log | **182passed/1failed/6files/577ms/exit1**；仅原冻结CW链失败 |
| `npm run build` | frontend-geometry-build.log | exit1/TS2322；新测试把construction:boolean写入含point的联合类型，改为明确line夹具，未修改生产geometry |
| `npm run build` | frontend-geometry-build-current.log | **exit0/Vite1.57s** |
| `npm test` | frontend-full-with-known-cw-failure.log | **704passed/1failed/34files/2.26s/exit1**；74新倒角项全部通过，CW仍返回“圆边界交点数值不确定” |

初轮browser/实际下载STEP：

- root实际在frontend运行 `npm run test:e2e -- e2e/sketch-chamfer.pw.ts --output=../.artifacts/p95-line-chamfer-20261106/playwright-initial`，**2passed/1.3m/exit0**，普通矩形42.9s、反向源线30.4s。多选源/两距离、删除linked约束先取消再确认、Escape、拒绝/草稿保护、五线闭合preview、保存重开/拉伸v3、CAS/JSON和实际v3 STEP下载均有断言；本记录保首轮结果，最终新旧联合结果由root另追加。原四图已由root逐张目检，详述及最后同版QA由root补齐。
- 实际 `sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p95-line-chamfer-20261106/step-readback-initial.xml .artifacts/p95-line-chamfer-20261106/test_step_readback_initial.py > .artifacts/p95-line-chamfer-20261106/step-readback-initial.log 2>&1`，session1603、**2passed/1.93s/exit0**。只读两份playwright-initial实际v3下载与同版项目，用独立Box减[(18,0),(20,0),(20,3)]棱柱双向核材料。普通矩形1valid solid/V788.0000000000119mm³/bbox `[0,0,0]→[20,10,4]`；反向线1valid solid/V788.0000000000052mm³/bbox `[0,−5.552e−13,0]→[20,10,4]`；extra=missing=0mm³。JSON在 `chamfer-rectangle-readback-initial.json` / `chamfer-reversed-readback-initial.json`，不覆盖成后续joint日期/结果。

收尾与限制：

- 后端/geometry上述命令全部终态，两个子任务未启动服务；父任务联合browser/STEP已实跑的最终结果、最后源码快照/进程状态及下一动作由root补充，本节不重构或替代。无真实项目库/模型凭据、迁移、提交/推送或部署，未重跑全后端/旧solver全集、真实模型或完整多实体下游工程图/仿真。
- 改动入口 `frontend/src/sketchGeometry.ts`新增helper、`sketchChamfer.test.ts`、`SketchCanvas.tsx`的几何倒角入口（App沿既有props/API复用，未新增本阶段App生产改动）；新backend测试和e2e/sketch-chamfer.pw.ts，未改API/schema/数据库字段。契约、架构、gap、frontend README和机械技能已按真实门与无driving语义同步；原CW数值失败保持，草图圆角、其它曲线/跨草图倒角、投影及完整P9.3/P9.5仍未完成。
- backend只读复核无发现：16case并集、7命令/退出/JUnit/SHA、30材料、167份工件及10源码SHA、仅一行CNC夹具修正均一致，证据 `backend-final-readonly-review.json`。`backend-artifact-manifest-handoff.json`核当时所有backend私有数据与脚本等167份；初53份选文件manifest另保，范围未改写。收尾SHA只证明记录时源码，不声称历史每轮相同。

证据在[倒角目录](../../.artifacts/p95-line-chamfer-20261106/)。倒角五文档与验证追加前原文/SHA保存在 `documents-before-current-capability/`；本轮行为文档链接及源码/原CW文字保全检查在 `document-capability-sync.json`。联合验收状态仍以[开发计划](../development-plan.md)与root补充的实际终态为准，不将本记录的“初步”改写成已经实跑的其它日期或数量。

### 最终联合、下载 STEP 与倒角子集验收（root，2026-11-06）

两有限直线唯一严格共享端点的**普通几何倒角子集已实施并验收**。本项保源ID/方向/另一端/construction，距离按选择顺序，新增普通line连接边；删除所有引用源线的完整约束关系须确认，取消与非法输入保完整草稿。它没有driving倒角关系，不能外推曲线倒角或任意轮廓的减材效果。P9.5/P9.3仍 `[ ]`；原冻结CW连续链仍失败。

- 最终联合实命令（cwd `frontend`）：`npm run test:e2e -- e2e/sketch-chamfer.pw.ts e2e/sketch-trim-extend.pw.ts e2e/sketch-mirror.pw.ts e2e/sketch-offset.pw.ts --output=../.artifacts/p95-line-chamfer-20261106/playwright-joint > ../.artifacts/p95-line-chamfer-20261106/playwright-joint.log 2>&1`。session77269已核终态exit0，**8passed/4.3m**；新矩形/反向线倒角53.7s/28.1s，旧修剪延伸、镜像、偏移各两项通过。原圆弧对曲线边界CW失败用例不在这8项中，不据此称CW已通过。
- 新两browser均走真实画布选择→两退让输入→约束删除确认→求解/采用→v2保存重开→extrude4/v3→CAS409保持→JSON与STEP下载。矩形覆盖Escape、0/达到源长/空值、删除7关系取消及接受；反向line选择2→1、距离3/2，断言真实源方向、距离映射和反向connector。最终草图5line/5唯一ID、0DOF/1闭合轮廓；独立审查见 `ui-readonly-review.md`，无必须修项。
- STEP实命令（repo root）：`sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p95-line-chamfer-20261106/step-readback-joint.xml .artifacts/p95-line-chamfer-20261106/test_step_readback_joint.py > .artifacts/p95-line-chamfer-20261106/step-readback-joint.log 2>&1`。session65119终态exit0，**2passed/1.87s**。仅将initial脚本另存并改为joint输入/输出，initial工件不覆盖；参考为独立Box20×10×4减三角[(18,0),(20,0),(20,3)]extrude4，未调用生产builder生成参考。
- 两实际joint下载STEP均valid、1solid、788mm³，bbox约[0,0,0]→[20,10,4]；v3项目/geometry同版，actual−reference与reference−actual材料均0。实际原值分别788.0000000000119与788.0000000000052mm³，反向bbox ymin为−5.551777240308343e−13mm。详见 `chamfer-rectangle-readback-joint.json` / `chamfer-reversed-readback-joint.json`；不将double尾差写成严格几何整数。backend30份及initial/joint下载4份共34份独立比较材料双向差0。
- root逐张目检joint的`chamfer-rectangle.png`、`chamfer-reversed.png`及两`-solid.png`：画布五边闭合、斜角/端点与固定标签清楚，工具行完整；两实体默认视图比例较小，但实体、v3及20×10×4可辨。该视觉结果不代替STEP材料检查。
- 六份browser初始源快照与joint终态仍相同，已核SHA；最后生产UI构建 `npm run build > ../.artifacts/p95-line-chamfer-20261106/frontend-build-initial.log 2>&1` exit0/Vite1.54s。当前全量前端仍为上方实跑的**704passed/1failed/34files/2.26s/exit1**；没有重跑或改写成全绿，唯一失败为原冻结CW圆弧链。
