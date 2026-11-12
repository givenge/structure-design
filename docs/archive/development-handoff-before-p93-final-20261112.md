# P9.3最终验收前接续原文

归档日期：2026-11-12（Asia/Shanghai）。以下保留原计划当时的待验状态与失败，后续完成状态见[当前计划](../development-plan.md)。

## 原当前接续点


- **主状态**：goal“完成P9.3开发”active；P9.3/P9.5仍为`[ ]`，103个主任务/57完成。P9.3尚缺旋转实例literal trim、四族最终browser/download及公共链少数完整支撑/exact-Q补证；不能以材料或UI通过替代几何门。旧来源/失败见[生产接入前归档](development-handoff-before-smooth-production-20261112.md)及[11月10–11日验证](validation-p93-20261110-11.md)。
- **已验旧范围**：模板及普通Prism/Revol、Vertex/派生端点/圆心、面分裂/合并/消失、导入件替换、普通Ellipse/Spline消费者、有限多段修面Prism、Circle近Z扫掠与相应公共/browser/下载保持原日期证据。单Vertex多直接后代已有Mac与Linux amd64/Python3.12用户态正式构建/应用/STEP材料验收。静力使用同版冻结坐标区域，不声称Face key自动重绑定。
- **平滑生产保存已过**：三/四smooth默认reader各1 passed/7.96s、12.46s；degree11新样件1 passed/23.38s；四cubic n10双span1 passed/39.98s及h12 n9双span1 passed/26.12s。均有26正式绑定、8Q差0、12Edge/6Face/24活动PCurve、literal trim/方向wire、实际parser/cache/参数域和scalar/双向材料证据。Taylor/微有理单位权重STEP副本近似全部计原1e-9mm预算，原native不改；2Vertex读回公差升至1e-5mm保持如实。见[cubic报告](../../.artifacts/p93-smooth-public-cubic-reader-20261112-01/report.md)与[h12报告](../../.artifacts/p93-smooth-height12-degree9-reader-20261112-01/report.md)。
- **公共生命周期已过，独立补证进行中**：三/四ruled公共1 passed/9.52s、15.09s，三smooth1 passed/53.98s；四smooth four-02已过前段而h12失败，修n9后仅恢复末段four-05为1 passed/10.50s。两孔/十标注/变参/JSON再编辑/作者替换/CAS/权限/history与原STEP字节均有证据。四smooth两PDF38页、直纹四PDF76页已渲染/视觉检查。四smooth新两孔各几何尚补完整support，已有材料不重验；三ruled公共initial/未消费作者重建两个exact-Q缺口待新写出证明。
- **实例出口通过，完整world门未过**：四平移model/CNC/static出口与实际格式边界5 passed/14.12s、两旋转出口2 passed/9.23s；四required失败guards4 passed/2.41s，SHA闭合。正式Copy/Transform全映射、target副本原world Q恢复、bounded-17及全部requirements绑定已实现。唯一完整world reader首轮1 failed/7.18s：Q/26绑定/全world支撑已过，原Edge21/start [0,1]被reader投影成[9.42055e-17,1]，literal门必须保持。正对STEP副本的expanded degree1 basis+原literal TrimmedCurve补完整误差证书，尚未新的完整reader通过。见[出口报告](../../.artifacts/p93-final-export-ports-20261112-01/report.md)。
- **严格下载与browser补缺**：旧三/四ruled original/hole各有1ULP Q变化，旧helper空间双射不能证明exact Q；原失败/旧空间收据保留，production已按实际格式保Q。default same-native仍要求全部Q exact；独立Boolean新增点缺同源身份，仅按空间预算且标明身份未证，原root继承Q保持exact。Cylinder helper已补实际有限UV域/活动PCurve的轴向映射残差和实际求值界，真实两失败Cylinder补证1 passed/2.32s、负例2 passed/2.90s，freeze SHA a95a6df6e646d3df3bb6dd3ea73284cc524023aa85c2e77287926afbec0e29b1。四族browser等待生产源码稳定后顺序完成；报告见[浏览器目录](../../.artifacts/p93-multi-loft-browser-20261112-01/report.md)。
- **入口/命令**：`step_export.py`、`step_chart.py`、`cad.py`、`topology.py`、新chart/来源/公共测试、`multi-weld-loft.pw.ts`及增量选择器。先`make test-plan FILES='本次文件'`，受当前Xcode许可exit69影响时用等价`python3 scripts/ci_changed_tests.py --files ...`；后端一律`sh scripts/test-backend.sh`隔离Store。各报告保留实际argv/JUnit/SHA。已合格旧节点不重复；degree11旧evaluator epoch仅做stored-basis纯数学补证。
- **运行/环境**：smooth_reader负责world literal trim，p93_audit负责独立coverage/ledger，ruled_public等待源码稳定后跑四族单worker browser。当前无live browser server；后续任务状态及终态更新本节。未接受Xcode许可；无公开部署、迁移、真实库/凭据访问或全量/solver矩阵；P8.1/P8.5未完成，production_validated=false，Podman VM保持stopped。
- **下一动作**：完成world STEP副本trim证书与唯一新完整reader；生产freeze后恢复四browser（显式P93_MULTI_STRICT_HELPER），核每轮实际STEP/PDF/实际域embedding。并行补four-public缺少savedBRep的必要geometry reader，复用合格材料；修三ruled公共两exact缺口。最终stored-evaluator SHA补证和逐条A/B审计全部通过后才勾P9.3并收尾goal。


## 原P9.3主条目

- [ ] **P9.3 稳定几何引用**：改进面/边、拓扑顶点及特征来源在参数重算、历史编辑和导入几何修改后的恢复；补边端点、圆心等派生点的语义身份，以 P9.3-A 解锁所用来源的下游开发，并在 P9.3-B 与 P9.5 投影、P9.7 基准和 P9.9 测量联验；圆角消耗顶点或派生点不唯一时明确失效，不吸附最近点。保留来源关系、失效原因及下游影响列表。验收覆盖拉伸尺寸变化、圆角、阵列、面分裂/合并及导入件替换；区分唯一恢复、目标消失和重复/近似目标歧义。无法唯一匹配时要求重新选择，禁止静默就近绑定；历史修订、草图、配合、图纸及分析选择均须保持各自来源。 **进行中**：模板stock/sheet_blank/shell/lid及局部孔柱、筋肋、开口、法兰、CNC/板切孔作者来源，普通Prism/Revol/受限sweep、两截面四LINE solver-weld loft，以及Vertex/派生端点/解析圆心已有分阶段真实CAD/STEP与下游证据；完整旧来源与消费者进度见[原条目归档](development-handoff-before-native-history-20261110.md#原主条目与内部节点)。变参、作者替换、cache、JSON新目录恢复、历史字节、分裂/合并/消失及失败原子保护按各子集保留。2026-11-10补普通Ellipse/Spline cap/边/侧面消费者、平行LINE投影REF实际测量；真实四棱锥单Vertex多直接后代现已用固定原生枚举修复并通过Mac与Linux amd64/Python3.12用户态正式构建/应用/材料/STEP验证，平台边界见顶部。多截面loft原生材料修复7节点通过；旧严格STEP失败保留。2026-11-11一个initial新标准表示已保原Q/支撑/材料，实际evaluator、窄签名别名及原生最终绑定分别补证通过；完整三/四截面族、生产writer及跨端正例仍待完成。前期多段调查invalid结论保留；本轮真实多段修面有限公共Prism来源/消费者已通过，详见顶部；多截面loft严格STEP/公共生命周期仍未完成；Circle近Z族后端来源/消费者及独立browser/五份实际下载已完成子阶段验收。静力现用版本冻结坐标区域，不能声称已有Face key重绑定。全部声明验收通过后才勾主项，typed Ellipse Section按P9.5独立扩展，当前证据/运行任务/下一步见顶部。

## 原A/B节点


以下为 P9.3 内部验收节点，不另增主任务或提前勾选 P9.3。解锁按声明的来源/特征/变化范围逐项进行，不以整个 P9.3 完成为下游的前置条件。

| 节点 | 通过条件 | 解锁与当前状态 |
| --- | --- | --- |
| P9.3-A：受限来源核心可供消费 | 为具体来源子集记录支持的特征、face/edge/vertex/派生点类型及允许的重算变化；真实 CAD/STEP、创建身份、版本/JSON/历史、单位/坐标、唯一恢复及分裂/合并/消失/歧义拒绝有对应证据，原输入和有效工件受保护。未知来源继续明确失效。此节点不要求尚未实现的投影、构造或测量界面先完成。 | P9.5投影、P9.6历史、P9.7基准、P9.9关联测量及后续组件/图纸可在该子集内开始。已验收的四LINE Prism、两截面四LINE loft端盖/截面边等来源可复用；2026-11-10三/四截面原生材料修复已有7节点证据，但严格STEP仍超原预算，当前不解锁其跨端子集；无 innerWire shared-arc/开放两 LINE XZ elbow sweep 的 cap/side face 与 ambiguous joint edge 现可按各自受限范围复用；该 sweep 不提供唯一 joint endpoint，innerWire 和其它路径不在其证据范围。基础二维工具、无持久引用的量测与参数表达式可独立推进。 |
| P9.3-B：声明范围与消费者联验收尾 | 完成 P9.3 任务声明的其余来源范围（含其它未验收 sweep、多段修面、真实单Vertex多直接后代），并在已有 A 子集上联验草图投影、关联基准、测量及受影响的配合/图纸/分析选择；逐项证明来源、失败原因、下游影响和历史保持。 | 受限 shared-arc/open two-LINE sweep 子阶段已完成；真实多后代 Vertex 的Mac及Linux amd64用户态原生/应用/STEP验证已通过；多段修面的有限公共Prism来源/消费者已通过；其它声明范围仍未完成。依赖相关消费者的实际可用子集；P9.5/P9.7/P9.9不等待B才启动。全部声明范围及对应联验通过后才勾选主P9.3。其它任务新增的曲面/编辑能力按各自范围扩展A，不无限扩大本项收尾条件。 |

下一位接续者先在对应验证记录确认 A 的具体范围和源码基线；已有范围不重新等待，超出范围先补验收。P9.3-B 的缺项继续在主 P9.3 下追踪。

