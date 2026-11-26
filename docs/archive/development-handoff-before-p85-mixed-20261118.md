# AI 驱动的通用机械结构平台：开发计划与接续记录

更新日期：2026-11-18（Asia/Shanghai）。状态以本文件和实际验收证据共同为准。

## 当前接续点

- **主状态**：用户目标active；103主任务/58完成。P4.1正角壳修正已验收并恢复[x]；P4.6因首原子建模缺零件级FDM导出重开，修复/验收前[ ]。P9.6已验；P8.5数值与CNC真实链已验，FDM run-01真实模型完成但工程门失败，其余场景与整体基线未收口。P8.1独立卷、P9.5 typed Ellipse与production_validated=false保留。
- **本轮完成**：shell长宽保持最大包络、内外壁向+Z扩大、水平厚度恒定；盖/孔销/开孔/卡扣/图纸同步，圆角耗尽两条真实API拒绝保版/全工件，微角消费者统一。57不同功能节点已有合格证据，独立源码审阅通过；没有重跑无关全量。新注塑[冻结](../../.artifacts/p85-real-model-molding-20261118/scenario.md)采用topR4/1°、V11336.169022418719mm³，旧错误几何输入原样保留。
- **实际命令与结果**：`sh scripts/test-backend.sh backend/tests/test_shell_pull_direction.py::test_subthreshold_shell_consumers_match_zero_draft_geometry_and_drawing --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-consumers-01 -q`为4passed/7.02s；core-03为7passed/31.50s、references-01为18passed/201.24s、attachments-03为10passed/13.95s；全部前序失败/实际argv/SHA在[完整流水](validation-p85-molding-draft-fix-20261118.md)。FDM真实`run_fdm.py run-01` exit1，7provider请求/v2任务completed，但part_fdm_exports为空，未通过独立工程门。
- **进行中/修改入口**：FDM模型在一个apply_design_changes先设置工艺材料再创建shell，新制造定义在CAD后同步，首版缺part STL/part检查；正在修backend/app/service.py的定义同步顺序及真实API回归。runner已改为先保全整体下载再断言零件导出，并给明确错误。run-01原任务/回复/项目/BOM/失败完整保留，未伪造遗失下载。CNC已验真实澄清/同版暂停/锁拒绝/续聊，未覆盖在途人工改版与CAD修复上限。
- **运行与环境**：FDM run-01任务及隔离API/库/配置副本已结束清理；没有运行中的真实provider或native solver。子代理在FDM服务修正、注塑runner/verifier准备与混合机构只读方案；钣金runner/verifier合成自检通过。make仍受已记录Xcode许可exit69阻塞，使用Python选择器/sh测试脚本，未接受许可。保留其它dirty改动，未提交/推送/部署，正式库未打开。
- **尚未完成/下一动作**：先完成首创建原子batch的同版零件级FDM导出/材料/BOM及失败保护真实API验收，补必要CI映射；源码稳定后以新临时配置run_fdm.py到run-02并独立STL/STEP/BOM核验，再真实注塑与钣金、混合机构、在途人工改版与CAD自动修复。P8.1须外部独立卷，不能用根卷恢复勾选/发布。
- **证据入口**：[注塑CAD最终收据](../../.artifacts/p85-molding-draft-fix-20261118/final-receipt.json)、[独立评审](../../.artifacts/p85-molding-draft-fix-20261118/review.md)、[FDM原失败](../../.artifacts/p85-real-model-fdm-20261118/run-01/runner-receipt.json)、[CNC已验](../../.artifacts/p85-real-model-cnc-20261118/final-receipt.json)、[FDM前原接续](development-handoff-before-p85-fdm-20261118.md)。


原接续快照；状态只代表归档前，后续真实四工艺已验收见[当前计划](../development-plan.md)。
