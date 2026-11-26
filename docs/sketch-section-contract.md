# 真实 Section：单圆、完整 Ellipse 与四 LINE 公共链

当前支持单圆平行截面、完整斜切 Typed Ellipse 和四 LINE 闭环交线。单圆与四 LINE 的声明范围已通过公共链验收，见[单圆档案](archive/validation-p95-public-section-20261107.md)和[四 LINE 斜切档案](archive/validation-p95-oblique-line-section-20261108.md)。Typed Ellipse 已接入真实 CAD、公共 API 和编辑器，复杂融合样件与完整公共链的验收见下方边界及[开发计划](development-plan.md)。

## 公共结构与请求

`SketchConstraint.kind="model_section"` 使用专用 `section_source`，与 `projection_source` 互斥，`driving=true`、`value/positions/pattern=null`。`section_source` 严格采用 Circle、Typed Ellipse 或 Loop 三种结构之一。constraint ID 是共同 operation identity，没有额外公共 `operation_id`。

三种来源的公共字段为 `definition_id / part_id / source_feature_id / source_feature_created_at / design_version / topology_origin`。Definition、根体和目标 Sketch 使用创建身份。`part_id` 保存首次选择的同 Definition 未嵌套实例。Face reference、fingerprint 和 version 用于核对首次捕获目录。JSON 导入保留原捕获项目和导出修订的 `topology_origin`，并在新项目真实重算。

| Circle 与 Typed Ellipse 共享字段 | 约束 |
| --- | --- |
| source_face_key / component_source_key | 唯一实际 CYLINDER 父面与新 Section 曲线各有独立身份 |
| reference_id / fingerprint | 初次当前 Face 引用，须匹配版本、实例和 face 类型 |
| endpoint_source_keys | 严格空数组；周期缝 Vertex 不授予作者身份 |

Circle 关系的 `entity_ids` 严格为一个 circle。既有请求保持：

```text
section = {definition_id, source_feature_id, part_id, reference_id,
           fingerprint, design_version, entity_id, constraint_id}
```

Typed Ellipse 来源额外带 `curve_type="ellipse"`，关系的 `entity_ids` 恰含一个 ellipse，预览中新建的实体以 construction 模式返回。`component_source_key` 使用独立的 `ellipse` operation role。请求使用 Circle 的字段并增加判别字段 `curve_type`。

```text
section = {definition_id, source_feature_id, part_id, reference_id,
           fingerprint, design_version, entity_id, constraint_id, curve_type: "ellipse"}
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

`preview_sketch.section` 与 `projection` 请求互斥。目标 plane 和 origin 来自请求 Sketch 的独立有效 plane Datum。worker 为新草稿建立规范目标创建上下文，返回完整 canonical Sketch。Circle 和 Typed Ellipse 各增加一个实体和一个约束，Loop 增加四个实体和一个约束。新增实体均以 construction 模式返回。调用者采用并保存同一完整 Sketch，保留目标创建时间。新增后仍遵守每草图 64 个实体的预算，超过预算的请求在启动 worker 前拒绝。

## 来源范围与原生权威

当前接受同一 native Definition 内的独立普通拉伸根体。Circle 和 Typed Ellipse 的根轮廓是一个非 construction circle。Loop 的根轮廓由恰四条非 construction LINE 闭合。Circle 的目标法向须平行或反平行于实际圆柱轴，截面位于有限轴向区间内部。Typed Ellipse 使用穿过圆柱侧面内部的斜平面，要求原生结果恰有一个完整有效的周期 ELLIPSE。Loop 的独立有效 plane Datum 须严格穿过四条实际有限轴边的内部，可截出平行或完整斜切闭环。四 LINE 根覆盖标准 XY/XZ/YZ、反向拉伸、原点偏置、目标双轴旋转及斜或凹四边轮廓。

首次绑定重建 root 和 final，校验当前选中的唯一 CYLINDER Face 或四个唯一 PLANE Face 在两个阶段均有效且实际 `IsSame`，实例放置后的 Face 指纹也须一致。来源固定后按声明的 root output 重做 Section，消费者随后消耗 final 侧面时仍保留根体绑定。

`BRepAlgoAPI_Section` 必须完成。Circle 结果仅一个新完整 Circle：全 root Face/Edge 的 Generated/Modified 扫描和 `HasAncestorFaceOn1` 证明唯一父侧面，没有其它贡献；周期缝保持 untracked。解析圆心、半径、轴、周期与独立 frame/支撑重建须满足 1e-9 mm。

Typed Ellipse 同样使用原生历史和实际祖先证明唯一圆柱父面。工件须包含一个新建闭合椭圆 edge 和一个周期缝 Vertex。周期缝不授予端点身份。worker 检查实际中心、长短半轴和主轴在目标坐标系内的解析支撑及精度。平行或共面、端盖裁剪或接触、非完整椭圆，以及半轴之差不足以表示为椭圆的近圆截面均拒绝。

Loop 先以实际 `IsSame` 证明四个固定侧 Face 恰有四条共同轴边，每轴恰属两个不同侧 Face，且有唯一、互异的 native author key。plane 与每条实际 LINE 的交参须严格位于 `(first+1e-9,last-1e-9)`；单位轴方向与 plane 法向的点积须有限且绝对值大于 1e-12，这是近零数值守卫，不是允许倾角的产品阈值。

每条新 LINE 须由唯一固定侧 Face 的 Generated 和同一实际 ancestor 证明；每个新 Vertex 须由上述集合中唯一且实际 `IsSame` 的轴 Edge Generated，其两条 incident 新边的父侧 Face 恰为该轴的两个实际侧面。完整 root Face/Edge/Vertex 双 history 包含 untracked 成员；其它贡献、Modified、额外成员、歧义父项均拒绝。四条新边与四个新 Vertex 必须形成实际共享、连通闭合的 wire，装配保留原成员。共享 Vertex 只映射一次 UV；真实有限 LINE 支撑、轴交点与世界重建须满足 1e-9 mm。

新身份只取 operation、Definition/root/目标创建身份、Datum ID 和实际父面/轴边。尺寸、坐标、位姿、版本、mesh、最近匹配或枚举序号不命名来源；rim/common 不能借名为新交线。gp_Pln 的内部 ancestor-on-2 不充当作者 plane Face 身份。

## 求解、修改与消费者

serialized Sketch 本身不授予求解权威。CAD 在每次重算中重新解析全部派生成员，私有解析 ID 集须与全部派生 ID 精确一致。Circle 的中心和半径、Typed Ellipse 的中心、长短半轴和旋转都由原生几何锁定。Loop 使用四个现有 Fixed 物理锁，作者层仍只有一个组约束。Loop 求解后的每条实际 cq.Edge 先与原生 canonical 几何核对到 1e-9 mm，再返回 canonical 共享 UV，避免各边独立求端点时的舍入差异。

坐标/来源/组成员不可单独修改、拖动、修剪、复制或阵列；保留原组 constraint ID 时也不能同时重命名全部成员。每个 construction 标志可单独切换。删除 Loop 任一成员须删除整个四实体组及其关联约束；前端扩大删除范围时确认实际数量。普通作者几何和其它独立关系保持，遗留图纸引用由现有校验明确拒绝。

普通 equal/concentric 消费 Circle。四条普通 LINE 通过现有八个 end-to-start Coincident 消费 Loop 全部端点，再形成真实拉伸。两种链路的消费者依赖声明 root，并通过 CAD、保存 CAS、历史、JSON、fresh process、工程图和下载 STEP 验收。Typed Ellipse 的浏览器回归使用与构造椭圆同草图的普通非构造圆完成拉伸，构造椭圆本身不进入拉伸轮廓。来源缺失、作者重新创建或来源歧义，以及边界接触或无交线、实际类型或数量变化、求解冲突与非法采用，均失败并保护原版本和工程文件。

每次 linked preview 用私有 stdin 的新 32 字节 key 对完整 native 响应 HMAC；服务端先核完整性，再核来源、几何、报告、frame 与版本。key/MAC 不进公共 result、Project 或缓存。HMAC 保护可信签名后响应，不能命名拓扑，也不证明恶意 signer 的几何。四成员双份坐标篡改保留旧 MAC 的真实 API 拒绝已验收。

## 共享依赖与未完成范围

共享 Datum 修改触发受影响 Sketch、同 owner 的 `pattern.datum_id`、`draft.axis_datum_id` 和 `draft.neutral_plane_datum_id` 的 CAD 重算，包括没有实体消费者的草图报告。只改名称或编辑无依赖的 Datum 走元数据路径。删除受引用 Datum 时明确失败，允许同 ID、同位姿的原子替换。Datum 自身没有创建身份字段。

Typed Ellipse 的定向验收覆盖编辑器请求、来源锁定、保存重载、求解器重放、同草图有限消费者与原生薄片的 STEP 材料边界。独立 plane Datum 改变时沿用同一来源身份，椭圆几何和平面坐标系按真实 CAD 重算。跨项目 JSON 导入保留来源上下文并重建。私有 worker 回包篡改、派生几何直接编辑、来源作者身份篡改及同版图纸快照失配均被拒绝。实测范围和命令见[专用浏览器与有限消费者证据](validation.md#2026-11-25typed-ellipse-专用浏览器场景与有限消费者回归)、[Datum 关联性证据](validation.md#2026-11-26typed-ellipse-datum-修改的关联性与协议修复)和[私有回包与跨项目来源证据](validation.md#2026-11-26typed-ellipse-私有求解回包与跨项目来源回归)。

首次绑定限同一 Definition 的原生根体。导入 STEP 来源和只在后置修改阶段生成的侧面不支持首次绑定。Loop 拒绝轴向平行或数值不稳定的平面、端盖裁剪、端点接触、边界重合、歧义轴来源和额外贡献。Typed Ellipse 只接受完整原生椭圆，端盖裁出的椭圆弧及混合边均超出支持范围。

复杂融合样件的真实生产链及完整公共链仍待验。当前生产 `boolean` 缺少复现冻结 20° 和近圆样件所用的精确支线、顶端盖交线、工具体预切分与 B-rep 历史校验入口。现行严格 STEP reader 与圆柱 pcurve 恢复所覆盖的定向范围见[验证记录](validation.md#2026-11-25p95-step导入严格reader与圆柱椭圆pcurve恢复进入生产)。样件诊断、默认读回失败、原始候选及前后端椭圆半轴差精度边界见[当前验证](validation.md)与[原日期研究档案](archive/validation-p95-ellipse-research-20261108.md)。四 LINE 的 AI 提示和 mock-provider schema 的覆盖范围见[公共四线档案](archive/validation-p95-public-line-section-20261108.md)。

原单圆完整失败/HMAC修复、四 LINE 内部桥的历史矩阵和停止初稿分别保留于[单圆档案](archive/validation-p95-public-section-20261107.md)、[内部桥档案](archive/validation-p95-line-section-bridge-20261107.md)和[停止交接](archive/validation-p95-section-handoff-20261107.md)，这些是原日期源码时点。
