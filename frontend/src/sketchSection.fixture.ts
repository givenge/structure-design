import { parseProject, sketchSchema, type Sketch, type SketchPreview, type CircleSectionRequest } from "./schema";
import { curveProjectionProject, curveProjectionSketch, curveProjectionPreview } from "./sketchCurveProjection.fixture";
import { projectionRequest, projectionSource } from "./sketchProjection.fixture";

export const sectionRequest: CircleSectionRequest = { ...projectionRequest, definition_id: "native",
  entity_id: "section-circle", constraint_id: "section" };
export const sectionSource = { definition_id: "native", part_id: projectionSource.part_id,
  source_feature_id: "root", source_feature_created_at: projectionSource.source_feature_created_at,
  source_face_key: projectionSource.source_key, component_source_key: `topo_${"f".repeat(64)}`,
  endpoint_source_keys: [] as [], reference_id: sectionRequest.reference_id, fingerprint: sectionRequest.fingerprint,
  design_version: 1, topology_origin: null };
export function sectionSketch(): Sketch {
  const sketch = curveProjectionSketch("circle");
  sketch.entities = [{ entity_id: sectionRequest.entity_id, type: "circle", center: [0, 0], radius: 10, construction: true }];
  sketch.constraints = [{ constraint_id: sectionRequest.constraint_id, kind: "model_section", entity_ids: [sectionRequest.entity_id],
    value: null, positions: null, pattern: null, driving: true, section_source: sectionSource }];
  return sketchSchema.parse(sketch);
}
export function sectionProject(linked = false) {
  const project = curveProjectionProject("circle");
  project.features[0].parameters.length = 4;
  project.part_definitions[0].datums[0].pose.translation_mm = [0, 0, 2];
  const face = project.geometry!.parts[0].topology_refs[0];
  face.kind = "face"; face.geometry_type = "CYLINDER"; face.area_mm2 = 80 * Math.PI; face.length_mm = null; face.derived_points = [];
  if (linked) { project.sketches.push(sectionSketch()); project.geometry!.sketch_reports.push(sectionPreview().report); }
  return parseProject(project);
}
export function sectionPreview(sketch = sectionSketch()): SketchPreview {
  const preview = curveProjectionPreview(sketch);
  preview.report.plane_frame!.origin_mm = [0, 0, 2];
  preview.report.status = "fully_constrained"; preview.report.degrees_of_freedom = 0;
  return preview;
}
