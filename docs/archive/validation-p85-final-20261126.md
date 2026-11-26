# P8.5 首版综合验收历史

2026-11-26（Asia/Shanghai）按用户决定取消 P8.5，解除首版和整合发布对该项的依赖。保留已验收的小角度摆、四工艺代表件和分析工具前置证据。原混合 run-01 失败，run-02 未启动，整项未验收。发布与剩余任务见 [现行开发计划](../development-plan.md)。

以下保留原日期、原失败、命令和证据。原记录中的配置恢复、重新冻结、真实派发和验收要求均属历史。

取消前的 2026-11-26 只读复核中，run-02 冻结清单的 22 个源码 SHA 有 4 个与当时的工作区不一致。未修改原冻结清单，也未启动该任务。

历史工件可分别从 [接管修复收据](../../.artifacts/p85-inflight-takeover-fix-20261118/final-receipt.json)、[接管独立审阅](../../.artifacts/p85-inflight-takeover-fix-20261118/review-receipt.json)、[混合 run-01 失败回执](../../.artifacts/p85-real-model-mixed-20261118/run-01/runner-receipt.json) 和 [run-02 原冻结说明](../../.artifacts/p85-real-model-mixed-20261124/README.md) 追溯。

## 取消前的任务条目

**P8.5 首版综合验收收口**（补足现有统一门槛，进行中：摆与峰值数值、四工艺真实模型链已验，混合/接管/CAD修复未验）：按第4节逐项登记来源修订、样件、命令、结果、运行环境与未覆盖范围；已有 P0–P8 子集证据可复用，但不能用不同范围的成功替代缺项。重点补齐真实模型完成注塑/CNC/钣金/FDM代表件及混合机构的需求→建模→检查/分析→导出链，覆盖澄清、自动修复、人工锁定/接管和暂停/续聊/续做；另补小角度摆解析误差≤2%及步长减半响应峰值变化≤2%，先冻结工况、时长、对照量和误差口径。所有结果与几何/工况同版，失败/未知保持如实状态。功能与数值验收可在 P8.1 阻塞时独立推进；最终首版发布必须 P8.1、P8.5 均通过，不能仅补独立卷即发布。两台服务器的结果按各自实际测试范围引用，不要求无依据地撤销或重跑已有验收。 2026-11-18 已按[冻结工况](../p85-dynamics-acceptance.md)完成真实Service/Store→CAD/STEP→同版ARM Chrono数值子阶段：摆角/角速度完整曲线误差与两个峰值收敛均≤2%，见[原日期验收](#2026-11-18p85小角度摆与峰值数值验收)。只补本数值缺项，真实模型五场景及第4节整体基线仍待收口，不勾选整项。2026-11-18后续已补受控分析启动/摘要读取及持久回执/暂停恢复，47不同后端节点合格，仅前置功能验收，见[原命令与范围](#2026-11-18p85受控模型分析工具前置验收)；未发真实模型或solver请求，不替代五场景。 后续四工艺已按[原模型/工程验收](validation-p85-real-model-four-processes-20261118.md)齐备：CNC、FDM run-02、注塑/钣金run-01各自同版STEP/STL/DXF/BOM和真实tool链通过；专业制造保持未知。2026-11-19真实混合run-01退出exit1：CNC自由形挤出不受当前stock-based加工契约支持，滑块材料用了`fdm-pla` ID而非目录grade，导致材料快照缺失并使Chrono拒绝启动。2026-11-24已在[新冻结包](../../.artifacts/p85-real-model-mixed-20261124/README.md)将场景收敛到stock+顶面盲孔与FDM圆柱滑块，合成独立验收通过；当前因本机provider配置缺失未dispatch。混合两档分析、在途人工改版与真实CAD自动修复全链及统一基线汇总仍未完成，不勾选P8.5。

## 原统一验收门槛

P8.5 负责本表最终汇总。每行必须关联实际证据及适用范围；历史通过子集保留，尚缺部分有明确未完成条目。数值/流程验收可并行，P8.1 仍是部署发布的独立门槛。

| 方向 | 通过条件 | 验收归属与当前范围 |
|---|---|---|
| AI闭环 | 真实模型做四工艺代表件及一个混合机构；含澄清、修复、人工锁定、续聊/续做与导出 | P3.1–P3.5已有子集；P3.4真实端点/二次修改与后续单三通不覆盖全链，P8.5四工艺代表件已验，混合/接管/真实CAD修复仍待验。测试程序编排的综合工程不替代模型闭环。 |
| CAD | 数据库结构升级、项目备份/新目录恢复、批量回滚、增量重算；STEP实体/体积/边界回读、STL闭合、DXF单位/图层/轮廓 | P0.3/P0.4、P1.3、P2、P7.5已有对应样件；P8.5汇总同版交付。升级不新增旧设计JSON兼容要求。 |
| 工艺 | 非法组合、倒扣风险、刀具不可达、展开重叠、打印超包络/薄壁可定位；未知不标通过 | P4各工艺与P8.4已有受限样件；P8.5按实际支持边界汇总，不把几何/流程通过当作制造合格。 |
| 动力 | F=ma、tau=I*alpha基础响应误差≤1%；小角度摆等≤2%；时间步减半峰值变化≤2% | P0.6/P5.4的自由体、闭环末位姿与约束子集保留；P8.5于2026-11-18补齐冻结圆杆小角度摆/角速度全曲线与两项峰值减半收敛，工况与证据见[p85数值验收](#2026-11-18p85小角度摆与峰值数值验收)，不外推任意机构。 |
| 静力 | 拉杆应力/伸长误差≤1%，悬臂位移≤3%；三级网格末两级位移变化≤2%、非奇异应力≤5%，反力平衡误差≤1% | P6.4已有拉杆/悬臂样例，P8.5引用其材料、边界、网格及求解器版本，不外推任意复杂零件。 |
| 衔接 | 偏心载荷的坐标/单位/力矩守恒，动力快照与直接等效静载结果一致 | P6.3/P6.4已有同版快照样件，P8.5核对来源关联与有效范围。 |
| 一致性 | 过期候选、人工与AI竞争、重复请求、提交前后崩溃不能覆盖新版本或重复修改 | P1.3/P1.4/P1.6、P7.1等已有回归；P8.5补齐真实模型人工接管链并汇总其余证据。 |
| 团队 | 所有项目资源隔离；五任务按资源排队；取消/超时/重启正确恢复且互不污染 | P1.5/P8.2/P8.4证据按两台服务器实际范围保留；ARM独立卷仍归P8.1，P8.5不得仅凭另一台的容量数值作部署承诺。 |


## 2026-11-18：P8.1/P8.5接续准备

已收尾的工况冻结/常数自检/模型链定位原文见[原日期准备档案](validation-p85-readiness-20261118.md)。ARM SSH/HTTPS/runtime的[新只读检查](../../.artifacts/p81-readiness-20261118/README.md)保留当前接续所需证据：data/backups/恢复副本均在/dev/sda1，独立卷未提供，production_validated=false。P8.5真实模型的[接续入口](../../.artifacts/p85-readiness-20261118/model-flow-readiness.md)仍适用；实际数值结果见下一节，初始冻结不充作真实求解。

## 2026-11-18：P8.5小角度摆与峰值数值验收

数值子阶段已验收，原真实CAD/ARM Chrono、8+1判据、CI定向命令和失败完整保留在[原日期归档](validation-p85-pendulum-20261118.md)。最大摆角/角速度归一误差≤0.2447%，两峰值步长减半变化≤0.0002735%；全部1001/2001采样与生产输出检查通过。[最终收据](../../.artifacts/p85-pendulum-20261118/final-receipt.json)含文档收尾：248本地链接/49锚点合格，两个归档EOF空行的原diff失败及修复均保留。

该数值验收仍是P8.5综合收口的独立子集；未重跑已经合格的CAD、solver或判据。下一分析工具阶段复用现有Service/Store/worker，不将其模拟回归当真实模型五场景。

## 2026-11-18：P8.5受控模型分析工具前置验收

受控分析工具前置已收尾，47个不同后端节点及全部原失败/修正/源码时点见[原日期完整归档](validation-p85-analysis-tools-20261118.md)和[原最终收据](../../.artifacts/p85-analysis-tools-20261118/final-receipt.json)。内部同版等待/暂停、分析启动回执与角色/CAS仍是下一混合机构任务的前置；这些模拟回归不替代真实模型/求解器。

## 2026-11-18：P8.5真实模型CNC代表件验收

CNC受限代表件已验：真实澄清/暂停恢复/锁拒绝/人工改tool_length/续聊/同版STEP和BOM。完整原命令、失败、版本和独立工程回读见[四工艺原记录](validation-p85-real-model-four-processes-20261118.md#2026-11-18p85真实模型cnc代表件验收)。其在途接管与CAD修复未覆盖，留待混合链补齐。

## 2026-11-18：P8.5真实注塑与钣金代表件验收

注塑run-01为11provider/v3，原STEP正Z扩口、1°/水平2mm壁、R4和多截面通过，V11336.169022419745mm³/BOM11.789615783315483g；独立[工程/任务收据](../../.artifacts/p85-real-model-molding-20261118/run-01/verifier-receipt-01.json)passed。钣金run-01为7provider/v3，原STEP15面/16材料点、毫米DXF净面积/BA和BOM通过；[工程](../../.artifacts/p85-real-model-sheet-20261118/run-01/verifier-receipt-02.json)/[独立任务审计](../../.artifacts/p85-real-model-sheet-20261118/run-01/independent-audit-02.json)passed。K=0.4合成资料只验展开管线，专业制造/成形保持未知；verifier可选reason和audit null读取原失败保留。实际命令、日期、SHA和公差见[四工艺归档](validation-p85-real-model-four-processes-20261118.md)。

## 2026-11-18：混合机构与在途接管接续准备

已冻结CNC U导轨+FDM滑块/被动prismatic、两档Chrono及接管/修复场景：[scenario](../../.artifacts/p85-real-model-mixed-20261118/scenario-frozen.json)、[phase plan](../../.artifacts/p85-real-model-mixed-20261118/phase-plan.json)。专用transport用现有run_chrono/当前solver worker，26合成selfcheck通过，唯一.01s native smoke返回11采样并退出清理；[收据](../../.artifacts/p85-real-model-mixed-20261118/final-transport-receipt.json)不算混合真实模型或新增数值验收，也没新增远端取消实跑。

当前running pause只设flag，模型等待时人工save可能project_busy；正在最小修Store等待窗口即时paused与旧worker隔离，CAD阶段仍按checkpoint停止。此时没有provider/native在跑；runner与独立verifier准备中，必须按修复后产品SHA重冻再dispatch。新boolean split首生成修订的part FDM出口仍未覆盖，独立记录不隐藏。P8.5整体、P8.1独立卷、P9.5 typed Ellipse仍未完成。

## 2026-11-18：用户暂停交接

用户明确暂停后，停止开发并中断三个子代理；四工艺合格证据已同步计划并归档，P4.6恢复[x]，103项/59完成。混合真实provider验收未启动，Store接管候选及mixed verifier尚未收尾，不计通过。现有dirty修改与原失败原样保留；恢复须先核当前草稿和owned运行句柄再继续，不能直接dispatch。未提交、推送或部署。


## 2026-11-19：P8.5模型等待即时接管前置验收

用户恢复开发后核对实际草稿与运行状态。Store在waiting_for_model、无running task_steps且无pending cancel时立即paused并撤销租约，保留conversation/pending calls/attempt；每次Service claim使用独立owner，旧heartbeat/step/finish/save不能覆盖queued或新租约任务。已有cancel保持优先；CAD/analysis仍按请求flag→安全检查点与提交CAS停止。契约与架构已同步。单Service仍等旧远端请求返回后处理恢复队列，不声称暂停会取消provider。

candidate01的`sh scripts/test-backend.sh backend/tests/test_tasks.py --basetemp .artifacts/p85-inflight-takeover-fix-20261118/pytest-after-01 -q`为15passed/5.30s（墙钟5.972785s）。独立审阅发现pending cancel会被即时pause降级，candidate02增加guard与专用测试；只验新分支、HTTP True接管、附件生命周期、analysis等待暂停/取消/同版读取、analysis receipt中断，after-02为8passed/4.71s（墙钟5.390608s）。两批共22不同节点；candidate01合格记录保持其原SHA，不冒称最终源码全部重跑。精确argv/UTC/起止SHA、selector与原11月18日before-01的1failed/4.54s见[修复交接](../../.artifacts/p85-inflight-takeover-fix-20261118/HANDOFF.md)、[after-02](../../.artifacts/p85-inflight-takeover-fix-20261118/after-02.json)与[独立review](../../.artifacts/p85-inflight-takeover-fix-20261118/review-receipt.json)。这些实际HTTP/SQLite/版本与工件保护测试使用fake provider/CAD，P8.5真实混合仍未验。

混合verifier的04合成自检exit0/4.760301s、68负向门，audit02为13正向/20负向；GK flags首失败及各轮源码/命令保持，见[verifier接续](../../.artifacts/p85-real-model-mixed-20261118/VERIFIER-HANDOFF.md)。本轮不重跑已合格自检。runner真实D读取从持久run_dynamics回执run_id取完整GET详情；列表仅摘要。H将观测旧claim实际释放后才保存旧回复快照与resume，失败必须cancel/结算旧请求后换phase，API收集失败保留可读任务/SQL/原字节。新增分支与仅两档analysis/transport精确名单仍在定向合成检查；此时没有真实provider/native/验收服务，不能按脚本完成勾选P8.5。make许可exit69与P8.1独立卷缺口保持，Navop本轮transport closed，未打开正式库、提交或部署。

## 2026-11-19：混合真实链启动前冻结

必要增量analysis/transport名单门2正向/4负向exit0/0.076993s，拒绝D额外wrong-dt、E第三次、R1分析与多余transport UUID；原68/33矩阵未重跑，见[准备收据02](../../.artifacts/p85-real-model-mixed-20261118/final-verifier-preparation-receipt-02.json)。runner新增lifecycle10组exit0/0.070402s、collector20 checks exit0，覆盖旧claim真正退出、H成功/超时门、abort结算/超时/错误禁止后续派发、D持久回执ID和API失败的SQL/原工件保留；首两lifecycle合成夹具漏exec的失败保留，未改产品或场景，见[lifecycle最终](../../.artifacts/p85-real-model-mixed-20261118/runner-lifecycle-final-review-01.json)、[collector](../../.artifacts/p85-real-model-mixed-20261118/runner-collection-selfcheck-01/receipt.json)。这些检查无app/provider/CAD/solver调用。

7个本轮文档301个本地链接存在，git diff --check通过；`python3 scripts/ci_changed_tests.py --files docs/development-plan.md docs/validation.md docs/contract.md docs/architecture.md docs/README.md docs/archive/README.md docs/archive/development-handoff-before-p85-mixed-live-20261119.md`不选择代码测试。原11月18日暂停顶部已归档并保原相对链接。[本地路径检查](../../.artifacts/p85-inflight-takeover-fix-20261118/documentation-check-01.json)只验证存在，不冒称重验旧工程。

配置通过既有SSH路径安全复制到0700临时目录/0600普通文件；只记录公开model/temperature/配置存在信息，未打开正式SQLite。新[run-01命令](../../.artifacts/p85-real-model-mixed-20261118/run-01/runner-command-01.json)按最终源码/场景[freeze](../../.artifacts/p85-real-model-mixed-20261118/run-01/launch-freeze.json)启动真实provider；此时仍在A-rail，没有完成工程或P8.5通过证据。运行结束必须保留原失败并追加实际结果，再阶段audit/独立verify，不能按exit0替代验收。

## 2026-11-24：P8.5混合机构run-02准备与run-01审计

本轮复核真实混合机构run-01并准备新冻结场景。run-01于2026-11-19 04:47–04:51 UTC运行，38次真实provider请求后exit 1；隔离数据库和一次性模型配置已清理，当前没有运行任务。原记录与失败回执保留在[旧run目录](../../.artifacts/p85-real-model-mixed-20261118/run-01/)。

真实输入与失败边界：A阶段请求 CNC 自由形拉伸，而当前产品 CNC 合同要求 stock-based 毛坯加工，provider写入被拒；B阶段把`fdm-pla`材料ID当成材料等级提交，新滑块因此没有材料快照，D阶段Chrono按“无材料快照”拒绝启动。run-01没有两档分析/最终同版导出。H阶段人工位姿更新与R1真实CAD修复证据保留；R2只有初次CAD失败和一次`feature_not_found`，未覆盖三次同问题修复上限。

阶段审计原命令：`PYTHONPATH=backend .venv/bin/python .artifacts/p85-real-model-mixed-20261118/audit_mixed.py .artifacts/p85-real-model-mixed-20261118/run-01 --receipt .artifacts/p85-real-model-mixed-20261118/run-01/phase-audit.json`。`material_split_commits`、在途接管/同任务恢复、三次修复上限为uncovered；单次真实CAD失败后成功修复通过。独立验收命令：`PYTHONPATH=backend .venv/bin/python .artifacts/p85-real-model-mixed-20261118/verify_mixed.py .artifacts/p85-real-model-mixed-20261118/run-01 --receipt .artifacts/p85-real-model-mixed-20261118/run-01/independent-receipt-01.json`，因真实rail缺失而失败（要求两个制造实体）。没有将阶段性H或R1结果升格为整体验收。

run-02重新冻结为当前受支持的模型：30×20×80 mm CNC矩形毛坯、顶面中心16 mm直径/76 mm深盲孔、4 mm底厚；FDM滑块为直径14×20 mm圆柱，径向间隙1 mm。CNC与FDM材料用分阶段提交，FDM项目规格使用目录等级`Bambu PLA Basic`。方案不验CNC刀路/机床、材料允许值或打印孔隙/填充。新场景、阶段提示、独立STEP/STL验收代码在[run-02准备包](../../.artifacts/p85-real-model-mixed-20261124/README.md)；权限0700的run-02目录已按22个应用/runner源码文件与场景SHA冻结，见[launch-freeze.json](../../.artifacts/p85-real-model-mixed-20261124/run-02/launch-freeze.json)。

离线自检实际命令和结果：

- `.venv/bin/python -m py_compile .artifacts/p85-real-model-mixed-20261124/{run_mixed.py,chrono_python.py,remote_chrono.py,verify_mixed.py,audit_mixed.py,selfcheck_mixed.py,selfcheck_runner.py,selfcheck_runner_collection.py}`：exit 0。
- `.venv/bin/python .artifacts/p85-real-model-mixed-20261124/verify_mixed.py --self-check --receipt .artifacts/p85-real-model-mixed-20261124/offline-selfcheck-05.json`：exit 0，status `passed`；合成圆柱/stock STEP、闭合STL、解析曲线与负向样例通过。
- `.venv/bin/python .artifacts/p85-real-model-mixed-20261124/run_mixed.py --self-check`：exit 0，provider请求0、solver运行0。
- `.venv/bin/python .artifacts/p85-real-model-mixed-20261124/selfcheck_runner.py --receipt .artifacts/p85-real-model-mixed-20261124/runner-lifecycle-selfcheck-01.json`：exit 0，10项合成runner生命周期检查通过。
- `.venv/bin/python .artifacts/p85-real-model-mixed-20261124/selfcheck_runner_collection.py .artifacts/p85-real-model-mixed-20261124/runner-collection-selfcheck-01`：exit 0，20项合成收集器检查通过。

旧`offline-selfcheck-01/02/03`失败回执保留；后续更正后05通过。上述自检未启动真实provider、正式应用数据库或Chrono，因此P8.5仍未完成。阻塞是本机没有有效受限provider配置副本：run-01清理了此前的一次性文件，`.local-data/agent-config.json`不存在，当前执行环境也无模型配置。解除动作是在本机设置恢复`openai_compatible`、`gpt-6-luna`、temperature 0.2的授权模型配置，再建立位于系统临时目录、权限0600的一次性副本；把路径写入`run-02/secure-config-transfer.json`后执行冻结runner。该一次性副本会由runner在退出时删除，无需把密钥发到聊天或写入普通日志。配置恢复后仍需真实完成A/B/C/H、两档Chrono、同版导出、R1真实修复/R2三次上限，再由真实phase audit与独立verify判定。

### 2026-11-24：FDM split 首修订出口与原冻结复核

FDM 修复的实际命令与结果见 [独立回归记录](../validation.md#2026-11-24boolean-split首修订fdm出口)。原混合任务接续记录如下。

初次失败回执保留在 `.artifacts/fdm-split-first-export-pytest-01/`。P4.6的split首修订出口缺口已关闭；P8.5真实混合run-02仍因缺少本机provider配置未派发。

由于run-02冻结包含 `backend/app/cad.py`，修复后已更新 `run-02/launch-freeze.json` 中该源码SHA及冻结时间。22/22源码摘要复核通过，`scenario-frozen.json`仍为原SHA `0bb044f8c539c671208b7fd330a4b751bfecc68195d074b650e973a021076e14`；配置传递文件与runner library均未创建。
