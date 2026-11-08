# 2026-11-08：公共四 LINE Section 实施与验收

用户重新启用完整开发目标后，公共四 LINE Section 从保留初稿继续完成。本文记录本轮源码时点，原2026-11-07停止初稿、内部桥和单圆失败/验证保持原日期，见[停止交接](validation-p95-section-handoff-20261107.md)、[内部桥](validation-p95-line-section-bridge-20261107.md)、[单圆](validation-p95-public-section-20261107.md)。当前状态见[开发计划](../development-plan.md)和[Section 契约](../sketch-section-contract.md)。

## 实现与受限范围

沿用 `model_section / section_source` 严格 Circle|Loop union；Loop 四 component/四共享 endpoint，一条关系覆盖四实体，constraint ID 是共同 operation。四 Face 请求显式配对 entity/reference/fingerprint；返回完整 canonical Sketch +4/+1。首次当前四 PLANE Face 唯一、root/final实际IsSame、放置世界指纹核验；后续按声明root恢复。每新Edge唯一侧Face Generated+ancestor，每新Vertex唯一轴边 Generated，全history包含untracked，实际共享闭环/成员保留。坐标/版本/位姿/ordinal不命名。

全部四派生ID私有解析和四Fixed锁、组原子修改/删除、保存/CAS/历史/JSON/fresh、ordinary四LINE+八Coincident consumer、drawing/HTTP/downloadSTEP、前端及离线agent均接入。Loop求解实际cq.Edge先核原生canonical坐标到1e-9mm，再返回共享UV，修复斜边/旋转框架各边独立求端点的舍入差异。Circle与投影保留原坐标转换。

domain/projection/solver/service与frontend schema/API/App/Canvas/topology新增公共链；agent和本机机械技能同步。`cad.py`/`drawing.py`的git差异含前阶段累计工作，本阶段没有新增专用consumer框架；已有全ID解析/图纸路径经真实消费者验证。Section文件本轮仅更新公共范围说明，内部算法来自原受限桥。无新依赖、正式数据/模型凭据访问、迁移、部署、提交或推送。

## 冻结回归与准确统计

| 验收 cohort | 不同节点 | 结果与时点 |
| --- | ---: | --- |
| core-final-01 | 345 | 全通过；175源/配置开闭/current一致；pytest297.33s，JUnit suite297.317s /testcase时间和294.310s |
| API final-01 | 45 | 新公共组HTTP全通过；JUnit testcase合486.968s /suite489.504s；174源开闭/current一致 |
| API circle-01 | 55 | 既有单圆HTTP全通过；JUnit testcase合508.747s /suite511.365s；同174源一致 |
| agent-offline-02 | 24 | 全通过、34 deselected；其中2已在core，额外22 |
| 后端并集 | **467** | 按JUnit classname/name去重；初轮smoke/core重复不累加 |
| 独立solver-edge gate | 2 | 真native正控制；第四实际cq.Edge偏移0.25mm须invalid_section_precision，无可采用实体 |
| frontend-full-3 | 992 /41files | 全通过；新Loop45；开闭/current一致 |
| frontend-build-4 | — | 通过；现有Zod/vendor提示保留 |
| frontend-browser-3 | 1 | 四线46.898s/report52.024s；134源开闭/current与snapshot一致，26app匹配最终core |
| frontend-circle-browser-1 | 1 | 单圆41.814s/report45.6s；最终backend；前端早于组删除3处和Loop-only校验/测试2处差异明确保留 |

core345由42公共runtime、63内部LINE来源、35Circle来源、46Circle runtime、91既有三协议文件、12新Loop协议、2新mock agent、54既有LINE/圆投影runtime组成。原预计旧投影59，实际54，以JUnit为准。协议合成fixture只证明边界，不能充当native来源证据；mock-provider不证明真实模型能力。独立gate的29项是**测试后**SHA记录，其中28共享源与最终core冻结源核对，artifact-only checker本身核current SHA，不描述为独立开闭快照。

[核心交接](../../.artifacts/p95-public-line-section-20261108/core-handoff.md)、[API交接](../../.artifacts/p95-public-line-section-20261108/api-epochs/handoff.md)、[前端交接](../../.artifacts/p95-public-line-section-20261108/frontend-validation.md)保存完整argv、JUnit、快照和原始结果；[最终根审计](../../.artifacts/p95-public-line-section-20261108/root-final-audit.json)记录实际去重、源与工件SHA、文档链接/103-57状态、空端口。独立生产审查见[review](../../.artifacts/p95-public-line-section-20261108/review.md)。

## 实际 CAD 与交付证据

当前core源码时点重新验13 native正样件、26内存/STEP与独立薄实体比较，双向材料差全0；覆盖XY/XZ/YZ、反向extrude/法向、origin、目标框架旋转、斜/凹四边形。9额外public serialized/native样件的四共享UV精确相等；完整history/ancestor/真实solver-weld轴歧义拒绝仍通过。ordinary消费者初始20×10×8、width26后的26×10×8，内存/STEP及fresh5比较双向差0。797个核心JSON/STEP/STL/TXT/XML工件SHA/size清单保留；不读DB。

新四线API22材料比较、11真实Section断言/88实际端点UV检查，双向差0，maxvolume2.2737367544323206e-13mm³，max端点误差3.66205343881779e-15mm；9实际HTTP STEP+2fresh、3PDF、36HTTP拒绝+6local drawing拒绝。单圆API24材料比较双向差0、10HTTP STEP+2fresh、3PDF、45HTTP拒绝+6local drawing拒绝。两API合计46材料、19HTTP STEP+4fresh、6PDF、81HTTP+12local drawing拒绝。

全四成员坐标/来源/partial membership/groupdelete、第四父项丢失、illegal plane/drawing/author/batch、旧MAC下双副本篡改均真实拒绝并保版本/文件。61普通实体+4拟建实体的预算422发生在native worker启动前。空draft规范目标创建身份、Face反序配对、消费者消耗final sides后的declared-root恢复、变宽/高/plane、CAS/history/JSON均通过。

最终四线浏览器实际下载STEP：Box20×10×8体积1599.9999999999995mm³、Box24×12×8体积2304mm³；单圆下载CylinderR8/H8和R10/H8。四下载均valid、1Solid、与独立Box/Cylinder双向材料差0，下载SHA和源时点见对应 `*-downloaded-step-check.json`。最终截图已直接查看，四成员编辑/handle/copy保护、construction切换、保存/undo/redo/reload、全组删除数量确认和普通consumer可见。

## 实际命令

```sh
.venv/bin/python .artifacts/p95-public-line-section-20261108/core-run.py core-final-01 backend/tests/test_sketch_line_section_runtime.py backend/tests/test_sketch_line_section_sources.py backend/tests/test_sketch_section_sources.py backend/tests/test_sketch_section_runtime.py backend/tests/test_sketch_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_curve_projection_contract.py backend/tests/test_sketch_line_section_protocol.py backend/tests/test_sketch_line_section_agent.py backend/tests/test_sketch_projection_runtime.py backend/tests/test_sketch_circular_projection_runtime.py
.venv/bin/python .artifacts/p95-public-line-section-20261108/api-epochs/run.py final-01 backend/tests/test_sketch_line_section_references.py
.venv/bin/python .artifacts/p95-public-line-section-20261108/api-epochs/run.py circle-01 backend/tests/test_sketch_model_section_references.py
sh scripts/test-backend.sh backend/tests/test_sketch_line_section_agent.py backend/tests/test_domain_service.py backend/tests/test_tasks.py backend/tests/test_attachments.py -q -k 'agent or model or provider or parser or task or attachment' --junitxml=.artifacts/p95-public-line-section-20261108/agent-offline-02.xml
sh scripts/test-backend.sh .artifacts/p95-public-line-section-20261108/checks/test_solver_edge_gate.py -q --junitxml=.artifacts/p95-public-line-section-20261108/checks/solver-edge-gate.xml
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:e2e -- sketch-line-section.pw.ts
npm --prefix frontend run test:e2e -- sketch-model-section.pw.ts
.venv/bin/python .artifacts/p95-public-line-section-20261108/root-audit.py
```

core/API runner实际委托隔离 `sh scripts/test-backend.sh` 并指定持久basetemp/JUnit；frontend-run加独立epoch、输出目录和source guard。Playwright自管隔离DESIGN_DATA_DIR与临时账号，reuseExistingServer=false，无手工server。重跑使用新epoch，不覆盖已收尾结果。

## 原始失败和校正

- core-01：30pass/1fixture失败，误传Coincident positions；真实domain正确拒绝，运行期service/API test漂移保留。core-02改为reversed ordinary LINE和两个默认end→start Coincident后单节点通过。
- core-03：32pass/1fixture失败，version2误保留geometry.version1；domain正确拒绝。core-04先清旧geometry并fresh rebuild后通过。
- core-05：42通过，仅API测试预算用例写入造成test SHA漂移；生产/core未变。最终core-final-01所有175源冻结，不用初轮假称全源一致。
- 初直接typecheck与frontend-build-1因Circle/Loop测试/fixture union narrowing失败，原输出/日志保留；修复后build2通过，后补组删除文案与Loop断言再由full2/build4/browser2收口。
- frontend-browser-1通过时backend早于canonical-UV修正，原current差异保留；browser2闭合该backend时期，browser3再覆盖后补的Loop父角色互异校验。Circle browser用最终backend；前端早于App/Canvas扩大组删除确认、Loop E2E断言和后补Loop-only schema/test，5diff保留，Circle API/test及其schema分支/单实体行为未变。
- 独立审查P3：前端遗漏父Face与父axial两组key交集，实际schema/parseProject接受非法fixture；backend/native继续正确拒绝，无CAD权威绕过。原checker01和RED测试1failed/44skipped保留，一行交集校验+malformed case修复后，独立checker02正例仍接受、非法草图/项目均拒绝。最后full3=992/41files、build4、browser3与下载STEP再冻结，旧full2=991/build3/browser2保持原时点。
- API统计checker先误把local drawing JSON视为HTTP receipt，又未兼容既有Circle材料字段；两个error JSON保留，修正统计未重跑或改写原测试/receipt。API两个final epoch均没有测试失败。
- 根审计先误把artifact-only solver-edge测试也当core冻结清单成员，查表KeyError；第二次先检查尚未产生的自身收据链接失败。两错误JSON保留，分别改为28共享源对core/独立checker对current及仅自身输出链接在成功写入后核存在，未改变原测试或生产源码。最终独立核797核心工件与API773/979非DB工件SHA/size；100测试SQLite仅stat尺寸，内容未读/SHA未复核。
- OCP.Standard.Standard_Version未暴露的版本探查失败保留，不从wheel猜额外OCCT编译信息。实际runtime与pins见core-final环境记录。

## 未完成与下一步

只支持独立四LINE/native root及严格内平行/反平行plane；斜切plane、ellipse/其它组件、crossDefinition/STEP、modified-stage首次绑定仍未验。Datum无birth字段；真实模型和历史暂停提示迁移未验。P8.1 ARM64独立卷挂载/权限/迁移/验证备份/新目录恢复、P8.5综合真实模型验收未完成；production_validated=false，主状态103/57和P9.3/P9.5未勾保持。

本轮另外完成下一来源的实际实验：Box20×10×8中心斜切，4fixed side Generated+sameancestor、4actual轴Edge Generated及incident side匹配，UV/axis误差约3.55e-15mm；独立author四点薄体memory/STEP双向材料差0，STEP体积误差约4.14e-11mm³。vertical/cap-clipped/rim三种4LINE/4Vertex反例没有同一来源资格；生产解析仍unsupported_section_plane。175源开闭/current匹配core，208完整parent history/186工件manifest见[研究packet](../../.artifacts/p95-oblique-line-section-research-20261108/packet.md)。未新增pytest或生产修改，这些实验不计入467/2测试总数，也不授予斜切身份或功能。

下一条可直接执行动作是按[来源方案](../../.artifacts/p95-public-line-section-20261108/next-section-scope.md)补正式轴边资格与横截守卫、六正例/关键拒绝的native来源矩阵，并做公开链联验后再更新plane范围。完整开发目标继续active。
