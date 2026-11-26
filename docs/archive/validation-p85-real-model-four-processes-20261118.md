## 2026-11-18：P8.5真实模型CNC代表件验收

CNC受限代表件已完成真实模型需求→澄清→建模→检查→人工锁/修改→恢复检查→工程文件独立回读；P8.5整项仍未完成。本机Python3.13/CadQuery/OCP真实CAD，临时新库与一次性管理员，经受保护HTTP持久任务调用现有ARM管理员配置的gpt-6-luna/temperature0.2。仅安全转移配置副本，未打开正式项目库；隔离库、临时模型配置已删除，未提交、推送或部署。

冻结[场景](../../.artifacts/p85-real-model-cnc-20261118/scenario.md)：空白项目，6061-T6毛坯60×40×10、30×20深4/R2腔、两Ø4通孔及左Ø8深2沉孔。真实模型先问腔深且仅6读取，未尝试几何/重算/导出；人工回答后真正waiting_for_model→paused，checkpoint仍v1、attempt0、6个原pending call保留，同任务恢复后建模到v3。用户锁depth4并改tool_length20→21，产生v4/v5；新任务显式resume生成v6，实际模型以depth5调用遭parameter_locked拒绝，然后同v6检查、STEP/BOM导出，锁和人工值保持。14次真实provider请求、3个任务，原UTC05:47:55–05:49:36（本地13:47:55–13:49:36）。

实际主命令 `.venv/bin/python -u .artifacts/p85-real-model-cnc-20261118/run_cnc.py .artifacts/p85-real-model-cnc-20261118/run-02` exit0；[原日志](../../.artifacts/p85-real-model-cnc-20261118/run-02/run.log)、[原执行收据](../../.artifacts/p85-real-model-cnc-20261118/run-02/runner-receipt.json)、全部真实脱敏provider/task/events/version快照保留。原runner判定不足由[独立阶段审计](../../.artifacts/p85-real-model-cnc-20261118/run-02/phase-audit-receipt-02.json)补齐：首次无预答复几何尝试、实际暂停/恢复、最终真实模型成功读取/检查/两项同版export与锁拒绝均passed；不是仅凭task completed判通过。

独立命令 `.venv/bin/python .artifacts/p85-real-model-cnc-20261118/verify_cnc.py .artifacts/p85-real-model-cnc-20261118/run-02 --receipt .artifacts/p85-real-model-cnc-20261118/run-02/verifier-receipt-02.json` exit0，OCP独立进程读取两个实际下载STEP，各为有效单solid、19面/7圆柱；尺寸、腔底面积/圆角/两孔/沉孔台阶和14个内外材料点均满足冻结公差。两文件均57,643bytes，实际净体积21287.00888156916mm³（解析21287.008881569225），BOM volume21287.00888156923/质量57.474923980236916g，单行cnc-6061-t6完整Kaiser来源快照/同v6/实际定义实例一致。11pass、1not_checked加工限制，保留缺许用应力与未验证制造条件。

首次[run-01](../../.artifacts/p85-real-model-cnc-20261118/run-01/runner-receipt.json)真实问了“请告知腔深”，runner文字匹配遗漏导致exit1并清理；原3次回复和失败保留。修matcher后第二次真实执行如上，未放宽几何标准。独立核验首版误把参考spec最大尺寸及顶层density当成用户硬条件，null导致[原失败](../../.artifacts/p85-real-model-cnc-20261118/run-02/verifier-receipt.json)；用户固定的是stock尺寸，零件/BOM目录密度才是实际质量来源，修正只移除无根据的顶层等式。阶段审计首版错误要求depth-only补丁，实际合法全参数补丁仅depth改变，原[审计失败](../../.artifacts/p85-real-model-cnc-20261118/run-02/phase-audit-receipt-01.json)保留；后用语义字段核对通过。未重跑真实模型或放宽尺寸1e-6mm/体积1e-4mm³/质量1e-6g公差来解决核验器错误。

本样件不覆盖正在模型/CAD等待时人工改版的旧回复隔离、人工改版后的同paused任务重规划，或三次CAD自动修复上限；一次锁拒绝后继续检查仅证明该错误恢复。注塑/钣金/FDM/混合机构及P0–P8综合基线仍待验，P8.1独立卷仍缺，production_validated=false。下一轮先完成注塑壳正角方向根修正与必要消费者验收；已冻结[FDM](../../.artifacts/p85-real-model-fdm-20261118/scenario.md)可在源码稳定后独立执行。注塑[源码审阅](../../.artifacts/p85-real-model-molding-20261118/draft-review.md)证明旧内腔朝开口收窄，与直抽pass冲突；这是新发现的工程缺陷，不能将旧单壳计作直抽验收通过。

## 2026-11-18：FDM真实代表件run-02验收

原实际命令 `.venv/bin/python .artifacts/p85-real-model-fdm-20261118/run_fdm.py .artifacts/p85-real-model-fdm-20261118/run-02` exit0，UTC07:11:44.539549–07:12:27.744211（Asia/Shanghai15:11:44–15:12:27），7次gpt-6-luna/temperature0.2真实provider。15工具/14成功/1 invalid_tool_arguments，模型自行改正并用一个原子batch从v1创建FDM/PLA壳到v2；不是人工创建几何。模型真实同版inspect/checks/导出STL、STEP、BOM。

独立原命令 `.venv/bin/python .artifacts/p85-real-model-fdm-20261118/verify_fdm.py .artifacts/p85-real-model-fdm-20261118/run-02 --receipt .artifacts/p85-real-model-fdm-20261118/run-02/verifier-receipt-02.json` exit0、0.630195s，原[argv](../../.artifacts/p85-real-model-fdm-20261118/run-02/verifier-command-02.json)、[工程/任务总收据](../../.artifacts/p85-real-model-fdm-20261118/run-02/independent-engineering-final-02.json)与[flow audit](../../.artifacts/p85-real-model-fdm-20261118/run-02/independent-flow-audit-01.json)保留。

原STEP为有效单实体，60×40×20mm、V11712mm³、表面积12112mm²、质心(30,20,6.90163934426229)mm。整体与part STL同SHA540a0f94…，各1484bytes/16顶点/42边/28三角面，闭合且无非流形边/点、单连通/Euler2，无修补/自交；独立精确轴平面patch核验。BOM同v2/单行fdm-pla完整来源快照，V11712mm³、bulk密度估算14.52288g，填充/孔隙限制保持。设备包络/阈值/支撑检查均绑定v2，未知制造/材料强度保持未知。

首次verifier将OCCT `VolumePropertiesGK_s` 的CGFlag设为False，关闭了质心计算，误读z=10.5并exit1；[原失败](../../.artifacts/p85-real-model-fdm-20261118/run-02/verifier-receipt-01.json)、原源码、诊断与[仅CGFlag补丁](../../.artifacts/p85-real-model-fdm-20261118/run-02/verifier-cgflag-only.patch)保留。只把CGFlag改True后读取同一原字节通过，未改产品/输入/工程公差或重复provider。早期run-01缺出口及下载丢失记录保留在[FDM修复档案](validation-p85-fdm-initial-export-fix-20261118.md)。

## 2026-11-18：注塑真实代表件run-01验收

按[topR4/1°冻结场景](../../.artifacts/p85-real-model-molding-20261118/scenario.md)，11次gpt-6-luna/0.2真实provider从空v1设置ABS材料v2，再创建60×40×20、wall/floor2的正Z敞口shell v3。模型曾自行确认assumption遭confirmation_required拒绝，后在已有明确尺寸/工艺授权内完成，不将此参数边界拒绝计为CAD修复。完整实际argv/临时配置消费与SHA在[launch](../../.artifacts/p85-real-model-molding-20261118/launch-01.json)，运行`.venv/bin/python .artifacts/p85-real-model-molding-20261118/run_molding.py .artifacts/p85-real-model-molding-20261118/run-01`并传入该收据中的一次性config与固定SHA，exit0，UTC07:11:44.540225–07:12:58.900677。

独立实际命令 `.venv/bin/python .artifacts/p85-real-model-molding-20261118/verify_molding.py .artifacts/p85-real-model-molding-20261118/run-01 --receipt .artifacts/p85-real-model-molding-20261118/run-01/verifier-receipt-01.json` exit0、1.364162s；[命令](../../.artifacts/p85-real-model-molding-20261118/run-01/verifier-execution-01.json)与[工程/任务收据](../../.artifacts/p85-real-model-molding-20261118/run-01/verifier-receipt-01.json)通过。OCP7.9.3.1.1读取原63,404byte STEP有效单solid，V11336.169022419745mm³（冻结11336.169022418719），外框60×40×20mm，底面/内底/顶环与多高度内外截面、1°方向、水平2mm壁厚、圆角和材料点满足dimension1e-6mm/area1e-4mm²/volume1e-4mm³公差。BOM V11336.169022418733mm³/11.789615783315483g、单行ABS快照绑定v3。模型自己执行同v3检查与STEP/BOM导出，未知模具/材料纹理角度/缩水/顶出/强度保留not_checked；不代表实际模具可制造性。

## 2026-11-18：钣金真实代表件run-01验收

实际`.venv/bin/python .artifacts/p85-real-model-sheet-20261118/run_sheet.py .artifacts/p85-real-model-sheet-20261118/run-01` exit0，UTC07:11:44.539544–07:12:30.675187，7次gpt-6-luna/0.2 HTTP200 provider，15工具/14成功/1不支持catalog_id字段拒绝，模型自行改正。v1空项目→v2选AA5052-H32材料/合成K资料→v3建立平板/法兰/孔；人工只提供需求。实际同v3检查及STEP/DXF/BOM导出，71事件连续。

独立实际`.venv/bin/python .artifacts/p85-real-model-sheet-20261118/verify_sheet.py .artifacts/p85-real-model-sheet-20261118/run-01 --receipt .artifacts/p85-real-model-sheet-20261118/run-01/verifier-receipt-02.json` exit0、1.633369s；实际`.venv/bin/python .artifacts/p85-real-model-sheet-20261118/audit_sheet_run.py` exit0、0.040775s。[完整独立报告](../../.artifacts/p85-real-model-sheet-20261118/independent-acceptance.md)、[工程收据](../../.artifacts/p85-real-model-sheet-20261118/run-01/verifier-receipt-02.json)、[任务审计](../../.artifacts/p85-real-model-sheet-20261118/run-01/independent-audit-02.json)与原argv/源码/工件SHA保留。

原43,845byte STEP有效单实体，bbox[0,-4,0]→[60,40,16]mm，15预定面/16内外点，V6347.840674352380mm³（5952+126π）、表面积6852.389342116961mm²（6400+144π）。DXF毫米/三工艺图层、8点闭合外环/Ø6圆/BEND_UP线，净面积3158.840692437692mm²（2976+58.2π），BA4.398229715026mm、延长16.398229715026mm；不要求净面积等于CAD V/2。BOM完整sheet_metal-5052-h32快照/单行/v3、17.012213007264g。dimension1e-6mm/area1e-4mm²/volume1e-4mm³/mass1e-6g固定，未改输入或repair文件。

首次verifier因可用flat_pattern省略默认nullable reason而KeyError退出，原失败/原脚本与补丁保留；只改可选字段读取，第二次原字节回读通过。首次audit收集器因非工具provider message的tool_calls=null而TypeError退出，原失败保留；只修读取，不改产品/工程判据或重跑provider。K=0.4与example.test资料明确为用户合成验收fixture，仅验证来源匹配/展开管线；来源真实性/回弹/裂纹/模具/实际成形仍not_checked。

## 本轮共同来源与未覆盖范围

FDM/注塑/钣金启动、结束与独立审核时生产SHA一致：service cee57e27…、cad fbc14c26…、agent35111a0f…、store5f22f0c6…；各原收据完整保留，后续inflight修复不能冒称这些旧SHA为新重验。只安全转移一次性配置，正式项目库未打开，临时库/配置均删除。没有更换依赖、提交/推送/部署或扩大全量测试。

四工艺受限代表件现已齐备；混合机构、在途人工改版旧回复隔离/同task重规划、真实CAD修复及上限、P0–P8综合基线仍未收口，P8.5保持[ ]。P8.1外部独立卷缺失且production_validated=false；实物制造/专业工艺验收不由几何与模型流程替代。
