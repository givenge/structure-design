import { afterEach, describe, expect, it, vi } from "vitest";
import { previewSketch } from "./api";
import { isProjectedEntity, parseProject, projectionGeometryUnchanged, projectionLockedMessage, removeSketchEntities,
  sameSketchConstraints, sketchSchema, sketchSectionRequestSchema, type Sketch, type SketchPreview } from "./schema";
import { ellipseSectionDraft, ellipseSectionPreview, ellipseSectionProject, ellipseSectionRequest, ellipseSectionSketch } from "./sketchEllipseSection.fixture";
import { sectionRequest, sectionSketch } from "./sketchSection.fixture";
import { lineSectionRequest } from "./sketchSectionLoop.fixture";
import { modelEllipseSectionSelection, modelSectionSelection, topologySourceKey } from "./topology";
import { moveEntity, moveHandle, mirrorSketchEntities, offsetSketchEntity, linearPatternSketchEntities,
  circularPatternSketchEntities, rectangularPatternSketchEntities } from "./sketchGeometry";

afterEach(() => vi.unstubAllGlobals());
function respond(value: SketchPreview, linked?: Sketch) {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ project: ellipseSectionProject(linked), result: value })));
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

describe("typed single Ellipse model Section frontend contract", () => {
  it("accepts explicit Ellipse typing and preserves the distinct Circle and Loop request branches", async () => {
    const sketch = await ellipseSectionSketch();
    expect(sketchSectionRequestSchema.parse(ellipseSectionRequest)).toEqual(ellipseSectionRequest);
    expect(sketchSectionRequestSchema.parse(sectionRequest)).toEqual(sectionRequest);
    expect(sketchSectionRequestSchema.parse(lineSectionRequest)).toEqual(lineSectionRequest);
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(sketch)))).toEqual(sketch);
    expect(parseProject(ellipseSectionProject(sketch)).sketches.at(-1)).toEqual(sketch);
    expect(sketch.constraints[0].section_source).toMatchObject({ curve_type: "ellipse", endpoint_source_keys: [] });
    expect(isProjectedEntity(sketch, ellipseSectionRequest.entity_id)).toBe(true);
  });
  it.each(["circle", "spline", "ELLIPSE", null])("rejects an explicit unsupported request type %s", (curve_type) => {
    expect(sketchSectionRequestSchema.safeParse({ ...ellipseSectionRequest, curve_type }).success).toBe(false);
  });
  it("rejects an Ellipse tag mixed into the Loop request or unknown request fields", () => {
    expect(sketchSectionRequestSchema.safeParse({ ...lineSectionRequest, curve_type: "ellipse" }).success).toBe(false);
    expect(sketchSectionRequestSchema.safeParse({ ...ellipseSectionRequest, unsupported: true }).success).toBe(false);
  });
  it.each(["tag", "wrong-tag", "endpoint", "parent-key", "unknown", "circle-entity", "second-relation"])("rejects invalid typed source pairing %s", async (fault) => {
    const sketch = await ellipseSectionSketch();
    const source = sketch.constraints[0].section_source!;
    if (fault === "tag") delete (source as unknown as Record<string, unknown>).curve_type;
    if (fault === "wrong-tag") Object.assign(source, { curve_type: "circle" });
    if (fault === "endpoint") Object.assign(source, { endpoint_source_keys: [`topo_${"a".repeat(64)}`] });
    if (fault === "parent-key" && "source_face_key" in source) source.component_source_key = source.source_face_key;
    if (fault === "unknown") Object.assign(source, { unsupported: true });
    if (fault === "circle-entity") sketch.entities[0] = { entity_id: ellipseSectionRequest.entity_id, type: "circle",
      center: [0, 0], radius: 10, construction: true };
    if (fault === "second-relation") sketch.constraints.push({ ...sketch.constraints[0], constraint_id: "duplicate" });
    expect(sketchSchema.safeParse(sketch).success).toBe(false);
  });
  it.each([-90, 180, 270])("rejects noncanonical derived rotation %s without expanding ordinary ellipse rules", async (rotation_degrees) => {
    const sketch = await ellipseSectionSketch();
    Object.assign(sketch.entities[0], { rotation_degrees });
    expect(sketchSchema.safeParse(sketch).success).toBe(false);
    sketch.constraints = [{ ...sketch.constraints[0], kind: "fixed", section_source: null }];
    expect(sketchSchema.safeParse(sketch).success).toBe(true);
  });
  it.each([8, 8 + 5e-10, 8 + 1e-9, 8 + 2e-9])("keeps the backend half-axis gap boundary %s", async (major_radius) => {
    const sketch = await ellipseSectionSketch();
    Object.assign(sketch.entities[0], { major_radius, minor_radius: 8 });
    expect(sketchSchema.safeParse(sketch).success).toBe(major_radius > 8 + 1e-9);
  });
  it("allows only the typed Section exception, preserving ordinary Ellipse constraint restrictions", async () => {
    const sketch = await ellipseSectionSketch();
    for (const kind of ["concentric", "diameter", "model_projection"] as const) {
      const changed = structuredClone(sketch);
      Object.assign(changed.constraints[0], { kind });
      expect(sketchSchema.safeParse(changed).success).toBe(false);
    }
  });
  it.each(["center-x", "center-y", "major", "minor", "rotation"])("rejects a direct derived scalar edit %s", async (field) => {
    const sketch = await ellipseSectionSketch(), changed = structuredClone(sketch), entity = changed.entities[0];
    if (entity.type !== "ellipse") throw new Error("Expected Ellipse");
    if (field === "center-x") entity.center[0]++;
    if (field === "center-y") entity.center[1]++;
    if (field === "major") entity.major_radius++;
    if (field === "minor") entity.minor_radius--;
    if (field === "rotation") entity.rotation_degrees = 0;
    expect(projectionGeometryUnchanged(sketch, changed)).toBe(false);
  });
  it("locks drag, handles, copy and the complete source while permitting construction toggle and complete deletion", async () => {
    const sketch = await ellipseSectionSketch(), entity = sketch.entities[0];
    if (entity.type !== "ellipse") throw new Error("Expected Ellipse");
    expect(moveEntity(entity, [3, 2], sketch)).toBe(entity);
    expect(moveHandle(entity, "center", [3, 2], sketch)).toBe(entity);
    const free: Sketch = { ...sketch, entities: [...sketch.entities,
      { entity_id: "axis", type: "line", start: [0, 0], end: [0, 10], construction: true }] };
    for (const result of [mirrorSketchEntities(free, [entity.entity_id], "axis"), offsetSketchEntity(free, entity.entity_id, 2),
      linearPatternSketchEntities(free, [entity.entity_id], 2, [1, 1]), circularPatternSketchEntities(free, [entity.entity_id], 2, [0, 0], 90),
      rectangularPatternSketchEntities(free, [entity.entity_id], 2, 2, [1, 1])])
      expect(result).toHaveProperty("error", projectionLockedMessage);
    expect(projectionGeometryUnchanged(sketch, structuredClone(sketch))).toBe(true);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, entities: [{ ...entity, construction: false }] })).toBe(true);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, constraints: [] })).toBe(false);
    expect(projectionGeometryUnchanged(sketch, removeSketchEntities(sketch, [entity.entity_id]))).toBe(true);
    const changed = structuredClone(sketch);
    Object.assign(changed.constraints[0].section_source!, { curve_type: "circle" });
    expect(sameSketchConstraints(sketch.constraints, changed.constraints)).toBe(false);
    expect(projectionGeometryUnchanged(sketch, changed)).toBe(false);
  });
  it("selects an oblique independent Datum from the same ordinary Circle producer without an angle cutoff", async () => {
    const project = ellipseSectionProject(), draft = ellipseSectionDraft();
    const selection = { designVersion: 1, partId: "native-instance", partName: "原生实例", reference: project.geometry!.parts[0].topology_refs[0] };
    const expected = { ...ellipseSectionRequest, entity_id: undefined, constraint_id: undefined };
    expect(modelEllipseSectionSelection(project, selection, draft)).toEqual(expected);
    expect(modelSectionSelection(project, selection, draft)).not.toHaveProperty("curve_type");
    project.part_definitions[0].datums[0].pose.rotation_xyzw = [Math.sin(1e-4 / 2), 0, 0, Math.cos(1e-4 / 2)];
    expect(modelEllipseSectionSelection(project, selection, draft)).toEqual(expected);
    expect(modelEllipseSectionSelection(project, { ...selection, designVersion: 2 }, draft)).toBeNull();
    expect(modelEllipseSectionSelection(project, selection, await ellipseSectionSketch())).toBeNull();
  });
  it.each(["ellipse-producer", "imported", "nested", "datum", "creator"])("rejects unsupported producer/context %s", async (fault) => {
    const sketch = await ellipseSectionSketch(), project = ellipseSectionProject(sketch), draft = ellipseSectionDraft();
    const selection = { designVersion: 1, partId: "native-instance", partName: "原生实例", reference: project.geometry!.parts[0].topology_refs[0] };
    if (fault === "ellipse-producer") project.sketches[0].entities[0] = { entity_id: "producer", type: "ellipse",
      center: [0, 0], major_radius: 12, minor_radius: 10, rotation_degrees: 0, construction: false };
    if (fault === "imported") project.part_definitions[0].import_id = "imported";
    if (fault === "nested") project.instances[0].parent_instance_id = "parent";
    if (fault === "datum") project.part_definitions[0].datums[0].status = "invalid";
    if (fault === "creator") project.features[0].created_at = "recreated";
    expect(() => parseProject(project)).toThrow();
    if (fault !== "creator") expect(modelEllipseSectionSelection(project, selection, draft)).toBeNull();
  });
  it("sends a typed request and accepts a complete canonical server response with its Ellipse-role key", async () => {
    const sketch = await ellipseSectionSketch("2026-11-08T01:00:00Z"), fetcher = respond(ellipseSectionPreview(sketch));
    const preview = await previewSketch(ellipseSectionProject().id, 1, ellipseSectionDraft(), undefined, undefined, ellipseSectionRequest);
    expect(preview.sketch).toEqual(sketch);
    const body = JSON.parse(fetcher.mock.calls[0][1].body);
    expect(body.arguments.section).toEqual(ellipseSectionRequest);
    expect(body.arguments).not.toHaveProperty("projection");
    respond(ellipseSectionPreview(sketch), sketch);
    await expect(previewSketch(ellipseSectionProject().id, 1, sketch)).resolves.toHaveProperty("sketch", sketch);
  });
  it.each(["tag", "circle-key", "parent", "endpoint", "type", "construction", "metadata", "creator", "frame", "count", "missing", "center", "axes", "rotation"])("rejects a corrupt authoritative response %s", async (fault) => {
    const sketch = await ellipseSectionSketch(), preview = ellipseSectionPreview(sketch);
    const source = preview.sketch!.constraints[0].section_source!;
    if (fault === "tag") delete (source as unknown as Record<string, unknown>).curve_type;
    if (fault === "circle-key" && "source_face_key" in source) source.component_source_key = await topologySourceKey(
      "section", ellipseSectionRequest.constraint_id, "circle", source.definition_id, source.source_feature_id,
      source.source_feature_created_at, source.source_face_key, "effective_sketch_plane", preview.sketch!.datum_definition_id,
      preview.sketch!.datum_id, preview.sketch!.sketch_id, preview.sketch!.created_at);
    if (fault === "parent" && "source_face_key" in source) source.source_face_key = `topo_${"e".repeat(64)}`;
    if (fault === "endpoint") Object.assign(source, { endpoint_source_keys: [`topo_${"a".repeat(64)}`] });
    if (fault === "type") preview.sketch!.entities[0] = { entity_id: ellipseSectionRequest.entity_id, type: "circle", center: [0, 0], radius: 10, construction: true };
    if (fault === "construction") preview.sketch!.entities[0].construction = false;
    if (fault === "metadata") preview.sketch!.name = "changed";
    if (fault === "creator") preview.sketch!.created_at = preview.sketch!.modified_at = "2026-11-08T02:00:00Z";
    if (fault === "frame") preview.report.plane_frame!.origin_mm[0]++;
    if (fault === "count") preview.report.entity_count++;
    if (fault === "missing") delete preview.sketch;
    if (fault === "center") Object.assign(preview.entities[0], { center: [1, 2] });
    if (fault === "axes") Object.assign(preview.entities[0], { major_radius: 12 });
    if (fault === "rotation") Object.assign(preview.entities[0], { rotation_degrees: 0 });
    respond(preview);
    await expect(previewSketch(ellipseSectionProject().id, 1, ellipseSectionDraft(), undefined, undefined, ellipseSectionRequest)).rejects.toThrow();
  });
  it("does not let an untagged Circle request adopt an Ellipse response or a failed/cancelled preview", async () => {
    const sketch = await ellipseSectionSketch();
    respond(ellipseSectionPreview(sketch));
    const { curve_type: _curve, ...circleRequest } = ellipseSectionRequest;
    await expect(previewSketch(ellipseSectionProject().id, 1, ellipseSectionDraft(), undefined, undefined, circleRequest)).rejects.toThrow();
    const failed = ellipseSectionPreview(sketch); failed.report.status = "invalid_geometry";
    respond(failed);
    await expect(previewSketch(ellipseSectionProject().id, 1, ellipseSectionDraft(), undefined, undefined, ellipseSectionRequest)).rejects.toThrow();
    const controller = new AbortController(); controller.abort(); respond(ellipseSectionPreview(sketch));
    await expect(previewSketch(ellipseSectionProject().id, 1, ellipseSectionDraft(), controller.signal, undefined, ellipseSectionRequest)).rejects.toThrow();
    expect(sectionSketch().constraints[0].section_source).not.toHaveProperty("curve_type");
  });
  it("rejects cancellation while checking the actual typed component key", async () => {
    const sketch = await ellipseSectionSketch(), controller = new AbortController(), subtle = crypto.subtle;
    respond(ellipseSectionPreview(sketch));
    vi.stubGlobal("crypto", { subtle: { digest: async (...args: Parameters<SubtleCrypto["digest"]>) => {
      controller.abort();
      return subtle.digest(...args);
    } } });
    await expect(previewSketch(ellipseSectionProject().id, 1, ellipseSectionDraft(), controller.signal,
      undefined, ellipseSectionRequest)).rejects.toThrow("取消");
  });
});
