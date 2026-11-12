# 真实 Section：单圆与四 LINE 公共链

2026-11-08。单圆平行截面及四 LINE 公共链的来源、公开关系、私有求解授权、普通消费者、版本/JSON/绘图、前端与下载 STEP 已完成此前子阶段验收，证据见[四线档案](archive/validation-p95-public-line-section-20261108.md)。四 LINE 完整横截斜切扩展已完成子阶段验收：512个不同后端节点、前端994项/build、斜切与单圆各一轮真实 browser、独立 STEP 材料检查及最终汇合/独立审查均通过，完整证据见[斜切验收档案](archive/validation-p95-oblique-line-section-20261108.md)。P9.5整项仍未完成；P9.3验收状态与接续见[开发计划](development-plan.md)。

## 公共结构与请求

`SketchConstraint.kind="model_section"` 使用专用 `section_source`，与 `projection_source` 互斥，`driving=true`、`value/positions/pattern=null`。`section_source` 是严格 Circle 或 Loop union：不能混合两种字段。**constraint ID 是共同 operation identity**，没有额外公共 `operation_id`。

两种来源的公共字段为 `definition_id / part_id / source_feature_id / source_feature_created_at / design_version / topology_origin`。Definition/root/目标 Sketch 使用创建身份；`part_id` 保存首次选择的同 Definition 未嵌套实例。Face reference/fingerprint/version 是首次当前目录审计，不是跨版本的几何身份。JSON 导入保留原捕获项目/导出修订的 `topology_origin`，并在新项目真实重算。

| Circle 专属字段 | 约束 |
| --- | --- |
| source_face_key / component_source_key | 唯一实际 CYLINDER 父面与新的 Section Circle 身份，二者不同 |
| reference_id / fingerprint | 初次当前 Face 引用，须匹配版本、实例和 face 类型 |
| endpoint_source_keys | 严格空数组；周期缝 Vertex 不授予作者身份 |

Circle 关系的 `entity_ids` 严格为一个 circle。既有请求保持：

```text
section = {definition_id, source_feature_id, part_id, reference_id,
           fingerprint, design_version, entity_id, constraint_id}
```

| Loop 专属字段 | 内容与约束 |
| --- | --- |
| components[4] | 每项 `{entity_id, source_face_key, component_source_key, endpoint_source_keys[2], reference_id, fingerprint}`；按父 Face key 排序；每项的两新端点 key 按 key 排序 |
| endpoints[4] | 每项 `{endpoint_source_key, source_axial_edge_key}`；按新端点 key 排序 |

四实体、四 Face 引用、四父面、四父轴边、四新 component 和四新 endpoint 各自唯一；父角色与新角色、各角色类型互异。每个端点恰与两条边关联，完整组须构成一个连通度二闭环。`constraint.entity_ids` 严格等于规范 component 实体顺序，成员都是 LINE，邻边同端点的 UV 必须精确相等。Project 根据 operation、root/目标创建身份、父角色和 Datum 重新计算全部新 keys；合法 key 格式或一份坐标副本不能替代实际原生来源。

Loop 请求显式保留实体与 Face 的配对，允许任意请求排列：

```text
section = {definition_id, source_feature_id, part_id, design_version,
           constraint_id, face_references: [
             {entity_id, reference_id, fingerprint},  // 恰四项
             ...
           ]}
```

`preview_sketch.section` 与 `projection` 请求互斥。目标 plane/origin 只取请求 Sketch 的独立有效 plane Datum，没有第二套平面参数。新草稿由 worker 建立规范目标创建上下文；响应是完整 canonical Sketch，Circle 增加 **1 entity /1 constraint**，Loop 增加 **4 entities /1 constraint**，初始均为 construction。调用者采用/保存同一完整 Sketch，不能只拼接实体或重建目标创建时间。新增后的整草图仍遵守 64 实体预算；61+4 的请求在启动 worker 前拒绝。

## 来源范围与原生权威

当前只接受同 native Definition 的独立普通 extrude root：Circle 是一个非 construction circle；Loop 是恰四条非 construction LINE 的单闭合轮廓。Circle 的目标法向仍须平行/反平行于实际轴，截面严格处于有限轴向区间内部。Loop 支持平行截面及完整横截斜切：独立有效 plane Datum 必须严格穿过全部四条实际有限轴边的内部。四 LINE 根覆盖标准 XY/XZ/YZ、反向拉伸、原点偏置、目标双轴旋转及斜/凹四边轮廓；不接受切到端盖或改变闭环父角色的截面。

首次绑定重建 root/final，核当前选中的唯一 CYLINDER 或四个唯一 PLANE Face，在两个阶段唯一且实际 `IsSame`；实例放置后的当前 Face 指纹也须一致。来源固定后始终按声明 root output 重做 Section。普通消费者后来消耗 final 侧面，不使已存关系换源；新捕获仍要求当前四面与 root 实际相同。

`BRepAlgoAPI_Section` 必须完成。Circle 结果仅一个新完整 Circle：全 root Face/Edge 的 Generated/Modified 扫描和 `HasAncestorFaceOn1` 证明唯一父侧面，没有其它贡献；周期缝保持 untracked。解析圆心、半径、轴、周期与独立 frame/支撑重建须满足 1e-9 mm。

Loop 先以实际 `IsSame` 证明四个固定侧 Face 恰有四条共同轴边，每轴恰属两个不同侧 Face，且有唯一、互异的 native author key。plane 与每条实际 LINE 的交参须严格位于 `(first+1e-9,last-1e-9)`；单位轴方向与 plane 法向的点积须有限且绝对值大于 1e-12，这是近零数值守卫，不是允许倾角的产品阈值。

每条新 LINE 须由唯一固定侧 Face 的 Generated 和同一实际 ancestor 证明；每个新 Vertex 须由上述集合中唯一且实际 `IsSame` 的轴 Edge Generated，其两条 incident 新边的父侧 Face 恰为该轴的两个实际侧面。完整 root Face/Edge/Vertex 双 history 包含 untracked 成员；其它贡献、Modified、额外成员、歧义父项均拒绝。四条新边与四个新 Vertex 必须形成实际共享、连通闭合的 wire，装配保留原成员。共享 Vertex 只映射一次 UV；真实有限 LINE 支撑、轴交点与世界重建须满足 1e-9 mm。

新身份只取 operation、Definition/root/目标创建身份、Datum ID 和实际父面/轴边。尺寸、坐标、位姿、版本、mesh、最近匹配或枚举序号不命名来源；rim/common 不能借名为新交线。gp_Pln 的内部 ancestor-on-2 不充当作者 plane Face 身份。

## 求解、修改与消费者

serialized Sketch 本身不授予求解权威。CAD 在每次重算中重新解析全部派生成员，私有解析 ID 集须与全部派生 ID 精确一致。Circle 三个物理参数精确锁定；Loop 是四个现有 Fixed 物理锁，作者层仍只有一个组约束。Loop 求解后的每条实际 cq.Edge 先与原生 canonical 几何核对到 1e-9 mm，再返回 canonical 共享 UV，避免各边独立求端点时的舍入差异。

坐标/来源/组成员不可单独修改、拖动、修剪、复制或阵列；保留原组 constraint ID 时也不能同时重命名全部成员。每个 construction 标志可单独切换。删除 Loop 任一成员须删除整个四实体组及其关联约束；前端扩大删除范围时确认实际数量。普通作者几何和其它独立关系保持，遗留图纸引用由现有校验明确拒绝。

普通 equal/concentric 消费 Circle；四条普通 LINE 通过现有八个 end-to-start Coincident 消费 Loop 全部端点，再形成真实 extrusion。消费者依赖声明 root，并通过 CAD、保存 CAS、历史、JSON、fresh process、工程图和下载 STEP 验收。来源缺失/重建/歧义、边界/无交线、实际类型或数量变化、求解冲突与非法采用均失败并保护原版本和工程文件。

每次 linked preview 用私有 stdin 的新 32 字节 key 对完整 native 响应 HMAC；服务端先核完整性，再核来源、几何、报告、frame 与版本。key/MAC 不进公共 result、Project 或缓存。HMAC 保护可信签名后响应，不能命名拓扑，也不证明恶意 signer 的几何。四成员双份坐标篡改保留旧 MAC 的真实 API 拒绝已验收。

## 共享依赖与未完成范围

Ellipse公共链未开放。2026-11-08近圆1e-4rad原生3D ELLIPSE的默认planar pcurve转成长轴Circle，memory/STEP材料超原预算；共享profile/STEP的安全Copy、精确planar pcurve与准确性质修复已实施，2026-11-09新源44文件969项完整回归通过。typed消费者的原生Boolean仍丢侧材：2026-11-10解析/正式边覆盖诊断确认20°缺一条延伸分支edge，near-circle两条延伸分支均缺。2026-11-10后续共用seam Vertex候选已使20°两cliparc实际入图，Fuse的唯一Modified后代和最终precise/STEP材料及支持样本进入原预算；raw阶段仍失败，near-circle原样STEP未过，完整浮点区间、正式typed公共链仍未验。独立冻结audit因并行生产hash变化exit1保留；不能当作当前生产同源通过，详见[当前验证](validation.md)。1e-6rad低于现有半轴差表示规则，1e-8rad实际Circle超plane精度，不能自动互换。前后端普通Ellipse表示现在同为 `major_radius > minor_radius +1e-9`，前端三边界与997case/build已核；完整[研究与原失败](archive/validation-p95-ellipse-research-20261108.md)保留。

共享 Datum 修改按实际 Sketch 和同 owner 的 pattern.datum_id、draft.axis_datum_id/neutral_plane_datum_id 触发真实 CAD 重算，含无实体消费者的报告；名称与无依赖 Datum 使用元数据路径。单独删除被引用 Datum 失败；同 ID/同位姿原子替换允许。Datum 没有 birth 字段，不能宣称创建身份保护。

Circle 斜切产生的 ellipse/elliptical arc Section、其它曲线/组件、跨 Definition、导入 STEP、modified-stage 首次绑定仍未支持；Loop 继续拒绝与轴方向平行的平面、cap-clipped、端点 touch、rim/common、plane 近乎平行于轴而数值不稳定、歧义 solver-weld 轴源及额外贡献。四 LINE 斜切沿用现有来源 schema/API、求解授权和前端交互，本阶段没有前端生产代码变更。AI 提示/技能和 mock-provider 严格 schema 已同步，真实模型及历史暂停任务提示迁移未验。内部来源桥与公共 API 采用同一权威，不增加独立 Section 缓存或其它几何库。

原单圆完整失败/HMAC修复、四 LINE 内部桥的历史矩阵和停止初稿分别保留于[单圆档案](archive/validation-p95-public-section-20261107.md)、[内部桥档案](archive/validation-p95-line-section-bridge-20261107.md)和[停止交接](archive/validation-p95-section-handoff-20261107.md)，这些是原日期源码时点。
