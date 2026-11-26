# P9.6 回滚位置完整验收记录

日期：2026-11-18（Asia/Shanghai）。P9.6 的最后回滚子阶段已验收，整项状态由[当前计划](../development-plan.md)维护。源码、分段命令及原失败全部保留；没有将旧检查改写为新的一次全量通过。

## 最终实现与范围

同一个 Project 保存 before-ID 游标，null 执行完整历史，ID 在该特征之前停止。完整作者参数、身份、抑制和实例配置保留；CAD 先严格检查全部输入，再只执行有效前缀。默认新增插在游标前，重排保留锚点，删除锚点移动到下一保留特征或末尾。失败前进保游标、版本与 STEP，休眠非法几何可编辑但恢复须真实重算。

当前草图报告、Datum、BOM、STEP、检查、图纸与分析统一使用同版有效集合。复制 JSON 的休眠 Datum 记录外部 topology_origin；新增消费者拒绝外部或旧版来源，真实唯一恢复后重新签名并清除 origin。恢复时上传平面方程不能移动作者位姿，临时初始化标志清理已直接验证。无原生几何且无导入 STEP 时 geometry 为 null，几何导出409。

前端复用特征顺序对话框、CAS、撤销/重做、刷新恢复与权限。回滚和重排未暂存编辑互斥，避免丢草稿；游标树显示未参与对象，保存前仍显示保存版几何。最后空几何分支显示“此位置没有几何”、移除旧画布和创建项目按钮，普通无项目创建入口保留。

## 后端与精确材料

50 个不同合格节点：13 contract + 8 API + 8 CAD/Store + 4 新下游边界 + 17 相关旧节点，合计33新/17旧。分段当前源码与后续影响节点的证据分别在[后端只读核账](../../.artifacts/p96-rollback-20261118/backend-acceptance-audit.json)和[最终收据](../../.artifacts/p96-rollback-20261118/final-acceptance-receipt.json)。这不是一次最终50项运行。

- [根 CAD/Store 收据](../../.artifacts/p96-rollback-20261118/root-validation-receipt.json)：`P96_HISTORY_EVIDENCE_DIR=.artifacts/p96-rollback-20261118/root-cad-final sh scripts/test-backend.sh backend/tests/test_feature_rollback_cad.py -q --tb=short`，8passed/2.89s。临时标志清理之后仅重验受影响 foreign Datum 节点，`root-cad-cleanup` 同节点命令1passed/3.93s；没有补跑整文件。两独立根样件的实际/参考 STEP 与双向差记录均保留。
- [服务/API 收据](../../.artifacts/p96-rollback-20261118/service/service-summary.json)：25不同节点，13组完整 HTTP 流程保存实际/独立 STEP，双向材料差均0；另1组持久任务服务集成（非HTTP）比较为0，保留material.json与task-receipt，但临时 Store 的实际model.step未另存，不能称留存完整HTTP文件对。早期未附log的9passed只为summary记录，不计额外证据；最终13 contract节点有实际合格日志。
- [图纸/分析收据](../../.artifacts/p96-rollback-20261118/boundary-validation/receipt.json)与[外部同版本 Datum 补充](../../.artifacts/p96-rollback-20261118/boundary-validation/foreign-origin-receipt.json)：17不同节点，双根 STEP 8800→当前8000mm³、替代根预览800mm³，BOM/dynamics仅当前block、0.0624kg；5页PDF全部渲染并逐页检查，休眠来源仅not_checked。后续同版本foreign-origin节点1passed/4.81s；最近 pocket JSON恢复与现有正GD&T两节点2passed/38.74s。无真实Chrono/Gmsh/CalculiX执行。

## 前端与浏览器

[前端收据](../../.artifacts/p96-rollback-20261118/frontend-receipt.json)逐文件列13相关测试文件、累计431合格断言及各原始日志。源schema/Store与投影、交线、Ellipse/REF、origin fixtures均接齐，晚期fixture失败仅重验失败文件；当前源码SHA只标识交付文件，不冒充较早日志对后续源码的重验。最终`npm run build`（frontend cwd）build07 exit0/Vite1.69s；已有Zod/chunk警告保留。

[浏览器收据](../../.artifacts/p96-rollback-20261118/browser-acceptance-receipt.json)及[截图说明](../../.artifacts/p96-rollback-20261118/browser-qa.md)：

- `npx playwright test e2e/feature-rollback.pw.ts --output ../.artifacts/p96-rollback-20261118/browser-04`，1passed，场景59.9s/总1.1m。完整→空→根→孔→插入→恢复→非法休眠倒角→失败恢复保v9/STEP；单特征历史入口也通过。5份实际下载STEP与独立参考的双向材料差均0，体积8000、7748.672587712806、7685.840734641019、7651.2714135515935、7685.840734641019mm³，完整两孔倒角有4个孔口CONE。
- 最后空视口仅定向补验：`npx playwright test e2e/feature-rollback.pw.ts --grep 'empty rollback viewport' --output ../.artifacts/p96-rollback-20261118/browser-empty-02`，1passed，8.0s/总14.0s。真实canvas暂存前1、保存后0，正确提示/无创建按钮/刷新保v3。两张当前截图由前端代理与主代理均检查通过；完整browser04不重跑。
- 两次合格场景各自opening/closing运行SHA一致；browser04原测试源码按原SHA冻结留存。Playwright、8000/5173服务均退出。

## CI、失败与范围限制

`python3 -m unittest scripts.test_ci_changed_tests -q`42passed/3.856s；日志内模拟runner文本不代表额外套件实跑。最终显式44文件的Python选择器与diff检查通过，命令在test-plan-final-command.json/diff-check-final-command.json。make仍因Xcode许可exit69不可用，未接受许可或修改依赖。

原失败保留：非法空Sketch fixture、JSON envelope断言、split消耗root身份遗漏、持久事件key误写、JSON Datum未来修订真实恢复失败、foreign断言误放NameError、CAD临时marker泄漏、BOM字段/密度fixture、旧GD&T/null字段、前端reports/loop覆盖/REF orphan和typed fixtures、browser种子suppressed及locator。empty01曾通过但canvas选择器不足，empty02改为真实画布正向断言，不将empty01不足断言作为合格证据。文档任务计数初次误把3条Markdown链接计入106并触发assert，修正仅匹配P编号主任务后确认103/59，未改产品或任务范围。

本轮未访问真实项目库/模型凭据，未提交/推送、部署、迁移或进行生产验证，未跑全后端/全前端/全浏览器/solver矩阵。P9.5 typed Ellipse、P8.1独立卷与P8.5完整首版仍未验收；production_validated=false。

## 实施期间原接续（2026-11-18，原文）

## 2026-11-18：P9.6回滚位置验收进行中

本轮独立游标、有效前缀与休眠作者配置已实现，定向CAD/API/图纸/分析拒绝边界已有合格证据；浏览器及最后来源选择复核正在进行，尚不勾选P9.6。完整命令、原失败与SHA以.artifacts/p96-rollback-20261118收据为准。

- CAD与Store最终`P96_HISTORY_EVIDENCE_DIR=.artifacts/p96-rollback-20261118/root-cad-final sh scripts/test-backend.sh backend/tests/test_feature_rollback_cad.py -q --tb=short`8passed/2.89s，回滚STEP对独立参考双向材料差0；恶意外部基准来源/上传平面不能移动作者pose、休眠报告不能混入当前快照。原空fixture失败、root新测试断言误放NameError均保留，修复后最终文件通过。
- API已验根体8000→孔7748.6725877128→完整恢复、游标前第二孔、稳定锚点/删除、partial JSON真正导入/推进、历史文件、AI锁/CAS/权限、幂等与持久步骤回执。首次split批量建模遗漏被消耗root配置、partial JSON来源版本不衔接属于真实缺口，已修并保留原失败；旧Boolean断言现保全作者roots，仅活跃实例参与STEP。
- 4新图纸/分析边界与13旧边界有合格证据，真实双根STEP8800→8000mm³，BOM/dynamics仅block、0.0624kg；5页PDF逐页检查，未参与来源仅not_checked。具体[图纸/分析收据](../../.artifacts/p96-rollback-20261118/boundary-validation/receipt.json)保留两次新测试字段/目录密度断言错误；未运行真实solver。
- 前端同一游标草稿、撤销/重做/刷新/比较、空几何/未参与树、当前来源筛选已实现，schema与fixtures补全eval报告；原11个旧fixture缺reports和loop自身覆盖reports失败保留。single-feature可进入游标，顺序与游标每次编辑互斥防止丢本地改动。最后browser与來源origin验证收据待写入。
- Python选择器已查看本轮定向范围，`python3 -m unittest scripts.test_ci_changed_tests -q`42passed/3.856s；输出中的模拟runner命令不是额外后端/solver实跑。make仍受原Xcode许可exit69限制，未接受许可或跑全量。

当前所有实现与分段原日志保留，最后服务/浏览器句柄与源码SHA尚在收口；本轮不访问真实项目库/凭据，不部署、迁移或作生产验证。

## 原验证页的阶段索引与收尾

2026-11-26 自原验证页归档。以下结论与命令保留原时点。

## 2026-11-13：P9.6命名参数与共享尺寸驱动子阶段

已收尾原记录见[原日期归档](validation-p96-parameters-cross-dimensions-20261113.md#2026-11-13p96命名参数与共享尺寸驱动子阶段)，包含首次失败、322项边界、browser-06及实际STEP。当前后续见下方抑制/恢复。

## 2026-11-13：P9.6直接跨尺寸引用子阶段

已收尾原记录见[原日期归档](validation-p96-parameters-cross-dimensions-20261113.md#2026-11-13p96直接跨尺寸引用子阶段)，包含单项草图探针失败/修复、339项边界、browser-03及20/24/28mm STEP。当前后续见下方抑制/恢复。

## 2026-11-13：P9.6特征抑制/恢复已验收基线

原逐轮验证及失败已移至[抑制/恢复归档](validation-p96-suppression-20261113.md)。截至11月13日最终收据，704/704受影响后端边界、新抑制14项、绘图7项、相关前端1027项、build与单一browser通过；STEP/CNC材料、PDF抑制/恢复、失败保持及旧版本文件保护已有真实证据，来源见[最终收据](../../.artifacts/p96-suppression-20261113/final-source-and-acceptance-receipt.json)与[同版图纸/CAD](../../.artifacts/p96-suppression-20261113/drawing-final/evidence.json)。

## 2026-11-18：接续前只读核账

本日只核11月13日已有源码、节点与工件收据，没有重跑验证；收据内当前修改/新增文件SHA、PDF/PNG及末130项日志SHA均与磁盘一致。704节点和末130项全部有通过证据，原六个loft失败已按既有材料拒绝语义补验通过；旧运行句柄均已退出。完整核账、原失败与命令见[归档收尾](validation-p96-suppression-20261113.md#2026-11-18收尾收据只读核账)。抑制子阶段收尾，P9.6整项仍未完成。

下一历史任务的直接证据为11月13日[真实操作链预研](../../.artifacts/p96-history-order-20261113/probe-01/README.md)：9项assert通过，孔后倒角相比产品多去除3.403392041458mm³，ready批次改变材料9.424777960769mm³。局部候选只存在于artifact，未改产品；须修正真实CAD执行顺序并验收历史插入、重排和回滚位置。P9.5 typed Ellipse、P8.1/P8.5继续保留各自未完成状态。

## 2026-11-18：P9.6历史插入与重排子阶段验收

已收尾原验证见[历史插入与重排归档](validation-p96-history-order-20261118.md)，包括3个真实CAD RED、旧模板2项失败、最终22后端/94前端/41selector、6轮browser原失败与最终STEP材料证据。回滚接续沿该真实顺序与口袋Datum样件推进，没有重跑旧历史矩阵。

## 2026-11-18：P9.6回滚位置验收

回滚最后子阶段已验收，P9.6整项勾选。before-ID前缀、锚点/插入、休眠作者配置、同版报告/来源及JSON外部Datum恢复贯通；失败前进保持保存版和STEP。50不同后端节点（33新/17旧）分段合格，13组完整HTTP STEP材料对比差0；另1组持久任务服务比较及其未留存实际STEP的范围单列。前端13文件累计431条合格证据；browser04 1passed/59.9s、空视口补充empty02 1passed/8.0s、5下载STEP双向差0、build07 exit0/Vite1.69s；5页PDF逐页核过。selector42passed/3.856s，最终定向范围和diff检查通过，所有P9.6验证服务已退出。

[完整原日期验收/失败/命令](validation-p96-rollback-20261118.md)、[后端独立核账](../../.artifacts/p96-rollback-20261118/backend-acceptance-audit.json)、[最终源码与工件收据](../../.artifacts/p96-rollback-20261118/final-acceptance-receipt.json)。各原源码时点分别记录，没有合并成一次全量重验；make许可阻塞、既有前端构建警告和无真实solver范围保持。未读取真实项目库/凭据，未提交、部署或迁移。
