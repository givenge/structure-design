# P8.5分析工具实施前接续

原日期：2026-11-18（Asia/Shanghai）。以下保留数值子阶段完成时的接续；当前状态见[开发计划](../development-plan.md)。

## 原当前接续点

- **主状态**：用户目标 active；103 个主任务/59 完成。P9.6 已验收，P8.5 进行中：小角度摆与峰值收敛数值缺项已补齐，真实模型五场景和综合基线收口尚未完成。P8.1 独立卷仍受外部环境阻塞，P9.5 typed Ellipse 及 `production_validated=false` 保留，整体项目未完成。
- **本轮完成**：冻结500mm/半径5mm/7800kg/m³圆杆、3°初角/+Z无驱动转动副和1s工况，真实Service/Store项目v3完成装配/杆体STEP与完整质量/质心/惯量回读，准备同版1/.5ms生产输入；在已锁定Neoverse-N1/PyChrono10.0.0/Python3.12.16 runtime实际执行当前worker。全部1001/2001采样、关节残差、生产输出schema/roster与两个峰值门通过。合法错误JSON跳过失败报告的缺口已最小修复，并保留旧SHA复现。
- **实际验证**：CAD准备节点1passed/2.48s、仅输出复核节点1passed/3.15s；判据8项首次通过/0.888s，后续只补CLI坏结构1项/3子例/0.187s，不合并为一次9项重验。两真实worker分别exit0/0.352s、0.458s，checker首次exit0；摆角最大归一误差0.2447%/0.1093%，角速度0.0660%/0.0664%；步长减半反向摆角峰变化0.0002359%、全时段角速度峰0.0002735%，均≤2%。CI定向10节点/0.917s及实际workflow命令替身通过，不是GitHub CI或旧42项重跑。原命令、源码/工件SHA、前三CAD fixture失败和原坏结构RED见[数值验收](validation-p85-final-20261126.md#2026-11-18p85小角度摆与峰值数值验收)与[最终收据](../../.artifacts/p85-pendulum-20261118/final-receipt.json)。
- **修改入口**：新增backend/tests/test_p85_pendulum_cad.py、scripts/solvers/{chrono_pendulum_baseline.py,test_pendulum_baseline.py}；scripts/ci_changed_tests.py、scripts/test_ci_changed_tests.py、.github/workflows/ci.yml接齐solver_tests精准目标；冻结工况/求解器基线/计划/验证文档同步。生产CAD与worker/积分器/求解器、已有未提交改动保留，未提交或推送。
- **运行与环境**：本轮测试/求解进程已退出，ARM专用临时目录已在下载原始结果和收据后清理，Podman VM已停止。本机VM可启动，但旧命名solver卷和锁定镜像已不存在；已保留探测失败，不用其旧证据声称当前可用。真实数值使用现有ARM隔离runtime，未改部署服务或模型配置、未读取正式项目库/凭据。make仍受原Xcode许可exit69限制，继续Python定向选择器与隔离后端脚本。
- **尚未完成/下一条可执行动作**：P8.1需外部挂接专用持久卷，随后核UUID/已有用途、持久挂载/缺失保护、备份/迁移/新目录恢复；data/backups/恢复副本仍在/dev/sda1，不能勾选。继续P8.5真实模型闭环：按[只读接续](../../.artifacts/p85-readiness-20261118/model-flow-readiness.md)补齐现有分析方法到受控模型工具与结果读取，接权限/CAS/幂等/持久步骤，再冻结四工艺代表件+混合机构的最短场景，使用新临时库真实验证澄清、修复、人工锁/接管、暂停续做与同版工程下载；人工API分析不能冒充模型自主分析。已有P0–P8子集按原日期/范围汇总，数值一例通过不代替完整首版。
- **历史入口**：[数值实施前原接续](development-handoff-before-p85-pendulum-20261118.md)、[P9.6原日期回滚验收](validation-p96-rollback-20261118.md)、[P9.6最终收据](../../.artifacts/p96-rollback-20261118/final-acceptance-receipt.json)。正式ARM仍按P9.3来源范围引用，未部署本轮P9.6/P8.5代码。
