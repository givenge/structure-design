import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { activeFeatures, datumSchema, evaluationSketchIds, inactiveDefinitionIds, parseProject, optimizationSchema, featureSchema, jointSchema, specSchema, dynamicsRunSchema, staticAnalysisRunSchema, drawingAnnotationSchema, sketchSchema, sketchSolveReportSchema } from "./schema";
import { manufacturingSettingsSchema, sheetMetalBendDataSchema } from "./materials";
import { compareProjects } from "./compare";
import { projectFixture, sketchReportFixture } from "./schema.fixture";
import { projectionProject, projectionSketch } from "./sketchProjection.fixture";
describe("parameterized sketch input contract", () => {
  const sketch = {
    sketch_id: "editable-sketch", name: "编辑草图", plane: "XY" as const, origin: [0, 0, 0] as [number, number, number],
    datum_definition_id: null, datum_id: null,
    entities: [{ entity_id: "circle", type: "circle" as const, center: [0, 0] as [number, number], radius: 5, construction: false }],
    constraints: [{ constraint_id: "radius", driving: true, kind: "radius" as const, entity_ids: ["circle"], value: 5, positions: null }],
    created_at: "2026-10-29T00:00:00Z", modified_at: "2026-10-29T00:00:00Z",
  };
  it("accepts dimensions and constraints supported by the sketch model", () => {
    expect(sketchSchema.parse(sketch).constraints[0].kind).toBe("radius");
  });
  it.each(["horizontal", "vertical", "parallel", "perpendicular", "equal"])("validates %s entity count, type and absent value", (kind) => {
    const entities = ["a", "b"].map((entity_id) => ({ entity_id, type: "line", start: [0, 0], end: [10, 1], construction: false }));
    const ids = ["horizontal", "vertical"].includes(kind) ? ["a"] : ["a", "b"];
    const constraint = { constraint_id: "test", driving: true, kind, entity_ids: ids, value: null, positions: null };
    expect(sketchSchema.parse({ ...sketch, entities, constraints: [constraint] }).constraints[0].kind).toBe(kind);
    expect(() => sketchSchema.parse({ ...sketch, entities, constraints: [{ ...constraint, value: 1 }] })).toThrow("数值与类型不匹配");
    expect(() => sketchSchema.parse({ ...sketch, entities, constraints: [{ ...constraint, entity_ids: ["a", "a"] }] })).toThrow("实体数量无效");
    expect(() => sketchSchema.parse({ ...sketch, entities: [entities[0], { ...sketch.entities[0], entity_id: "b" }],
      constraints: [{ ...constraint, entity_ids: ids.length === 1 ? ["b"] : ids }] })).toThrow(kind === "equal" ? "相等约束" : "仅适用于直线");
  });
  it("accepts equal radii for an arc and circle and rejects a nonpositive circle", () => {
    const arc = authorSketchArc({ entity_id: "arc", type: "arc", start: [0, 0], through: [5, 5], end: [10, 0], construction: false });
    expect(sketchSchema.parse({ ...sketch, entities: [...sketch.entities, arc], constraints: [
      { constraint_id: "equal", driving: true, kind: "equal", entity_ids: ["arc", "circle"], value: null, positions: null },
    ] }).constraints[0].kind).toBe("equal");
    expect(() => sketchSchema.parse({ ...sketch, entities: [{ ...sketch.entities[0], radius: 0 }] })).toThrow();
  });
  it("retains redundant constraint counts separately from remaining freedom and conflict status", () => {
    const report = { sketch_id: "test", plane: "XY", origin: [0, 0, 0], status: "overconstrained",
      degrees_of_freedom: 2, redundant_constraints: 1, entity_count: 1, constraint_count: 2,
      wire_count: 1, closed_wire_count: 0, reference_dimensions: [], diagnostics: ["冗余约束"] };
    expect(sketchSolveReportSchema.parse(report)).toMatchObject({ status: "overconstrained", degrees_of_freedom: 2, redundant_constraints: 1 });
    expect(sketchSolveReportSchema.parse({ ...report, status: "contradictory" }).status).toBe("contradictory");
    expect(() => sketchSolveReportSchema.parse({ ...report, redundant_constraints: -1 })).toThrow();
  });
  it("rejects unsupported point constraints on a full circle before staging", () => {
    expect(() => sketchSchema.parse({ ...sketch, constraints: [
      { constraint_id: "coincident", driving: true, kind: "coincident", entity_ids: ["circle", "circle-2"], value: null, positions: null },
    ] })).toThrow("不存在的草图实体");
    expect(() => sketchSchema.parse({ ...sketch, constraints: [
      { constraint_id: "fixed-point", driving: true, kind: "fixed_point", entity_ids: ["circle"], value: 0.5, positions: null },
    ] })).toThrow("整圆不支持点约束");
  });
  it("rejects zero-length lines and degenerate arcs", () => {
    expect(() => sketchSchema.parse({ ...sketch, entities: [
      { entity_id: "line", type: "line", start: [1, 1], end: [1, 1], construction: false },
    ], constraints: [] })).toThrow("端点不能重合");
    expect(() => sketchSchema.parse({ ...sketch, entities: [
      { entity_id: "arc", type: "arc", start: [0, 0], through: [1, 0], end: [2, 0], construction: false, support_circle: { center_mm: [1, 0], radius_mm: 1 } },
    ], constraints: [] })).toThrow("三个不同且不共线");
  });
});
describe("versioned CAD response boundary", () => {
  it("accepts a face-derived local sketch plane used by a feature on the same native part", () => {
    const project = projectFixture();
    const part = project.geometry!.parts[0];
    const reference = { reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64),
      design_version: 1, kind: "face" as const, geometry_type: "PLANE", point_mm: [0, 0, 0] as [number, number, number],
      normal: [0, 0, 1] as [number, number, number], area_mm2: 100, selectable: true, derived_points: [] };
    part.topology_refs = [reference];
    project.part_definitions = [{ definition_id: "shell-definition", name: "下壳", kind: "manufactured",
      source_part_id: "shell", source_feature_ids: ["shell"], import_id: null, source_node_id: null,
      source_has_geometry: false, manufacturing: null, datums: [{ datum_id: "floor-plane", name: "底面",
        kind: "plane", pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] },
        topology_source: { kind: "face", part_id: part.part_id, reference_id: reference.reference_id,
          fingerprint: reference.fingerprint, design_version: 1, topology_origin: null }, status: "valid", invalid_reason: null }] }];
    project.instances = [{ instance_id: part.part_id, definition_id: "shell-definition", name: "下壳",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    project.sketches = [{ sketch_id: "floor-cut-sketch", name: "底面切除", plane: "XY", origin: [0, 0, 0],
      datum_definition_id: "shell-definition", datum_id: "floor-plane",
      entities: [{ entity_id: "line", type: "line", start: [0, 0], end: [1, 0], construction: false }],
      constraints: [], created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z" }];
    project.features.push({ feature_id: "face-cut", name: "底面切除", type: "cut",
      parameters: { sketch_id: "floor-cut-sketch", length: 1, reverse: true }, depends_on: ["shell"],
      target_definition_id: null, suppressed: false, status: "valid", diagnostics: [],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z" });
    project.geometry!.sketch_reports = project.sketches.map(sketchReportFixture);
    expect(parseProject(project).sketches[0].datum_id).toBe("floor-plane");
  });
  it("accepts source-tracked drawing tolerances only for current features", () => {
    const project = projectFixture();
    project.drawing_annotations = [{
      annotation_id: "wall-tolerance", feature_id: "shell", parameter: "wall_thickness",
      kind: "linear", value: 0.1, symbol: null, datum_ids: [],
      source_kind: "standard", source_reference: "ISO 2768-1:1989, class f, table 1",
    }];
    expect(parseProject(project).drawing_annotations[0].source_reference).toContain("ISO 2768");
    project.drawing_annotations[0].feature_id = "missing";
    expect(() => parseProject(project)).toThrow("引用不存在的目标");
  });
  it("accepts B-rep position tolerances only for a unique current-revision reference", () => {
    const project = projectFixture(), part = project.geometry!.parts[0];
    part.topology_refs = [{ reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64),
      design_version: 1, kind: "face", geometry_type: "PLANE", point_mm: [4, 5, 6], normal: [0, 0, 1],
      area_mm2: 20, selectable: true, derived_points: [] }];
    project.drawing_annotations = [{ annotation_id: "face-position", brep_part_id: part.part_id,
      brep_reference_id: part.topology_refs[0].reference_id, brep_design_version: 1,
      kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction",
      source_reference: "用户明确指定" }];
    expect(parseProject(project).drawing_annotations[0].brep_part_id).toBe(part.part_id);
    part.topology_refs[0].selectable = false;
    expect(() => parseProject(project)).toThrow("引用不存在的目标");
  });
  it("accepts a linear tolerance tied to one sketch constraint", () => {
    const annotation = drawingAnnotationSchema.parse({
      annotation_id: "profile-width", sketch_id: "cut-profile", constraint_id: "width",
      kind: "linear", value: 0.1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户明确指定 ±0.1 mm",
    });
    expect(annotation.constraint_id).toBe("width");
    expect(() => drawingAnnotationSchema.parse({
      ...annotation, feature_id: "cut", parameter: "length",
    })).toThrow("必须且只能引用一个");
  });
  it("accepts radius tolerances tied to CNC circle and circular-arc constraints", () => {
    const project = projectFixture();
    project.geometry = null;
    project.step_imports = [{
      import_id: "import", original_name: "part.step", file_name: "step-import.step", source_version: 1,
      size: 1, sha256: "a".repeat(64), source_units: ["MM"], assumed_unit: "MM", unit_assumed: false,
    }];
    project.part_definitions = [{
      definition_id: "cnc-part", name: "CNC 零件", kind: "manufactured", source_part_id: null,
      source_feature_ids: [], import_id: "import", source_node_id: "node", source_has_geometry: true,
      manufacturing: {
        process: "cnc", sheet_metal_bend_data: null,
        material: {
          material_id: "test-cnc", revision: "1", family: "metal", grade: "6061", condition: "T6",
          process: "cnc", data_scope: "unspecified", density_g_cm3: null, young_modulus_mpa: null,
          poisson_ratio: null, allowable_stress_mpa: null, allowable_source: null,
          source: { kind: "user", title: "Test", publisher: "User", revision: "1",
            retrieved_on: null, url: null, sha256: null },
          test_conditions: "未提供", notes: [], price: null,
        },
      },
      datums: [],
    }];
    project.instances = [{ instance_id: "cnc-instance", definition_id: "cnc-part", name: "CNC 零件",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    project.features.push({
      feature_id: "cnc-hole", name: "通孔", type: "hole",
      parameters: { sketch_id: "hole-sketch", length: 10, reverse: false }, depends_on: [],
      target_definition_id: "cnc-part", suppressed: false, status: "valid", diagnostics: [],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z",
    });
    project.sketches = [{
      sketch_id: "hole-sketch", name: "孔轮廓", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
      entities: [{ entity_id: "circle", type: "circle", center: [0, 0], radius: 1,
        construction: false }],
      constraints: [{ constraint_id: "radius", driving: true, kind: "radius", entity_ids: ["circle"],
        value: 1.5, positions: null }],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z",
    }];
    project.drawing_annotations = [{
      annotation_id: "hole-radius-tolerance", sketch_id: "hole-sketch", constraint_id: "radius",
      kind: "linear", value: 0.1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户指定 ±0.1 mm",
    }];
    expect(parseProject(project).drawing_annotations[0].constraint_id).toBe("radius");
    project.features.push({
      feature_id: "cnc-cut", name: "矩形切槽", type: "cut",
      parameters: { sketch_id: "slot-sketch", length: 10, reverse: false }, depends_on: [],
      target_definition_id: "cnc-part", suppressed: false, status: "valid", diagnostics: [],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z",
    });
    project.sketches.push({
      sketch_id: "slot-sketch", name: "矩形槽", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
      entities: [
        { entity_id: "left", type: "line", start: [0, 0], end: [0, 4], construction: false },
        { entity_id: "right", type: "line", start: [5, 0], end: [5, 4], construction: false },
        { entity_id: "top", type: "line", start: [5, 4], end: [0, 4], construction: false },
        { entity_id: "bottom", type: "line", start: [0, 0], end: [5, 0], construction: false },
      ],
      constraints: [{ constraint_id: "position", driving: true, kind: "distance", entity_ids: ["left", "right"],
        value: 5, positions: [0.5, 0.5] }],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z",
    });
    project.drawing_annotations = [{
      annotation_id: "slot-position-tolerance", sketch_id: "slot-sketch", constraint_id: "position",
      kind: "linear", value: 0.1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户指定 ±0.1 mm",
    }];
    expect(parseProject(project).drawing_annotations[0].constraint_id).toBe("position");
    project.sketches[1].constraints.push({
      constraint_id: "angle", driving: true, kind: "angle", entity_ids: ["bottom", "right"], value: -90, positions: null,
    });
    project.drawing_annotations = [{
      annotation_id: "slot-angle-tolerance", sketch_id: "slot-sketch", constraint_id: "angle",
      kind: "angular", value: 1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户指定 ±1°",
    }];
    expect(parseProject(project).drawing_annotations[0].kind).toBe("angular");
    project.sketches[1].constraints.push({
      constraint_id: "orientation", driving: true, kind: "orientation", entity_ids: ["bottom"], value: 0, positions: null,
    });
    project.drawing_annotations = [{
      annotation_id: "slot-orientation-tolerance", sketch_id: "slot-sketch", constraint_id: "orientation",
      kind: "angular", value: 1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户指定 ±1°",
    }];
    expect(parseProject(project).drawing_annotations[0].constraint_id).toBe("orientation");
    project.sketches[1].constraints.at(-1)!.value = 360;
    expect(() => parseProject(project)).toThrow("图纸标注标识重复或引用不存在的目标");
    project.sketches[1].constraints.at(-1)!.value = 90;
    expect(() => parseProject(project)).toThrow("图纸标注标识重复或引用不存在的目标");
    project.sketches[1].constraints.at(-1)!.value = 0;
    project.features.push({
      feature_id: "cnc-arc-cut", name: "半圆切口", type: "cut",
      parameters: { sketch_id: "arc-sketch", length: 10, reverse: false }, depends_on: [],
      target_definition_id: "cnc-part", suppressed: false, status: "valid", diagnostics: [],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z",
    });
    project.sketches.push({
      sketch_id: "arc-sketch", name: "半圆轮廓", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
      entities: [
        authorSketchArc({ entity_id: "arc", type: "arc", start: [2, 0], through: [0, 2], end: [-2, 0], construction: false }),
        { entity_id: "chord", type: "line", start: [-2, 0], end: [2, 0], construction: false },
      ],
      constraints: [
        { constraint_id: "arc-radius", driving: true, kind: "radius", entity_ids: ["arc"], value: 3, positions: null },
        { constraint_id: "arc-join-a", driving: true, kind: "coincident", entity_ids: ["arc", "chord"], value: null, positions: null },
        { constraint_id: "arc-join-b", driving: true, kind: "coincident", entity_ids: ["chord", "arc"], value: null, positions: null },
      ],
      created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T00:00:00Z",
    });
    project.drawing_annotations = [{
      annotation_id: "arc-radius-tolerance", sketch_id: "arc-sketch", constraint_id: "arc-radius",
      kind: "linear", value: 0.1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户指定 ±0.1 mm",
    }];
    expect(parseProject(project).drawing_annotations[0].constraint_id).toBe("arc-radius");
    project.sketches.find((sketch) => sketch.sketch_id === "arc-sketch")!.constraints.push({
      constraint_id: "arc-angle", driving: true, kind: "arc_angle", entity_ids: ["arc"], value: 120, positions: null,
    });
    project.drawing_annotations = [{
      annotation_id: "arc-angle-tolerance", sketch_id: "arc-sketch", constraint_id: "arc-angle",
      kind: "angular", value: 1, symbol: null, datum_ids: [],
      source_kind: "user_instruction", source_reference: "用户指定 ±1°",
    }];
    expect(parseProject(project).drawing_annotations[0].kind).toBe("angular");
  });
  it("parses list-valued loft feature parameters for the generic editor", () => {
    const feature = featureSchema.parse({
      feature_id: "loft", name: "放样", type: "loft",
      parameters: { section_sketch_ids: ["section-a", "section-b"], ruled: false },
      depends_on: [], status: "valid", diagnostics: [],
      created_at: "2026-10-20T00:00:00Z", modified_at: "2026-10-20T00:00:00Z",
    });
    expect(feature.parameters.section_sketch_ids).toEqual(["section-a", "section-b"]);
  });
  it("accepts CNC as the current manufacturing process", () =>
    expect(specSchema.parse({ ...projectFixture().spec, process: "cnc" }).process).toBe("cnc"));
  it("accepts sheet metal as the current manufacturing process", () =>
    expect(specSchema.parse({ ...projectFixture().spec, process: "sheet_metal" }).process).toBe("sheet_metal"));
  it("accepts FDM settings and version-bound print geometry", () => {
    const project = projectFixture();
    project.spec.process = "fdm";
    project.spec.fdm_print = {
      orientation: "x_up", build_volume_mm: { length: 100, width: 100, height: 100 },
      minimum_wall_thickness_mm: 1, minimum_feature_size_mm: 0.8, max_overhang_from_vertical_degrees: 45,
    };
    project.geometry!.fdm_print = {
      design_version: 1, orientation: "x_up", build_bbox: project.geometry!.bounding_box!,
      support_required: false, unsupported_triangle_count: 0,
    };
    expect(parseProject(project).geometry?.fdm_print?.orientation).toBe("x_up");
    project.geometry!.fdm_print.design_version = 2;
    expect(() => parseProject(project)).toThrow("制造输出与设计版本不同");
  });
  it("accepts a version-bound sheet metal DXF only with its source record", () => {
    const project = projectFixture();
    project.spec.process = "sheet_metal";
    project.spec.sheet_metal_bend_data = {
      material_grade: "SPCC", thickness_mm: 2, inside_radius_mm: 2, k_factor: 0.33,
      source_title: "Bend table", source_revision: "R1", source_url: "https://example.invalid/bends",
      retrieved_on: "2026-10-20",
    };
    project.geometry!.flat_pattern = {
      design_version: 1, status: "available", reason: null, file_name: "model.dxf", size: 10,
      sha256: "a".repeat(64), source: project.spec.sheet_metal_bend_data, bend_allowances: [{
        feature_id: "flange", angle_degrees: 90, inside_radius_mm: 2, thickness_mm: 2,
        k_factor: 0.33, allowance_mm: Math.PI / 2 * (2 + 0.33 * 2),
      }],
    };
    expect(parseProject(project).geometry?.flat_pattern?.status).toBe("available");
    project.geometry!.flat_pattern!.sha256 = "invalid";
    expect(() => parseProject(project)).toThrow();
    Object.assign(project.geometry!.flat_pattern!, {
      status: "overlap", reason: "developed_overlap", file_name: null, size: null, sha256: null,
      bend_allowances: [],
    });
    expect(parseProject(project).geometry?.flat_pattern?.status).toBe("overlap");
  });
  it("accepts matching design, mesh and rule versions", () =>
    expect(parseProject(projectFixture()).geometry?.design_version).toBe(1));
  it("maps displayed triangles and lines to typed B-rep references", () => {
    const project = projectFixture(), part = project.geometry!.parts[0];
    part.topology_refs = [
      { reference_id: `brep_${"a".repeat(64)}`, kind: "face", geometry_type: "PLANE",
        fingerprint: "c".repeat(64), design_version: 1,
        point_mm: [0, 0, 0], normal: [0, 0, 1], area_mm2: 10, selectable: true, derived_points: [] },
      { reference_id: `brep_${"b".repeat(64)}`, kind: "edge", geometry_type: "LINE",
        fingerprint: "d".repeat(64), design_version: 1,
        point_mm: [5, 0, 0], length_mm: 10, selectable: true, derived_points: [] },
    ];
    part.mesh.triangle_reference_indices = Array(part.mesh.triangles.length / 3).fill(0);
    part.mesh.edge_segments = [0, 0, 0, 10, 0, 0];
    part.mesh.edge_reference_indices = [1];
    expect(parseProject(project).geometry?.parts[0].topology_refs[1].kind).toBe("edge");
    part.mesh.triangle_reference_indices[0] = 1;
    expect(() => parseProject(project)).toThrow("三角面必须引用本零件的 B-rep 面");
    part.mesh.triangle_reference_indices[0] = 0;
    part.topology_refs[0].design_version = 2;
    expect(() => parseProject(project)).toThrow("B-rep 面/边引用与当前设计版本不同");
  });
  it("parses the exact per-part center of mass and inertia tensor", () => {
    const project = projectFixture();
    project.geometry!.parts[0].mass_properties = {
      center_of_mass_mm: [5, 10, 15], inertia_tensor_mm5: [[1, 0, 0], [0, 2, 0], [0, 0, 3]],
    };
    expect(parseProject(project).geometry?.parts[0].mass_properties?.center_of_mass_mm).toEqual([5, 10, 15]);
    project.geometry!.parts[0].mass_properties.inertia_tensor_mm5[0][1] = 0.5;
    expect(() => parseProject(project)).toThrow("惯量矩阵必须对称");
  });
  it("preserves an imported part's local CAD bounds", () => {
    const project = projectFixture();
    project.geometry!.parts[0].local_bbox = { min: [12, 20, 5], max: [42, 50, 25] };
    expect(parseProject(project).geometry?.parts[0].local_bbox).toEqual({
      min: [12, 20, 5], max: [42, 50, 25],
    });
  });
  it("parses version-bound Chrono trajectories and rejects mixed result versions", () => {
    const vector = [0, 0, 0] as [number, number, number];
    const state = {
      instance_id: "body", position_m: vector, velocity_m_s: vector, acceleration_m_s2: vector,
      rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number],
      angular_velocity_rad_s: vector, angular_acceleration_rad_s2: vector,
    };
    const value = {
      run_id: "run", project_id: "project", user_id: "user", design_version: 3, status: "completed" as const,
      request: { expected_version: 3, duration_s: 0.1, time_step_s: 0.01, gravity_m_s2: [0, 0, -9.80665] as [number, number, number], ground_instance_ids: [], springs: [], clearance_threshold_mm: 1, max_surface_motion_mm: 1 },
      input_sha256: "a".repeat(64), material_revisions: { body: "2026.1" },
      result: { protocol_version: "1" as const, solver: "PyChrono 10.0.0" as const, design_version: 3,
        samples: [
          { time_s: 0, bodies: [state], joint_reactions: [], spring_reactions: [] },
          { time_s: 0.1, bodies: [state], joint_reactions: [], spring_reactions: [] },
        ], trajectory: { status: "clear" as const, design_version: 3, initial_time_s: 0, final_time_s: 0.1,
          last_checked_time_s: 0.1, solver_sample_count: 2, checked_sample_count: 2, interpolated_sample_count: 0,
          pair_count: 0, pair_check_count: 0, clearance_threshold_mm: 1, requested_surface_motion_mm: 1,
          maximum_surface_motion_mm: 0, coverage_complete: true, initial_penetrations: [], collisions: [], near_pairs: [], diagnostics: [] } },
      error: null, stale: false, created_at: "2026-10-20T00:00:00Z", updated_at: "2026-10-20T00:00:01Z",
    };
    expect(dynamicsRunSchema.parse(value).result?.samples).toHaveLength(2);
    expect(() => dynamicsRunSchema.parse({ ...value, result: { ...value.result, design_version: 2 } })).toThrow("分析结果版本必须与来源设计一致");
    expect(() => dynamicsRunSchema.parse({ ...value, status: "failed", error: { code: "failed", message: "failed" } })).toThrow("完成的分析必须包含 Chrono 结果");
  });
  it("parses version-bound CalculiX static fields and rejects unsafe safety factors", () => {
    const source = { kind: "reference" as const, title: "来源", publisher: "测试", revision: "R1",
      retrieved_on: "2026-10-20", url: "https://example.test/material.pdf", sha256: "a".repeat(64) };
    const boundary = { boundary_id: "fixed", region_id: "support", kind: "fixed" as const,
      displacement_mm: null, pressure_pa: null, force_n: null, moment_nm: null };
    const value = {
      analysis_type: "static" as const, run_id: "run", project_id: "project", user_id: "user", design_version: 3,
      status: "completed" as const,
      request: { expected_version: 3, instance_id: "bar", regions: [
        { region_id: "support", name: "固定面", origin_mm: [0, 0, 0], normal: [-1, 0, 0] },
        { region_id: "load", name: "加载面", origin_mm: [100, 0, 0], normal: [1, 0, 0] },
      ], boundaries: [boundary, { ...boundary, boundary_id: "force", region_id: "load", kind: "force",
        force_n: [100, 0, 0] }], target_element_size_mm: 5, minimum_thickness_mm: null,
        thickness_axis: null, elements_through_thickness: 3, isotropic_assumption_confirmed: false },
      input_sha256: "b".repeat(64), material_revisions: { bar: "R1" }, stale: false,
      result: { protocol_version: "1" as const, solver: "CalculiX 2.23" as const, design_version: 3,
        instance_id: "bar", material_id: "steel", material_revision: "R1", material_source: source,
        data_scope: "bulk" as const, test_conditions: "test", mesh: { gmsh_version: "4.15.2" as const,
          element_type: "C3D10" as const, node_count: 100, element_count: 10, estimated_element_count: 100,
          minimum_scaled_jacobian: 0.5, target_element_size_m: 0.005, elements_through_thickness: 3,
          thickness_projection_span_m: null, maximum_element_projection_m: null,
          regions: { support: { surface_count: 1, area_m2: 0.001 }, load: { surface_count: 1, area_m2: 0.001 } } },
        converged: true as const, increments: 1, maximum_displacement_m: 1e-6, maximum_von_mises_pa: 1e6,
        allowable_stress_pa: null, allowable_source: null, safety_factor: null,
        reactions: [{ region_id: "support", force_n: [-100, 0, 0], moment_nm: [0, 0, 0] }],
        force_balance_relative_error: 0, moment_balance_relative_error: 0,
        field_file: { file_name: "field.bin" as const, size: 200, sha256: "c".repeat(64),
          vertex_count: 10, triangle_count: 5, minimum_von_mises_pa: 100, maximum_von_mises_pa: 9e5,
          maximum_displacement_m: 1e-6 }, diagnostics: ["没有允许应力"] },
      error: null, created_at: "2026-10-20T00:00:00Z", updated_at: "2026-10-20T00:00:01Z",
    };
    expect(staticAnalysisRunSchema.parse(value).result?.mesh.element_type).toBe("C3D10");
    const snapshot = { run_id: "d".repeat(36), design_version: 3, sample_time_s: 0.1,
      target_instance_id: "bar", dynamics_input_sha256: "e".repeat(64), center_of_mass_m: [0, 0, 0],
      body_force_n: [1, 2, 3], body_moment_about_com_nm: [4, 5, 6], connections: [],
      omitted_support_joint_ids: ["ground-joint"] };
    const dynamicValue = { ...value,
      request: { ...value.request, dynamics_snapshot: { run_id: snapshot.run_id,
        sample_time_s: snapshot.sample_time_s, bindings: [] } },
      result: { ...value.result, dynamics_snapshot: snapshot },
    };
    expect(staticAnalysisRunSchema.parse(dynamicValue).result?.dynamics_snapshot?.connections).toEqual([]);
    expect(() => staticAnalysisRunSchema.parse({ ...value, result: { ...value.result,
      safety_factor: 2 } })).toThrow("安全系数必须绑定有效设计允许应力来源");
  });
  it("accepts a geometry-free project with unknown material properties", () => {
    const project = projectFixture();
    project.template_id = "blank";
    project.design_brief = { request_text: "支架", extracted_requirements: [],
      clarification_questions: ["材料牌号是什么？"], assumptions: [] };
    project.features = [];
    project.geometry = null;
    project.checks = [];
    project.spec.product_category = "mechanical_assembly";
    project.spec.process = "unspecified";
    project.spec.material = { name: "待确认", density_g_cm3: null, price_per_kg: null };
    expect(parseProject(project)).toMatchObject({ template_id: "blank", geometry: null,
      spec: { material: { density_g_cm3: null, price_per_kg: null } } });
  });
  it("loads version-bound sketch geometry and solver diagnostics", () => {
    const project = projectFixture();
    project.sketches = [{
      sketch_id: "outline", name: "矩形轮廓", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
      entities: [{ entity_id: "line", type: "line", start: [0, 0], end: [10, 0], construction: false }],
      constraints: [{ constraint_id: "length", driving: true, kind: "length", entity_ids: ["line"], value: 10, positions: null }],
      created_at: "2026-10-20T00:00:00Z", modified_at: "2026-10-20T00:00:00Z",
    }];
    project.geometry!.sketch_reports = [{
      sketch_id: "outline", plane: "XY", origin: [0, 0, 0], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "underconstrained",
      degrees_of_freedom: 2, redundant_constraints: 0, entity_count: 1, constraint_count: 1, wire_count: 1,
      closed_wire_count: 0, reference_dimensions: [], diagnostics: ["草图仍有 2 个自由度"],
    }];
    expect(parseProject(project).geometry?.sketch_reports[0].degrees_of_freedom).toBe(2);
  });
  it("rejects stale geometry rather than displaying it with new parameters", () => {
    const p = projectFixture();
    p.current_version = 2;
    expect(() => parseProject(p)).toThrow("几何结果与设计版本不同");
  });
  it("rejects stale manufacturing reports independently of the mesh", () => {
    const p = projectFixture();
    p.checks[0].design_version = 0;
    expect(() => parseProject(p)).toThrow("检查报告与设计版本不同");
  });
  it("rejects out-of-bounds triangles and incomplete vertex coordinates", () => {
    const p = projectFixture();
    p.geometry!.parts[0].mesh.triangles = [0, 1, 3];
    expect(() => parseProject(p)).toThrow("CAD 网格");
    p.geometry!.parts[0].mesh.triangles = [0, 1, 2];
    p.geometry!.parts[0].mesh.vertices.push(0);
    expect(() => parseProject(p)).toThrow("CAD 网格");
  });
  it("rejects unsupported protocol/unit boundaries", () => {
    expect(() =>
      parseProject({ ...projectFixture(), schema_version: "2.0" }),
    ).toThrow();
    expect(() =>
      parseProject({ ...projectFixture(), units: "inch" }),
    ).toThrow();
  });
  it("binds generated geometry to unique assembly definitions and instances", () => {
    const project = projectFixture();
    project.part_definitions = [{
      definition_id: "shell", name: "下壳", kind: "manufactured", source_part_id: "shell",
      source_feature_ids: ["shell"], import_id: null, source_node_id: null, source_has_geometry: false, manufacturing: null, datums: [],
    }];
    project.instances = [{ instance_id: "part-shell", definition_id: "shell", name: "下壳",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    expect(parseProject(project).instances[0].instance_id).toBe("part-shell");
    project.instances[0].pose.rotation_xyzw = [0, 0, 0, 2];
    expect(() => parseProject(project)).toThrow("单位长度");
  });
  it("keeps feature suppression and status consistent", () => {
    const feature = projectFixture().features[0];
    expect(feature.suppressed).toBe(false);
    expect(featureSchema.parse({ ...feature, suppressed: true, status: "suppressed" }).suppressed).toBe(true);
    for (const value of [{ ...feature, suppressed: true }, { ...feature, status: "suppressed" },
      { ...feature, suppressed: "true", status: "suppressed" }])
      expect(featureSchema.safeParse(value).success).toBe(false);
  });
  it("retains suppressed root instances and rejects their old geometry", () => {
    const project = projectFixture();
    project.part_definitions = [{ definition_id: "shell", name: "下壳", kind: "manufactured", source_part_id: "shell",
      source_feature_ids: ["shell"], import_id: null, source_node_id: null, source_has_geometry: false, manufacturing: null, datums: [] }];
    project.instances = [{ instance_id: "part-shell", definition_id: "shell", name: "下壳",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    Object.assign(project.features[0], { suppressed: true, status: "suppressed" });
    expect(() => parseProject(project)).toThrow("几何零件必须与当前生成零件实例一致");
    project.geometry!.parts = [];
    Object.assign(project.geometry!.exact, { solid_count: 0, volume_mm3: 0 });
    expect(parseProject(project).instances[0].instance_id).toBe("part-shell");
    Object.assign(project.features[0], { suppressed: false, status: "valid" });
    expect(() => parseProject(project)).toThrow("几何零件必须与当前生成零件实例一致");
  });
  it("excludes retained outputs of a suppressed split Boolean from expected geometry", () => {
    const project = projectFixture();
    project.features.push(featureSchema.parse({ ...project.features[0], feature_id: "split", type: "boolean",
      parameters: { operation: "split" }, depends_on: ["shell"], suppressed: true, status: "suppressed" }));
    project.part_definitions = [{ definition_id: "shell", name: "下壳", kind: "manufactured", source_part_id: "shell",
      source_feature_ids: ["shell"], import_id: null, source_node_id: null, source_has_geometry: false, manufacturing: null, datums: [] },
    { definition_id: "split-part", name: "分割输出", kind: "manufactured", source_part_id: "split-output",
      source_feature_ids: ["split"], import_id: null, source_node_id: null, source_has_geometry: false, manufacturing: null, datums: [] }];
    project.instances = [{ instance_id: "part-shell", definition_id: "shell", name: "下壳",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null },
    { instance_id: "part-split", definition_id: "split-part", name: "分割输出",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    expect(parseProject(project).instances).toHaveLength(2);
    Object.assign(project.features[1], { suppressed: false, status: "valid" });
    expect(() => parseProject(project)).toThrow("几何零件必须与当前生成零件实例一致");
  });
  it.each(["union", "cut", "intersect", "split"])("keeps consumed %s operands and expects their geometry only while Boolean is suppressed", (operation) => {
    const project = projectFixture(), originalPart = structuredClone(projectFixture().geometry!.parts[0]);
    project.features[0].type = "extrude";
    project.features[0].parameters = { sketch_id: "target-profile", length: 10, reverse: false };
    project.features.push(featureSchema.parse({ ...project.features[0], feature_id: "tool",
      parameters: { sketch_id: "tool-profile", length: 10, reverse: false } }),
    featureSchema.parse({ ...project.features[0], feature_id: "boolean", type: "boolean",
      parameters: { operation, target_feature_id: "shell", tool_feature_id: "tool" }, depends_on: ["shell", "tool"] }));
    project.sketches = ["target-profile", "tool-profile"].map((sketch_id) => sketchSchema.parse({ sketch_id, name: sketch_id,
      plane: "XY", origin: [0, 0, 0], entities: [{ entity_id: "circle", type: "circle", center: [0, 0], radius: 5,
        construction: false }], constraints: [], created_at: project.created_at, modified_at: project.created_at }));
    project.part_definitions = ["shell", "tool", ...(operation === "split" ? ["split-output"] : [])].map((source_part_id) => ({
      definition_id: source_part_id, name: source_part_id, kind: "manufactured", source_part_id,
      source_feature_ids: [source_part_id === "split-output" ? "boolean" : source_part_id], import_id: null,
      source_node_id: null, source_has_geometry: false, manufacturing: null, datums: [],
    }));
    project.instances = project.part_definitions.map((definition) => ({ instance_id: `part-${definition.definition_id}`,
      definition_id: definition.definition_id, name: definition.name, parent_instance_id: null,
      pose: { translation_mm: [3, 2, 1], rotation_xyzw: [0, 0, 0, 1] } }));
    if (operation === "split") Object.assign(project.geometry!.parts[0], { part_id: "part-split-output", feature_ids: ["boolean"] });
    project.geometry!.sketch_reports = project.sketches.map(sketchReportFixture);
    const active = parseProject(project);
    expect(active.instances).toEqual(project.instances);
    expect(active.part_definitions).toEqual(project.part_definitions);
    Object.assign(project.features[2], { suppressed: true, status: "suppressed" });
    expect(() => parseProject(project)).toThrow("几何零件必须与当前生成零件实例一致");
    project.geometry!.parts = [originalPart, { ...structuredClone(originalPart), part_id: "part-tool", feature_ids: ["tool"] }];
    Object.assign(project.geometry!.exact, { solid_count: 2, volume_mm3: 2000 });
    expect(parseProject(project).instances).toEqual(active.instances);
  });
  it("rejects assembly instances that do not match generated geometry", () => {
    const project = projectFixture();
    project.part_definitions = [{
      definition_id: "shell", name: "下壳", kind: "manufactured", source_part_id: "shell",
      source_feature_ids: ["shell"], import_id: null, source_node_id: null, source_has_geometry: false, manufacturing: null, datums: [],
    }];
    project.instances = [{ instance_id: "missing-part", definition_id: "shell", name: "下壳",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    expect(() => parseProject(project)).toThrow("几何零件必须与当前生成零件实例一致");
  });
  it("validates joint datum references, motion limits and explicit invalidation", () => {
    const project = projectFixture();
    project.template_id = "step_import";
    project.spec.product_category = "mechanical_assembly";
    project.spec.process = "unspecified";
    project.features = [];
    project.checks = [];
    project.geometry = null;
    project.step_imports = [{ import_id: "import-1", original_name: "assembly.step", file_name: "step-import-1.step",
      source_version: 1, size: 100, sha256: "a".repeat(64), source_units: [], assumed_unit: "MM", unit_assumed: true }];
    project.part_definitions = ["a", "b"].map((id) => ({
      definition_id: id, name: id, kind: "purchased" as const, source_part_id: null, source_feature_ids: [],
      import_id: "import-1", source_node_id: `node-${id}`, source_has_geometry: true, manufacturing: null,
      datums: [{ datum_id: `axis-${id}`, name: "Axis", kind: "axis" as const,
        pose: { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] },
        topology_source: null, status: "valid" as const, invalid_reason: null }],
    }));
    project.instances = ["a", "b"].map((id) => ({ instance_id: `instance-${id}`, definition_id: id, name: id,
      pose: { translation_mm: [0, 0, 0] as [number, number, number], rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number] },
      parent_instance_id: null }));
    project.joints = [{ joint_id: "hinge", name: "Hinge", kind: "revolute",
      parent_instance_id: "instance-a", child_instance_id: "instance-b", parent_datum_id: "axis-a", child_datum_id: "axis-b",
      limits: { lower: -90, upper: 90 }, drive: { mode: "position", value: 45 }, status: "valid", invalid_reason: null }];
    expect(parseProject(project).joints[0].status).toBe("valid");
    project.joints[0].parent_datum_id = "missing-axis";
    expect(() => parseProject(project)).toThrow("有效关节必须引用当前的实体实例与兼容基准");
    project.joints[0].status = "invalid";
    project.joints[0].invalid_reason = "基准已删除";
    expect(parseProject(project).joints[0].status).toBe("invalid");
    expect(jointSchema.safeParse({ ...project.joints[0], drive: { mode: "force", value: 1 } }).success).toBe(false);
    project.part_definitions[0].datums.push({ datum_id: "point-a", name: "Point", kind: "point",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, topology_source: null,
      status: "valid", invalid_reason: null });
    project.part_definitions[1].datums.push({ datum_id: "plane-b", name: "Plane", kind: "plane",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, topology_source: null,
      status: "valid", invalid_reason: null });
    project.mates = [{ mate_id: "point-plane", name: "Point on plane", kind: "coincident",
      parent_instance_id: "instance-a", child_instance_id: "instance-b", parent_datum_id: "point-a",
      child_datum_id: "plane-b", value: null, status: "valid", invalid_reason: null }];
    expect(parseProject(project).mates[0].kind).toBe("coincident");
    project.mates[0].parent_datum_id = "axis-a";
    expect(() => parseProject(project)).toThrow("有效配合必须引用当前实体实例上的兼容基准");
  });
  it("accepts imported assembly hierarchy and a feature bound to its physical definition", () => {
    const project = projectFixture();
    project.features = [{
      feature_id: "cut", name: "孔", type: "cut",
      parameters: { sketch_id: "profile", length: 10, reverse: false }, depends_on: [],
      target_definition_id: "part", suppressed: false, status: "valid", diagnostics: [],
      created_at: "2026-10-20T00:00:00Z", modified_at: "2026-10-20T00:00:00Z",
    }];
    project.spec.product_category = "mechanical_assembly";
    project.spec.process = "unspecified";
    project.step_imports = [{
      import_id: "import-1", original_name: "assembly.step", file_name: "step-import-1.step",
      source_version: 1, size: 100, sha256: "a".repeat(64), source_units: ["inch"],
      assumed_unit: "MM", unit_assumed: false,
    }];
    project.part_definitions = [
      { definition_id: "root", name: "Root", kind: "reference", source_part_id: null,
        source_feature_ids: [], import_id: "import-1", source_node_id: "n1", source_has_geometry: false, manufacturing: null, datums: [] },
      { definition_id: "part", name: "Part", kind: "purchased", source_part_id: null,
        source_feature_ids: [], import_id: "import-1", source_node_id: "n2", source_has_geometry: true, manufacturing: null, datums: [] },
    ];
    project.instances = [
      { instance_id: "root-instance", definition_id: "root", name: "Root",
        pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null },
      { instance_id: "part-instance", definition_id: "part", name: "Part",
        pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: "root-instance" },
    ];
    project.geometry!.parts = [{
      part_id: "part-instance", feature_ids: ["part-instance", "cut"], name: "Part", kind: "purchased",
      bbox: { min: [0, 0, 0], max: [10, 10, 10] }, volume_mm3: 900, solid_count: 1,
      mass_properties: null,
      topology_refs: [],
      mesh: { vertices: [0, 0, 0, 1, 0, 0, 0, 1, 0], triangles: [0, 1, 2],
        triangle_reference_indices: [], edge_segments: [], edge_reference_indices: [] },
    }];
    project.geometry!.exact.volume_mm3 = 900;
    project.geometry!.exact.solid_count = 1;
    project.geometry!.bounding_box = { min: [0, 0, 0], max: [10, 10, 10] };
    expect(parseProject(project).part_definitions[1].source_has_geometry).toBe(true);
    const source = { kind: "manufacturer", title: "CNC fixture", publisher: "test", revision: "R1",
      retrieved_on: "2026-10-20", url: "https://example.invalid/material", sha256: "a".repeat(64) } as const;
    const part = project.part_definitions[1];
    part.kind = "manufactured";
    const cncManufacturing = manufacturingSettingsSchema.parse({ process: "cnc", material: {
      material_id: "cnc-test", revision: "R1", family: "aluminum", grade: "6061-T6", condition: "T6",
      process: "cnc", data_scope: "bulk", density_g_cm3: 2.7, source,
    } });
    part.manufacturing = cncManufacturing;
    project.geometry!.part_cnc_exports = [{ design_version: 1, definition_id: "part",
      instance_id: "part-instance", file_name: "part-cnc-part-instance.step", size: 100,
      sha256: "a".repeat(64) }];
    expect(parseProject(project).geometry?.part_cnc_exports[0].instance_id).toBe("part-instance");
    project.geometry!.part_cnc_exports[0].design_version = 2;
    expect(() => parseProject(project)).toThrow("CNC 零件文件必须绑定当前制造实例与修订");
    project.geometry!.part_cnc_exports[0].design_version = 1;
    project.features[0] = {
      ...project.features[0], feature_id: "cnc-pocket", name: "腔槽", type: "pocket",
      parameters: { x: 1, y: 1, length: 4, width: 4, depth: 2, corner_radius: 1,
        tool_diameter: 2, tool_length: 3, min_wall_thickness: 1 }, target_definition_id: "part",
    };
    project.geometry!.parts[0].kind = "manufactured";
    project.geometry!.parts[0].feature_ids = ["part-instance", "cnc-pocket"];
    expect(parseProject(project).features[0].type).toBe("pocket");
    cncManufacturing.process = "fdm";
    cncManufacturing.material.process = "fdm";
    expect(() => parseProject(project)).toThrow("附加特征必须引用有实体的导入零件");

    const bendData = sheetMetalBendDataSchema.parse({
      material_grade: "SPCC", thickness_mm: 2, inside_radius_mm: 2, k_factor: 0.33,
      source_title: "Bend table", source_revision: "R1", source_url: "https://example.invalid/bends",
      retrieved_on: "2026-10-20",
    });
    part.manufacturing = manufacturingSettingsSchema.parse({ process: "sheet_metal", material: {
      ...cncManufacturing.material, material_id: "sheet-test", family: "steel", grade: "SPCC", condition: "cold rolled",
      process: "sheet_metal", data_scope: "bulk", density_g_cm3: 7.85,
    }, sheet_metal_bend_data: bendData });
    project.geometry!.part_cnc_exports = [];
    project.features = [
      { ...project.features[0], feature_id: "part-sheet-blank", name: "平板", type: "sheet_blank",
        parameters: { length: 100, width: 60, thickness: 2 }, depends_on: [], target_definition_id: "part" },
      { ...project.features[0], feature_id: "part-flange", name: "法兰", type: "flange",
        parameters: { side: "front", direction: "up", position: 4, length: 52, height: 15, inside_radius: 2, corner_relief: 4 },
        depends_on: ["part-sheet-blank"], target_definition_id: "part" },
    ];
    project.geometry!.parts[0].feature_ids = ["part-instance", "part-sheet-blank", "part-flange"];
    project.geometry!.part_sheet_exports = [{ design_version: 1, definition_id: "part", instance_id: "part-instance",
      flat_pattern: { design_version: 1, status: "available", reason: null,
        file_name: "part-sheet-part-instance.dxf", size: 100, sha256: "a".repeat(64), source: bendData,
        bend_allowances: [{ feature_id: "part-flange", angle_degrees: 90, inside_radius_mm: 2,
          thickness_mm: 2, k_factor: 0.33, allowance_mm: Math.PI / 2 * (2 + 0.33 * 2) }] } }];
    expect(parseProject(project).geometry?.part_sheet_exports[0].flat_pattern.status).toBe("available");
    project.geometry!.part_sheet_exports[0].design_version = 2;
    expect(() => parseProject(project)).toThrow("钣金零件输出必须绑定当前制造实例与修订");
  });
  it("rejects imported references and parents that do not resolve", () => {
    const project = projectFixture();
    project.step_imports = [{
      import_id: "import-1", original_name: "assembly.step", file_name: "step-import-1.step",
      source_version: 1, size: 100, sha256: "a".repeat(64), source_units: [],
      assumed_unit: "MM", unit_assumed: true,
    }];
    project.part_definitions = [{
      definition_id: "part", name: "Part", kind: "purchased", source_part_id: null,
      source_feature_ids: [], import_id: "missing-import", source_node_id: "n1", source_has_geometry: true, manufacturing: null, datums: [],
    }];
    project.instances = [{
      instance_id: "part-instance", definition_id: "part", name: "Part",
      pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: "missing-parent",
    }];
    expect(() => parseProject(project)).toThrow("零件定义引用了不存在的 STEP 源");
  });
});
describe("optimization boundary", () => {
  const run = () => ({
    run_id: "run",
    project_id: "project",
    design_version: 1,
    source_project_sha256: "a".repeat(64),
    input_sha256: "b".repeat(64),
    seed: 42,
    count: 2,
    algorithm: "random_sampling",
    variables: { length: [100, 200] },
    constraints: ["valid B-rep"],
    objective_definitions: { mass_g: "volume × density" },
    objective_weights: { mass: 0.6, cost: 0.15, space: 0.15, complexity: 0.1 },
    analysis_constraints: { budget_s: null },
    created_at: "2026-10-15T00:00:00Z",
    candidates: [
      {
        candidate_id: "candidate-1",
        parameters: { length: 150 },
        variable_values: { "shell.length": 150 },
        feasible: false,
        failures: ["clearance"],
        objectives: {},
        score: null,
        checks: [],
        analysis_results: {},
        geometry: null,
      },
    ],
  });
  it("retains failed candidates with empty objectives for inspection", () =>
    expect(optimizationSchema.parse(run()).candidates[0].feasible).toBe(false));
  it("rejects scoring infeasible candidates", () => {
    const value = run();
    expect(() =>
      optimizationSchema.parse({
        ...value,
        candidates: [{ ...value.candidates[0], score: 0.2 }],
      }),
    ).toThrow("不可行候选不能评分");
  });
  it("requires objective details for feasible candidates", () => {
    const value = run();
    expect(() =>
      optimizationSchema.parse({
        ...value,
        candidates: [{ ...value.candidates[0], feasible: true, score: 0.2 }],
      }),
    ).toThrow("可行候选缺少");
  });
  it("rejects candidate previews from another version", () => {
    const value = run();
    expect(() =>
      optimizationSchema.parse({
        ...value,
        design_version: 2,
        candidates: [
          { ...value.candidates[0], geometry: projectFixture().geometry },
        ],
      }),
    ).toThrow("候选几何或报告版本不同");
  });
  it("rejects a feasible candidate without its selected dynamics constraint result", () => {
    const value = run();
    expect(() => optimizationSchema.parse({
      ...value,
      analysis_constraints: { dynamics_run_id: "6a6e1446-7bc2-4a1a-90c8-57371f0a1a11", budget_s: 300 },
      candidates: [{ ...value.candidates[0], feasible: true, score: 0.2,
        objectives: { mass_g: 1, cost: 1, space_utilization: 0.5, complexity: 1 } }],
    })).toThrow("可行候选缺少通过的同版动力学约束");
  });
});
describe("feature rollback contract", () => {
  it("defaults to the end, rejects an unknown anchor and accepts a first-feature empty version", () => {
    const project = projectFixture();
    expect(project.rollback_before_feature_id).toBeNull();
    expect(() => parseProject({ ...project, rollback_before_feature_id: "missing" })).toThrow("回滚位置必须引用现有特征");
    Object.assign(project, { rollback_before_feature_id: "shell", geometry: null, checks: [] });
    expect(activeFeatures(parseProject(project))).toEqual([]);
    expect(project.features[0].suppressed).toBe(false);
  });
  it("evaluates only the unsuppressed prefix while retaining full history and ordinary sketches", () => {
    const project = projectionProject();
    project.features.push({ ...project.features[0], feature_id: "tail", depends_on: ["root"],
      parameters: { sketch_id: "target", length: 1 } });
    project.sketches.push(projectionSketch());
    project.rollback_before_feature_id = "tail";
    expect(activeFeatures(project).map((feature) => feature.feature_id)).toEqual(["root"]);
    expect([...evaluationSketchIds(project)]).toEqual(["source"]);
    expect(parseProject(project).features).toHaveLength(2);
    project.features[0].suppressed = true; project.features[0].status = "suppressed";
    expect(activeFeatures(project)).toEqual([]);
    expect([...evaluationSketchIds(project)]).toEqual(["source"]);
  });
  it("requires exact evaluated reports and rejects dormant reports copied from another position", () => {
    const project = projectionProject();
    expect(() => parseProject({ ...project, geometry: { ...project.geometry!, sketch_reports: [] } })).toThrow("草图求解报告必须完整匹配");
    expect(() => parseProject({ ...project, geometry: { ...project.geometry!, sketch_reports: [...project.geometry!.sketch_reports, ...project.geometry!.sketch_reports] } })).toThrow("草图求解报告必须完整匹配");
    project.features.push({ ...project.features[0], feature_id: "tail", depends_on: ["root"], parameters: { sketch_id: "target", length: 1 } });
    project.sketches.push(projectionSketch()); project.rollback_before_feature_id = "tail";
    project.geometry!.sketch_reports.push(sketchReportFixture(project.sketches[1]));
    expect(() => parseProject(project)).toThrow("草图求解报告必须完整匹配");
  });
  it("preserves a dormant Datum source until its consumer re-enters evaluation", () => {
    const project = projectionProject();
    project.current_version = 2; project.geometry!.design_version = 2;
    project.geometry!.parts[0].topology_refs[0].design_version = 2;
    project.checks.forEach((check) => { check.design_version = 2; });
    project.part_definitions[0].datums[0].topology_source = { kind: "face", part_id: "native-instance",
      reference_id: `brep_${"f".repeat(64)}`, fingerprint: "f".repeat(64), design_version: 1, topology_origin: null };
    project.features.push({ ...project.features[0], feature_id: "tail", type: "cut", status: "dirty", depends_on: ["root"],
      parameters: { sketch_id: "target", length: 1 } });
    project.sketches.push(projectionSketch()); project.rollback_before_feature_id = "tail";
    expect(parseProject(project).part_definitions[0].datums[0].topology_source?.design_version).toBe(1);
    project.rollback_before_feature_id = null; project.geometry!.sketch_reports.push(sketchReportFixture(project.sketches[1]));
    expect(() => parseProject(project)).toThrow("有效局部基准必须引用自身零件上的唯一当前");
  });
  it("retains dormant native definitions while imported geometry remains active", () => {
    const project = projectionProject(); project.rollback_before_feature_id = "root";
    expect([...inactiveDefinitionIds(project)]).toEqual(["native"]);
    expect(() => parseProject(project)).toThrow("几何零件必须与当前生成零件实例一致");
    project.part_definitions.push({ ...project.part_definitions[0], definition_id: "imported", source_part_id: null,
      source_feature_ids: [], source_has_geometry: true, import_id: "import", source_node_id: "node" });
    expect([...inactiveDefinitionIds(project)]).toEqual(["native"]);
  });
  it("retains dormant foreign Datum audit and rejects a mismatched or same-project origin", () => {
    const project = projectionProject(); Object.assign(project, { rollback_before_feature_id: "root", geometry: null, checks: [] });
    const datum = project.part_definitions[0].datums[0];
    datum.topology_source = { kind: "face", part_id: "native-instance", reference_id: `brep_${"f".repeat(64)}`,
      fingerprint: "f".repeat(64), design_version: 8, topology_origin: { project_id: "source-project", design_version: 8 } };
    expect(parseProject(project).part_definitions[0].datums[0].topology_source?.topology_origin?.project_id).toBe("source-project");
    expect(() => datumSchema.parse({ ...datum, topology_source: { ...datum.topology_source, topology_origin: { project_id: "source-project", design_version: 7 } } }))
      .toThrow("基准来源版本必须与导入来源审计一致");
    datum.topology_source.topology_origin!.project_id = project.id;
    expect(() => parseProject(project)).toThrow("导入基准来源不能声明当前项目为外部来源");
    datum.topology_source.topology_origin!.project_id = "source-project";
    project.rollback_before_feature_id = null; project.current_version = 8;
    expect(() => parseProject(project)).toThrow("有效局部基准必须引用自身零件上的唯一当前");
  });
  it("rejects a copied dormant feature bound even when the active part is current", () => {
    const project = projectionProject();
    project.features.push({ ...project.features[0], feature_id: "tail", depends_on: ["root"] }); project.rollback_before_feature_id = "tail";
    project.geometry!.feature_bounds = [{ feature_id: "tail", part_id: "native-instance", bbox: project.geometry!.parts[0].bbox }];
    expect(() => parseProject(project)).toThrow("特征范围不能包含未参与本版构建的特征");
  });
});
describe("design version comparison", () => {
  it("compares the rollback anchor without changing authored feature values", () => {
    const before = projectFixture(), after = structuredClone(before); after.rollback_before_feature_id = "shell";
    expect(compareProjects(before, after)).toEqual([{ path: "回滚位置", before: "null", after: "shell" }]);
  });
  it("reports history order independently of unchanged feature values", () => {
    const before = projectFixture();
    before.features.push({ ...before.features[0], feature_id: "detail" });
    const after = structuredClone(before); after.features.reverse();
    expect(compareProjects(before, after)).toEqual([{ path: "特征顺序", before: '["shell","detail"]', after: '["detail","shell"]' }]);
  });
  it("compares parameter values while ignoring recompute metadata", () => {
    const before = projectFixture(),
      after = projectFixture();
    after.current_version = 2;
    after.features[0].modified_at = "2026-10-15T01:00:00Z";
    after.features[0].parameters.wall_thickness = 2.4;
    expect(compareProjects(before, after)).toEqual([
      {
        path: "特征.shell.parameters.wall_thickness",
        before: "2",
        after: "2.4",
      },
    ]);
  });
  it("detects deleted features and changed spec constraints", () => {
    const before = projectFixture(),
      after = projectFixture();
    after.features = [];
    after.spec.min_clearance = 2;
    const result = compareProjects(before, after);
    expect(result.map((r) => r.path)).toEqual([
      "需求.min_clearance",
      "特征.shell",
      "特征顺序",
    ]);
    expect(result[1].after).toBe("—");
  });
  it("compares all editable design inputs by ID and ignores derived or version metadata", () => {
    const before = projectFixture(), after = projectFixture();
    after.current_version = 2;
    after.name = "装配项目";
    after.design_brief!.request_text = "增加连接轴";
    after.rule_set.material = "铝合金";
    after.sketches = [{ sketch_id: "profile", name: "轮廓", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
      entities: [], constraints: [], created_at: "2026-10-15T00:00:00Z", modified_at: "2026-10-15T01:00:00Z" }];
    after.part_definitions = [{ definition_id: "generated", name: "支架", kind: "manufactured",
      source_part_id: "bracket", source_feature_ids: ["bracket"], import_id: null, source_node_id: null,
      source_has_geometry: false, manufacturing: null, datums: [] }];
    after.instances = [{ instance_id: "instance", definition_id: "generated", name: "支架实例",
      pose: { translation_mm: [1, 2, 3], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
    after.joints = [{ joint_id: "hinge", name: "转轴", kind: "revolute", parent_instance_id: "instance",
      child_instance_id: "instance-2", parent_datum_id: "axis-a", child_datum_id: "axis-b", limits: null,
      drive: null, status: "invalid", invalid_reason: "实例已删除" }];
    after.step_imports = [{ import_id: "step", original_name: "assembly.step", file_name: "step-step.step",
      source_version: 1, size: 1, sha256: "a".repeat(64), source_units: [], assumed_unit: "MM", unit_assumed: true }];
    after.drawing_annotations = [{ annotation_id: "tolerance", feature_id: "shell", parameter: "wall_thickness",
      kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "用户" }];
    after.locked_parameters = ["shell.wall_thickness"];
    after.features[0].modified_at = "2026-10-15T02:00:00Z";
    after.features[0].suppressed = true;
    after.features[0].status = "suppressed";
    after.geometry!.exact.volume_mm3 = 2000;
    after.checks[0].message = "重算检查";
    after.history.push({ version: 2 });

    const paths = compareProjects(before, after).map((item) => item.path);
    for (const path of ["项目.name", "需求说明.request_text", "制造规则.material", "草图.profile",
      "零件定义.generated", "实例.instance", "关节.hinge", "STEP来源.step", "图纸标注.tolerance", "参数锁", "特征.shell.suppressed"])
      expect(paths).toContain(path);
    expect(paths).not.toContain("current_version");
    expect(paths).not.toContain("geometry");
    expect(paths).not.toContain("checks");
    expect(paths).not.toContain("history");
    expect(paths.some((path) => path.endsWith("modified_at"))).toBe(false);
  });
});
