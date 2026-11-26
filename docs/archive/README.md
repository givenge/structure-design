# 历史文档归档

整理日期：2026-11-26（Asia/Shanghai）。历史记录保留当时的日期、结果和下一步。现行工作范围与发布条件见 [当前计划](../development-plan.md)，现行文档入口见 [项目文档索引](../README.md)。

| 归档 | 原位置与内容 |
| --- | --- |
| [PCurve保留原Q路线前交接](development-handoff-before-pcurve-preservation-20261111.md) | 归档11月10日原计划顶部，保完整旧失败与当时下一步；11月11日新默认保存候选见现行计划 |
| [Circle焊接sweep接入前交接](development-handoff-before-circle-weld-production-20261110.md) | 2026-11-10原计划顶部、loft/圆sweep失败与消费者范围，保原日期和证据；当前有限来源见现行计划 |
| [原生历史接入前交接](development-handoff-before-native-history-20261110.md) | 2026-11-10原计划当前接续、P9.3/P9.5完整旧进度和内部节点；保留原日期、失败及证据，现行清单在当前计划 |
| [开发接续与早期完成日志](development-history.md) | development-plan.md 的历次接续和原第5节详细工作日志；完整任务清单仍在现行计划 |
| [基础平台与工程图逐轮验证](validation-foundation.md) | validation.md 开头至 P7.4 阶段收尾前；含早期平台、CAD、工艺、仿真、逐轮绘图与原先前置的10月29日补记 |
| [工程交付、部署与 P8 验证](validation-delivery.md) | P7.4 收尾、JSON/BOM、部署、CI、可靠性与后续基础功能，至2026-10-30；保留 P8.1 独立卷阻塞 |
| [P9 草图与拓扑阶段验证](validation-p9.md) | 2026-11-02至11-04：草图/草稿恢复、共享来源、Vertex/派生点、约束和参考尺寸、四LINE Prism焊接；11月5–6日后续记录见下一项；圆弧与直线修剪验收见下一项；镜像与多轮廓拉伸验收见下一项；单曲线偏移验收见下一项，线性、圆周与矩形阵列验收见下一项 |
| [2026 年 11 月初 CAD 能力差距复核](../cad-gap-analysis.md) | P9–P14 立项时的能力缺口、依赖和优先级，含 11 月 8 日前的草图补记 |
| [11 月 5–6 日草图与 loft/sweep 验证](validation-p9-20261105-06.md) | 关联线性/圆周/矩形草图阵列、单曲线关联偏移、关联镜像与多轮廓拉伸、椭圆、样条、整圆相切、直线/圆弧修剪/延伸、受限 loft/sweep，文档与服务器记录；保留原失败与日期 |
| [两有限直线几何倒角原验收](validation-p95-chamfer-20261106.md) | 2026-11-06倒角实现、初失败、完整联合与真实下载STEP；保原日期与CW失败状态 |
| [圆弧曲线边界、支撑研究及圆角原验收](validation-p95-arc-fillet-20261106-07.md) | 2026-11-06原冻结CW失败、持久支撑调查、2026-11-07三点精度研究及两有限直线普通圆角实跑；原日期/失败/证据保留，后续实际实施见下一项 |
| [持久实际圆弧完整实施与最终验收](validation-p95-persistent-arc-20261107.md) | 2026-11-07精确创建/实际OCP、初失败与seam修复、84core、814frontend/build、稳定8browser/两下载STEP、shared-loft自交拒绝及50file最终1071回归；原逐轮命令/日期/SHA与失败保留 |
| [求解器原始环境与验收](solver-baseline-history.md) | solver-baseline.md 整理前原文：2026-10-16失败/阻塞、Linux环境建立、2026-10-28 ARM64验收；现行文档保留来源和复跑方式 |
| [CAD 初始实测](cad-kernel-history.md) | cad-kernel.md 的2026-10-15数值、包围盒与盲孔修复记录 |
| [P7.4 聚合验收与旧范围](drawing-acceptance-history.md) | drawing-acceptance.md 的聚合运行结果与收尾前条目原文；矩阵仍保留 |
| [根 README 旧接续](readme-history.md) | 2026-10-27及10-22阶段状态，含已被后续工作替代的“下一步” |
| [前端首期说明](frontend-readme-history.md) | frontend/README.md 原文，自动保存、认证/仿真及显示能力描述已过期 |
| [旧手册预览图](manual-assets/manual-preview.jpg) | 原 docs/manual-assets/manual-preview.jpg，未被现行手册或源码引用；产品使用的 frontend/public/manual-assets/ 保留 |

常用追溯入口：

- [P8.1 独立数据卷仍缺](validation-delivery.md#2026-10-28p81-arm64-systemd-runtime-部署独立数据卷仍缺)：`production_validated=false`，不能按已完成部署处理。
- [P9.3 来源与 P9.12 草稿恢复](validation-p9.md#2026-11-02p93-来源恢复与-p912-已暂存草稿恢复部分实现)
- [P9.5 参考尺寸收尾与焊接基线](validation-p9.md#2026-11-04p95非驱动参考尺寸完整阶段收尾与p93焊接基线)
- [四 LINE Prism 焊接最终验收](validation-p9.md#2026-11-04p93-四line-solver-weld冻结后联合验收与外部标注保护)
- [线性阵列原验收](validation-p9-20261105-06.md#2026-11-06p95-关联线性草图阵列验收) / [拆分命令证据更正](validation-p9-20261105-06.md#2026-11-06线性阵列拆分命令记录更正) / [圆周阵列开始前交接](development-history.md#2026-11-06草图圆周阵列开始前的交接原文)
- [圆周阵列原验收](validation-p9-20261105-06.md#2026-11-06p95-关联圆周草图阵列验收) / [矩形阵列开始前整节交接](development-history.md#2026-11-06草图矩形阵列开始前的交接原文)
- [矩形阵列原验收](validation-p9-20261105-06.md#2026-11-06p95-关联矩形草图阵列验收) / [圆弧曲线边界开始前整节交接](development-history.md#2026-11-06圆弧曲线边界开始前的交接原文)
- [已收尾 loft / sweep 验证](validation-p9-20261105-06.md) / [持久圆弧最终验收](validation-p95-persistent-arc-20261107.md#最终50文件稳定回归与子阶段收尾2026-11-07) / [当前有限LINE投影接续](../validation.md)

归档内反引号中的代码和 `.artifacts/` 路径仍相对仓库根目录。原运行工作区的 `.artifacts/` 保留 CAD、PDF、日志和 SHA 清单。新检出缺少本机工件时，按归档列出的相对路径从原工作区取回对应包，并按保留的清单校验。

- [2026-11-07有限LINE关联正投影逐轮记录](validation-p95-line-projection-20261107.md)：实源/报告/近单位四元数审查、初失败、修复与完整验收证据；当前状态见开发计划。

- [2026-11-07平行圆/有限圆弧关联投影](validation-p95-curve-projection-20261107.md)：公开来源、真实消费者与STEP、跨端保护、原始工程图快照审查和原失败。

- [2026-11-07单圆Section与共享Datum重算](validation-p95-section-20261107.md)：真实侧面来源、独立薄片/STEP、169当前检查、原失败与专用合同；公开Section链仍未实现。

- [2026-11-07单圆公共Section链](validation-p95-public-section-20261107.md)：专用关联合同实施、逐轮验收与接续；状态见当前计划。
- [2026-11-07四LINE内部Section来源桥](validation-p95-line-section-bridge-20261107.md)：正式内部桥、共享新端点、独立UV/history/材料与原失败；公开组关系待接。

- [2026-11-07公共四线停止交接](validation-p95-section-handoff-20261107.md)：原两文件未验初稿和停止状态，保持原日期。
- [2026-11-08公共四LINE Section](validation-p95-public-line-section-20261108.md)：完整公共受限链、最终冻结验收、原失败、源码及实际材料证据。

- [2026-11-08四 LINE 斜切实验](../../.artifacts/p95-oblique-line-section-research-20261108/packet.md)：真实四侧面/四轴边、共享 Vertex 和独立 STEP 材料证据。

- [2026-11-08完整横截斜切四LINE Section](validation-p95-oblique-line-section-20261108.md)：正式来源扩展、当前512/994完整子阶段验收、独立review/工件审计与开始前接续原文。

- [2026-11-08 Ellipse原生与近圆数值研究](validation-p95-ellipse-research-20261108.md)：原生类型/history与默认STEP失败、显式pcurve安全Copy恢复、997前端契约修复，候选不等于公共支持。

- [2026-11-08准确性质故障验收前接续原文](development-handoff-p95-accurate-properties-20261108.md)：shared/Loft数值研究、首GREEN与旧epoch原时点；当前状态以开发计划为准。

- [2026-11-08共享Ellipse与准确性质逐轮验证](validation-p95-shared-properties-20261108.md)：原pcurve/Loft/native性质、失败与当前88/fresh之前的完整原文；当前回归结果见现行validation。

- [2026-11-08异常保护前接续原文](development-handoff-p95-normalized-properties-20261108.md)：原计划顶部完整交接，保当时待验及原证据。
- [2026-11-08性质与typed候选原验证](validation-p95-properties-typed-handoff-20261108.md)：scalar性能、fresh STEP、异常保护前待办及原始失败记录。

- [2026-11-10解析接续前原交接](development-handoff-ellipse-before-analytic-20261110.md)：原计划顶部完整记录，保留原始未完成项、运行状态及下一步时点。
- [11月8–10日性质回归、技能与增量CI原验证](validation-properties-skills-ci-20261108-10.md)：原验证全文，保留943pass/26fail、05暂停、06不完整、最终969pass及技能/选择器原命令与失败；最新typed诊断仍在现行验证。
- [2026-11-10 P9.3并行补缺前原交接](development-handoff-before-p93-gaps-20261110.md)：原解析交线/精确cliparc与近圆积分接续；保留当时失败、未验范围、命令及证据路径。

- [2026-11-10多段修面正式接入前接续](development-handoff-before-multisegment-production-20261110.md)：原始Face/Solid invalid、生产单Edge及材料待验等当时状态与完整证据；当前状态见[开发计划](../development-plan.md)。

- [通用writer前接续（2026-11-11）](development-handoff-before-generic-writer-20261111.md)：保留 initial PCurve 原失败、分项补证与当时未完成范围。

- [平滑writer生产接入前接续（2026-11-12归档）](development-handoff-before-smooth-production-20261112.md)：保留11月11日原接续与失败；当前状态见开发计划。
- [P9.3原验证流水（2026-11-10–11）](validation-p93-20261110-11.md)：原生Vertex、多段修面、Circle来源/消费者与typed writer的原日期、失败和证据。

- [P9.3最终验收前接续（2026-11-12）](development-handoff-before-p93-final-20261112.md)：保留当时world literal、公共精确Q与browser待验状态及原A/B条目。
- [P9.3逐轮验证（2026-11-12）](validation-p93-20261112.md)：保留生产保存、公共链、writer/reader修复的原日期、全部失败和命令；最终状态见当前计划。

- [P9.3最终验收与ARM部署原记录](validation-p93-final-deployment-20261112.md)：保留2026-11-12原日期、验收、暂停和上线证据。
- [P9.3部署后的原接续](development-handoff-after-p93-deployment-20261112.md)：保留原暂停状态；当前已恢复P9.6开发。

- [2026-11-13 P9.6命名参数与跨尺寸引用原验收](validation-p96-parameters-cross-dimensions-20261113.md)：已收尾前两子阶段、原失败/命令/SHA/真实STEP。
- [2026-11-13 P9.6抑制/恢复逐轮验收](validation-p96-suppression-20261113.md)：原失败、PDF修复、704边界及真实材料；2026-11-18追加只读核账，未重跑旧验证。
- [2026-11-18历史实施前原接续](development-handoff-before-p96-history-20261118.md)：完整保留11月13日旧计划顶部和当时运行状态；当前历史开发见计划。

- [2026-11-18回滚实施前原接续](development-handoff-before-p96-rollback-20261118.md)：保留历史插入/重排最终命令、失败、尚未实施回滚与下一动作。

- [2026-11-18 P9.6历史插入与重排原验收](validation-p96-history-order-20261118.md)：原真实CAD/模板/browser失败及最终STEP、API、草稿与源码收据。

- [2026-11-18 P9.6回滚位置完整验收](validation-p96-rollback-20261118.md)：同版前缀/来源、50不同后端节点、前端431累计证据、完整browser与空态补充、原失败和材料范围。

- [2026-11-26 P9.5 整理前接续](development-handoff-p95-20261126.md)：原接续和 P9.5 任务中的子阶段验收、历史结果及当时的未验范围。

## P8.5 历史记录

P8.5 于 2026-11-26 取消。已完成的子项、未完成范围和当时的执行计划见 [取消时归档](validation-p85-final-20261126.md)；独立部署任务 P8.1 见 [当前计划](../development-plan.md#当前接续点)。

- [2026-11-18 P8.5数值实施前原接续](development-handoff-before-p85-pendulum-20261118.md)：保留 P9.6 收尾和当时的冻结工况。

- [2026-11-18 P8.1/P8.5接续准备原记录](validation-p85-readiness-20261118.md)：保留独立卷新探测、初始工况冻结/常数自检与模型入口定位的原日期范围。

- [2026-11-18 P8.5分析工具实施前接续](development-handoff-before-p85-analysis-tools-20261118.md)：保留摆杆数值完成时的原接续、命令与环境。

- [小角度摆与峰值收敛冻结工况](../p85-dynamics-acceptance.md)：原输入、误差门和复现入口。
- [2026-11-18 P8.5摆杆数值完整验收](validation-p85-pendulum-20261118.md)：真实CAD/Chrono、全部采样与峰值、原fixture/CLI失败及定向源码收据。

- [2026-11-18受控分析工具前置原验收](validation-p85-analysis-tools-20261118.md)：47 不同后端节点、失败、修正、原命令和源码。
- [2026-11-18真实模型CNC实施前接续](development-handoff-before-p85-cnc-20261118.md)：分析工具收尾与CNC尚未执行时的原接续。

- [2026-11-18注塑正拔模修正完整流水](validation-p85-molding-draft-fix-20261118.md)：保留各源码时点/原失败、57定向节点、独立审阅和历史工件保护。
- [2026-11-18 FDM启动前原接续](development-handoff-before-p85-fdm-20261118.md)：当时的 FDM 首建实测准备。

- [2026-11-18混合实施前原接续](development-handoff-before-p85-mixed-20261118.md)：保留此前 FDM 初失败和当时的待验范围。
- [2026-11-18首FDM出口修复原验收](validation-p85-fdm-initial-export-fix-20261118.md)：12不同定向节点、原失败/源码与独立review，不覆盖首次split输出。
- [2026-11-18四工艺真实模型原验收](validation-p85-real-model-four-processes-20261118.md)：CNC原流水、FDM/注塑/钣金模型及原文件独立回读、verifier原失败，专业制造保持未知。

- [2026-11-19恢复混合真实验收前原接续](development-handoff-before-p85-mixed-live-20261119.md)：保留 11 月 18 日暂停、原失败与当时下一动作。
