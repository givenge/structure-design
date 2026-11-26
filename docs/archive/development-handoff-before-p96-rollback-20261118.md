# P9.6回滚位置实施前接续原文

归档日期：2026-11-18。保留原状态、命令与失败；当前状态见[开发计划](../development-plan.md)。

## 当前接续点

- **主状态**：用户目标active，继续P9.6；103个主任务/58完成，整项仍`[ ]`。命名参数/直接跨尺寸、特征抑制/恢复、历史插入/重排三个子阶段已验收；回滚位置仍未实现。P9.5 typed Ellipse、P8.1/P8.5各自未完成，production_validated=false。
- **本次已完成**：接续前只读核账11月13抑制最终收据，核账时源码/工件SHA一致（没有重跑）；完成历史插入/重排CAD/API/UI/STEP验收。create_feature.before_feature_id与set_feature_order完整排列沿既有CAS/原子批次，保全部创建身份/配置与锁；CAD按逐个ready优先顺序执行，圆角/倒角不再静默前置，首个变动起整个后缀重建。来源未生成/缺失/歧义明确失败，真实口袋底面Datum消费者提前时保版本/文件。尺寸输入表达式仍预求值。
- **实际验证**：本次后端22相关节点有最终合格证据，16组STEP对独立CQ链双向材料差0；前端定向94passed/550ms，selector41passed/3.924s，最终build exit0/Vite1.60s，单browser最终1passed/44.9s、3下载STEP材料差0且3截图检查通过。实际完整后端命令/原失败见[收据](../../.artifacts/p96-history-order-20261118/backend-commands.json)，root/browser命令与最终SHA见[本次验证](validation-p96-rollback-20261118.md#2026-11-18p96历史插入与重排子阶段验收)。没有全量重验。`make test-plan FILES='docs/development-plan.md docs/validation.md'`仍Xcode许可exit69，Python选择器/既有测试脚本可用。
- **问题已处理**：原实现3个真实顺序反例RED；旧模板2项测试依赖圆角/倒角静默前置，独立最终STEP操作同样失败，现改显式插入并保末尾追加失败回滚验收。browser原5轮定位器/错误断言失败保留，终轮完整通过。原日期失败和命令不覆盖为新成功。
- **修改入口**：本次backend/app/{service,cad,agent}.py；新增test_feature_history_order.py/test_feature_history_order_api.py及test_sketch_features.py定向修正；frontend/src/{App,draftHistory,compare,styles}及store.draft/schema测试；e2e/feature-history-order.pw.ts、CI映射、契约/架构/前端入口。此前参数/抑制改动保留，工作区仍未提交/推送，正式ARM服务保持P9.3。
- **环境与运行**：本次pytest/CAD/browser/build和隔离测试服务均已退出，无运行中流水；工件在.artifacts/p96-history-order-20261118。未访问真实项目库/凭据、部署、迁移或真实solver。Xcode许可解除需人工阅读并接受条款，不阻挡当前既有脚本开发。
- **下一条可执行动作**：按[回滚位置只读方案](../../.artifacts/p96-history-order-20261118/rollback-next-step.md)新增Project.rollback_before_feature_id与set_rollback_position，先统一有效前缀/必须报告草图集合并保护休眠来源/实例配置，再同步CAD/Store/图纸/分析/前端；用本轮块体/孔/倒角与口袋Datum样件验游标前插入、推进恢复及失败保版。单纯裁剪CAD或改suppressed不能完成此项；完整验收前保持P9.6 `[ ]`和rollback_position=false。
- **基线入口**：P9.3最终ARM见[原日期归档](validation-p93-final-deployment-20261112.md)；P9.6参数/跨尺寸见[原日期归档](validation-p96-parameters-cross-dimensions-20261113.md)，抑制收尾见[原日期归档](validation-p96-suppression-20261113.md)，旧接续全文见[本次归档](development-handoff-before-p96-history-20261118.md)。
