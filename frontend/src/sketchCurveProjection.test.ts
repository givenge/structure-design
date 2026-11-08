import { afterEach, describe, expect, it, vi } from "vitest";
import { previewSketch } from "./api";
import { curveProjectionPreview, curveProjectionProject, curveProjectionSketch, type ProjectedCurveKind } from "./sketchCurveProjection.fixture";
import { projectionRequest, projectionSketch, projectionSource } from "./sketchProjection.fixture";
import { modelProjectionSelection } from "./topology";
import { projectionGeometryUnchanged, sketchSchema, type Sketch, type SketchPreview } from "./schema";
import { chamferSketchLines, filletSketchLines, trimArcAtIntersection, extendArcAtIntersection, moveEntity, moveHandle,
  mirrorSketchEntities, offsetSketchEntity, linearPatternSketchEntities, circularPatternSketchEntities, rectangularPatternSketchEntities,
  resizeLinearSketchPattern, resizeCircularSketchPattern, resizeRectangularSketchPattern } from "./sketchGeometry";

afterEach(() => vi.unstubAllGlobals());
const kinds: ProjectedCurveKind[] = ["circle", "arc"];
function respond(value: SketchPreview, kind: ProjectedCurveKind) {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ project: curveProjectionProject(kind), result: value })));
  vi.stubGlobal("fetch", fetcher); return fetcher;
}
describe.each(kinds)("model %s projection", (kind) => {
  it("keeps structural audit and its exact endpoint budget", () => {
    const source = curveProjectionSketch(kind);
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(source)))).toEqual(source);
    expect(source.constraints[0].projection_source!.endpoint_source_keys).toEqual(kind === "circle" ? [] : projectionSource.endpoint_source_keys);
    for (const keys of [[], [projectionSource.endpoint_source_keys[0]], projectionSource.endpoint_source_keys,
      [projectionSource.endpoint_source_keys[0], projectionSource.endpoint_source_keys[0]]]) {
      const changed = structuredClone(source); changed.constraints[0].projection_source!.endpoint_source_keys = keys as [string, string];
      expect(sketchSchema.safeParse(changed).success).toBe(keys.length === (kind === "circle" ? 0 : 2) && new Set(keys).size === keys.length);
    }
  });
  it("allows construction, ordinary geometry and constraints, and complete deletion only", () => {
    const source = curveProjectionSketch(kind), changed = structuredClone(source); changed.entities[0].construction = false;
    expect(projectionGeometryUnchanged(source, changed)).toBe(true);
    changed.entities.push({ entity_id: "other", type: "circle", center: [30, 0], radius: 2, construction: true });
    changed.constraints.push({ constraint_id: "ordinary", kind: "length", entity_ids: ["free"], value: 8, positions: null, driving: true });
    expect(projectionGeometryUnchanged(source, changed)).toBe(true);
    expect(projectionGeometryUnchanged(source, { ...source, entities: [source.entities[1]], constraints: [] })).toBe(true);
    expect(projectionGeometryUnchanged(source, { ...source, constraints: [] })).toBe(false);
    changed.constraints[0].projection_source!.source_feature_created_at = "changed";
    expect(projectionGeometryUnchanged(source, changed)).toBe(false);
  });
  it("rejects direct geometry mutations, support changes, and entity type substitution", () => {
    const source = curveProjectionSketch(kind);
    const mutate = (change: (value: Sketch) => void) => { const value = structuredClone(source); change(value); expect(projectionGeometryUnchanged(source, value)).toBe(false); };
    if (kind === "circle") {
      mutate((s) => { if (s.entities[0].type === "circle") s.entities[0].center[0] = 1; });
      mutate((s) => { if (s.entities[0].type === "circle") s.entities[0].radius = 11; });
    } else {
      for (const key of ["start", "through", "end"] as const) mutate((s) => { if (s.entities[0].type === "arc") s.entities[0][key][0] += 1; });
      mutate((s) => { if (s.entities[0].type === "arc") s.entities[0].support_circle.center_mm[0] = 1; });
      mutate((s) => { if (s.entities[0].type === "arc") s.entities[0].support_circle.radius_mm = 11; });
    }
    mutate((s) => { s.entities[0] = projectionSketch().entities[0]; });
  });
  it("locks low-level drag, handles and every sketch geometry copy", () => {
    const source = curveProjectionSketch(kind), projected = source.entities[0], before = structuredClone(source);
    expect(moveEntity(projected, [4, 2], source)).toBe(projected);
    for (const handle of kind === "circle" ? ["center", "radius"] as const : ["start", "through", "end"] as const)
      expect(moveHandle(projected, handle, [3, 4], source)).toBe(projected);
    const attempts = [mirrorSketchEntities(source, ["projected"], "free"), offsetSketchEntity(source, "projected", 2),
      chamferSketchLines(source, ["projected", "free"], 1, 1), filletSketchLines(source, ["projected", "free"], 1),
      linearPatternSketchEntities(source, ["projected"], 2, [1, 1]), circularPatternSketchEntities(source, ["projected"], 2, [0, 0], 90),
      rectangularPatternSketchEntities(source, ["projected"], 2, 2, [1, 1])];
    attempts.forEach((result) => expect(result).toHaveProperty("error", "关联几何由模型驱动"));
    expect(source).toEqual(before);
  });
  it.each(["offset", "linear_pattern", "circular_pattern", "rectangular_pattern"])("rejects %s relation writes around the model curve", (relationKind) => {
    const source = curveProjectionSketch(kind); source.entities[1] = { ...source.entities[0], entity_id: "free" };
    const pattern = relationKind === "linear_pattern" ? { source_count: 1, step_mm: [1, 1] }
      : relationKind === "circular_pattern" ? { source_count: 1, center_mm: [0, 0], step_degrees: 90 }
        : relationKind === "rectangular_pattern" ? { source_count: 1, column_count: 2, step_mm: [1, 1] } : null;
    const invalid = { ...source, constraints: [...source.constraints, { constraint_id: "copy", kind: relationKind, entity_ids: ["projected", "free"],
      value: relationKind === "offset" ? 1 : null, positions: null, driving: true, pattern }] } as Sketch;
    expect(sketchSchema.safeParse(invalid).success).toBe(false);
    if (relationKind === "linear_pattern") expect(resizeLinearSketchPattern(invalid, "copy", 3, [1, 1])).toHaveProperty("error");
    if (relationKind === "circular_pattern") expect(resizeCircularSketchPattern(invalid, "copy", 3, [0, 0], 90)).toHaveProperty("error");
    if (relationKind === "rectangular_pattern") expect(resizeRectangularSketchPattern(invalid, "copy", 3, 1, [1, 1])).toHaveProperty("error");
  });
  it("filters current native CIRCLE candidates without pretending to know its axis or closed state", () => {
    const project = curveProjectionProject(kind), source = { ...curveProjectionSketch(kind), constraints: [] };
    const selection = { designVersion: 1, partId: "native-instance", partName: "原生实例", reference: project.geometry!.parts[0].topology_refs[0] };
    expect(modelProjectionSelection(project, selection, source)?.source_feature_id).toBe("root");
    project.part_definitions[0].datums[0].pose.rotation_xyzw = [Math.SQRT1_2, 0, 0, Math.SQRT1_2];
    expect(modelProjectionSelection(project, selection, source)?.source_feature_id).toBe("root");
    expect(modelProjectionSelection(project, selection, curveProjectionSketch(kind))).toBeNull();
    expect(modelProjectionSelection(project, { ...selection, designVersion: 2 }, source)).toBeNull();
    project.sketches[0].entities.push({ entity_id: "extra", type: "circle", center: [30, 0], radius: 2, construction: false });
    expect(modelProjectionSelection(project, selection, source)).toBeNull();
  });
  it.each(["external dependency", "construction geometry"])("rejects a root with %s before offering a proposal", (change) => {
    const project = curveProjectionProject(kind), source = { ...curveProjectionSketch(kind), constraints: [] };
    const selection = { designVersion: 1, partId: "native-instance", partName: "原生实例", reference: project.geometry!.parts[0].topology_refs[0] };
    if (change === "external dependency") project.features[0].depends_on = ["other-definition-root"];
    else project.sketches[0].entities.push({ entity_id: "construction", type: "line", start: [20, 0], end: [20, 10], construction: true });
    expect(modelProjectionSelection(project, selection, source)).toBeNull();
  });
  it("transports an empty proposal and atomically accepts the backend's entity class", async () => {
    const resolved = curveProjectionSketch(kind); resolved.entities = [resolved.entities[0]];
    const source = { ...resolved, entities: [], constraints: [] }, value = curveProjectionPreview(resolved), fetcher = respond(value, kind);
    const result = await previewSketch("project-test", 1, source, undefined, projectionRequest);
    expect(result.sketch).toEqual(resolved);
    expect(JSON.parse(fetcher.mock.calls[0][1].body).arguments).toEqual({ sketch: source, projection: projectionRequest });
  });
  it.each(["source key", "geometry class", "endpoint", "creation identity", "construction"])("rejects forged proposal %s", async (change) => {
    const resolved = curveProjectionSketch(kind); resolved.entities = [resolved.entities[0]];
    const source = { ...resolved, entities: [], constraints: [] }, value = curveProjectionPreview(structuredClone(resolved)), project = curveProjectionProject(kind);
    if (change === "source key") value.sketch!.constraints[0].projection_source!.source_key = `topo_${"f".repeat(64)}`;
    if (change === "geometry class") project.geometry!.parts[0].topology_refs[0].geometry_type = "LINE";
    if (change === "endpoint") {
      if (kind === "arc") value.sketch!.constraints[0].projection_source!.endpoint_source_keys = [`topo_${"f".repeat(64)}`, projectionSource.endpoint_source_keys[1]];
      else project.geometry!.parts[0].topology_refs[0].derived_points = curveProjectionProject("arc").geometry!.parts[0].topology_refs[0].derived_points;
    }
    if (change === "creation identity") value.sketch!.constraints[0].projection_source!.source_feature_created_at = "changed";
    if (change === "construction") value.entities[0].construction = false;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ project, result: value }))));
    await expect(previewSketch("project-test", 1, source, undefined, projectionRequest)).rejects.toThrow();
  });
  it("accepts reversed public endpoint descriptors without changing captured ordered audit", async () => {
    const resolved = curveProjectionSketch(kind); resolved.entities = [resolved.entities[0]];
    const source = { ...resolved, entities: [], constraints: [] }, value = curveProjectionPreview(resolved), project = curveProjectionProject(kind);
    project.geometry!.parts[0].topology_refs[0].derived_points.reverse();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ project, result: value }))));
    expect((await previewSketch("project-test", 1, source, undefined, projectionRequest)).sketch!.constraints[0].projection_source)
      .toEqual(resolved.constraints[0].projection_source);
  });
  it.each(["cancelled", "version"])("rejects a late %s curve preview", async (change) => {
    const source = curveProjectionSketch(kind), value = curveProjectionPreview(structuredClone(source)), controller = new AbortController();
    if (change === "version") value.source_version = 2;
    else controller.abort();
    respond(value, kind); await expect(previewSketch("project-test", 1, source, controller.signal)).rejects.toThrow();
  });
  it("accepts model authority updates without changing identity or source audit", async () => {
    const source = curveProjectionSketch(kind), resolved = structuredClone(source), projected = resolved.entities[0];
    if (projected.type === "circle") projected.radius = 12;
    if (projected.type === "arc") { projected.start = [12, 0]; projected.through = [0, 12]; projected.end = [-12, 0]; projected.support_circle.radius_mm = 12; }
    const value = curveProjectionPreview(resolved); respond(value, kind);
    expect((await previewSketch("project-test", 1, source)).sketch).toEqual(resolved);
  });
  it.each(["type", "order", "audit", "frame", "metadata", "construction", "failed sketch"])("rejects forged %s in linked authority responses", async (change) => {
    const source = curveProjectionSketch(kind), value = curveProjectionPreview(structuredClone(source));
    if (change === "type") value.entities[0] = projectionSketch().entities[0];
    if (change === "order") value.entities.reverse();
    if (change === "audit") value.sketch!.constraints[0].projection_source!.design_version = 2;
    if (change === "frame") value.report.plane_frame!.origin_mm[0] = 1e-5;
    if (change === "metadata") value.sketch!.modified_at = "changed";
    if (change === "construction") value.entities[0].construction = false;
    if (change === "failed sketch") { value.report.status = "invalid_geometry"; value.entities = []; }
    respond(value, kind); await expect(previewSketch("project-test", 1, source)).rejects.toThrow();
  });
});
it("preserves the exact LINE endpoint budget and blocks arc trim/extend", () => {
  const line = projectionSketch(); line.constraints[0].projection_source!.endpoint_source_keys = [];
  expect(sketchSchema.safeParse(line).success).toBe(false);
  const source = curveProjectionSketch("arc");
  expect(trimArcAtIntersection(source.entities, [0, 10], 1, "projected", source)).toHaveProperty("error", "关联几何由模型驱动");
  expect(extendArcAtIntersection(source.entities, [10, 0], 1, "projected", source)).toHaveProperty("error", "关联几何由模型驱动");
});
