import { parseProject, sketchSchema, type LoopSectionRequest, type LoopSectionSource, type Sketch } from "./schema";
import { projectionProject } from "./sketchProjection.fixture";
import { sectionPreview, sectionSketch } from "./sketchSection.fixture";

// Python hashlib reference values for the authored native roles and Section creation context.
const faces = ["2bb928fa0db3916e699ff13f9925dc7057863dce8f48d8cde2552c8f8ce7746c", "200bfb7db5bc69e60cafdea12d10e4904493e80842feac4bd87ef5d566fcfe46",
  "b1f2a27b0e695154178770c06d1bdecf5d5ba20540fccc3a5ccc8e3c889d7970", "21e5a88f56624edbd33bfe41ff7843f253f7879a7f39ea452856ff34729982f6"].map((key) => `topo_${key}`);
const edges = ["ecbba6ae83860a630449fab8590d4aee1804d78498a7fed0e64115e0d7423cce", "7b021f16f3f940abcbf2727842dd9eb0181d5c37de5a5c2d63ce2ae8347d9bca",
  "16d8aec805fe36e8aad18f7222332fbd27c90bc37e4178ade9e19ef5bec31770", "b65b44d0768427e01b6584198c2e75d0176f1874f78c2caf615c5e427aa56417"].map((key) => `topo_${key}`);
const vertices = ["4dfe708f61d25909a9c6cbeee26eb60b65ae3992dbe601ab09f0e17872bf6c95", "4d48467d61717311bb6f5b473f2cb691b32ba6ae14ca25810a569a4590491f8a",
  "96b86182e68382665d1bd34bd2535688b3bed376b07550e0cd6a0bd61292ecda", "9cf648bf138a49be5c1aa03eb6fbcee0a64d981af1dead418214a347443e7526"].map((key) => `topo_${key}`);
const corners: [number, number][] = [[0, 0], [10, 0], [10, 8], [0, 8]];
export const lineSectionSource: LoopSectionSource = {
  definition_id: "native", part_id: "native-instance", source_feature_id: "root", source_feature_created_at: "2026-10-15T00:00:00Z",
  design_version: 1, topology_origin: null,
  components: faces.map((source_face_key, index) => ({ entity_id: `section-${index}`, source_face_key, component_source_key: edges[index],
    endpoint_source_keys: [vertices[index], vertices[(index + 1) % 4]].sort() as [string, string],
    reference_id: `brep_${String(index + 5).repeat(64)}`, fingerprint: String(index + 5).repeat(64) }))
    .sort((a, b) => a.source_face_key.localeCompare(b.source_face_key)),
  endpoints: vertices.map((endpoint_source_key, index) => ({ endpoint_source_key, source_axial_edge_key: `topo_${String(index + 1).repeat(64)}` }))
    .sort((a, b) => a.endpoint_source_key.localeCompare(b.endpoint_source_key)),
};
export const lineSectionRequest: LoopSectionRequest = { definition_id: "native", source_feature_id: "root", part_id: "native-instance", design_version: 1,
  constraint_id: "section-loop", face_references: lineSectionSource.components.map(({ entity_id, reference_id, fingerprint }) => ({ entity_id, reference_id, fingerprint })) };
export function lineSectionSketch(): Sketch {
  const sketch = sectionSketch();
  sketch.entities = lineSectionSource.components.map((component) => ({ entity_id: component.entity_id, type: "line", construction: true,
    start: corners[vertices.indexOf(component.endpoint_source_keys[0])], end: corners[vertices.indexOf(component.endpoint_source_keys[1])] }));
  sketch.constraints = [{ constraint_id: "section-loop", kind: "model_section", entity_ids: lineSectionSource.components.map((item) => item.entity_id),
    value: null, positions: null, driving: true, section_source: structuredClone(lineSectionSource) }];
  return sketchSchema.parse(sketch);
}
export const lineSectionDraft = (): Sketch => ({ ...lineSectionSketch(), entities: [], constraints: [] });
export function lineSectionProject(linked = false) {
  const project = projectionProject();
  project.features[0].parameters.length = 4;
  project.part_definitions[0].datums[0].pose.translation_mm = [0, 0, 2];
  const reference = project.geometry!.parts[0].topology_refs[0];
  project.geometry!.parts[0].topology_refs = lineSectionSource.components.map((component) => ({ ...reference, kind: "face" as const,
    geometry_type: "PLANE", reference_id: component.reference_id, fingerprint: component.fingerprint, source_keys: [component.source_face_key],
    point_mm: [5, 0, 2] as [number, number, number], normal: [0, -1, 0] as [number, number, number], area_mm2: 40, length_mm: null, derived_points: [] }));
  if (linked) { project.sketches.push(lineSectionSketch()); project.geometry!.sketch_reports.push(lineSectionPreview().report); }
  return parseProject(project);
}
export const lineSectionPreview = (sketch = lineSectionSketch()) => sectionPreview(sketch);
