# 单circle公共 Section 链逐轮验证

日期：2026-11-07。单圆公共链已完成子阶段验收；以下保留各次运行的原始状态和失败。接续见[开发计划](../development-plan.md#当前接续点)，严格范围见[Section契约](../sketch-section-contract.md)。原内部来源桥与Datum修复见[前阶段档案](validation-p95-section-20261107.md)。

## 初始实现与协议检查

root负责service/drawing/agent/文档，core负责domain/sketch_section/sketch_projection/sketch_solver/cad，API子代理负责真实API/材料/历史/协议矩阵，前端子代理负责schema/API/Face选择/采用/共享guards/unit/browser。整个目标active，P9.3/P9.5均不勾选。

实际命令与结果：

```sh
sh scripts/test-backend.sh -q backend/tests/test_sketch_section_protocol.py --junitxml=.artifacts/p95-public-section-20261107/root-protocol-initial-junit.xml > .artifacts/p95-public-section-20261107/root-protocol-initial.log 2>&1
sh scripts/test-backend.sh -q backend/tests/test_sketch_section_protocol.py backend/tests/test_sketch_projection_contract.py backend/tests/test_sketch_curve_projection_contract.py --junitxml=.artifacts/p95-public-section-20261107/root-protocol-shared-junit.xml > .artifacts/p95-public-section-20261107/root-protocol-shared.log 2>&1
```

分别exit0、25passed/3.30s与85passed/3.49s。25包含于85，distinct85；它们是service恢复/报告边界与drawing关系索引检查，不是真实native来源/STEP验收。之后root增加DOF、strict boolean count拒绝，专用文件现27节点待重跑。实现并行期间执行，未声称这些epoch全app源码终态冻结。[命令元数据](../../.artifacts/p95-public-section-20261107/root-protocol-epochs.json)、[初log](../../.artifacts/p95-public-section-20261107/root-protocol-initial.log)、[联合log](../../.artifacts/p95-public-section-20261107/root-protocol-shared.log)保留。

[source-open](../../.artifacts/p95-public-section-20261107/source-open.json)记录本轮开场app/frontend摘要，[service变更前](../../.artifacts/p95-public-section-20261107/root-service-before.py)、[原接续](../../.artifacts/p95-public-section-20261107/plan-continuation-before.md)、[原当前验证](../../.artifacts/p95-public-section-20261107/validation-before.md)保留。它们不是测试开闭源码一致声明；最终矩阵将各自保SHA时点。

## 公共 API、worker 缺口与最终跨端实跑

API首次两probe使用Section缺省projection_source=None的测试断言，与模型序列化省略空字段不一致，原失败保留；继承runner最初漏sketch_fixtures.py的AST本地闭包，原matrix明确exploratory，未补造before。两个边界假设后来按真实行为验收：saved target别的created_at被规范回stored creator；同ID/samepose Datum原子替换可保持真实材料，但没有Datum birth字段。这两条原错误“必须422”失败保留，不变成产品新规则。

完整API探索epoch `api-matrix-01` 为51passed/3failed446.13s：除上述两边界假设外，真实native worker输出同时改entities和sketch.entities center+0.1仍HTTP200可采用，是实质响应门缺口。原输出/请求/HTTP200保留。Root增加每次linked preview私有stdin fresh32Bkey与trusted native signer完整结果HMAC，先核/移除MAC再做source/version/report/entities语义门。真实双center/radius篡改旧MAC2passed22.27s；两个边界正确行为2passed25.48s。旧投影协议的假worker用有效MAC返回非法结构，仍实际走source/report语义拒绝；新增四private-response检查覆盖missing/nonstring/replay/nonobject。没有第二CAD构建、缓存或持久API字段；MAC不授拓扑来源，不能证明恶意签名进程输出的几何。

最终专用API：**55不同节点/438.10s**，0fail/error/skip，34份app/test/helpers/script开闭/当前SHA相同，[摘要/真实命令](../../.artifacts/p95-public-section-20261107/backend-api/api-final-55.summary.json)、[handoff](../../.artifacts/p95-public-section-20261107/backend-api/handoff.md)。24实际memory/STEP/fresh材料检查双向差、volume/bbox误差全0；Section物理最大1.7763568394002505e-15mm，15Section/7drawing记录、12实际STEP/3HTTP PDF及51拒绝回执；1982工件SHA/size独立核验，[manifest](../../.artifacts/p95-public-section-20261107/backend-api/manifest.json)。所有旧epoch/失败完整保留。

Root共享首完整141中140passed/1failed29s，原并发test_sketch_interaction包装器仍3参数，新增Section可选第4参数导致TypeError；仅同步包装器和原委托调用，不改变生产。postfix141passed31.10s；后HMAC及四private-responsecase最终**145passed/31.09s**（精确JUnit见result），34源开闭一致，[命令/XML/节点](../../.artifacts/p95-public-section-20261107/root-shared-auth-guards-final/result.json)。31新Section协议+旧projection/curve协议+interaction/domain，不累加初25/85或中间141。

Core原156passed140.59s由44Sectionruntime+35内部source+24LINEruntime+30Circle/ARC runtime+23Circularsource构成；AST审查原runner遗漏auth_helpers与test_sketch_features，实际无conftest。只重验58source闭包33份源码，58passed66.59s；98纯runtime原epoch保留。后HMAC新增2实际native CLI签成功/错误、双坐标/重放和unsigned兼容，46passed24.94s/29源开末当前一致。最终core不同节点158=46+54未变native runtime+58source，pre/post HMAC源码时点分列，不能累加重复运行或伪称原156全部为post-HMAC。[完整handoff](../../.artifacts/p95-public-section-20261107/backend-core/handoff.md)与各summary保留。9材料双向差0，volume最大4.547473508864641e-13mm³。

前端最终unit **947/40files/3.18s**、build **2.00s**，24新case；定向127仅初验不累加。[最终source/命令/XML](../../.artifacts/p95-public-section-20261107/frontend/handoff.json)。原28误算已更正保留；core低层Project.model_dump nullable字段不是HTTP envelope，最初完整API checker拒绝保留，随后同次真实HTTP及browserHTTP完整previewSketch/schema门通过，回放transport明确为mock fetch而源response真实。

Browser1通过但没有采用重算ordinary的补强截图；2 fit控件scope错误、3外部Google字体load超时、4newProject异步ID/race、5流程通过但运行期间service/solver新增MAC令SHA漂移，均保XML/trace/log/source。只修E2E定位与等待真实POST项目ID、abort外部font走现有CSS系统回退，不改生产字体/设计。最终**browser6 1case46.5s/report50.4s/wall50.806s**，0fail/error/skip，全部app/frontend/E2E开闭/当前相同；64frontend/src仍与最终unit相同。[最终handoff](../../.artifacts/p95-public-section-20261107/frontend/handoff.json)及[完整失败记录](../../.artifacts/p95-public-section-20261107/frontend/validation.md)。两图已子代理实目检，root另实目检R10图，显示Section/ordinary同半径、同心/等半径/REF标签清楚，控件禁用；QA使用系统回退字体。

Browser6两下载STEP不导入app、独立makeCylinder参考：R8/H8 volume1608.4954386379743、bbox[-8,-8,0]到[8,8,8]；R10/H8 volume2513.2741228718346、bbox[-10,-10,0]到[10,10,8]。均valid1solid，双向Boolean差0；SHA97a342cf…/680da104…在handoff完整，browser5先验不累加为final6新文件结果。所有测试服务结束，8000/5173无监听。

## 旧 major-arc 断言的实际审查

Root两旧HTTP文件pre-HMAC59passed/533.10s，[原epoch](../../.artifacts/p95-public-section-20261107/root-projection-http/result.json)。post-HMAC为**58passed/1failed494.75s**，[原失败](../../.artifacts/p95-public-section-20261107/root-projection-http-auth-final/pytest.log)与[完整命令/XML](../../.artifacts/p95-public-section-20261107/root-projection-http-auth-final/result.json)。失败仅test_linked_curve_consumer_radius_history_json_cas_and_real_material[major-arc-chord]强制consumer后root source key彻底不存在，不是求解/STEP失败。

只读audit确认所选真实root top Arc中心z4、range270°，不是bottom。未改node一次复现；同一次build context的root/final：root Edge unique，final一个source carrier为ambiguous且非原root.IsSame，处于两真实CYLINDER Face（z0–4/4–6）的共享边。memory/STEP单solid BRep/BOP valid，独立major-segment H6双向材料差0、bbox误差0、STEP体积误差2.092e-11mm³。key存在不等于当前可唯一root来源，合同已有unique/IsSame门正确。只修测试要求“不得有unique carrier”，保留真实join seam的ambiguous拒绝及已存关联按declared root恢复；同一函数三个consumer参数将单独终验替代原59中的这3，不无理由重跑其它56。原失败与只读形状/历史证据保留；不能以跨fresh-build TShape比较替代同build历史证明。

## 四LINE 下一来源 packet（只读研究）

[packet](../../.artifacts/p95-section-line-research-20261107/packet.md)与独立脚本/工件，不改production/tests。最终2.7075s，5正样件20新LINE/20新Vertex、完整130 root Face/Edge/Vertex双history；每新Edge unique侧Face Generated和same ancestor，每新Vertex unique轴向Edge Generated，邻边actual IsSame共享。plane/width/depth/height/anti-plane/作者顺序角色稳定，10memory/STEP薄片双向材料0、volume最大5.684e-14mm³。真实5e-7 solver-weld样件轴向来源ambiguous，正确拒绝新endpoint。epoch1/2初失败保留，fault仅artifact脚本改copy防共享cache污染；26app开闭/current相同。此packet不是正式来源适配器/公开支持，operation group/共享endpoint合同仍待实施，不能借单Circle constraintID当四边共同操作。


## 最终收尾与独立证据审计（2026-11-07）

旧消费者断言仅改为禁止 unique carrier，完整三个参数 **3passed/85.74s**，33源开闭一致；命令/XML见[结果](../../.artifacts/p95-public-section-20261107/root-major-arc-postfix/result.json)。实际旧Circle/半圆missing、major ambiguous共享seam及原失败详见[只读审查](../../.artifacts/old-major-arc-audit/README.md)：四样本、15次材料比较双向差0，最大volume1.0163603292312473e-10mm³、bbox1.959434878635765e-15mm，110文件清单全核。旧post-HMAC59中只以新3替代原同函数3，留下未改56；不是把58/1失败改名为整轮成功。

[root checker](../../.artifacts/p95-public-section-20261107/final-audit/checker.py)独立审计417不同native/protocol/API节点=145+158+55+59，原生/公开服务pre/post HMAC范围分开；API1982/旧审查110文件size/SHA、各guard与实际下载STEP/截图身份全核。Vitest947是同次suite的947个参数调用，其JUnit有9个显示名称碰撞，不能据显示名去掉合法调用。所有根checker自检修正均记在[说明](../../.artifacts/p95-public-section-20261107/final-audit/README.md)，没有改变生产或旧测试结果。验收时26app实际源码按精确SHA留在final-audit/app-source-snapshot，供后续演进按epoch复查。

Agent/机械技能/root与frontend README已同步公开Section范围；初审发现并修正旧“其余交线未实现”和request/constraint互斥歧义。最新离线既有provider/schema/task **43passed/5.73s**，其中20与shared重合，后端并集440。36源开闭/current一致；26app相较browser6仅agent提示文本改变，AST证明其它执行代码相同。完整argv/节点/初审/终审见[prompt packet](../../.artifacts/p95-public-section-20261107/prompt-final/packet.json)。没有真实模型调用或凭据读取；历史暂停任务保留原system message，未迁移提示。该新prompt epoch不能声称包含在旧native/browser全app SHA中。

当前单circle公共子阶段完成，P9.3/P9.5仍未完成、主状态103/57不变。下一步实施四LINE内部正式来源桥和共享operation/endpoint角色；不凭只读原型开放公开功能。ARM64 P8.1独立卷/P8.5综合验收与production_validated=false仍是原限制。
