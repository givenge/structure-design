# P8.5圆杆物理摆实施前接续

原日期：2026-11-18。下列原文为P9.6收尾及P8.5工况冻结时的接续；后续真实求解见当前计划/validation。

## 当前接续点

- **主状态**：用户目标 active；103 个主任务/59 完成。P9.6 命名参数、直接跨尺寸、抑制/恢复、历史插入/重排及回滚位置均已验收，本项已勾选。接续 P8.1/P8.5；P9.5 typed Ellipse 及 `production_validated=false` 保留，整体项目尚未完成。
- **本轮完成**：同一 Project 的 before-ID 回滚游标、有效前缀、默认游标前插入、锚点重排/删除、休眠作者/实例配置与同版来源保护；JSON 外部 Datum 来源记录并经真实恢复重新签名。CAD、Store、图纸/BOM/分析及前端草稿共用当前边界；空几何回滚状态已补齐正确提示。
- **实际验证**：50 个不同后端节点（33 新/17 相关旧节点）分段合格；13 组完整 HTTP STEP 双向材料差为 0，另 1 组持久任务服务集成比较单独记录。前端 13 文件累计 431 条合格证据；完整 browser04 1passed/59.9s、最终 empty02 1passed/8.0s、build07 exit0/Vite1.69s；5 份浏览器下载 STEP 双向材料差为 0，5 页 PDF 已逐页检查。`python3 -m unittest scripts.test_ci_changed_tests -q` 42passed/3.856s；最终 Python 范围选择器及 `git diff --check` 通过。原命令、失败、日期、源码/工件 SHA 见[回滚验收](validation-p96-rollback-20261118.md#2026-11-18p96回滚位置验收)和[最终收据](../../.artifacts/p96-rollback-20261118/final-acceptance-receipt.json)，不是一次合并全量运行。
- **修改入口**：backend/app/{domain,service,cad,store,agent,drawing,sketch_projection,rules,bom,dynamics,static_analysis}.py；test_feature_rollback_{contract,api,cad,boundaries}.py；frontend/src/{schema,App,draftHistory,compare,Viewport}、关联 fixtures/测试、e2e/feature-rollback.pw.ts；CI 映射和契约已同步。现有参数/抑制/历史的未提交修改全部保留，未提交或推送。
- **运行与环境**：P9.6 的 pytest、Playwright 与 API/UI 服务均已退出，8000/5173 无监听。未访问真实本机项目库或模型凭据，未部署、迁移或运行真实 solver；make 仍受 Xcode 许可 exit69 限制，使用 Python 选择器和隔离后端脚本。P8.1 新只读核对确认 ARM SSH/HTTPS 与 runtime 可用，但 data/backups/runtime 均在 `/dev/sda1`，独立卷仍缺；远端尚未部署本轮 P9.6。
- **尚未完成/下一条可执行动作**：P8.1 需为 ARM 提供独立持久卷，按备份、迁移、权限与新目录恢复逐项实测；当前不将根卷恢复冒充独立卷验收。继续可独立推进的 P8.5：已[冻结小角度摆与峰值判据](../p85-dynamics-acceptance.md)，下一步核对实际命名卷/镜像/runtime，复用生产 worker 新增定向圆杆物理摆算例、独立误差自检，再执行真实同版 CAD/STEP/Chrono。真实模型四工艺/混合机构闭环仍待验；不重复已有大矩阵。
- **历史入口**：[回滚实施前接续](development-handoff-before-p96-rollback-20261118.md)、[历史插入/重排原验收](validation-p96-history-order-20261118.md)、[回滚完整验收](validation-p96-rollback-20261118.md)。原日期失败和工件保持，正式 ARM 来源范围仍按 P9.3 已验收证据引用。
