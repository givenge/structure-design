# P9.6历史插入与重排原验收

归档日期：2026-11-18。保留原日期、失败、命令与工件；当前状态见[开发计划](../development-plan.md)。

## 2026-11-18：P9.6历史插入与重排子阶段验收

本次沿11月13日预研实施，特征插入/重排已完成真实CAD/API/UI验收；回滚位置尚未实现，P9.6整项仍`[ ]`。不重跑此前抑制的大矩阵，不把其11月13日证据改成今日实跑。

- `create_feature.before_feature_id`与`set_feature_order.feature_ids`沿单项/原子批次入口提交；完整排列含被抑制项，显式及所用隐式几何来源先后校验、最终批次复核、AI参数锁、CAS与幂等保护齐全。ID/created_at/配置保持，从首个变化位置重算整个后缀。尺寸表达式继续预求值，后续特征输入尺寸可以驱动前面的根体，不添加历史先后规则。
- CAD改为每轮第一个ready特征，删除圆角/倒角静默前置。首个负例命令误写`tests/`路径exit4（0测试）保留；正确原实现3failed/16.61s复现孔后圆角/倒角及ready批次错误。实现后首组8passed/127.27s，最终API4passed/120.88s。14个既有定向边界初12passed/2failed/118.79s，原两失败保留；独立读取最终enclosure STEP并做all-edge .25 fillet/chamfer均`Standard_Failure/BRep_API: command not done`，旧测试确实依赖静默前置。测试改为显式插到boss-1之前，同时保留末尾追加失败/版本/STEP保护，和新增Datum节点联合3passed/110.46s。最终22个相关节点各有合格证据，没有把旧失败日志改成通过。完整[实际命令](../../.artifacts/p96-history-order-20261118/backend-commands.json)与[后端收据](../../.artifacts/p96-history-order-20261118/backend-final-receipt.json)包含每段cwd/exit/时长、当前源码SHA与材料工件。
- 真实API覆盖插入/重排、重复键重放、非法排列/锚点/来源顺序、版本冲突、抑制配置/AI锁、JSON导入/再编辑、历史恢复、selected-edge失效及失败保版。16组STEP对独立CQ链双向材料差均0（各自门槛保留，汇总≤1e-6mm³）。真实口袋底面Datum在合法重排v6→v7保持source key/frame；把其草图消费者移到口袋前由当前阶段唯一恢复检查明确`missing_sketch_datum`，当前v7、历史v6与STEP SHA保持，见[实际来源上下文](../../.artifacts/p96-history-order-20261118/datum/source-frame-context.json)。没有按旧frame或最近面伪装恢复。
- 前端顺序弹窗上移/下移、暂存与树中草稿顺序、创建时插入位置、版本差异展示沿现有组件；权限/任务/冲突统一复用draftActionsDisabled。`npm run test -- src/store.draft.test.ts src/schema.test.ts`2files/94passed/550ms；`python3 -m unittest scripts.test_ci_changed_tests -q`41passed/3.924s，CI新增两后端模块与单browser映射。`make test-plan FILES='docs/development-plan.md docs/validation.md'`仍因Xcode许可exit69，已用Python选择器查看本任务文件范围；[root实际摘要](../../.artifacts/p96-history-order-20261118/root-validation-receipt.json)明确不是伪造完整日志。[最终选择范围](../../.artifacts/p96-history-order-20261118/test-plan-final.json)仅列本任务文件；执行使用上述必要节点，未运行全量。最终`npm --prefix frontend run build`exit0、Vite1.60s，见[日志](../../.artifacts/p96-history-order-20261118/build-current.log)，既有vendor注释/chunk警告不影响成功。
- 单browser第1–5轮均为新测试定位器/断言假设失败，原log/trace与局部材料证据保留，不冒称通过：同名添加按钮、select完整label、树中实例同名，以及错误期待machine code而产品实际显示中文原因/diagnostics。第6轮完整`1passed/44.9s`（场景40.0s），9个runtime入口源码开闭SHA一致。创建前插倒角→保存v3；草稿重排→撤销/重做/刷新→Escape焦点返回→保存v4；非法孔置根前422保snapshot/草稿→放弃→下载旧有效STEP。三份下载独立材料差均0；倒角→孔7719.339254379473mm³，孔→倒角7715.935862338017mm³，相差3.403392041458mm³，孔口锥面0→2。三张最终1280×720截图逐张检查，按钮8px间距、弹窗完整、失败原因/来源路径可读。见[browser收据](../../.artifacts/p96-history-order-20261118/browser-acceptance-receipt.json)、[QA与原失败](../../.artifacts/p96-history-order-20261118/browser-qa.md)。

契约、架构、前端入口、CI调用者与测试同步；修改前已有抑制/参数记录已归档，源码与验收最终闭合见[整合收据](../../.artifacts/p96-history-order-20261118/final-acceptance-receipt.json)。所有本次CAD/pytest/browser/build流水和隔离服务已退出；未访问真实项目库/模型凭据、部署、迁移或运行真实solver。正式ARM仍P9.3，P8.1/P8.5及typed Ellipse各自未完成。

下一动作是[回滚位置只读方案](../../.artifacts/p96-history-order-20261118/rollback-next-step.md)：单稳定before-ID锚点、有效前缀与必须报告草图集合，以及休眠Datum/实例配置保护；先同步domain/service/CAD/Store的有效边界，再联验图纸/分析/前端。该方案尚未接入产品，capability.rollback_position=false。
