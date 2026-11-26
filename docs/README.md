# 项目文档索引

继续开发先读 [当前接续点](development-plan.md#当前接续点)。历史交接、已收尾的验收流水及早期 CAD 能力差距复核见 [归档索引](archive/README.md)。

| 文档 | 用途 |
| --- | --- |
| [开发接续规则](../AGENTS.md) | 开始、验收、交接、数据隔离与归档规则 |
| [项目开发维护技能](../.agents/skills/project-maintenance/SKILL.md) | 开发规则、当前事实、决策笔记、历史演进与定向验证；用于编码智能体 |
| [项目 README](../README.md) / [前端入口](../frontend/README.md) | 安装、运行、测试与当前操作方式 |
| [开发计划](development-plan.md) | 当前进度、完整 P0–P14 清单、依赖、验收门槛和下一动作 |
| [当前验证](validation.md) | 仍用于接续的命令、样件、结果与未验证范围 |
| [原生拓扑历史构建](../backend/native/README.md) | 固定源码/许可、ABI、setup/CI入口及平台验收边界 |
| [Section 契约](sketch-section-contract.md) | 已验证的内部来源范围、冻结关联合同与公共链验收范围 |
| [架构](architecture.md) | 技术分层、数据所有权、变更与任务一致性 |
| [接口契约](contract.md) | 当前唯一 Project/API、单位、引用、权限及失败规则 |
| [CAD 内核](cad-kernel.md) | 选型依据、许可来源、几何管线和验收入口 |
| [求解器基线](solver-baseline.md) | 固定版本、两台服务器的实测范围、ARM64 构建约束与复跑入口 |
| [工程图验收矩阵](drawing-acceptance.md) | 已验收图纸范围、回归入口和输出边界 |
| [设计助手技能](../skills/README.md) | 运行时产品设计、DFM/装配评审、工程复核及固定 GitHub 来源/许可 |
| [网页使用手册源码](../frontend/public/manual.html) | 产品随包提供的用户帮助及配图 |

## 工件取回与复现

`.artifacts/` 保存原工作区的本地工件，Git 新检出不含该目录。缺少仍需使用的工件时，按验证记录给出的相对路径从原运行工作区获取脱敏副本，并用已有的源码修订或 SHA 清单核对。涉及正式项目数据的备份与恢复使用 [项目 README 中的独立目录流程](../README.md#本地运行)。

- **P9.5 复杂椭圆样件。** [STEP 审计与隔离读回记录](validation.md#2026-11-25typed-ellipse-step传输审计与隔离读回恢复) 保留原件、冻结候选、当前手工候选、命令与报告路径。[复杂样件构造审计](validation.md#2026-11-25冻结复杂椭圆样件的生产链缺口审计只读) 列出几何输入与样件要求。缺原工件时，依记录重建输入并另记验证修订；现有 [STEP 恢复守卫回归](../backend/tests/test_precise_planar_ellipse_guards.py) 可单独复跑。
- **P8.1 ARM64 部署。** [11 月 18 日的检查记录](archive/validation-p85-readiness-20261118.md#2026-11-18p81p85接续准备) 链接原实测包。下一次挂载与恢复检查从具备授权访问和外部独立数据卷的环境执行，按 [当前接续点](development-plan.md#当前接续点) 核对实际状态。
