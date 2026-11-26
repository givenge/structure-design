# FDM真实模型启动前的原接续 — 2026-11-18

原计划接续原文保留，含注塑附件尚未收尾时的状态；不代表归档时仍未完成。后续真实模型与缺陷见[当前计划](../development-plan.md)和[当前验证](../validation.md)。

## 当前接续点

- **主状态**：用户目标active；103主任务/58完成（P4.1因新发现拔模方向缺陷重开，验收后再勾选）。P9.6已验，P8.5进行中：数值/受控分析前置已验，真实模型CNC代表件及澄清/同版暂停/真实锁拒绝/续聊/工程回读已验；其余四场景与综合基线未收口。P8.1独立卷、P9.5 typed Ellipse与production_validated=false保留，项目未完成。
- **本轮完成**：gpt-6-luna真实受保护HTTP/CAD任务完成60×40×10 CNC块及腔/孔；v1澄清→同版pause/resume→v3几何→用户锁/刃长修改v4/v5→新任务resume v6，真实depth5写入遭parameter_locked拒绝后检查/导出。2个STEP独立读回净体积21287.00888156916mm³、BOM57.474923980236916g；11pass/1not_checked。不是专业加工/强度验收。
- **实际命令与结果**：run_cnc.py run-02 exit0、14实际provider请求/3任务；verify_cnc.py run-02 --receipt .../verifier-receipt-02.json exit0，两STEP/孔槽/材料点/BOMpassed；独立phase-audit-receipt-02.json passed。run-01 matcher漏匹配真实“请告知腔深”，修复后重跑run-02；首版verifier顶层spec等式和phase-audit depth-only假设的原失败均保留，后两项仅重新核验run-02已有工件/回复，未放宽工程公差或重跑模型；[当前验证](validation-p85-final-20261126.md#2026-11-18p85真实模型cnc代表件验收)与[完整包](../../.artifacts/p85-real-model-cnc-20261118/README.md)列确切命令/UTC/SHA/限制。
- **进行中/修改入口**：注塑旧shell内腔沿+Z收窄而direct_pull误报pass，已独立源码[定位](../../.artifacts/p85-real-model-molding-20261118/draft-review.md)，正在按最大外包络/水平壁厚、开口扩大几何修复backend/app/{cad.py,drawing.py}及相关测试。CNC仅新增.artifacts验收runner/verifier/场景，没改产品。FDM[场景](../../.artifacts/p85-real-model-fdm-20261118/scenario.md)/runner已写，尚未跑模型；待CAD源码稳定后执行。
- **运行与环境**：CNC全部隔离API/任务/配置副本/库已清理；没有运行中的真实模型或native solver。子代理正在注塑CAD卡扣/EPS边界修复与独立只读评审；FDM核验器合成自检已通过，尚未跑真实CAD/模型，未部署正式服务。make仍受已记录Xcode许可exit69限制，使用已有Python选择器与sh scripts/test-backend.sh；未接受许可。保留其它未提交改动，没有提交/推送/迁移/上线。
- **尚未完成/下一动作**：先完成注塑正角前侧卡扣连通/EPS轮廓邻域修正；core-03为7passed，references-01为18passed，attachments-01为11passed/4failed，保留原命令/SHA/失败，仅重跑受影响节点并独立评审；必要新模块补CI精确映射；期间不运行依赖变化源码的FDM任务。源码稳定后运行run_fdm.py到新隔离目录并核定向STL/STEP/BOM，再补钣金/注塑/混合机构、真实自动CAD修复与在途人工改版保护。P8.1须基础设施先接入独立卷，核UUID/用途/挂载缺失保护后验证备份/新目录恢复；根卷恢复不能勾选或发布首版。
- **已有证据**：[CNC冻结与收据](../../.artifacts/p85-real-model-cnc-20261118/final-receipt.json)、[受控分析工具原验收](validation-p85-analysis-tools-20261118.md)、[小角度摆/峰值原验收](validation-p85-pendulum-20261118.md)、[CNC实施前接续](development-handoff-before-p85-cnc-20261118.md)。原源码/命令/失败保持原日期，定向通过后不例行全量重验。
