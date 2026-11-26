# 注塑壳体正拔模修正完整流水 — 2026-11-18

本记录保留原日期、原失败和各源码时点。最终产品CAD修正已通过；没有在此任务调用真实模型/solver或部署。原失败不覆盖。

## 行为与证据

长宽是最大外包络、圆角是顶口外角；u(z)=(H-z)tanα，内外壁向+Z扩口，水平直壁厚保持wall。正角顶腔止于真实H；圆角耗尽含1e-6 mm轮廓阈值时明确拒绝，两条真实API失败保留旧版/版本列表/所有工件。盖/孔销/开孔/卡扣与STEP图纸消费者同步。

α<=1e-6°的shell、lid孔/校验、locator tip、snap、opening及其图纸共用零有效斜率；boss/rib保原构造。前后卡扣颈部按钩顶边界±EPS搭接，连接块延入顶壁中心；薄梁/正常角度完整组装经真实STEP验证。

最终57不同功能节点计数见[最终收据](../../.artifacts/p85-molding-draft-fix-20261118/final-receipt.json)，[独立审阅](../../.artifacts/p85-molding-draft-fix-20261118/review.md)通过；[本次独立补丁](../../.artifacts/p85-molding-draft-fix-20261118/own-changes.patch)以before快照为界，不包含其它工作区改动。

最终源码SHA：

- `backend/app/cad.py`：`fbc14c26a791e4640878a6e26a71c52a8c2416943a35dcda68aa6e824273ab17`
- `backend/app/drawing.py`：`3bde3a222d5aa2737bfec6cfcf83ac31dbde0496a9827d337d7cb8c8ea0a79a6`

## 原命令与结果

### core-01

3 passed / 4 failed，22.28 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/core-01-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/core-01.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_shell_pull_direction.py backend/tests/test_template_topology.py::test_shell_preserves_maximum_envelope_and_distinct_cavity_sources --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-core-01 -q
```

### core-02

3 passed / 1 failed，18.16 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/core-02-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/core-02.log)：

```sh
sh scripts/test-backend.sh 'backend/tests/test_shell_pull_direction.py::test_downloaded_shell_step_widens_to_opening_with_constant_horizontal_wall[1]' 'backend/tests/test_template_topology.py::test_shell_preserves_maximum_envelope_and_distinct_cavity_sources[0-2]' 'backend/tests/test_template_topology.py::test_shell_preserves_maximum_envelope_and_distinct_cavity_sources[3-2]' 'backend/tests/test_template_topology.py::test_shell_preserves_maximum_envelope_and_distinct_cavity_sources[0.1-2]' --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-core-02 -q
```

### core-03

7 passed / 0 failed，31.5 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/core-03-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/core-03.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_template_topology.py::test_shell_rejects_corner_radius_consumed_by_draft backend/tests/test_template_topology.py::test_shell_preserves_maximum_envelope_and_distinct_cavity_sources[2-2] backend/tests/test_shell_pull_direction.py::test_consumed_shell_corner_failure_preserves_last_valid_version_and_files --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-core-03 -q
```

### attachments-01

11 passed / 4 failed，79.64 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/attachments-01-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/attachments-01.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_cad.py::test_drafted_shell_bosses_ribs_and_lid_holes_round_trip backend/tests/test_cad.py::test_seal_groove_and_matched_lid_locators_round_trip backend/tests/test_cad.py::test_simple_snap_fit_has_a_real_clear_window_and_lid_hook 'backend/tests/test_lid_topology.py::test_lid_matches_top_envelope_with_holes_groove_pins_and_clip[4-2]' backend/tests/test_lid_topology.py::test_clip_components_and_window_keep_actual_authors_after_fusion 'backend/tests/test_locator_topology.py::test_locator_hole_roles_match_original_cylinder_recipe_and_real_step[1-front]' 'backend/tests/test_locator_topology.py::test_locator_hole_roles_match_original_cylinder_recipe_and_real_step[1-back]' 'backend/tests/test_locator_topology.py::test_locator_hole_roles_match_original_cylinder_recipe_and_real_step[1-left]' 'backend/tests/test_locator_topology.py::test_locator_hole_roles_match_original_cylinder_recipe_and_real_step[1-right]' backend/tests/test_locator_topology.py::test_locator_hole_same_process_cache_follows_each_dimension_and_keeps_other_author 'backend/tests/test_locator_topology.py::test_locator_hole_source_requires_self_shell_lid_identity_with_unrelated_scope_preserved[shell]' --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-attachments-01 -q
```

### references-01

18 passed / 0 failed，201.24 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/references-01-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/references-01.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_cad.py::test_opening_cuts_through_a_drafted_shell_wall 'backend/tests/test_opening_topology.py::test_opening_roles_preserve_original_polygon_recipe_and_real_step[1-front]' 'backend/tests/test_opening_topology.py::test_opening_roles_preserve_original_polygon_recipe_and_real_step[1-back]' backend/tests/test_opening_topology.py::test_opening_same_process_cache_follows_dimensions_draft_and_author_recreation backend/tests/test_opening_references.py::test_opening_lower_datum_hole_drawing_follow_dimensions_pose_and_json backend/tests/test_opening_references.py::test_illegal_opening_ranges_preserve_versions_and_all_artifacts backend/tests/test_locator_references.py::test_locator_hole_datum_drawing_follow_dimensions_json_and_real_pdf_preserve_history backend/tests/test_locator_references.py::test_locator_curved_wall_rejects_plane_datum_and_illegal_fits_roll_back_atomically 'backend/tests/test_template_references.py::test_template_face_datum_drawing_and_shell_hole_follow_dimensions_and_json[shell-0]' 'backend/tests/test_template_references.py::test_template_face_datum_drawing_and_shell_hole_follow_dimensions_and_json[shell-1]' backend/tests/test_template_references.py::test_shell_consumed_corner_keeps_drawing_at_historical_revision backend/tests/test_template_references.py::test_failed_shell_dimensions_preserve_history_and_artifacts backend/tests/test_template_references.py::test_default_enclosure_shell_source_survives_template_attachments_and_dimension_edit backend/tests/test_drawing.py::test_shell_draft_angle_requires_unique_outer_walls_across_step_sections backend/tests/test_drawing.py::test_shell_thickness_annotations_map_full_enclosure_step_sections backend/tests/test_drawing.py::test_opening_width_and_height_map_unique_step_walls_and_reject_shared_openings --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-references-01 -q
```

### attachments-02

14 passed / 4 failed，11.71 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/attachments-02-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/attachments-02.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_template_topology.py::test_shell_rejects_corner_radius_consumed_by_draft backend/tests/test_template_topology.py::test_subthreshold_shell_draft_matches_zero_draft backend/tests/test_cad.py::test_simple_snap_fit_has_a_real_clear_window_and_lid_hook 'backend/tests/test_lid_topology.py::test_lid_matches_top_envelope_with_holes_groove_pins_and_clip[4-2]' 'backend/tests/test_lid_topology.py::test_lid_matches_top_envelope_with_holes_groove_pins_and_clip[0.1-2]' backend/tests/test_lid_topology.py::test_clip_components_and_window_keep_actual_authors_after_fusion backend/tests/test_lid_topology.py::test_thin_drafted_clip_neck_joins_beam_and_lid --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-attachments-02 -q
```

### attachments-03

10 passed / 0 failed，13.95 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/attachments-03-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/attachments-03.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_cad.py::test_simple_snap_fit_has_a_real_clear_window_and_lid_hook 'backend/tests/test_lid_topology.py::test_lid_matches_top_envelope_with_holes_groove_pins_and_clip[4-2]' 'backend/tests/test_lid_topology.py::test_lid_matches_top_envelope_with_holes_groove_pins_and_clip[0.1-2]' backend/tests/test_lid_topology.py::test_clip_components_and_window_keep_actual_authors_after_fusion backend/tests/test_lid_topology.py::test_thin_drafted_clip_neck_joins_beam_and_lid --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-attachments-03 -q
```

### consumers-01

4 passed / 0 failed，7.02 s。原[命令/SHA](../../.artifacts/p85-molding-draft-fix-20261118/consumers-01-command.json)和[日志](../../.artifacts/p85-molding-draft-fix-20261118/consumers-01.log)：

```sh
sh scripts/test-backend.sh backend/tests/test_shell_pull_direction.py::test_subthreshold_shell_consumers_match_zero_draft_geometry_and_drawing --basetemp .artifacts/p85-molding-draft-fix-20261118/pytest-consumers-01 -q
```

## 原失败原因与边界

- core-01/02：顶EPS放样过切产生bbox超差、小圆角在底部消失导致4/8边轮廓过渡；修正真实顶面/圆角guard，未放宽几何公差。
- attachments-01：前颈部/梁断开与旧后侧来源高度断言；独立CQ/topology证明原两有效断体，非坏面。
- attachments-02：颈部已连通，前连接块仅XY/Z各EPS接触斜盖而附盖失败；修复延入真实顶壁中心后attachments-03通过。
- 深定位孔探针被已有locator_hole_wall拒绝，未生成STEP；定位孔无需新修复。snap探针首版误期待坏面，原失败保留，第二轮两路候选对称差0。

[探针与逐项范围](../../.artifacts/p85-molding-draft-fix-20261118/HANDOFF.md)区分候选构造和最终产品组装；通过后不重跑无关全量。CI新增shell/template/opening/locator消费者边界，唯一选择器更新节点1test/1.049s通过，见[selector-02](../../.artifacts/p85-molding-draft-fix-20261118/selector-02-receipt.json)。

未验证分段圆角恢复、实际模具/试制或通用实体拔模；不以此勾选真实模型注塑或完整P8.5。
