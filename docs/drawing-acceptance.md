# P7.4 工程图与 PDF 验收矩阵

验收日期：2026-10-27（Asia/Shanghai）。本阶段交付范围按开发计划和当前契约：同版 STEP 的设计评审工程图、局部公差及有限 GD&T 来源索引、账户批准记录。各组均核对实际代码、真实 CAD/STEP/PDF 回归和验证记录。

| 条件 | 实际验收入口与边界 |
|---|---|
| 同版精确来源 | `test_drawing_integrity.py` 的实体数、体积、包围盒不符拒绝，以及 v2/v3 历史 PDF/STEP SHA；拒绝导出或批准不写批准记录 |
| 三视图、总体尺寸、纸面比例 | `test_pdf_cover_view_scales_match_the_printed_step_dimensions` 用真实 20×12×8 mm STEP 核对三视图标签及纸面毫米/模型毫米与标示比例，三视图逐一校核 |
| 一般公差、修订、内容摘要 | `test_drawing_pdf_uses_the_requested_design_revision_and_tolerance` 核对同版本重复导出字节/SHA 相同、修订、页数和非法零公差拒绝 |
| 十类参数详图与比例 | `test_parameterized_feature_details_render_every_supported_feature_family` 覆盖 shell/component/boss/rib/opening/stock/sheet_blank/pocket/counterbore/sheet_cutout；`test_drawing_sources.py` 验证实际纸面比例和来源索引 |
| 材料、工艺、检查和分析缺项 | `test_four_manufacturing_processes_share_one_step_assembly_and_revision` 及 `test_drawing_pdf_continues_long_material_lists_and_includes_analysis_conditions`；无来源/未检查不冒充通过 |
| 参数、依赖、草图、基准完整索引 | `test_drawing_schedules_use_explicit_feature_sketch_and_part_datum_sources`、长 ID 分页回归，以及真实 sweep/loft 最终 STEP/完整来源回归 |
| 局部线性/角度公差与版本化 | `test_source_tracked_drawing_annotation_is_versioned_and_listed_in_pdf` 验证创建、重复目标/错误单位拒绝、旧版本删除冲突与新修订删除；草图约束按 solver entity ID 映射 |
| 四种有限 GD&T 来源 | `test_drawing_gdt.py` 验证平面度/平行度/垂直度/位置度、基准顺序和来源、跨零件/失效基准拒绝，以及实际 PDF 文本 |
| 原生特征的唯一 STEP 目标 | `test_drawing.py` 的 shell 壁/底厚/拔模/圆角、boss/rib/opening、stock/sheet_blank、pocket/counterbore/sheet_cutout 真实正例与缺壁/合并/重复回退 |
| XY 与非 XY 草图、实例姿态 | `test_drawing.py` 的单圆/多边形/圆弧加弦/胶囊槽/mixed-wire 真实回归；`test_non_xy_sketch_dimensions_map_to_step_faces` 和导入父子姿态回归，支持条件详见 contract.md |
| 重复、共享壁、分段与歧义 | 同圆/双半圆/四段弧、部分共享圆弧、近共面平壁、相邻矩形共壁与共线合并回归：仅唯一最终 STEP 子形状投影，歧义原因保留索引 |
| 非法几何与版本保护 | `test_multi_polygon_cut_rejects_overlapping_nested_or_outside_wires`、端点接触 D 形空切削拒绝、边处理超限回滚；真实失败不增修订、不替换原 STEP |
| 同版分析选择与缺项 | `test_pdf_keeps_latest_same_revision_analysis_beyond_recent_failed_runs` 对 dynamics/static 验证超过20条干扰、最新完成结果、项目/修订/类型/stale/status过滤及历史 PDF 字节稳定 |
| 账户评审与内容变化 | 同一回归及 `test_drawing_approval_binds_the_exact_revision_pdf_and_is_shown_in_it` 验证账户/修订/STEP/PDF摘要、重放、一般公差变化、分析摘要更新使旧批准失效 |

## 聚合证据

- 修复前，分析选择定向回归 dynamics/static 均失败：2 failed /1 warning /8.98s，证实最近20项截断有效结果。
- 完整工程图模块：101 passed /1 warning /259.78s。
- 独立完整性、来源和 GD&T 模块：10 passed /1 warning /56.92s（分析选择改动前）。
- 修复后 `make test`：403 backend passed /1 warning /638.82s、18 solver baseline tests OK、142 frontend passed /5 files。日志 `.artifacts/test-suite-drawing-analysis-20261027.log`。
- 随后追加封面比例和项目隔离断言，完整 `test_drawing_integrity.py`：7 passed /1 warning /31.54s。生产代码此后未变，未将该次新增测试冒充完整 make test 的404项运行。
- `make build`：TypeScript/Vite通过，1.71s。保留既有 >500 kB JS chunk 提醒。
- 最新真实 A3 PDF 的封面、分析摘要及批准页以 Poppler 115 dpi渲染目检；完整命令、hash、目录和范围见 validation.md 最新章节。

## 保留的限制

来源资料由用户填写，未自动核验。有限 GD&T 是来源和基准记录，不包含完整几何公差验算。全边 fillet/chamfer 的 size、无法唯一对应的曲线/姿态/源实体尺寸保留索引；sweep/loft 只展示最终局部 B-rep 和参数来源，不恢复中间几何或推断曲面尺寸。PDF用于方案/设计评审，账户批准不是数字签名或制造放行。视口剖切封口只基于显示网格，不写入模型或导出。P7.6 已补当前修订 B-rep 位置标注：引用唯一可选面/边，PDF 同版 STEP 匹配后显示坐标引线，几何重算后标注退为旧修订来源索引，历史快照保持旧目标；不自动跨修订重绑定。完整产品仍须 P8 验收。

## 收尾前条目原文（历史范围说明）

以下为2026-10-27收尾前的 P7.4 条目，保留当时的支持范围和限制措辞；其中历史未完成状态不代表当前验收状态。

- [ ] **P7.4 工程图与PDF（进行中）**：只读 `GET /api/v1/projects/{id}/export/pdf?version=N&tolerance_mm=...` 从同版 STEP 生成三视图、总体尺寸、逐视图实算比例、用户输入的一般线性公差、修订/STEP SHA、材料/工艺、检查/分析与未检查项；零件超过12项续页。参数详图覆盖 shell、component、boss、rib、opening、stock、sheet_blank、pocket、counterbore、sheet_cutout，并从已存参数绘制局部尺寸示意、按页面尺寸选择比例；PDF 同时列出显式草图约束和已定义命名基准。用户局部线性/角度公差与有限 GD&T 符号保留来源并按 feature.parameter、sketch.constraint ID 或 datum ID 索引；同版 PDF SHA 可由编辑者明确批准并附登录账户评审记录。真实局部映射覆盖 shell/stock/sheet_blank 总体尺寸及零拔模 CNC `rib.x`/`rib.y`、`boss.x`/`boss.y` 局部原点定位、CNC pocket 底面长度/宽度与局部原点 `x`/`y` 定位，以及其 corner_radius（四个 STEP 圆柱角壁和底面轮廓唯一匹配）、counterbore 孔/沉孔直径与深度及 `counterbore.x`/`counterbore.y` 局部原点定位、圆形/矩形/带约束或无约束单闭合直线多边形（共线分段合并后 `cut.length` 按最终侧壁映射）/单个cut中的多个互不重叠且不嵌套的闭合XY直线多边形wire（纯直线分段合并后按最终 STEP 侧壁映射 feature.length）/多个闭合XY直线/圆弧/完整圆wire混合（仅合并 wire 中相邻共线直边，弧分段边界保持不变）（含多wire feature.length、arc radius/arc_angle及entity-ID line length/orientation公差投影/line distance/angle/full-circle entity-ID radius公差投影）/带约束或无约束双半圆双直线胶囊槽 XY 草图切削长度、草图局部轴对齐矩形 profile length 宽/高、按 solver 实体 ID 映射的多边形单边 length、angle、`positions` 距离与 orientation，以及矩形的 orientation 方向角、轴向 distance 定位尺寸、相邻 profile 直边 angle 角度，以及 CNC 单圆孔和单圆弧加弦切口的 radius/arc_angle 约束径向/圆弧角标注及 feature.length 侧投影；D 形侧投影要求最终 STEP 圆弧圆柱壁和弦线平面分别唯一匹配。草图约束及已支持的圆、矩形、带约束多边形、带约束胶囊槽和受限 D 形切削长度可在实例层级绕局部 Z 轴任意角旋转时按姿态变换匹配最终 STEP；同版导入 STEP 几何的 `local_bbox` 保存来源局部边界；倾斜 CNC 实例的 pocket 长/宽/圆角和 counterbore 孔径/沉孔径/深度可经局部坐标逆变换唯一匹配最终 STEP，stock 长宽高按局部轴映射；倾斜单 wire XY D 形 profile 的 cut.length、arc radius/arc_angle 在弧壁唯一时映射，破坏弧壁整项回退；倾斜单 wire XY 矩形的 entity-ID length/distance/angle/orientation 在侧壁唯一时映射，缺壁整项回退；倾斜胶囊槽 cut.length 与单圆 cut radius 唯一映射；revolve 并入单实体 shell 后详图使用所属零件最终局部 B-rep；XZ/YZ 单 wire 单弧加弦 CNC cut 的 feature.length、radius 与 arc_angle 均在最终同版 STEP 圆柱弧壁和弦线平面唯一匹配时投影（支持绕全局 Z 轴的实例姿态）；XZ/YZ 单圆 cut/hole 的 feature.length 与 radius 在 STEP 圆柱壁唯一匹配时投影；XZ/YZ 双半圆弧双直线闭合胶囊槽的 CNC cut.length 仅在两圆柱弧壁和两平面直壁分别唯一匹配后按局部草图平面投影；XZ/YZ line/arc/circle wire 组合的 CNC cut.length 仅在各 STEP 圆柱/平面侧壁逐一唯一匹配时投影，视向选择保留更大局部跨度；不同 sketch ID 的同向共享侧壁和反向完全等价轮廓只列来源索引；其他曲线和未验收 profile 只列来源索引；XZ/YZ 单个闭合纯直线 wire 的 CNC cut.length 在各 STEP 平面侧壁唯一匹配时投影；其单边 length 约束按 solver entity ID 匹配最终边，并在约束值与唯一 STEP 侧壁均匹配后生成局部平面尺寸；其他非 XY 曲线、多 wire 轮廓和不支持的姿态只列索引；导入 STEP 嵌套 CNC 子件的 cut/hole.length 与 hole-radius 在父/子复合姿态下唯一映射，同定义的两个实例分别投影而重合实体歧义时保留来源索引，破坏孔壁时深度和半径都回退来源索引并把原因写入 PDF；两个不同草图定义同一单圆孔时，孔深和半径也回退索引，不重复认领圆柱壁；同圆孔的6/10 mm不同切深只投影与10 mm最终 STEP 轴向范围匹配的特征，较短特征及其半径留索引；不同 ID/局部原点的同一圆弧加弦 profile 的切深、半径和角度也回退索引；单弧整弦与双弧分段弦的完整几何相同 profile 在同版 STEP 下，双方切深及单弧半径/角度均回退索引；不同闭合 profile 共享圆弧或直线侧壁时相关深度/尺寸均不重复映射；XY/XZ/YZ 部分共弧的两个120° D形 profile 共享60°后，只映射B的完整唯一弧半径/角度，双方切深与A弧尺寸回退；若B弧在共享60°处分成两段，双方切深及A的半径/圆弧角均回退；full-circle/arc-chord 同径共壁时仅唯一 STEP 弧段映射，整圆尺寸与弧深度回退；单弧/双 60° 弧分段 profile 共用曲面时，单弧深度/半径/角度映射，双弧切深回退，双弧半径/角度仍未支持；只有最终 STEP 子形状唯一对应时生成引线/角弧，不唯一的目标保留来源索引。参数/依赖及显式草图约束完整进入分页索引，长 ID 与标签按列宽换行。API/Project 仍只有 schema 1.0，不增旧格式兼容或并行版本。来源未经自动核实，GD&T不作几何验算；批准不是数字签名或制造放行。除已验收的重复单圆孔、重复圆弧加弦 profile、共享圆弧侧壁、共享直线侧壁及已测 full-circle/arc-chord 共壁外，其它重复/相同曲线 profile 目标、倾斜实例上除 mixed-wire 圆/弧 radius 与 arc_angle、line entity-ID length/orientation/distance/angle、line/arc/full-circle wire 方向角（含 fixed/fixed_point 约束且每个最终 STEP 侧壁唯一）、倾斜单 wire XY D 形 profile 的 cut.length/arc radius/arc_angle、倾斜单 wire 矩形 cut.length/entity-ID length/distance/angle/orientation、倾斜胶囊槽 cut.length、倾斜单圆 cut.length/radius、revolve 最终零件 B-rep 详图、feature cut.length 和 CNC pocket/counterbore 尺寸外的草图/特征投影、未覆盖的其它倾斜草图约束、通用壳体全边 `fillet`/`chamfer` 的 `size` 已验收为来源索引（不作任意边投影）；其它圆角/曲线类型、嵌套或重叠轮廓仍未覆盖或未验收；真实 sweep/loft 样例及导入 STEP 切削件已验收保守的最终 STEP 局部轮廓/外形视图，但不推断中间状态或曲面尺寸。P7.4 其余条件仍未完成，保持 `[ ]`。
- 2026-10-27 补充：倾斜多 wire 同时包含不同半径的完整圆与直边时，根件及30°任意轴副本分别唯一映射两圆半径和直边尺寸；近似同圆孔半径差0.000005 mm时双方深度/半径均保留来源索引；反向 cut/hole 同版 XY 闭合轮廓签名及轴向区间相同也按共享 STEP 侧壁处理，覆盖单圆孔、单弧/分段弧加弦、双圆多 wire，以及部分共享弧的单弧/双弧分段组合。详见 `validation.md`。
  - 2026-10-26/27 补充：CNC `rib.length`/`rib.height` 与 `rib.thickness` 已分别在 STEP 两侧壁/顶面唯一时投影；共面筋肋合并后回退索引。默认1°拔模下 `opening.width`/`height` 按四张 STEP 边界壁唯一时投影，相邻开口合并时回退。随后 `opening.x`/`z` 也在四张壁唯一且局部原点可见时投影；合并后八项尺寸均回退。零拔模 boss 外径/孔径/高度和 shell 外圆角半径均按唯一同版 STEP 圆柱壁映射，拔模锥面时回退。`shell.wall_thickness`/`floor_thickness` 从多位置正交剖面映射；正外壁 `shell.draft_angle` 需至少三个截面同时唯一，宽开口遮挡后回退。详见 `validation.md`。
