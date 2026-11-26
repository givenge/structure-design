import { parseProject, sketchSchema, type EllipseSectionRequest, type EllipseSectionSource, type Sketch } from "./schema";
import { sectionPreview, sectionProject, sectionRequest, sectionSketch, sectionSource } from "./sketchSection.fixture";
import { topologySourceKey } from "./topology";

export const ellipseSectionRequest: EllipseSectionRequest = { ...sectionRequest, curve_type: "ellipse",
  entity_id: "section-ellipse", constraint_id: "ellipse-section" };
export const ellipseSectionDraft = (): Sketch => ({ ...sectionSketch(), entities: [], constraints: [] });

export async function ellipseSectionSketch(createdAt?: string): Promise<Sketch> {
  const sketch = sectionSketch();
  if (createdAt) sketch.created_at = sketch.modified_at = createdAt;
  const source: EllipseSectionSource = { ...structuredClone(sectionSource), curve_type: "ellipse",
    component_source_key: await topologySourceKey("section", ellipseSectionRequest.constraint_id, "ellipse",
      sectionSource.definition_id, sectionSource.source_feature_id, sectionSource.source_feature_created_at,
      sectionSource.source_face_key, "effective_sketch_plane", sketch.datum_definition_id, sketch.datum_id,
      sketch.sketch_id, sketch.created_at) };
  sketch.entities = [{ entity_id: ellipseSectionRequest.entity_id, type: "ellipse", center: [0, 0],
    major_radius: 10 / Math.cos(Math.PI / 9), minor_radius: 10, rotation_degrees: 90, construction: true }];
  sketch.constraints = [{ constraint_id: ellipseSectionRequest.constraint_id, kind: "model_section",
    entity_ids: [ellipseSectionRequest.entity_id], driving: true, value: null, positions: null, pattern: null,
    section_source: source }];
  return sketchSchema.parse(sketch);
}

export function ellipseSectionProject(linked?: Sketch) {
  const project = sectionProject();
  project.features[0].parameters.length = 8;
  const datum = project.part_definitions[0].datums[0];
  datum.pose.translation_mm = [0, 0, 4];
  datum.pose.rotation_xyzw = [Math.sin(Math.PI / 18), 0, 0, Math.cos(Math.PI / 18)];
  if (linked) { project.sketches.push(structuredClone(linked)); project.geometry!.sketch_reports.push(ellipseSectionPreview(linked).report); }
  return parseProject(project);
}

export function ellipseSectionPreview(sketch: Sketch) {
  const preview = sectionPreview(structuredClone(sketch));
  preview.entities = structuredClone(preview.entities);
  preview.report.plane_frame!.origin_mm = [0, 0, 4];
  preview.report.plane_frame!.normal = [0, -Math.sin(Math.PI / 9), Math.cos(Math.PI / 9)];
  return preview;
}
