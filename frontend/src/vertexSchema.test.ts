import { describe, expect, it } from "vitest";
import { brepReferenceSchema, datumSchema, parseProject } from "./schema";
import { projectFixture } from "./schema.fixture";

function vertexProject() {
  const project = projectFixture(), part = project.geometry!.parts[0];
  const reference = { reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64), design_version: 1,
    kind: "vertex" as const, geometry_type: "VERTEX", point_mm: [20, 15, 5] as [number, number, number],
    normal: null, area_mm2: null, length_mm: null, derived_points: [], selectable: true,
    source_status: "unique" as const, source_keys: [`topo_${"c".repeat(64)}`] };
  part.topology_refs = [reference];
  project.part_definitions = [{ definition_id: "body", name: "零件", kind: "manufactured",
    source_part_id: "shell", source_feature_ids: ["shell"], import_id: null, source_node_id: null,
    source_has_geometry: false, manufacturing: null, datums: [{ datum_id: "corner", name: "角点", kind: "point",
      pose: { translation_mm: [21, 17, 8], rotation_xyzw: [0, 0, Math.SQRT1_2, Math.SQRT1_2] },
      topology_source: { kind: "vertex", part_id: part.part_id, reference_id: reference.reference_id,
        fingerprint: reference.fingerprint, design_version: 1, topology_origin: null, source_key: reference.source_keys[0], source_point_mm: reference.point_mm },
      status: "valid", invalid_reason: null }] }];
  project.instances = [{ instance_id: part.part_id, definition_id: "body", name: "零件实例",
    pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
  return project;
}

describe("public vertex and associated point contract", () => {
  it("retains a same-version point source and the user offset and rotation", () => {
    const datum = parseProject(vertexProject()).part_definitions[0].datums[0];
    expect(datum.topology_source?.kind).toBe("vertex");
    expect(datum.topology_source?.source_point_mm).toEqual([20, 15, 5]);
    expect(datum.pose.translation_mm).toEqual([21, 17, 8]);
    expect(datum.pose.rotation_xyzw).toEqual([0, 0, Math.SQRT1_2, Math.SQRT1_2]);
  });

  it.each([{ normal: [0, 0, 1] }, { area_mm2: 1 }, { length_mm: 1 }, { geometry_type: "POINT" }])(
    "rejects a vertex carrying non-vertex geometry %j", (change) => {
      expect(() => brepReferenceSchema.parse({ ...vertexProject().geometry!.parts[0].topology_refs[0], ...change }))
        .toThrow("顶点引用只包含精确位置");
    });

  it("requires a point to use a vertex and a plane to use a face", () => {
    const point = vertexProject().part_definitions[0].datums[0];
    expect(() => datumSchema.parse({ ...point, kind: "plane" })).toThrow("分别绑定");
    expect(() => datumSchema.parse({ ...point, topology_source: { ...point.topology_source!, kind: "face", source_point_mm: null } }))
      .toThrow("分别绑定");
    expect(() => datumSchema.parse({ ...point, topology_source: { ...point.topology_source!, source_plane: { normal: [0, 0, 1], offset_mm: 0 } } }))
      .toThrow("局部参考几何不一致");
  });

  it("rejects a stale, foreign, missing or ambiguous source for a valid point", () => {
    const project = vertexProject(), datum = project.part_definitions[0].datums[0];
    datum.topology_source!.design_version = 2;
    expect(() => parseProject(project)).toThrow("有效局部基准");
    datum.topology_source!.design_version = 1;
    datum.topology_source!.part_id = "foreign";
    expect(() => parseProject(project)).toThrow("有效局部基准");
    datum.topology_source!.part_id = project.geometry!.parts[0].part_id;
    project.geometry!.parts[0].topology_refs[0].source_status = "ambiguous";
    expect(() => parseProject(project)).toThrow("有效局部基准");
    project.geometry!.parts[0].topology_refs = [];
    expect(() => parseProject(project)).toThrow("有效局部基准");
    datum.status = "invalid"; datum.invalid_reason = "原作者已被圆角消耗";
    expect(parseProject(project).part_definitions[0].datums[0].status).toBe("invalid");
  });

  it("only permits linear position annotations on a current vertex", () => {
    const project = vertexProject(), reference = project.geometry!.parts[0].topology_refs[0];
    project.drawing_annotations = [{ annotation_id: "corner-position", brep_part_id: project.instances[0].instance_id,
      brep_reference_id: reference.reference_id, brep_design_version: 1, brep_source_key: reference.source_keys![0],
      kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "角点位置" }];
    expect(parseProject(project).drawing_annotations[0].kind).toBe("linear");
    project.drawing_annotations[0].kind = "angular";
    expect(() => parseProject(project)).toThrow();
  });
});
