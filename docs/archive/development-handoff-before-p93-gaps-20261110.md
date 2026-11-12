# 2026-11-10：P9.3并行补缺前的接续原文

本节保留本轮并行补缺开始前的计划顶部；原日期、失败结论与证据路径不变。现行状态见[开发计划](../development-plan.md)。

## 当前接续点

- 本轮接续（2026-11-10）已完成解析交线与正式边覆盖诊断：20° 的负 x 延伸分支有原生曲线但无 pave block/edge；near-circle 两条物理延伸分支均未生成。此前少约 `2.66e-8` 的曲线参数区间整体位于物理工具起点之前（`t≈−6e-7 mm`），不能直接补入作为材料修复。12个解析站、24个材料侧点、48次原生分类通过；这些是诊断证据，不验收产品能力。详见[当前验证](../validation.md#2026-11-10解析交线与正式边覆盖)。
- 精确分支/端盖预拆候选仍拒收：01输入改写，02 Copy隔离后恢复侧材但材料/STEP失败；03最终20°体积误差约 `−3.82e-10 mm³`、原样STEP约 `−3.78e-10/+1.13e-9 mm³` 虽入预算，实际裁剪边支持仍约 `2.199e-8 mm`。near-circle内存单项通过，原样STEP支持约 `5.301e-8 mm`、默认体积约 `±1.43e-8 mm³`；postexport NURBS同样失败。fresh history已确认第二条精确cliparc在SplitShape就未进入实际输出，且无Modified/Generated后代，不能靠事后曲线替换补来源。全部失败/命令/输入hash见[当前验证](../validation.md#2026-11-10精确端盖交线与03候选)。
- 共享性质/来源修复已验收：safe Copy/真实 Modified、planar Ellipse pcurve、span-aware GK、标量GK与原生异常规范化均已实施。2026-11-09新源44文件按17/14/13分片完整通过，共969 passed、0 fail/error/skip，179源码开闭/快照/当前一致（该验收时点）。原04的943pass/26fail、05暂停及06不完整记录保留，不能混计；完整命令/JUnit见[原验证](validation-properties-skills-ci-20261108-10.md#2026-11-09共享性质修复后的44文件完整回归)。本轮未改生产CAD源码，不重复该集合。
- 尚未完成：typed Ellipse实际生产N/S/API/C、legacy Circle/Loop、同源browser与下载STEP；外部reader丢弃planar pcurve、tiny imported rod preview失败和旧imported cap key缺失仍未验。P9.3/P9.5继续 `[ ]`；材料验收保持 `1e-9 mm / 1e-8 mm³`，不使用角度cutoff、不自动Circle↔Ellipse转换。完整来源/接受约束见[来源契约](../../.artifacts/p95-ellipse-section-research-20261108/source-contract.md)及[接受矩阵](../../.artifacts/p95-ellipse-shared-fix-20261108/native-guards/typed-section-backend-acceptance-matrix.md)。
- 其它已完成工作：平台AI运行时三份技能已接入，最终四个provider/本地/重放/规划节点4pass；真实模型遵循效果未验。开发/CI默认增量验证已实施，最终32项选择器与shell/YAML检查通过；GitHub Actions未远端实跑。原命令、失败和来源/许可见[归档验证](validation-properties-skills-ci-20261108-10.md)。日常先 `make test-plan FILES='本次文件列表'`，再运行对应检查；未知路径先补映射，全量仅用显式阶段/发布验收。
- 外部阻塞：P8.1仍缺ARM64独立挂载数据卷的权限、迁移、备份/新目录恢复；P8.5仍缺真实模型四工艺/混合机构全链及小角度摆/响应峰值收敛，`production_validated=false`。解除方式与两台服务器已测范围保留下方P8清单；本轮无真实库/凭据访问、依赖变化、迁移或部署。
- 本轮实跑：解析12站/24侧点/48次native分类、四路pave检查、三轮拆面候选、8份最终输出支持、后导出NURBS/history及同快照积分控制均闭合；probe/assert exit0表示诊断完成，未接受任何完整候选。固定z=0原生积分四快照均为1608.4986386382707mm³（解析差+2.86e-10），而默认修复后偏约−2.3e-7；这是tiny Cylinder边域积分稳定性证据，不能直接改生产GK/质心/惯量。原严格eps/无span/逐Face探针终止143、四个15s默认open-face超时原样保留，未计通过。实际完整argv/结果见[验证](../validation.md#2026-11-10近圆默认原生积分数值定位)。
- 修改入口与运行状态：仅新建 `.artifacts/p95-ellipse-shared-fix-20261108/typed-ellipse-*-20261110-*` 探针/证据，更新本计划、validation、Section契约边界及文档索引；旧接续与已收尾流水完整归入[归档](development-handoff-ellipse-before-analytic-20261110.md)。所有owned探针/子进程已退出，无运行中的开发任务或应用服务。本轮7份文档的 `make test-plan` 与 `make test` 均exit0、未选择应用测试（完整FILES/argv见收据）；`git diff --check`通过、211个本地链接无缺失，103项任务/57已勾选保持。文档/原文/生产diff与进程核对见[收尾收据](../../.artifacts/p95-ellipse-continuation-20261110-01/final-audit.json)。
- 下一条直接动作：新建artifact epoch，让20°两条精确cliparc共用实际seam Vertex并形成连接wire，先证明SplitShape输出的实际IsSame或唯一Modified/Generated后代、完整端点/trim/双面支持，再Fuse；当前第二arc在拆面阶段缺失。并行核STEP reader重建pcurve与tiny Cylinder边域的独立稳定积分，保留完整浮点误差/来源保护。`1e-9 mm / 1e-8 mm³`、输入不变性和原样STEP全门通过后才接typed resolver→solver→worker/API→消费者→browser/下载；不得据局部体积PASS勾选P9.3/P9.5。


## 原validation.md解析阶段收尾原文

## 2026-11-10：本轮收尾与文档整理

本轮实现仅在新artifact探针中；P9.3/P9.5主状态没有勾选，typed后端/API/消费者/legacy/browser/download STEP仍未接入。本轮没有生产源码变化、服务启动、数据/凭据访问、依赖/迁移/部署、提交或推送。已收尾性质/技能/CI流水和原接续完整归入[原验证](validation-properties-skills-ci-20261108-10.md)与[原交接](development-handoff-ellipse-before-analytic-20261110.md)，保留原日期、失败和原证据路径，更新README/归档索引与Section边界说明。

日常增量范围检查 `make test-plan FILES='docs/development-plan.md docs/validation.md docs/README.md docs/archive/README.md docs/sketch-section-contract.md docs/archive/development-handoff-ellipse-before-analytic-20261110.md docs/archive/validation-properties-skills-ci-20261108-10.md'` exit0，不选应用测试；本轮行为仅隔离研究，由各probe/assert及独立检查实跑验证。最终文档路径/任务状态/原文保留/生产diff不变与进程审计见[收尾收据](../../.artifacts/p95-ellipse-continuation-20261110-01/final-audit.json)。未跑应用全量或真实browser/模型/服务器。下一条直接动作见计划顶部：先证明两个精确cliparc实际进入SplitShape正式拓扑，再核同实际边的双面支持；STEP reader与tiny-trim积分分别追踪，完整门槛通过前不接生产。

最终收尾：本轮7份文档的 `make test FILES=...`（完整argv见收尾收据）exit0且不选应用测试，`git diff --check` exit0；211个本地文件链接无缺失，两个归档与原文逐字一致（仅相对链接调整），完整103任务/57勾选不变，原生产及其它工作区diff不变，owned进程清单为空。


