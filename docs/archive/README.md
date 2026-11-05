# 历史文档归档

整理日期：2026-11-05（Asia/Shanghai）。这些内容保留用于追溯，不再作为日常开发的默认上下文；继续开发见 [现行文档索引](../README.md) 和 [当前计划](../development-plan.md)。归档只搬移原记录并调整相对链接，不把失败改为通过，不更改原验证日期，也不取消未完成任务。

| 归档 | 原位置与内容 |
| --- | --- |
| [开发接续与早期完成日志](development-history.md) | development-plan.md 的历次接续和原第5节详细工作日志；完整任务清单仍在现行计划 |
| [基础平台与工程图逐轮验证](validation-foundation.md) | validation.md 开头至 P7.4 阶段收尾前；含早期平台、CAD、工艺、仿真、逐轮绘图与原先前置的10月29日补记 |
| [工程交付、部署与 P8 验证](validation-delivery.md) | P7.4 收尾、JSON/BOM、部署、CI、可靠性与后续基础功能，至2026-10-30；保留 P8.1 独立卷阻塞 |
| [P9 草图与拓扑阶段验证](validation-p9.md) | 2026-11-02至11-04：草图/草稿恢复、共享来源、Vertex/派生点、约束和参考尺寸、四LINE Prism焊接；loft与当前sweep仍在现行validation.md |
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
- [当前 loft / sweep 验证](../validation.md)

归档内反引号中的代码和 `.artifacts/` 路径仍相对仓库根目录。`.artifacts/` 是忽略的本机证据目录，本次未移动或删除其中的 CAD、PDF、日志和 SHA 清单；新的 checkout 不保证带有这些本机工件。产品手册、设计技能、依赖锁、测试 fixtures 和正式项目数据不属于本次归档范围。
