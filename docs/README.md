# 项目文档索引

继续开发先读 [开发计划与当前接续点](development-plan.md)，再按本次任务查阅下表。现行文档保留开发所需规则、完整路线、未完成事项与直接相关证据；已收尾流水和过期阶段说明见 [归档索引](archive/README.md)。

| 文档 | 用途 |
| --- | --- |
| [开发接续规则](../AGENTS.md) | 开始、验收、交接、数据隔离与归档规则 |
| [项目 README](../README.md) / [前端入口](../frontend/README.md) | 安装、运行、测试与当前操作方式 |
| [开发计划](development-plan.md) | 当前进度、完整 P0–P14 清单、依赖、验收门槛和下一动作 |
| [当前验证](validation.md) | 原生异常保护、44文件完整回归RED、兼容来源修复及typed材料缺陷 |
| [Section 契约](sketch-section-contract.md) | 已验证的内部来源范围、冻结关联合同与公共链验收范围 |
| [架构](architecture.md) | 技术分层、数据所有权、变更与任务一致性 |
| [接口契约](contract.md) | 当前唯一 Project/API、单位、引用、权限及失败规则 |
| [CAD 能力差距](cad-gap-analysis.md) | 通用 CAD 与专业工作台缺口、优先级和代码入口 |
| [CAD 内核](cad-kernel.md) | 选型依据、许可来源、几何管线和验收入口 |
| [求解器基线](solver-baseline.md) | 固定版本、两台服务器的实测范围、ARM64 构建约束与复跑入口 |
| [工程图验收矩阵](drawing-acceptance.md) | 已验收图纸范围、回归入口和输出边界 |
| [机械设计技能](../skills/mechanical-product-design/SKILL.md) / [资料来源](../skills/mechanical-product-design/SOURCES.md) | 设计助手的现行工作规则和工程资料来源 |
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
