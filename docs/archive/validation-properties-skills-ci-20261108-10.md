# 2026-11-08至11-10：性质回归、技能与增量CI原验证

归档于2026-11-10（Asia/Shanghai）。以下保留原验证完整记录、日期、失败与证据；原“当前”“暂停”“下一动作”仅指当时，现行状态见[开发计划](../development-plan.md)。

# 当前阶段验证记录

接续及完整任务清单见[开发计划](../development-plan.md#当前接续点)。2026-11-09新源44文件共享性质完整回归已969/969通过；2026-11-08旧源44文件结果仍为RED，05中断与06不完整记录保留。typed Ellipse公共链仍未通过真实材料验收，P9.3/P9.5保持 `[ ]`。

## 2026-11-08：原生异常保护已验收

原生性质构造、积分及getter异常按NativePropertiesError保留cause，且不重试；原生负/nonfinite状态保护与中断穿透保留。正式 [RED](../../.artifacts/p95-ellipse-shared-fix-20261108/native-binding-exception-red-01/result.json) 为30项/28fail/2pass，7.474s；正式 [GREEN](../../.artifacts/p95-ellipse-shared-fix-20261108/native-binding-exception-green-01/result.json) 为50/50pass，21.196s、182源码开闭相同。实际命令为 `sh scripts/test-backend.sh backend/tests/test_native_property_binding_failures.py backend/tests/test_native_scalar_volume.py -q --junitxml=<epoch>/junit.xml`，无skip/error。

同源码 [消费者定向](../../.artifacts/p95-ellipse-shared-fix-20261108/normalized-properties-consumers-green-01/result.json) 为88/88pass、162.413s（wrapper163.1457s）、181源码开闭一致。实际argv见[命令](../../.artifacts/p95-ellipse-shared-fix-20261108/normalized-properties-consumers-green-01/actual-command.json)，覆盖准确性质、精确Ellipse Loft、共享guard及八个真实STEP/PDF消费者。不是44文件完整回归通过。

## 2026-11-08：44文件完整回归RED

`regression-properties-04-shard-1/2/3` 由 `run-current-epoch.py` 调用隔离测试脚本，每片完整文件列表及argv在各自actual-command.json。17+14+13=44文件无重复；三片258/292/419共969唯一case，943pass/26fail、0error/skip。pytest时间分别2789.954/3126.242/1803.000s（第二片正式汇总以其JUnit为准），wrapper2790.8975/3127.1066/1804.0977s。三片179源码开闭稳定，旧结果不被后续修复覆盖。

[shard1](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-04-shard-1/junit.xml) 的21fail：flange面积fault注入旧cq.Face.Area未命中1、低层datum缺kind2；solver_weld_loft_topology生成tracks3而非4共12；loft_topology边身份及重排来源6。[shard2](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-04-shard-2/junit.xml) 的5fail：weld loft reference歧义tracks2、arc-chord端点生成方向2、动力API仍running1。[shard3](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-04-shard-3/junit.xml) 419pass。动力例中的Chrono为mock，CAD真实；五秒poll截止的失败不能当求解器故障；后续须记录实际重建时间，区分内部测试等待与产品性能验收。

## 2026-11-08：兼容放样最小修复定向通过

SetMutableInput(False)广泛启用后OCCT兼容Generated vertex history丢失；仅full-single-Ellipse rational转换保留immutable模式，其余沿用原生默认。隔离候选两文件 `test_loft_topology.py/test_solver_weld_loft_topology.py` 经 `sh scripts/test-backend.sh ... -o pythonpath= -q` 已33/33pass、28.44s，[JUnit](../../.artifacts/p95-ellipse-shared-fix-20261108/loft-immutable-input-regression-01/junit.xml)保留。正式代码已应用该范围修正，flange3测试随当前契约/准确面积调用补齐；新源六文件 [正式定向](../../.artifacts/p95-ellipse-shared-fix-20261108/loft-compatibility-green-01/actual-command.json)已102/102pass、236.78s，180源码开闭/快照一致且审计时current一致（之后仅动力测试等待窗口更新），[独立核对](../../.artifacts/p95-ellipse-shared-fix-20261108/loft-compatibility-independent-review-01/receipt.json)已通过，包括原22放样来源/3flange失败及8个精确Ellipse Loft保护。原969/26fail不改写，尚缺动力失败分类与新源完整回归。

## 2026-11-08：typed Ellipse真实材料仍RED

[候选交接](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/api-handoff-05.json)保留原9项的5pass/4fail和后来针对冻结参考的部分PASS。独立解析和点分类发现20°与near-circle实际STEP漏侧材，旧raw Boolean参考同样错误；后者PASS只表示错误参考一致，不表示真实物理通过。

20° `r=8,h=8,L=2`：作者 `t=(z-4-tan(theta)*y)*cos(theta)`、`y0=y+sin(theta)*t`，root圆柱内判据与tool圆盘/长度判据可独立计算。点 `[0,-8.3,2.6]`在tool内、root外，STEP为OUT，缺约11.6452733507mm³。near-circle同样有约5e-5mm内/外裕度的反例点，缺侧材0.0032000000106mm³。完整[数学式](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/ellipse-material-review-01/integration-detail.md)、[near-circle](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-candidate-review-01/near-circle-physics-review-01/review.md)、[原生诊断](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-material-independent-01/receipt-revision-01.json)保留输入/输出和SHA；这些探针未访问Store/模型凭据。

NURBS、periodic分段、SameParameter、ND/parallel/OBB/Canonize、approximation开关与CellsBuilder均未达预算，不采用。仅在artifact研究按精确相交平面分域的候选，未改Boolean生产代码。前端1047 assertions/build、纯domain44/native35/protocol23的原shadow记录继续有效，但不能补齐公共材料链。普通Sketch仍a>b+1e-9、fixed-only，native等半轴Ellipse不转Circle，周期seam不提供semantic endpoint。

## 边界与下一动作

先关闭兼容来源定向和动力失败，再跑新源44文件完整回归；之后应用经独立材料验收的typed候选并完成API/C、legacy Circle/Loop及同源browser/download STEP。ARM64独立卷与真实模型综合仍未验，production_validated=false。无新依赖/真实库访问/迁移/部署/提交/推送。

[前轮验证完整原文](validation-p95-properties-typed-handoff-20261108.md)、[共享性质早期逐轮](validation-p95-shared-properties-20261108.md)、[更早归档索引](README.md)保留原日期、失败结论和证据路径。当前运行任务见开发计划。

## 2026-11-08：动力异步等待失败分类

原节点在root并行负载与无并行情况下均失败，原5秒窗口和失败日志保留在 `dynamics-regression04-isolated-01/02`；没有改原epoch。独立timing定位：初始化build25.551s，动力cad_task/build_geometry重建20.082s，其中两次_part10.123s/7.286s、两次主要full volume_properties9.063s/6.751s，另两次0.9998s/0.7786s，全部四次全性质共17.592s；真正_check_trajectory仅0.120s；Chrono mock不免除真实B-rep重建。这个节点验证的是异步结果持久化及同版CAD输入，并未冻结产品5秒性能指标。

仅此测试的轮询窗口改为60秒，使其等待实际CAD任务完成；生产任务timeout、1e-12原生积分及几何/材料预算均不变。当前实际重建耗时约20秒的性能退化如实保留，不能宣称优化完成。新源[单例验收](../../.artifacts/p95-ellipse-shared-fix-20261108/dynamics-exact-rebuild-green-01/actual-command.json)已1pass/48.79s（call46.27s、wrapper49.3744s），179源码开闭稳定；真实completed、CAD/轨迹来源版本、结果持久化和过期请求均由原断言验收。原3轮FAIL及timing见[独立收据](../../.artifacts/p95-ellipse-shared-fix-20261108/dynamics-regression04-review-01/receipt.json)，不把失败后的取消清理称为正常完成。

## 2026-11-08：新源44文件完整回归启动及用户暂停

`regression-properties-05-shard-1/2/3` 已启动，复用04同序17/14/13完整文件列表，分别经 `sh scripts/test-backend.sh <完整文件列表> -q --junitxml=<各epoch>/junit.xml` 实跑；源和测试配置冻结，实际argv/runtime/opening/source副本在各epoch。未闭合JUnit不计完成；核三片全部闭合、44文件集合、唯一case与无fail/error/skip后才计本轮完整回归通过。当前不能引用04旧943pass或新定向102+1来补足这一验收。用户随后明确暂停，结果见下一节。

## 2026-11-08：用户暂停与收尾

用户明确将goal设为paused；停止开发及所有子任务，向regression-properties-05三个已记录owned pytest发送SIGINT后自然闭合，未使用SIGTERM/SIGKILL。三片exit2，terminal摘要分别34/35/48pass、438.92/454.02/438.97s，wrapper440.2298/454.8071/440.2775s；这些117项只是中断前完成结果，不能计44文件通过。

三JUnit共120 reporter，包含三个已setup但被中断的call reporter（无failure/error元素），不能将它们误计120pass。179源码opening=closing=snapshot=current，owned runner/script/pytest/worker树全部退出。原argv、日志、JUnit及输入副本保全，见[暂停核对](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-05-pause-review.json)与[信号记录](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-05-user-pause.json)。

恢复后先新建regression-properties-06三片同44文件完整回归epoch，不能改写或续用05冒充完整GREEN。typed生产/API/browser/download STEP仍未验，原生分域候选未接受；P9.6仅只读准备且已停止。[pcurve暂停交接](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-cylinder-pcurve-review-01/paused-handoff.json)、[P9.6未实施交接](../../.artifacts/p96-named-parameters-plan-20261108/paused-handoff-01.md)保留未完范围。最终任务运行状态见开发计划。

原生代理也已完成暂停清理：owned进程列表 `[]`，未需terminate；[202工件暂停收据](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pause-handoff-01/receipt.json)保各候选原argv/源码/失败。当前无运行中的开发、回归或原生探针任务，goal保持paused。

## 2026-11-09：GitHub 运行时 skills 集成

用户明确选择平台内 AI 设计助手运行时。沿用既有 `DESIGN_SKILL` 入口，显式加载原产品设计技能及新增 `mechanical-dfm-review`、`mechanical-engineering-review`。两份短技能共2363字符/5183字节，来源分别为 BaratiLab / dfm-review 与 capwitf / cad-engineering-sanity；完整固定 commit、上游 SHA-256、MIT 原文及移植说明见[技能索引](../../skills/README.md)。通过 skill-installer 下载固定版本后逐字审读相关文本，保留[获取清单](../../.artifacts/runtime-skills-20261109/acquisition.json)、[本地技能摘要](../../.artifacts/runtime-skills-20261109/installed-skills.json)与[独立审查摘要](../../.artifacts/runtime-skills-20261109/review-summary.json)。

适配删除上游通用数值表、报价、无实测装配时间的效率指数、任意 CadQuery 执行和未支持技能跳转；收紧“已验证”为当前工具同版证据。没有新 API、模型配置、执行器或依赖；来源文本不改变能力声明、权限、参数锁、CAS、失败回滚和专业验收状态。运行时只读取显式登记的 `SKILL.md`，不读取下载目录或许可证，也不联网加载技能。

首次完整相关回归命令：

```sh
sh scripts/test-backend.sh backend/tests/test_api.py backend/tests/test_tasks.py backend/tests/test_attachments.py backend/tests/test_requirements.py scripts/test_ci_changed_tests.py -q
```

结果66 passed、5 subtests passed、287.31s，exit0；含一个既有 Starlette TestClient/httpx 弃用警告。[终端摘要](../../.artifacts/runtime-skills-20261109/initial-agent-regression-summary.json)明确记录该轮没有请求 JUnit/完整日志，并发生在最后一句技能适用场景文案调整之前，不能冒称为最终措辞版本的完整回归。

最终源码随后实跑：

```sh
sh scripts/test-backend.sh backend/tests/test_api.py::test_provider_tool_calls_execute_same_validated_service backend/tests/test_api.py::test_agent_runs_as_persistent_task_and_commits_once backend/tests/test_tasks.py::test_restart_replays_persisted_model_tool_call_without_duplicate_commit backend/tests/test_api.py::test_agent_blocks_writes_until_it_reads_the_current_design -q --junitxml=.artifacts/runtime-skills-20261109/final-agent-regression.xml > .artifacts/runtime-skills-20261109/final-agent-regression.log 2>&1
```

结果4 passed、4.78s，JUnit 4 tests/0failure/0error/0skip；[日志](../../.artifacts/runtime-skills-20261109/final-agent-regression.log)、[JUnit](../../.artifacts/runtime-skills-20261109/final-agent-regression.xml)、[命令/退出与进程检查](../../.artifacts/runtime-skills-20261109/final-agent-regression-summary.json)保留。4项是前66项的子集，不合计为70个唯一测试。覆盖三份技能全文进入实际构造的提供商请求、工具白名单不扩张、写入前规划门禁、本地解析禁止建立模型客户端、持久任务保存完整提示词、崩溃重放使用冻结文本且不重复提交、新任务采用更新技能。提供商由测试替身响应，不是在线模型测试。

CI 原先将所有 `skills/` 文件视作文档；现 `skills/**/SKILL.md` 先于文档规则匹配，触发四组 Agent 回归，SOURCES/许可仍按文档处理。选择器独立运行14 passed/5 subtests passed，已包含在上述66项内；`git diff --check`、5份新技能文档的8个本地链接及获取清单 SHA-256 检查通过。来源/许可与运行时代码分别独立审查，均无必须修复项。

本次所有回归进程已退出，未启动应用服务、访问真实项目库/模型凭据或修改依赖。技能更新在后端重启后供新任务使用；中断重放保留检查点原文。真实模型遵循效果、CAD/制造/求解器新能力均未在本轮验收。原 CAD goal 继续暂停，未重启44文件回归、typed Ellipse或P9.6研究；原失败和未完成范围保留。

## 2026-11-09：共享性质修复后的44文件完整回归

用户要求继续后，旧 `regression-properties-06` 已有三个不完整目录，只有部分 quiet pytest 输出、无 JUnit/收尾记录，且没有运行进程；为保留原证据，未复用该目录，改用新 `regression-properties-07`。从其原定44文件划分逐项复核了17+14+13=44个唯一测试文件；经 `sh scripts/test-backend.sh ... -q --junitxml=<shard>/junit.xml` 并行重跑，三个分片均 exit 0：258/258、292/292、419/419，合计969 passed、0 failure/error/skip。各片 pytest elapsed 分别3478.117s、3854.116s、2282.569s；分片重叠运行，不能相加当作总墙钟时间。

每片179个源码文件的 opening、closing、artifact副本及最终当前源码哈希一致；完整argv、源快照、JUnit、日志和摘要分别见[shard 1](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-07-shard-1/actual-command.json)、[shard 2](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-07-shard-2/actual-command.json)、[shard 3](../../.artifacts/p95-ellipse-shared-fix-20261108/regression-properties-07-shard-3/actual-command.json)。独立收尾核对确认44唯一文件、969个通过case、三片JUnit 0失败/错误/跳过且owned进程列表为空。仅有 Starlette TestClient/httpx 弃用警告，以及既有 CadQuery `save` FutureWarning；无依赖、数据库或生产几何改动。

这只关闭共享性质修复后的完整兼容回归，不验收 typed Ellipse。原 04 的943/969 RED、05 的用户中断及06的不完整日志均保留原结论，不与本次合并改写。下一步先修复并独立验收 typed Ellipse 的真实 Boolean 材料缺失，再启动 N/S/API/C 与 browser/下载STEP公共链；P9.3/P9.5仍未完成。原 CAD 暂停已于本轮按用户要求恢复。此轮服务未启动，未访问真实项目库或模型凭据。

## 2026-11-09：typed Ellipse原生交线诊断

共享性质修复后的44文件完整回归969/969通过后，继续在artifact-only范围检查 typed Ellipse 材料缺失，保持几何预算 `1e-9 mm`、材料预算 `1e-8 mm³`，未改生产 CAD 代码。

原生参数控制结果：

- [p-curve flags矩阵](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pcurve-controls-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-pcurve-controls-01/probe.py` exit 0、32 controls、2.957s；26组 Fuse 失败，6组产生输出但材料失败，0组全门槛通过。3组输入Brep发生变化，均拒收。
- [圆柱 seam 相位](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-root-seam-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-root-seam-01/probe.py` exit 0、16 controls、3.150s；所有输出都复现材料误差，5组输入Brep发生变化，均拒收。

BOPDS数据诊断与曲线替换：

- [BOPDS面-面交线](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-bopds-interference-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-bopds-interference-01/probe.py` exit 0、4 routes、0.356s；输入和源码哈希稳定。默认侧交线记录容差为 `5e-6 mm`。7个参数采样点的曲线对两侧面支持残差最大约为：20° `2.05e-7 mm`、near-circle `2.64e-8 mm`；抽样不是全区间误差证明。20°高精度 `IntTools_FaceFace` 产生5条曲线，BOPDS只有4条，其中未匹配参数区间约 `2.66e-8`；near-circle均为2条。此证据提示原生交线构造差异，但不单独证明材料丢失的根因。
- 首次[曲线替换探针](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-01/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-01/probe.py` exit 0、4 routes；在绑定类型适配阶段失败，保留其4条原始异常记录，没有几何操作。
- 修正适配后，[曲线替换复验](../../.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-02/report.md)：实际命令 `PYTHONPATH=backend .venv/bin/python .artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-native-section-curve-replacement-02/probe.py` exit 0、4 routes、0.885s。只替换参数范围完全匹配的已有 BOPDS 曲线，20°每个root仍有1条高精度曲线未匹配；near-circle替换2条。四条输出的raw/clean/precise/STEP材料误差均与基线相同，2组native-cylinder输入发生变化，无一通过。

上述探针源码哈希在运行前后和收尾当前一致，`app.main` 未导入，所有进程退出；未启动服务、未访问真实项目库或凭据。完整命令、OCCT逐曲线记录、输入稳定性与体积/点分类见各artifact的 `actual-command.json`、`receipt.json` 和 `result.json`。这些结果不验收 typed Ellipse，P9.3/P9.5仍保持 `[ ]`。下一步从解析式恢复交线全区间和分支，验证 BOPDS 缺失的微小参数区间及其两侧材料分类；全材料预算、内外点和STEP读回门槛通过前不改生产链。

## 2026-11-10：开发与 CI 默认增量验证

用户要求停止日常开发和 GitHub CI 的例行全量。原 `make test` 无条件运行后端、求解脚本和前端全套；原选择器对工作流、普通脚本和未知路径升级完整流水线，未登记 CAD 模块升级整个后端，任意后端源码还会运行全部浏览器场景。本次复用原选择器收紧范围，不修改产品接口、CAD 或求解器实现。

- 本地新增 `make test-plan`；`make test` 默认取工作区相对 HEAD 的暂存、未暂存和未跟踪文件，可通过 `FILES` 限定任务、`BASE` 比较提交。重命名按删除与新增两条路径处理。无代码改动不启动应用测试。
- 后端使用明确的模块边界集合，并仅对实际改动的测试/辅助文件追踪测试内的导入消费者；不能对“被选择但未修改”的测试继续追踪，否则会再次扩大到无关 CAD 用例。共享模块集合不是全部传递依赖保证，行为改变须补充对应测试。
- 前端使用 Vitest related 和构建；单测/fixture修改不启动浏览器。浏览器按具体spec或共享辅助文件消费者执行，共享界面仅选关键流程；对应功能改变须同时纳入功能场景。前端入口HTML不升级全部单测。
- 选择器/工作流/Makefile修改仅跑选择器和shell语法检查；未知路径及缺失CI基线明确报错，不自动全量或静默成功。运行时SKILL.md仍选择Agent四个测试文件。依赖及测试配置只扩大对应子系统；全流水线须显式 `--full` / `make test-full` / CI手动full。
- CI保留PR和main推送，取消同分支过期运行；手动默认增量（base默认HEAD^）。定向执行要求非空目标，空参数不再隐式变成全量。规则同步到AGENTS.md、README和计划顶部。

实际验证（日期为 Asia/Shanghai）：

1. 2026-11-09，初轮 `sh scripts/test-backend.sh scripts/test_ci_changed_tests.py -q --tb=short` 为12 failed、7 passed，6.44s（含subtest失败）。其中既有断言仍期望全量/NUL改动前输出；另定位到对未修改的已选测试继续追踪消费者导致Agent/材料扩大。修复消费者种子范围并更新断言后，同命令30 passed、35 subtests passed，1.71s。此结果不冒称最终32项版本验收。
2. 2026-11-10，最终 `make test FILES='.github/workflows/ci.yml scripts/ci_changed_tests.py scripts/test_ci_changed_tests.py Makefile AGENTS.md README.md'` exit 0；输出仅 `checks=true`，backend/solver/frontend/browser均false。实际执行选择器unittest为32 tests OK、2.278s，再执行 `sh -n scripts/test-backend.sh` 与 `sh -n scripts/dev.sh`。单测输出中的材料/前端/浏览器命令是mock断言，不是实际应用测试。覆盖显式全量、文档、未知路径、共享模块、缺基线、真实临时Git库的暂存/未暂存/未跟踪/重命名、测试辅助依赖、空目标保护与失败停止。
3. 2026-11-10，`cd frontend && npx vitest related --run --passWithNoTests src/materials.test.ts`：仅 `materials.test.ts` 1文件51项通过，0.787s，验证related命令真实按单个测试选择。前日同命令的旧会话没有取回最终结果，不记为通过。
4. 2026-11-09，`cd frontend && npm run test:e2e -- e2e/sketch-ellipse.pw.ts --list` exit 0，仅列1文件1场景；没有运行浏览器、服务或真实CAD。此后仅修改选择器的HTML/路径分支与CI shell检查，没有修改该命令或spec。
5. 2026-11-10，用 `.venv/bin/python` / PyYAML读取CI，断言main push、手动full=false和前端/浏览器目标outputs；所有workflow run块送入 `bash -n` 均通过。`git diff --check`通过。`python3 scripts/ci_changed_tests.py --files docs/validation.md --run` 显示不选检查并exit 0；`make test-plan FILES='frontend/index.html'` 仅选相关文件及critical-flow，frontend_full/browser_full均false。

未运行应用全量、生产构建、真实CAD/求解器或浏览器流程，未远端执行GitHub Actions；没有提交/推送、依赖安装、数据迁移、真实项目库/模型凭据访问。本任务所有已启动进程均退出。后续正常开发先看本次文件的选择计划；需要全量的阶段/发布验收须单独安排。此变更不关闭P8/P9既有工程能力缺口。
