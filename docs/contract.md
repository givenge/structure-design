# 当前开发契约：单一模型

> 项目处开发初期，只维护一套当前 Project 模型和一套当前 API 契约，直接随开发修改；不为旧 API/设计 JSON 增加读取转换、双写或其他兼容逻辑。当前唯一产品契约为 `schema_version: "1.0"` 与 `/api/v1`；`current_version` 表示项目设计修订，不表示产品版本。早期 `/api/v2` 原型及 Project 转换器已移除。历史验证记录仅说明当时的实现事实，不是运行接口或兼容目标。任务顺序见 [开发计划](development-plan.md)。

`schema_version` 标识当前 Project 结构；项目仍在开发期，字段与行为可以直接演进，不承诺旧 JSON 可继续读取。SQLite 结构号只用于本机运行数据升级，升级前先备份并验证，不能据此推导旧产品格式兼容。

当前文件索引会随 Project 修订保存，读取和下载校验文件大小与 SHA256；备份清单校验复制时的字节。真实 STEP 数量/体积回读另有验收证据。

## 材料、制造与BOM（P1.2）

- `MaterialSnapshot` 包含材料/牌号/状态、工艺、适用数据范围、密度（g/cm³）、弹性模量（MPa）、泊松比、强度允许值、测试条件、说明、价格和来源。目录只读返回；项目存入的是所选记录的副本快照，后续目录变化不能改写历史版本。
- `MaterialSource` 的公开厂家/参考数据要求 URL、获取日期和 SHA256；用户录入可没有公开来源。`MaterialPrice` 需要三字母币种、有效日期和独立来源。
- `ManufacturingSettings` 将工艺与同工艺材料快照绑定，保存在 `PartDefinition.manufacturing`；新参数化零件可从项目默认工艺/材料匹配目录快照。选择材料时，工艺由目录记录确定，历史修订不会随目录变化。
- 钣金零件可在 `ManufacturingSettings.sheet_metal_bend_data` 冻结用户提供的材料牌号、板厚、内弯半径、K 因子、资料标题/修订/URL/获取日期。它必须与零件材料牌号匹配；生成展开图前还须与显式平板厚度、法兰半径匹配。系统不从 STEP B-rep 推断这些数据。
- 当前目录含 18 条带来源材料记录。工艺目录逐项描述已实现范围：注塑外壳模板、CNC 三轴顶面铣钻、钣金 90° 折弯与 DXF、FDM 单件定向 STL 及阈值检查；描述不代表超出列明范围的工艺验证。
- `GET /projects/{id}/bom?version=N` 必须指定版本。制造件单位质量为同版 `geometry.parts[].volume_mm3 × density_g_cm3 / 1000`，总质量按当前活跃实例数相乘。参考包络、无实例定义，以及因抑制或活跃 Boolean 消耗而不参与当前实体的定义不计入；采购件没有实测质量时，或材料/密度/同版 CAD 体积缺失时返回 `null`，只累计已知质量并将 `mass_complete` 置为 false。每行原料成本保留其币种，不换汇，也不是制造报价。
- FDM 质量按完整 CAD 体积和基材密度估算，明确警告未扣除填充/工艺孔隙。缺少来源的数据保留为空；典型拉伸/屈服值不当作设计允许值，未提供允许值时不计算安全系数。

当前实现只有 `/api/v1` 产品路由，提供项目、任务、材料目录与文件接口。不存在第二套 Project 路由或旧格式转换入口。所有项目接口都必须检查会话与项目成员权限。

数据库结构版本为6，包含账号、会话、项目成员、持久任务、任务事件、步骤、统一分析记录和项目归档记录；`analysis_type` 当前取 `dynamics` 或 `static`。数据库结构变更是本机运行数据管理，不等于产品接口或设计数据格式版本。涉及数据库修改时，先通过项目备份工具创建并验证备份；设计快照提交仍要求 `current_version == expected_version + 1`。

## 后续契约规则

- 契约只有一套当前模型和接口；直接修改当前模型、调用者与测试，不设计旧版读取、转换或双写。
- P1.3 的 `apply_design_changes`、版本 CAS 与幂等摘要是当前写入事务边界；候选应用应复用它。P1.6 已将 Agent 工作流保存为持久任务；设计快照、操作审计、写步骤完成和事件在同一事务提交。
- 编辑器写操作先暂存；顶部“保存版本”以一个 `apply_design_changes` 原子提交为单一设计修订，并按批次最多执行一次 CAD 重建。版本冲突会加载最新 Project，同时保留本地草稿并禁用旧基准重试；几何校验失败也保留草稿和已保存修订。已暂存命令支持独立撤销/重做和本机浏览器恢复，存储失败会提示；未暂存的弹窗/画布编辑仍可能在刷新或崩溃时丢失。Agent 持久任务、导入、历史恢复和候选应用保留各自明确的事务提交。
- P1.4 参数锁与人工接管：锁记录绑定当前 Project 快照；AI 不能改变用户锁定的参数。人工保存编辑或调整锁会暂停 AI；未保存草稿期间，前端也会阻止启动或恢复 AI。只有显式恢复请求才能解除暂停，恢复时先提交一个只更新协作状态的版本，再从该最新版本处理新指令。
- Agent 长任务通过ID返回状态与递增事件，并支持暂停、取消、继续；分析/文件绑定来源设计、材料、装配和工况，不接受过期结果冒充当前结果。
- SQLite数据库结构版本使用独立迁移标记，不能把数据库升级当成Project或CAD协议已经升级。

## 当前主写入 JSON 与单位

所有 JSON 使用 snake_case，`schema_version: "1.0"`。内部尺寸 mm，质量 g，体积 mm³。

### 命名参数与尺寸绑定（P9.6）

Project保存`named_parameters`（最多100项）与`parameter_bindings`（最多200项）。命名参数为`{name, expression, unit, value}`：名称为最多64字符的ASCII标识符，不与单位/Python关键字重名，也不使用`_unit_in`内部名称或`_dimension_`前缀；表达式最多512字符/128语法节点，只接受十进制数、参数名、显式尺寸引用、单位、括号、正负号和`+ - * /`。支持`20 mm`或`20 * mm`、`span / 2`；带单位数值是一个完整量，`area / 5 mm`解释为`area / (5 * mm)`。输出单位为mm/cm/m/in/deg/rad/scalar，内部量以mm/deg计算，scalar为无量纲。加减要求相同维度；乘除保留维度，最终须与声明或目标维度相同。不支持调用、属性、索引、幂或任意代码；未知参数、循环、除零、非有限数及超预算均拒绝。尺寸引用是受控标记，不是属性访问。

`value`是服务端重算的声明单位结果；输入值不能作为驱动来源。绑定为`{target, target_id, field, expression}`，target取`feature`或`sketch_constraint`；分别指向现有特征顶层数值参数或草图的驱动尺寸约束ID，同一目标只允许一个绑定。特征单位见`get_capabilities.named_parameters.feature_units`；身份/版本/布尔/字符串不能绑定。草图长度/距离/半径/直径/偏移用mm，夹角/方向/弧角用deg，fixed_point用scalar；参考实测尺寸不能驱动。绑定求值后仍通过原字段范围、草图求解与真实CAD验证。

`set_named_parameters`工具用`{parameters, bindings}`整体替换，在`apply_design_changes`中与关联创建/修改原子保存；移除绑定保留最后有效数值，再修改独立尺寸。已有绑定拒绝直接改写特征数值或被绑定的草图关系，先移除绑定再编辑。参数驱动变更标记全部直接消费者及DAG下游重算；AI间接改变锁定特征或其草图输入也拒绝。失败保留旧修订/工件，CAS/幂等/权限及人工接管沿用既有规则。快照加载要求实际尺寸与表达式结果一致，拒绝混用旧数值与新表达式；JSON/历史保留公式和绑定。

尺寸引用语法为`${feature:<feature_id>.<field>}`和`${sketch:<sketch_id>.<constraint_id>}`，可用于命名参数或绑定表达式，按稳定ID读取当前实际特征数值和驱动草图尺寸（内部mm/deg/scalar）。不读取参考实测、B-rep结果、布尔、身份/版本字段或不存在的来源。绑定目标优先按其公式求值，不读取旧保存值；命名参数和绑定组成同一依赖图，顺序无关，联合循环诊断列出参数/尺寸路径。普通特征或草图源修改也进入同一原子重算；删除仍被公式读取的来源拒绝。跨零件数值引用不改变几何`depends_on`和零件归属；修改后的全部消费者及既有DAG下游重建。当前外壳候选搜索排除已绑定尺寸和公式读取的特征源尺寸，保留已配置关系；表达式驱动的候选变量范围留待P10.1。

命名参数、尺寸引用、抑制/恢复与历史编辑共同组成P9.6；各项状态和完成证据见开发计划。

### 特征抑制与恢复（P9.6）

`Feature.suppressed`为默认false的严格布尔值，且必须与`status == "suppressed"`一致。`set_feature_suppression {feature_id, suppressed}`切换已有特征，单项工具沿用顶层`expected_version`、权限、参数锁和原子提交，也可加入`apply_design_changes`共享批次幂等与CAS。抑制保留特征ID、类型、名称、创建时间、参数、依赖、目标零件和拓扑来源；锁记录不删除。被抑制特征仍可修改通过原严格校验的参数。恢复须重新构建真实CAD；参数、依赖、来源或几何失败保留原修订、已有工件和草稿，不能把恢复状态先提交后再补几何。

活跃特征的`depends_on`、`target_feature_id`或`tool_feature_id`引用被抑制特征时拒绝；命名参数/绑定表达式读取被抑制特征尺寸也拒绝，但被抑制特征的数值仍可作为绑定目标。模型投影/交线引用被抑制来源、有效拓扑基准使用被抑制零件，以及有效关节/配合或B-rep图纸标注使用该零件时拒绝。特征参数图纸标注直接引用被抑制特征也拒绝；不自动删除、替换或就近恢复这些关联。

零件定义和实例是保留的编辑配置。抑制根体或split Boolean时，已有根体、split输出及其材料快照、基准、实例ID和位姿保留；活跃Boolean消耗的刀具体定义/实例也保留，split还消耗目标根体。内部`inactive_definition_ids`将被抑制定义与这些被活跃Boolean消耗的原生定义合并，仅活跃实体参与当前几何、BOM、检查、动力学刚体和零件级输出；`list_assembly`仍返回保留的定义/实例配置。全部原生特征被抑制且没有STEP导入时，当前`geometry`为null，`assembly`与`checks`为空，几何导出返回409；JSON仍保留设计输入和抑制状态。历史快照及文件不重写。

工程图参数索引保留被抑制特征并显示“已抑制”；当前特征详图不生成其几何或制造尺寸。草图公差来源可保留为参数索引，只有未抑制的唯一切削消费者且同版STEP局部面匹配时才生成制造尺寸页；被抑制的重复消费者不造成歧义，多个有效消费者仍拒绝唯一映射。

前端“抑制特征/恢复特征”先加入草稿，树和状态显示“待抑制/待恢复/已抑制”；保存版本时统一提交。草稿撤销/重做、同账户刷新恢复、权限、运行任务及版本冲突保护沿用现有编辑规则。“插入尺寸引用”排除当前草稿中被抑制的特征来源，尺寸绑定目标仍保留。抑制是设计配置，不等同视口隐藏。历史与回滚沿下述受控入口编辑，独立部署与工程验收状态见开发计划。

### 特征插入与顺序（P9.6）

`create_feature`外层可带`before_feature_id`：无回滚游标时null或省略追加末尾；有游标时null或省略插在游标前。已有ID表示在该特征前插入，目标不存在返回404；回滚中显式位置只能在有效前缀或游标锚点前。`set_feature_order {feature_ids}`提交最多100个已有ID的完整排列，包含被抑制特征，不得漏项、重复或加入未知ID。单项工具和`apply_design_changes`共用权限、参数锁、幂等批次、CAS与真实CAD提交。

特征数组保存历史优先顺序。新插入/重排要求显式几何依赖、目标/刀具体、所用模型投影/交线来源及关联基准的原生根体先于消费者；非法次序返回422 `invalid_feature_order`并列出来源路径。原始JSON的无序DAG仍按每轮第一个ready特征构建，不默默改写输入数组。尺寸表达式在CAD之前按独立参数图求值，不要求数值来源在几何历史之前。圆角/倒角沿该真实构建顺序作用于当时的实体，不再前置到孔/切除之前。模板外壳既有内部组合与工艺构建规则仍按已支持范围工作，本接口不声称所有模板内部操作均变成独立历史节点。

插入/重排保留特征ID、创建时间、参数、抑制状态、拓扑来源及零件/实例配置；从最早变化位置起将全部后续特征标记重算，包含没有直接DAG边的同体兄弟特征。AI修改会影响锁定后续特征或其直接几何上游时拒绝。已有P9.3来源按真实native key恢复，来源缺失/分裂/歧义仍按既有消费者规则明确失效或拒绝，不能沿用旧frame伪装成功。成功版本统一绑定几何/检查/导出；失败不提交排列、版本或工件。JSON、历史恢复与候选比较保留数组顺序。

前端“特征顺序”使用上移/下移并暂存完整排列，特征树展示草稿顺序；顶部保存统一重建，取消不暂存，撤销/重做与同账户刷新恢复复用既有草稿历史。未保存的新增/删除须先保存，以取得服务端特征ID；创建弹窗的“插入位置”仍可直接指定已有特征。控件沿用编辑权限、任务占用与版本冲突状态。`get_capabilities.feature_history`明确`insert_before/reorder/suppression=true`与`rollback_position=true`，AI可使用上述工具，本地自然语言命令解析仍不支持历史编辑。验收证据见[当前验证](validation.md)。

### 回滚位置（P9.6）

`Project.rollback_before_feature_id`保存稳定特征ID，null表示历史末尾；ID表示在该特征之前停止。`set_rollback_position {before_feature_id}`沿既有CAS、原子批次、幂等回执、权限、AI参数锁和人工接管提交。未知锚点返回404，非法ID拒绝。完整重排仍保留锚点ID；删除锚点移到其原下一条保留特征，末尾则为null。

回滚保留完整特征数组、创建身份、作者参数、表达式与抑制配置；未参与的非抑制特征为dirty，不能用suppressed模拟游标。`history_features`是锚点前的完整前缀，`active_features`再排除抑制项；有效消费者不得引用后缀几何。数值表达式仍解析整个Project同版输入，可读取未参与特征的输入尺寸。STEP导入独立于参数化游标。全部原生特征未参与且无STEP时geometry为null，几何导出返回409。

正常历史报告全部草图；回滚仅报告有效特征所用草图与无局部Datum或模型派生来源的普通草图。其余草图保留作者输入，不复制旧求解结果。CAD、服务、Store与前端共同校验该报告集合，刷新只更新有效派生草图。休眠Datum保留来源与旧版本，JSON导入时BrepDatumSource.topology_origin记录原项目/来源修订；尚有外部origin或旧版的基准不能作为新增消费者、预览、动力/静力和配合求解的当前来源；推进游标时必须在真实当前实体唯一恢复，失败保游标、版本与文件。

零件/实例配置、材料、位姿和已删除split实例的状态保留；当前STEP、BOM、检查、图纸详图与分析仅使用有效几何。图纸保留未参与来源索引并标not_checked，不绘制其当前制造尺寸。工作台复用“特征顺序”弹窗暂存回滚位置，沿既有撤销/重做、刷新恢复、版本差异和编辑权限提交；视口在保存成功后更新。

本节实现正在定向验收，capability.rollback_position已为true；最终证据与整项状态见[开发计划](development-plan.md#当前接续点)。

## Project

```json
{
  "schema_version": "1.0", "id": "uuid", "name": "新建设计项目",
  "template_id": "blank",
  "design_brief": {
    "request_text": "",
    "extracted_requirements": [],
    "clarification_questions": ["主要外形尺寸和关键接口尺寸是什么？", "优先采用什么制造工艺？", "材料牌号或必须满足的材料性能是什么？", "零件的主要用途、连接方式和载荷是什么？"],
    "assumptions": []
  },
  "units": "mm", "created_at": "ISO8601", "current_version": 1,
  "rollback_before_feature_id": null,
  "status": "needs_review", "locked_parameters": [], "ai_paused": false,
  "spec": {
    "product_category": "mechanical_assembly", "process": "unspecified",
    "material": {"name": "待确认", "density_g_cm3": null, "price_per_kg": null},
    "fdm_print": {"orientation": "z_up", "build_volume_mm": null,
      "minimum_wall_thickness_mm": null, "minimum_feature_size_mm": null,
      "max_overhang_from_vertical_degrees": null},
    "max_dimensions": {"length": 160, "width": 110, "height": 45},
    "wall_range": {"min": 1.2, "max": 3.5}, "min_clearance": 1,
    "objectives": {"mass": 0.6, "cost": 0.15, "space": 0.15, "complexity": 0.1},
    "unknowns": ["主要外形尺寸和关键接口尺寸是什么？", "优先采用什么制造工艺？", "材料牌号或必须满足的材料性能是什么？", "零件的主要用途、连接方式和载荷是什么？"], "confirmed_assumptions": []
  },
  "features": [], "sketches": [], "part_definitions": [], "instances": [], "step_imports": [],
  "assembly": [], "geometry": null, "checks": [], "history": []
}
```

`template_id` 当前只允许 `blank`、`enclosure` 或 `step_import`。`spec.process` 当前允许 `injection_molding`、`cnc`、`sheet_metal`、`fdm` 或 `unspecified`。`design_brief` 保存原始需求、只依据明确文本提取的条件、未回答问题和模板假设。`POST /projects` 接受 `{name?, template_id?: "blank"|"enclosure", request_text?: string}`，默认名称为“新结构设计”、默认模板为 `blank`；需要电子设备外壳时显式选择 `enclosure`。空白项目的 `geometry` 为 `null`、`checks` 为空，在添加首个实体特征并通过真实 CAD 前不导出几何。空白项目的材料 `density_g_cm3` 与 `price_per_kg` 为 `null`，缺少来源的数据不计算质量或成本。

`spec.process` 仍驱动参数化根特征；每个制造件可通过 `PartDefinition.manufacturing` 保存自己的工艺和材料快照。P4.7 接入零件级 FDM 定向 STL、分配 CNC 零件的顶面腔槽/沉孔切削与独立 CNC STEP，以及分配钣金零件的显式平板、法兰/孔槽和独立 DXF。CNC 坐标以源实体包围盒最小 X/Y 和最高 Z 为基准；刀长、内角半径和刀径适配按零件报告，源边余量/孔边距与装夹、刀路仍未检查。切削实体同时进入当前装配 STEP 和同版零件 STEP。对于 STEP 钣金件，显式 `sheet_blank` 用指定的长、宽、厚创建生成实体并替换该零件的导入 B-rep；原始 STEP 作为修订来源保留。缺少匹配折弯来源时不生成 DXF，工艺规则为 `not_checked`；不推测厚度、内弯半径或 K 因子。

`get_design_brief {}` 返回需求记录、未解决的工程未知项及用户已确认假设。`update_design_brief {request_text?, answers?, confirmed_assumptions?}` 用当前未回答问题的完整文本作为 `answers` 键；回答会写入同一项目的新修订，不重算几何。`confirmed_assumptions` 只能由用户显式提交，AI 工具不能确认模板假设。空白项目可创建壳体，或先选择 CNC、钣金或 FDM，再创建对应制造结构并走同一 CAD 重算和版本校验。

`spec.fdm_print` 记录打印轴向（`z_up/x_up/y_up`）、可选设备构建体积及用户给定的最小壁厚、最小细节和最大悬垂角阈值。整装 STL 及零件级 FDM STL 按所选轴向旋转并落在 Z=0；STEP 和项目几何仍保持设计坐标。`fdm_print` 保存整装同版打印包围盒；`part_fdm_exports` 为选定的 FDM 零件实例保存独立 STL 文件名、大小、SHA256、姿态、包围盒和悬垂统计，并有受保护的按实例下载接口。超限会报告需支撑，系统不生成支撑或 G-code。缺少设备/阈值时相应检查为 `not_checked`。壁厚/细节仅检查已知参数化特征，任意 B-rep 薄区和过悬判断均不属于完整切片器验证；层高、材料各向异性、翘曲与打印质量仍未检查。

Feature: `feature_id`, `name`, `type`, `parameters`, `depends_on: string[]`, `target_definition_id?`（针对导入零件的局部草图、分配 CNC 的顶面腔槽/沉孔，或分配钣金的平板/法兰/孔槽）、`suppressed: boolean = false`、`status`（dirty/valid/failed/suppressed；suppressed状态必须与布尔值一致）、`diagnostics: string[]`, `created_at`, `modified_at`。

坐标：外壳左前下角为 (0,0,0)，X=长、Y=宽、Z=高。

支持的特征参数（未列出的键拒绝）：

- shell: length=150, width=100, height=40（下壳高度）, wall_thickness=2, floor_thickness=2, corner_radius=4, draft_angle=1°（正Z，范围0–10°）。length/width是最大外包络，corner_radius是顶口外角；正角外壁和内腔沿+Z扩大，保持直壁水平wall_thickness，底厚从Z=0计。角度是否适合材料/纹理仍需工程确认。
- lid: thickness=2, gap=0.2, hole_clearance=0.4 mm（盖孔直径相对螺钉杆径的增量）, seal_groove_width=0, seal_groove_depth=0, seal_groove_inset=10；依赖 shell，外轮廓匹配下壳顶部并位于 shell.height+gap。按 boss 位置自动生成有正Z拔模的螺钉通孔；密封槽宽/深同时为0表示关闭，否则须形成不穿透盖板且不碰螺孔/定位销的闭合槽。
- component: x,y,z,length,width,height；矩形器件包络，依赖 shell。
- boss: x,y,height,outer_diameter,hole_diameter,screw_shank_diameter,screw_head_diameter,screw_length,min_engagement_length；圆环柱/盲孔按 shell.draft_angle 拔模，从壳底板顶面生长，依赖 shell。
- rib: x,y,length,thickness,height,axis（x 或 y）；从底板顶面生长并按 shell.draft_angle 拔模，依赖 shell。
- opening: x,z,width,height,side（front 或 back）；贯穿相应 Y 侧壁，依赖 shell。拔模壳体的开口切削轮廓沿开口高度跟随实际内壁位置，并留有贯穿余量。
- locator: side（front/back/left/right）, position, pin_diameter, pin_length, clearance；定位销位于壳体顶部直壁段，盖板下生成配合销、壳壁开配合孔；依赖 shell 和 lid。配合间隙是用户指定几何值，不代表配合等级或保持力。
- snap_fit: side（front/back）, position, beam_width, beam_thickness, beam_length, hook_depth, hook_height, hook_overhang, clearance；在盖板下生成悬臂梁与挂钩，并在壳体侧壁开配合窗口；依赖 shell 和 lid。只接受能留在直壁段内且梁、挂钩、窗口均有效的几何。
- stock: length,width,height；单件 CNC 项目的独立矩形毛坯根特征，要求 `spec.process="cnc"`。
- pocket: x,y,length,width,depth,corner_radius,tool_diameter,tool_length,min_wall_thickness；在毛坯顶面沿 +Z 切削一个盲腔槽，内角使用圆角矩形；依赖 stock。
- counterbore: x,y,hole_diameter,depth,tool_length,counterbore_diameter,counterbore_depth,min_edge_distance；从毛坯顶面沿 +Z 钻盲孔或通孔，可选沉孔（直径和深度同时为0表示关闭）；依赖 stock。`depth` 等于毛坯高度表示通孔。
- sheet_blank: length,width,thickness；恒厚矩形平板。项目根平板要求 `spec.process="sheet_metal"`；STEP 钣金零件上的目标平板要求该零件有钣金制造快照，且在生成实体时替换该来源零件 B-rep。
- flange: side（front/back/left/right）, direction（up/down）, position,length,height,inside_radius,corner_relief；在直边生成 90°恒厚圆柱弯曲法兰，折弯两端的避让须大于外弯曲半径；依赖 sheet_blank。多边法兰可形成 L/U/Z 或带角部避让的托盘。
- sheet_cutout: shape（hole/slot）, x,y,length,width,corner_radius,min_edge_distance；在平板上切穿圆孔或圆角槽，边界须保留指定板边距；依赖 sheet_blank。

注塑模板的螺钉、定位销和卡扣参数是示例几何值，不映射特定标准或供应商零件。系统校验杆径是否小于柱孔、头部是否覆盖盖孔、孔在盖板上的边界/互相间距，以及螺钉进入柱孔的长度是否达到配置下限且不超过柱高；定位销孔须完全位于壳体直壁、与其他销孔分离，并与盖板销保持间隙。卡扣检查梁、挂钩与壳壁窗口已生成且装配无实体干涉。这些几何检查不等于夹紧力、螺纹强度、抗拔、配合等级或卡扣保持力校核。密封槽只检查几何闭合和不穿透/不碰螺孔或定位销，不验证垫圈压缩和密封性能。侧壁开孔和横向卡扣会报告侧向机构/倒扣风险；壁筋规则只比较筋厚是否超过壳壁厚，不预测缩水、翘曲或强度。模板假设会明确标记为未由用户确认。未列出的三维特征明确返回 unsupported_feature。每个三维特征有独立的严格参数模型；禁止负尺寸、NaN/Infinity、额外键和无效依赖。

shell角度≤1e-6°时，本体及盖孔/定位销/卡扣/开口/壳体图纸共用零有效斜率，原始参数来源保留且不作实际角度STEP映射；柱/筋的其它构造不在此统一范围。壳体正角几何令 `u(z)=(height-z)tan(draft_angle)`：外轮廓长宽各减 `2u`，外角为 `corner_radius-u`；从底板顶开始的内腔轮廓再减两侧wall_thickness，内角为 `max(corner_radius-wall_thickness-u,0)`。直壁法向厚度为水平厚度乘角度余弦。外底或正圆角内腔底的剩余圆角≤1e-6 mm时，以 `geometry_failure` / `draft_angle_consumes_corner_radius` 拒绝提交并保留旧版本全部有效工件；不支持圆角消失后的分段过渡。外角0、全程锐角内腔及未耗尽圆角可用。截面长宽耗尽则为 `draft_angle_consumes_profile`。正角内腔顶端为真实height，盖板匹配该顶口；定位深孔仍须通过实际留料检查，不能只凭顶面位置判定。几何修正不重写历史快照/导出。

当前 CNC 根特征仅支持空白项目中的单个矩形毛坯及其 `pocket`/`counterbore`，统一从 +Z 顶面进入。检查刀具刃长、腔槽内角与刀径、孔边距、周边材料和底厚；腔槽/孔可逐项加工以组成阶梯。尚未支持侧向装夹/加工、曲面毛坯、刀路碰撞、切削参数、表面粗糙度、毛刺和材料切削数据。检查失败或未检查项随当前设计修订返回，几何有效不代表可生产。

当前钣金实体支持空白项目和 STEP 装配零件的矩形平板、90°圆柱弯曲法兰和板面孔/槽。法兰可沿四条边向上/向下成形，角部避让不足时拒绝几何；检查角部避让、板边距及同版 B-rep。空白项目的折弯数据来源保存在项目规格；STEP 钣金零件的来源保存在该零件的 `ManufacturingSettings.sheet_metal_bend_data`。两者都要求用户填写牌号、板厚、内弯半径、K 因子及资料名称/版本/URL/获取日期，并与模型参数匹配后才能计算 BA=π/2×(Ri+K×t) 和生成 DXF。STEP 钣金件必须先显式创建 `sheet_blank`，用该参数化平板替换导入 B-rep 来生成当前实体；原始 STEP 文件仍随修订保留。同板边法兰展开区间重叠时检查失败且不生成文件。DXF 文件 SHA256 绑定当前设计修订，单位为毫米，使用 CUT、BEND_UP、BEND_DOWN 图层；无折弯来源时检查为 `not_checked` 且不生成文件，参数不匹配或法兰重叠时检查失败。来源真实性未独立验证，孔槽与折弯区相交/距离、回弹、裂纹、最小成形半径、压料/模具和材料成形状态仍未验证。

P7.4 工程图中的 `sheet_blank.length`、`width`、`thickness` 仅在同版最终 STEP 的零件局部三个轴跨度与参数值唯一对应时生成尺寸投影；导入钣金件的平板替换使用其来源局部坐标。多个轴跨度相同或没有唯一匹配时只保留参数来源索引。

`sheet_cutout.x`/`y` 仅在同版最终 STEP 的孔圆柱壁或槽平面/圆角壁均能唯一匹配参数轮廓时，从平板局部原点生成定位尺寸；相邻孔槽合并边界、壁面缺失/分裂或轮廓不唯一时仅保留来源索引。

`sheet_cutout.length`（圆孔直径或槽长度）、槽 `width` 与正值 `corner_radius` 仅在对应同版 STEP 圆柱/平面侧壁唯一匹配时生成尺寸；重复孔槽或缺壁时只保留参数来源索引。零圆角方槽的唯一平面壁仍可映射 `x`/`y` 定位及 `length`/`width`，但 `corner_radius` 只列来源索引。槽圆角必须小于槽宽的一半；无效半圆退化轮廓在特征契约处拒绝且不生成局部尺寸。

## Sketch 草图（P2.1、P2.8、P2.9、P9.1、P9.5）

草图存于当前 `Project.sketches`，与设计修订一起保存。`sketch_id` 唯一；`plane` 只允许 XY/XZ/YZ 标准基准平面，`origin` 是全局 mm 原点偏移。每草图最多64个实体和128项约束；每项目最多512个实体、1024项约束。支持 `line(start,end)`、`arc(start,through,end,support_circle)`、`circle(center,radius)`、完整 `ellipse(center,major_radius,minor_radius,rotation_degrees)`、周期闭合 `spline(control_points)` 和参考 `point(position)`；所有二维坐标均为平面局部 mm 值。point 固定 `construction=true`，参与求解、选择、预览和修订保存，实际求解为 Vertex，不进入实体轮廓或 STEP 实体。

圆弧必须显式保存 `support_circle={center_mm:[cx,cy],radius_mm:r}`，它是实际圆的权威；圆心有限、半径有限且正，不另加作者点的±10000mm上限。三个见证点仍须有限、各分量±10000mm、互异且精确有理叉积绝对值>1e-9mm²，须在该圆的1e-9mm径向误差内并确定同一合法有向有限弧。domain、完整Zod与单实体校验共用该精确门，不另作浮点叉积判定。缺失、过期或不匹配的支撑直接拒绝，不在加载、预览、采用、JSON或保存时重新拟合。

三点创建和明确点编辑使用共享确定规范：把输入binary64化为精确有理数求外接圆；令 `k` 为满足 `2^(2k)>=max(1,三条弦长平方)` 的最小非负整数，在 `q=2^(k-50)` 网格上对圆心及半径sqrt取nearest-even，转成最终double后再用有理数检验精度与有向区间。中心位移≤1e-9/8mm、半径误差≤1e-9/2mm及相对尺度门共同给出完整有限弧数学影响界≤1e-9mm；无法证明则保草稿并拒绝。该界不替代真实OCP求值和STEP回读。平移、旋转、镜像、offset及阵列直接变换实际支撑，修剪/延伸保留原支撑并更新端点和through；普通圆角使用计算出的实际圆心/半径。弧仍为原5DOF，不把见证through当作第六个自由度或强制当中点；真实求解保留它在有向区间中的参数角色。

CAD使用显式 `gp_Circ` 与 `BRepBuilderAPI_MakeEdge`，周期接缝放在作者起点，参数区间为0→abs(sweep)，以圆轴方向保CW/CCW。输入和输出均检查真实OCP曲线端点/through参数点与拓扑端点，分别对原见证及原5DOF求解点的绝对距离≤1e-9mm；通过数学创建门仍可能因真实kernel精度不足而拒绝。through通过实际curve参数求值，不用带弧长容差的归一化求值把极小合法方向压成起点。边构建失败、非有限、扫角退化、实际点超差或无法维持合法见证，沿原invalid_geometry诊断和原子回滚处理。

椭圆要求 `major_radius > minor_radius + 1e-9`、半轴为正且不超过10000 mm，旋转角为±360°内的有限度数。周期样条要求4–32个互异控制点，坐标为±10000 mm内的有限值；不支持开放样条。普通作者椭圆与样条仅接受 `fixed` 约束，模型派生的椭圆使用专用 `model_section` 关系。CAD为普通作者曲线生成精确椭圆边和周期 B-spline 闭合边，已验收拉伸和 STEP 回读。画布样条采用 Catmull-Rom 近似显示，精确几何以 OCCT/STEP 为准。两类曲线均不自动获得工程图圆/弧语义来源。

约束支持 `fixed`、`fixed_point`、`coincident`、`angle`、`length`、`distance`、`radius`、`orientation`、`arc_angle`，以及 P9.1 的 `horizontal` / `vertical`（单直线）、`parallel` / `perpendicular`（双直线）、`equal`（双直线等长，或两个圆/圆弧等半径）。新增五种约束的 value/positions 均为 null。约束引用必须指向当前草图唯一实体；角度输入为度，`fixed_point` 与 distance positions 为0到1的曲线参数，distance 默认取第一实体终点至第二实体起点；coincident 连接第一实体终点和第二实体起点。完整圆支持固定、周长（`length=2πr`）、半径、直径、同心、显式圆心对称、等半径及下述径向偏移与线性/圆周/矩形阵列，端点/圆周点约束待显式基准点模型。

P9.5 的 `tangent` 支持两个不同的line/arc且至少一个为arc：连接第一实体终点与第二实体起点，同时施加二维端点重合和有向G1切向连续；value/positions均为null。反向平行不能代替该连续性，重复添加同一端点coincident会报告冗余。另支持整圆-整圆和整圆-圆弧的外切/内切，按初始圆心距选择调整量较小的分支；圆弧接触点必须落在实际扫角内。初始圆心重合、line-circle tangent和椭圆/样条相切仍拒绝；没有显式内切/外切分支切换器。整圆相切已验收求解/API预览与交互，尚未验收闭合实体STEP往返。

参考point支持fixed、coincident、distance、horizontal_distance、vertical_distance、midpoint、point_on_line、symmetry；无论引用顺序，点的位置始终是position，距离只约束标量长度而不指定方向。fixed_point仍是曲线参数约束，不接受point。有限LINE模型关联正投影已按下述合同完成受限子阶段验收，P9.5其余深化尚未完成。三点圆弧实际求解扫角须满足 `0 < abs(sweep) < 2π`；零角或一周及多周不能重建成较短弧后保存，完整圆须使用circle。

`midpoint` 引用一个显式 point 与一个 line/arc，将点约束到实际曲线参数0.5；两实体引用顺序可换，圆弧按扫角中点而不是弦中点或任意 through 点。`point_on_line` 引用一个显式 point 与一个 line，约束到直线的无限支撑线（含延长线）；不自动延长实体，不固定沿线位置。两者均不接受 value/positions，可作用于构造曲线；固定曲线+中点为0DOF，固定直线+点在线上保留1DOF。重复关系或被中点蕴含的点在线上如实报告冗余；退化直线、固定错位及非法配对失败，预览不返回伪造实体。

`concentric` 引用两个不同的 circle/arc（任意组合和引用顺序），value/positions 均为空，只施加圆心坐标的2个分量关系，不要求半径相等。`diameter` 引用一个 circle/arc，value 为正的有限毫米值，positions 为空；圆弧尺寸指支撑圆直径，使用 `2r=value` 的1个标量残差。两者显式进入既有 SciPy 分支，可作用于构造曲线；构造曲线仍不进入材料。固定参考圆+同心目标圆剩1个半径DOF，再加直径为0DOF；目标圆弧分别剩3与2DOF（起始角与扫角未固定）。同一目标 radius5/diameter10 报1个冗余标量，radius5/diameter12或固定不同圆心后加同心报告矛盾，失败预览为空且保存原子回滚。前端半径/直径切换按乘/除2保持名义几何，快捷直径取当前实际 `2r`；用户显式修改直径仍改变半径。 `arc_angle` 沿用 CadQuery 有向参数符号：XY 草图从右端经上半圆至左端为−180°，经下半圆为+180°；不要按纸面逆时针习惯翻转既有数值，方向验收同时检查实际起点、终点和中点。

`horizontal_distance` / `vertical_distance` 引用两个不同的 point/line/arc，按局部二维坐标计算 `A=entity_ids[0]`、`B=entity_ids[1]` 的 `Bx−Ax` / `By−Ay`。value 为有限mm，允许0与负值；positions 沿用 distance 默认(1,0)及0–1范围，point 忽略参数。完整圆不隐式提供点锚。每项只增加1个标量残差，另一方向保持自由度；固定A后两轴共同可固定B。交换两引用须同时交换positions并取负value，才保持同一几何；换轴或欧式/轴距离时保留引用顺序和positions，并根据当前实际锚点重取名义值，不能把欧式斜距当轴距或把0改成默认10。旧distance仍要求正欧式长度。图形标记使用轴向尺寸线及垂直引线、ΔX/ΔY带符号文字；0尺寸仍可选择。重复/被几何关系蕴含的轴距如实报告冗余，矛盾或实体退化拒绝保存且不覆盖项目工件。

P9.5 对称阶段的合同（求解/API/交互/STEP与来源索引已通过阶段验收，P9.5整项未完成）：`symmetry` 恰有三个有序引用 `[A,B,basis]`，无value。前两point取position、line/arc取实际有向参数点，circle在此kind明确取圆心而不取圆周接缝；只约束圆心时不隐含等半径。positions恰好两个有限0–1参数，默认(1,0)，只作用于A/B；point/circle忽略参数。basis只为point中心或line无限支撑轴，原construction属性保持。中心约束是局部差之和的一半为零的2个mm残差；轴约束是中点到轴的有符号垂距和两锚连线沿轴分量为零的2个mm残差。轴长<=1e-9或非有限明确拒绝，不代入任意方向；合法短轴必须真实求解/数值秩验收。A/B反序同时交换positions，第三角色不重排。仅symmetry允许A==B且该实体为line/arc、两个有效参数不同，basis与前两项不同；同point/circle同ID拒绝，旧kind的unique引用门保持。只对两锚对称，不假称任意整曲线镜像；原物理DOF、实际矩阵秩/冗余、预览版本/CAS/失败保护不变，图纸仅关系来源索引，不生成制造尺寸或GD&T。

P9.5 单曲线关联偏移使用普通 `offset` 驱动约束，验收状态见当前开发计划：`entity_ids=[source,copy]` 恰有两个不同的有序引用，两实体必须同为line、同为arc或同为circle；`driving=true`，`positions=null`，不支持非驱动参考模式。`value` 为有符号、非零、有限mm，`abs(value)<=10000`。line按源start到end方向的左单位法向平移两个对应端点，保留方向和长度，使用4个mm残差；源长度须大于 `1e-9 mm`。circle保持圆心且 `copy.radius=source.radius+value`，使用3个mm残差，正值向外、负值向内。arc同样关联圆心和半径，并保持实际CadQuery参数起角与有向扫角，使用3个mm残差与2个角差残差，不把作者through点当作参数中点，也不翻转扫角。创建和重算后的偏移半径必须大于 `1e-9 mm`；源半径编辑导致目标退化时，即使残差低于求解容差也拒绝保存。含offset的草图显式使用既有SciPy分支，实际解、物理DOF、冗余、版本和失败回滚沿用原契约。

P9.5 关联线性草图阵列保存为一条普通 `linear_pattern` 驱动约束，验收状态见当前开发计划。`pattern={source_count:n,step_mm:[dx,dy]}`；n为1–32整数，两个步距分量均为有限有符号局部mm、绝对值不超过10000，向量长度须大于1e-9 mm。`entity_ids` 有序平铺为 `[源组n个,第1副本组n个,…]`，全部ID不同且存在，总数不超过64、至少2n且可被n整除；数量包含源，由引用组数计算，不重复保存count。源组可混合line/arc/circle，每列副本必须与源同类型，源line长度须大于1e-9 mm；point/ellipse/spline不支持。`value=null`、`positions=null`、`driving=true`，其它约束不得携带非空pattern；普通约束序列化不注入空pattern字段。每个第k组副本按k×step关联原源，line对应端点4分量，circle圆心2分量和等半径1分量，arc圆心2分量、半径、实际起角和有向扫角共5分量。内部Translation与解析-I/+I Jacobian复用既有SciPy、固定坐标消元及数值秩，circle不借用尚未支持的圆周点锚。没有隐式fixed、公开translation约束、独立API或数据库字段。

草图“线性阵列”先多选源，再输入“数量（含原件）”及局部X/Y步距，点击“创建阵列”；源实体、原约束和construction保留，副本有新ID并保持type/construction。约束表可选择源、编辑数量和共享步距，再点击“更新阵列”。增量只给新增副本新ID，仍存在的源/副本ID和对象保留；间距改变后的旧副本通过真实求解跟随。减量须确认删除副本及全部引用它们的其它约束，取消保持完整草稿；直接删除源/副本或修剪引用实体，沿既有确认移除整条阵列关系，剩余几何保留为独立实体。完整schema及项目预算先校验，越界、退化、非法分组、冲突或CAD多轮廓重叠/嵌套在保存时明确拒绝，旧版本和工件不变。输入Escape取消未创建/未更新参数操作，不关闭草图编辑器。point/ellipse/spline及跨草图阵列仍未实现；不扩制造公差/GD&T目标或稳定B-rep来源，多wire仍保持untracked及原后续特征门。

P9.5 关联圆周草图阵列使用普通 `circular_pattern` 驱动约束，阶段验收状态见当前计划。`pattern={source_count:n,center_mm:[cx,cy],step_degrees:θ}`；局部圆心的两分量均有限且位于±10000mm，角步距有限、有符号且 `0<abs(θ)<360°`，正值沿草图局部XY逆时针、负值顺时针。源组和副本组的引用顺序、数量含源、同列line/arc/circle、unique存在ID及预算沿线性阵列合同；参数形状须与kind严格匹配，不能混用线性步距与圆周参数。对每个组间距d=1..count-1，`abs(remainder(d×θ,360°))>1e-9°`，拒绝重复方向；不限制唯一方向组的总角跨度。圆心是明确坐标，不自动绑定草图实体。

每个第k组按圆心旋转源k×θ。内部Rotation关联line对应两端点4分量、circle圆心/半径3分量、arc圆心/半径/实际几何起角/有向扫角5分量；圆弧不翻转扫角，创建逐点旋转并同步实际支撑，求解输出保留through的原有向参数角色。CadQuery内部起角从+Y沿顺时针计，正CCW旋转会使该角减少，残差按实际参数方向包裹。解析Jacobian的源坐标块为−R、目标为+I，半径/弧参数差为−I/+I，复用固定消元、实际物理DOF/冗余、短线B-rep及SciPy。线性/圆周/矩形阵列源线及副本在求解后须长于1e-9mm，任一对应线的显式驱动Length目标不高于此门也拒绝，不能借全局求解容差通过。

画布“圆周阵列”输入数量（含原件）、局部圆心X/Y和角步距，再“创建阵列”；约束表“更新阵列”提交缓冲字段。创建逐点旋转line/arc几何和circle圆心，保留源/原约束/type/construction，副本新ID；修改圆心/角步距后已有副本保ID与作者坐标，由真实求解跟随。增组只给新增副本新ID，减组确认关联约束删除，取消与Escape保持草稿；直接删除或修剪源/副本沿现有整条关系删除确认。预览、暂存、CAS、JSON、历史、非法输入与CAD重叠/嵌套失败保护复用原链。point/ellipse/spline及跨草图阵列仍缺；没有公开rotation kind、新API/数据库、隐式fixed、新制造标注目标或稳定B-rep来源，多wire仍untracked。

P9.5 关联矩形草图阵列使用普通 `rectangular_pattern` 驱动约束，最终联合验收状态见当前计划与验证记录。`pattern={source_count:n,column_count:columns,step_mm:[dx,dy]}`；n为1–32严格整数，columns为1–64严格整数，参数形状须与kind匹配，linear不能携带column_count，rectangular不能混入圆周参数或额外保存rows/count。源为格点 `(0,0)`，引用按先行后列（row-major）平铺每格完整源组；`groups=entity_ids.length/n`，`rows=groups/columns` 必须为正整数，至少2组，`n×columns×rows<=64`。全部ID不同且存在，同一源位置的副本必须同类型line/arc/circle，源可混合这三类；point/ellipse/spline和跨草图仍不支持。`value=null`、`positions=null`、`driving=true`，实体/约束及全项目预算保持原门。

格点 `(column,row)` 相对原源平移 `[column×dx,row×dy]`，两轴始终是草图局部XY正交方向。两个步距分量均有限且位于±10000mm；列数大于1时 `abs(dx)>1e-9mm`，行数大于1时 `abs(dy)>1e-9mm`，未使用轴允许0，单行或单列合法。内部复用Translation的line端点4分量、circle圆心/半径3分量、arc圆心/半径/实际起角/有向扫角5分量及解析-I/+I Jacobian，不新增公开translation kind或隐式fixed。创建逐点平移弧through，保持源/原约束/type/construction；求解后源线及副本实际线长和对应显式驱动Length目标均须大于1e-9mm，退化不能借残差容差通过。

画布多选源后“矩形阵列”，填写“列数（含原件）”“行数（含原件）”及局部X/Y步距，再“创建阵列”；约束表可选择源、缓冲编辑行列/步距并“更新阵列”。创建副本新ID；调整时按原column_count解码旧格点，保留新旧范围交集中同一格点的实体ID、对象和作者坐标，增列不能把原下一行重排为上一行尾部。仅新增格点使用当前源与新步距生成新ID；旧副本随后由真实solver跟随源与步距。减少行列返回被移除格点的实体和全部引用它们的其它约束清单，用户确认后一起删除；被解除的其它阵列剩余几何保留为独立实体，取消不改草稿。Escape取消输入而保持编辑器；直接删除或修剪引用实体沿既有整条关系删除确认。完整schema校验、预览/采用实际解、暂存、CAS/JSON/历史、冲突和CAD重叠/嵌套失败保护沿原链，无新API/数据库字段、制造标注目标或稳定B-rep来源，多wire仍untracked，P9.5整项仍未完成；P9.3验收状态见开发计划。

P9.5 非驱动参考尺寸合同（后端/API/完整交互/图纸/下载STEP已通过阶段验收，P9.5整项仍未完成）：`SketchConstraint.driving` 是严格bool，缺省true保持旧驱动含义。false只允许 `length/radius/diameter/distance/horizontal_distance/vertical_distance/angle/orientation/arc_angle`，且value必须null；fixed_point参数选择与关系约束不接受false。原引用数量、类型、unique和positions门保持，不能借参考模式开放圆周点或同curve间距。参考完全排除驱动payload、求解器选择、残差、Jacobian、rank及冗余，作者constraint_count仍包含全部项；不增加假零残差或新几何。

成功重建后 `SketchSolveReport.reference_dimensions` 返回默认空数组或每个false尺寸唯一的 `{constraint_id,kind,value}`，value必须finite。length为实际line/arc长度或完整circle周长；radius/diameter为实际支撑圆r/2r；distance为实际参数点欧式距离（实测0合法），两轴距离为局部B−A分量保留0/负号；orientation是关于局部+x的有向方位主值[-180,180)，angle沿既有第一末端/第二起端方向和引用顺序取第二到第一的有向夹角主值[-180,180)，arc_angle保留实际CQ扫角（含±270大弧）。mm或degree由kind决定。所有值来自成功驱动解构造的真实几何，不来自作者value/坐标、视口网格或失败前缓存。

参考值绑定现有preview.source_version与geometry.design_version；worker/service和前端核对应source false IDs/kinds的完整唯一集，失败/无效几何报告必须空量测。无实体项目geometry仍null，重载后从真正preview读取，不把测量缓存写进输入。改变草稿/版本或失败时不得把旧量测显示为当前值；从参考切回驱动须提供合法当前目标，实测欧式0不能悄悄换默认正值。参考不可成为制造公差/GD&T目标；新增旁观reference不改变其它已合法驱动CNC尺寸的资格，已被制造注释引用的驱动尺寸改为reference须先删除或重绑注释。图纸参考只列同版实际值/未求解及来源，不冒称驱动名义值或制造公差。



`list_sketches {}` 读取草图；`create_sketch {sketch}` / `update_sketch {sketch}` / `delete_sketch {sketch_id}` 通过相同项目工具接口、`expected_version` 和 CAD worker 验证。删除仍被特征（含 sweep/loft 引用）或图纸标注使用的草图返回 `sketch_in_use`；可删除最后一个未被引用的草图。约束冲突返回 `geometry_failure` 并保留当前版本、实体和文件；没有三维特征的草图项目也必须真实求解后才能保存。

同版 `geometry.sketch_reports` 给出 `fully_constrained`、`underconstrained`、`overconstrained`、`contradictory` 或 `invalid_geometry`，并包含 `degrees_of_freedom` 与 `redundant_constraints`（冗余标量方程数，默认0）。自由度和冗余来自当前解处 Jacobian 的数值秩：Fixed 的确切坐标单位行先消元，point_on_line 使用解析导数并对该草图的行列尺度做均衡，同一point/line的midpoint已蕴含point_on_line时保留冗余计数而不让舍入产生假独立秩；symmetry使用解析两行，同curve列累加、轴列按可逆center/direction基底换元并参与行列均衡；offset使用解析4/3/5行并参与行列均衡，避免合法短源线被有限差分扰成零长，linear_pattern展开的Translation使用解析4/3/5行恒-I/+I并参与均衡；其余行使用有限差分；点为2个物理自由度、圆为3个、圆弧为5个，不构成全局唯一解证明。可满足但有冗余为 overconstrained，允许保存并保留警告；不可满足为 contradictory 并拒绝保存。欠约束允许保存；开放轮廓不能作为封闭实体轮廓使用。仅参考点草图 wire_count 为0，不生成三维实体；未生成三维实体的项目仍保持 `geometry=null`，重开编辑器会重新请求预览报告。

`preview_sketch {sketch}` 通过 `POST /projects/{id}/tools` 提交当前 `expected_version`，要求 owner/editor 权限（管理员可写），返回标准工具响应中的 `{source_version, report, entities}`；entities 是实际求解得到的同 ID/type/construction 的局部二维几何，冲突/几何失败返回空数组及失败报告。预览在独立可终止子进程执行，复用 CadQuery/OCP 与已安装的 SciPy，最多2个并发、每次20秒，沿用草图/项目预算和局部基准校验。返回前复核版本和权限；预览不保存修订、实体工件或操作日志。前端只接受当前草稿身份和来源修订都匹配的结果，取消/关闭后丢弃响应；网络取消不保证服务端请求立即结束，服务端超时/任务取消会清理子进程。

工作台“草图”编辑器提供局部平面正视的 SVG 视口，可鼠标绘制参考点、直线、三点圆弧、圆、椭圆、周期闭合样条、矩形和连续折线，选取/Shift多选、拖动实体/控制点、删除、切换构造几何、缩放和平移；保留精确数值表单，参考点始终为构造几何。椭圆两次点击确定中心和长轴端点，短半轴默认为长半轴一半，可在数值字段调整；样条逐点绘制，Enter完成、Esc取消，控制点可数值编辑。矩形和折线展开为现有line实体，矩形自动添加端点重合和水平/竖直约束，折线添加相邻端点重合。端点、圆心、原点和网格捕捉只定位，不暗中添加约束。可从选中实体添加约束，点击画布尺寸/约束标记定位其编辑字段。

“修剪/延伸”在草稿中编辑现有line/arc，点击SVG路径明确目标实体ID并使用未捕捉的局部坐标。line/arc目标均接受有限直线段、整圆或有限圆弧候选边界；有限arc按实际有向扫角过滤。修剪只接受目标严格内部交点，移除点击交点一侧的弧/线段；延伸只接受所点端点原方向上的缺失区间交点。每次要求唯一候选，多根、多个边界重复同一点、无交点或目标不明确均不修改草稿。圆弧目标对同圆/近同圆及其它数值不确定的曲线边界保守拒绝，不跳过这些边界后选取其它根，也不自动选择最近交点。

圆弧按持久实际支撑圆和方向计算交点与新扫角中点through，只修改所选端点并重建through，保持support_circle及ID/type/construction；输出start/through/end各分量须有限且位于±10000mm，零角、接近整周、三点退化或见证点不匹配实际圆时拒绝。双根、同圆、伪切及无法证明唯一的交点仍保守失败并保草稿。全部引用目标的约束须用户确认后删除，取消保留几何与约束，Esc退出工具。删除约束不自动级联删除图纸标注；遗留非法约束引用由服务端以422 `invalid_parameters` 原子拒绝，当前版本、历史快照与既有工件保持。

圆/圆弧边界及持久实际支撑已于2026-11-07完成子阶段验收，冻结CW连续链、五轮采用及实际下载STEP证据见当前计划与原日期归档。普通arc更新/CAD成功只证明最终几何及版本行为，不证明前端唯一交点选择或连续链通过。圆目标、多段拆分、其它曲线圆角、其它曲线倒角及其它模型投影仍未实现；LINE及平行圆/有限弧关联正投影按下述合同执行，分轮验收见当前计划。修剪/延伸操作自身无新API/数据库字段，沿用 `preview_sketch`、`update_sketch` 与统一批量CAS，不扩大制造标注目标或P9.3稳定来源。P9.5整项仍未完成；各任务当前证据与未完成项见[开发计划](development-plan.md)和[验证记录](validation.md)。

“几何倒角”只接受同一草图两条不同的有限line，construction属性一致，且端点局部坐标恰有一对逐分量严格相等。两距离按源选择顺序对应，从共享角沿各线朝另一端退让；距离有限且>1e-9mm、严格小于对应源线长，实际移动、两残段及连接线长度均须>1e-9mm，两角向单位向量叉积绝对值须>1e-10。第三line/arc端点共享此角，或角落在第三有限line内部/位置数值不确定时拒绝；不自动拆分支路。输入及完整proposal均通过现行Sketch schema与64实体等预算门，输出作者坐标沿用±10000mm；距离不另加10000mm上限。

倒角保原两线ID/type/construction、方向及另一端，追加新ID的普通line连接第一退让点→第二退让点，保其它实体和未引用约束。确认后删除全部引用两源线的草图约束，取消/Esc保持原草稿；图纸标注不自动删除，遗留非法引用以422 `invalid_parameters` 原子拒绝并保当前/历史版本及工件。距离仅用于本次坐标proposal，不保存driving倒角关系，源线后续变化不自动保持退让与连接。复用普通line、`preview_sketch`、`update_sketch`和统一CAS，无新API/schema/数据库字段、P9.3来源或制造目标；只保证该局部proposal的几何门，不能宣称任意轮廓倒角都会减材，最终闭合与材料仍由CAD验证。当前联合验收状态见上述计划与验证记录。

“几何圆角”沿用上述两有限line的严格共享端点、construction、支路、退化和预算门。半径须有限且>1e-9mm；角向单位向量夹角为θ（0<θ<π），两线各退让r/tan(θ/2)，退让严格小于两源长。新增第一切点→第二切点的普通小圆弧，through位于内角平分线靠角一侧；保源ID/方向/另一端和其它实体，全部源linked约束先确认删除，取消/Esc保草稿，图纸遗留引用仍422保版。计算出的圆心/半径直接写入support_circle，见证点须经上述精确径向与真实kernel门；两端径向与对应源方向点积不超过1e-7·r；无效、零角、半周及更大弧或无法证明相切时拒绝。完整proposal仍走现有schema、preview和CAS；没有driving圆角半径、圆角专用API/字段、P9.3来源或制造尺寸，后续源编辑不自动保持圆角。任意轮廓的闭合、自交与材料变化仍由真实CAD验证，当前验收见开发计划。

草图“镜像”已接入line/arc/circle关联副本子集，验收状态见当前开发计划。先选源实体，再选择镜像工具，点击或键盘Enter选择同一草图的line作为轴；轴取无限支撑线，不能包含在源实体集合中，长度须大于 `1e-9 mm`。源集合不能为空、重复或包含失效ID；point/ellipse/spline源暂不支持。副本生成新实体ID，保持原type/construction，源实体、镜像轴和原约束均保留，不隐式固定源或轴。几何先按轴反射；line副本在参数0/1处添加两条symmetry，arc在参数0/0.5/1处添加三条symmetry，circle添加圆心symmetry与equal半径关系，value均为null，关系均为driving。圆弧0.5使用实际扫角中点，不把作者through点当成参数中点；镜像保持半径并反转扫角，三组关系在固定源/轴的圆弧样件中形成1个冗余标量，按实际数值秩报告可满足的overconstrained，不隐藏冗余。

镜像关系是现有普通约束，可编辑或删除；源和轴修改后，旧副本作者坐标经实际求解跟随，不能以未求解的画布坐标替代关联结果。Esc取消选轴不改草稿。所有副本与关系先组成完整草稿并通过schema校验，坐标越界、退化、非法来源或草图预算超限时不产生部分改动；保存仍核全项目预算、版本和真实CAD并原子提交。没有新增mirror约束kind、API或数据库字段；跨草图及point/ellipse/spline镜像仍未实现。

草图“偏移”先选择同一草图的一条line/arc/circle，输入“偏移距离”mm并点击“创建偏移”；Esc取消未创建的操作。每次保留源实体ID、原type/construction与全部原约束，追加一个保持type/construction的新ID副本和一条offset关系，不隐式fixed源或副本。关系可在现有约束表编辑距离、引用或删除；源变参后旧副本输入通过真实求解跟随。副本与关系组成完整草稿后一次schema校验，越界、退化、非法配对或预算超限不产生部分写入；预览、采用求解位置、暂存和保存沿用既有版本/CAS/真实CAD链，无新API或数据库字段。当前仅单曲线偏移，开放线/弧须人工补齐闭合轮廓并处理构造几何，工具不自动接角或生成嵌套孔区域。多曲线轮廓偏移和ellipse/spline偏移仍缺；offset不新增制造公差/GD&T目标或稳定B-rep来源，已有多wire拉伸的untracked边界保持。

新草稿可为空，暂存时仍至少需要一个合法实体；输入先经 Zod 检查，再用顶栏“保存版本”统一 CAS 提交和重建 CAD。“求解草稿”绘制实际解的绿色虚线，可显式采用求解位置；预览不会更新持久模型。草稿变化后旧预览失效，已保存报告明确标注来源；项目版本变化禁止旧草稿直接提交。标准 XY/XZ/YZ 及 P2.9 的局部 plane Datum 沿用同一坐标契约。“添加特征”的拉伸/切除/圆孔可选择已保存草图作为轮廓，真实 CAD 验证闭合、零件归属和实体有效性后才写入。LINE及平行圆/有限弧关联投影按下述专用路径执行；其它投影、三维草图及上述未完成的深化仍待实施；图形标记是草图约束编辑入口，不是制造工程图尺寸。

### LINE及平行圆/有限圆弧关联正投影

`SketchConstraint.kind="model_projection"` 仅引用一个line/circle/arc，`driving=true`、`value/positions/pattern=null`；`projection_source`为必填专用对象，仅model_projection可携带；model_section使用互斥的section_source。字段为`definition_id/part_id/source_feature_id/source_feature_created_at/source_key/endpoint_source_keys/reference_id/fingerprint/design_version/topology_origin`；line/arc两个ordered endpoint keys互异且绑定真实Vertex，完整circle必须`endpoint_source_keys=[]`，seam不是作者端点；reference_id须与捕获时版本/part/edge fingerprint一致。创建身份与最初审计不重签；topology_origin默认null，JSON导入新项目记录原项目/导出修订并重新运行真实CAD。

来源仅同native Definition的独立普通extrude root输出阶段：LINE仍为四非construction LINE单闭合轮廓；circle为单圆，arc为一条有限圆弧加一条弦，无额外construction实体。父edge须unique，有限line/arc两个endpoint也须unique且属于该实际trim；完整圆要求实际闭合整周期。target为同Definition独立plane Datum或能在该root阶段唯一恢复的plane Datum。circle/arc要求目标法向与实际Circle.Axis平行或反平行，实际圆心/半径及有向有限轨迹直接正投影，arc的support_circle来自实际Circle，through取实际trim参数0.5，不从三点拟圆、不转为短弧。新关联必须选择当前catalog中与完整root边实际IsSame的边，检查真实类型/trim/端点，直接提交关系同样复核；已存关联跟随声明root阶段，下游consumer消耗最终边不改变来源。缺依赖、源重建、歧义/消失、退化正投影、越界或实际精度不能满足1e-9mm均明确拒绝。倾斜圆/弧会产生ellipse/elliptical arc或退化轨迹，本阶段拒绝；跨Definition/STEP与下游modified-edge阶段首次绑定仍未实现。单circle真实交线使用下述专用Section链，其当前验收状态以计划为准。

`preview_sketch`新增可选`projection={source_feature_id,part_id,reference_id,fingerprint,design_version,entity_id,constraint_id}`。仅专用首proposal允许entities为空，成功恰追加一条由实际边分类确定的construction line/circle/arc与一个专用关系；普通preview/save仍至少一个实体。linked/proposal preview传当前存储Project到隔离worker，返回同版`source_version/report/entities/sketch`，其中sketch包含完整真实求解坐标及关系、entities顺序与其一致（原列表后追加新实体）；失败entities为空且无可采用sketch，源解析错误为具体422。proposal报告预算/计数包括新实体与关系，20s超时kill、权限复核及版本CAS保持。

同实体至多一个关联，同草图不得重复(source_feature_id,source_key)。关联line四坐标、circle三物理参数及arc五物理参数从优化变量精确排除，普通重合/同心/等半径/参考尺寸可引用；不能单删关系留实体、换源、直接编辑坐标、复制/变换或参与offset/三种阵列。允许construction和完整实体删除，沿原确认及引用失败保护；显式修改target plane/origin/Datum后由CAD重新推导坐标。新增link与同批上游参数/profile/target Datum修改混用时409，须先保存上游再重选。

CAD内部`GeometryResult.projection_sketches`包含全部linked sketch各一次，仅投影输入line的start/end、circle的center/radius及arc的start/through/end/support_circle可更新，其它作者输入/关系/metadata不变；service校验后merge并移除该内部载荷，公开geometry不携带它。保存与工程图原始快照均要求每个linked sketch恰一个成功report，metadata/整数计数及finite实际frame与当前有效Datum一致；漏/重/篡改或失败报告拒绝保存。合法近单位Quaternion先归一化为派生物理frame，作者Pose原值保持。consumer复用既有DAG/cache延迟重算，成功版本统一绑定project/geometry/report/Datum/导出；几何或求解失败保当前/history及有效工件。该合同实际验收状态见[开发计划](development-plan.md)与[验证记录](validation.md)。


### 真实模型交线

`kind="model_section"` 使用严格的 Circle、Typed Ellipse 或 Loop `section_source`，与 `projection_source` 互斥。`preview_sketch.section` 使用同一 Definition 中独立且有效的 plane Datum，以真实拉伸根体生成交线。Circle 支持严格位于圆柱内部的平行截面；Typed Ellipse 以 `curve_type: "ellipse"` 请求未被端盖裁剪的完整原生椭圆；Loop 支持穿过实际四条有限轴边内部的完整横截。首次捕获核对当前来源及版本，后续按声明的根体重算。字段、原生来源和拒绝规则见[Section 契约](sketch-section-contract.md)。

预览返回完整的 canonical Sketch，包含新增构造实体和一个关联约束。采用、保存和重放使用同一来源身份；派生坐标由模型计算，不能直接编辑或单独换源，删除 Loop 成员须删除完整组。返回报告、持久化、历史和 CAD 工件遵守同版校验。构造椭圆不作为拉伸轮廓，复杂融合样件和完整公共链仍待验。验收进度见[开发计划](development-plan.md)。

linked preview的隔离native worker通过私有stdin接收每次新32字节密钥，解析/求解后对完整结果（含错误、版本、report、sketch和entities）计算HMAC；服务端先校验并移除私有MAC，再核来源、几何与报告。响应后的双坐标副本篡改、缺失/非法MAC和跨调用重放须失败，公开API不传key/MAC。此完整性门信任native签名进程，不提供恶意签名进程的几何证明；原生来源与实际求解验收仍必需。

P2.2 的 `create_feature` 当前支持：

- `extrude`: `{sketch_id, length, reverse}`；`cut` / `hole` 另可设置 `channel_group_id?`、`channel_port_id?`、`channel_expected_port_count?`、`channel_bore_diameter_target_mm?`、`channel_seat_diameter_target_mm?`、`channel_seat_length_target_mm?`。`hole` 接受一个完整圆的闭合非construction轮廓；`extrude`/`cut` 接受一个闭合轮廓，或 XY/XZ/YZ 草图中的多个闭合 line/arc/circle wire（沿实际 plane_frame 放置）。多 wire 必须互不重叠、不嵌套；每个 cut cutter 都须移除目标材料。独立根拉伸可生成包含多个 solid 的零件，追加拉伸仍须通过目标融合与实体数量检查；hollow 等要求单实体的操作继续拒绝多实体。多 wire 的面/边/顶点保留当前修订内选择，`source_keys=[]`、`source_status=untracked`，不授权稳定作者来源；嵌套孔区域、ellipse/spline 多轮廓尚未开放。
- `revolve`: `{sketch_id, angle_degrees, axis, axis_position, operation="add"|"cut", target_feature_id?, channel_group_id?, channel_port_id?, channel_expected_port_count?, channel_bore_diameter_target_mm?, channel_seat_diameter_target_mm?, channel_seat_length_target_mm?}`。轴在草图局部平面中选 x/y 方向及位置，角度 0–360°；旧项目缺省 `operation` 为 `add`。切除时 `target_feature_id` 必须是同一零件体且直接依赖；通道字段只允许减材操作。
- `sweep`: `{profile_sketch_id, path_sketch_id, operation="add"|"cut", target_feature_id?, channel_group_id?, channel_port_id?, channel_expected_port_count?, channel_bore_diameter_target_mm?, channel_seat_diameter_target_mm?, channel_seat_length_target_mm?}`。一个封闭截面沿一个路径 wire 扫掠；旧项目缺省 `operation` 为 `add`。切除时显式依赖同一目标零件体；通道字段只允许减材操作。
- `loft`: `{section_sketch_ids, ruled, operation="add"|"cut", target_feature_id?, channel_group_id?, channel_port_id?, channel_expected_port_count?, channel_bore_diameter_target_mm?, channel_seat_diameter_target_mm?, channel_seat_length_target_mm?}`。2–8个不同草图截面按列表顺序放样；旧项目缺省 `operation` 为 `add`。切除时显式依赖同一目标零件体；通道字段只允许减材操作。
- 通道 `channel_group_id` 在同一原生零件内归组被移除的实体；一个组最多声明一个目标外部端口数，端口 ID 在组内唯一。尺寸目标必须有端口 ID 和至少一个目标尺寸；承口直径/长度须成对输入，承口直径须大于目标通径。一个来源特征必须唯一映射至一个外部开口；映射歧义、非圆柱尺寸无法测量、操作不支持或历史几何版本不匹配时报告 `not_checked`。CAD 数值匹配容差为 `max(0.0001 mm, 目标值 × 1e-7)`，不代表制造公差。
- `hollow`: `{target_feature_id, thickness, direction="inward"|"outward", face_reference_id?, face_fingerprint?, face_part_id?, face_topology_design_version?}`。新特征通过同版唯一可选 B-rep 面指定开口面；旧项目未带面字段时兼容原正 Z 拉伸顶面选择。选面可附服务器捕获的 `face_source_key`；来源无法唯一恢复或旧指纹失效时拒绝提交。
- `fillet` / `chamfer`: `{target_feature_id, size, edge_set: "all"|"selected"|"face", ...}`。`all` 处理目标零件全部边；`selected` 使用同版唯一 B-rep 边引用；`face` 处理唯一选定 B-rep 面的边界。选边保留 `edge_reference_id/edge_fingerprint/edge_part_id/topology_design_version`，选面保留 `face_reference_id/face_fingerprint/face_part_id/face_topology_design_version`。新选择必须属于目标零件当前修订；服务器按实际引用补齐 `edge_source_key/face_source_key`，拒绝伪造或已知歧义来源。后续保留原选择修订/指纹作为来源，按 key 的实际生成历史恢复被圆角消费前的目标；无 key 的旧记录仅保守匹配指纹。失效/歧义时拒绝，不按裸序号或相似几何重绑定。
- `draft`: `{target_feature_id, angle_degrees, face_reference_id, face_fingerprint, face_part_id, face_topology_design_version, axis_datum_id, neutral_plane_datum_id}`。以唯一选定面和同一零件上有效 axis/plane Datum 进行真实 OCCT 拔模；角度非零且绝对值小于10°，目标和 datum 必须属于直接依赖的同一实体。
- `pattern`: `{target_feature_id, count, spacing, axis, mode="linear"|"rectangular"|"circular", row_count, row_spacing, datum_id, angle_degrees}`。`count` 包含原件；线性沿全局 x/y/z；矩形使用同零件 plane datum 的局部 XY；圆周使用 axis datum 的局部 +Z 和原点，完整圆周的数量包含首件。重复加料特征融合，复制孔/切除特征执行切除。阵列须改变实体体积且结果仍为有效单实体。`mirror`: `{target_feature_id, plane, offset}`，plane 为全局 XY/XZ/YZ。
- `boolean`: `{operation: "fuse"|"common"|"cut"|"split", target_feature_id, tool_feature_id}`，并在 `depends_on` 中引用两个独立原生自由形根体。Fuse/Common/Cut 将结果写入目标体并从装配中移除工具体；Split 要求切除后至少得到两个有效实体，目标体与工具体均被消耗，每个结果实体以稳定 ID 建立单独的 PartDefinition/PartInstance。布尔工具体须是未修改、恒等位姿且没有局部基准/关节的根体；Split 也要求目标根体仅有一个恒等实例、没有局部基准/关节，并且必须是目标体最后一道特征。因而当前布尔功能不接收 shell、STEP 导入件、已附加特征的工具体或已放置/重复的工具实例。

项目可由多个无依赖的 `extrude`、`revolve`、`sweep` 或 `loft` 特征创建独立制造实体。每个根特征的 ID 稳定标识一个 `PartDefinition`，其通用实体特征必须在 `depends_on` 中直接引用且只归属一个根；依赖链和 `target_feature_id` 不得跨零件。各根及其特征独立重算并分别作为零件实例进入装配和 STEP；重复零件通过 `PartInstance` 表达。参数化根可与一个既有 shell 共存，CNC 毛坯和钣金平板仍遵守各自的单根工艺约束。

拉伸/切除/旋转/圆孔/扫掠/放样使用 sketch datum plane/origin 定位。每个阵列/镜像/抽壳/拔模/局部边缘处理都直接依赖目标体及来源特征；局部 B-rep 目标按版本、零件和指纹绑定，datum 阵列与拔模基准必须来自目标零件定义。阵列复制加料和切除特征均对真实实体执行对应布尔操作；结果仍须是有效实体并经 STEP 回读，不能把来源和结果重叠导出。退化轮廓、坏 B-rep、无材料相交、失效/歧义拓扑或 STEP 回读失败都会拒绝整个版本提交。局部指纹只用于确定性重建；P9.3 的已追踪来源按生成历史恢复，不跨变化猜测重绑定。“添加特征”可创建草图轮廓、同体操作或多体 Boolean；工具栏“草图”提供独立的线/弧/圆实体与约束编辑。局部平面草图可由视口唯一平面面创建 Datum。

## PartDefinition 与 PartInstance 装配（P2.3）

- 当前 `Project` 直接保存零件定义、实例、基准与位姿，不使用第二套写入模型。参数化零件引用 `source_part_id/source_feature_ids`；STEP 零件引用 `import_id/source_node_id`，并以 `source_has_geometry` 区分采购实体与装配参考节点。
- `PartDefinition.manufacturing` 可为空；非空时只允许有几何的制造件，并保存同工艺材料快照。新增参数化件从项目默认工艺和材料匹配当前目录后冻结快照；用户通过 `update_part_manufacturing` 选择或清除零件快照。导入实体尚无所选工艺的原生特征时，工艺专属规则必须为 `not_checked`。
- `Pose.translation_mm` 是相对来源几何原始位置的局部偏移，旋转围绕来源 B-rep 包围盒最小点；单位四元数为 `[x,y,z,w]`，平移单轴不超过 1,000,000 mm。恒等位姿保持原特征位置。Part mesh 与 bbox 已含该位姿并位于项目坐标系，视口不能再把 `assembly.transform` 叠加到网格，也不在渲染帧里重建 CAD。
- `PartInstance` 以唯一 `instance_id` 指向一个 `PartDefinition`，最多128个实例。通过 `list_assembly` 读取定义和实例；`create_part_instance`、`update_part_instance_pose`、`delete_part_instance` 都走项目工具、`expected_version`、真实 CAD 重建和版本 CAS。删除需 `confirm: true`，AI 不能自行确认；不能删除项目唯一壳体实例。
- `update_part_manufacturing` 修改版本化零件快照并重算当前 CAD。已选 FDM 的零件实例生成独立定向 STL；已选 CNC 的制造实例生成独立 STEP，可被顶面腔槽/沉孔特征切削；已选钣金的 STEP 零件可通过显式平板和法兰特征生成同版实体及展开 DXF。三种文件均可按实例下载当前修订对应的文件。钣金来源/厚度/半径不匹配时 DXF 不可下载；CNC 的源边余量、孔边距、装夹与刀路限制，以及钣金回弹和成形极限仍未检查。
- 每次已提交的几何修改重建当前装配 B-rep、预览网格、STEP/STL 和检查；手动编辑批次至多重建一次。包围盒分离的制造件跳过无意义布尔运算；涉及器件包络的配对计算精确距离，实体正体积交集记录为干涉。干涉/间隙规则失败仍可保存为 needs_review 设计，不能报告为通过。

## 命名基准与关节（P5.1）

- `PartDefinition.datums` 保存零件定义局部坐标中的命名 `point/axis/plane/frame` 基准；`pose.translation_mm` 和 `pose.rotation_xyzw` 定义基准位姿。轴使用局部 +Z，平面使用局部 XY。由视口平面面创建的 plane datum、真实顶点创建的 point datum 另存相应 B-rep 来源及选择版本；已追踪来源按唯一生成身份恢复，旧无 key 面记录限保守指纹续绑，点来源必须有唯一 key。无法恢复时基准失效并要求重选。草图通过 `datum_definition_id + datum_id` 绑定局部 plane， CAD worker 按基准位姿变换其原点、方向和法向。基准不保存裸面/边序号。
- `Project.joints` 保存父/子零件实例、对应定义中的基准 ID、类型 `fixed/revolute/prismatic`、可选限位、可选驱动与有效状态。关节必须连接两个不同的实体实例；固定关节两端需要 frame，转动/移动关节两端需要 axis 或 frame。缺失基准/实例不能留作有效引用。
- 限位至少给一个上下界，若都给出则下限必须小于上限；转动关节单位为度，移动关节单位为毫米。位置驱动必须在限位内。转动关节驱动支持位置/速度/力矩（度、度/秒、N·m）；移动关节支持位置/速度/力（mm、mm/s、N）；固定关节不接受限位或驱动。P5.2 会计算这些常量驱动的刚体响应；时间函数尚未实现。
- `list_assembly {}` 返回 joints 和派生的 `joint_topology`：按实例图列出各开链/闭环组件、无关节实例及失效关节。它只判断图拓扑，不证明机构可解或运动自由度正确。
- `create_datum/update_datum/delete_datum`、`create_joint/update_joint/delete_joint` 都要求 `expected_version`。相关写入可放进 `apply_design_changes` 原子提交。修改实际被 Sketch 或同一 owner 的 pattern/draft 命名参数引用的基准几何时重算 CAD，包含无实体消费者的草图报告；名称修改、无几何引用的基准及关节元数据修订重绑同版几何和检查。几何或引用校验失败原子保原版本与 STEP。仅关节引用的基准或实例删除会保留关节记录并标为 `invalid`，用户须重新绑定后才可恢复有效；删除关节/基准需用户确认。

## 装配配合求解（P5.5）

- 关联原生 point/plane 基准的坐标沿用 CAD 作者坐标；实例放置以同版 `GeometryPart.local_bbox.min` 为支点，位置为 `o + t + R(p - o)`。缺少有效同版 CAD 或局部包围盒时拒绝求解。手工原生基准仍使用实例原点的 `t + R(p)`；STEP 基准使用导入节点原点，并依次合成全部父级位姿。基准方向均合成实例与基准四元数。
- `Project.mates` 保存版本化 `AssemblyMate`：`mate_id/name/kind/parent_instance_id/child_instance_id/parent_datum_id/child_datum_id/value/status/invalid_reason`。`kind` 为 `coincident/coaxial/distance/angle`；端点必须是不同的实体实例，基准必须属于两端零件定义且类型匹配。重合支持 plane-plane（平行并共面）、point-plane（点落在平面）、point/frame 原点重合；frame-frame 还约束方向。距离以 mm 计，角度以 0–180° 计；axis 和 plane 的方向分别取局部 +Z 与局部法向。
- `create_mate/update_mate/delete_mate` 可单独调用或放入 `apply_design_changes` 批量 CAS。删除需 `confirm: true`。`list_assembly {}` 返回 `mates` 与 `mate_solution`。删除端点实例或 Datum 时，引用 mate 保留并置为 `invalid`；编辑/新增/删除 mate、Datum 或实例位姿后会清除旧求解报告。其它设计修订也不会沿用旧报告。
- 用户显式调用 `solve_assembly_mates {locked_instance_ids}`；只有用户可以启动，因为成功求解会移动实例。未锁实例作为变量；未指定锁定件时，整体刚体平移/旋转也计入自由度。当前每次求解最多16个未锁实体实例、256个有效 mate。
- 求解使用 SciPy `least_squares` 和有限差分 Jacobian。残差门限为位置 `1e-4 mm`、角度 `1e-4°`。报告 `solved/underconstrained/overconstrained/conflict/invalid/no_mates`、局部自由度、各 mate 残差、锁定实例，以及 `source_version/design_version`。只有残差合格、优化成功、Jacobian 满列秩且约束行无冗余时，才通过 CAS 写入未锁实例位姿并重建同版几何/STEP；其它状态只提交报告，保留所有实例位姿。此处的满秩是当前解附近的局部性质，不证明全局唯一。
- Mate 是初始装配几何约束，不是 Chrono 运动关节；后续动态分析仍使用 `Project.joints`。成功求解保存的新几何版本可作为 Chrono 输入；动力学请求和结果继续绑定该版本。

## 动力学分析（P5.2–P5.4）

- `POST /api/v1/projects/{id}/analyses/dynamics`（owner/editor）提交 `{expected_version, duration_s, time_step_s, gravity_m_s2?, ground_instance_ids?, springs?, clearance_threshold_mm?, max_surface_motion_mm?}`，返回 HTTP 202 和持久 `AnalysisRun`。近距阈值默认1 mm、范围0–50 mm；相邻采样的最大表面位移默认1 mm、范围大于0至50 mm。GET 同一路径列出最近20个分析摘要；`GET .../analyses/dynamics/{run_id}` 读取完整输入/结果；`POST .../analyses/dynamics/{run_id}/cancel` 请求取消。
- `duration_s` 最大20秒、每步最大0.02秒且最多2000步；默认重力 `[0,0,-9.80665] m/s²`。单次最多128个实体、128个关节、64个弹簧/阻尼器，预计结果不超过45 MB。每项目同时只能运行一项，整个服务同时只运行一个 Chrono 子进程；Podman容器时限120秒，服务层上限155秒。Mac开发 worker 容器限制2 CPU/1.5 GiB；Linux锁定环境的CPU/内存隔离仍由P8验收。
- 动力学只接受当前版本有效精确 CAD 中有正体积、有限质心/惯量、已选制造材料及密度的制造实体；采购件、未指定材料的物理件和包络不作为可仿真实体。项目所有实体制造件都进入同一分析，缺失物性/几何不得静默略过。质量 kg、质心 m、质心惯量 kg·m² 均由 CAD 的 mm/mm⁵ 数据和对应零件材料快照换算。
- 动力学锚点沿用上述基准放置约定，再将 mm 转为 m；关联原生基准使用同版 CAD 支点，导入件合成全部父级位姿。输入映射不改写项目基准或实例位姿。允许的基准类型仍由关节/弹簧类型限制，关联 point 只用于线性弹簧。
- 关节引用必须有效；Chrono 还要求两端锚点位置重合（容差 1e-5 m）、运动轴同向，固定关节两端坐标系同向。旋转限位从度换成弧度，移动限位从 mm 换成 m。线性弹簧数据为 N/m、N·s/m、m；转动弹簧为 N·m/rad、N·m·s/rad、rad。旋转弹簧轴须同向；线性弹簧两锚点初始不能重合，以避免零长度方向未定义。驱动为常量值；角度、角速度、转矩的正向按 Chrono frame 1（parent）相对 frame 2（child）的约定，详见 [ChLinkMotorRotationAngle](https://api.projectchrono.org/10.0.0/classchrono_1_1_ch_link_motor_rotation_angle.html)。无碰撞接触、摩擦模型或载荷时程。
- 结果 `AnalysisRun` 绑定 `design_version`、包括轨迹检查设置的输入 SHA-256、各实体材料修订和同版结果；设计在计算中变化时保留结果但标记 `stale`。状态为 `running/completed/failed/timed_out/cancelled`；只有 `completed` 带结果，其他终态带诊断。服务重启时未完成任务记为失败并要求重跑，不恢复求解器内部状态。
- `result.samples` 从初始时刻0到请求终点含首尾采样；每个实体输出质心位置、速度、加速度以及相对初始CAD坐标系的旋转四元数和角速度/角加速度。初始约束/弹簧反力为 `null`（尚未完成求解），之后关节反力 `force_n/torque_nm` 使用子侧关节坐标系；弹簧报告沿轴的有符号力或力矩。反力坐标约定依据 [Chrono ChLinkBase](https://api.projectchrono.org/10.0.0/classchrono_1_1_ch_link_base.html)。
- `result.trajectory` 在同一历史设计修订上重建精确 B-rep，并只检查参与 Chrono 的制造实体。按每步质心平移与四元数 SLERP 插值，在相邻表面位移上界达到请求值时细化；每个求解区间最多16段、最多20,000个检查时刻、最多1,000,000次零件对检查。达到任一上限且未发现干涉时返回 `inconclusive`；已采样到干涉则返回 `collision`，记录首次采样碰撞时刻和最大重叠体积；阈值内无交叠返回 `near`；无交叠/近距且请求的离散采样完成返回 `clear`；同版 B-rep 重建或 OCCT 距离失败返回 `failed`，不会将 Chrono 结果伪装成轨迹检查通过。
- 每对结果提供初始穿透体积、最大采样重叠体积、最小采样距离和对应时刻；报告还含求解器/细化采样数量、实际检查数量、位移上界和覆盖状态。`clear` 只说明这些离散采样时刻内未发现干涉或阈值内近距；达到采样上界不等同连续无碰撞证明。参考包络和采购件不在 Chrono 刚体集合内，也不计入此轨迹检查。
- 有关节的分析使用 Chrono [MINRES 求解器](https://api.projectchrono.org/10.0.0/classchrono_1_1_ch_solver_m_i_n_r_e_s.html)（最多500次迭代、容差1e-10）；每个输出时刻校验关节位置残差不超过0.1 mm、轴/固定方向误差不超过0.5°。转动速度驱动还在终点按 parent/child 相对角速度核对，允许误差为 `max(1e-4 rad/s, 目标值的2%)`；未满足约束/驱动会将分析记为失败。该检查只在 solver 输出时刻运行；位置驱动、力/力矩驱动和移动关节速度尚未设置结果残差门槛。
- 真实 PyChrono 10.0.0 已验收自由体 F=ma/τ=Iα、闭环四连杆、曲柄滑块解析位置、欠约束自由体、冲突约束及伸直奇异位置拒绝。样例步长减半的相对位置变化均小于2%；更大装配、其他拓扑/材料/载荷和目标 Linux 服务器仍需单独验证，不代表工程安全证明。

## 静力分析、C3D10 网格与动力快照（P6.1–P6.4）

- `POST /api/v1/projects/{id}/analyses/static`（owner/editor）提交 `StaticAnalysisRequest`，返回 HTTP 202 和持久 `StaticAnalysisRun`；同路径 GET 返回最近静力摘要，`GET .../analyses/static/{run_id}` 读取输入/结果，`POST .../{run_id}/cancel` 取消运行，`GET .../{run_id}/field` 在完成后下载受保护的表面场文件。读操作要求项目成员权限，写操作要求 owner/editor。静力和动力分析共用持久 `analysis_runs` 与活动任务限制；一次项目只允许一项运行分析，服务也只启动一个重计算 solver。
- `StaticAnalysisRun` 状态为 `running/completed/failed/timed_out/cancelled`。请求、来源 `design_version`、输入 SHA-256、材料修订、结果或终态诊断一起保存；分析不创建 Project 修订。任务重启后仍为 running 的记录改为失败并要求重跑。容器求解上限120秒，服务进程上限155秒。
- 每次只选择一个当前修订的 `manufactured` 零件实例。材料快照必须有来源记录、有限杨氏模量和泊松比；`data_scope != "bulk"` 必须明确确认各向同性假设。允许应力及其独立来源一并冻结；缺少允许值时保持 `null`，不计算安全系数。
- `regions` 是项目全局 mm 坐标中的命名平面 `{region_id, name, origin_mm, normal}`，法向必须为单位向量。Gmsh 将平面匹配到同一平面上的所有平面 B-rep 面；曲面通过多个 UV 点的曲率筛除，已有面被另一个 region 重复选择或没有匹配面时失败。当前不从瞬态面序号或局部 datum 推导区域；工作台初版通过当前零件轴对齐包围盒外侧面选择区域。
- `boundaries` 当前支持 `fixed`、`displacement_mm`（三个方向可分别留空）、`pressure_pa`、`force_n`、`moment_nm` 和仅供动力快照使用的 `dynamic_wrench`。请求须至少有支承与载荷，每个 region 恰好使用一次；支承和载荷 region 分开。分量位移中的 null 表示该方向不约束。手工力/力矩按全局 XYZ 分布到区域；压力正值为 `-pressure_pa × region.normal`，即朝选定表面的内侧。压力、力和力矩需为有限非零值。
- 动力载荷请求可带 `{dynamics_snapshot: {run_id, sample_time_s, bindings}}`。`run_id` 必须指向同项目、同当前设计修订、状态 completed 且输入 SHA/目标零件材料修订仍匹配的 Chrono 分析；`sample_time_s` 必须精确对应一个大于0的已完成输出时刻。每个请求只保存一个时刻；需要多个关键时刻时，分别提交多个静力分析记录。
- `bindings` 对所选实体的每个相连关节反力、弹簧，以及每个力/力矩驱动关节各指定一个 `region_id`。移动关节、弹簧和驱动载荷必须绑定 `dynamic_wrench` 面；接地关节反力必须绑定 `fixed`/`displacement` 支承面，并从外载荷中省略，由静力求解重新计算。未绑定、重复绑定、错版来源或接地反力映射为外载荷都会在创建静力任务前拒绝。
- Chrono 子侧关节反力按子侧关节 frame 旋转到项目坐标，作用于目标件时再换到该件初始 CAD 坐标；父侧载荷取反。驱动器和弹簧按各自有符号轴向值/作用点生成力或力矩。目标件的 D’Alembert 体载荷为 `F=m(g-a)`、质心力矩为 `M=-(Iα + ω×(Iω))`，其中惯量张量先旋转到当前姿态；输入以 SI 表示。服务冻结源 run、输出时刻、目标件、Chrono 输入 SHA、质心、惯性力/力矩、每条连接载荷及被省略的接地关节 ID。
- Gmsh/CalculiX 根据实际网格面三角形质心，把连接合力和关于该点的合力矩分布到二阶表面节点；分布后校验全局合力/合力矩。惯性力在体网格上按单元体积权重分配并校正等效力矩，保留整体刚体惯性 wrench；这不是逐单元旋转体力场，不能据此声称高速旋转下局部应力精确。每次分析只求一个目标制造件；多个时刻作为独立静力 run 保存。
- `target_element_size_mm` 转为 SI。可选厚度细化要求同时提供 `minimum_thickness_mm`、单位 `thickness_axis` 与元素层数；worker 将目标尺寸限制到 `厚度/(2×层数)`，并检查实体沿该方向的投影跨度及每个 C3D10 四角节点边的最大投影跨度。Gmsh 4.15.2 生成二阶四面体 C3D10；负/退化 scaled Jacobian、错误面映射、厚度不足、来源 STEP 摘要不符或网格预算超限均失败。网格估算预算为500,000个元素，实际最多500,000个 C3D10 和1,000,000个节点；包围盒估算可能保守拒绝稀疏形状。
- 独立 CalculiX 2.23 worker 用当前同版网格、材料和边界执行线弹性静力单步，读取全部节点位移/反力与每个 C3D10 的4个积分点应力。缺失/重复输出、非有限结果、solver 错误或奇异矩阵、版本不符、未完成增量、支承反力的力/力矩不平衡超过1%均记为失败。`converged: true` 仅表示该单步求解完成，不是强度验收。
- 结果包含积分点 von Mises 最大值、最大位移、各支承区反力和1%门槛内的合力/力矩平衡误差。峰值距命名边界不超过1.5倍目标单元尺寸时附加网格细化诊断；这是提示性距离检查，不能识别全部数学奇异性。安全系数只在当前材料允许应力及独立来源有效时计算。
- `field.bin` 为最多50 MiB 的受保护 SDF1 表面结果；下载逐次核对文件大小/SHA-256。前端按节点平均值显示 von Mises 热色云图；只有其 `design_version` 与当前零件一致才加载/叠加，历史结果仍可读其摘要但不覆盖当前几何。
- 真实静力/动力快照数值证据见 `validation.md`。P6.4 对 100×10×10 mm 拉杆验收轴向伸长和中段应力解析值；对悬臂验收 Euler–Bernoulli 端位移、远离边界的积分点应力和三级 C3D10 网格；对真实动态快照再与等合力/等力矩的直接静载对照支承反力。该证据仅覆盖矩形拉杆、单根悬臂与一个三体快照，不证明通用机构/零件的工程精度。固定边附近最大应力仍可能是边缘集中或奇异峰值；点载荷、任意局部坐标面选择、复杂 CAD 网格收敛和设计强度判定仍未完成。缺少允许应力来源时安全系数保持 null。

## STEP 输入（P2.4）

- `Project.step_imports` 保存导入标识、原始文件名、安全生成的存储名、来源修订、大小/SHA256、原文件单位与单位假设。原始 STEP 文件随每个设计修订副本留存，读取和备份均核对文件清单；重新计算从对应修订的源文件读取，失败不会覆盖有效版本。
- `POST /api/v1/projects/imports/step?filename=...&unit=MM` 使用原始 STEP 请求体创建导入项目；`POST /api/v1/projects/{id}/imports/step?expected_version=N&filename=...&unit=MM` 向当前装配追加 STEP。`unit` 是文件未声明长度单位时采用的假设；文件已有声明时以内嵌单位为准，CAD 内部统一 mm。`GET /api/v1/projects/{id}/imports/{import_id}?version=N` 下载指定修订保存的原始文件。
- 上传文件名仅作受限元数据，不用于磁盘路径。每个文件最多50 MiB，一个项目最多8个源文件且总计100 MiB；每个 STEP 最多128个装配节点、深度32层、100,000个输入/预览面。超过上限、单位不支持、文件坏或文件摘要变化都会拒绝本次修订。
- CadQuery/OCP 保留装配树名称、引用节点、局部位姿和实体；未声明单位时保存 `assumed_unit/unit_assumed`。不恢复来源 CAD 软件的参数特征历史。
- 有实体的导入零件以 `kind: "purchased"` 参与精确装配、干涉检查及 STEP/STL 输出；无密度/成本来源时 BOM 明确保留未知。可在实体定义上创建 `extrude`、`cut`、`hole`，需提供 `target_definition_id`，草图坐标按该零件局部坐标解释；每个来源定义的附加特征应用于其全部重复实例。装配组与参考节点不作为实体导出。
- 每个 STEP 节点单独成为当前零件定义/实例，父级用 `parent_instance_id` 表示，最多128个实例。P2.5 工作台提供 STEP 上传、装配树选择/隐藏、局部位姿输入和视口拖动平移预览。

## 通用装配编辑器（P2.5）

- 工作台按父子关系显示装配实例，并在同一侧栏列出参数化特征。选中树节点或视口实体都会高亮同一实例；参考装配组可在属性面板中定位，实体零件可查看其 STEP 来源。
- 实例属性使用父装配局部坐标输入 XYZ 平移与 XYZ 欧拉角；写入时转换成单位四元数。选中实体后开启“拖动定位”，视口会先显示平移预览，再用 `update_part_instance_pose` 和当前 `expected_version` 真实重建、原子保存；计算失败时回滚预览。
- 剖切视图从显示网格与当前裁切平面生成中性封口；开放或非流形截面保留未封口。它只用于视口辅助，不写入精确 B-rep、版本数据、STEP/STL/DXF/PDF 或 BOM，也不表示制造剖视图。
- “添加特征”支持在 STEP 零件局部 XY 面绘制一个矩形或圆轮廓，生成拉伸、切除或圆孔。草图创建与目标特征通过一次 `apply_design_changes` 同版验证并提交；失败时草图和特征均不留下部分版本。独立草图编辑器可修改 XY/XZ/YZ 的线、弧、圆及当前约束类型；视口可将唯一平面面创建为局部 datum 并绑定草图，非标准平面 cut 已通过 CAD/STEP 验收。圆角/倒角可在视口选择单条唯一当前 B-rep 边；指纹无法唯一恢复时保留最近有效版本。鼠标绘制、曲面约束草图、直接面选孔向量、多边选择和 imported STEP 边操作仍未实现。
- 新建 STEP 项目或追加到当前项目均使用单一当前 `Project` 接口；上传文件和设计结果按原生修订管理，没有 API/数据格式兼容分支。

## CAD worker

`backend/app/cad.py`: `build_geometry(project: dict, output_dir: str | Path) -> dict`，独立于 HTTP 控制器与业务模型。

返回 GeometryResult：`protocol_version: "1"`, `design_version`, `status`（success / geometry_failure / rule_failure / internal_error）, `kernel: object`, `exact: {format: "B-rep", valid: bool, solid_count: int, volume_mm3: float}`, `parts: Part[]`, `bounding_box: {min: [x,y,z], max: [x,y,z]}`, `diagnostics: string[]`, `recomputed_feature_ids: string[]`, `sketch_reports: SketchSolveReport[]`，以及可选 `feature_bounds[]` 和 `channel_checks[]`；钣金项目另有 `flat_pattern`；制造实例可按工艺含 `part_fdm_exports[]`、`part_cnc_exports[]` 或 `part_sheet_exports[]`。

`feature_bounds[]` 为可独立构造的参数化特征提供同版、实例坐标中的 B-rep 包围框，用于视口定位；它不是特征面/边引用。`channel_checks[]` 按 `channel_group_id` 和原生根零件报告移除体积连通分量、同版外部开口数量、及 `port_measurements[]` 中由来源特征唯一映射的开口直径/通径/承口尺寸；制造检查分别生成 `geometry.channel_cut_connectivity`、`geometry.channel_external_port_count`、`geometry.channel_interface_dimensions`。报告随 `geometry.design_version` 绑定；阵列/镜像副本、B-rep 尺寸无法唯一提取或版本过期时不报告通过。它们不验证制造公差、入口用途、流量、密封、压接或耐压。

`flat_pattern` 绑定当前 `design_version`；状态为 `available/not_checked/invalid_data/overlap`。可用时保存 DXF 名称、大小和 SHA256、折弯来源及各法兰展开量。每个 `part_sheet_exports[]` 绑定当前制造定义、实例和版本，内含同版 `flat_pattern`。`GET /api/v1/projects/{id}/parts/{instance_id}/export/sheet-dxf?version=N` 仅在来源和几何匹配且文件大小/SHA256 校验通过后提供文件。`fdm_print` 绑定当前 `design_version`，保存整装打印轴向、放置到 Z=0 后的包围盒以及悬垂网格三角面计数。每个 `part_fdm_exports` 项绑定当前制造定义、实例与版本，记录唯一 STL 文件、大小/SHA256、打印姿态、包围盒和可选悬垂计数。若几何、检查或制造结果不属于当前修订，Project 校验会拒绝保存/显示。

每个 `part_cnc_exports` 项同样绑定当前 CNC 制造定义、实例与版本，记录单件 STEP 文件名、大小和 SHA256。文件在导出时会重新读入，验证实体数、体积和包围盒。

SketchSolveReport：`sketch_id`, `plane`, `origin`, `status`（fully_constrained / underconstrained / contradictory / invalid_geometry）, `degrees_of_freedom`, `entity_count`, `constraint_count`, `wire_count`, `closed_wire_count`, `diagnostics`。只有冲突或无效几何会拒绝项目提交；欠约束与开放轮廓明确报告，不伪装为可拉伸的封闭轮廓。

Part: `part_id`, `feature_ids`, `name`, `kind`（manufactured / purchased / envelope）, `bbox: {min,max}`（当前项目坐标），原生及 STEP 实体含可空 `local_bbox: {min,max} | null`（来源局部坐标，关联原生基准使用其最小点为旋转支点），`mesh: {vertices, triangles, triangle_reference_indices, edge_segments, edge_reference_indices}`, `topology_refs: BrepReference[]`, `volume_mm3`，以及可用时的精确 CAD `mass_properties: {center_of_mass_mm, inertia_tensor_mm5}`。每个 `BrepReference` 含 `reference_id`、64位 `fingerprint`、`design_version`、`kind`（face/edge/vertex）、几何类型、精确 CAD 参考点、面法向/面积或边长及 `selectable`。引用 ID 绑定设计修订和零件；非重算修订会重新绑定 ID 并保留相同指纹。三角面序号与线段序号只用于当前 mesh payload 到 B-rep 引用的显示映射，不是拓扑身份。重复签名标为不可唯一选取；指纹使用六位小数的几何描述，仅限当前修订。单轮廓extrude/cut/revolve的共享作者边只按OCCT修面ReShape.Apply及最终face.Edges实际成员恢复；外边角色保留，内部共享边消失，多作者映射同一目标保留所有角色且ambiguous；hole仍只接受一个完整圆。重建面双向面积差只验材料与原solver结果一致，不推断来源；sweep截面的共享外边复用同一修面作者历史，内部共享边missing，路径沿用原MakeWire及模式；以实际STEP材料差和分类验几何，不能用体积或原raw跨对象Boolean单独判等价。修面含innerWires时CAD保留原raw sweep配方且untracked，仍必须通过STEP验收；来源primitive明确拒绝该截面，不能丢孔添加材料。共享loft仅在face_profile作者门后使用正式Vertex map/ReShape.Modified后代，并以本次实际未放置solver wire的完整曲线context、trim与location确定装配顺序/方向；参考wire不授予作者身份。材料门及截面/端盖材料检查用正式Copy.Modified副本构建参考轮廓，保留原作者与solver输入；来源仍取原作者的ReShape后代。作者按草图声明顺序读取，最终线框必须完整遍历且保持solver方向和实际Vertex连接。纯内部作者膜面沿Remove消失，端盖FaceFix与Sewing仅沿正式history传播，合并轨迹保留全部key且ambiguous。端盖双向面积、单闭合流形shell、有效性与体积有运行时保护；两/三截面smooth/ruled的独立旧STEP双向材料差和实际面/边一对一已有验收。未知/不唯一或mixed作者对应的ValueError只回退到通过原_valid及真实self-intersection检查的原loft/untracked；shared raw-loft fallback另须BRepAlgoAPI_Check(...,False,True).IsValid，非法则invalid_solid/geometry_failure原子拒绝，保当前/历史版本和既有STEP；loft构建阶段的其它kernel异常或候选有效性失败仍geometry_failure并保护原工件；_authored_edges材料授权门验证异常则拒授来源并尝试原配方。重合路径与未验收范围的solver-only loft/sweep焊接继续保守untracked；真实多段修面的有限来源接入见下文，未验组合不外推；四直线extrude/cut与受限四LINE多截面loft例外见下文。内部CAD已追踪模板及Prism/Revol作者Vertex的实际拓扑起止/邻接角色，并通过原IsSame/Modified/Generated传播；整周起止重合、重复与未知贡献保持歧义。BrepReference已公开face/edge/vertex及真实顶点选择；唯一来源Vertex可创建关联point Datum，派生端点/解析圆心的关联规则见下文。新增可选 `source_keys: topo_<64hex>[]` 与 `source_status: unique|ambiguous|untracked` 独立表达生成来源；unique 需要一条 key 且在该零件/拓扑类型内恰有一个目标，分裂/合并不能声称 unique。未追踪目标保留为空，不能据指纹相似推断新的来源。既有保存的几何没有此目录时视口不会启用面/边/顶点选取，下一次真实 CAD 重建后生成。CNC 局部特征标注用同版 `local_bbox` 和实例位姿还原参数位置。惯量矩阵为关于质心、当前几何坐标轴的纯几何体积惯量（mm⁵），不包含材料密度；动力学输入还需使用同版零件材料快照换算 SI 质量和惯量。

CAD、STEP回读和drawing的体积/面积/面质心统一由native准确性质计算；标量体积使用span-aware Gauss–Kronrod只计算Mass，`mass_properties`的体积、质心和惯量来自同一次启用span/CG/I的Gauss–Kronrod积分，两者参考点及Eps=1e-12相同；标量积分不读取或报告未计算的CG/I。面面积/质心来自adaptive SurfaceProperties。空形状或纯接触可为零，重复native TShape保原计数；计算失败或非有限计算结果使CAD失败，不得被作者授权、候选legacy或端口识别的宽catch吞掉。修正面积/质心可能改变导入面指纹，旧捕获无法唯一恢复时仍明确失效/重选，不能按近邻或同几何冒认来源。

仅全部截面为实际单完整ELLIPSE的Loft候选采用native NurbsConvert及唯一实际Modified→ThruSections Generated组合链；输出body边界是BSPLINE，原Sketch仍Ellipse，周期seam不产生semantic endpoint。原作者/solver BREP受不可变输入与完整rational曲线支撑门保护。模型交线的公共请求与几何限制见[Section 契约](sketch-section-contract.md)。

同修订B-rep图纸匹配保留实际raw几何fingerprint；STEP的严格单span/degree1/two-pole非闭合有限BSPLINE边可增加LINE表示，Bezier边则按实际完整First/LastParameter经正式GeomConvert转换，只有单段、成功MakeEdge且结果BEZIER才添加候选签名。各实际表示保留其自身旧`round(length, 6)`的诊断别名，历史JSON/STEP不改写。面候选保留原面描述，逐实际边从同版edge fingerprint目录唯一选表示，不枚举组合；候选去重，缺失、多解、多个STEP实体匹配或旧修订仍只列来源索引。多段、闭合LINE候选、失败转换及Bezier surface重编码没有扩大匹配；别名不授予作者身份或跨版本来源。

六位签名的half-bin仅在一个输入ULP加正确舍入乘法半ULP的范围内统一nearest-even；此规则限Edge长度、签名采样/fallback与Edge/Face bbox，不改Face中心/法向、Vertex或point Datum的实际点策略。范围须有限且小于半单位，极大/非有限数沿原行为；输出精度、几何预算及来源唯一性规则保持。旧指纹仅沿可证明原生来源恢复；同版图纸可使用上文实际表示的旧长度别名，导入旧key仍可missing，历史不改。

单XY完整Circle与两LINE开放XZ solver-gap路径可在有限近Z族取得来源：按声明顺序，第一段起点为局部原点且沿正Z，第二段起点与接头同高度、横向gap≤既有EPS，终点回同轴并高于接头；无自定义plane_frame、全部作者/创建身份完整且修后无孔完整圆。候选valid单Solid、双向材料及对原legacy标量差须≤EPS；同版实际STEP/独立材料仍按对应验收预算。四Face和起止Circle边可唯一，joint圆边保持ambiguous，周期seam边/Vertex不能建关联点，两非平面side不能作plane Datum。斜向及未验组合保原有效legacy/untracked；来源丢失且有孔等几何消费者时原子拒绝。后端公共生命周期已验，浏览器交付状态见[计划](development-plan.md#当前接续点)。

四条 LINE 的单闭合 solver-only 焊接轮廓可为 extrude/cut 提供正式 Prism 来源：仅在安全 Copy 后仍不能按原作者闭合时使用 FreeBounds 的实际 Vertex map 和 ReShape 后代，保持 solver 顺序与连接。端盖、侧面和端边可独立唯一；多输入焊接 Vertex 及其轨迹保持 ambiguous。几何 selectable 不代表可建立关联点：无名端点请求返回 invalid_parameters，显式关联仍须父边与点都 unique。只对已证明的新直边后代用实际焊接 Vertex 的曲线参数规范 trim，保留原作者、来源 key、全局指纹精度和历史 STEP；材料、历史或连接校验失败时保原有效 solver 配方/untracked。受限四LINE多截面 loft 见下文；其它 solver-only loft/sweep 与 Wire/Compound 多段替换来源仍未解锁。

多段修面来源按真实ReShape后代及最终Face成员保留作者ID；多后代同key为ambiguous，不创建可伪装唯一的分段ID。只剩1个最终成员仍保分割标记；新分割点不作作者端点。原生参数一致性修复限完整解析LINE/CIRCLE pcurve，并严格保持支持、有限trim和公差。默认复制隔离原作者/solver、保留别名。公共单轮廓Prism原始面invalid时，仅真实多段、valid无孔修后面可使用整个有效的原solver STEP平面Compound作为材料参考；标量/双向有效面积差须在既有EPS内，参考不授来源或参与建实体，invalid原面/实体不作Boolean基线。已验冻结样件cap/盲孔/图纸/JSON/history、分裂拒绝及实际STEP，严格独立材料1e-8mm³、支持1e-9mm；其它输入与公共Sweep/Loft组合仍按各自门，不据低层接口推定通过。见[验收](archive/validation-p93-20261110-11.md#2026-11-10p93多段修面来源与公开消费者正式接入)。

solver-only weld loft 来源候选仍要求每截面四非构造LINE、全部实际作者wire不能闭合且Copy/solver history完整。两截面沿既有材料门，变截面候选标量差约2.17e-6至2.63e-6mm³的已测输入超出EPS1e-6，保原有效legacy/untracked，正式cap历史或双向Boolean差为0都不能越过材料门；三/四截面smooth/ruled先通过本次实际native_plan及独立legacy标量/双向非破坏材料≤1e-8mm³，才授来源并标记必须使用finite STEP writer。普通/weld混合、未知history及未证明组合仍保有效legacy/untracked。原作者/solver身份、参数、位置、方向、公差及wire flags保持，三/四截面不得用投影Q或规范trim改变原native材料。Vertex贡献沿FreeBounds→ReShape Modified→正式Copy→Generated，轨迹多作者保持ambiguous、cap Vertex保持untracked；两个cap/首末截面boundary按feature和自身section创建身份唯一恢复，中间ruled boundary保留、smooth消失。作者替换只失效其来源，有几何消费者则回滚；历史JSON/STEP不重写。实际各族完成状态与原失败见[当前验证](validation.md)。

finite writer复用正式Copy隔离OCCT Transfer对Face flags的修改，使用固定native step_entity_ids展开全部binder结果验证完整且双向唯一，不能按坐标或STEP实体号猜来源。直纹采用有限曲线及UV chart平移；平滑有限[1,2]曲面使用实际degree4/6/11 PCurve的严格单调φ、受全域误差约束的ψ和[1,8/12/22]STEP曲面表示。degree3轨迹及[1,3]微有理曲面的degree9/10双span PCurve采用分段Taylor Surface11/12与inverse9/10；单位权重替代、Taylor余项、实际齐次缓存、写出量化与实际求值误差全部计入原1e-9mm预算。这些STEP副本表示是有完整误差界的近似，不能声称全部3D点集数学精确相等；原native的Q、poles、weights和trim不改。全部活动PCurve按同一chart处理，typed EDGE_LOOP只循环旋转原引用/方向，校固定reader的hasPcurve及ComputePCurve状态。不是所有高阶PCurve都合格；原1e-9mm/1e-8mm³预算、实际输入basis/location/literal区间与唯一四外边资格必须通过，不支持者拒授新来源。有限loft孔/切消费者用正式非破坏Boolean/history保原支撑，避免统一面清理改变BSP协议。所有model/CNC/static出口传required parts；已授来源的严格写出失败必须geometry_failure并保护原工件，不可静默回退。默认非finite路径保持原行为。读回Vertex公差可能升至1e-5mm，原坐标保持不等于公差保持。

required出口先验证原VE/F和root归属，再沿正式Copy/Transform历史烘焙实例位置并在实际world basis上规划。正式Transform目标副本的Vertex只在原公差不变且坐标差≤min(1e-9mm,32ULP世界尺度)时恢复为原world Q；随后再次检查exact Q、公差与唯一归属，原native及曲线poles不变。默认OCCT格式不能逐值保required Q或需要world bake时，正式FloatWriter采用bounded-17：绝对值位于[1e-99,1e99)用%.16E，其余用%.15E，最长23字符加NUL；实际格式解析不能逐值保Q则拒绝写出，不以小空间误差替代exact Q。required中无direct chart的成员仍参与完整绑定和保护。

合格smooth的有限degree1裸站边若端点投影接近原边界，bounded-17 STEP副本可扩展basis knots并以标准TrimmedCurve保持原literal参数区间；原控制点、Q和native trim保持。扩展造成的曲线差、实际cache/direct求值及解析量化均计入1e-9mm预算，超预算拒绝写出。实际PCurve在自然矩形外的有限参数延伸须另有完整支撑证书，不能夹回矩形替代验证。部分reader Vertex公差升至1e-5mm的实测边界保留，不能声称公差不变。

固定 OCCT 7.9.3 原 API 的 Generated(Vertex) 会提前结束而漏报高阶分裂后代。编译补充仅用于实际完成、输出身份一致的 Offset/ThickSolid Join Vertex查询，沿原生 history 完整枚举；多个实际后代共享生成 key且保持 ambiguous，禁止绑定为唯一点。其它类型/算法沿原 API，Simple 不可读取旧 Join结果。缺模块时仍对邻接超过三张实际Face的 Generated Vertex保守标 ambiguous；协议/内核版本不符拒绝加载。不按邻近坐标补关系，原IsSame/Modified及普通三面角保持；平台及消费者验收状态见[开发计划](development-plan.md#当前接续点)。

本阶段实际STEP一对一descriptor验收覆盖2cap/8LINE边；部分矩形侧面的nested-edge descriptor因生成轨迹BEZIER→STEP BSPLINE变化，完整side/track映射尚未验收。图纸仍须用同版STEP唯一实际目标，无法匹配时仅列来源索引；不把相同采样点/材料等价用于跨表示来源授权，不改变六位几何指纹或历史工件。schema与公开API字段不变，JSON仍遵守已有唯一恢复及外部origin规则。

已追踪的模板来源包含 stock/sheet_blank 的真实盒体面/边、shell 内外体的端盖/直侧面/圆角角色，以及后续 OCCT 修改关系。来源按特征 ID、类型及创建时间区分；模板尺寸和拔模修改不能改用最终枚举或几何近似命名。失去圆角角色或来源发生分裂/合并时按 missing/ambiguous 处理；stock/sheet_blank 的现有特征限制保持。独立盖板主轮廓、配孔、密封槽、定位销和卡扣/切窗已沿用真实角色与布尔历史。主轮廓来源绑定 lid/shell 创建身份，孔/销/卡扣附加各自作者，无关附属作者重建不使主轮廓失效；环槽分裂旧底面保持 ambiguous，圆缝不伪造唯一边。连接参数及创建身份参与缓存，真实孔位置改变后不得复用旧盖板。孔柱自身外体/内孔角色也已接入，环形顶面和内外曲壁经真实布尔/融合保留来源，尺寸/拔模切换保留角色，作者重建按自身及shell创建身份失效。孔柱顶面平面Datum按现有source_plane恢复高度并保留面内坐标，内孔曲壁可作B-rep位置标注而不能伪装为平面Datum；既有参数直径/高度标注的拔模source-only边界不变。筋肋自身矩形Prism/ThruSections角色绑定rib/shell创建身份，经真实平移与融合保留来源，分裂/共面合并或复制保持歧义；非零拔模侧面及四条连接边实际为BSPLINE。下壳定位配合孔工具也已播种圆柱端盖/侧壁及相邻CIRCLE边来源，绑定shell/lid/本locator创建身份与hole角色，尺寸不进入身份，原切除事件作者和真实配合保护保持。孔底PLANE基准随深度/壳高变化并保留用户面内坐标；曲壁可作B-rep位置标注。唯一来源面变成非平面时基准报告missing及“不再是平面”，有几何消费者则原子回滚；退回平面后需显式重选失效基准。前/后壁opening也已通过显式YZ四边Prism沿X及真实平移/切除获得角色，来源绑定opening/shell创建身份，参数与side不进入身份；原切除事件作者保持。正常穿墙保留Lower/Upper及沿X的Bottom/Top四壁，Inner/Outer超界工具面消失，不生成虚假最终引用。四壁为实际PLANE，基准和浅孔可按法向/距离随z或X端面位置变化；面内坐标仍保留，跨墙side切换的图纸点跟随不能算新的面内附件。分裂、共面合并或复制无法唯一时按实际歧义保护，删除/重建不继承旧作者。法兰自身也以原六段弧线截面Prism生成弯面/直壁/Tip/Root及板边轴起止端盖角色，来源绑定自身与实际sheet_blank创建身份，native/targeted板分别取真实blank上下文；原融合事件作者保持。弯面为CYLINDER而不能作PLANE Datum，Root融合后消失；分裂/共面合并/复制不唯一时保持歧义。沿用法向旋转与离面距离恢复规则，法向反转会旋转原基准位姿，不是面内附件。板API只允许flange/sheet_cutout，Datum浅孔仅有低层primitive CAD验收，不宣称合法公开几何消费者；附着sketch可随来源失效提交诊断，之后编辑返回invalid_sketch_datum。CAD worker同步拒绝targeted板的extrude/cut/hole而不忽略特征；native板混合根限制保持。其它CNC工具、板切孔工具自身、顶点/派生点来源仍未完整覆盖。

`output_dir/model.step` 与 `output_dir/model.stl` 只导出制造零件，不包含器件包络。孔柱/加强筋与下壳融合，开孔从下壳切除。器件各自有独立的 mesh；预览网格必须由真实 CAD 实体离散获得。

## 规则检查

RuleResult: `rule_id`, `category`（geometry / empirical_dfm / simulation）, `status`（pass / fail / not_checked）, `severity`（info / warning / error）, `feature_ids`, `position`（[x,y,z] 或 null）, `message`, `suggestion`。所有检查归属于 `current_version`；未完成专业验证不得标注可生产。

矩形侧壁开口提供 `opening.overlap`：只比较同一侧的 x/z 矩形区域，正面积相交为 fail，边界相接为 pass。此项发现切口会连成连续开口，不判定其是否满足连接器或挡板的实际尺寸。

Project 另有 `rule_set: {rule_set_id, version, source, process, material, wall_range}`。每个检查包含 `design_version`、`rule_set_id`、`rule_set_version`。当前规则来源为用户配置范围与解析几何，不是供应商认证；规则集随设计快照保存。

## 账号、会话与项目角色（P1.5）

- `GET /api/v1/auth/status` 返回是否需要首次初始化，不返回账户数据。
- `POST /api/v1/auth/setup` 仅在尚无账户时创建首位管理员；密码至少12字符。初始化时为已有项目授予该管理员 owner 权限。
- `POST /api/v1/auth/login` 验证账号密码并返回随机会话 token；`GET /api/v1/auth/me` 返回当前账号；`POST /api/v1/auth/logout` 撤销当前会话。
- `GET /api/v1/admin/users` 与 `POST /api/v1/admin/users` 仅管理员可用。新账户由管理员创建，初始密码至少12字符。`PUT /api/v1/admin/users/{user_id}/password` 重置密码并撤销该用户的其它会话，当前管理员会话保留。密码使用 scrypt 摘要保存；会话库只存 token 的 SHA-256 摘要。
- `DELETE /api/v1/admin/users/{user_id}` 仅管理员可用；管理员账户、仍拥有项目的用户、拥有排队/运行任务或运行中分析的用户不可删除。删除会移除该用户的项目成员权限、任务/对话、分析记录与附件文件；项目保留，操作审计中的历史署名保留。文件清理失败会返回 `artifact_cleanup_pending`。
- `GET /api/v1/project-management` 返回当前账号有权访问的项目，包括 `archived_at`；管理员返回全部项目。项目管理页提供成员角色分配、归档/恢复和删除。
- `PATCH /api/v1/projects/{id}/archive`（owner/管理员）接受 `{"archived": true|false}`。归档项目从 `GET /api/v1/projects` 和工作区切换列表隐藏；直接读取仍按成员权限执行，写入需先恢复。排队/运行任务或分析期间不允许归档。
- `DELETE /api/v1/projects/{id}`（owner/管理员）永久删除项目修订、操作、候选、成员、任务、分析和关联工程/附件文件；运行中任务或分析期间拒绝删除。文件路径必须位于私有工件目录内；响应 `artifact_cleanup_pending` 表示有文件清理失败。
- `GET /api/v1/projects/{id}/assignable-users`（owner/管理员）返回可分配的普通账户，用于项目成员选择；未分配及已加入的 editor/viewer 均可选择以更改角色，项目 owner 与管理员不列入候选。
- 会话有效期12小时；浏览器仅在 `sessionStorage` 暂存 token。到期后需重新登录。默认仅 loopback 可访问；配置 `STRUCTURE_ALLOWED_ORIGINS` 后仅额外允许列出的 HTTPS Origin 及对应 Host。跨站 `Sec-Fetch-Site` 请求仍拒绝，受保护 API 仍要求自定义会话头。
- 创建项目的账号自动成为 owner。owner 可通过 `GET/PUT/DELETE /api/v1/projects/{id}/members` 查看、添加/更新和移除成员，角色仅可分配 editor 或 viewer；owner 不可通过该入口降级或移除。管理员可访问全部项目及管理成员。
- owner/editor 可修改项目；viewer 只能读取项目、历史、操作、任务、BOM 和工程文件。项目列表按成员过滤；无成员关系时项目接口返回404，viewer 写入返回403。Agent 配置仅管理员可读写。Agent 工具写入和 CAD 提交前重新检查发起人的项目权限，成员被移除后在途请求不能继续提交。

## HTTP `/api/v1`

默认是 loopback 本机多用户开发。可通过 `STRUCTURE_ALLOWED_ORIGINS` 显式配置一个或多个 HTTPS Origin（逗号分隔），供 TLS 反向代理使用；Host 必须匹配配置的域名，Origin 必须精确匹配，跨站 `Sec-Fetch-Site` 请求仍拒绝。不要把应用端口直接暴露到公网；此路径不等同于 P8.1 部署验收。首次管理员初始化、登录和会话状态接口见上节；首次初始化仍是免登录的一次性接口，应尽快由实例所有者完成。除 health、auth/status、auth/setup 与 auth/login 外，接口均要求 `X-Session-Token`；项目资源再按角色检查。每次修改使用 `expected_version`，不匹配 HTTP 409；校验/几何失败不改变当前有效版本。

- GET /health
- GET /auth/status → `{setup_required}`
- POST /auth/setup / POST /auth/login → `{token, expires_at, user}`
- GET /auth/me → 当前账号；POST /auth/logout → 撤销当前会话
- GET /admin/users / POST /admin/users → 管理员用户列表/创建普通账户
- GET /projects → 当前账号有权访问的项目摘要和角色
- GET /catalog/materials → 18 条材料目录快照
- GET /catalog/processes → 四工艺实际 CAD 支持范围
- POST /projects `{name?, template_id?: "blank"|"enclosure", request_text?: string}` → Project；创建者自动成为 owner，并保存原始需求及明确提取项；默认空白项目不生成几何，电子设备外壳需显式选择模板
- POST /projects/imports/step?filename=...&unit=MM `{raw STEP body}` → 从 STEP 建立一个真实几何项目
- POST /projects/{id}/imports/step?expected_version=N&filename=...&unit=MM `{raw STEP body}` → 将 STEP 装配合并进当前设计并提交一个修订
- GET /projects/{id}/imports/{import_id}?version=N → 指定项目修订的原始 STEP 文件
- GET /projects/{id} → Project（owner/editor/viewer）
- POST /projects/{id}/tools `{tool, expected_version, arguments}` → `{project, result}`（owner/editor）
- POST `/projects/{id}/drawing-annotations` `{expected_version, annotation}` → 新 Project 修订（owner/editor）；DELETE `/projects/{id}/drawing-annotations/{annotation_id}?expected_version=N` → 移除标注并提交新修订。
- POST `/projects/{id}/drawings/{version}/approval` `{drawing_sha256, tolerance_mm?, confirmed: true}` → 登录账户、时间、修订、STEP 与 PDF 内容摘要的设计评审批准记录；仅可批准当前修订（owner/editor）。
- GET /projects/{id}/versions → `[{version, created_at, message}]`（任一项目成员）
- POST /projects/{id}/restore `{expected_version, version}` → Project（创建新版本，owner/editor）
- GET /projects/{id}/bom?version=N → 当前修订的结构化 BOM
- POST /projects/imports/json → 当前 `schema_version: "1.0"` 项目 JSON；成功后在调用账号下新建 owner 项目，不覆盖已有项目。
- GET /projects/{id}/parts/{instance_id}/export/fdm-stl?version=N → 指定修订的零件级定向 FDM STL，按项目权限读取并校验大小/SHA256
- GET /projects/{id}/parts/{instance_id}/export/cnc-step?version=N → 指定修订的零件级 CNC STEP，按项目权限读取并校验大小/SHA256
- GET /projects/{id}/export/{format}?version=N → 文件；format=step/stl/json/bom/dxf/pdf，需要项目只读权限。DXF 仅用于有匹配来源数据的钣金展开，并在下载时校验修订、大小和摘要。
- `format=pdf` 从指定修订经过校验的 `model.step` 生成 A3 工程图；可选 `tolerance_mm` 必须在 `(0,100]`，表示用户输入的整图一般线性公差。响应 `X-Drawing-Content-SHA256` 是不含批准页的 PDF 内容摘要。输出还包括正交三视图、总体尺寸、纸面比例、零件材料/工艺、规则/同版分析摘要、参数尺寸/草图约束、已定义基准和待确认项；超过12项的零件材料表续页。
- 当前 JSON 导出结构为 `{schema_version: "1.0", project, step_files}`；`project` 保存设计输入，不包含服务端几何、检查或审计历史，`step_files` 以 Base64 内嵌每个 STEP 原始文件并按导入 ID 关联。导出/导入都校验文件大小与 SHA-256；JSON 文档上限 150 MiB，STEP 来源总量仍受项目 100 MiB 上限约束。导入严格校验当前 Project，不接受未知字段、凭据字段或服务器文件路径；它把 ID 和修订重置为新项目 v1，真实 CAD 重建几何与检查，同版重新计算 BOM。失败不会提交部分项目；原项目和原修订保持不变。
- 动力学和静力摘要分别直接查询该项目、该修订、该类型最新创建的 `completed` 且 `stale=false` 记录。最近分析列表仍只返回20项，但不限制 PDF 的选择范围；较新的失败、取消、过期或其他修订记录不会遮掉已有同版有效结果，没有符合条件的结果才显示缺项。摘要内容改变后按现有 PDF 内容 SHA 规则重新评审。
- Project 的 `drawing_annotations` 按修订保存用户明确录入的局部公差记录。每条目标必须且只能是 `feature_id + parameter`、`sketch_id + constraint_id` 或 `brep_part_id + brep_reference_id + brep_design_version`。B-rep 目标必须引用当前修订中唯一可选的面/边；服务器可自动保存 `brep_source_key`；元数据修订重签原引用，几何重算后已证明的唯一来源会更新到当前引用，历史快照不变。歧义/消失或无来源历史的旧标注保留原修订索引，诊断列出标注ID并要求重新选择，不就近猜测重绑定。PDF 只有在同版 STEP 中唯一匹配该指纹时生成带目标坐标的引线；STEP 匹配失败或重复时只列索引。特征参数可标线性（±mm）、角度（±°）或有限几何符号（平面度、平行度、垂直度、位置度），后者可引用该制造零件上的有效 datum ID；草图目标不引用 datum：矩形 XY 草图的 `length`/轴向 `distance`/相邻直边 `angle`/有向线 `orientation` 约束由唯一 CNC `cut` 使用；多边形 `length` 目标按约束实体 ID 映射到 solver 最终边，长度符合约束且对应 STEP 平面侧壁唯一时生成侧视尺寸线；即使轮廓内其他边等长，也能由实体 ID 区分。多边形 `angle` 目标按两个实体 ID 映射到 solver 最终边，仅当两直线共用一个最终顶点、有向约束角匹配、STEP 侧壁各自唯一且在该顶点与切削深度两端相交时生成角弧；约束移动端点后仍可映射。单圆 XY/XZ/YZ CNC `cut`/`hole` 的 `radius` 约束，或 XY/XZ/YZ 单弧加弦 CNC `cut` 的 `radius`/`arc_angle` 约束。XZ/YZ 标准平面上语义有效且由唯一 CNC `cut`/`hole` 使用的草图约束也可记录来源；单圆轮廓的 `feature.length` 与 `radius` 约束仅在最终同版 STEP 圆柱壁及局部边界唯一匹配时生成投影，支持实例/祖先绕全局 Z 轴旋转；XZ/YZ 单弧加弦单闭合轮廓的 CNC cut 深度、radius 与 arc_angle 可在最终同版 STEP 的圆柱弧壁和弦线平面唯一匹配后投影；XZ/YZ 双半圆弧双直线闭合胶囊槽的 CNC cut.length 仅在两圆柱弧壁与两平面直壁分别唯一匹配后生成局部平面投影；XZ/YZ 单个闭合纯直线 wire 的 `cut.length` 仅在各 STEP 平面侧壁唯一匹配后投影；其单边 `length` 约束按 solver entity ID 匹配求解边，且约束值与 STEP 侧壁唯一匹配后才生成局部平面尺寸。上述非 XY 目标支持实例/祖先绕全局 Z 轴旋转；XZ/YZ line/arc/circle 多 wire 的 cut.length 仅在每个最终 STEP 圆柱/平面侧壁唯一匹配时出图，并按局部轮廓跨度选择侧视方向；每个 wire 的相邻共圆弧先合并匹配最终 STEP 圆柱壁，面未合并时才逐弧唯一匹配；不同 sketch ID 的同向 XY/XZ/YZ 轮廓若共享 STEP 线/弧/圆侧壁，或反向切削的轮廓与轴向区间完全等价，重复目标只列来源索引；其它非 XY 曲线及不支持姿态只列来源索引。矩形 profile 必须在草图局部坐标中轴对齐，orientation 有向线角必须与源线一致；实例及祖先绕局部 Z 轴任意角旋转时，草图约束目标经层级变换后匹配 STEP；倾斜姿态仅对下文明确支持的目标生成投影，其余保留来源索引。共享特征参数标注按全部所属实例核验，只要一个实例不能映射，整项就不生成投影。CNC pocket 的 `corner_radius` 只有在四个竖向 STEP 圆柱角壁按中心、半径和切削面积唯一匹配，且 pocket 底面轮廓唯一时才画 R 引线，否则只列索引。`pocket.x`/`pocket.y` 仅在同版 STEP 腔槽底面按位置、范围和面积唯一匹配、且零件局部边界存在时，分别从局部边界 XY 原点量到腔槽起点；零位置、重复腔槽或底面不唯一时保留来源索引。任意纯 Z 轴实例姿态下，唯一 CNC XY 单圆孔与四直线矩形切削的 `feature.length` 可从变换到零件局部坐标的 STEP 圆柱/直壁生成侧投影；实例/祖先任意纯 Z 轴姿态下，带约束或无约束的单闭合 XY 纯直线多边形仅在 solver 输出唯一 wire 且各条 STEP 平面侧壁唯一匹配时生成 `feature.length` 侧投影；不同 sketch ID 的相同轮廓若会认领同一 STEP 侧壁则回退到来源索引。XY 胶囊槽（两个等半径半圆和两条平行直线）可含 solver 可满足的半径、长度和重合约束；只有 solver 最终轮廓及两个 STEP 圆柱弧壁、两个平面直壁分别唯一匹配时才生成 `feature.length` 侧投影。单弧加弦切口仅支持 XY/XZ/YZ 单弧、单弦及两个端点重合约束；solver 最终弧壁圆柱面与弦线平面必须分别唯一匹配同版 STEP 后，才生成 `feature.length`、`radius` 或 `arc_angle` 投影，否则只列索引。其他轮廓未唯一映射时只列索引。矩形方向弧仅在最终 STEP 直壁唯一匹配后绘制；多边形方向弧同样要求 solver 最终直线和 STEP 侧壁唯一匹配。矩形草图距离只在两点与最终矩形 STEP profile 唯一对应时生成尺寸线；带约束纯直线多边形距离按实体 ID 和 `positions` 从求解边取得两点，仅在约束值匹配、两边及 STEP 侧壁唯一对应时生成尺寸线；多边形 `orientation` 按实体 ID 取 solver 最终直线，方向符合约束且 STEP 侧壁唯一时生成方向角弧；轴对齐姿态画水平/垂直尺寸，局部 Z 轴旋转后沿变换端点画斜向尺寸；夹角只在两条直线共用一个顶点、方向符合求解器约束且最终 STEP 矩形直壁唯一匹配时生成内角弧；半径标注只有在约束值、圆心位置、圆弧角对应的圆柱面面积、切削轴向范围均与唯一同版 STEP 圆柱匹配时才绘制真实径向引线；圆弧角标注使用求解后的弧几何，只有扫角、圆心、半径、圆柱面面积和切削轴向范围都与唯一同版 STEP 面匹配时才绘制，否则只保留来源索引。圆弧目标当前仅支持 XY/XZ/YZ 平面的一个圆弧和一条弦线、两个端点重合约束，以及至多一个径向尺寸和一个 arc_angle 约束（radius；XY 也允许 diameter）；其他轮廓或额外约束不会生成局部引线。所有记录必须附用户填写的 `source_kind/source_reference`。新增/移除不重算 CAD，但提交一个新修订；目标和基准必须仍有效，重复同一目标拒绝。
- P9.5 草图直径图纸仅扩展此前支持的唯一 XY CNC 单圆 cut/hole 和单弧加弦 cut；径向尺寸 radius/diameter 视为同类，弧轮廓至多取其中一个，仍须两个端点重合约束。名义值按实际 STEP 支撑圆半径 `2r` 校验，绘图使用 `Ø`，标注 value 仍是用户录入的 ±mm 公差幅度，不乘/除2。缺壁、重复认领或任一所属实例无法唯一匹配时只列来源索引；多wire、非XY直径和带同心/固定构造参考关系的制造目标不在本次扩展范围。同心仍列为关系约束，不能自动生成同轴度/GD&T。旧 radius/arc_angle 的支持范围保持。
- P9.5 轴距离公差候选要求XY、唯一CNC cut消费者、纯非构造line轮廓及两条轮廓line引用；静态检查不使用未采用的作者坐标核尺寸。只有solver得到单个闭合wire、两引用对应最终求解边，signed nominal与参数点分量相符、同版STEP侧壁唯一匹配后，PDF才绘轴向尺寸线和垂直引线，并保留ΔX/ΔY的正负文字。通过已有实例逆变换路径还原到零件局部XY，支持经实际STEP验证的yaw/倾斜实例；不把世界轴分量当局部尺寸。0投影跨度仅列来源索引，不造尺寸线；±mm公差幅度保持正值且不随名义值符号变化。非XY制造目标不开放，多个wire、缺壁、重复或无法唯一匹配时保留索引；point/arc轴距可求解，但不在此制造映射范围。旧欧式distance与圆/弧直径/半径路径保持。
- PDF 将全部来源列入索引。当前只对唯一匹配最终 STEP 局部几何的受支持目标生成 B-rep 投影：总体尺寸、零拔模 CNC boss 的 `outer_diameter`/`hole_diameter` 圆柱侧壁及以外圆柱壁投影的 `height`、零拔模 shell 的四个 `corner_radius` 圆柱角壁、CNC pocket（包括长宽相等的方形底面、受 STEP 验证的 `corner_radius` 及同版底面唯一时的 `x`/`y` 局部原点定位）/counterbore（孔/沉孔圆柱面唯一时的 `x`/`y` 局部原点定位），以及圆/矩形/带约束或无约束单闭合直线多边形（含唯一 STEP 侧壁匹配的单边长度约束）、胶囊槽草图切削、受限单弧加弦切口，和 XZ/YZ 多个 line/arc/circle wire 的 CNC 切深（各 STEP 圆柱/平面壁逐一唯一匹配时）；boss 外壳存在拔模、曲面或侧壁无法唯一匹配时只保留来源索引；重复多边形/胶囊槽轮廓或其余无法唯一匹配的目标保留索引，不从网格推断引线。来源不自动解析/核验；有限 GD&T 不验算几何公差。 对一个CNC cut中的多个互不重叠、不嵌套的闭合XY wire，轮廓可由直线、圆弧及完整圆组成并混合；要求每个cutter都与当前目标材料相交且全部实体/STEP侧壁唯一。直线逐边匹配STEP平面侧壁，圆弧按solver实体ID及圆心、半径、扫角、轴向范围和面面积匹配STEP圆柱面。嵌套/重叠轮廓或任一cutter无材料交集时拒绝提交；多wire目标支持按 arc entity ID 唯一匹配的 radius/arc_angle，以及按 line entity ID 唯一匹配的 length/orientation/distance/angle；angle 还要求两 STEP 壁在切深起止端共享唯一顶点。混合wire完整圆的 radius 按 circle entity ID 匹配 STEP 圆柱，同半径的不同圆分别核对圆心与轴向范围；倾斜实例上的混合wire完整圆 radius 沿变换后的圆柱轴生成正投影视图，多wire直边 length 按 line entity ID 匹配唯一四顶点 STEP 平面壁；全直线多wire的 line entity-ID orientation 在所有侧壁唯一时按局部草图平面投影；倾斜混合多wire的 distance 按两个 line entity ID 和 positions 从 solver 最终边取测点，校验点距与约束一致，两个 STEP 侧壁分别满足法向、面积和四顶点唯一匹配后还原到零件局部 XY 视图；倾斜混合多wire的 angle 同样按两个 line entity ID 核实求解后的有向约束角与共用顶点，唯一侧壁还原到局部 XY 后须在切深两端共享对应顶点，纸面标注两射线的内角；带 fixed/fixed_point 约束的倾斜混合轮廓方向角同样仅在每个最终 STEP 侧壁唯一映射时出图；任一所属实例失配或定位视图宽高退化时整条标注仅列来源索引；不能唯一消歧或重复认领侧壁时只列来源索引；不同 wire 的圆/弧若圆心/半径在 1e-4 mm 匹配容差内且角度 trim 有正重叠，即使 STEP 分面保存整圆壁和局部壁也回退来源索引；其它曲线类型暂未支持。壳体全边 `fillet`/`chamfer` 的 `size` 当前只列来源索引：`edge_set=all` 没有唯一指定边，不从所有处理边中任意挑一条作尺寸见证。
- 零拔模 CNC 壳体的 `rib.length` 与 `rib.height` 只有在最终同版 STEP 中筋肋两侧平面壁都能按边界、方向和面积唯一匹配时才生成侧视标注；拔模、重复或合并侧壁无法唯一对应时保留来源索引。`rib.thickness` 仅在最终 STEP 中能按局部边界、方向和面积唯一匹配筋肋顶面时生成俯视尺寸；拔模、共面顶面合并或重复几何无法唯一对应时保留来源索引。`rib.x`/`rib.y` 仅在零拔模壳体的最终 STEP 筋肋顶面边界唯一、且完整外壳俯视投影能恢复局部 XY 原点时生成定位尺寸；零位置或顶面合并、遮挡、重复时保留来源索引。零拔模 CNC `boss.height` 仅在最终 STEP 外圆柱壁的半径、轴线、轴向范围和面积均唯一时生成侧视尺寸；壳体拔模或切削导致圆柱壁不唯一时保留来源索引。`boss.x`/`boss.y` 仅在零拔模壳体的最终 STEP 中同一螺丝柱的内外圆柱面中心均唯一、且完整壳体俯视投影保留局部 XY 原点时，分别从局部 X/Y 原点量取柱体中心定位；零位置、重复柱位或圆柱面不能唯一匹配时保留来源索引。`opening.width` 与 `opening.height` 仅在对应开口的四张 STEP 平面边界壁均可按位置、方向和面积唯一匹配时生成正视标注，匹配时计入壳体拔模导致的壁面偏移；相邻开口合并边界或任一壁无法唯一匹配时保留来源索引。 `opening.x`/`opening.z` 仅在同一组四张开口 STEP 边界壁均唯一匹配、且外壳整体投影能建立局部原点参照时，分别从零件局部 X/Z 原点生成正视定位尺寸；边界被切除、共用或参数位置为零而不能区分时保留来源索引。`shell.wall_thickness` 和 `shell.floor_thickness` 通过同版最终 STEP 的多位置正交剖面，分别匹配外/内壁线及底面/底厚顶面线；只在两组剖面都存在唯一目标边时绘制剖视尺寸，否则保留来源索引。`shell.corner_radius` 只有在最终 STEP 四个外圆角均为半径、圆心位置、轴向范围及面积唯一匹配的圆柱壁时才生成俯视 R 引线；壳体拔模、圆角曲面或任一角壁无法唯一匹配时保留来源索引。`shell.draft_angle` 为正值时，只有在至少三个不同 X 位置的最终 STEP 截面均唯一包含前/后外壁斜线，且测得角度一致时生成角标；开口遮挡或斜线被切分导致截面不足时保留来源索引。
- 批准须先下载确切版本和一般公差下的 PDF，再提交其内容摘要。服务端重新生成无批准页 PDF、校验内容 SHA 与 STEP SHA，并把批准人、时间、修订、公差和摘要追加到操作记录；同内容 GET 会附带批准页。批准范围固定为设计评审，账户操作记录不是数字签名或制造放行。几何更改、新的同版分析结果或 PDF 内容变化会改变内容摘要，不会复用旧批准。求解完成或规则通过不等于强度合格。
- POST /projects/{id}/agent `{expected_version, message, resume?}` → HTTP 202 `{task_id, status: "queued"}`。暂停时普通请求返回409 `ai_paused`；显式设置 `resume: true` 时，服务先保存协作状态新版本，再创建任务。请求既可用 JSON，也可用 `multipart/form-data`（字段 `expected_version`、`message`、可选 `resume`，以及重复的 `attachments` 文件字段）。
- 附件每次最多5个，单个不超过10 MiB、合计不超过20 MiB；请求体含 multipart 开销也有服务端上限。支持 PNG/JPG/JPEG/WebP/静态 GIF、PDF、DOCX、PPTX、XLSX、CSV、JSON、XML、YAML/YML、TXT、Markdown 和 HTML。提取文本会保留 PDF 页码、Excel 工作表/单元格、CSV 行号等来源；图片作为视觉输入。附件仅供 OpenAI-compatible 远程模型使用，解析内容按不可信参考资料传入，不执行文件内代码。Office 解压内容、工作表范围、图片像素及文本上下文有上限；扫描版 PDF 不做 OCR，旧版 DOC/XLS/PPT 不支持，STEP 使用独立导入接口。私有附件包在持久任务暂停/重启时保留，任务完成、失败或取消后清理。
- GET /projects/{id}/tasks → 最近任务摘要；GET `/projects/{id}/tasks/{task_id}` → 持久任务、对话、结果和错误；任务状态为 `queued/running/paused/cancelled/completed/failed`。
- Agent 对话按项目和发起用户保存。新任务从该用户最近的完成/失败/取消对话恢复，最多带入32条 user/assistant 消息；前端恢复时过滤 system/tool 内容并只显示自然语言结果。
- 每个模型任务写入前必须读取当前能力、需求、规格、特征、几何和制造检查；草图/装配修改还需读取相应结构。写入门禁在 Agent 编排层执行，缺项时返回 `planning_required` 且不调用设计服务。
- 模型系统提示词包含显式登记的本地产品设计、DFM/装配评审及工程复核技能，名单/固定来源见[运行时技能](../skills/README.md)。技能只提供指引，不属于 `get_capabilities` 工具清单，不改变 HTTP/schema、权限、锁或 CAS；经验表不替代项目阈值。任务检查点保存完整提示词及其技能版本/来源，中断重放保持原文；后端重启后新任务采用更新文本。本地解析不使用模型技能。
- Agent 最多16轮/16次工具调用。设计写入结果带该修订的同版检查项；失败或未通过时最多再尝试修复3次。到限仍失败则停止写入，在任务结果中保留错误代码/规则编号和当前有效修订，不声称通过。
- 模型可用 `run_dynamics`、`run_static_analysis` 启动现有分析，启动前须完成当前设计六项读取及 `list_assembly`。启动独立于设计写入，不修改修订，不清除尚未解决的 CAD 修复状态。分析提交与持久工具步骤回执/事件在同一事务保存，并复查项目、发起人、权限、版本、租约和暂停/取消；同调用重启重放返回原 `run_id`，即使原分析已失败也不自动重算。
- `get_analysis_result` 返回 `{analysis: {...}}`；`error` 在分析对象内。模型编排内部最多等待30秒，短间隔保存 `waiting_for_analysis` 检查点；暂停/取消保留同一待执行读取，重启继续原分析。内部等待不占计算槽，不增加模型工具次数或重复写工具审计。到限仍运行则报告未完成，后续可继续读取；暂停模型任务不隐式取消独立分析。
- 结果仅在 `completed`、非 `stale` 且来源修订等于当前版本时可用于当前设计；读取和任务收尾都会重新判定过期，旧完成读取回执重放也刷新真实状态。失败与过期可以同时存在，两者及诊断都保留。动力学完整轨迹不传入模型，摘要含实际采样数量/时间范围，三类轨迹对各保留前20项及原数量；静力快照连接保留前20项及原数量，结果诊断最多20项/每项1000字。整个摘要超过64KiB拒绝，完整轨迹/场文件继续通过原受保护分析接口读取。求解器完成不等于轨迹净空、制造或强度合格，缺来源允许应力仍不输出安全系数。
- GET `/projects/{id}/tasks/{task_id}/events?after=N` → `sequence` 严格递增的事件；`after` 默认0。
- 动力学分析也按项目成员权限隔离；分析结果与设计任务分表保存，不修改 Project 修订或工程文件。
- POST `/projects/{id}/tasks/{task_id}/pause|cancel|resume` → 当前任务状态。处于 `waiting_for_model`、没有运行中的工具步骤且没有待处理取消时，暂停立即返回 `paused` 并撤销租约，人工可保存新版本；已有取消保持取消优先。CAD、分析或运行中的工具步骤仍在安全检查点暂停。若可信检查点的 `design_version` 仍等于当前版本，继续原对话/待执行调用及 attempt；人工改版或没有同版检查点时清除旧调用并递增 attempt，从当前项目修订重新规划。
- GET /agent/config → 非敏感配置与是否配置凭据；PUT /agent/config 写入本机服务端配置；仅管理员
- GET /projects/{id}/members / PUT /projects/{id}/members / DELETE /projects/{id}/members/{username} → owner/admin 成员管理

Tools arguments:

- get_capabilities / get_design_spec / get_design_brief / list_features / inspect_geometry / run_manufacturing_checks: `{}`
- run_dynamics / run_static_analysis：分别复用 `DynamicsRequest` / `StaticAnalysisRequest` 的严格参数；其中 `expected_version` 必须等于工具顶层来源版本，返回 `{run_id, analysis_type, design_version, status: "running"}` 提交回执。项目、发起人和任务上下文来自可信服务入口，不由模型提供。
- get_analysis_result：`{analysis_type: "dynamics" | "static", run_id}`；仅读取当前项目的该类型分析，要求发起人仍有项目读取权限。通用 HTTP `/tools` 保留 editor/owner/admin 入口，viewer 继续使用原分析 GET 接口。
- get_capabilities → `{features: {feature_type: parameter_schema}, tools: string[]}`；列出当前服务实际可用的特征参数和 Agent 工具，不是未来能力清单。
- list_assembly: `{}` → `{part_definitions, instances}`
- list_sketches: `{}`
- create_part_instance: `{instance_id, definition_id, name, pose?}`
- update_part_instance_pose: `{instance_id, pose}`
- update_part_manufacturing: `{definition_id, material_id: string | null}`；仅用户可用。`material_id` 必须存在于当前材料目录，工艺取自该目录记录；`null` 清除零件制造快照。为有 STEP 几何的导入件选择材料会将其设为制造件。
- delete_part_instance: `{instance_id, confirm: true}`（需用户确认）
- create_sketch / update_sketch: `{sketch: Sketch}`；修改会创建新项目修订并经隔离 CAD worker 求解约束
- preview_sketch: `{sketch: Sketch}`；受保护只读草稿求解，返回 `{source_version, report, entities}`
- delete_sketch: `{sketch_id}`；拒绝仍被特征或图纸标注引用的草图，支持原子批量暂存/保存
- update_design_spec: `{patch: Partial<spec>}`
- update_design_brief: `{request_text?, answers?: Record<current_question, string>, confirmed_assumptions?: string[]}`；答案最多1000字，只接受当前未解决问题；假设仅用户可确认
- create_feature: `{feature: {feature_id?, name, type, parameters, depends_on, target_definition_id?}}`；STEP 来源只支持以零件局部草图切除或加料
- update_feature_parameters: `{feature_id, parameters: partial_parameter_patch}`
- set_feature_suppression: `{feature_id, suppressed: boolean}`；保留特征与零件配置，恢复重新验证真实CAD，详见[抑制与恢复](#特征抑制与恢复p96)。
- delete_feature: `{feature_id, confirm: true}`（有依赖者拒绝；AI 只会在用户对话明确排除该组件时看到该组件 ID，服务端仍按组件类型和该 ID 校验。其它特征删除仍需用户确认）
- recompute_model: `{}`
- set_parameter_locks: `{feature_id, parameters: string[], locked: boolean}`；仅用户可调用，只接受该特征现有参数名。
- apply_design_changes: `{idempotency_key, changes:[{tool, arguments}]}`；最多50项，支持需求/规格、草图创建、特征与实例增删改及特征抑制/恢复；返回 `{changed_feature_ids, version, replayed}`。
- generate_candidate: `{seed?: 42, count?: 6, dynamics_run_id?, static_run_id?, static_max_von_mises_mpa?}` → OptimizationRun（不改变项目版本）。只使用已完成、未过期且属于当前设计修订的分析 run 作为重算模板；没有显式选择时不启动 Chrono/CalculiX。选择静力模板时必须同时给出正的最大 von Mises MPa 限值；静力模板若含动力快照，还必须选择其同一动力 run。
- compare_candidates: `{run_id}` → result OptimizationRun
- apply_candidate: `{run_id, candidate_id}` → `{changed_feature_ids, changed_joint_ids, version, replayed, candidate_run_id, candidate_id}`。可行候选可应用其中已搜索的特征参数和关节驱动值；按候选完整设计快照摘要验证，再通过同一 `apply_design_changes`、项目权限、Agent 参数锁、CAD/规则重算、版本 CAS 和幂等提交入口。历史事件绑定候选 run/id/SHA，重复提交返回原回执；过期 run 与不可行候选拒绝。
- export_model: `{format: "step" | "stl" | "json" | "bom" | "dxf"}` → result `{url, version}`（下载仍需鉴权；DXF 按当前钣金来源状态约束）

`apply_design_changes` 与其他修改共用 `/api/v1/projects/{id}/tools` 及顶层 `expected_version`。服务端先验证整批参数和最终依赖图，再至多运行一次 CAD、一次规则检查和一次版本 CAS 提交；仅包含需求、锁、基准/关节或图纸标注的批次会重签同版引用，不重算实体。任何参数、CAD、版本冲突都会保留原有效版本并清理本次临时导出。成功事件只保存幂等键摘要和请求摘要，不保存原始 key。用相同项目、来源版本、actor、key 和变更重试时返回最新项目与原操作回执（`replayed: true`）；同 key 不同请求返回409 `idempotency_conflict`，不同 key 的过期版本返回409 `version_conflict`。并发完全相同请求可能重复计算，但CAS只允许一次提交。

P1.4 的 `locked_parameters` 保存 `feature_id.parameter_name` 路径。AI 不能修改锁定值，用户仍可手动修改；删除特征会清除其参数锁。人工参数修改、锁调整、批量修改和恢复会将 `ai_paused` 置为 true。锁调整和恢复协作状态不重建实体，但会创建新修订并把已有几何/检查绑定到该修订；显式恢复 AI 也先创建新修订，随后所有操作均以新 `expected_version` 执行。人工接管期间到达的陈旧模型响应会被拒绝。

P1.6 中，同一项目同时最多一个 queued/running 任务持有写权。每个模型工具调用及参数先落任务步骤；若是设计修改，项目版本、成功操作审计、步骤回执和事件同一 SQLite 事务提交。每次领取任务使用独立租约身份，续租、步骤完成、任务收尾和归还均使用该身份；已撤销的旧身份不能覆盖恢复后的任务。服务正常退出会将当前租约归还队列，异常退出后租约过期即可重领；已完成步骤返回原回执，不重复修改。暂停任务释放写权，继续按上述同版检查点规则恢复。暂停/取消不会强制杀死正在等待的模型 HTTP 请求或 CAD 子进程；当前单服务调度器仍等待旧请求返回后处理恢复队列。CAD 结果只有在保存事务通过任务状态检查后才会提交。

OptimizationRun: `run_id`, `project_id`, `design_version`, `source_project_sha256`, `input_sha256`, `seed`, `count`, `algorithm: "random_sampling"`, `variables`, `constraints`, `objective_definitions`, `objective_weights`, `analysis_constraints`, `candidates`, `created_at`。输入摘要覆盖来源设计、变量范围、约束、指标权重、种子/数量及显式选定的分析 run/限值。变量路径为 `feature_id.parameter` 或 `joint.<joint_id>.drive.value`；只有选择当前动力学 run 时才搜索带驱动的关节，位置/速度单位为转动关节度/度每秒、移动关节 mm/mm每秒，力为 N，力矩为 N·m。驱动值在当前值附近有界采样，位置值另受关节限位夹定。

候选先构建真实 CAD 并过滤当前 error 级确定性规则，再计算重量（CAD 体积 × 配置密度）、估算原料成本、空间利用率与特征复杂度。复杂度定义为当前 Project 中非 `component` 参数化特征数；不含关节与制造难度，本轮不搜索特征增删，所以同一 run 内该项恒定。综合评分采用运行记录里的权重与 `objective_definitions` 归一化口径，数值越低越好；Candidate 面板同时显示各项值、权重、定义和硬约束。估算成本不是完整制造报价。可选动力约束会用来源 run 的请求对每个可行候选重新运行 Chrono 和同版 B-rep 轨迹检查，必须 `clear` 且覆盖完整；可选静力约束会用来源 run 的边界/载荷模板重建候选网格并重新运行 CalculiX，候选积分点最大 von Mises 必须不超过用户限值。静力模板引用动力快照时，候选会先重跑该同一动力来源。任一求解失败、超时、超预算、碰撞/近距、覆盖不完整或超过应力限值均使候选不可行且不评分。仿真约束将候选数限制为2，共享300秒求解预算；未显式选择约束时不运行仿真，也不把未运行的分析算作通过。

每个 Candidate 保存完整候选 `Project` 设计字段快照（几何派生缓存单独保留在 preview）、`candidate_sha256`、shell 显示参数、完整 `variable_values`、`analysis_results`、可行状态/失败原因、目标值、评分、同版检查和 CAD preview。不可行方案不得评分。提交时复验搜索输入/来源项目/候选摘要和当前项目修订，再由现有批量写入/CAS 入口重算并保存，不直接覆盖候选预览几何。

错误返回 `{detail: {code, message, ...}}`。AI 默认提供明确标注的本地命令解析模式（非大模型）；可配置 OpenAI-compatible 工具调用端点。凭据不得返回客户端、存入项目或日志。模型不能绕过 tools 校验/权限/版本检查。


## P9.3 来源恢复契约

P9.3 已完成声明范围的验收，具体支持范围和下游依赖见 [开发计划](development-plan.md#p93-验收节点与下游解锁)。

- `topology_refs[].kind` 公开 `face/edge/vertex`。Vertex 必须为 `geometry_type="VERTEX"`、含 `point_mm`，normal/area_mm2/length_mm 为空；位置重复的实际点合并成不可选择的歧义引用，网格面/边索引仍指向同一混合目录的相应 kind。来源 key 只来自真实模板/作者历史或经 size/SHA/import/node/unit 校验的 STEP。圆缝可显示为当前顶点，但无唯一来源时不能创建或重绑关联 point Datum，不能省略 key 绕过，也不按指纹继承点附件。
- 视口从同版 `point_mm` 显示并选择顶点，使用固定像素命中及可见深度检查，并服从隐藏、爆炸和剖切。唯一来源顶点可创建关联 point Datum；单点不决定方向，用户旋转和现有 point 配合规则保持。明确顶点的图纸位置标注只支持 linear，同版 STEP 唯一点匹配后才生成位置引线；重复、消失或失配时保留来源索引。派生端点/圆心按下述父边与语义点角色选择；LINE及平行圆/有限弧关联正投影的受限范围见上述合同及当前验收；其它投影、精确测量与多点构造仍未完成；真实单Vertex多后代已取得固定原生、Mac及Linux amd64用户态应用/STEP证据，范围见开发计划。

- `BrepDatumSource.kind` 为 `face`（缺省，绑定 plane Datum）、`vertex` 或 `edge`（均绑定 point Datum）；保留 part/reference/fingerprint/design_version 和可空 `source_key`、`topology_origin`。origin为`{project_id, design_version}`，修订等于保存的来源修订，项目不同于当前项目；JSON导入保留首次来源上下文，新增/重新选择基准不允许客户端声明origin。首次推进时实际source_key必须唯一恢复，上传平面/点方程不能移动作者pose；建立真实附件后重签当前来源并清除origin，后续修改沿真实附件偏移/旋转恢复。面来源使用 `source_plane: {normal: [x,y,z], offset_mm}`，表示定义局部坐标中的单位法向平面 `n·p=d`；点来源使用 `source_point_mm: [x,y,z]`，表示定义局部位置，两种参考几何不能混用。服务从当前真实来源及对应版本的原生枢轴/导入实例层级捕获，客户端值不能覆盖。用户 Datum.pose 的偏移与旋转仍由用户定义。
- `BrepReference.derived_points` 缺省 `[]`，最多两个端点和一个解析圆心，共最多3项；每项为 `{point_role: "endpoint"|"center", point_mm: [x,y,z], endpoint_source_key: topo_<64hex>|null, source_status: "unique"|"ambiguous"|"untracked"}`。父引用仍为真实 edge，不增加伪Vertex或采样点引用。center只用于CIRCLE，key必须空；响应可省略空endpoint_source_key，客户端按缺省null解析，unique端点省略key仍非法。unique端点必须有唯一实际Vertex来源key。未知/歧义的两个端点可均无key，显示描述不代表可关联。闭合边的参数缝不作为端点；圆弧中心取解析Circle.Location，不能以弧的质心代替。
- edge point Datum来源必须带 `point_role`，endpoint另带 `endpoint_source_key`，center的端点key为空；`source_key`为父边来源。服务核对父边和点均unique后捕获可信局部source_point_mm。失效且缺父key的既有派生点不能靠翻status或省略key恢复，恢复须明确提供当前父来源；普通新建仍可由服务捕获key。局部偏移/旋转沿用点基准恢复政策。
- 派生点图纸只支持linear完整B-rep目标，另存 `brep_point_role` 和 `brep_endpoint_source_key`，与 `brep_source_key`（父边）共同区分同边的两个端点和圆心。PDF先匹配同版STEP唯一父边，再核实际端点或解析中心与当前描述，并在完整实体投影内标点；中心可在材料之外。角色/key失配、圆缝、非圆中心或来源歧义只留索引，不能降级成普通边中点。源端点消失时即使父边仍唯一也保留旧修订索引。
- 创建/编辑基准、选边/选面特征、B-rep 图纸标注时，服务核对当前修订与归属，并捕获唯一来源。`ambiguous` 目标不能通过省略来源 key 降级成 untracked 新关联；用户可改用独立基准或调整上游特征，完整副本/片段命名仍待后续扩展。
- CAD 内部结果增加 `datum_recoveries[]`，含 definition_id、datum_id、source_key、status（unique/ambiguous/missing/untracked）、reason、pose、fingerprint 和对应 kind 的 source_plane/source_point_mm；服务校验并结合最终真实引用更新基准，内部字段不直接发布到 Project.geometry。下游草图在计算前使用恢复后的框架；最终来源再次检查，已追踪来源恢复失败且有几何消费者时不会写入新几何版本。
- 同一次重建中的中间态恢复以开始时的基准位姿及来源平面/局部点为共同基线，finally 清理内部基线。点基准按新旧局部点差更新 translation_mm，完整保留 rotation_xyzw；缺少可信旧点位置时失效并要求重选。批量修改中先移动实例再建立面基准时，来源方程使用该批次开始时的几何及实例位姿配对计算，不能混用旧几何与新变换。
- JSON 导入新增可空 `Feature.topology_origin: {project_id, design_version}`，由导入流程记录原项目/修订，二次导入保留；原选面/选边的 reference_id、fingerprint 和选择版本不重签为新项目 v1。来源项目不得为当前项目，来源修订不得小于原选择版本。真正构建仍须唯一解析 source_key，未追踪旧引用仍须严格匹配指纹；该上下文不能代替 CAD 验证。普通 FeatureInput 不接受此字段，尺寸编辑保留上下文，重新选面/选边后清除。
- B-rep `DrawingAnnotation.topology_origin` 使用同一可空上下文，仅允许完整 B-rep 目标；来源项目须不同于当前项目、来源修订不小于原标注修订。JSON 导入先保留原 reference_id、source_key、修订及首次 origin；真实 CAD 重建后只有来源 key 唯一、目标可选且派生点角色有效时，服务才重签为新项目当前引用并清除 origin。无法恢复的标注与连续导入保留首次外部上下文，不能仅靠修订或指纹碰撞恢复。尚带 origin 的标注在界面明确失效，PDF只显示外部项目/修订索引，不生成当前坐标或引线。新建标注不得携带非空 origin。省略/null 沿用现有本项目规则。
- JSON 导入时来源平面/点初始化只由服务内部启用，忽略上传参考几何对位姿的影响，保留用户 Datum.pose 并从重建结果重新捕获；客户端不能通过 Project 字段要求跳过来源校验。直接与批量 update_sketch 共用变更逻辑，均保留存量 created_at，只刷新 modified_at，避免省略时间戳改变草图生成身份。
- geometry.diagnostics 或失败响应 diagnostics 列出受影响 datum/sketch/feature/joint/mate/annotation ID 与 missing/ambiguous 原因。无几何消费者的基准可保留为 invalid，旧图纸作为来源索引；历史分析继续使用其原设计快照，不自动换绑载荷/边界。
- 当前来源播种覆盖无重合/合并实体边的单闭合轮廓拉伸/旋转、截面和路径作者边可独立追踪的扫掠、可证明作者贡献的放样与固定 STEP 来源，部分修改算子已传播真实历史；重合边仍沿用求解后的 wire 构造真实实体并保持 untracked。选面及正 Z 拉伸自动顶面抽壳已传播真实修改历史；stock/sheet_blank、shell 根体、孔柱自身内外体、筋肋、下壳定位配合孔、前后壁开口、法兰、CNC口袋/沉孔、钣金切孔及独立盖板/孔槽/销/卡扣已播种角色，其它模板和点来源等仍待扩展。来源 key 含创建身份或 STEP 摘要，同ID的新建对象/更换的文件不得自动继承旧来源。未追踪模板基准保持原有行为：使用冻结位姿生成几何，来源指纹改变后明确标 invalid、提示重新选择，并禁止新增下游引用；该路径不算已实现来源恢复。

- CNC pocket/counterbore沿用source_keys/source_status：口袋端盖/直壁/圆角壁和沉孔drill/counter端盖/圆壁来自显式Prism/Cylinder角色，参数不进入身份。来源绑定自身和实际stock创建身份或已校验的STEP文件摘要/import/node/unit，工具缓存包含同一实际来源身份，同包围盒换源也须重建；不存在真实stock/STEP目标时CAD明确拒绝。PLANE口袋底/沉孔环形台阶可作为已有Datum，曲壁不支持平面Datum；分裂/合并/复制不唯一时保持保护。native stock仍只允许pocket/counterbore，targeted CNC沿用已支持的草图特征；刀具超限等制造规则仍可报告fail且CAD有效。最终唯一基准恢复后同步未被几何消费者使用的有效草图plane_frame，失效和原先无效草图不自动复活。

- sheet_cutout的来源绑定自身与实际sheet_blank创建身份及hole/slot工具角色，数字参数不进入身份。透切工具端盖/端盖边消失，孔圆壁/槽直壁/圆角壁/竖边按可证明来源唯一跟随；孔口上下板边共享Generated来源而保持ambiguous，当前版本可选择不表示允许创建新的关联标注。板API仍仅flange/sheet_cutout，槽PLANE Datum/附着草图依现有平面距离政策恢复，失效sketch继续诊断/拒绝编辑；无新增公开浅孔消费者。CAD缓存前拒绝没有真实导入源/native blank的板目标，失败保留有效工件。领域图、CAD与服务从sketch_id/profile_sketch_id/path_sketch_id/section_sketch_ids识别真实草图引用，side/shape等字符串与草图同名不构成消费，真实跨零件Datum消费仍拒绝。

- 旋转 feature 的来源沿用现有 source_keys/source_status 契约：创建身份和作者实体角色不依赖尺寸或枚举序号；整周首尾重合边标 ambiguous，消失的起止面标 missing，轴退化与圆缝不伪造唯一身份。端面 Datum 的下游孔跟随尺寸变化；带消费者的终止面改为整周后消失会原子失败，仅图纸引用则保留旧修订索引。
- 扫掠 feature 沿用相同来源字段：侧面使用截面作者边/路径作者边的真实 Generated 交集，端面及端边、轨迹边和中间截面边保留各自角色；来源包含特征、截面和路径创建身份。端面基准、孔和图纸可随路径长度/截面尺寸及 JSON 导入跟随。闭合路径没有开口端面，旧端面带消费者时原子回滚，仅图纸时保留旧索引并报告missing；路径拉直后合并侧面保留来源歧义。圆seam、无可证明作者映射或退化边不能伪造唯一来源；作者重建无法保持求解wire的闭合/连通时，保留原有效wire并标untracked。扫掠几何参数与失败保护保持现有行为。
- 放样feature保持现有source_keys/source_status字段：平滑完整Generated作者集合、直纹出站段角色、端盖和截面边使用可证明来源，兼容分裂若无法区分则标ambiguous。端盖/截面边只绑定feature与自身截面作者，无关作者替换不使其失效，自身替换仍missing；基准/孔/图纸及JSON跟随和失败原子保护已验收。没有改变实体化、默认兼容、API/数据库版本；无作者映射或仅求解器容差能焊接的wire仍保留有效几何并untracked。
- 曲线采样按锁定 CadQuery 的归一化 `[0,1]` 弧长比例；指纹采样和预览中点均位于实际边上。旧错误采样生成的指纹不继续作为兼容算法使用：原生来源可唯一恢复时重建，否则严格失效/要求重新选择，旧图纸不能用错误 point_mm 绘制位置引线。旧 STEP 来源 key 含文件内指纹，也可能因采样修正失效；文件摘要相同不授权猜测换绑。历史版本/文件保留，未重算的旧快照不自动改写。

## P9.12 已暂存草稿历史与恢复（进行中）

前端 `pendingChanges` 记录的暂存命令支持独立撤销/重做，批量暂存算一步；全部撤销后仍可重做或明确放弃。当前命令、历史及原幂等键以账户/项目/基准版本绑定保存在本机浏览器，刷新可恢复。草稿存储不调用项目写入接口，保存仍通过 `apply_design_changes` 手动 CAS；冲突或权限变化冻结操作，失败保留草稿，成功或明确放弃清理相应记录。存储超限/不可用/损坏与跨窗口变化明确提示；会话过期后换账号须明确放弃原账户草稿，取消切换注销新会话并保留原稿供原账户继续。跨窗口本机比较不是原子事务，不能代替服务端 CAS。

此子集尚不保存未暂存的弹窗/草图画布内部操作，也未完成通用复制/多选变换。后端产品契约与数据库版本不因草稿存储改变。

- 选面及自动顶面 `hollow` 的保留面、偏置面和开口环带使用不同来源角色；内底面基准、下游孔和图纸可按唯一来源随厚度和拉伸高度变化，原开口整面消失后不能将其旧引用绑定到环带。自动顶面重组保留此前加料特征及其可证明来源，选择范围仍限正 Z 拉伸。无唯一来源仍拒绝或标失效，非法厚度/几何失败保留当前与历史版本工件。圆缝及没有可追踪顶点来源的球面接合仍为 untracked，不表示全部抽壳边面均已稳定命名。
