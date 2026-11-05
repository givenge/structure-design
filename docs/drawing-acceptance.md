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

## 证据与后续开发

[2026-10-27 聚合验收与原范围](archive/drawing-acceptance-history.md) 保留当时测试命令、结果和收尾前条目。矩阵用于已验收 P7.4 范围的回归选型，新增拓扑恢复、顶点和派生点能力以 [当前契约](contract.md) 与 [当前验证](validation.md) 为准。

## 保留的限制

来源资料由用户填写，未自动核验。有限 GD&T 是来源和基准记录，不包含完整几何公差验算。全边 fillet/chamfer 的 size、无法唯一对应的曲线/姿态/源实体尺寸保留索引；sweep/loft 只展示最终局部 B-rep 和参数来源，不恢复中间几何或推断曲面尺寸。PDF用于方案/设计评审，账户批准不是数字签名或制造放行。视口剖切封口只基于显示网格，不写入模型或导出。位置标注仅在同版 STEP 唯一匹配时显示引线；P9.3 已对部分可证明的来源支持跨修订恢复，失效或歧义保留来源索引，具体范围见 [当前引用契约](contract.md#p93-来源恢复补充进行中)。P7.6 当时的限制保留在归档原文。P8.1 独立持久卷与完整产品发布验收仍未完成。
