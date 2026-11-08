# 2026-11-08：Ellipse Section 原生研究与近圆数值契约

本阶段完成来源观察、精度根因诊断和前端表示规则修复。**Ellipse Section 仍未实现公共支持，P9.3/P9.5 未勾选。** 当前继续动作见[开发计划](../development-plan.md)，已支持范围见[Section 契约](../sketch-section-contract.md)。本机证据目录为 `.artifacts/p95-ellipse-section-research-20261108/`，历史失败不覆盖为新日期。

## 六个真实原生观察

实际命令：`.venv/bin/python .artifacts/p95-ellipse-section-research-20261108/checker.py attempt-01`、修研究 fixture 后同命令 `attempt-02`。首轮 exit1/0.053786s，错误是假定 CYLINDER 参数 V=(0,H)，尚无 cases；实际原生轴为 −Z、V=(-8,0)，世界端点仍为 z8→0。原 checker/source/failure 保留在 [attempt-01](../../.artifacts/p95-ellipse-section-research-20261108/attempt-01/result.json)。第二轮 exit0/2.247s 是六个观察完成，不能当成全部材料门通过。[根审计](../../.artifacts/p95-ellipse-section-research-20261108/root-research-audit.json)核178个输入源码 opening/closing/snapshot/current 全同，未导入 app.main/store/service。

| 样件 | 实际结果及验收限制 |
| --- | --- |
| 中心20° | 一个完整 ELLIPSE、一个周期缝 Vertex；唯一 CYLINDER Generated+ancestor；薄体 memory/STEP 双向差0，解析体积误差约5.68e-14/2.899e-11mm³ |
| 端盖裁切45° | 两条椭圆弧加两条 LINE、四 Vertex，不能当作完整单椭圆 |
| 1e-4rad | 原生完整 ELLIPSE，a=8.00000004、b=8，表示规则允许；薄体默认 memory/STEP 解析体积门未过 |
| 1e-6rad | ELLIPSE 半轴差约4.00035e-12mm，低于已有实体 `a>b+1e-9` 规则 |
| 1e-8rad | 实际 CIRCLE，其 plane 世界误差8e-8mm，超1e-9mm门 |
| 平行控制 | 实际 CIRCLE，仅做原生观察，没有给新来源附求解权威 |

全 root Face/Edge/Vertex 的 Generated/Modified 为8父成员×2方法×6样件=96方法收据，含未跟踪成员；周期缝 Vertex 来自未跟踪原生 seam LINE，不授予作者端点身份。五个 tilted cases 对当前 Circle resolver 实跑均拒绝 `unsupported_section_plane`。十项薄体 memory/STEP 双向布尔差均0，但1e-4rad体积门失败，说明布尔差不能单独证明材料精度。初版 [evidence-manifest.json](../../.artifacts/p95-ellipse-section-research-20261108/evidence-manifest.json)的405项只覆盖当时 epoch，不涵盖后续诊断或前端文件。

## 精度根因及保留失败

R8、倾角1e-4rad、厚1mm的独立解析体积为201.06193083505642mm³；默认实际STEP回读约201.06193117015954mm³，误差3.351031239e-7mm³，超原1e-8mm³预算。[普通/Gauss诊断](../../.artifacts/p95-ellipse-section-research-20261108/precision-diagnostic.json)和[Kronrod诊断](../../.artifacts/p95-ellipse-section-research-20261108/precision-kronrod-diagnostic.json)收紧积分到1e-8/1e-10/1e-12均未解除，保留每项 false 收据及输入SHA。

实际三维边仍为 ELLIPSE；默认 planar cap pcurve 却为 major-radius CIRCLE。同参数世界误差3.99999997569e-8mm，端盖面积为πa²而非πab，`(πa²−πab)/3`与体积误差相符。[独立诊断交接](../../.artifacts/p95-ellipse-section-research-20261108/near-circle-face-diagnostic/handoff.md)保留每轮真实输入、CAD、STEP、日志和源码：

- epoch01：actual/独立×CQ/原生隐式/显式plane×Canonize±，12薄体；全部自动pcurve变Circle，memory/STEP失败。
- epoch02：显式Geom2d_Ellipse和safe copy四STEP，最终预算断言exit1；未落盘memory开闭收据不补称已核。原结果保留。
- epoch03：显式pcurve及face.fix八项memory精确通过；共享 `_profile_face(copy_inputs=True)` 四项仍失败。12默认STEP读回全部未过，32源码开闭/current同。
- epoch04 STEP参数脚本：SyntaxError，尚未执行原生/修改设置；后续修正为独立epoch05。
- epoch05：九组实际设置×两份STEP=18读回，全未过；每case及全局七参数恢复，30源码开闭/current同。
- epoch06：默认STEP→安全native Copy→只恢复精确cap pcurve，两轮每轮3Face/3Edge/2Vertex共八actual成员，唯一Modified、无Generated、actual IsSame membership；所有Edge保留原3D curve handle/location。两轮修补后解析体积误差均−8.526512829e-14mm³、独立双向材料差0。另写新STEP再默认读仍失败，第二轮post-transfer safe copy才恢复。29源码开闭/current同，原shape/STEP不变。

根独立运行 `python3 .artifacts/p95-ellipse-section-research-20261108/near-circle-audit.py`，核[72非数据库工件SHA/size、33/32/30/29四源epoch、七设置恢复及16Copy历史行](../../.artifacts/p95-ellipse-section-research-20261108/root-near-circle-audit.json)。这是诊断收据核验，没有重新运行native实验。

四份epoch02 STEP及新文件各有5 ELLIPSE/0 CIRCLE/6 PCURVE，planar pcurve保持a8.00000004/b8。writer准确，默认reader丢弃平面pcurve后重新投影。保存的OCCT V7_9_3官方源码/URL/SHA说明相匹配的上游逻辑：`ProjLib_ProjectOnPlane.cxx:767–770`将近等半轴改为长轴圆，`StepToTopoDS_TranslateEdgeLoop.cxx:555–556,114–117,799–800`删除普通planar pcurve。它不是本地二进制补丁构建证明；版本仍为CadQuery2.8.0/OCP7.9.3.1。原STEP parser KeyError79另行保留，没有改STEP文本、角度cutoff或预算。

## 前端数值契约修复

只修改 `frontend/src/schema.ts` 与 `frontend/src/sketchEllipse.test.ts`。前端改为与后端相同 `major_radius > minor_radius +1e-9`，新增完整Sketch Zod边界：8+5e-10、8+1e-9拒绝，8+2e-9接受；边界值使用与validator相同的加法。

实际前端RED9case为2失败/7通过，原误接受已复现。随后 `npm --prefix frontend test` **997case/41files**、Ellipse9项及 `npm --prefix frontend run build`通过。[handoff](../../.artifacts/p95-ellipse-section-research-20261108/frontend-gap-contract/handoff.md)保留完整命令/日志/source snapshot。[根核验](../../.artifacts/p95-ellipse-section-research-20261108/root-frontend-gap-audit.json)核107源码 opening/closing/snapshot/current和344工件SHA/size。JUnit有988个唯一classname/name组合，997是实际case数；既有参数化标题碰撞未修改。首轮审计的错误唯一性假设另保留 audit-attempt-01.json，修审计没有重新跑测试。

没有本轮backend或browser新验收。上一阶段512后端/994前端/build/两browser属于[斜切四LINE冻结源码时点](validation-p95-oblique-line-section-20261108.md)，不以新997源码重跑旧root审计或覆盖原记录。

## 尚未完成与直接下一步

[source-contract.md](../../.artifacts/p95-ellipse-section-research-20261108/source-contract.md)是候选typed方案，非公共实现：single Circle extrusion producer→Ellipse output、显式 `curve_type:"ellipse"` 分支、固定ellipse来源角色、空endpoint keys、真实native cylinder轴/V区间、全部history/member/analytic/Q矩阵支撑校验和五参数Fixed。domain/solver/recovery/drawing/schema/API/App每层均需正式整合与验收。

先做artifact-only共享精确planar Ellipse pcurve候选：在现有profile修面之后及STEP transfer之后安全Copy，核真实唯一Modified/member、原3D曲线/位置/范围和输入不变，再验正常/近圆/旋转/反向及类型/轴/range/history/member故障。默认reader仍失败，不能用仅Section入口补丁发布。共享修复及typed公共来源链尚未验收。

P8.1 ARM64独立挂载卷/权限/迁移/验证备份/新目录恢复与P8.5综合真实模型未完，production_validated=false。无正式项目库或模型凭据访问，无新依赖、迁移、部署、提交或推送。103项主状态/57已勾选保留。
