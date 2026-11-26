import { parseProject, sketchSchema, type Sketch, type SketchPreview } from "./schema";
import { projectionProject, projectionSketch } from "./sketchProjection.fixture";
import { sketchReportFixture } from "./schema.fixture";

export type ProjectedCurveKind = "circle" | "arc";
export function curveProjectionSketch(kind: ProjectedCurveKind): Sketch {
  const source = projectionSketch();
  source.entities[0] = kind === "circle" ? { entity_id: "projected", type: "circle", center: [0, 0], radius: 10, construction: true }
    : { entity_id: "projected", type: "arc", start: [10, 0], through: [0, 10], end: [-10, 0],
      support_circle: { center_mm: [0, 0], radius_mm: 10 }, construction: true };
  if (kind === "circle") source.constraints[0].projection_source!.endpoint_source_keys = [];
  return sketchSchema.parse(source);
}
export function curveProjectionProject(kind: ProjectedCurveKind) {
  const project = projectionProject(), projected = curveProjectionSketch(kind).entities[0];
  if (projected.type !== "circle" && projected.type !== "arc") throw new Error("Expected a circular projection fixture");
  const profile = project.sketches[0];
  profile.entities = [{ ...projected, entity_id: "source_curve", construction: false }];
  if (projected.type === "arc") profile.entities.push({ entity_id: "source_chord", type: "line",
    start: projected.end, end: projected.start, construction: false });
  const reference = project.geometry!.parts[0].topology_refs[0];
  reference.geometry_type = "CIRCLE"; reference.point_mm = [0, 0, 5]; reference.length_mm = (kind === "circle" ? 2 : 1) * Math.PI * 10;
  reference.derived_points = [...(kind === "arc" ? reference.derived_points : []),
    { point_role: "center", point_mm: [0, 0, 5], endpoint_source_key: null, source_status: "unique" }];
  project.geometry!.sketch_reports = project.sketches.map(sketchReportFixture);
  return parseProject(project);
}
export function curveProjectionPreview(source: Sketch): SketchPreview {
  return { source_version: 1, sketch: source, entities: source.entities, report: { sketch_id: source.sketch_id, plane: source.plane,
    origin: source.origin, datum_definition_id: source.datum_definition_id, datum_id: source.datum_id,
    plane_frame: { origin_mm: [0, 0, 0], x_dir: [1, 0, 0], normal: [0, 0, 1] }, status: "underconstrained",
    degrees_of_freedom: 4, redundant_constraints: 0, entity_count: source.entities.length, constraint_count: source.constraints.length,
    wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] } };
}
