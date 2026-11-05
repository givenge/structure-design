# 当前阶段验证记录

本文件保留直接支撑下一步开发的验收与基线，新验证继续按实际日期追加。 最新接续见 [sweep状态核对与计划修复](#2026-11-05开发计划审查修复与-sweep-状态核对)；同日较早记录中的“当前”及未实施基线指各自原运行，不能覆盖后续实现。此前完整记录已按阶段移入 [历史验证索引](archive/README.md)，包括失败、未验收和环境阻塞；归档日期不替代原验证日期。

- [基础平台与工程图逐轮记录](archive/validation-foundation.md)
- [工程交付、部署与 P8 边界](archive/validation-delivery.md)：P8.1 独立持久卷仍缺，`production_validated=false`。
- [P9 草图与拓扑已完成子阶段](archive/validation-p9.md)：包含 P9.1、P9.12 已暂存草稿恢复、共享来源、Vertex/派生点、P9.5 参考尺寸及四 LINE Prism 焊接。整项是否完成仍以 [开发计划](development-plan.md) 为准。

## 2026-11-05：P9.3 受限两截面四LINE solver-only weld loft 完整子阶段

本阶段实现与验收完成，P9.3 整项仍 `[ ]`，完整开发目标 active。范围是恰两截面、各四条非构造 LINE 且都需要 solver weld 的 smooth/ruled loft；首批 STEP 身份和消费者验收覆盖两个 cap 与八条 section boundary。第三截面、普通/weld 混合、shared 多段修面与 sweep 未据此解锁。数据/凭据/共享工作树保留，无迁移、提交、推送、部署或新依赖。

- 实现：cad 在旧 `_authored_edges` 前通过正式 Copy 安全试闭合；缺/零作者直接拒授来源。先复制实际 solver wire，验证有效 legacy，再试独立 `welded_profiles`。FreeBounds 实际 Vertex map、ReShape Modified、WireExplorer 完整顺序/方向和端点 IsSame 连接组授予正式后代。带贡献表的 helper 再 Copy 正式 wire，以完整 Curve/range/location 与唯一 Modified Edge/Vertex及最终成员核验关系；避免 ThruSections 调整与原输入共享的顶点公差。trim 只在证明的新 LINE 副本上规范化。原作者/solver 的身份、点/参数、Range、公差、方向、连接矩阵和 wire flags 保全。此复制保护也作用于原焊接 Prism，已跑兼容。
- 来源：沿实际 Generated/GeneratedFace 聚合既有 contributions/segments；任何多原 Vertex 合并的不确定性 OR 到生成轨迹。每个截面的8原Vertex→4正式输出，每组2真实贡献；两mode有4真实生成轨迹并保持ambiguous，cap Vertex仍untracked。cap/boundary只绑定自身section及feature创建身份，单section重建不会失效另一端来源。未知history/kernel失败、invalid候选或任一方向材料差超过1e-6mm³，限定支路保原有效legacy/untracked；legacy失败仍geometry_failure，普通/shared旧失败政策不变。
- 前端：AddFeature 一行补通用空白项目保存至少两张可用草图后的首次 loft 菜单；复用已有截面ID列表、ruled/add参数、草稿/CAS保存和真实CAD校验。CNC/钣金空白菜单不扩展。新e2e只把过严“失效”中文子串改为核完整 Datum.invalid_reason 在关联圆中同源传播；source/schema/API/store未新增字段。

所有新证据位于 `.artifacts/p93-solver-weld-loft-20261105`；以下 command JSON保存实际完整命令，log/XML/before/after SHA/fixture和真实exit均保留。

| 验收 | 实际结果 | 命令/证据入口 |
| --- | --- | --- |
| root 新14+必要Prism/普通/shared/Vertex/JSON/图纸兼容联合 | 259 passed /1 warning /263.58s /exit0，recorder264.451798s；50 target/import/app/wrapper SHA前后及当前一致 | `backend-accepted-{command,result}.json`、`backend-accepted.xml` |
| 完整历史/连接/材料/输入 guards | 36 passed /44.011s /exit0，recorder45.161610s；137 source前后及当前一致 | `guards-final36-{command,result,acceptance}.json`、`guards-final-handoff.md` |
| 完整API recovered（早于最终零作者早退） | 18 passed /1 warning /78.137s /exit0，recorder78.9951s；47 source前后一致 | `api-recovered-{command,acceptance}.json` |
| 最终产品两个完整 cap/孔/边标注/变参/JSON/历史/CAS链 | 2 passed /1 warning /50.507s /exit0，recorder51.9524s；47 source前后及当前一致 | `api-final-scope-smoke-{command,acceptance}.json` |
| frontend unit/build | 450 passed /25 files /1.99s；tsc/Vite成功（Vite1.57s）；50 source前后一致，frontend/src仍同版 | `frontend-checks-recovered/` |
| 完整 smooth/ruled browser | 2 passed /JUnit207.275s /recorder212.123661s /exit0；83 source前后一致 | `browser-diagnostic-fixed/{run.log,results.xml,terminal.json,source-sha-*}` |
| 独立新下载STEP | 10 passed /3.36s /recorder3.884949s /exit0；83 source前后及当前一致 | `frontend-step-recovered/`、`frontend-acceptance.json` |

最终后端联合实际命令：

```sh
sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p93-solver-weld-loft-20261105/backend-accepted.xml \
  --basetemp=.artifacts/p93-solver-weld-loft-20261105/backend-accepted-tmp \
  backend/tests/test_solver_weld_topology.py \
  backend/tests/test_coincident_sketch_topology.py \
  backend/tests/test_authored_endpoint_topology.py \
  backend/tests/test_vertex_topology.py \
  backend/tests/test_shared_loft_profile_guard.py \
  backend/tests/test_reshape_wire_loft_probe.py \
  backend/tests/test_shared_wire_feature_topology.py \
  backend/tests/test_shared_sweep_profile_guard.py \
  backend/tests/test_curve_handle_probe.py \
  backend/tests/test_sweep_topology.py \
  backend/tests/test_sketch_reference_dimensions.py \
  backend/tests/test_solver_weld_guards.py \
  backend/tests/test_annotation_topology_origin.py \
  backend/tests/test_json_topology_origin.py \
  backend/tests/test_solver_weld_loft_topology.py \
  backend/tests/test_loft_topology.py \
  backend/tests/test_shared_loft_topology.py \
  backend/tests/test_shared_loft_fallback.py \
  backend/tests/test_step_bezier_drawing.py
```

其他关键实际命令：

```sh
sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p93-solver-weld-loft-20261105/guards-final36.xml --basetemp=.artifacts/p93-solver-weld-loft-20261105/guards-final36-tmp backend/tests/test_solver_weld_loft_guards.py
sh scripts/test-backend.sh -q --tb=short --junitxml=.artifacts/p93-solver-weld-loft-20261105/api-recovered.xml --basetemp=.artifacts/p93-solver-weld-loft-20261105/api-recovered-tmp backend/tests/test_solver_weld_loft_references.py
cd frontend && npm test -- --run
cd frontend && npm run build
```

- 当前产品版本边界：cad `1a3580ab9779750fcfe26dd1e26b8dcc63b78d0be4a1e3bbbdc583a4b58554d3`；topology `5841b0a8666753ae5c3731fdb668d6a392a381b1f29fc5a98111392ec3a1d3ff`；App `581700f8e3151d7db4e4fa8515fd326d4e6911d1cfe05c3ed0fc5ae34f0e9cc9`。其余app保持前阶段冻结。完整18 API after/current差cad（随后新增零作者早退）与旧reshape probe fixture（同步正式来源），不宣称18与当前全SHA相同；最终2链及36guards/259联合证明当前产品。browser之后只修artifact独立STEP脚本return_wires参数，产品/e2e保持；最终STEP与当前83共同source全等。root `root-final-review.json` 独立核JUnit、源码、文件SHA、有限材料值、失败记录与bounds。
- 真实几何/守卫：36guard中26fallback各实际native与STEP双向材料差最大0，52份STEP分别读回；28受限原输入完整保全。Copy4守卫先证明新wire所有Edge/Vertex与原author/solver及copy前wire隔离，再破坏Modified(Vertex)的missing/foreign历史，candidate1/copy1/damage1与legacy/raw保护实际通过。其余8 ordinary/未验收scope不宣称原输入保障。新root14包括两mode和translated XY、反作者map、taper、negative XZ及YZ世界变体，2cap/8LINE边在新STEP中恰一个descriptor目标；两/三截面shared与旧Prism兼容保持。
- API实物：18 recovered与当前2链共58真实材料报告、116方向实测差全0，产品/独立STEP双方SHA均链接retained文件；172 retained STEP只编目，不宣称再次逐份import。54保存HTTP422拒绝逐记录证明raw/版本/工件不变，未将无独立JSON的CAS409计入54。接口/Datum/两端0.5mm浅孔、10标注、同源/连续JSON、单section创建身份丢失、已消费身份失效、16端点/真实ambiguous轨迹拒绝与同版/历史保护已实际验证。见 `api-final-{material,step,rejection,pdf}-index.json`、`api-consumers-final-summary.json` 与 handoff。
- API图纸：18 recovered的16PDF/14unique/240页，仅逐张核24相关来源/位置页；当前smoke的8PDF/6unique/152页只额外核smooth resized p6、ruled JSON p19两页。root另核原2页与当前2页：cap/LINE参考点、公差引线、外部首次origin及表格折行均无遮挡/越界。其余页面没有本轮视觉声明；两个版本的真实PDF/SHA分别保留。
- 前端实物：16下载STEP/10组唯一bytes；独立10目标为两mode×v4/v8/uniqueJSON/missingJSON/reimport。从各自实际JSON截面独立solve→旧makeLoft→新STEP回读，全部valid1solid，双向差0；v4实际639.9999973333335mm³，v8/JSON实际1187.999995875mm³，不以名义Box替代。v4/v8历史与失败bytes不变。18PNG逐张核，8标注记录row/strong/small的四边均在modal/content/viewport；当前/unique有当前公差，missing/reimport保首次外部v8、重选提示而无当前±0.1。entry PNG为切换前默认extrude，菜单和实际首次loft由options JSON/count及完整UI创建证明，不冒称截图已选loft。
- 前端图纸：6PDF/6unique/34页中逐张核10相关完整页（两mode v8/unique p3/p6，missing p5），其余24页未视觉复核。root独立核smooth unique p3与ruled missing p5：真实端盖引线和首次外部来源索引正确，无裁字/叠字。具体render命令/文本/文件SHA在 `frontend-visual-review/pdf-index.json`；root共6相关PDF页+2记录PNG的独立目检记录在 `root-visual-review.json`。
- 保留失败：全部未实现基线先终态才改产品。root14failed/7.97s；guards原24=20failed4passed/14.917s、补6=2failed4passed/4.416s；API原16=14failed2passed/15.474s、补2=2failed5.71s。root初实现10failed4passed/14.96s的legacy共享原顶点问题修复制；再4failed10passed/16.91s的allside descriptor断言由实际BEZIER→STEP BSPLINE表示差诊断，收窄到本阶段承诺2cap/8LINE，不能放宽全局指纹/材料门。第一259联合2failed257passed/206.03s是旧测试仍期望untracked，同步明确cap/boundary来源和轨迹歧义后保留原材料门。API首次final4 PDF中文字折行夹具失败；browser第一2fail173.149s为真实入口缺失，第二2fail219.762s为过严诊断字眼（仅新guards fixture并行变化，产品/e2e稳定）；独立STEP首10fail2.11s遗漏return_wires，未到材料门。所有原失败log/XML/fixture/SHA保留，未放宽300s/60s门限。
- 限制：矩形loft四侧面的nested-edge descriptor有真实BEZIER→STEP BSPLINE差异，bbox/length/5samples和双向材料一致；不能凭这一点授予跨表示来源。侧面/轨迹的完整STEP身份映射尚未验收，图纸只对实际同版唯一STEP目标画引线，否则仅索引；P9.3整项、完整投影/构造/测量、sweep、多段修面及真单Vertex多直接后代仍待继续。P9.5与P8.1/production_validated=false边界保持。未重跑全量make、完整旧图纸矩阵、真实模型或Chrono/CalculiX；本阶段owned测试/8000/5173服务均终态。
- 下一独立任务：当前公开开放两LINE elbow-path sweep来源baseline **1failed/1warning/5.06s/exit1**，34 source前后稳定；49 refs全untracked，真实HTTP/legacy STEP各311.95953685552837mm³、双向差0，10期待来源missing。新的native3 probe **3passed/4.90s/exit0** 仅证明原path4Vertex→formal3（1/2/1）及真实Generated(pathVertex)的首/中/末各4站位边；新低层/公共来源基线仍准备，未修改产品。不能用probe原native体积或raw nativeBoolean假差替代原公开solver配方的STEP材料门；先接完整低层基线终态，再扩显式开放path，原默认closure与LINE-only trim不放宽。

- 后续独立 sweep 低层完整基线已接终态（产品仍为上述loft冻结版）：`.artifacts/p93-solver-weld-sweep-20261105/restricted-baseline-recovered-{command,result}.json/log/xml` → **3failed/4passed/1warning/10.867s/exit1**，recorder11.603158s，138 app/test/wrapper before/after/current一致。初fixture括号SyntaxError保留restricted-baseline原产物，只修新fixture语法后才跑真实7节点；未改产品或放宽材料门。14期待key（原10cap/side+4joint-station）全missing；两个候选材料拒绝guard仍被旧raw输入修改挡住、candidate0，未声明拒绝门通过。3native及default closed拒open的4通过只证明真实关系、材料及保原输入。
- 该原公开sweep actual HTTP/legacy STEP体积311.95953685552837mm³，formal候选STEP311.95954062346664mm³；对两个原STEP的两向差均[0,3.5011993304578937e-12]mm³。native体积311.95953505278186/311.95953505278175仅为native记录，不能覆盖原公开材料；原raw shared legacy native含重复膜，native Boolean两向返回整实体体积，不能用这条假差做材料门。新fixture `backend/tests/test_solver_weld_sweep_topology.py` 及14实际读回STEP/Vertex/Generated记录在 restricted-baseline-acceptance.json；下一具体实施条件见restricted-baseline-handoff.md：先冻结开放LINE trim、实际原solver配方的canonical材料门及其probe终态，再准备消费者基线并改受限入口，不放宽原closed/helper/profile范围。


## 2026-11-05：受限 sweep 消费者与 canonical 材料基线

- 产品保持 loft 冻结版，尚未实施 sweep；新 API11 经隔离 wrapper 完整运行 **9failed/2passed/1warning/19.609s/exit1**，runner20.337322041s，49 app/helper/fixture/wrapper/runner SHA before/after/current 一致。准确命令、日志、XML、来源 manifest 和索引在 `.artifacts/p93-solver-weld-sweep-20261105/api-baseline-{command.json,log,xml,acceptance.json,evidence-index.json}`；入口 api-baseline-handoff.md。九失败均因来源 missing，后续 Datum/孔/图纸/JSON 来源消费者未触达，不能声明通过。
- 实测原配方及变参、两次连续 JSON、历史工件 bytes、CAS409 和真实断连422的原子保护通过。15材料报告30方向差均0；原HTTP STEP311.95953685552837mm³、独立二次STEP311.95954041996856mm³，变参各540.8319515089227/540.8319573077941mm³，保留不同计算值。84来源期待全missing；59retained/44unique STEP只编目，没有本轮PDF。
- canonical材料独立 probe **1passed/1warning/7.11s/exit0**，139 backend app/tests/wrapper SHA前后一致；命令和结果 canonical-probe-{command,result}.json/log/xml。raw.copy().clean()仍13faces、直接两向Boolean仍返回整实体体积，不能作为材料门。BytesIO STEP写读检查真实status/TransferRoots/valid1solid，读回14faces和311.95953685552837mm³，与原actual HTTP/legacy STEP双向0；native候选差约3.4426e-12以内，同体积平移0.25mm候选两向非零可拒绝；原profile/path输入保全。
- 本轮只读实施审查确认复用原公开字段及[feature,profile,path]创建身份；joint复合key必须显式OR多输入歧义。默认closed helper不放宽，开放2LINE trim/实际14descriptor及未知history/status仍待独立终态。P9.3整项仍未完成，正式项目库及模型凭据未使用，无迁移/提交/推送/部署或新依赖。

## 2026-11-05：文档整理与历史归档

- 本次只整理文档与一张未引用的旧预览图；完整 P0–P14 任务清单、当前 loft 验收、sweep 未实现基线和 P8.1 独立卷阻塞保留，原有代码/测试/技能修改保持。旧 README 状态、旧交接、已收尾流水及旧环境数值见 [归档索引](archive/README.md)。
- 验证命令：`python3 .artifacts/docs-archive-20261105/check.py`。检查 Markdown 本地文件/锚点、归档原文、当前证据、完整任务清单、移动图片字节以及非文档文件 SHA。首轮检查仅发现本节尚未追加造成的1个缺失锚点，未到后续原文检查；保留此真实失败，补齐本节后复跑。
- 原文/链接检查通过：24份 Markdown、155个本地链接/锚点、12段归档原文、102个原任务条目、248个非文档文件 SHA 和1张移动图片均核对通过。结果写入 `.artifacts/docs-archive-20261105/check-result.json`；整理前快照和SHA在同目录 `before/` 与 `before-sha256.json`。
- `git diff --check -- AGENTS.md README.md docs frontend/README.md` 首轮发现2份现行文档末尾多余空行；已移除，最终复查通过。架构、契约和 CAD 差距分析另外按整理前快照逐字节核对，保持原有内容。
- 独立文档复核另发现开发计划的“每项目一个材料配置、AI无持久会话”等旧基线描述及求解器末段“本轮”时间歧义：旧基线原文已归档，现行说明按已有P1.2/P1.6契约与实际2026-10-19记录修正；图纸跨修订来源恢复和CAD倒角/圆角边界也对齐现行契约，旧描述保留。 独立复核确认102条任务逐条相等、当前loft/sweep证据完整、本地文件引用缺失0，另核23个Markdown锚点缺失0；未发现误归档。
- 本机只读进程/端口检查未见相关 pytest/Playwright/probe/uvicorn/Vite 运行，8000/5173 无监听。本次未启动服务或接入远端，未迁移、部署、读取正式项目库或模型凭据。
- 未重跑 CAD、前后端、真实模型或 Chrono/CalculiX，也未重新核验远端部署。后续动作仍是核对并完成受限 sweep 的开放 LINE trim/14 descriptor/history/status probe，条件满足后才实施产品；原失败测试不能按归档算通过。

## 2026-11-05：开发计划审查修复与 sweep 状态核对

- 本次修复文档审查发现的接续过期、总验收未落待办和P9.3解锁不明问题；用户明确两台不同服务器都做过测试，故按服务器区分既有结果与缺项，保留P8.2/P8.4验收，不把双机测试当成平台选错或集群支持。
- 原计划的loft冻结SHA已不对应当前cad/topology/App；现有sweep初实现和前端入口在上一轮归档前已存在。本次读取原manifest/JUnit并计算当前文件SHA，**没有重新运行下表产品测试**。此前失败基线、loft记录及文档归档结果保留原日期和结论；过时接续原文追加到 [历史接续](archive/development-history.md#2026-11-05-计划审查前的接续原文)。

证据根目录为 `.artifacts/p93-solver-weld-sweep-20261105/`；各验收JSON中的 `command` 为完整实际命令，后端原运行均经 `sh scripts/test-backend.sh` 隔离默认项目库。

| 原实际运行 | 原结果 | 本次只读核对与入口 |
| --- | --- | --- |
| sweep低层 | 7 passed /JUnit13.823s /recorder14.538735s /exit0 | `implementation-first-acceptance.json` / `implementation-first.xml`；38份源码before/after/current一致 |
| 正式history/status/材料拒绝保护 | 9 passed /JUnit10.998s /recorder11.701991s /exit0 | `formal-guards-{result,acceptance}.json` / `formal-guards.xml`；140份源码一致，八fallback共16个STEP原实读回、材料差最大0和原输入保护保留 |
| API初实现与fixture修正 | 首次7 passed/4 failed；fixture修正后9 passed/2 failed /JUnit52.269s /recorder53.030220s /exit1 | `api-implementation/acceptance.json`、`api-implementation/fixture-recovered/acceptance.json`；修正后49份源码一致，未将两失败写成通过 |
| trim probe | 2 passed/1 failed /JUnit12.169s /exit1 | `trim-probe.xml` / `trim-probe-result.json`；保留原probe状态，不声称它是当前产品最终验收 |
| 正式Copy/输出trim候选探针 | 1 passed /JUnit7.025s /recorder7.703192s /exit0 | `area-probe-output-trim-acceptance.json` 与 `area-probe-output-trim-tmp/test_formally_copied_output_li0/output-trim.json`；40份源码一致，CYLINDER面积对齐，但14角色仅13匹配、start-cap为0，未集成产品 |
| 前端入口unit/build | 450 passed/25files/2.03s/exit0；tsc通过、Vite1.75s/exit0 | `frontend-unit-build-acceptance.json`、`frontend-entry-handoff.md`；当前App SHA为 `4bd536c106267f2ca00716c7da351fd8f50c09e225c48a7db2285c9537e92798`，真实sweep browser尚未启动 |

- 当前后端SHA：cad `f4ade8fc889fae40cffee4bb06b21d8457d136b97103095537f212879b17f335`，topology `d05735586336c137f4ffa99f9fa72d58b9d5ac944c09150ef121a8eee93b2373`。后续产品修改须重新建立对应证据，不能沿用本次“current一致”。输出trim探针的候选CYLINDER六位面积为83.775802；14角色中13个唯一匹配，start-cap法向/正式成员对应仍待诊断。原输入、原face、公差与旧STEP字节保持；候选对原product/legacy STEP的两向材料差均为[0,3.5011993304578937e-12]mm³。探针通过不代表完整来源通过，也没有更新产品。下一步先解决剩余start-cap并验满14角色，再集成受限修复、重跑API两失败及后端联合/browser/下载STEP/视觉联验；P9.3仍未完成。
- 计划新增且仅新增一个主待办 **P8.5**，承接已约定的完整真实模型闭环和小角度摆/峰值收敛，并映射第4节其它门槛；原102个主任务的编号与勾选状态保留。P9.3-A为按受限来源范围解锁，P9.3-B为消费者联验收尾，两者不是另增主任务。P8.1独立卷缺口归属ARM64；两机的已有测试与x86容量曲线不撤销，原数值不外推到另一台。
- 文档核验命令：`python3 .artifacts/plan-fixes-20261105/check.py`；差异空白检查：`git diff --check -- docs`。两项检查均通过：24份文档、168个本地链接/锚点有效，原102项状态不变，仅新增未完成P8.5后共103项；旧接续/历史验证原文保留，251个非docs文件SHA未变，38/140/49/40份产品manifest与当前一致。结果为 `.artifacts/plan-fixes-20261105/check-result.json`；整理前快照、归档原文与文件SHA保存在 `.artifacts/plan-fixes-20261105/`。检查原状态/新待办、链接/锚点、旧验证记录完整性、当前manifest、归档原文及非文档文件一致性。
- 本次未启动测试、服务、模型或远端操作。本机进程名检查未见pytest/uvicorn/Playwright/Vite，8000/5173无监听（lsof无匹配exit1）；这不是两台服务器实时状态。正式项目库、凭据及原产品代码未改动。下一动作以计划顶部现行sweep接续为准。

## 2026-11-05：x86_64 测试机清理与 sda2 永久挂载

- 用户要求清理 `192.168.110.3` 上本项目并将 `/dev/sda2` 格式化后永久挂载到 `/mnt`。目标确认为 `wenge-test-server`（x86_64）；原 UUID `f97786b7-a216-4dde-bca8-393c57a2288e`、ext4 卷标 `structure-design` 和 `/dev/sda2` 身份与项目记录相符；同盘 `/dev/sda3` 为 NTFS，保持未改。
- 已停止并禁用 `structure-design-chrono-test.service`，确认 `127.0.0.1:3017` 不再监听。删除 `/opt/structure-design-chrono-test`（原占用约9.1 GB，含 checkout、appenv 与 Chrono/Gmsh/CalculiX 运行时）、`/var/lib/structure-design-chrono-test`（含 SQLite、项目文件、备份和远端验收 evidence）、服务 unit/drop-ins、专属账号/组及项目临时目录。之前文档记载在该机 `/var/lib/structure-design-chrono-test/evidence/` 的文件现已删除；历史结果摘要保留在本文档及 [历史验证交付记录](archive/validation-delivery.md)。
- `/dev/sda2` 原挂载卷中的 `app/projects.sqlite3`（约128 KB）先以只读方式核实；随后按用户指示用 `mkfs.ext4 -F -L structure-design /dev/sda2` 重新格式化，UUID 变为 `26959ddf-d8aa-42e9-a82f-f5dd4d2237ca`。`/etc/fstab` 已写入 `UUID=26959ddf-d8aa-42e9-a82f-f5dd4d2237ca /mnt/structure-design ext4 defaults 0 2`；systemd reload 后按 fstab 挂载成功。`findmnt` 确认 `/dev/sda2 ext4 rw` 在 `/mnt/structure-design`，写入/删除探针成功，容量约949 GB、可用约901 GB，卷上仅保留 `lost+found`。
- `findmnt --verify --tab-file /etc/fstab`：0 parse errors、0 errors；两条警告指向其他 fstab 项（重复 `none` target 与 `/swapfile32g` 文件型 swap），项目挂载项唯一且可解析。未重启服务器，因此未做真实开机挂载演练；未清理宿主机系统级包、共享 systemd journal 或 `/dev/sda3`。本次没有运行产品测试。
- 随后按用户要求改为通用名称，没有再次格式化：`e2label /dev/sda2 storage`，并将唯一 UUID 挂载项从 `/mnt/structure-design` 改到 `/mnt/storage`。UUID 保持 `26959ddf-d8aa-42e9-a82f-f5dd4d2237ca`；`findmnt` 确认 `/dev/sda2 ext4 rw` 已挂到 `/mnt/storage`，fstab 对应项唯一，写入/删除探针通过，旧路径已移除。
