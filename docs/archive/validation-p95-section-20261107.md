# 2026-11-07：单圆 Section 来源桥与共享 Datum 重算

本轮只完成内部单圆 Section 来源桥和现有 Datum 几何依赖修复；公开 Section 关系/API/消费者/工程图/浏览器仍未实现，P9.3/P9.5 与整个开发目标保持未完成。现行接续见[计划](../development-plan.md)和[单圆 Section 契约](../sketch-section-contract.md)。本档保留原失败、源码时点与准确范围，不把历史分组累加为新源码全集。

## 最终冻结验收

共同生产源码：service `015ddac5323163a8c7b16ab442592251ff57d716a32d10142b879c2d3a4b85a7`，新 Section 模块 `d98c9300e11ed5ebf39432998f2f10d2c8581f28cb5016f1e72762b704898f14`。本轮原25个app文件仅service改变，另新增一个Section模块；[独立补丁与范围](../../.artifacts/p95-section-20261107/root-change-scope.json)保留本轮起点，未覆盖此前累计改动。

| 实际命令与证据 | 最终结果 |
| --- | --- |
| `sh scripts/test-backend.sh -q backend/tests/test_sketch_section_sources.py`，完整XML/basetemp参数见[command](../../.artifacts/p95-section-20261107/backend-sources/source-final-35.command.json) | 35passed/41.677s；32源码开末/当前一致 |
| `DATUM_RECOMPUTE_EVIDENCE_DIR=.artifacts/p95-section-20261107/datum-recompute/final sh scripts/test-backend.sh backend/tests/test_datum_sketch_recompute.py -q --junitxml=.artifacts/p95-section-20261107/datum-recompute/final/junit.xml`，完整argv/env/重定向见[command](../../.artifacts/p95-section-20261107/datum-recompute/final/command.json)，日志保[final](../../.artifacts/p95-section-20261107/datum-recompute/final/pytest.log) | 10passed/69.347s；10源码开末/当前一致 |
| `sh scripts/test-backend.sh backend/tests/test_datum_feature_recompute.py -q --basetemp=.artifacts/p95-section-20261107/datum-feature-recompute/postfix-final-run --junitxml=.artifacts/p95-section-20261107/datum-feature-recompute/postfix-final-junit.xml` | 22passed/46.615s；27源码开末/当前一致，真实confirm=True删除依赖拒绝 |
| `sh scripts/test-backend.sh backend/tests/test_sketch_circular_model_projection_references.py backend/tests/test_sketch_model_projection_references.py backend/tests/test_domain_service.py -q --tb=short`，完整XML/basetemp见[command](../../.artifacts/p95-section-20261107/root-regression-final/command.json) | 102passed/531.884s；35源码开末/当前一致 |

[root独立核对](../../.artifacts/p95-section-20261107/root-final-check.json)从四份XML读取169个不同节点、无重复/失败/跳过，并核当前源码。此前root-regression在补直接Datum依赖前主动中断，44passed/443.068s、exit2/KeyboardInterrupt；[中断原因](../../.artifacts/p95-section-20261107/root-regression/interruption.json)和原XML保留，不算完整验收、不与最终102相加。无新依赖、前端修改、数据库迁移、部署、提交或推送；本轮未重跑前端/browser，原923frontend/3browser保持其原日期和源码范围。

## 实际来源、材料与拒绝

公开单circle Sketch→solver→作者Edge→native Prism R8/H4，独立同Definition有效plane Datum z2，真实Section得到新完整Circle与周期缝Vertex。所有root Face/Edge（含untracked轴向seam）完整Generated/Modified扫描，证明仅unique CYLINDER侧面生成实际新Edge；HasAncestorFaceOn1指向同一root实际Face，旧rim不参与。gp_Pln的On2可返回内部Face，但它不属于root/Section且无作者key，不能作plane作者。component角色绑定操作、root创建、父face与目标Sketch创建/Datum ID，尺寸与位置不授身份；圆缝不发endpoint。

[完整来源验收](../../.artifacts/p95-section-20261107/backend-sources/source-final-35.summary.json)含17实际来源记录、26拒绝与3公开作者重建回执。R8→10→8、H4→6→4、plane-only z1→2→3→2、三平面/反向/非零origin/反平行近单位Quaternion/41°实例放置、cache/fresh/JSON均有实际证据。75正材料比较双向差0，36STEP哈希核对（17HTTP根体、17薄片、2fresh）；最大tight bbox3.666400516522117e-12mm、独立轨迹3.1086244689504375e-15mm、actual支持误差0。actualSection wire→Face→1mm薄片与独立Cylinder比较，不移动旧rim冒充截交。

common cap、无交线、1e-9内边界、ellipse/edge-on/tangent、缺失/歧义/foreign/invalid/attached Datum、作者重建和额外输出成员拒绝。实际ShapeDivideClosed产生两个Modified CYLINDER侧面，同旧key ambiguous；Section为两open Circle arcs，不能合并身份。其新seam实际BSPLINE degree1/two poles/nonrational，只用该几何做独立bounds核，未授LINE来源；负例另一次材料差0、解析bbox差0，不混入75正例。原AddOptimal±1e-7包络/GetGap0及三次辅助夹具失败全部保留。

来源各轮原失败/校准/修复逐字记录见[fixtures交接](../../.artifacts/p95-section-20261107/backend-sources/handoff.md)、[逐轮状态](../../.artifacts/p95-section-20261107/backend-sources/regression-status.json)与[core交接](../../.artifacts/p95-section-20261107/backend-core/handoff.md)。包含首次无语义方向假设错误、auth_helpers collect error、fresh context模式未导出STEP、delete_feature漏confirm及单独删除唯一根体被旧约束拒绝；这些原结论保留，不重命名成通过。

## 共享 Datum 修复及原反例

旧meta-only路径令z4→z3保存200、新版本却保旧frame/STEP，R12消费者仍H6而应H5，多452.38934211693015mm³。正式10case旧epoch6failed/4passed，随后Sketch依赖修复10passed/63.53s；补直接pattern/draft依赖后最终10passed/69.347s。[原API反例](../../.artifacts/p95-section-20261107/datum-pose-api-before-fix/result.json)、[正式失败](../../.artifacts/p95-section-20261107/datum-recompute/before-fix/junit.xml)均未覆盖。

最终共享`_datum_affects_geometry`在独立工具和batch mutation之前判断：所有被同Definition/Datum Sketch引用的变化（含unused报告），以及同owner.source_part_id在depends_on中的pattern.datum_id、draft.axis_datum_id/neutral_plane_datum_id。只名称或无引用Datum不重算；失败仍保CAS/历史/旧STEP。Sketch真实R8消费者H6→H5、memory/HTTP STEP均1005.3096491487336mm³/双向差0；unused报告同步，metadata四写STEP逐字保持，tilt/delete422、stale409原子保全。

原矩形阵列Datum旋转200、新版但同STEP，体积相同仍位置错，独立材料双向各12.56637061435917mm³，[原失败](../../.artifacts/p95-section-20261107/datum-feature-recompute/before-result.json)保留。最终22包含8实际矩形/圆周阵列与两namedDatum拔模×两入口、独立Box+4Cylinder或解析楔体比较，绝对双向差0、volume最大9.641e-11mm³；4metadata无CAD/STEP同字节；10非法变更保Project/versions/STEP。第一次postfix22/47.466s的两个删除仅因漏confirm在parser拒绝，不能证明依赖拒绝；补confirm=True后2passed/6.960s实际报“Feature requires a valid plane datum on its target body”，再完整22passed/46.615s，新test b50b6d414ee5b0d0d485827080932b86ce9fdad06f2e2c5414f5b93b1da98bf3。旧postfix XML与限制保留，[最终交接](../../.artifacts/p95-section-20261107/datum-feature-recompute/handoff.md)区分各时点。

## 当时进行中记录原文

下文仅代表其记录时点；相对工件链接已按归档位置修正，原日期与失败结论保持。

## 2026-11-07：真实Section单圆来源桥进行中

首个公开Sketch→solver→native Prism R8/H4及同Definition独立plane Datum z2，实际Section IsDone=true，输出一CIRCLE/一闭合缝Vertex，参数范围0→2π。side face Generated exact新边与HasAncestorFaceOn1的actual CYLINDER一致，且新边不是原rim；原始输出未授native key。首轮独立轨迹测试1failed/3.57s：将Section的可反向参数轴错误地假定为目标平面正向，最大相位比较误差16mm。该失败保持于[原结果](../../.artifacts/p95-section-20261107/backend-sources/raw-source-initial.stdout.txt)及[实际builder返回](../../.artifacts/p95-section-20261107/backend-sources/raw-source-initial-pytest/test_public_circle_native_pris0/initial-section-builder.json)；后续须以独立Cylinder-plane轨迹核验，不据该初样标来源桥或API完成。

core独立probe首次因auth_helpers的测试导入路径collect error，未执行CAD；原[XML](../../.artifacts/p95-section-20261107/backend-core/first-probe.xml)保留。正在继续来源适配/材料STEP验证，当前无公开Section API。

共享Datum调用者的真实API反例已确认：[原失败与独立材料](../../.artifacts/p95-section-20261107/datum-pose-api-before-fix/result.json)。`update_datum z4→z3`返回200、project/geometry版本1→2，saved Datum z3但report仍fully_constrained/z4，新旧STEP SHA一致；实际R12/H6，应R12/H5，材料多452.38934211693015mm³。正确行为测试1failed/3.91s，旧STEP和逐字响应保留。当前修复中，尚未把该缺口或完整来源矩阵标完成。

## 收尾与下一动作

本轮测试/API子进程终态，8000/5173无监听，所有现有有效历史工件保全；未访问正式项目库或模型凭据。ARM64 P8.1独立持久卷/P8.5综合验收和production_validated=false保持。整个开发目标active。

下一阶段按[单圆 Section 契约](../sketch-section-contract.md)接入专用model_section/source、当前Face选择/新草稿权威/精确锁、service/worker/solver与CAS/JSON/history，随后frontend/AI、drawing/browser/实际下载STEP。Datum同ID重建无created_at保障、四LINE新Vertex、其它截面与tilted/STEP/modified来源仍未实现。

文档收尾首次`git diff --check`因development-history归档末尾新增空行exit2，已只修末尾空白并重验；[原检查及误填元数据更正](../../.artifacts/p95-section-20261107/root-document-check-initial.json)保留。最终文档/SHA与检查见[root核对](../../.artifacts/p95-section-20261107/root-document-check.json)。

## 公共链开始前的当前验证原文（2026-11-07）


当前状态见[开发计划](../development-plan.md#当前接续点)。本轮完整命令、原失败、源码时点与材料保留于[Section/Datum档案](validation-p95-section-20261107.md)；既有[圆/有限弧投影](validation-p95-curve-projection-20261107.md)、[LINE](validation-p95-line-projection-20261107.md)与[持久圆弧](validation-p95-persistent-arc-20261107.md)保持原日期/范围。

## 2026-11-07：单圆 Section 来源桥及共享 Datum 重算完成

仅内部来源适配器。公开单circle Sketch→solver→native Prism，同Definition独立有效平行/反平行plane Datum，真实Section新完整Circle须有unique CYLINDER Generated与同一ancestor，完整root Face/Edge贡献扫描无其它父项。一个新Circle/一无语义seamVertex，actual support/period/UV误差≤1e-9mm，角色不含尺寸/坐标；禁止旧rim、nearest或拟圆授身份。专用关联结构已在[Section契约](../sketch-section-contract.md)冻结，公开关系/API/权威锁/消费者/drawing/browser仍未实现。

| 实际脚本范围 | 最终通过 /证据 |
| --- | --- |
| `sh scripts/test-backend.sh -q backend/tests/test_sketch_section_sources.py` | 35/41.677s；32源码开末/当前相同，[完整命令/材料](../../.artifacts/p95-section-20261107/backend-sources/source-final-35.summary.json) |
| `sh scripts/test-backend.sh backend/tests/test_datum_sketch_recompute.py -q`，证据env/XML见档案 | 10/69.347s；10源码开末/当前相同，[最终验收](../../.artifacts/p95-section-20261107/datum-recompute/final/summary.json) |
| `sh scripts/test-backend.sh backend/tests/test_datum_feature_recompute.py -q` | 22/46.615s；27源码开末/当前相同，[完整命令](../../.artifacts/p95-section-20261107/datum-feature-recompute/postfix-final-result.json) |
| `sh scripts/test-backend.sh backend/tests/test_sketch_circular_model_projection_references.py backend/tests/test_sketch_model_projection_references.py backend/tests/test_domain_service.py -q --tb=short` | 102/531.884s；35源码开末/当前相同，[命令/XML/SHA](../../.artifacts/p95-section-20261107/root-regression-final/result.json) |

[root独立核对](../../.artifacts/p95-section-20261107/root-final-check.json)：169不同节点，无重复/失败/跳过，所有最终源码与当前相符。service015dda… /section d98c…；本轮原25app仅service改变、新增section模块，既有前端未改。本轮未重跑frontend/browser；旧923frontend/3browser不算新结果。

Section75正材料双向差0，36STEP SHA已核；tight bbox最大3.667e-12mm、独立轨迹3.109e-15mm。17实际来源记录、26拒绝、3作者重建；R/H/内plane、三平面/反向/非零origin/近单位frame/实例放置、cache/fresh/JSON均有实证。真实split双CYL ambiguous/两ARC拒绝，新BSPLINE seam不冒充LINE；负例独立材料/bounds0另列。原AddOptimal±1e-7/GetGap0及所有初失败保留。

共享Datum重算修复覆盖引用Sketch（含无实体消费者的报告）和同owner的pattern/draft namedDatum，独立与batch同判断。实际Circle消费者H6→H5，memory/STEP等于独立R8 Cylinder；矩形/圆周阵列及拔模8材料case双向差0、volume最大9.641e-11mm³。名称/无引用Datum保原STEP，非法frame/source/type/delete及stale保护原版本/历史。原200却旧几何、6正式失败、矩形等体积位置错误、两delete夹具漏confirm与主动中断的44pass均在档案，不覆盖为新通过。

无本轮测试/服务进程，8000/5173无监听；无新依赖、正式数据/凭据访问、迁移、部署、提交或推送。103主任务完整，P9.3/P9.5及整个目标保持未完成/active；ARM64 P8.1独立卷、P8.5综合验收与production_validated=false保持。

下一条动作：按[冻结合同](../sketch-section-contract.md)实现单circle model_section/source和preview_sketch的section互斥请求，核current Face/root-final IsSame及新草稿创建上下文，生成权威完整Sketch；复用真实Circle三参数精确锁与同版worker/保存门，再补API/CAS/JSON/history、frontend/AI/drawing/browser/下载STEP。四LINE端点来源和其它截面另行验收。
