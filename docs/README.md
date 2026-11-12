# 项目文档索引

继续开发先读 [开发计划与当前接续点](development-plan.md)，再按本次任务查阅下表。现行文档保留开发所需规则、完整路线、未完成事项与直接相关证据；已收尾流水和过期阶段说明见 [归档索引](archive/README.md)。

| 文档 | 用途 |
| --- | --- |
| [开发接续规则](../AGENTS.md) | 开始、验收、交接、数据隔离与归档规则 |
| [项目 README](../README.md) / [前端入口](../frontend/README.md) | 安装、运行、测试与当前操作方式 |
| [开发计划](development-plan.md) | 当前进度、完整 P0–P14 清单、依赖、验收门槛和下一动作 |
| [当前验证](validation.md) | P9.3最终来源/消费者/STEP验收证据，以及尚未完成的typed Ellipse材料/STEP |
| [world完整STEP验收](../.artifacts/p93-smooth-world-bake-reader-20261112-01/report.md) | 正式Copy/Transform与120门实际读回、原Q/literal trim/全部支撑/材料及源码SHA |
| [原生拓扑历史构建](../backend/native/README.md) | 固定源码/许可、ABI、setup/CI入口及平台验收边界 |
| [Section 契约](sketch-section-contract.md) | 已验证的内部来源范围、冻结关联合同与公共链验收范围 |
| [架构](architecture.md) | 技术分层、数据所有权、变更与任务一致性 |
| [接口契约](contract.md) | 当前唯一 Project/API、单位、引用、权限及失败规则 |
| [CAD 能力差距](cad-gap-analysis.md) | 通用 CAD 与专业工作台缺口、优先级和代码入口 |
| [CAD 内核](cad-kernel.md) | 选型依据、许可来源、几何管线和验收入口 |
| [求解器基线](solver-baseline.md) | 固定版本、两台服务器的实测范围、ARM64 构建约束与复跑入口 |
| [工程图验收矩阵](drawing-acceptance.md) | 已验收图纸范围、回归入口和输出边界 |
| [设计助手技能](../skills/README.md) | 运行时产品设计、DFM/装配评审、工程复核及固定 GitHub 来源/许可 |
| [网页使用手册源码](../frontend/public/manual.html) | 产品随包提供的用户帮助及配图 |

维护方式：新增实跑结果按真实日期追加到 validation.md；每阶段收尾后，把不再支撑下一步的流水移入 archive/ 并更新索引。历史原文中的“当前”“待验收”和“下一步”只代表当时，不能覆盖开发计划的现行状态。未完成范围、未解除阻塞、现行契约及重建说明不因日期较早而归档消失。

- [2026-11-07有限LINE关联正投影逐轮记录](archive/validation-p95-line-projection-20261107.md)：实源/报告/近单位四元数审查、初失败、修复与完整验收证据；当前状态见开发计划。

- [2026-11-07平行圆/有限圆弧关联投影逐轮记录](archive/validation-p95-curve-projection-20261107.md)：公开来源桥、实际圆支撑/trim、精确锁、API/browser/材料，以及原始工程图快照审查与修复；当前状态见开发计划。

- [2026-11-07单圆Section与共享Datum重算完整记录](archive/validation-p95-section-20261107.md)：原生来源/独立材料、共享依赖修复、原失败和当前接续。

- [2026-11-07单圆公共Section逐轮记录](archive/validation-p95-public-section-20261107.md)：已验收的公共链、真实来源/消费者、跨端证据与原失败。
- [2026-11-07四LINE内部Section来源桥](archive/validation-p95-line-section-bridge-20261107.md)：唯一父来源、实际共享新端点、独立UV/history/材料验收与原失败；该条为当时内部阶段，后续公共链见下项。

- [2026-11-07公共四线停止交接](archive/validation-p95-section-handoff-20261107.md)：保留当时两文件未验初稿、无实跑与清除目标状态。
- [2026-11-08公共四LINE Section](archive/validation-p95-public-line-section-20261108.md)：严格组契约、467后端/992前端/build/两浏览器、实际STEP材料与原失败时点。

- [2026-11-08下一来源斜切实验](../.artifacts/p95-oblique-line-section-research-20261108/packet.md)：真实四侧面/四轴边、共享Vertex与独立STEP材料；当时生产仍拒绝；后续正式矩阵见下一项。

- [2026-11-08完整横截斜切四LINE Section](archive/validation-p95-oblique-line-section-20261108.md)：512不同后端/994前端/build/两browser、同源实际STEP材料及独立审查，原失败保留。

- [2026-11-08 Ellipse原生与近圆数值研究](archive/validation-p95-ellipse-research-20261108.md)：六样件、默认材料失败/精确pcurve恢复实验、997前端/build、原失败和冻结源码；Ellipse Section仍未支持。

- [2026-11-08准确性质故障验收前接续原文](archive/development-handoff-p95-accurate-properties-20261108.md)：shared/Loft数值研究、首GREEN与旧epoch原时点；当前状态以开发计划为准。

- [共享Ellipse/准确性质逐轮验证归档](archive/validation-p95-shared-properties-20261108.md)：保原日期、源码、失败和证据入口；当前进度见开发计划及验证记录。

- [2026-11-08异常保护前接续原文](archive/development-handoff-p95-normalized-properties-20261108.md)：原计划顶部完整交接，保当时待验及原证据。
- [2026-11-08性质与typed候选原验证](archive/validation-p95-properties-typed-handoff-20261108.md)：scalar性能、fresh STEP、异常保护前待办及原始失败记录。

- [2026-11-10解析接续前原交接](archive/development-handoff-ellipse-before-analytic-20261110.md) / [11月8–10日性质、技能与增量CI原验证](archive/validation-properties-skills-ci-20261108-10.md)：完整原日期、失败、暂停、最终969回归和命令；现行CAD接续见开发计划。

- [2026-11-10 P9.3并行补缺前原交接](archive/development-handoff-before-p93-gaps-20261110.md)：保留此前解析交线、第二cliparc缺失及近圆积分诊断的原日期、失败和下一步。

- [2026-11-10原生历史接入前交接](archive/development-handoff-before-native-history-20261110.md)：原接续、完整旧P9.3/P9.5进度及内部验收节点，保留未验结论/失败；当前状态见计划顶部。

- [2026-11-10多段修面正式接入前快照](archive/development-handoff-before-multisegment-production-20261110.md)：保留原invalid及待接入状态、原日期和证据；当前有限公共子集见计划及验证。

- [2026-11-10 Circle焊接sweep接入前快照](archive/development-handoff-before-circle-weld-production-20261110.md)：保原舍入/保存诊断与消费者范围；当前有限来源和联验状态见计划。

- [2026-11-11 PCurve保留原Q路线之前的接续](archive/development-handoff-before-pcurve-preservation-20261111.md)：保留11月10日完整进度、所有旧保存/closed失败、原日期和当时下一步；当前状态见开发计划。

- [通用writer前接续（2026-11-11）](archive/development-handoff-before-generic-writer-20261111.md)：保留 initial PCurve 原失败、分项补证与当时未完成范围。

- [平滑writer生产接入前接续（2026-11-12归档）](archive/development-handoff-before-smooth-production-20261112.md)：保留11月11日原接续与失败；当前状态见开发计划。
- [P9.3原验证流水（2026-11-10–11）](archive/validation-p93-20261110-11.md)：原生Vertex、多段修面、Circle来源/消费者与typed writer的原日期、失败和证据。

- [P9.3最终验收前接续（2026-11-12）](archive/development-handoff-before-p93-final-20261112.md)：保留当时world literal、公共精确Q与browser待验状态及原A/B条目。
- [P9.3逐轮验证（2026-11-12）](archive/validation-p93-20261112.md)：保留生产保存、公共链、writer/reader修复的原日期、全部失败和命令；最终状态见当前计划。
