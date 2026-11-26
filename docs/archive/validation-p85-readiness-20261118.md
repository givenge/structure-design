# P8.1/P8.5接续准备原记录

原日期：2026-11-18。以下为P9.6收尾后、P8.5真实数值执行前的原文；P8.1独立卷检查仍为其原日期证据，后续数值验收不改写此准备阶段。

## 2026-11-18：P8.1/P8.5接续准备

P8.1新只读检查确认ARM SSH/HTTPS/runtime可用，当前data/backups/runtime仍在/dev/sda1，独立持久卷未提供；本轮P9.6尚未部署到该服务器，production_validated=false。[当前环境命令与结果](../../.artifacts/p81-readiness-20261118/README.md)与原2026-10-28证据分别保留，根卷备份不能替代独立卷验收。

P8.5已[冻结小角度圆杆物理摆及峰值判据](../p85-dynamics-acceptance.md)：500×Ø10mm、3°初角、1s、1/0.5ms，全部采样角度/速度对照以及反向摆角/角速度峰值≤2%。仅解析常数与2000步预算核对，尚未运行真实CAD/Chrono或完整模型闭环；下一步核实际隔离runtime并新增复用生产worker的定向算例，不补跑已有大矩阵。

小角度定义的[独立只读审核](../../.artifacts/p85-dynamics-definition-review-20261118/README.md)已核7解析常数、SI换算、峰窗口、1000/2000步与相对初态四元数，脚本exit0；只为工况自检，不计真实求解通过。真实模型链的[接续定位](../../.artifacts/p85-readiness-20261118/model-flow-readiness.md)记录隔离库、受保护任务/事件、澄清/修复、锁与暂停续做及同版工程下载入口；模型当前没有动力/静力启动工具，人工材料/API分析不能伪称模型自主分析。接续发现contract旧8轮说明与现有MAX_AGENT_TURNS=MAX_TOOL_CALLS=16不一致，已只修正文档为16/16，未改变预算行为或重复测试。
