import { partDefinitionSchema, partInstanceSchema, parseProject, sketchSchema, type Sketch, type SketchProjectionRequest } from "./schema";
import { projectFixture, sketchReportFixture } from "./schema.fixture";

export const projectionRequest: SketchProjectionRequest = {
  source_feature_id: "root", part_id: "native-instance", reference_id: `brep_${"a".repeat(64)}`,
  fingerprint: "b".repeat(64), design_version: 1, entity_id: "projected", constraint_id: "projection",
};
export const projectionSource = {
  definition_id: "native", part_id: projectionRequest.part_id, source_feature_id: "root",
  source_feature_created_at: "2026-10-15T00:00:00Z", source_key: `topo_${"c".repeat(64)}`,
  endpoint_source_keys: [`topo_${"d".repeat(64)}`, `topo_${"e".repeat(64)}`] as [string, string],
  reference_id: projectionRequest.reference_id, fingerprint: projectionRequest.fingerprint,
  design_version: 1, topology_origin: null,
};
export function projectionSketch(): Sketch {
  return sketchSchema.parse({ sketch_id: "target", name: "投影草图", plane: "XY", origin: [0, 0, 0],
    datum_definition_id: "native", datum_id: "plane", created_at: "2026-11-07T00:00:00Z", modified_at: "2026-11-07T00:00:00Z",
    entities: [{ entity_id: "projected", type: "line", start: [0, 0], end: [10, 0], construction: true },
      { entity_id: "free", type: "line", start: [10, 0], end: [10, 8], construction: true }],
    constraints: [{ constraint_id: "projection", kind: "model_projection", entity_ids: ["projected"],
      value: null, positions: null, pattern: null, driving: true, projection_source: projectionSource }],
  });
}
export function projectionProject() {
  const project = projectFixture();
  project.features = [{ ...project.features[0], feature_id: "root", type: "extrude", target_definition_id: null,
    parameters: { sketch_id: "source", length: 5, reverse: false } }];
  project.part_definitions = [partDefinitionSchema.parse({ definition_id: "native", name: "原生零件", kind: "manufactured",
    source_part_id: "root", source_feature_ids: ["root"], datums: [{ datum_id: "plane", name: "平面", kind: "plane" }] })];
  project.instances = [partInstanceSchema.parse({ instance_id: "native-instance", definition_id: "native", name: "原生实例" })];
  const corners = [[0, 0], [10, 0], [10, 8], [0, 8]] as [number, number][];
  project.sketches = [sketchSchema.parse({ sketch_id: "source", name: "来源截面", plane: "XY", origin: [0, 0, 0],
    entities: corners.map((start, index) => ({ entity_id: `side_${index}`, type: "line", start, end: corners[(index + 1) % 4], construction: false })),
    constraints: [], created_at: projectionSource.source_feature_created_at, modified_at: projectionSource.source_feature_created_at })];
  const part = project.geometry!.parts[0];
  part.part_id = "native-instance"; part.feature_ids = ["root"]; part.local_bbox = structuredClone(part.bbox);
  part.topology_refs = [{ reference_id: projectionSource.reference_id, fingerprint: projectionSource.fingerprint,
    design_version: 1, kind: "edge", geometry_type: "LINE", point_mm: [5, 0, 5], length_mm: 10,
    selectable: true, source_status: "unique", source_keys: [projectionSource.source_key], derived_points:
      projectionSource.endpoint_source_keys.map((endpoint_source_key, index) => ({ point_role: "endpoint" as const,
        point_mm: [index * 10, 0, 5] as [number, number, number], endpoint_source_key, source_status: "unique" as const })) }];
  project.geometry!.recomputed_feature_ids = ["root"];
  project.geometry!.sketch_reports = project.sketches.map(sketchReportFixture);
  project.checks.forEach((check) => { check.feature_ids = ["root"]; });
  return parseProject(project);
}
