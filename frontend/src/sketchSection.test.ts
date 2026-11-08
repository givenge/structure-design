import { afterEach, describe, expect, it, vi } from "vitest";
import { previewSketch } from "./api";
import { isProjectedEntity, parseProject, projectionGeometryUnchanged, projectionLockedMessage,
  sameSketchConstraints, sketchSchema, type Sketch, type SketchPreview } from "./schema";
import { sectionPreview, sectionProject, sectionRequest, sectionSketch, sectionSource } from "./sketchSection.fixture";
import { projectionSource } from "./sketchProjection.fixture";
import { modelSectionSelection } from "./topology";
import { chamferSketchLines, filletSketchLines, moveEntity, moveHandle, mirrorSketchEntities, offsetSketchEntity,
  linearPatternSketchEntities, circularPatternSketchEntities, rectangularPatternSketchEntities } from "./sketchGeometry";

afterEach(() => vi.unstubAllGlobals());
const draft = () => ({ ...sectionSketch(), entities: [], constraints: [] });
function respond(value: SketchPreview, linked = false) {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ project: sectionProject(linked), result: value })));
  vi.stubGlobal("fetch", fetcher); return fetcher;
}
describe("single circle model Section", () => {
  it("round-trips a separate Face source and supports ordinary equal/concentric consumers", () => {
    const sketch = sectionSketch();
    sketch.entities.push({ entity_id: "consumer", type: "circle", center: [0, 0], radius: 8, construction: false });
    for (const kind of ["equal", "concentric"] as const) sketch.constraints.push({ constraint_id: kind, kind,
      entity_ids: [sectionRequest.entity_id, "consumer"], value: null, positions: null, driving: true });
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(sketch)))).toEqual(sketch);
    expect(isProjectedEntity(sketch, sectionRequest.entity_id)).toBe(true);
    expect(isProjectedEntity(sketch, "consumer")).toBe(false);
    expect(sameSketchConstraints(sketch.constraints, sketch.constraints.map((c) => ({ ...c, projection_source: null })))).toBe(true);
  });
  it.each([{ driving: false }, { value: 3 }, { positions: [0, 1] }, { pattern: { source_count: 1, step_mm: [1, 1] } },
    { section_source: null }, { projection_source: projectionSource }, { kind: "fixed" }, { entity_ids: [] },
    { section_source: { ...sectionSource, endpoint_source_keys: [projectionSource.endpoint_source_keys[0]] } },
    { section_source: { ...sectionSource, component_source_key: sectionSource.source_face_key } },
    { section_source: { ...sectionSource, source_key: projectionSource.source_key } }])("rejects malformed structural link %j", (change) => {
    const sketch = sectionSketch();
    expect(sketchSchema.safeParse({ ...sketch, constraints: [{ ...sketch.constraints[0], ...change }] }).success).toBe(false);
  });
  it("rejects a duplicate component, noncircle entity and changed creator", () => {
    const sketch = sectionSketch();
    expect(sketchSchema.safeParse({ ...sketch, constraints: [...sketch.constraints,
      { ...sketch.constraints[0], constraint_id: "second" }] }).success).toBe(false);
    expect(sketchSchema.safeParse({ ...sketch, entities: [{ entity_id: sectionRequest.entity_id, type: "line",
      start: [0, 0], end: [1, 0], construction: true }] }).success).toBe(false);
    const project = sectionProject(true); project.features[0].created_at = "recreated";
    expect(() => parseProject(project)).toThrow();
  });
  it("locks geometry, handles, copy and direct relation changes while allowing complete deletion", () => {
    const sketch = sectionSketch(), entity = sketch.entities[0];
    if (entity.type !== "circle") throw new Error("Expected a Section circle");
    expect(moveEntity(entity, [3, 2], sketch)).toBe(entity);
    for (const key of ["center", "radius"] as const) expect(moveHandle(entity, key, [4, 5], sketch)).toBe(entity);
    const free: Sketch = { ...sketch, entities: [...sketch.entities,
      { entity_id: "axis", type: "line", start: [0, 0], end: [0, 10], construction: true }] };
    for (const attempt of [mirrorSketchEntities(free, [entity.entity_id], "axis"), offsetSketchEntity(free, entity.entity_id, 2),
      linearPatternSketchEntities(free, [entity.entity_id], 2, [1, 1]), circularPatternSketchEntities(free, [entity.entity_id], 2, [0, 0], 90),
      rectangularPatternSketchEntities(free, [entity.entity_id], 2, 2, [1, 1]),
      chamferSketchLines(free, [entity.entity_id, "axis"], 1, 1), filletSketchLines(free, [entity.entity_id, "axis"], 1)])
      expect(attempt).toHaveProperty("error", projectionLockedMessage);
    const changed = structuredClone(sketch); if (changed.entities[0].type === "circle") changed.entities[0].radius++;
    expect(projectionGeometryUnchanged(sketch, changed)).toBe(false);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, constraints: [] })).toBe(false);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, entities: [], constraints: [] })).toBe(true);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, entities: [{ ...entity, construction: false }] })).toBe(true);
  });
  it("selects the current unique native CYLINDER Face and rejects stale, nested, rim and unsupported sources", () => {
    const project = sectionProject(), sketch = draft();
    const selection = { designVersion: 1, partId: "native-instance", partName: "原生实例", reference: project.geometry!.parts[0].topology_refs[0] };
    expect(modelSectionSelection(project, selection, sketch)).toEqual({ ...sectionRequest, entity_id: undefined, constraint_id: undefined });
    expect(modelSectionSelection(project, { ...selection, designVersion: 2 }, sketch)).toBeNull();
    for (const kind of ["PLANE", "CIRCLE", "BSPLINE"]) {
      const p = structuredClone(project); p.geometry!.parts[0].topology_refs[0].geometry_type = kind;
      expect(modelSectionSelection(p, selection, sketch)).toBeNull();
    }
    const nested = structuredClone(project); nested.instances[0].parent_instance_id = "other";
    expect(modelSectionSelection(nested, selection, sketch)).toBeNull();
    const extra = structuredClone(project); extra.sketches[0].entities.push({ entity_id: "extra", type: "circle", center: [30, 0], radius: 2, construction: true });
    expect(modelSectionSelection(extra, selection, sketch)).toBeNull();
    expect(modelSectionSelection(project, selection, sectionSketch())).toBeNull();
  });
  it("sends section without projection and adopts complete server creation context for a new draft", async () => {
    const resolved = sectionSketch(); resolved.created_at = resolved.modified_at = "2026-11-07T01:00:00Z";
    const fetcher = respond(sectionPreview(resolved));
    const result = await previewSketch(sectionProject().id, 1, draft(), undefined, undefined, sectionRequest);
    expect(result.sketch).toEqual(resolved);
    const body = JSON.parse(fetcher.mock.calls[0][1].body);
    expect(body.arguments.section).toEqual(sectionRequest); expect(body.arguments).not.toHaveProperty("projection");
    respond(sectionPreview(resolved));
    await expect(previewSketch(sectionProject().id, 1, resolved)).resolves.toHaveProperty("sketch.created_at", resolved.created_at);
  });
  it.each(["missing", "origin", "creator", "face", "endpoint", "type", "ordinary"])("rejects a corrupt authoritative response: %s", async (mutation) => {
    const source = sectionSketch(), value = sectionPreview();
    if (mutation === "missing") delete value.sketch;
    if (mutation === "origin") value.report.plane_frame!.origin_mm[2] = 3;
    if (mutation === "creator") value.sketch!.created_at = "wrong";
    const section = value.sketch?.constraints[0].section_source;
    if (mutation === "face" && section && "source_face_key" in section) section.source_face_key = `topo_${"9".repeat(64)}`;
    if (mutation === "endpoint" && section && "endpoint_source_keys" in section) (section.endpoint_source_keys as string[]).push(`topo_${"a".repeat(64)}`);
    if (mutation === "type") value.sketch!.entities[0] = { entity_id: sectionRequest.entity_id, type: "line", start: [0, 0], end: [1, 0], construction: true };
    if (mutation === "ordinary") value.sketch!.name = "changed";
    respond(value, mutation === "creator");
    await expect(previewSketch(sectionProject().id, 1, draft(), undefined, undefined, sectionRequest)).rejects.toThrow();
    expect(source.constraints[0].section_source).toEqual(sectionSource);
  });
  it("rejects two proposal types, stale request, false success and cancelled response", async () => {
    await expect(previewSketch(sectionProject().id, 1, draft(), undefined, sectionRequest, sectionRequest)).rejects.toThrow("互斥");
    await expect(previewSketch(sectionProject().id, 2, draft(), undefined, undefined, sectionRequest)).rejects.toThrow();
    const value = sectionPreview(); value.report.status = "invalid_geometry"; respond(value);
    await expect(previewSketch(sectionProject().id, 1, draft(), undefined, undefined, sectionRequest)).rejects.toThrow();
    const controller = new AbortController(); respond(sectionPreview()); controller.abort();
    await expect(previewSketch(sectionProject().id, 1, draft(), controller.signal, undefined, sectionRequest)).rejects.toThrow();
  });
});
