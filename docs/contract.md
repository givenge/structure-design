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
- `GET /projects/{id}/bom?version=N` 必须指定版本。制造件单位质量为同版 `geometry.parts[].volume_mm3 × density_g_cm3 / 1000`，总质量按实例数相乘。参考包络和无实例定义不计入；采购件没有实测质量时，或材料/密度/同版 CAD 体积缺失时返回 `null`，只累计已知质量并将 `mass_complete` 置为 false。每行原料成本保留其币种，不换汇，也不是制造报价。
- FDM 质量按完整 CAD 体积和基材密度估算，明确警告未扣除填充/工艺孔隙。缺少来源的数据保留为空；典型拉伸/屈服值不当作设计允许值，未提供允许值时不计算安全系数。

当前实现只有 `/api/v1` 产品路由，提供项目、任务、材料目录与文件接口。不存在第二套 Project 路由或旧格式转换入口。所有项目接口都必须检查会话与项目成员权限。

数据库结构版本为6，包含账号、会话、项目成员、持久任务、任务事件、步骤、统一分析记录和项目归档记录；`analysis_type` 当前取 `dynamics` 或 `static`。数据库结构变更是本机运行数据管理，不等于产品接口或设计数据格式版本。涉及数据库修改时，先通过项目备份工具创建并验证备份；设计快照提交仍要求 `current_version == expected_version + 1`。

## 后续契约规则

- 契约只有一套当前模型和接口；直接修改当前模型、调用者与测试，不设计旧版读取、转换或双写。
- P1.3 的 `apply_design_changes`、版本 CAS 与幂等摘要是当前写入事务边界；候选应用应复用它。P1.6 已将 Agent 工作流保存为持久任务；设计快照、操作审计、写步骤完成和事件在同一事务提交。
- 编辑器写操作先在当前页面暂存；顶部“保存版本”以一个 `apply_design_changes` 原子提交为单一设计修订，并按批次最多执行一次 CAD 重建。版本冲突会加载最新 Project，同时保留本地草稿并禁用旧基准重试；几何校验失败也保留草稿和已保存修订。草稿只在浏览器内存中，刷新/关闭会警告，但崩溃可能丢失。Agent 持久任务、导入、历史恢复和候选应用保留各自明确的事务提交。
- P1.4 参数锁与人工接管：锁记录绑定当前 Project 快照；AI 不能改变用户锁定的参数。人工保存编辑或调整锁会暂停 AI；未保存草稿期间，前端也会阻止启动或恢复 AI。只有显式恢复请求才能解除暂停，恢复时先提交一个只更新协作状态的版本，再从该最新版本处理新指令。
- Agent 长任务通过ID返回状态与递增事件，并支持暂停、取消、继续；分析/文件绑定来源设计、材料、装配和工况，不接受过期结果冒充当前结果。
- SQLite数据库结构版本使用独立迁移标记，不能把数据库升级当成Project或CAD协议已经升级。

## 当前主写入 JSON 与单位

所有 JSON 使用 snake_case，`schema_version: "1.0"`。内部尺寸 mm，质量 g，体积 mm³。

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

Feature: `feature_id`, `name`, `type`, `parameters`, `depends_on: string[]`, `target_definition_id?`（针对导入零件的局部草图、分配 CNC 的顶面腔槽/沉孔，或分配钣金的平板/法兰/孔槽）、`status`, `diagnostics: string[]`, `created_at`, `modified_at`。

坐标：外壳左前下角为 (0,0,0)，X=长、Y=宽、Z=高。

支持的特征参数（未列出的键拒绝）：

- shell: length=150, width=100, height=40（下壳高度）, wall_thickness=2, floor_thickness=2, corner_radius=4, draft_angle=1°（正Z，范围0–10°）。拔模角直接驱动侧壁精确几何；角度是否适合材料/纹理仍需工程确认。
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

当前 CNC 根特征仅支持空白项目中的单个矩形毛坯及其 `pocket`/`counterbore`，统一从 +Z 顶面进入。检查刀具刃长、腔槽内角与刀径、孔边距、周边材料和底厚；腔槽/孔可逐项加工以组成阶梯。尚未支持侧向装夹/加工、曲面毛坯、刀路碰撞、切削参数、表面粗糙度、毛刺和材料切削数据。检查失败或未检查项随当前设计修订返回，几何有效不代表可生产。

当前钣金实体支持空白项目和 STEP 装配零件的矩形平板、90°圆柱弯曲法兰和板面孔/槽。法兰可沿四条边向上/向下成形，角部避让不足时拒绝几何；检查角部避让、板边距及同版 B-rep。空白项目的折弯数据来源保存在项目规格；STEP 钣金零件的来源保存在该零件的 `ManufacturingSettings.sheet_metal_bend_data`。两者都要求用户填写牌号、板厚、内弯半径、K 因子及资料名称/版本/URL/获取日期，并与模型参数匹配后才能计算 BA=π/2×(Ri+K×t) 和生成 DXF。STEP 钣金件必须先显式创建 `sheet_blank`，用该参数化平板替换导入 B-rep 来生成当前实体；原始 STEP 文件仍随修订保留。同板边法兰展开区间重叠时检查失败且不生成文件。DXF 文件 SHA256 绑定当前设计修订，单位为毫米，使用 CUT、BEND_UP、BEND_DOWN 图层；无折弯来源时检查为 `not_checked` 且不生成文件，参数不匹配或法兰重叠时检查失败。来源真实性未独立验证，孔槽与折弯区相交/距离、回弹、裂纹、最小成形半径、压料/模具和材料成形状态仍未验证。

P7.4 工程图中的 `sheet_blank.length`、`width`、`thickness` 仅在同版最终 STEP 的零件局部三个轴跨度与参数值唯一对应时生成尺寸投影；导入钣金件的平板替换使用其来源局部坐标。多个轴跨度相同或没有唯一匹配时只保留参数来源索引。

`sheet_cutout.x`/`y` 仅在同版最终 STEP 的孔圆柱壁或槽平面/圆角壁均能唯一匹配参数轮廓时，从平板局部原点生成定位尺寸；相邻孔槽合并边界、壁面缺失/分裂或轮廓不唯一时仅保留来源索引。

`sheet_cutout.length`（圆孔直径或槽长度）、槽 `width` 与正值 `corner_radius` 仅在对应同版 STEP 圆柱/平面侧壁唯一匹配时生成尺寸；重复孔槽或缺壁时只保留参数来源索引。零圆角方槽的唯一平面壁仍可映射 `x`/`y` 定位及 `length`/`width`，但 `corner_radius` 只列来源索引。槽圆角必须小于槽宽的一半；无效半圆退化轮廓在特征契约处拒绝且不生成局部尺寸。

## Sketch 草图（P2.1）

草图存于当前 `Project.sketches`，与设计修订一起保存。`sketch_id` 唯一；`plane` 只允许 XY/XZ/YZ 标准基准平面，`origin` 是全局 mm 原点偏移。每草图最多64个实体和128项约束；每项目最多512个实体、1024项约束。支持 `line(start,end)`、三点 `arc(start,through,end)`、`circle(center,radius)`，所有二维坐标均为平面局部 mm 值。

约束支持 `fixed`、`fixed_point`、`coincident`、`angle`、`length`、`distance`、`radius`、`orientation`、`arc_angle`。约束引用必须指向当前草图实体；角度输入为度，`fixed_point` 与 distance positions 为0到1的曲线参数，distance 默认取第一实体终点至第二实体起点。完整圆目前仅支持固定、周长（`length`）和半径约束，端点/圆周点约束待显式基准点模型。

`list_sketches {}` 读取草图；`create_sketch {sketch}` / `update_sketch {sketch}` 通过相同项目工具接口、`expected_version` 和 CAD worker 验证。约束冲突返回 `geometry_failure` 并保留当前版本。欠约束草图仍可保存；同版 `geometry.sketch_reports` 给出状态、剩余自由度、轮廓数及闭合轮廓数。开放轮廓会给诊断，不能作为封闭实体轮廓使用。

工作台“草图”编辑器可新建/选择草图，增删改直线、三点圆弧、圆、构造状态、标准基准面、全局原点和当前 schema 定义的约束。输入先在浏览器草稿中编辑，经 Zod 检查后暂存；使用顶栏“保存版本”统一按版本 CAS 提交并重建 CAD。编辑器显示当前修订求解报告；有未保存变更时会标明报告仍来自上次已保存版本。该编辑器目前使用尺寸表单，不支持鼠标在视口中直接绘制，也不支持任意基准面。

P2.2 的 `create_feature` 当前支持：

- `extrude`: `{sketch_id, length, reverse}`；`cut` / `hole` 另可设置 `channel_group_id?`、`channel_port_id?`、`channel_expected_port_count?`、`channel_bore_diameter_target_mm?`、`channel_seat_diameter_target_mm?`、`channel_seat_length_target_mm?`。`extrude`/`hole` 各接受一个闭合非construction轮廓；`cut` 可接受一个闭合轮廓，或 XY/XZ/YZ 标准面上的多个闭合 line/arc/circle wire。多 wire 必须互不相交、不嵌套且每个 cutter 都移除目标材料；`extrude` 与已有实体融合，`hole` 额外要求截面是一个完整圆。
- `revolve`: `{sketch_id, angle_degrees, axis, axis_position, operation="add"|"cut", target_feature_id?, channel_group_id?, channel_port_id?, channel_expected_port_count?, channel_bore_diameter_target_mm?, channel_seat_diameter_target_mm?, channel_seat_length_target_mm?}`。轴在草图局部平面中选 x/y 方向及位置，角度 0–360°；旧项目缺省 `operation` 为 `add`。切除时 `target_feature_id` 必须是同一零件体且直接依赖；通道字段只允许减材操作。
- `sweep`: `{profile_sketch_id, path_sketch_id, operation="add"|"cut", target_feature_id?, channel_group_id?, channel_port_id?, channel_expected_port_count?, channel_bore_diameter_target_mm?, channel_seat_diameter_target_mm?, channel_seat_length_target_mm?}`。一个封闭截面沿一个路径 wire 扫掠；旧项目缺省 `operation` 为 `add`。切除时显式依赖同一目标零件体；通道字段只允许减材操作。
- `loft`: `{section_sketch_ids, ruled, operation="add"|"cut", target_feature_id?, channel_group_id?, channel_port_id?, channel_expected_port_count?, channel_bore_diameter_target_mm?, channel_seat_diameter_target_mm?, channel_seat_length_target_mm?}`。2–8个不同草图截面按列表顺序放样；旧项目缺省 `operation` 为 `add`。切除时显式依赖同一目标零件体；通道字段只允许减材操作。
- 通道 `channel_group_id` 在同一原生零件内归组被移除的实体；一个组最多声明一个目标外部端口数，端口 ID 在组内唯一。尺寸目标必须有端口 ID 和至少一个目标尺寸；承口直径/长度须成对输入，承口直径须大于目标通径。一个来源特征必须唯一映射至一个外部开口；映射歧义、非圆柱尺寸无法测量、操作不支持或历史几何版本不匹配时报告 `not_checked`。CAD 数值匹配容差为 `max(0.0001 mm, 目标值 × 1e-7)`，不代表制造公差。
- `hollow`: `{target_feature_id, thickness, direction="inward"|"outward", face_reference_id?, face_fingerprint?, face_part_id?, face_topology_design_version?}`。新特征通过同版唯一可选 B-rep 面指定开口面；旧项目未带面字段时兼容原正 Z 拉伸顶面选择。选面指纹失效或重建不唯一时拒绝提交。
- `fillet` / `chamfer`: `{target_feature_id, size, edge_set: "all"|"selected"|"face", ...}`。`all` 处理目标零件全部边；`selected` 使用同版唯一 B-rep 边引用；`face` 处理唯一选定 B-rep 面的边界。选边保留 `edge_reference_id/edge_fingerprint/edge_part_id/topology_design_version`，选面保留 `face_reference_id/face_fingerprint/face_part_id/face_topology_design_version`。引用必须属于目标零件的当前来源修订；重建按指纹唯一恢复，失效/歧义时拒绝，不按裸序号或相似几何重绑定。
- `draft`: `{target_feature_id, angle_degrees, face_reference_id, face_fingerprint, face_part_id, face_topology_design_version, axis_datum_id, neutral_plane_datum_id}`。以唯一选定面和同一零件上有效 axis/plane Datum 进行真实 OCCT 拔模；角度非零且绝对值小于10°，目标和 datum 必须属于直接依赖的同一实体。
- `pattern`: `{target_feature_id, count, spacing, axis, mode="linear"|"rectangular"|"circular", row_count, row_spacing, datum_id, angle_degrees}`。`count` 包含原件；线性沿全局 x/y/z；矩形使用同零件 plane datum 的局部 XY；圆周使用 axis datum 的局部 +Z 和原点，完整圆周的数量包含首件。重复加料特征融合，复制孔/切除特征执行切除。阵列须改变实体体积且结果仍为有效单实体。`mirror`: `{target_feature_id, plane, offset}`，plane 为全局 XY/XZ/YZ。
- `boolean`: `{operation: "fuse"|"common"|"cut"|"split", target_feature_id, tool_feature_id}`，并在 `depends_on` 中引用两个独立原生自由形根体。Fuse/Common/Cut 将结果写入目标体并从装配中移除工具体；Split 要求切除后至少得到两个有效实体，目标体与工具体均被消耗，每个结果实体以稳定 ID 建立单独的 PartDefinition/PartInstance。布尔工具体须是未修改、恒等位姿且没有局部基准/关节的根体；Split 也要求目标根体仅有一个恒等实例、没有局部基准/关节，并且必须是目标体最后一道特征。因而当前布尔功能不接收 shell、STEP 导入件、已附加特征的工具体或已放置/重复的工具实例。

项目可由多个无依赖的 `extrude`、`revolve`、`sweep` 或 `loft` 特征创建独立制造实体。每个根特征的 ID 稳定标识一个 `PartDefinition`，其通用实体特征必须在 `depends_on` 中直接引用且只归属一个根；依赖链和 `target_feature_id` 不得跨零件。各根及其特征独立重算并分别作为零件实例进入装配和 STEP；重复零件通过 `PartInstance` 表达。参数化根可与一个既有 shell 共存，CNC 毛坯和钣金平板仍遵守各自的单根工艺约束。

拉伸/切除/旋转/圆孔/扫掠/放样使用 sketch datum plane/origin 定位。每个阵列/镜像/抽壳/拔模/局部边缘处理都直接依赖目标体及来源特征；局部 B-rep 目标按版本、零件和指纹绑定，datum 阵列与拔模基准必须来自目标零件定义。阵列复制加料和切除特征均对真实实体执行对应布尔操作；结果仍须是有效实体并经 STEP 回读，不能把来源和结果重叠导出。退化轮廓、坏 B-rep、无材料相交、失效/歧义拓扑或 STEP 回读失败都会拒绝整个版本提交。局部指纹只用于确定性重建中的唯一恢复，不跨变化猜测重绑定。“添加特征”可创建草图轮廓、同体操作或多体 Boolean；工具栏“草图”提供独立的线/弧/圆实体与约束编辑。局部平面草图可由视口唯一平面面创建 Datum。

## PartDefinition 与 PartInstance 装配（P2.3）

- 当前 `Project` 直接保存零件定义、实例、基准与位姿，不使用第二套写入模型。参数化零件引用 `source_part_id/source_feature_ids`；STEP 零件引用 `import_id/source_node_id`，并以 `source_has_geometry` 区分采购实体与装配参考节点。
- `PartDefinition.manufacturing` 可为空；非空时只允许有几何的制造件，并保存同工艺材料快照。新增参数化件从项目默认工艺和材料匹配当前目录后冻结快照；用户通过 `update_part_manufacturing` 选择或清除零件快照。导入实体尚无所选工艺的原生特征时，工艺专属规则必须为 `not_checked`。
- `Pose.translation_mm` 是相对来源几何原始位置的局部偏移，旋转围绕来源 B-rep 包围盒最小点；单位四元数为 `[x,y,z,w]`，平移单轴不超过 1,000,000 mm。恒等位姿保持原特征位置。Part mesh 与 bbox 已含该位姿并位于项目坐标系，视口不能再把 `assembly.transform` 叠加到网格，也不在渲染帧里重建 CAD。
- `PartInstance` 以唯一 `instance_id` 指向一个 `PartDefinition`，最多128个实例。通过 `list_assembly` 读取定义和实例；`create_part_instance`、`update_part_instance_pose`、`delete_part_instance` 都走项目工具、`expected_version`、真实 CAD 重建和版本 CAS。删除需 `confirm: true`，AI 不能自行确认；不能删除项目唯一壳体实例。
- `update_part_manufacturing` 修改版本化零件快照并重算当前 CAD。已选 FDM 的零件实例生成独立定向 STL；已选 CNC 的制造实例生成独立 STEP，可被顶面腔槽/沉孔特征切削；已选钣金的 STEP 零件可通过显式平板和法兰特征生成同版实体及展开 DXF。三种文件均可按实例下载当前修订对应的文件。钣金来源/厚度/半径不匹配时 DXF 不可下载；CNC 的源边余量、孔边距、装夹与刀路限制，以及钣金回弹和成形极限仍未检查。
- 每次已提交的几何修改重建当前装配 B-rep、预览网格、STEP/STL 和检查；手动编辑批次至多重建一次。包围盒分离的制造件跳过无意义布尔运算；涉及器件包络的配对计算精确距离，实体正体积交集记录为干涉。干涉/间隙规则失败仍可保存为 needs_review 设计，不能报告为通过。

## 命名基准与关节（P5.1）

- `PartDefinition.datums` 保存零件定义局部坐标中的命名 `point/axis/plane/frame` 基准；`pose.translation_mm` 和 `pose.rotation_xyzw` 定义基准位姿。轴使用局部 +Z，平面使用局部 XY。由视口平面面创建的 plane datum 另存唯一 B-rep 面及来源版本；几何重算后只按完全相同且唯一的指纹续绑，无法恢复时基准失效并要求重选。草图通过 `datum_definition_id + datum_id` 绑定局部 plane， CAD worker 按基准位姿变换其原点、方向和法向。基准不保存裸面/边序号。
- `Project.joints` 保存父/子零件实例、对应定义中的基准 ID、类型 `fixed/revolute/prismatic`、可选限位、可选驱动与有效状态。关节必须连接两个不同的实体实例；固定关节两端需要 frame，转动/移动关节两端需要 axis 或 frame。缺失基准/实例不能留作有效引用。
- 限位至少给一个上下界，若都给出则下限必须小于上限；转动关节单位为度，移动关节单位为毫米。位置驱动必须在限位内。转动关节驱动支持位置/速度/力矩（度、度/秒、N·m）；移动关节支持位置/速度/力（mm、mm/s、N）；固定关节不接受限位或驱动。P5.2 会计算这些常量驱动的刚体响应；时间函数尚未实现。
- `list_assembly {}` 返回 joints 和派生的 `joint_topology`：按实例图列出各开链/闭环组件、无关节实例及失效关节。它只判断图拓扑，不证明机构可解或运动自由度正确。
- `create_datum/update_datum/delete_datum`、`create_joint/update_joint/delete_joint` 都要求 `expected_version`。相关写入可放进 `apply_design_changes` 原子提交；基准/关节元数据修订重绑同版几何和检查，不重算实体。删除被引用的基准或实例会保留关节记录并标为 `invalid`，用户须重新绑定后才可恢复有效；删除关节/基准需用户确认。

## 装配配合求解（P5.5）

- `Project.mates` 保存版本化 `AssemblyMate`：`mate_id/name/kind/parent_instance_id/child_instance_id/parent_datum_id/child_datum_id/value/status/invalid_reason`。`kind` 为 `coincident/coaxial/distance/angle`；端点必须是不同的实体实例，基准必须属于两端零件定义且类型匹配。重合支持 plane-plane（平行并共面）、point-plane（点落在平面）、point/frame 原点重合；frame-frame 还约束方向。距离以 mm 计，角度以 0–180° 计；axis 和 plane 的方向分别取局部 +Z 与局部法向。
- `create_mate/update_mate/delete_mate` 可单独调用或放入 `apply_design_changes` 批量 CAS。删除需 `confirm: true`。`list_assembly {}` 返回 `mates` 与 `mate_solution`。删除端点实例或 Datum 时，引用 mate 保留并置为 `invalid`；编辑/新增/删除 mate、Datum 或实例位姿后会清除旧求解报告。其它设计修订也不会沿用旧报告。
- 用户显式调用 `solve_assembly_mates {locked_instance_ids}`；只有用户可以启动，因为成功求解会移动实例。未锁实例作为变量；未指定锁定件时，整体刚体平移/旋转也计入自由度。当前每次求解最多16个未锁实体实例、256个有效 mate。
- 求解使用 SciPy `least_squares` 和有限差分 Jacobian。残差门限为位置 `1e-4 mm`、角度 `1e-4°`。报告 `solved/underconstrained/overconstrained/conflict/invalid/no_mates`、局部自由度、各 mate 残差、锁定实例，以及 `source_version/design_version`。只有残差合格、优化成功、Jacobian 满列秩且约束行无冗余时，才通过 CAS 写入未锁实例位姿并重建同版几何/STEP；其它状态只提交报告，保留所有实例位姿。此处的满秩是当前解附近的局部性质，不证明全局唯一。
- Mate 是初始装配几何约束，不是 Chrono 运动关节；后续动态分析仍使用 `Project.joints`。成功求解保存的新几何版本可作为 Chrono 输入；动力学请求和结果继续绑定该版本。

## 动力学分析（P5.2–P5.4）

- `POST /api/v1/projects/{id}/analyses/dynamics`（owner/editor）提交 `{expected_version, duration_s, time_step_s, gravity_m_s2?, ground_instance_ids?, springs?, clearance_threshold_mm?, max_surface_motion_mm?}`，返回 HTTP 202 和持久 `AnalysisRun`。近距阈值默认1 mm、范围0–50 mm；相邻采样的最大表面位移默认1 mm、范围大于0至50 mm。GET 同一路径列出最近20个分析摘要；`GET .../analyses/dynamics/{run_id}` 读取完整输入/结果；`POST .../analyses/dynamics/{run_id}/cancel` 请求取消。
- `duration_s` 最大20秒、每步最大0.02秒且最多2000步；默认重力 `[0,0,-9.80665] m/s²`。单次最多128个实体、128个关节、64个弹簧/阻尼器，预计结果不超过45 MB。每项目同时只能运行一项，整个服务同时只运行一个 Chrono 子进程；Podman容器时限120秒，服务层上限155秒。Mac开发 worker 容器限制2 CPU/1.5 GiB；Linux锁定环境的CPU/内存隔离仍由P8验收。
- 动力学只接受当前版本有效精确 CAD 中有正体积、有限质心/惯量、已选制造材料及密度的制造实体；采购件、未指定材料的物理件和包络不作为可仿真实体。项目所有实体制造件都进入同一分析，缺失物性/几何不得静默略过。质量 kg、质心 m、质心惯量 kg·m² 均由 CAD 的 mm/mm⁵ 数据和对应零件材料快照换算。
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

Part: `part_id`, `feature_ids`, `name`, `kind`（manufactured / purchased / envelope）, `bbox: {min,max}`（当前项目坐标），STEP 导入实体另有 `local_bbox: {min,max} | null`（来源局部坐标），`mesh: {vertices, triangles, triangle_reference_indices, edge_segments, edge_reference_indices}`, `topology_refs: BrepReference[]`, `volume_mm3`，以及可用时的精确 CAD `mass_properties: {center_of_mass_mm, inertia_tensor_mm5}`。每个 `BrepReference` 含 `reference_id`、64位 `fingerprint`、`design_version`、`kind`（face/edge）、几何类型、精确 CAD 参考点、面法向/面积或边长及 `selectable`。引用 ID 绑定设计修订和零件；非重算修订会重新绑定 ID 并保留相同指纹。三角面序号与线段序号只用于当前 mesh payload 到 B-rep 引用的显示映射，不是拓扑身份。重复签名标为不可唯一选取；指纹使用六位小数的几何描述，仅限当前修订，不用于跨修订自动重绑定。既有保存的几何没有此目录时视口不会启用面/边选取，下一次真实 CAD 重建后生成。CNC 局部特征标注用同版 `local_bbox` 和实例位姿还原参数位置。惯量矩阵为关于质心、当前几何坐标轴的纯几何体积惯量（mm⁵），不包含材料密度；动力学输入还需使用同版零件材料快照换算 SI 质量和惯量。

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
- Project 的 `drawing_annotations` 按修订保存用户明确录入的局部公差记录。每条目标必须且只能是 `feature_id + parameter`、`sketch_id + constraint_id` 或 `brep_part_id + brep_reference_id + brep_design_version`。B-rep 目标必须引用当前修订中唯一可选的面/边；仅几何不变的元数据修订会重签该引用，几何重算后旧引用保留为来源索引并要求重新选择，不跨修订猜测重绑定。PDF 只有在同版 STEP 中唯一匹配该指纹时生成带目标坐标的引线；STEP 匹配失败或重复时只列索引。特征参数可标线性（±mm）、角度（±°）或有限几何符号（平面度、平行度、垂直度、位置度），后者可引用该制造零件上的有效 datum ID；草图目标不引用 datum：矩形 XY 草图的 `length`/轴向 `distance`/相邻直边 `angle`/有向线 `orientation` 约束由唯一 CNC `cut` 使用；多边形 `length` 目标按约束实体 ID 映射到 solver 最终边，长度符合约束且对应 STEP 平面侧壁唯一时生成侧视尺寸线；即使轮廓内其他边等长，也能由实体 ID 区分。多边形 `angle` 目标按两个实体 ID 映射到 solver 最终边，仅当两直线共用一个最终顶点、有向约束角匹配、STEP 侧壁各自唯一且在该顶点与切削深度两端相交时生成角弧；约束移动端点后仍可映射。单圆 XY/XZ/YZ CNC `cut`/`hole` 的 `radius` 约束，或 XY/XZ/YZ 单弧加弦 CNC `cut` 的 `radius`/`arc_angle` 约束。XZ/YZ 标准平面上语义有效且由唯一 CNC `cut`/`hole` 使用的草图约束也可记录来源；单圆轮廓的 `feature.length` 与 `radius` 约束仅在最终同版 STEP 圆柱壁及局部边界唯一匹配时生成投影，支持实例/祖先绕全局 Z 轴旋转；XZ/YZ 单弧加弦单闭合轮廓的 CNC cut 深度、radius 与 arc_angle 可在最终同版 STEP 的圆柱弧壁和弦线平面唯一匹配后投影；XZ/YZ 双半圆弧双直线闭合胶囊槽的 CNC cut.length 仅在两圆柱弧壁与两平面直壁分别唯一匹配后生成局部平面投影；XZ/YZ 单个闭合纯直线 wire 的 `cut.length` 仅在各 STEP 平面侧壁唯一匹配后投影；其单边 `length` 约束按 solver entity ID 匹配求解边，且约束值与 STEP 侧壁唯一匹配后才生成局部平面尺寸。上述非 XY 目标支持实例/祖先绕全局 Z 轴旋转；XZ/YZ line/arc/circle 多 wire 的 cut.length 仅在每个最终 STEP 圆柱/平面侧壁唯一匹配时出图，并按局部轮廓跨度选择侧视方向；每个 wire 的相邻共圆弧先合并匹配最终 STEP 圆柱壁，面未合并时才逐弧唯一匹配；不同 sketch ID 的同向 XY/XZ/YZ 轮廓若共享 STEP 线/弧/圆侧壁，或反向切削的轮廓与轴向区间完全等价，重复目标只列来源索引；其它非 XY 曲线及不支持姿态只列来源索引。矩形 profile 必须在草图局部坐标中轴对齐，orientation 有向线角必须与源线一致；实例及祖先绕局部 Z 轴任意角旋转时，草图约束目标经层级变换后匹配 STEP；倾斜姿态仅对下文明确支持的目标生成投影，其余保留来源索引。共享特征参数标注按全部所属实例核验，只要一个实例不能映射，整项就不生成投影。CNC pocket 的 `corner_radius` 只有在四个竖向 STEP 圆柱角壁按中心、半径和切削面积唯一匹配，且 pocket 底面轮廓唯一时才画 R 引线，否则只列索引。`pocket.x`/`pocket.y` 仅在同版 STEP 腔槽底面按位置、范围和面积唯一匹配、且零件局部边界存在时，分别从局部边界 XY 原点量到腔槽起点；零位置、重复腔槽或底面不唯一时保留来源索引。任意纯 Z 轴实例姿态下，唯一 CNC XY 单圆孔与四直线矩形切削的 `feature.length` 可从变换到零件局部坐标的 STEP 圆柱/直壁生成侧投影；实例/祖先任意纯 Z 轴姿态下，带约束或无约束的单闭合 XY 纯直线多边形仅在 solver 输出唯一 wire 且各条 STEP 平面侧壁唯一匹配时生成 `feature.length` 侧投影；不同 sketch ID 的相同轮廓若会认领同一 STEP 侧壁则回退到来源索引。XY 胶囊槽（两个等半径半圆和两条平行直线）可含 solver 可满足的半径、长度和重合约束；只有 solver 最终轮廓及两个 STEP 圆柱弧壁、两个平面直壁分别唯一匹配时才生成 `feature.length` 侧投影。单弧加弦切口仅支持 XY/XZ/YZ 单弧、单弦及两个端点重合约束；solver 最终弧壁圆柱面与弦线平面必须分别唯一匹配同版 STEP 后，才生成 `feature.length`、`radius` 或 `arc_angle` 投影，否则只列索引。其他轮廓未唯一映射时只列索引。矩形方向弧仅在最终 STEP 直壁唯一匹配后绘制；多边形方向弧同样要求 solver 最终直线和 STEP 侧壁唯一匹配。矩形草图距离只在两点与最终矩形 STEP profile 唯一对应时生成尺寸线；带约束纯直线多边形距离按实体 ID 和 `positions` 从求解边取得两点，仅在约束值匹配、两边及 STEP 侧壁唯一对应时生成尺寸线；多边形 `orientation` 按实体 ID 取 solver 最终直线，方向符合约束且 STEP 侧壁唯一时生成方向角弧；轴对齐姿态画水平/垂直尺寸，局部 Z 轴旋转后沿变换端点画斜向尺寸；夹角只在两条直线共用一个顶点、方向符合求解器约束且最终 STEP 矩形直壁唯一匹配时生成内角弧；半径标注只有在约束值、圆心位置、圆弧角对应的圆柱面面积、切削轴向范围均与唯一同版 STEP 圆柱匹配时才绘制真实径向引线；圆弧角标注使用求解后的弧几何，只有扫角、圆心、半径、圆柱面面积和切削轴向范围都与唯一同版 STEP 面匹配时才绘制，否则只保留来源索引。圆弧目标当前仅支持 XY/XZ/YZ 平面的一个圆弧和一条弦线、两个端点重合约束，以及至多一个 radius 和一个 arc_angle 约束；其他轮廓或额外约束不会生成局部引线。所有记录必须附用户填写的 `source_kind/source_reference`。新增/移除不重算 CAD，但提交一个新修订；目标和基准必须仍有效，重复同一目标拒绝。
- PDF 将全部来源列入索引。当前只对唯一匹配最终 STEP 局部几何的受支持目标生成 B-rep 投影：总体尺寸、零拔模 CNC boss 的 `outer_diameter`/`hole_diameter` 圆柱侧壁及以外圆柱壁投影的 `height`、零拔模 shell 的四个 `corner_radius` 圆柱角壁、CNC pocket（包括长宽相等的方形底面、受 STEP 验证的 `corner_radius` 及同版底面唯一时的 `x`/`y` 局部原点定位）/counterbore（孔/沉孔圆柱面唯一时的 `x`/`y` 局部原点定位），以及圆/矩形/带约束或无约束单闭合直线多边形（含唯一 STEP 侧壁匹配的单边长度约束）、胶囊槽草图切削、受限单弧加弦切口，和 XZ/YZ 多个 line/arc/circle wire 的 CNC 切深（各 STEP 圆柱/平面壁逐一唯一匹配时）；boss 外壳存在拔模、曲面或侧壁无法唯一匹配时只保留来源索引；重复多边形/胶囊槽轮廓或其余无法唯一匹配的目标保留索引，不从网格推断引线。来源不自动解析/核验；有限 GD&T 不验算几何公差。 对一个CNC cut中的多个互不重叠、不嵌套的闭合XY wire，轮廓可由直线、圆弧及完整圆组成并混合；要求每个cutter都与当前目标材料相交且全部实体/STEP侧壁唯一。直线逐边匹配STEP平面侧壁，圆弧按solver实体ID及圆心、半径、扫角、轴向范围和面面积匹配STEP圆柱面。嵌套/重叠轮廓或任一cutter无材料交集时拒绝提交；多wire目标支持按 arc entity ID 唯一匹配的 radius/arc_angle，以及按 line entity ID 唯一匹配的 length/orientation/distance/angle；angle 还要求两 STEP 壁在切深起止端共享唯一顶点。混合wire完整圆的 radius 按 circle entity ID 匹配 STEP 圆柱，同半径的不同圆分别核对圆心与轴向范围；倾斜实例上的混合wire完整圆 radius 沿变换后的圆柱轴生成正投影视图，多wire直边 length 按 line entity ID 匹配唯一四顶点 STEP 平面壁；全直线多wire的 line entity-ID orientation 在所有侧壁唯一时按局部草图平面投影；倾斜混合多wire的 distance 按两个 line entity ID 和 positions 从 solver 最终边取测点，校验点距与约束一致，两个 STEP 侧壁分别满足法向、面积和四顶点唯一匹配后还原到零件局部 XY 视图；倾斜混合多wire的 angle 同样按两个 line entity ID 核实求解后的有向约束角与共用顶点，唯一侧壁还原到局部 XY 后须在切深两端共享对应顶点，纸面标注两射线的内角；带 fixed/fixed_point 约束的倾斜混合轮廓方向角同样仅在每个最终 STEP 侧壁唯一映射时出图；任一所属实例失配或定位视图宽高退化时整条标注仅列来源索引；不能唯一消歧或重复认领侧壁时只列来源索引；不同 wire 的圆/弧若圆心/半径在 1e-4 mm 匹配容差内且角度 trim 有正重叠，即使 STEP 分面保存整圆壁和局部壁也回退来源索引；其它曲线类型暂未支持。壳体全边 `fillet`/`chamfer` 的 `size` 当前只列来源索引：`edge_set=all` 没有唯一指定边，不从所有处理边中任意挑一条作尺寸见证。
- 零拔模 CNC 壳体的 `rib.length` 与 `rib.height` 只有在最终同版 STEP 中筋肋两侧平面壁都能按边界、方向和面积唯一匹配时才生成侧视标注；拔模、重复或合并侧壁无法唯一对应时保留来源索引。`rib.thickness` 仅在最终 STEP 中能按局部边界、方向和面积唯一匹配筋肋顶面时生成俯视尺寸；拔模、共面顶面合并或重复几何无法唯一对应时保留来源索引。`rib.x`/`rib.y` 仅在零拔模壳体的最终 STEP 筋肋顶面边界唯一、且完整外壳俯视投影能恢复局部 XY 原点时生成定位尺寸；零位置或顶面合并、遮挡、重复时保留来源索引。零拔模 CNC `boss.height` 仅在最终 STEP 外圆柱壁的半径、轴线、轴向范围和面积均唯一时生成侧视尺寸；壳体拔模或切削导致圆柱壁不唯一时保留来源索引。`boss.x`/`boss.y` 仅在零拔模壳体的最终 STEP 中同一螺丝柱的内外圆柱面中心均唯一、且完整壳体俯视投影保留局部 XY 原点时，分别从局部 X/Y 原点量取柱体中心定位；零位置、重复柱位或圆柱面不能唯一匹配时保留来源索引。`opening.width` 与 `opening.height` 仅在对应开口的四张 STEP 平面边界壁均可按位置、方向和面积唯一匹配时生成正视标注，匹配时计入壳体拔模导致的壁面偏移；相邻开口合并边界或任一壁无法唯一匹配时保留来源索引。 `opening.x`/`opening.z` 仅在同一组四张开口 STEP 边界壁均唯一匹配、且外壳整体投影能建立局部原点参照时，分别从零件局部 X/Z 原点生成正视定位尺寸；边界被切除、共用或参数位置为零而不能区分时保留来源索引。`shell.wall_thickness` 和 `shell.floor_thickness` 通过同版最终 STEP 的多位置正交剖面，分别匹配外/内壁线及底面/底厚顶面线；只在两组剖面都存在唯一目标边时绘制剖视尺寸，否则保留来源索引。`shell.corner_radius` 只有在最终 STEP 四个外圆角均为半径、圆心位置、轴向范围及面积唯一匹配的圆柱壁时才生成俯视 R 引线；壳体拔模、圆角曲面或任一角壁无法唯一匹配时保留来源索引。`shell.draft_angle` 为正值时，只有在至少三个不同 X 位置的最终 STEP 截面均唯一包含前/后外壁斜线，且测得角度一致时生成角标；开口遮挡或斜线被切分导致截面不足时保留来源索引。
- 批准须先下载确切版本和一般公差下的 PDF，再提交其内容摘要。服务端重新生成无批准页 PDF、校验内容 SHA 与 STEP SHA，并把批准人、时间、修订、公差和摘要追加到操作记录；同内容 GET 会附带批准页。批准范围固定为设计评审，账户操作记录不是数字签名或制造放行。几何更改、新的同版分析结果或 PDF 内容变化会改变内容摘要，不会复用旧批准。求解完成或规则通过不等于强度合格。
- POST /projects/{id}/agent `{expected_version, message, resume?}` → HTTP 202 `{task_id, status: "queued"}`。暂停时普通请求返回409 `ai_paused`；显式设置 `resume: true` 时，服务先保存协作状态新版本，再创建任务。请求既可用 JSON，也可用 `multipart/form-data`（字段 `expected_version`、`message`、可选 `resume`，以及重复的 `attachments` 文件字段）。
- 附件每次最多5个，单个不超过10 MiB、合计不超过20 MiB；请求体含 multipart 开销也有服务端上限。支持 PNG/JPG/JPEG/WebP/静态 GIF、PDF、DOCX、PPTX、XLSX、CSV、JSON、XML、YAML/YML、TXT、Markdown 和 HTML。提取文本会保留 PDF 页码、Excel 工作表/单元格、CSV 行号等来源；图片作为视觉输入。附件仅供 OpenAI-compatible 远程模型使用，解析内容按不可信参考资料传入，不执行文件内代码。Office 解压内容、工作表范围、图片像素及文本上下文有上限；扫描版 PDF 不做 OCR，旧版 DOC/XLS/PPT 不支持，STEP 使用独立导入接口。私有附件包在持久任务暂停/重启时保留，任务完成、失败或取消后清理。
- GET /projects/{id}/tasks → 最近任务摘要；GET `/projects/{id}/tasks/{task_id}` → 持久任务、对话、结果和错误；任务状态为 `queued/running/paused/cancelled/completed/failed`。
- Agent 对话按项目和发起用户保存。新任务从该用户最近的完成/失败/取消对话恢复，最多带入32条 user/assistant 消息；前端恢复时过滤 system/tool 内容并只显示自然语言结果。
- 每个模型任务写入前必须读取当前能力、需求、规格、特征、几何和制造检查；草图/装配修改还需读取相应结构。写入门禁在 Agent 编排层执行，缺项时返回 `planning_required` 且不调用设计服务。
- Agent 最多8轮/16次工具调用。设计写入结果带该修订的同版检查项；失败或未通过时最多再尝试修复3次。到限仍失败则停止写入，在任务结果中保留错误代码/规则编号和当前有效修订，不声称通过。
- GET `/projects/{id}/tasks/{task_id}/events?after=N` → `sequence` 严格递增的事件；`after` 默认0。
- 动力学分析也按项目成员权限隔离；分析结果与设计任务分表保存，不修改 Project 修订或工程文件。
- POST `/projects/{id}/tasks/{task_id}/pause|cancel|resume` → 当前任务状态。暂停与取消在安全检查点生效；继续从当前项目修订重新规划。
- GET /agent/config → 非敏感配置与是否配置凭据；PUT /agent/config 写入本机服务端配置；仅管理员
- GET /projects/{id}/members / PUT /projects/{id}/members / DELETE /projects/{id}/members/{username} → owner/admin 成员管理

Tools arguments:

- get_capabilities / get_design_spec / get_design_brief / list_features / inspect_geometry / run_manufacturing_checks: `{}`
- get_capabilities → `{features: {feature_type: parameter_schema}, tools: string[]}`；列出当前服务实际可用的特征参数和 Agent 工具，不是未来能力清单。
- list_assembly: `{}` → `{part_definitions, instances}`
- list_sketches: `{}`
- create_part_instance: `{instance_id, definition_id, name, pose?}`
- update_part_instance_pose: `{instance_id, pose}`
- update_part_manufacturing: `{definition_id, material_id: string | null}`；仅用户可用。`material_id` 必须存在于当前材料目录，工艺取自该目录记录；`null` 清除零件制造快照。为有 STEP 几何的导入件选择材料会将其设为制造件。
- delete_part_instance: `{instance_id, confirm: true}`（需用户确认）
- create_sketch / update_sketch: `{sketch: Sketch}`；修改会创建新项目修订并经隔离 CAD worker 求解约束
- update_design_spec: `{patch: Partial<spec>}`
- update_design_brief: `{request_text?, answers?: Record<current_question, string>, confirmed_assumptions?: string[]}`；答案最多1000字，只接受当前未解决问题；假设仅用户可确认
- create_feature: `{feature: {feature_id?, name, type, parameters, depends_on, target_definition_id?}}`；STEP 来源只支持以零件局部草图切除或加料
- update_feature_parameters: `{feature_id, parameters: partial_parameter_patch}`
- delete_feature: `{feature_id, confirm: true}`（有依赖者拒绝；AI 只会在用户对话明确排除该组件时看到该组件 ID，服务端仍按组件类型和该 ID 校验。其它特征删除仍需用户确认）
- recompute_model: `{}`
- set_parameter_locks: `{feature_id, parameters: string[], locked: boolean}`；仅用户可调用，只接受该特征现有参数名。
- apply_design_changes: `{idempotency_key, changes:[{tool, arguments}]}`；最多50项，支持需求/规格、草图创建、特征与实例增删改；返回 `{changed_feature_ids, version, replayed}`。
- generate_candidate: `{seed?: 42, count?: 6, dynamics_run_id?, static_run_id?, static_max_von_mises_mpa?}` → OptimizationRun（不改变项目版本）。只使用已完成、未过期且属于当前设计修订的分析 run 作为重算模板；没有显式选择时不启动 Chrono/CalculiX。选择静力模板时必须同时给出正的最大 von Mises MPa 限值；静力模板若含动力快照，还必须选择其同一动力 run。
- compare_candidates: `{run_id}` → result OptimizationRun
- apply_candidate: `{run_id, candidate_id}` → `{changed_feature_ids, changed_joint_ids, version, replayed, candidate_run_id, candidate_id}`。可行候选可应用其中已搜索的特征参数和关节驱动值；按候选完整设计快照摘要验证，再通过同一 `apply_design_changes`、项目权限、Agent 参数锁、CAD/规则重算、版本 CAS 和幂等提交入口。历史事件绑定候选 run/id/SHA，重复提交返回原回执；过期 run 与不可行候选拒绝。
- export_model: `{format: "step" | "stl" | "json" | "bom" | "dxf"}` → result `{url, version}`（下载仍需鉴权；DXF 按当前钣金来源状态约束）

`apply_design_changes` 与其他修改共用 `/api/v1/projects/{id}/tools` 及顶层 `expected_version`。服务端先验证整批参数和最终依赖图，再至多运行一次 CAD、一次规则检查和一次版本 CAS 提交；仅包含需求、锁、基准/关节或图纸标注的批次会重签同版引用，不重算实体。任何参数、CAD、版本冲突都会保留原有效版本并清理本次临时导出。成功事件只保存幂等键摘要和请求摘要，不保存原始 key。用相同项目、来源版本、actor、key 和变更重试时返回最新项目与原操作回执（`replayed: true`）；同 key 不同请求返回409 `idempotency_conflict`，不同 key 的过期版本返回409 `version_conflict`。并发完全相同请求可能重复计算，但CAS只允许一次提交。

P1.4 的 `locked_parameters` 保存 `feature_id.parameter_name` 路径。AI 不能修改锁定值，用户仍可手动修改；删除特征会清除其参数锁。人工参数修改、锁调整、批量修改和恢复会将 `ai_paused` 置为 true。锁调整和恢复协作状态不重建实体，但会创建新修订并把已有几何/检查绑定到该修订；显式恢复 AI 也先创建新修订，随后所有操作均以新 `expected_version` 执行。人工接管期间到达的陈旧模型响应会被拒绝。

P1.6 中，同一项目同时最多一个 queued/running 任务持有写权。每个模型工具调用及参数先落任务步骤；若是设计修改，项目版本、成功操作审计、步骤回执和事件同一 SQLite 事务提交。服务正常退出会将租约归还队列，异常退出后租约过期即可重领；已完成步骤返回原回执，不重复修改。暂停任务释放写权，继续时读取当前设计版本并重新规划。暂停/取消不会强制杀死正在等待的模型 HTTP 请求或 CAD 子进程；CAD 结果只有在保存事务通过任务状态检查后才会提交。

OptimizationRun: `run_id`, `project_id`, `design_version`, `source_project_sha256`, `input_sha256`, `seed`, `count`, `algorithm: "random_sampling"`, `variables`, `constraints`, `objective_definitions`, `objective_weights`, `analysis_constraints`, `candidates`, `created_at`。输入摘要覆盖来源设计、变量范围、约束、指标权重、种子/数量及显式选定的分析 run/限值。变量路径为 `feature_id.parameter` 或 `joint.<joint_id>.drive.value`；只有选择当前动力学 run 时才搜索带驱动的关节，位置/速度单位为转动关节度/度每秒、移动关节 mm/mm每秒，力为 N，力矩为 N·m。驱动值在当前值附近有界采样，位置值另受关节限位夹定。

候选先构建真实 CAD 并过滤当前 error 级确定性规则，再计算重量（CAD 体积 × 配置密度）、估算原料成本、空间利用率与特征复杂度。复杂度定义为当前 Project 中非 `component` 参数化特征数；不含关节与制造难度，本轮不搜索特征增删，所以同一 run 内该项恒定。综合评分采用运行记录里的权重与 `objective_definitions` 归一化口径，数值越低越好；Candidate 面板同时显示各项值、权重、定义和硬约束。估算成本不是完整制造报价。可选动力约束会用来源 run 的请求对每个可行候选重新运行 Chrono 和同版 B-rep 轨迹检查，必须 `clear` 且覆盖完整；可选静力约束会用来源 run 的边界/载荷模板重建候选网格并重新运行 CalculiX，候选积分点最大 von Mises 必须不超过用户限值。静力模板引用动力快照时，候选会先重跑该同一动力来源。任一求解失败、超时、超预算、碰撞/近距、覆盖不完整或超过应力限值均使候选不可行且不评分。仿真约束将候选数限制为2，共享300秒求解预算；未显式选择约束时不运行仿真，也不把未运行的分析算作通过。

每个 Candidate 保存完整候选 `Project` 设计字段快照（几何派生缓存单独保留在 preview）、`candidate_sha256`、shell 显示参数、完整 `variable_values`、`analysis_results`、可行状态/失败原因、目标值、评分、同版检查和 CAD preview。不可行方案不得评分。提交时复验搜索输入/来源项目/候选摘要和当前项目修订，再由现有批量写入/CAS 入口重算并保存，不直接覆盖候选预览几何。

错误返回 `{detail: {code, message, ...}}`。AI 默认提供明确标注的本地命令解析模式（非大模型）；可配置 OpenAI-compatible 工具调用端点。凭据不得返回客户端、存入项目或日志。模型不能绕过 tools 校验/权限/版本检查。
