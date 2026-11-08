# 当前阶段验证记录

接续及完整任务清单见[开发计划](development-plan.md#当前接续点)。2026-11-08的44文件共享性质完整回归已结束且为RED；新兼容来源修复已通过六文件102项定向验收。typed Ellipse公共链仍未通过真实材料验收，P9.3/P9.5保持 `[ ]`。

## 2026-11-08：原生异常保护已验收

原生性质构造、积分及getter异常按NativePropertiesError保留cause，且不重试；原生负/nonfinite状态保护与中断穿透保留。正式 [RED](../.artifacts/p95-ellipse-shared-fix-20261108/native-binding-exception-red-01/result.json) 为30项/28fail/2pass，7.474s；正式 [GREEN](../.artifacts/p95-ellipse-shared-fix-20261108/native-binding-exception-green-01/result.json) 为50/50pass，21.196s、182源码开闭相同。实际命令为 `sh scripts/test-backend.sh backend/tests/test_native_property_binding_failures.py backend/tests/test_native_scalar_volume.py -q --junitxml=<epoch>/junit.xml`，无skip/error。

同源码 [消费者定向](../.artifacts/p95-ellipse-shared-fix-20261108/normalized-properties-consumers-green-01/result.json) 为88/88pass、162.413s（wrapper163.1457s）、181源码开闭一致。实际argv见[命令](../.artifacts/p95-ellipse-shared-fix-20261108/normalized-properties-consumers-green-01/actual-command.json)，覆盖准确性质、精确Ellipse Loft、共享guard及八个真实STEP/PDF消费者。不是44文件完整回归通过。

## 2026-11-08：44文件完整回归RED

`regression-properties-04-shard-1/2/3` 由 `run-current-epoch.py` 调用隔离测试脚本，每片完整文件列表及argv在各自actual-command.json。17+14+13=44文件无重复；三片258/292/419共969唯一case，943pass/26fail、0error/skip。pytest时间分别2789.954/3126.242/1803.000s（第二片正式汇总以其JUnit为准），wrapper2790.8975/3127.1066/1804.0977s。三片179源码开闭稳定，旧结果不被后续修复覆盖。

[shard1](../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-04-shard-1/junit.xml) 的21fail：flange面积fault注入旧cq.Face.Area未命中1、低层datum缺kind2；solver_weld_loft_topology生成tracks3而非4共12；loft_topology边身份及重排来源6。[shard2](../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-04-shard-2/junit.xml) 的5fail：weld loft reference歧义tracks2、arc-chord端点生成方向2、动力API仍running1。[shard3](../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-04-shard-3/junit.xml) 419pass。动力例中的Chrono为mock，CAD真实；五秒poll截止的失败不能当求解器故障；后续须记录实际重建时间，区分内部测试等待与产品性能验收。

## 2026-11-08：兼容放样最小修复定向通过

SetMutableInput(False)广泛启用后OCCT兼容Generated vertex history丢失；仅full-single-Ellipse rational转换保留immutable模式，其余沿用原生默认。隔离候选两文件 `test_loft_topology.py/test_solver_weld_loft_topology.py` 经 `sh scripts/test-backend.sh ... -o pythonpath= -q` 已33/33pass、28.44s，[JUnit](../.artifacts/p95-ellipse-shared-fix-20261108/loft-immutable-input-regression-01/junit.xml)保留。正式代码已应用该范围修正，flange3测试随当前契约/准确面积调用补齐；新源六文件 [正式定向](../.artifacts/p95-ellipse-shared-fix-20261108/loft-compatibility-green-01/actual-command.json)已102/102pass、236.78s，180源码开闭/快照一致且审计时current一致（之后仅动力测试等待窗口更新），[独立核对](../.artifacts/p95-ellipse-shared-fix-20261108/loft-compatibility-independent-review-01/receipt.json)已通过，包括原22放样来源/3flange失败及8个精确Ellipse Loft保护。原969/26fail不改写，尚缺动力失败分类与新源完整回归。

## 2026-11-08：typed Ellipse真实材料仍RED

[候选交接](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/api-handoff-05.json)保留原9项的5pass/4fail和后来针对冻结参考的部分PASS。独立解析和点分类发现20°与near-circle实际STEP漏侧材，旧raw Boolean参考同样错误；后者PASS只表示错误参考一致，不表示真实物理通过。

20° `r=8,h=8,L=2`：作者 `t=(z-4-tan(theta)*y)*cos(theta)`、`y0=y+sin(theta)*t`，root圆柱内判据与tool圆盘/长度判据可独立计算。点 `[0,-8.3,2.6]`在tool内、root外，STEP为OUT，缺约11.6452733507mm³。near-circle同样有约5e-5mm内/外裕度的反例点，缺侧材0.0032000000106mm³。完整[数学式](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/ellipse-material-review-01/integration-detail.md)、[near-circle](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/near-circle-physics-review-01/review.md)、[原生诊断](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-material-independent-01/receipt-revision-01.json)保留输入/输出和SHA；这些探针未访问Store/模型凭据。

NURBS、periodic分段、SameParameter、ND/parallel/OBB/Canonize、approximation开关与CellsBuilder均未达预算，不采用。仅在artifact研究按精确相交平面分域的候选，未改Boolean生产代码。前端1047 assertions/build、纯domain44/native35/protocol23的原shadow记录继续有效，但不能补齐公共材料链。普通Sketch仍a>b+1e-9、fixed-only，native等半轴Ellipse不转Circle，周期seam不提供semantic endpoint。

## 边界与下一动作

先关闭兼容来源定向和动力失败，再跑新源44文件完整回归；之后应用经独立材料验收的typed候选并完成API/C、legacy Circle/Loop及同源browser/download STEP。ARM64独立卷与真实模型综合仍未验，production_validated=false。无新依赖/真实库访问/迁移/部署/提交/推送。

[前轮验证完整原文](archive/validation-p95-properties-typed-handoff-20261108.md)、[共享性质早期逐轮](archive/validation-p95-shared-properties-20261108.md)、[更早归档索引](archive/README.md)保留原日期、失败结论和证据路径。当前运行任务见开发计划。

## 2026-11-08：动力异步等待失败分类

原节点在root并行负载与无并行情况下均失败，原5秒窗口和失败日志保留在 `dynamics-regression04-isolated-01/02`；没有改原epoch。独立timing定位：初始化build25.551s，动力cad_task/build_geometry重建20.082s，其中两次_part10.123s/7.286s、两次主要full volume_properties9.063s/6.751s，另两次0.9998s/0.7786s，全部四次全性质共17.592s；真正_check_trajectory仅0.120s；Chrono mock不免除真实B-rep重建。这个节点验证的是异步结果持久化及同版CAD输入，并未冻结产品5秒性能指标。

仅此测试的轮询窗口改为60秒，使其等待实际CAD任务完成；生产任务timeout、1e-12原生积分及几何/材料预算均不变。当前实际重建耗时约20秒的性能退化如实保留，不能宣称优化完成。新源[单例验收](../.artifacts/p95-ellipse-shared-fix-20261108/dynamics-exact-rebuild-green-01/actual-command.json)已1pass/48.79s（call46.27s、wrapper49.3744s），179源码开闭稳定；真实completed、CAD/轨迹来源版本、结果持久化和过期请求均由原断言验收。原3轮FAIL及timing见[独立收据](../.artifacts/p95-ellipse-shared-fix-20261108/dynamics-regression04-review-01/receipt.json)，不把失败后的取消清理称为正常完成。

## 2026-11-08：新源44文件完整回归启动及用户暂停

`regression-properties-05-shard-1/2/3` 已启动，复用04同序17/14/13完整文件列表，分别经 `sh scripts/test-backend.sh <完整文件列表> -q --junitxml=<各epoch>/junit.xml` 实跑；源和测试配置冻结，实际argv/runtime/opening/source副本在各epoch。未闭合JUnit不计完成；核三片全部闭合、44文件集合、唯一case与无fail/error/skip后才计本轮完整回归通过。当前不能引用04旧943pass或新定向102+1来补足这一验收。用户随后明确暂停，结果见下一节。

## 2026-11-08：用户暂停与收尾

用户明确将goal设为paused；停止开发及所有子任务，向regression-properties-05三个已记录owned pytest发送SIGINT后自然闭合，未使用SIGTERM/SIGKILL。三片exit2，terminal摘要分别34/35/48pass、438.92/454.02/438.97s，wrapper440.2298/454.8071/440.2775s；这些117项只是中断前完成结果，不能计44文件通过。

三JUnit共120 reporter，包含三个已setup但被中断的call reporter（无failure/error元素），不能将它们误计120pass。179源码opening=closing=snapshot=current，owned runner/script/pytest/worker树全部退出。原argv、日志、JUnit及输入副本保全，见[暂停核对](../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-05-pause-review.json)与[信号记录](../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-05-user-pause.json)。

恢复后先新建regression-properties-06三片同44文件完整回归epoch，不能改写或续用05冒充完整GREEN。typed生产/API/browser/download STEP仍未验，原生分域候选未接受；P9.6仅只读准备且已停止。[pcurve暂停交接](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-cylinder-pcurve-review-01/paused-handoff.json)、[P9.6未实施交接](../.artifacts/p96-named-parameters-plan-20261108/paused-handoff-01.md)保留未完范围。最终任务运行状态见开发计划。

原生代理也已完成暂停清理：owned进程列表 `[]`，未需terminate；[202工件暂停收据](../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pause-handoff-01/receipt.json)保各候选原argv/源码/失败。当前无运行中的开发、回归或原生探针任务，goal保持paused。
