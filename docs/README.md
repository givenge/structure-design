# 项目文档索引

继续开发先读 [开发计划与当前接续点](development-plan.md)，再按本次任务查阅下表。现行文档保留开发所需规则、完整路线、未完成事项与直接相关证据；已收尾流水和过期阶段说明见 [归档索引](archive/README.md)。

| 文档 | 用途 |
| --- | --- |
| [开发接续规则](../AGENTS.md) | 开始、验收、交接、数据隔离与归档规则 |
| [项目 README](../README.md) / [前端入口](../frontend/README.md) | 安装、运行、测试与当前操作方式 |
| [开发计划](development-plan.md) | 当前进度、完整 P0–P14 清单、依赖、验收门槛和下一动作 |
| [当前验证](validation.md) | 既有 loft 验收、sweep 初实现/剩余失败、源码基线与计划修订核对 |
| [架构](architecture.md) | 技术分层、数据所有权、变更与任务一致性 |
| [接口契约](contract.md) | 当前唯一 Project/API、单位、引用、权限及失败规则 |
| [CAD 能力差距](cad-gap-analysis.md) | 通用 CAD 与专业工作台缺口、优先级和代码入口 |
| [CAD 内核](cad-kernel.md) | 选型依据、许可来源、几何管线和验收入口 |
| [求解器基线](solver-baseline.md) | 固定版本、两台服务器的实测范围、ARM64 构建约束与复跑入口 |
| [工程图验收矩阵](drawing-acceptance.md) | 已验收图纸范围、回归入口和输出边界 |
| [机械设计技能](../skills/mechanical-product-design/SKILL.md) / [资料来源](../skills/mechanical-product-design/SOURCES.md) | 设计助手的现行工作规则和工程资料来源 |
| [网页使用手册源码](../frontend/public/manual.html) | 产品随包提供的用户帮助及配图 |

维护方式：新增实跑结果按真实日期追加到 validation.md；每阶段收尾后，把不再支撑下一步的流水移入 archive/ 并更新索引。历史原文中的“当前”“待验收”和“下一步”只代表当时，不能覆盖开发计划的现行状态。未完成范围、未解除阻塞、现行契约及重建说明不因日期较早而归档消失。
