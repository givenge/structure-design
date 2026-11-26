# 2026-11-18：真实模型CNC实施前接续

以下保留分析工具收尾后的原接续；当时未执行真实模型CNC。当前状态以开发计划为准。

# AI 驱动的通用机械结构平台：开发计划与接续记录

更新日期：2026-11-18（Asia/Shanghai）。状态以本文件和实际验收证据共同为准。

## 当前接续点

- **主状态**：用户目标 active；103 个主任务/59 完成。P9.6 已验收，P8.5 进行中：小角度摆/峰值数值已验；受控模型分析工具前置实现已完成定向验收，真实模型五场景和综合基线仍未收口。P8.1 独立卷、P9.5 typed Ellipse 与 `production_validated=false` 保留，项目未完成。
- **本轮实现**：复用现有Chrono/CalculiX服务、严格请求、注册表和双计算槽，开放 `run_dynamics` / `run_static_analysis` / `get_analysis_result`；分析INSERT与持久工具回执/事件同事务，复查角色、CAS、任务发起人、租约和中断，同step重放不重复调度。结果为≤64KiB有界同版摘要，最多30s内部等待可暂停，同版resume保留原调用/分析ID，人工改版再重规划；启动不清CAD修复状态。首测发现未启动动力学关停类型缺省和失败+过期文案掩盖，已修；独立review补同版暂停与读取错版本/零件拒绝。
- **实际验证**：Store回执23passed/0.45s，后仅新增暂停2节点+既有改版恢复1节点3passed/0.63s。Agent首测1failed/11passed且7 teardown错误，原日志保留；修后只跑8受影响节点+新两类型即时取消10passed/4.41s，另4原合格节点复用。新增同版恢复/等待上限/坏结果4节点首次4passed/5.17s；18个不同Agent/工具节点合格。既有任务重放/改版恢复、动力学真实CAD+替身solver及静力受保护场文件四节点4passed/40.77s；CI新增映射与运行时技能精确集合2节点通过/1.151s。累计25个不同Store节点、18个不同工具/Agent节点及4个既有API/任务节点，共47不同后端节点；不是一次全量运行。全部原命令/源码时点与review修正见[当前验证](validation-p85-final-20261126.md#2026-11-18p85受控模型分析工具前置验收)和[最终收据](../../.artifacts/p85-analysis-tools-20261118/final-receipt.json)。
- **修改入口**：backend/app/{service.py,agent.py,store.py}；新增backend/tests/{test_agent_analysis.py,test_analysis_task_receipts.py}；scripts/{ci_changed_tests.py,test_ci_changed_tests.py}；契约、架构、计划、验证与归档入口同步。保留既有未提交改动；没有提交、推送或部署。
- **运行与环境**：原数值阶段进程/ARM临时目录/VM已清理；本阶段隔离后端定向测试均已退出，无正式服务/模型/native solver任务。本机旧solver卷/镜像不存在，原生数值沿已有ARM隔离runtime证据。make仍受Xcode许可exit69限制，用Python范围选择器和隔离后端脚本；未接受许可，未读取正式项目库或模型凭据。
- **尚未完成/下一条可执行动作**：分析工具与只读review已收尾；下一步按[最短模型流程](../../.artifacts/p85-readiness-20261118/model-flow-readiness.md)冻结最短CNC代表件及安全临时库runner，经真实受保护模型任务澄清/建模/检查/导出并独立读回工程文件，再扩至注塑/钣金/FDM及混合机构自主分析。人工材料/锁与API操作如实记录，不能代替模型自主分析。P8.1需外部挂接专用持久卷并核UUID/挂载/缺失保护/备份迁移新目录恢复；当前data/backups/恢复副本均/dev/sda1，不能勾选或发布首版。
- **已有完成证据**：[摆杆数值完整原验收](validation-p85-pendulum-20261118.md)、[数值最终收据](../../.artifacts/p85-pendulum-20261118/final-receipt.json)、[本轮前原接续](development-handoff-before-p85-analysis-tools-20261118.md)、[P9.6回滚原验收](validation-p96-rollback-20261118.md)。闭合数值不替代完整首版；已接受原源码/命令/失败保持原日期，不全量重验。正式ARM仍沿P9.3已部署来源，本轮代码未部署。
