# 2026-11-08 共享 Ellipse / 准确性质逐轮验证原文

归档时点：88联合与两独立STEP进程已通过、44文件完整回归运行中。以下保留原日期、失败、源码时点和接续文字，不覆盖为当前通过声明。

# 当前阶段验证记录

接续见[开发计划](../development-plan.md#当前接续点)。2026-11-08完成Ellipse原生来源及近圆pcurve研究、前端半轴差表示修复；**Ellipse Section公共链仍未实现**。P9.3/P9.5保持 `[ ]`，103项主状态/57已勾选。

## 当前已核证据

- [六样件根审计](../../.artifacts/p95-ellipse-section-research-20261108/root-research-audit.json)：生产修改前178输入源码开闭/snapshot/current，96全父双history收据；20°完整Ellipse精度/材料过，cap-clipped两弧两线。1e-4rad默认memory/STEP体积超1e-8mm³预算；1e-6rad半轴差不可表示；1e-8rad实际Circle的plane误差8e-8mm超1e-9mm。五tilted production Circle resolver实跑拒绝。十双向Boolean差均0不是全材料通过。
- [近圆独立根核](../../.artifacts/p95-ellipse-section-research-20261108/root-near-circle-audit.json)：72非数据库工件SHA/size、生产修改前33/32/30/29四成功source epoch、七实际读入参数恢复、两轮16实际Copy Modified/member行。显式pcurve八memory精确通过；四shared profile路径和12默认STEP失败；九组参数×两文件18读回仍失败。安全post-transfer Copy恢复后误差−8.5265e-14mm³、独立双向差0；新STEP默认读再次失败。原shape/STEP/3D曲线/位置保留。
- STEP writer实文件保持5 ELLIPSE/0 CIRCLE/6 PCURVE，默认reader删除普通planar pcurve后近圆投影变长轴Circle。Gauss/Kronrod收紧积分均不能解除。上游OCCT V7_9_3源码及URL/SHA保留，不声称它证明本地二进制补丁来源；CadQuery2.8.0/OCP7.9.3.1不变。
- [前端根核](../../.artifacts/p95-ellipse-section-research-20261108/root-frontend-gap-audit.json)：schema半轴差与后端同为 `a>b+1e-9`，三完整Sketch Zod边界。RED9case实际2失败复现；修复后**997case/41files**、Ellipse9项及官方build通过，107源码开闭/snapshot/current与344工件SHA/size已核。既有JUnit标题碰撞保留，988唯一标签不能混称997不同节点。仅两生产/测试文件变更，无UI/API/Section权限变更。

实际命令为`.venv/bin/python .artifacts/p95-ellipse-section-research-20261108/checker.py attempt-01`（exit1/0.053786s，无cases）、修研究fixture后`attempt-02`（exit0/2.247s，观察完成）；artifact-only precision/GK与diagnostic01/02/03/05/06完整argv见[研究档案](validation-p95-ellipse-research-20261108.md)。前端 `npm --prefix frontend test`、`npm --prefix frontend run build`。根独立audit仅核已有收据，不重新跑native实验。首fixture失败、epoch02终预算断言、epoch04语法错误、STEP parser KeyError79及前端首audit错误假设均保原文件/日期。

## 2026-11-08：shared pcurve正式实施进行中

artifact-only candidate attempt06已exit0：4正例、2合法trim但full资格拒绝、14fault、fresh、2Sphere NULL退化边；59Copy行/11双向差0，最大体积误差3.446e-11mm³。根核31冻结源及[314工件](../../.artifacts/p95-ellipse-shared-fix-20261108/root-candidate-manifest-audit.json)，[交接](../../.artifacts/p95-ellipse-section-research-20261108/precise-pcurve-candidate/handoff.md)保attempt03/04/05及原epoch。没有把这些旧源与新production混验。

当前shared helper已进入topology/profile、cad._valid/全部caller及reference面、step_nodes与各STEP回读、drawing。43原_valid调用中12原忽略return均采用新shape。通用native等半轴Ellipse保类型；普通Sketch表示规则仍 `a>b+1e-9`。imported每solid体积在恢复后验，Area签名变化导致旧捕获source key missing须明确失败/重选/回滚。

新基础RED 4fail/4pass、API另1fail；green01 6pass/3fail来自Modified wrapper规范化取向，已按实际IsSame member修复，失败/177源保留；green02 **10pass/9.42s、177源开闭同**，尚不包含随后equal-native/per-solid两修正。实际source snapshot/日志/JUnit/native STEP/PDF见 `.artifacts/p95-ellipse-shared-fix-20261108/`。native guards attempt02实际40/41通过、179源闭合；真实两相同近圆Ellipse loft经_valid后体积误差+4.893048242e-7mm³仍超1e-8，未修且不称通过，原文件保留。独立side/pcurve/mass积分诊断进行中。当前38文件/848case联合仍运行，独立代码review已完成无未修静态阻断，但不能替代此真实材料失败；详细句柄及下一动作见计划，不将进行中标完成。本段后续须用真实终态更新。

后续同日guard attempt08 **47/48通过**，仅上述Loft材料失败；[根核](../../.artifacts/p95-ellipse-shared-fix-20261108/root-native-guard-epoch-audit.json)验证179源opening/closing/snapshot/current相同。attempt02/05/06仅guard测试文件与当前不同，各自179冻结源仍闭合；attempt07的checksum/size/physical node-kind三拒绝均通过。已真实覆盖selected static STEP及独立进程第二transfer、版本/实例/SHA/size、正常Ellipse no-op、旧cap key missing与重选唯一及源字节/node ID保护。微小rod原生cut移除1.0000982376e-6mm³ > EPS，未复现早期invalid_cut；完整build确实在preview tessellation失败，测试保留该下游失败，不称完整交付通过。03/04旧辅助预算与preview失败保留。

Loft独立诊断已确认实际非有理U14/V1 B-spline side与作者精确extrusion支撑双向最大偏差约1.1903e-8mm，cap Edge在side pcurve世界支撑差约2.1351e-8mm，超过原1e-9；cap area本身仅−5.684e-14mm²。收紧Gauss/Kronrod可降低体积积分误差但不能消除side几何偏差；当前仍未修、未通过。正在对原生ThruSections第三precision参数等真实控制实证，不用prism替换作者Loft/history。

后续constructor-controls实际11组（ruled true/false×pres3d 1e-6/1e-9/1e-10/1e-12，及非ruled smoothing/degree 8/14/20）exit0/28.057s，但全部仍为相同几何/材料失败。OCCT V7_9_3对应源码表明两wire经CreateRuled，GeomFill_Profiler对conic固定使用Confusion/C1/16/14近似而不使用pres3d；源码观察不等于证明本地二进制补丁来源。mutable-input-control的4组exit0/10.513s，`SetMutableInput(False)`保两原solver wire及两author Edge BREP，实际Generated Face仍各唯一真实成员；True改变原BREP，3D curve handle/range/location/radii/axis参数原样，不能只凭3D参数不变声称原BREP未改。[根核179源epoch](../../.artifacts/p95-ellipse-shared-fix-20261108/root-loft-diagnostic-epoch-audit.json)确认各opening/closing/snapshot；原主diagnostic只有guards测试文件与当前不同。尚未把任何控制引入production，正在独立验证精确Nurbs转换及组合history/STEP。

后续exact-Nurbs 4控制exit0/17.316s、179源闭合，原作者BREP保持/实际Modified及ThruSections Generated真实、side双向支撑≤7.33e-15mm，但native边界实际变为BSPLINE；默认体积误差+2.10~+2.70mm³和fresh STEP不通过，GK含CG/I才落入≤4.60e-11mm³。cap-audit exit0/9.232s、179源闭合，全rational degree/knots/multiplicity/weights/homogeneous系数及257同参支撑通过，近圆两cap默认Area各+1.069943mm²、adaptive各+5.684e-14；属于真实默认quadrature错误。原CQ Volume(tol1e-12/1e-14)误差−1.4834e-7/+1.06785e-8仍失败；少量exact Uknots只使tight标量过，默认体积仍+1.89996mm³、Area各+0.180404mm²。没有把geometry/tight scalar正例当全现有Area/CG/I/caller闭合，也没有换生产测量。具体完成交接及矩阵见[guards终态](../../.artifacts/p95-ellipse-shared-fix-20261108/native-guards/handoff-08.md)与[typed后端接受矩阵](../../.artifacts/p95-ellipse-shared-fix-20261108/native-guards/typed-section-backend-acceptance-matrix.md)。下一步核准确native性质的最小完整caller范围，停止增加大量knots控制。

同日38文件联合终态为 **848不同case通过**、3063.45s、3个FutureWarning；[完整argv](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-01/actual-command.json)及[result](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-01/result.json)保留原时点。177 source opening/closing/snapshot一致，848 JUnit标签也唯一，原script/pytest PID已结束。这是准确properties/Nurbs生产修改之前的完整测试epoch；不能用其给后续源码背书。

新增准确性质[caller审计](../../.artifacts/p95-ellipse-shared-fix-20261108/native-guards/numeric-callers-audit-01/scope.md)封存26生产源及9测试副本，无native计算或生产修改：cad/topology/drawing共74 Volume AST调用（62行）、30 Area、3 Face/1 Body Center、1惯量；17 Vertex/2 Edge fallback Center不扩展。`sh scripts/test-backend.sh backend/tests/test_exact_cad_properties.py -q`（完整参数见该组command-receipt）为 **6failed、0error/skip、2.38s**，30源开闭及快照/current相同。真实native对照先过：V≤4.95675e-11mm³/CG≤1.36307e-13mm/I≤2.91402e-9mm⁵/Area≤5.684e-14mm²；当前_part及Face签名有实质误差，6份STEP保留且该组未回读。详见[RED交接](../../.artifacts/p95-ellipse-shared-fix-20261108/native-guards/exact-cad-properties-red-01/handoff.md)。新Loft RED01也为4fail/0error、16.870s、181源闭合，全部先因side支撑超原1e-9而失败，非不存在helper或类型期待制造失败。最终RED02封存后再进入properties/精确Loft生产修复。


## 2026-11-08：准确性质与精确 Ellipse Loft 首次 GREEN

最终Loft RED02已封存4fail/0error、16.385s、181源闭合，测试来源及原失败见 [Loft接续](../../.artifacts/p95-exact-ellipse-loft-20261108/handoff.md)。随后仅full-single-Ellipse各截面使用native NurbsConvert与实际Modified→Loft Generated；全native Edge/Vertex成员、TShape隔离、方向/位置/incidence、完整正权rational basis与pole支撑门保原作者。实际body边界为BSPLINE，Sketch实体仍Ellipse；`SetMutableInput(False)`用于全部Loft，影响等待旧消费者回归。

`cad.py/topology.py/drawing.py`的74原Volume、30Area已统一准确nativeproperties；3 Face centroid和_part单份volume/CG/full惯量同源，17 Vertex/2 Edge fallback未改。OnlyClosed=False与SkipShared=False保空/contact和重复同TShape compound语义。原生boundary探针结果见 `.artifacts/p95-ellipse-shared-fix-20261108/native-mass-introspection/property-boundaries.json`，探针不代替生产测试。

首当前源码GREEN实际执行 `sh scripts/test-backend.sh backend/tests/test_exact_cad_properties.py backend/tests/test_exact_ellipse_loft.py --junitxml=<epoch>/junit.xml -q`，**10pass/23.20s**、wrapper elapsed23.710486s、exit0。180 sources opening/closing相同；保存实际argv、runtime、全source副本、日志/JUnit和native工件于 [GREEN epoch](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-properties-green-01/result.json)。会话37892已exit0，未访问真实项目库。该GREEN之后才新增properties Mass/CG/9I非有限guard；不得用首GREEN为该终态背书。新边界/fault、converter history和seam测试尚在补，受影响旧消费者、fresh完整材料矩阵、独立review未闭合，P9.3/P9.5不勾选，Ellipse Section公共链未实现。


## 2026-11-08：native失败穿透、当前guard测量转接与最后测试进行中

两native性质helper现检查Mass/CG/9I finite，并以`NativePropertiesError(ValueError)`区分数值失败。七处CAD宽catch（shared作者面积、三optional候选、channel ray/面积及正式shared loft ValueError）保该错误穿透；`_valid`仍以GeometryFailure记录feature_id/cause。普通history不证明或合法legacy的既有回退保留。full Ellipse资格增加wire全native成员恰为actual Edge+其Vertex；无extra/unmapped成员。

原48guard不修改的当前源码epoch01为**46pass/2fail、13.01s**、178源稳定；default NURBS Volume误测+2.196475mm³，另一次fresh子进程因root证据环境变量拼错而落temporary rootdir，缺repo Python path。原native临时工件已复制保存，失败不覆盖。更正`ELLIPSE_GUARD_EVIDENCE_DIR`并显式PYTHONPATH后epoch02为**47pass/1fail、12.37s**、178源稳定，fresh真实第二STEP transfer通过；仅default NURBS测量错仍失败。实际argv/environment/result分别保存于 `.artifacts/p95-ellipse-shared-fix-20261108/accurate-properties-original-guards-01/`、`accurate-properties-original-guards-02/`。首10GREEN的Loft证据环境变量也拼错，48个temporary工件已原样回收并SHA/size列于其`evidence-recovery.json`，不重新伪称该时点实跑。

随后当前guard只改`assert_material`测量为准确production volume，default值保诊断；作者πab等公式/双向材料预算1e-8未变。历史guard文件SHA与全部旧failed源码、日志、native工件留存，[转接收据](../../.artifacts/p95-ellipse-shared-fix-20261108/current-properties-review-01/guard-measurement-transition.json)记录该行为变化。

`sh scripts/test-backend.sh backend/tests/test_exact_ellipse_loft.py backend/tests/test_precise_planar_ellipse_guards.py -q --junitxml=<epoch>/junit.xml`为**52pass/4fail、33.21s**、180源稳定，见 [result](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-loft-guard-green-01/result.json)。48当前guard均过，Loft新增4case过；四原Loftcase失败于新增测试错误地要求原作者IsSame于MakeWire construction Edge。真实Add→Edge/Wire construction之后才是Nurbs父成员；agent正修该测试的历史观察，独立support/材料预算断言没有删除。owned properties已准备24case（6解析、10native fault、empty/contact/repeated、7真实caller faults），root正在统一隔离脚本运行，仍不称最后GREEN或shared阶段完成。完整运行句柄及下一动作见计划。


同日properties fault组正式结果为**24pass/7.05s**、wrapper7.638926s、180源稳定、exit0，1既有StarletteDeprecationWarning；[完整结果](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-properties-fault-green-01/result.json)及actual-command/source/JUnit/所有fault native receipts保留。80联合green02仍**76pass/4fail、37.61s**、181源稳定，四case由新测试用重建Location查IsSame而无法命中真实construction；[原失败](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-properties-loft-green-02/result.json)不覆盖。已改观测实际_profile_wire传入Location及返回wire/actual，原生产与预算不变，green03运行中。

独立只读review未发现当前production blocker，[根核SHA收据](../../.artifacts/p95-ellipse-shared-fix-20261108/current-properties-review-01/independent-review.json)逐项核74/30及CG/I/7catch/Nurbs真实history与seam；该review没有pytest，不代替运行验收。44文件受影响旧回归已按[分片计划](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-02-plan.json)启动，各片单独完整argv/冻结源/日志/JUnit，不将尚未完成计为通过。最新句柄在计划顶部。


## 2026-11-08：80当前联合通过后发现drawing真实漏导入

`accurate-properties-loft-green-03`实际为**80pass/48.43s**、wrapper49.424256s、exit0、1既有StarletteDeprecationWarning。181源opening/closing/snapshot/current一致，80 JUnit标签唯一、400工件SHA/size根核；[结果](../../.artifacts/p95-ellipse-shared-fix-20261108/accurate-properties-loft-green-03/result.json)、[根核](../../.artifacts/p95-ellipse-shared-fix-20261108/root-accurate-green-03-audit.json)保存完整当次源码。memory/STEP side最大3.002043e-12mm、cap-pcurve最大8.426e-15mm；四原Loft的MakeWire actualLocation→Nurbs Modified→Generated proof均过。首根核wildcard误读取新增located/refusal result导致KeyError，修后按四明确case核；原错误记录保留，不称首次audit成功。

44旧文件三片出现真实PDF/STEP尺寸回归：`drawing._step_solid_matches_part`的`topology.volume` NameError；其它新area调用同样没有global绑定。root在发现多fail后只向三owned pytest PID46754/46755/46756发SIGINT，runner均关闭并保存source/result/原日志。1片**24pass/1fail、251.92s**，2片**1pass/7fail、284.18s**，3片因pytest中断teardown StashKey异常，仅有32条部分JUnit/1实际failure；都不是完成44文件验收。各179源闭合，[中断终态](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-02-closed-interrupted.json)与[实际中断进程](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-02-interruption.json)保留。原独立review漏掉import binding，不能覆盖为没有失败；补审symtable确认drawing唯一未绑定global topology影响17function scopes，其余cad/topology新增global均有绑定。

root只补`from . import topology`，不修改函数行为或测试预算；py_compile和[模块binding检查](../../.artifacts/p95-ellipse-shared-fix-20261108/current-properties-review-01/global-import-fix.json)通过。drawing SHA变为0c9ee384…e9cad10b，cad/topology仍为80组原SHA。该变化尚待实际验收；88项（原80+8已失败STEP/PDF消费者）在 `accurate-properties-consumers-green-04` 中运行。后续需要新源完整44文件、fresh Loft属性/第二transfer和新SHA review，不把旧80/source或中断子集冒充全caller通过。

## 当前边界与下一动作

四LINE完整横截斜切和Circle平行/反平行公共链继续以[契约](../sketch-section-contract.md)及[上一阶段冻结验收](validation-p95-oblique-line-section-20261108.md)为准：512不同后端、994前端/build、两真实browser、独立STEP材料及独立review。**这些属于此前source epoch；新后端shared回归另列其源码时点，没有用新源重跑旧root审计，也没有本轮新browser验收。** 完整历史无需覆盖为新日期。

下一步完成已实施shared precise planar Ellipse pcurve的正式联合/native guard/review闭合，在profile修面之后及STEP transfer之后安全Copy，核唯一真实Modified/actual IsSame、原3D curve/location/range、输入不变和正常/近圆/旋转/反向/故障/实际STEP/fresh；再整合最小production共享修复及caller回归。模型关联Ellipse的typed source/精确锁/recovery/drawing/API/App完整链还需正式实施；[来源候选](../../.artifacts/p95-ellipse-section-research-20261108/source-contract.md)不代表已支持。不使用angle cutoff、放宽预算或Circle↔Ellipse转换。

其它Section、多loop、cap-clipped/vertical/touch/rim、跨Definition/STEP、modified-stage首次绑定和P9.3更多Vertex来源未完。Datum无birth字段，同ID/同位姿原子替换允许。P8.1 ARM64独立挂载卷/权限/迁移/验证备份/新目录恢复及P8.5综合真实模型未验，production_validated=false。无正式项目库/模型凭据访问，无新依赖/迁移/部署/提交/推送。研究进程已终态，当前shared联合pytest/native guards/review状态与下一条实际命令由计划顶部维护。

## 历史证据入口

[2026-11-07单圆公共链440/947](validation-p95-public-section-20261107.md)、[四LINE内部桥144](validation-p95-line-section-bridge-20261107.md)、[停止时两文件未验草案](validation-p95-section-handoff-20261107.md)、[2026-11-08公共四线467/992](validation-p95-public-line-section-20261108.md)、[完整横截斜切512/994](validation-p95-oblique-line-section-20261108.md)及[本轮Ellipse研究/997前端](validation-p95-ellipse-research-20261108.md)均保原日期、源码和失败。完整索引见[归档入口](README.md)。
