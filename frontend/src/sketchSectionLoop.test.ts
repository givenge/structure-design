import { afterEach, describe, expect, it, vi } from "vitest";
import { previewSketch } from "./api";
import { isProjectedEntity, parseProject, projectionGeometryUnchanged, projectionLockedMessage, removeSketchEntities, sketchSchema,
  sketchSectionRequestSchema, type Sketch, type SketchPreview, type LoopSectionSource } from "./schema";
import { lineSectionDraft, lineSectionPreview, lineSectionProject, lineSectionRequest, lineSectionSketch } from "./sketchSectionLoop.fixture";
import { modelLineSectionSelection, topologySourceKey } from "./topology";
import { moveEntity, moveHandle, mirrorSketchEntities, offsetSketchEntity, linearPatternSketchEntities, circularPatternSketchEntities,
  rectangularPatternSketchEntities, chamferSketchLines, filletSketchLines } from "./sketchGeometry";

afterEach(() => vi.unstubAllGlobals());
const sourceOf = (sketch: Sketch) => sketch.constraints[0].section_source as LoopSectionSource;
function respond(value: SketchPreview, project = lineSectionProject()) {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ project, result: value })));
  vi.stubGlobal("fetch", fetcher); return fetcher;
}
describe("four LINE model Section group", () => {
  it("round-trips the group with ordinary line consumers and reference constraints", () => {
    const sketch = lineSectionSketch();
    for (const entity of [...sketch.entities]) {
      if (entity.type !== "line") throw new Error("Expected a Section LINE");
      sketch.entities.push({ ...entity, entity_id: `consumer-${entity.entity_id}`, construction: false });
      sketch.constraints.push({ constraint_id: `equal-${entity.entity_id}`, kind: "equal", entity_ids: [entity.entity_id, `consumer-${entity.entity_id}`],
        driving: true, value: null, positions: null });
    }
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(sketch)))).toEqual(sketch);
    const project = lineSectionProject(); project.sketches.push(sketch); project.geometry!.sketch_reports.push(lineSectionPreview(sketch).report);
    expect(parseProject(project).sketches.at(-1)).toEqual(sketch);
  });
  it.each(["components-order", "endpoints-order", "entity-order", "duplicate-face", "duplicate-edge", "duplicate-axis", "duplicate-ref",
    "missing-endpoint", "disconnected", "parent-key", "parent-role-overlap", "shared-coordinate", "third-type", "unknown-field"]) ("rejects malformed %s", (fault) => {
    const sketch = lineSectionSketch(), source = sourceOf(sketch);
    if (fault === "components-order") source.components.reverse();
    if (fault === "endpoints-order") source.endpoints.reverse();
    if (fault === "entity-order") sketch.constraints[0].entity_ids.reverse();
    if (fault === "duplicate-face") source.components[3].source_face_key = source.components[0].source_face_key;
    if (fault === "duplicate-edge") source.components[3].component_source_key = source.components[0].component_source_key;
    if (fault === "duplicate-axis") source.endpoints[3].source_axial_edge_key = source.endpoints[0].source_axial_edge_key;
    if (fault === "duplicate-ref") source.components[3].reference_id = source.components[0].reference_id;
    if (fault === "missing-endpoint") source.endpoints.pop();
    if (fault === "disconnected") source.components[3].endpoint_source_keys = [...source.components[0].endpoint_source_keys];
    if (fault === "parent-key") source.components[3].component_source_key = source.endpoints[0].source_axial_edge_key;
    if (fault === "parent-role-overlap") source.endpoints[0].source_axial_edge_key = source.components[0].source_face_key;
    if (fault === "shared-coordinate" && sketch.entities[3].type === "line") sketch.entities[3].start[0] += 1e-10;
    if (fault === "third-type") sketch.entities[3] = { entity_id: sketch.entities[3].entity_id, type: "circle", center: [0, 0], radius: 1, construction: true };
    if (fault === "unknown-field") Object.assign(source, { source_face_key: source.components[0].source_face_key });
    if (fault === "parent-role-overlap") {
      // Both parent sets stay internally unique, but a Face cannot also author an axial Edge.
      const project = lineSectionProject(); project.sketches.push(sketch);
      let projectAccepted = true;
      try { parseProject(project); } catch { projectAccepted = false; }
      expect([sketchSchema.safeParse(sketch).success, projectAccepted]).toEqual([false, false]);
    } else expect(sketchSchema.safeParse(sketch).success).toBe(false);
  });
  it.each([0, 1, 2, 3])("protects all geometry and handles for member %i and deletes its entire group", (index) => {
    const sketch = lineSectionSketch(), entity = sketch.entities[index];
    expect(isProjectedEntity(sketch, entity.entity_id)).toBe(true);
    expect(moveEntity(entity, [2, 3], sketch)).toBe(entity);
    for (const key of ["start", "end"] as const) expect(moveHandle(entity, key, [1, 2], sketch)).toBe(entity);
    const free: Sketch = { ...sketch, entities: [...sketch.entities, { entity_id: "axis", type: "line", start: [0, 0], end: [0, 20], construction: true }] };
    for (const attempt of [mirrorSketchEntities(free, [entity.entity_id], "axis"), offsetSketchEntity(free, entity.entity_id, 2),
      linearPatternSketchEntities(free, [entity.entity_id], 2, [1, 1]), circularPatternSketchEntities(free, [entity.entity_id], 2, [0, 0], 90),
      rectangularPatternSketchEntities(free, [entity.entity_id], 2, 2, [1, 1]), chamferSketchLines(free, [entity.entity_id, "axis"], 1, 1),
      filletSketchLines(free, [entity.entity_id, "axis"], 1)]) expect(attempt).toHaveProperty("error", projectionLockedMessage);
    const changed = structuredClone(sketch); if (changed.entities[index].type === "line") changed.entities[index].end[0]++;
    expect(projectionGeometryUnchanged(sketch, changed)).toBe(false);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, entities: sketch.entities.filter((_, i) => i !== index), constraints: [] })).toBe(false);
    expect(projectionGeometryUnchanged(sketch, { ...sketch, constraints: [] })).toBe(false);
    const toggled = { ...sketch, entities: sketch.entities.map((item, i) => i === index && item.type === "line" ? { ...item, construction: false } : item) };
    expect(projectionGeometryUnchanged(sketch, toggled)).toBe(true);
    const removed = removeSketchEntities(free, [entity.entity_id]);
    expect(removed.entities.map((item) => item.entity_id)).toEqual(["axis"]); expect(removed.constraints).toEqual([]);
    expect(projectionGeometryUnchanged(free, removed)).toBe(true);
  });
  it("uses Python reference hashes to collect all four current authored sides regardless of enumeration or dimensions", async () => {
    const project = lineSectionProject(), draft = lineSectionDraft(), selection = { designVersion: 1, partId: "native-instance", partName: "", reference: project.geometry!.parts[0].topology_refs[2] };
    const expected = { ...lineSectionRequest, constraint_id: undefined, face_references: lineSectionRequest.face_references.map(({ reference_id, fingerprint }) => ({ reference_id, fingerprint })) };
    expect(await modelLineSectionSelection(project, selection, draft)).toEqual(expected);
    project.sketches[0].entities.reverse(); project.geometry!.parts[0].topology_refs.reverse();
    if (project.sketches[0].entities[0].type === "line") project.sketches[0].entities[0].start[0] += 17;
    expect(await modelLineSectionSelection(project, selection, draft)).toEqual(expected);
    expect(await topologySourceKey("prism", "root", "source", ["2026-10-15T00:00:00Z", "2026-10-15T00:00:00Z"], "entity", "side_0", "side"))
      .toBe("topo_2bb928fa0db3916e699ff13f9925dc7057863dce8f48d8cde2552c8f8ce7746c");
  });
  it.each(["missing", "ambiguous", "duplicate", "stale-version", "unselectable", "cap", "wrong-creator", "nested", "derived", "duplicate-group"])
    ("refuses automatic capture for %s", async (fault) => {
      const project = lineSectionProject(), draft = fault === "duplicate-group" ? lineSectionSketch() : lineSectionDraft();
      const references = project.geometry!.parts[0].topology_refs, selection = { designVersion: 1, partId: "native-instance", partName: "", reference: structuredClone(references[0]) };
      if (fault === "missing") references.pop();
      if (fault === "ambiguous") references[3].source_status = "ambiguous";
      if (fault === "duplicate") references.push({ ...references[3] });
      if (fault === "stale-version") references[3].design_version = 2;
      if (fault === "unselectable") references[3].selectable = false;
      if (fault === "cap") references[0].source_keys = [`topo_${"f".repeat(64)}`];
      if (fault === "wrong-creator") project.features[0].created_at = "recreated";
      if (fault === "nested") project.instances[0].parent_instance_id = "parent";
      if (fault === "derived") project.sketches[0].constraints = lineSectionSketch().constraints;
      expect(await modelLineSectionSelection(project, selection, draft)).toBeNull();
    });
  it("accepts canonical full Sketch +4/+1 with arbitrarily ordered request face pairs", async () => {
    const fetcher = respond(lineSectionPreview()), request = { ...lineSectionRequest, face_references: [...lineSectionRequest.face_references].reverse() };
    const result = await previewSketch(lineSectionProject().id, 1, lineSectionDraft(), undefined, undefined, request);
    expect(result.sketch).toEqual(lineSectionSketch());
    expect(JSON.parse(fetcher.mock.calls[0][1].body).arguments.section).toEqual(request);
    respond(lineSectionPreview());
    await expect(previewSketch(lineSectionProject().id, 1, lineSectionSketch())).resolves.toHaveProperty("sketch", lineSectionSketch());
  });
  it.each([false, true])("audits the actual tilted target frame without flattening its LINE coordinates, flattened=%s", async (flattened) => {
    const project = lineSectionProject(), sketch = lineSectionSketch(), angle = 8 * Math.PI / 180;
    project.part_definitions[0].datums[0].pose.rotation_xyzw = [Math.sin(angle / 2), 0, 0, Math.cos(angle / 2)];
    // Independent X-axis rotation: the y-axis section spans 8/cos(angle) in target UV.
    for (const entity of sketch.entities) if (entity.type === "line") {
      entity.start = [entity.start[0], entity.start[1] / Math.cos(angle)];
      entity.end = [entity.end[0], entity.end[1] / Math.cos(angle)];
    }
    const preview = lineSectionPreview(sketch);
    preview.report.plane_frame!.normal = flattened ? [0, 0, 1] : [0, -Math.sin(angle), Math.cos(angle)];
    respond(preview, project);
    const result = previewSketch(project.id, 1, lineSectionDraft(), undefined, undefined, lineSectionRequest);
    if (flattened) await expect(result).rejects.toThrow("改变了目标平面坐标系");
    else {
      await expect(result).resolves.toHaveProperty("sketch", sketch);
      const selection = { designVersion: 1, partId: "native-instance", partName: "", reference: project.geometry!.parts[0].topology_refs[0] };
      expect(await modelLineSectionSelection(project, selection, lineSectionDraft())).not.toBeNull();
    }
  });
  it.each([0, 1, 2, 3])("audits reference and entity pairing for every member %i", async (index) => {
    const value = lineSectionPreview(), source = sourceOf(value.sketch!);
    source.components[index].fingerprint = "f".repeat(64);
    respond(value);
    await expect(previewSketch(lineSectionProject().id, 1, lineSectionDraft(), undefined, undefined, lineSectionRequest)).rejects.toThrow();
  });
  it.each(["missing-sketch", "wrong-count", "wrong-operation-key", "wrong-axis-key", "wrong-target-creator", "response-order", "partial-group", "wrong-type", "frame"])
    ("rejects corrupt authority %s", async (fault) => {
      const value = lineSectionPreview(), source = sourceOf(value.sketch!);
      if (fault === "missing-sketch") delete value.sketch;
      if (fault === "wrong-count") value.report.entity_count = 1;
      if (fault === "wrong-operation-key") source.components[3].component_source_key = `topo_${"f".repeat(64)}`;
      if (fault === "wrong-axis-key") source.endpoints[3].source_axial_edge_key = `topo_${"a".repeat(64)}`;
      if (fault === "wrong-target-creator") value.sketch!.created_at = value.sketch!.modified_at = "2026-11-08T00:00:00Z";
      if (fault === "response-order") value.entities.reverse();
      if (fault === "partial-group") value.sketch!.constraints[0].entity_ids.pop();
      if (fault === "wrong-type") value.entities[3] = { entity_id: value.entities[3].entity_id, type: "circle", center: [0, 0], radius: 1, construction: true };
      if (fault === "frame") value.report.plane_frame!.origin_mm[2]++;
      respond(value);
      await expect(previewSketch(lineSectionProject().id, 1, lineSectionDraft(), undefined, undefined, lineSectionRequest)).rejects.toThrow();
    });
  it("refuses a malformed request before HTTP, including a conflicting fourth entity", async () => {
    const fetcher = respond(lineSectionPreview());
    const bad = { ...lineSectionRequest, face_references: [...lineSectionRequest.face_references.slice(0, 3)] };
    expect(sketchSectionRequestSchema.safeParse(bad).success).toBe(false);
    const draft = lineSectionDraft(); draft.entities = [lineSectionSketch().entities[3]];
    await expect(previewSketch(lineSectionProject().id, 1, draft, undefined, undefined, lineSectionRequest)).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  });
});
