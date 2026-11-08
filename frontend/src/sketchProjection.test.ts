import { afterEach, describe, expect, it, vi } from "vitest";
import { previewSketch } from "./api";
import { isProjectedEntity, projectionGeometryUnchanged, sketchProjectionDraftSchema, sketchSchema, type Sketch, type SketchPreview } from "./schema";
import { projectionProject, projectionRequest, projectionSketch, projectionSource } from "./sketchProjection.fixture";
import { chamferSketchLines, filletSketchLines, extendLineAtIntersection, trimLineAtIntersection, moveEntity, moveHandle,
  mirrorSketchEntities, offsetSketchEntity, linearPatternSketchEntities, circularPatternSketchEntities, rectangularPatternSketchEntities,
  resizeLinearSketchPattern, resizeCircularSketchPattern, resizeRectangularSketchPattern } from "./sketchGeometry";
import { modelProjectionSelection } from "./topology";

afterEach(() => vi.unstubAllGlobals());
describe("persistent finite line model projection", () => {
  it("allows an empty proposal draft without weakening save or ordinary preview input", () => {
    const source = { ...projectionSketch(), entities: [], constraints: [] };
    expect(sketchProjectionDraftSchema.parse(source).entities).toEqual([]);
    expect(sketchSchema.safeParse(source).success).toBe(false);
    expect(sketchProjectionDraftSchema.safeParse({ ...source, constraints: projectionSketch().constraints }).success).toBe(false);
  });
  it("round-trips source audit and permits ordinary constraints to reference the locked line", () => {
    const source = projectionSketch();
    source.constraints.push({ constraint_id: "measurement", kind: "length", entity_ids: ["projected"], value: null, positions: null, driving: false });
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(source)))).toEqual(source);
    expect(isProjectedEntity(source, "projected")).toBe(true);
    expect(isProjectedEntity(source, "free")).toBe(false);
    const ordinary = { ...source.constraints[1], projection_source: null };
    expect(sketchSchema.safeParse({ ...source, constraints: [source.constraints[0], ordinary] }).success).toBe(true);
  });
  it.each([
    { driving: false }, { value: 2 }, { positions: [0, 1] }, { projection_source: null },
    { entity_ids: ["free", "projected"] }, { projection_source: { ...projectionSource, definition_id: "other" } },
    { projection_source: { ...projectionSource, endpoint_source_keys: [projectionSource.endpoint_source_keys[0], projectionSource.endpoint_source_keys[0]] } },
  ])("rejects malformed structural projection %j", (change) => {
    const source = projectionSketch();
    expect(sketchSchema.safeParse({ ...source, constraints: [{ ...source.constraints[0], ...change }] }).success).toBe(false);
  });
  it("rejects duplicate entity links and duplicate source edges", () => {
    const source = projectionSketch(), relation = source.constraints[0];
    for (const entity_ids of [["projected"], ["free"]])
      expect(sketchSchema.safeParse({ ...source, constraints: [...source.constraints, { ...relation, constraint_id: "second", entity_ids }] }).success).toBe(false);
    expect(sketchSchema.safeParse({ ...source, constraints: [{ ...relation, kind: "fixed" }] }).success).toBe(false);
  });
  it.each(["offset", "linear_pattern", "circular_pattern", "rectangular_pattern"])("rejects %s relations that copy projected geometry", (kind) => {
    const source = projectionSketch();
    const pattern = kind === "linear_pattern" ? { source_count: 1, step_mm: [0, 8] }
      : kind === "circular_pattern" ? { source_count: 1, center_mm: [0, 0], step_degrees: 90 }
        : kind === "rectangular_pattern" ? { source_count: 1, column_count: 2, step_mm: [1, 1] } : null;
    expect(sketchSchema.safeParse({ ...source, constraints: [...source.constraints, { constraint_id: "copy", kind, entity_ids: ["projected", "free"],
      value: kind === "offset" ? 8 : null, positions: null, driving: true, pattern }] }).success).toBe(false);
  });
  it("guards geometry and isolated link edits while allowing construction and complete deletion", () => {
    const source = projectionSketch();
    expect(projectionGeometryUnchanged(source, { ...source, entities: source.entities.map((entity) => entity.type === "point" ? entity : ({ ...entity, construction: false })) })).toBe(true);
    expect(projectionGeometryUnchanged(source, { ...source, entities: [source.entities[1]], constraints: [] })).toBe(true);
    expect(projectionGeometryUnchanged(source, { ...source, constraints: [] })).toBe(false);
    const changed = structuredClone(source); changed.constraints[0].projection_source!.fingerprint = "f".repeat(64);
    expect(projectionGeometryUnchanged(source, changed)).toBe(false);
    const moved = structuredClone(source); if (moved.entities[0].type === "line") moved.entities[0].end[0] = 11;
    expect(projectionGeometryUnchanged(source, moved)).toBe(false);
  });
  it("protects low-level drag, trim and extend helpers with the sketch context", () => {
    const source = projectionSketch(), line = source.entities[0];
    expect(moveEntity(line, [3, 2], source)).toBe(line);
    expect(moveHandle(line, "end", [12, 0], source)).toBe(line);
    expect(trimLineAtIntersection(source.entities, [5, 0], 1, "projected", source)).toHaveProperty("error", "关联几何由模型驱动");
    expect(extendLineAtIntersection(source.entities, [10, 0], 1, "projected", source)).toHaveProperty("error", "关联几何由模型驱动");
    expect(moveEntity(source.entities[1], [2, 0], source)).not.toEqual(source.entities[1]);
  });
  it("rejects all sketch-level geometry writes and copies of projected sources", () => {
    const source = projectionSketch(), before = structuredClone(source);
    const attempts = [mirrorSketchEntities(source, ["projected"], "free"), offsetSketchEntity(source, "projected", 2),
      chamferSketchLines(source, ["projected", "free"], 1, 1), filletSketchLines(source, ["projected", "free"], 1),
      linearPatternSketchEntities(source, ["projected"], 2, [1, 1]), circularPatternSketchEntities(source, ["projected"], 2, [0, 0], 90),
      rectangularPatternSketchEntities(source, ["projected"], 2, 2, [1, 1])];
    attempts.forEach((result) => expect(result).toHaveProperty("error", "关联几何由模型驱动"));
    for (const [kind, pattern] of [["linear_pattern", { source_count: 1, step_mm: [1, 1] }],
      ["circular_pattern", { source_count: 1, center_mm: [0, 0], step_degrees: 90 }],
      ["rectangular_pattern", { source_count: 1, column_count: 2, step_mm: [1, 1] }]] as const) {
      const invalid = { ...source, constraints: [...source.constraints, { constraint_id: "copy", kind, entity_ids: ["projected", "free"], value: null,
        positions: null, driving: true, pattern }] } as Sketch;
      const result = kind === "linear_pattern" ? resizeLinearSketchPattern(invalid, "copy", 3, [1, 1])
        : kind === "circular_pattern" ? resizeCircularSketchPattern(invalid, "copy", 3, [0, 0], 90)
          : resizeRectangularSketchPattern(invalid, "copy", 3, 1, [1, 1]);
      expect(result).toHaveProperty("error");
    }
    expect(source).toEqual(before);
  });
  it("uses current unique native edge identity and rejects stale, ambiguous and foreign selections", () => {
    const project = projectionProject(), sketch = { ...projectionSketch(), constraints: [] };
    const selection = { designVersion: 1, partId: "native-instance", partName: "原生实例", reference: project.geometry!.parts[0].topology_refs[0] };
    expect(modelProjectionSelection(project, selection, sketch)).toEqual({ source_feature_id: "root", part_id: "native-instance",
      reference_id: projectionRequest.reference_id, fingerprint: projectionRequest.fingerprint, design_version: 1 });
    expect(modelProjectionSelection(project, { ...selection, designVersion: 2 }, sketch)).toBeNull();
    expect(modelProjectionSelection(project, selection, { ...sketch, datum_definition_id: "other" })).toBeNull();
    expect(modelProjectionSelection(project, selection, projectionSketch())).toBeNull();
    project.features.push({ ...project.features[0], feature_id: "consumer", depends_on: ["root"] });
    project.part_definitions[0].source_feature_ids.push("consumer");
    expect(modelProjectionSelection(project, selection, sketch)?.source_feature_id).toBe("root");
    project.geometry!.parts[0].topology_refs[0].source_status = "ambiguous";
    expect(modelProjectionSelection(project, selection, sketch)).toBeNull();
  });
});

function preview(source = projectionSketch()): SketchPreview {
  return { source_version: 1, sketch: source, entities: source.entities, report: { sketch_id: source.sketch_id, plane: source.plane,
    origin: source.origin, datum_definition_id: source.datum_definition_id, datum_id: source.datum_id,
    plane_frame: { origin_mm: [0, 0, 0], x_dir: [1, 0, 0], normal: [0, 0, 1] }, status: "underconstrained",
    degrees_of_freedom: 4, redundant_constraints: 0, entity_count: source.entities.length, constraint_count: source.constraints.length,
    wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] } };
}
function respond(result: unknown, project = projectionProject()) {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ project, result })));
  vi.stubGlobal("fetch", fetcher); return fetcher;
}
describe("model projection preview boundary", () => {
  it.each(["pattern", "projection_source", "both"])("accepts omitted ordinary null %s without losing model source audit", async (field) => {
    const source = projectionSketch();
    source.constraints.push({ constraint_id: "ordinary", kind: "fixed", entity_ids: ["free"], value: null, positions: null,
      driving: true, ...(field !== "projection_source" ? { pattern: null } : {}), ...(field !== "pattern" ? { projection_source: null } : {}) });
    const resolved = structuredClone(source); delete resolved.constraints[1].pattern; delete resolved.constraints[1].projection_source;
    respond(preview(resolved));
    expect((await previewSketch("project-test", 1, source)).sketch!.constraints[0].projection_source).toEqual(projectionSource);
  });
  it.each(["XY", "XZ", "YZ"] as const)("cross-checks the rotated %s Datum frame and translated origin", async (plane) => {
    const source = projectionSketch(), project = projectionProject(); source.plane = plane; source.origin = [2, 3, 4];
    project.part_definitions[0].datums[0].pose = { translation_mm: [4, -2, 5], rotation_xyzw: [0, 0, Math.SQRT1_2, Math.SQRT1_2] };
    const value = preview(source); value.report.plane_frame = { origin_mm: [1, 0, 9],
      x_dir: plane === "YZ" ? [-1, 0, 0] : [0, 1, 0], normal: plane === "XY" ? [0, 0, 1] : plane === "XZ" ? [1, 0, 0] : [0, 1, 0] };
    respond(value, project); await expect(previewSketch("project-test", 1, source)).resolves.toEqual(value);
  });
  it.each(["XY", "XZ", "YZ"] as const)("normalizes legal near-unit quaternions for the %s projection frame", async (plane) => {
    for (const scale of [1 - 8e-9, 1 + 8e-9]) {
      const source = projectionSketch(), project = projectionProject(); source.plane = plane; source.origin = [2, 3, 4];
      project.part_definitions[0].datums[0].pose = { translation_mm: [4, -2, 5],
        rotation_xyzw: [0, 0, Math.SQRT1_2 * scale, Math.SQRT1_2 * scale] };
      const value = preview(source); value.report.plane_frame = { origin_mm: [1, 0, 9],
        x_dir: plane === "YZ" ? [-1, 0, 0] : [0, 1, 0], normal: plane === "XY" ? [0, 0, 1] : plane === "XZ" ? [1, 0, 0] : [0, 1, 0] };
      respond(value, project); await expect(previewSketch("project-test", 1, source)).resolves.toEqual(value);
    }
  });
  it.each([1 - 8e-9, 1 + 8e-9])("rejects an unnormalized projection origin for legal quaternion scale %s", async (scale) => {
    const source = projectionSketch(), project = projectionProject(); source.origin = [2, 3, 4];
    project.part_definitions[0].datums[0].pose = { translation_mm: [4, -2, 5],
      rotation_xyzw: [0, 0, Math.SQRT1_2 * scale, Math.SQRT1_2 * scale] };
    const value = preview(source); value.report.plane_frame = { origin_mm: [4 - 3 * scale * scale, -2 + 2 * scale * scale, 5 + 4 * scale * scale],
      x_dir: [0, 1, 0], normal: [0, 0, 1] };
    respond(value, project); await expect(previewSketch("project-test", 1, source)).rejects.toThrow("坐标系");
  });
  it("accepts authority coordinates with unchanged metadata and full source audit", async () => {
    const source = projectionSketch(), value = preview();
    if (value.entities[0].type === "line") value.entities[0].end[0] = 12;
    respond(value);
    expect((await previewSketch("project-test", 1, source)).sketch?.constraints).toEqual(source.constraints);
  });
  it("transports a zero-entity first proposal and adopts its complete resolved sketch", async () => {
    const resolved = projectionSketch(); resolved.entities = [resolved.entities[0]];
    const source = { ...resolved, entities: [], constraints: [] }, fetcher = respond(preview(resolved));
    const result = await previewSketch("project-test", 1, source, undefined, projectionRequest);
    expect(result.sketch).toEqual(resolved);
    expect(JSON.parse(fetcher.mock.calls[0][1].body).arguments).toEqual({ sketch: source, projection: projectionRequest });
  });
  it.each(["missing sketch", "changed audit", "changed metadata", "changed construction", "changed entities", "reordered entities", "extra constraint", "frame origin", "frame axis"])("rejects %s in linked preview", async (change) => {
    const source = projectionSketch(), value = preview();
    if (change === "missing sketch") delete value.sketch;
    if (change === "changed audit") value.sketch!.constraints[0].projection_source!.design_version = 2;
    if (change === "changed metadata") value.sketch!.modified_at = "changed";
    if (change === "changed construction") value.entities[0].construction = false;
    if (change === "changed entities") value.sketch = { ...value.sketch!, entities: [value.entities[1], value.entities[0]] };
    if (change === "reordered entities") { value.entities.reverse(); value.sketch!.entities = value.entities; }
    if (change === "extra constraint") value.sketch!.constraints.push({ constraint_id: "extra", kind: "fixed", entity_ids: ["free"], value: null, positions: null, driving: true });
    if (change === "frame origin") value.report.plane_frame!.origin_mm[0] = 0.01;
    if (change === "frame axis") value.report.plane_frame!.normal = [0, 0, -1];
    respond(value); await expect(previewSketch("project-test", 1, source)).rejects.toThrow();
  });
  it.each(["source key", "endpoint", "creation time", "reference", "new construction"])("rejects a forged proposal %s", async (change) => {
    const resolved = projectionSketch(); resolved.entities = [resolved.entities[0]];
    const source = { ...resolved, entities: [], constraints: [] }, value = preview(structuredClone(resolved));
    const relation = value.sketch!.constraints[0].projection_source!;
    if (change === "source key") relation.source_key = `topo_${"f".repeat(64)}`;
    if (change === "endpoint") relation.endpoint_source_keys[1] = `topo_${"f".repeat(64)}`;
    if (change === "creation time") relation.source_feature_created_at = "2020-01-01T00:00:00Z";
    if (change === "reference") relation.reference_id = `brep_${"f".repeat(64)}`;
    if (change === "new construction") value.entities[0].construction = false;
    respond(value); await expect(previewSketch("project-test", 1, source, undefined, projectionRequest)).rejects.toThrow();
  });
  it("rejects failed previews carrying resolved sketches and late cancelled responses", async () => {
    const value = preview(); value.report.status = "invalid_geometry"; value.entities = [];
    respond(value); await expect(previewSketch("project-test", 1, projectionSketch())).rejects.toThrow("失败");
    respond(preview()); const controller = new AbortController(); controller.abort();
    await expect(previewSketch("project-test", 1, projectionSketch(), controller.signal)).rejects.toThrow("取消");
  });
});
