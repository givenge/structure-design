# 当前阶段验证记录

接续与完整任务清单见[开发计划](../development-plan.md#当前接续点)。2026-11-08共享Ellipses/准确性质已实施并通过当前定向联合与fresh STEP验收；44文件完整回归因确认严重性能退化已中断封存，typed Ellipse Section公共链尚未完成。P9.3/P9.5仍 `[ ]`，103项主状态/57已勾选。

## 2026-11-08：当前联合与独立STEP复验

`accurate-properties-consumers-green-04` 经 `sh scripts/test-backend.sh` 实跑88项：24准确性质解析/真实native故障、8精确Ellipse Loft、48安全Copy/pcurve/native/history guard，以及8原失败STEP/PDF消费者；exit0、wrapper474.753331s、181源码opening=closing=snapshot=current。完整命令、JUnit、故障native工件与输入保全见[epoch](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-properties-consumers-green-04/result.json)；[独立收据](../../.artifacts/p95-ellipse-shared-fix-20261108/consumers-acceptance-review-01.json)核88唯一case无fail/error/skip、四实际Loft的construction→Modified→Generated与side/材料预算，最大STEP支撑3.0021e-12mm、体积误差1.7241e-10mm³。另一个原Circle尺寸消费者1项通过，见[circle epoch](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-circle-consumer-green-01/result.json)；179源码稳定。

[fresh STEP summary](../../.artifacts/p95-ellipse-shared-fix-20261108/fresh-loft-consumer-01/attempt-01/summary.json) 记录两个不同隔离pytest PID47861/47871、4+4pass/3.070s+3.130s；消费上述当次真实四STEP，并对第二次导出用第二进程读取。实际_part/GeometryPart/preview、体积/CG及三均匀Loft全惯量通过，最大解析误差分别1.7241e-10mm³、5.0649e-13mm、4.1619e-9mm⁵。不同截面仅解析V/CG，未称其惯量独立解析通过。183源码opening/closing/副本一致，原四STEP及result字节不变；[handoff](../../.artifacts/p95-ellipse-shared-fix-20261108/fresh-loft-consumer-01/handoff.md)与[412工件根manifest](../../.artifacts/p95-ellipse-shared-fix-20261108/fresh-loft-consumer-01/manifest.json)封存完整argv/runtime/实际值。两进程均为Python/OCP，不称Gmsh或第三方reader验收。

[静态binding复审](../../.artifacts/p95-ellipse-shared-fix-20261108/static-global-binding-review-02/receipt.json) 六项通过，cad/topology/drawing全部global有绑定，相对原review仅drawing增加一行import、三SHA闭合。原review漏检和regression02真实NameError/中断未覆盖，均保留在[逐轮原文](validation-p95-shared-properties-20261108.md)。

## 2026-11-08：typed前端验收与共享性能回归

前端四文件的typed Ellipse source/request、明确入口、Circle producer与五标量保护已实施；green-02通过1047/1047 assertions、42files与官方build，109源码开闭/snapshot/current一致。新增50唯一case，全套显示标签1038唯一（旧重复excess9），不混称1047不同节点；[独立收据](../../.artifacts/p95-ellipse-section-frontend-20261108/green-02/acceptance-review-01.json)保unit-01共享fixture错误46pass/3fail。fixture仅mock，真实native/API/browser与下载STEP仍未验，后端typed源码仅在.artifacts准备，未宣称公共链已完成。

44文件当前回归出现显著耗时增加。shard1首45条pass报告后超过10min才出现第46条；按旧顺序对应首assembly附近（原regression-01首case16.829s），本轮没有闭合JUnit可认定具体case的正式时长；shard3绘图也耗时。OS sample保存于对应epoch，native调用落在math_KronrodSingleIntegration与BRepGProp_UFunction的CG/I计算，worker主线程等待任务不代表死锁。尚无当前全片结果，不能把已出dot当全部通过。参考点控制仅在artifact做短时独立诊断，同Eps=1e-12/span/CG/I，不以默认Gauss或放宽预算回避。

[当前首volume shape捕获](../../.artifacts/p95-ellipse-shared-fix-20261108/performance-capture-01/capture.json) 来自隔离default_project fixture；通过临时内存monkeypatch只导出实际native输入后抛明确capture错误，build中止，不假成功、不改production。valid19Face/48Edge/32Vertex/1Solid、SHA3585190c…56ad，实际.argv与3.725651s保存在command-receipt-02.json。首次误resolve .venv解释器symlink导致ModuleNotFoundError、无native启动，command-receipt.json保原失败。没有读Store/app.main或真实项目库。

## 当前回归与下一动作

44文件完整回归按[分片计划](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-02-plan.json)在 `regression-properties-03-shard-1/2/3` 运行，当前backend/app、backend/tests及测试配置冻结。各片使用 `sh scripts/test-backend.sh <各片完整文件列表> -q --junitxml=<epoch>/junit.xml`，actual-command.json/source/pytest.log记录真实命令与输入；不能计未闭合case。全片通过后核44文件集合、JUnit唯一标签和source闭合，再开始正式typed Ellipse Section的D1–D3/真实N/S/A/C验收。[来源契约](../../.artifacts/p95-ellipse-section-research-20261108/source-contract.md)和[后端接受矩阵](../../.artifacts/p95-ellipse-shared-fix-20261108/native-guards/typed-section-backend-acceptance-matrix.md)是实现范围，不是当前支持证据。前端四文件契约/明确入口已通过unit/build；backend实现与正式tests只在.artifacts准备草稿。

## 边界与历史证据

普通Sketch仍 `a>b+1e-9`、fixed-only范围，native等半轴Ellipse不转Circle；周期seam不授予semantic endpoint。typed输出必须显式ellipse，producer仍单ordinary Circle extrusion；不增加angle cutoff或放宽1e-9mm/1e-8mm³预算。全公共链尚未验收。

外部默认reader删除planar pcurve、tiny imported rod完整build在preview tessellation失败、旧imported cap source key在性质修正后missing均如实保留。P8.1 ARM64独立卷挂载/权限/迁移/验证备份/新目录恢复和P8.5综合真实模型仍未验，production_validated=false。无真实项目库/模型凭据访问，无新依赖/迁移/部署/提交/推送。

[shared数值研究及逐轮失败原文](validation-p95-shared-properties-20261108.md)、[Ellipse研究/997前端半轴差修复](validation-p95-ellipse-research-20261108.md)、[此前完整四LINE斜切512/994](validation-p95-oblique-line-section-20261108.md)和[完整归档索引](README.md)保留各自原日期、命令、源码和失败；本轮没有新browser/Gmsh验收，也不把旧范围混作typed通过。

## 2026-11-08：regression03性能退化中断封存

三片由明确owned pytest PID47842/47840/47841收到SIGINT后自然闭合，无SIGTERM/SIGKILL；exit2，JUnit分别只记录50/35/119已完成case，3153.093/3127.042/3158.647s。所有runner/pytest/worker已退出，各179源码opening/closing/snapshot/current一致；日志/JUnit/完整argv及中断请求保留，[独立中断收据](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-03-interruption-summary.json)。不把部分case加到完整回归通过总数。此前“仍运行”段落为当时观察，本节是当前关闭状态。

闭合JUnit确认assembly实例case716.865s、重叠检查676.727s、drawing annotation537.837s；与OS native GK CG/I积分样本一致。实际首volume BRep根为Compound而非Solid（唯一Solid不等于根类型），3D及2D均有degree1/nonrational Bezier，已更正性能分类前提。参考点更改产生约1.32e-4mm³ V漂移，不采用；同point adaptive Eps=1e-12短时诊断不是生产验收。`native-adaptive-routing-01/`仍在artifact核解析V/CG/9I、periodic双pcurve、原子域与compound/empty/contact/repeated/fault；原point fullGK独立参考PID51172有1500s限额，未闭合不计通过。生产尚无性能patch，typed后台shadow仅纯domain验证准备，不是当前生产通过。

下一步先闭合共享性能修正，再同源定向与完整44文件回归；typed真实native/API/browser仍待依赖。P9.3/P9.5保持 `[ ]`，无server启动或真实库访问。

## 2026-11-08：adaptive反例与更小的标量GK修正方向

[两种原生方法根对照](../../.artifacts/p95-ellipse-shared-fix-20261108/native-adaptive-routing-01/current-method-comparison-root-01.json)核实际同BRep SHA、同Eps=1e-12/参考点、source与输入不变：fullGK native15.221783s、adaptive0.004996s；V差6.9849e-10mm³、CG差6.3949e-13mm、9I最大差2.26498e-6mm⁵。default张量尺度约2.635e8，比较是数值方法一致性诊断，不是解析I真值，也未称绝对1e-8mm⁵通过。

完整TORUS的adaptive解析I误差约5.854e-8mm⁵，放大r10/h4 CYLINDER约1.0973e-6、CONE约1.6460e-7；原生error estimates很小仍不代表9I预算。宽adaptive候选不采用；原失败轮、修订轮和独立native源码/occurrence审核保在`native-adaptive-routing-01/`，不进入生产路由。

调用核对发现full `volume_properties`生产消费者仅`cad._part`；其余`volume`均只读取标量Mass。因此准备更小的修正：标量使用同reference/Eps/span GK，只计算Mass并保native error/Mass finite门；full性质仍原GK CG/I与全9I校验。此方向不把未计算CG/I报告为物理量，不改几何精度或拓扑，不引入分类/缓存/错误回退。尚未应用，先RED新增标量trust-boundary与真实rationalEllipse/empty/contact/repeated tests，再实际default及完整44文件回归。

[typed候选纯D收据](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/result.json)已44/44唯一nodes通过，实际app只来自shadow，181production源闭合；这是未应用草稿，不是生产GREEN。native35前两轮均1pass/34 setup errors：先空target错误进入full build，再projection_context的parts=[]被误作完整Geometry；未进入34 resolver断言，不判定为生产native缺陷。原轮日志/源码保留，当前改为先full build获取refs、独立context build取source shape，之后提供空target draft；下一真实native轮仍待闭合。

## 2026-11-08：标量GK生产RED→GREEN与待闭合消费者

最小patch仅`topology.volume`六行替换原full性质别名；与冻结candidate逐字相等，`volume_properties`/`surface_properties`函数逐字不变，normal source门见[root implementation review](../../.artifacts/p95-ellipse-shared-fix-20261108/native-scalar-volume-01/root-implementation-review-01.json)。新20tests先经隔离脚本RED（12fail/8pass，31.97s、wrapper32.5502s），随后GREEN **20/20唯一case/17.626s**（wrapper18.3375s），181输入source opening/closing/snapshot/current一致；[独立根收据](../../.artifacts/p95-ellipse-shared-fix-20261108/scalar-volume-green-01/root-acceptance-review-01.json)。覆盖placed五原语、有理/近圆/placed Ellipse、empty/contact/repeated/nested/mixed、bad error/Mass、未计算CG/I读取trap与native exception不重试。

[14真实形状probe](../../.artifacts/p95-ellipse-shared-fix-20261108/native-scalar-volume-01/result.json)中同point/current BRep scalarGK Mass=fullGK Mass=66780.83652976948逐位相等，scalar native0.0002902s；五解析原语最大V误差3.1264e-13mm³，四实际Loft STEP scalar/full逐位相等，source/BRep byte未变。不报告未计算CG/I。原12文件manifest仍封存，root额外review不重写原交接。

`scalar-properties-consumers-green-01`同时经隔离脚本跑原88定向与实际default assembly/drawing2；已报告88但当前无闭合JUnit/result，不能宣布90通过。当前backend/app/tests/config冻结；完整44文件回归尚未重启。

补充独立静态review发现既有raw OCP/binding RuntimeError可被cad部分legacy宽catch吞掉；defined native return-error/nonfinite→NativePropertiesError已有保护。现有scalar直接异常不重试测试不代表caller全链硬拒绝。下一步准备最小三性质函数normalization及caller fault RED，待当前epoch关闭后新源实施，不能将该问题留作“已完全保护”的共享收口。

更新scalar函数的新shadow另外23纯contract/protocol通过（JUnit2.376s/wrapper2.8628s），[收据](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/protocol-23-01/acceptance-review-01.json)。原44纯D/35OCP的原源epoch独立保留，35采用修订fixture；不将候选通过混作当前production/API/C/browser验收。

## 2026-11-08：标量性能修正90定向正式闭合

[根验收收据](../../.artifacts/p95-ellipse-shared-fix-20261108/scalar-properties-consumers-green-01/root-acceptance-review-01.json)核**90/90唯一case通过**（88原性质/Loft/guard/STEP消费者+2真实default），无fail/error/skip，JUnit290.326s/wrapper291.1398767s，181源码opening/closing/snapshot/current完全相等。runner51893/script51896/pytest51906及resource tracker均已退出；此前“仍在跑”是当时观察，本节为闭合结果。

真实default assembly case87.932s、drawing case39.444s，旧regression03中断epoch对应716.865s/537.837s仅作参考：并行负载不同，不称同条件性能倍率。full质量属性的正常算法仍逐字相同，保CG/全部9I。当前没有backend任务运行；下一步补raw native异常包装，再新源定向与44文件完整回归，P9.3/P9.5未勾选。
