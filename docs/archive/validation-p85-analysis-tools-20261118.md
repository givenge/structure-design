# 2026-11-18：受控分析工具前置完整验收

原日期、命令、失败和源码范围保留；后续真实模型链见当前验证。

## 2026-11-18：P8.5受控模型分析工具前置验收

已完成真实模型闭环所缺的受控分析前置功能；P8.5仍[ ]，主任务59/103，目标active。工具 `run_dynamics` / `run_static_analysis` 复用原严格请求、同版CAD/材料准备器、analysis_runs、worker与双计算槽；`get_analysis_result`仅读取同项目/类型有界摘要。分析INSERT与task_steps提交回执/事件同事务复查成员/发起人/CAS/有效租约/中断，重放原step沿原run而不重新调度；无DB迁移、solver或队列替换。

模型必须先完成当前设计六项读取及list_assembly；启动不清除CAD修复状态。读内部最多等待30s并保存waiting_for_analysis检查点，内部轮询不额外记工具审计/模型预算、不占solver槽；同版暂停恢复保留原conversation/pending call/attempt与run_id，人工改版或无可信同版checkpoint则按原行为重新规划。来源版本或静力目标实例不一致的已存结果明确拒绝；收尾刷新实际status/stale，失败与过期同时报告。摘要≤64KiB，动态完整samples仍保留在原分析记录，模型只读采样数量/实际时间范围与最多20项/类轨迹对（原数量保留）；静力快照连接最多20项/原数量，结果诊断最多20项/每1000字，过大明确拒绝而不伪造结果。

| 定向验证 | 实际命令/结果与来源 |
| --- | --- |
| 原子回执/角色/CAS/租约/SQLite拒写回滚/重启不重算 | `sh scripts/test-backend.sh backend/tests/test_analysis_task_receipts.py -q --tb=short`，首次23passed/0.45s；[原收据](../../.artifacts/p85-analysis-tools-20261118/store/receipt.json)。 |
| 同版与人工改版resume | 仅同文件`::test_analysis_pause_resume_preserves_only_current_version_checkpoint`的same_revision/manual_revision两节点与`backend/tests/test_tasks.py::test_paused_task_requeues_from_latest_project_revision`，3passed/0.63s；[精确argv](../../.artifacts/p85-analysis-tools-20261118/store/resume-receipt.json)。先由AI把v1提交为v2再存checkpoint，证明判断未错用task初始来源。原23未重复。 |
| 新工具/Agent初验与最小修复 | `sh scripts/test-backend.sh backend/tests/test_agent_analysis.py -q --tb=short`原1failed/11passed/7 teardown errors，6.30s；[原日志/9源SHA](../../.artifacts/p85-analysis-tools-20261118/agent/initial-pytest-receipt.json)。关停尚未启动动力学时Store省略缺省analysis_type导致KeyError；读缓存failed+stale被过期分支掩盖。修共享缺省类型、静力即时取消fallback和同时状态提示后，仅8受影响节点+新两类型即时取消10passed/4.41s；[原精确argv](../../.artifacts/p85-analysis-tools-20261118/agent/fixed-targeted-pytest-receipt.json)。四原无teardown错误合格节点复用。 |
| review补同版resume/有界等待/坏结果 | 仅新3函数/4参数化节点首次4passed/5.17s；[命令/源码](../../.artifacts/p85-analysis-tools-20261118/agent/pause-deadline-identity-pytest-receipt.json)。实际Store.pause/resume/claim后同run继续且submit与逻辑get均一次；缩短deadline执行真实内部轮询后running明确、单audit/预算；实际DB完成记录中的动态错版+同错版trajectory、静力错instance被helper及tools API以invalid_analysis_result/500拒绝。原14合格节点未重跑。 |
| 既有受影响API/任务边界 | `sh scripts/test-backend.sh backend/tests/test_tasks.py::test_restart_replays_persisted_model_tool_call_without_duplicate_commit backend/tests/test_tasks.py::test_paused_task_requeues_from_latest_project_revision backend/tests/test_dynamics.py::test_version_bound_analysis_api_persists_real_cad_inputs_and_results backend/tests/test_static_analysis.py::test_static_analysis_api_persists_solver_result_and_protected_field -q --tb=short`，4passed/40.77s；[完整收据](../../.artifacts/p85-analysis-tools-20261118/root/integration-01.json)。动力节点实际CAD/轨迹重建，Chrono结果替身；静力节点为合成几何与CalculiX结果/场文件，不能称真实数值验收。只有resume旧节点因后续Store行为变化重验，其他三节点复用原源码范围。 |
| 精准CI映射 | 新模块纳入agent/service/store的明确backend边界，两个新test路径只选自己；`python3 -m unittest scripts.test_ci_changed_tests.ChangedTestSelection.test_model_analysis_tools_keep_explicit_backend_boundaries scripts.test_ci_changed_tests.ChangedTestSelection.test_runtime_skill_change_runs_agent_regression -v`，2passed/1.151s。[原tool-output收据](../../.artifacts/p85-analysis-tools-20261118/root/selector-01.json)为原输出转录，无重复运行；未跑GitHub CI/旧全组。 |

共47个不同后端节点有合格证据：25 Store、18工具/Agent、4既有边界；各源码时点与命令独立保存，不合并成一次47节点或全量运行。独立[review](../../.artifacts/p85-analysis-tools-20261118/review.md)记录纯暂停清conversation导致run身份丢失、持久结果读取来源/实例缺口；[修正只读复核](../../.artifacts/p85-analysis-tools-20261118/review-resolution.json)确认最小修正，无额外必须修改项。原失败未删除或改日期；既有Starlette testclient依赖弃用warning保持，未为本任务换依赖。

数值子阶段已收尾原文归入[摆杆归档](validation-p85-pendulum-20261118.md)，原接续归入[分析工具实施前交接](development-handoff-before-p85-analysis-tools-20261118.md)，索引保留入口。本轮全部隔离测试/验证服务已退出，未读取正式项目库/凭据，未发真实模型或native solver请求，未部署/迁移/提交/推送；定向通过后停止，不重跑数值/旧矩阵或前端/browser。make许可exit69仍未解除。

下一条可执行动作：沿[模型流程定位](../../.artifacts/p85-readiness-20261118/model-flow-readiness.md)和[分析接入原方案](../../.artifacts/p85-model-analysis-next-20261118/README.md)冻结最短CNC代表件及临时库runner；在import app.main前设置新临时DESIGN_DATA_DIR，再显式create_app(data_dir=...)，安全配置实际provider/model，经受保护HTTP持久任务验证真实澄清/建模/检查/工程下载与独立读回，然后扩四工艺和混合机构真实自主分析。方案中的“未实现”描述是原只读时点；当前工具如上已定向验收。实际模型五场景、P0–P8总基线和P8.1专用独立卷仍待收口，production_validated=false。
