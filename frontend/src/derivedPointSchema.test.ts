import { describe, expect, it } from "vitest";
import { brepReferenceSchema, datumSchema, drawingAnnotationSchema, parseProject, type BrepReference } from "./schema";
import { projectFixture } from "./schema.fixture";

function derivedProject(role: "endpoint" | "center" = "endpoint") {
  const project = projectFixture(), part = project.geometry!.parts[0];
  const reference: BrepReference = { reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64),
    design_version: 1, kind: "edge", geometry_type: role === "center" ? "CIRCLE" : "LINE",
    point_mm: [15, 15, 5], length_mm: 10, selectable: true,
    source_keys: [`topo_${"c".repeat(64)}`], source_status: "unique",
    derived_points: [{ point_role: role, point_mm: [20, 15, 5],
      endpoint_source_key: role === "endpoint" ? `topo_${"d".repeat(64)}` : null, source_status: "unique" }] };
  part.topology_refs = [reference];
  project.part_definitions = [{ definition_id: "body", name: "零件", kind: "manufactured",
    source_part_id: "shell", source_feature_ids: ["shell"], import_id: null, source_node_id: null,
    source_has_geometry: false, manufacturing: null, datums: [{ datum_id: "derived", name: "派生点", kind: "point",
      pose: { translation_mm: [21, 17, 8], rotation_xyzw: [0, 0, Math.SQRT1_2, Math.SQRT1_2] },
      topology_source: { kind: "edge", part_id: part.part_id, reference_id: reference.reference_id,
        fingerprint: reference.fingerprint, design_version: 1, topology_origin: null, source_key: reference.source_keys![0],
        point_role: role, endpoint_source_key: reference.derived_points[0].endpoint_source_key,
        source_point_mm: [20, 15, 5] }, status: "valid", invalid_reason: null }] }];
  project.instances = [{ instance_id: part.part_id, definition_id: "body", name: "零件实例",
    pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
  project.drawing_annotations = [{ annotation_id: "derived-position", brep_part_id: part.part_id,
    brep_reference_id: reference.reference_id, brep_design_version: 1, brep_source_key: reference.source_keys![0],
    brep_point_role: role, brep_endpoint_source_key: reference.derived_points[0].endpoint_source_key,
    kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "明确给定位置公差" }];
  return project;
}

describe("derived endpoint and circle-center reference contract", () => {
  it.each(["endpoint", "center"] as const)("retains the %s source and user offset and rotation", (role) => {
    const project = parseProject(derivedProject(role)), datum = project.part_definitions[0].datums[0];
    expect(datum.topology_source?.kind).toBe("edge");
    expect(datum.topology_source?.point_role).toBe(role);
    expect(datum.pose.translation_mm).toEqual([21, 17, 8]);
    expect(datum.pose.rotation_xyzw).toEqual([0, 0, Math.SQRT1_2, Math.SQRT1_2]);
    expect(project.drawing_annotations[0].brep_point_role).toBe(role);
    expect(project.geometry!.parts[0].topology_refs[0].kind).toBe("edge");
  });

  it("defaults old face, edge and vertex records to no derived points", () => {
    const reference = derivedProject().geometry!.parts[0].topology_refs[0];
    const { derived_points: ignored, ...plain } = reference;
    expect(ignored).toHaveLength(1);
    expect(brepReferenceSchema.parse(plain).derived_points).toEqual([]);
  });

  it("accepts serialized omitted null keys for circle centers and unknown endpoints, never unique endpoints", () => {
    const reference = derivedProject("center").geometry!.parts[0].topology_refs[0];
    const { endpoint_source_key: ignored, ...center } = reference.derived_points[0];
    expect(ignored).toBeNull();
    expect(brepReferenceSchema.parse({ ...reference, derived_points: [center] }).derived_points[0].endpoint_source_key).toBeNull();
    const endpoint = { ...center, point_role: "endpoint", source_status: "untracked" };
    expect(brepReferenceSchema.parse({ ...reference, derived_points: [endpoint, endpoint] }).derived_points).toHaveLength(2);
    expect(() => brepReferenceSchema.parse({ ...reference, derived_points: [{ ...endpoint, source_status: "unique" }] })).toThrow("端点来源");
  });

  it("rejects non-edge points, non-circular centers and duplicated endpoint identities", () => {
    const reference = derivedProject("center").geometry!.parts[0].topology_refs[0];
    expect(() => brepReferenceSchema.parse({ ...reference, kind: "vertex", geometry_type: "VERTEX", length_mm: null })).toThrow("真实边几何");
    expect(() => brepReferenceSchema.parse({ ...reference, geometry_type: "ELLIPSE" })).toThrow("真实边几何");
    const edge = derivedProject().geometry!.parts[0].topology_refs[0];
    expect(() => brepReferenceSchema.parse({ ...edge, derived_points: [edge.derived_points[0], edge.derived_points[0]] })).toThrow("来源不重复");
  });

  it("requires an endpoint identity and disallows an endpoint identity on a center", () => {
    const project = derivedProject(), datum = project.part_definitions[0].datums[0], annotation = project.drawing_annotations[0];
    expect(() => datumSchema.parse({ ...datum, topology_source: { ...datum.topology_source!, endpoint_source_key: null } })).toThrow("端点来源");
    expect(() => drawingAnnotationSchema.parse({ ...annotation, brep_endpoint_source_key: null })).toThrow("端点来源");
    expect(() => drawingAnnotationSchema.parse({ ...annotation, brep_point_role: "center" })).toThrow("端点来源");
    expect(() => datumSchema.parse({ ...datum, kind: "plane" })).toThrow("分别绑定");
  });

  it("retains two unknown or ambiguous endpoints without claiming a unique identity", () => {
    const reference = derivedProject().geometry!.parts[0].topology_refs[0];
    for (const status of ["untracked", "ambiguous"] as const) {
      const first = { ...reference.derived_points[0], source_status: status, endpoint_source_key: null };
      expect(brepReferenceSchema.parse({ ...reference, derived_points: [first, { ...first, point_mm: [10, 15, 5] }] }).derived_points).toHaveLength(2);
    }
    const ambiguous = { ...reference.derived_points[0], source_status: "ambiguous" };
    expect(brepReferenceSchema.parse({ ...reference, derived_points: [ambiguous, { ...ambiguous, point_mm: [10, 15, 5] }] }).derived_points).toHaveLength(2);
  });

  it("enforces two endpoints and one center without requiring unavailable endpoint identities", () => {
    const reference = derivedProject("center").geometry!.parts[0].topology_refs[0];
    const endpoint = { point_role: "endpoint", point_mm: [10, 15, 5], endpoint_source_key: null, source_status: "untracked" };
    expect(brepReferenceSchema.parse({ ...reference, derived_points: [endpoint, endpoint, reference.derived_points[0]] }).derived_points).toHaveLength(3);
    expect(() => brepReferenceSchema.parse({ ...reference, derived_points: [endpoint, endpoint, endpoint] })).toThrow("真实边几何");
    expect(() => brepReferenceSchema.parse({ ...reference, derived_points: [reference.derived_points[0], reference.derived_points[0]] })).toThrow("真实边几何");
    expect(() => brepReferenceSchema.parse({ ...reference, derived_points: [{ ...endpoint, source_status: "unique" }] })).toThrow("端点来源");
  });

  it("rejects selectors on a feature annotation or a non-edge datum source", () => {
    const project = derivedProject(), datum = project.part_definitions[0].datums[0], annotation = project.drawing_annotations[0];
    expect(() => datumSchema.parse({ ...datum, topology_source: { ...datum.topology_source!, kind: "vertex" } })).toThrow("边角色");
    expect(() => datumSchema.parse({ ...datum, topology_source: { ...datum.topology_source!, source_plane: { normal: [0, 0, 1], offset_mm: 0 } } })).toThrow("局部参考几何");
    expect(() => drawingAnnotationSchema.parse({ ...annotation, brep_part_id: null, brep_reference_id: null, brep_design_version: null,
      brep_source_key: null, feature_id: "shell", parameter: "length" })).toThrow("B-rep 线性位置标注");
    expect(() => drawingAnnotationSchema.parse({ ...annotation, brep_point_role: null })).toThrow("端点来源");
  });

  it.each(["stale", "foreign", "missing", "ambiguous", "wrong_endpoint", "missing_parent_key"])(
    "rejects a valid datum with a %s source", (change) => {
      const project = derivedProject(), source = project.part_definitions[0].datums[0].topology_source!;
      const reference = project.geometry!.parts[0].topology_refs[0];
      if (change === "stale") source.design_version = 2;
      if (change === "foreign") source.part_id = "foreign";
      if (change === "missing") reference.derived_points = [];
      if (change === "ambiguous") reference.derived_points[0].source_status = "ambiguous";
      if (change === "wrong_endpoint") source.endpoint_source_key = `topo_${"e".repeat(64)}`;
      if (change === "missing_parent_key") source.source_key = null;
      project.drawing_annotations = [];
      expect(() => parseProject(project)).toThrow("有效局部基准");
      project.part_definitions[0].datums[0].status = "invalid";
      project.part_definitions[0].datums[0].invalid_reason = "来源已消失";
      expect(parseProject(project).part_definitions[0].datums[0].status).toBe("invalid");
    });

  it("allows distinct endpoint annotations on the same edge but rejects duplicate selectors", () => {
    const project = derivedProject(), reference = project.geometry!.parts[0].topology_refs[0];
    reference.derived_points.push({ ...reference.derived_points[0], point_mm: [10, 15, 5], endpoint_source_key: `topo_${"e".repeat(64)}` });
    project.drawing_annotations.push({ ...project.drawing_annotations[0], annotation_id: "second-endpoint",
      brep_endpoint_source_key: reference.derived_points[1].endpoint_source_key });
    expect(parseProject(project).drawing_annotations).toHaveLength(2);
    project.drawing_annotations[1].brep_endpoint_source_key = reference.derived_points[0].endpoint_source_key;
    expect(() => parseProject(project)).toThrow("标识重复");
  });

  it("requires a current unique point and parent edge for a linear annotation while retaining old indexes", () => {
    const project = derivedProject(), reference = project.geometry!.parts[0].topology_refs[0];
    project.part_definitions[0].datums = [];
    project.drawing_annotations[0].kind = "angular";
    expect(() => parseProject(project)).toThrow("线性位置标注");
    project.drawing_annotations[0].kind = "linear";
    reference.derived_points[0].source_status = "ambiguous";
    expect(() => parseProject(project)).toThrow("引用不存在");
    reference.derived_points[0].source_status = "unique";
    reference.source_status = "ambiguous";
    expect(() => parseProject(project)).toThrow("引用不存在");
    project.current_version = 2; project.geometry = null; project.checks = [];
    expect(parseProject(project).drawing_annotations[0].brep_design_version).toBe(1);
  });
});
