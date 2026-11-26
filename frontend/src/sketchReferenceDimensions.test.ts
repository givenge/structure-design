import { authorSketchArc } from "./sketchGeometry";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import SketchCanvas from "./SketchCanvas";
import { projectFixture } from "./schema.fixture";
import { parseProject, sketchSchema, sketchSolveReportSchema, type Sketch } from "./schema";

const source = () => ({
  sketch_id: "references", name: "参考尺寸", plane: "XY", origin: [0, 0, 0],
  entities: [
    { entity_id: "a", type: "point", position: [2, 3], construction: true },
    { entity_id: "b", type: "point", position: [-4, 3], construction: true },
    { entity_id: "line", type: "line", start: [0, 0], end: [10, 0], construction: true },
    { entity_id: "other", type: "line", start: [0, 0], end: [0, 10], construction: true },
    authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: true }),
    { entity_id: "circle", type: "circle", center: [2, 3], radius: 5, construction: true },
  ], constraints: [], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z",
});
const reference = (kind = "length", entity_ids = ["line"], positions: number[] | null = null) => ({
  constraint_id: "ref", kind, entity_ids, value: null, positions, driving: false,
});
const report = (reference_dimensions: unknown[] = []) => ({
  sketch_id: "references", plane: "XY", origin: [0, 0, 0], plane_frame: null,
  datum_definition_id: null, datum_id: null, status: "underconstrained", degrees_of_freedom: 20,
  redundant_constraints: 0, entity_count: 6, constraint_count: 1, wire_count: 0, closed_wire_count: 0,
  diagnostics: [], reference_dimensions,
});
afterEach(() => { vi.unstubAllGlobals(); vi.resetModules(); });

describe("reference dimensions contract", () => {
  it("keeps omitted driving true for existing dimensions", () => {
    const { driving: _, ...constraint } = { ...reference(), value: 10 };
    expect(sketchSchema.parse({ ...source(), constraints: [constraint] }).constraints[0]).toMatchObject({ driving: true, value: 10 });
  });
  it.each([
    ["length", ["line"]], ["radius", ["circle"]], ["diameter", ["arc"]],
    ["distance", ["a", "b"]], ["horizontal_distance", ["a", "b"]], ["vertical_distance", ["a", "b"]],
    ["angle", ["line", "other"]], ["orientation", ["line"]], ["arc_angle", ["arc"]],
  ])("accepts null-valued non-driving %s with the existing entity semantics", (kind, ids) => {
    expect(sketchSchema.parse({ ...source(), constraints: [reference(kind, ids)] }).constraints[0])
      .toMatchObject({ driving: false, kind, value: null, entity_ids: ids });
  });
  it.each([0, 10, -2])("rejects a reference target value %s", (value) => {
    expect(sketchSchema.safeParse({ ...source(), constraints: [{ ...reference(), value }] }).success).toBe(false);
  });
  it.each(["false", 0, 1, null])("rejects non-boolean driving %s", (driving) => {
    expect(sketchSchema.safeParse({ ...source(), constraints: [{ ...reference(), value: 10, driving }] }).success).toBe(false);
  });
  it.each(["fixed", "fixed_point", "horizontal", "equal", "symmetry"])("rejects reference mode for %s", (kind) => {
    const entity_ids = kind === "equal" ? ["line", "other"] : kind === "symmetry" ? ["a", "b", "line"] : ["line"];
    expect(sketchSchema.safeParse({ ...source(), constraints: [{ ...reference(kind, entity_ids), value: kind === "fixed_point" ? 0.5 : null }] }).success).toBe(false);
  });
  it("rejects a client-supplied measurement cache", () => {
    expect(sketchSchema.safeParse({ ...source(), constraints: [{ ...reference(), value: 10, driving: true, measured_value: 10 }] }).success).toBe(false);
  });
  it("preserves reference parameter order and existing duplicate/whole-circle point guards", () => {
    const constraint = reference("horizontal_distance", ["b", "a"], [0.25, 0.75]);
    expect(sketchSchema.parse({ ...source(), constraints: [constraint] }).constraints[0]).toMatchObject(constraint);
    for (const entity_ids of [["line", "line"], ["circle", "a"]])
      expect(sketchSchema.safeParse({ ...source(), constraints: [reference("distance", entity_ids)] }).success).toBe(false);
  });
});

describe("reference measurements report", () => {
  it("defaults old reports to no measurements", () => {
    const { reference_dimensions: _, ...old } = report();
    expect(sketchSolveReportSchema.parse(old)).toMatchObject({ reference_dimensions: [] });
  });
  it.each([0, -6, 4.5])("retains finite signed measurement %s", (value) => {
    expect(sketchSolveReportSchema.parse(report([{ constraint_id: "ref", kind: "horizontal_distance", value }])).reference_dimensions)
      .toEqual([{ constraint_id: "ref", kind: "horizontal_distance", value }]);
  });
  it.each([
    [{ constraint_id: "ref", kind: "fixed", value: 1 }],
    [{ constraint_id: "ref", kind: "length", value: NaN }],
    [{ constraint_id: "ref", kind: "length", value: Infinity }],
    [{ constraint_id: "ref", kind: "length", value: 1 }, { constraint_id: "ref", kind: "length", value: 2 }],
  ])("rejects invalid or duplicate measured rows %#", (...reference_dimensions) => {
    expect(sketchSolveReportSchema.safeParse(report(reference_dimensions)).success).toBe(false);
  });
  it("rejects measurement rows on failed reports", () => {
    expect(sketchSolveReportSchema.safeParse({ ...report([{ constraint_id: "ref", kind: "length", value: 6 }]), status: "contradictory" }).success).toBe(false);
  });
});

describe("reference preview source binding", () => {
  const requestSource = () => sketchSchema.parse({ ...source(), constraints: [reference()] });
  const result = (rows = [{ constraint_id: "ref", kind: "length", value: 6 }]) => ({
    source_version: 1, report: report(rows), entities: source().entities.map((entity) => entity.entity_id === "line"
      ? { ...entity, end: [6, 0] } : entity),
  });
  const respond = (preview: unknown) => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ project: projectFixture(), result: preview })));
    vi.stubGlobal("fetch", fetcher); return fetcher;
  };
  it("sends only reference input and accepts the exact server measured set", async () => {
    const sketch = requestSource(), fetcher = respond(result());
    const { previewSketch } = await import("./api");
    const preview = await previewSketch(projectFixture().id, 1, sketch);
    expect(preview.report.reference_dimensions).toEqual([{ constraint_id: "ref", kind: "length", value: 6 }]);
    const body = JSON.parse(fetcher.mock.calls[0][1].body);
    expect(body.arguments.sketch.constraints).toEqual(sketch.constraints);
    expect(body.arguments.sketch.constraints[0]).not.toHaveProperty("measured_value");
  });
  it.each([
    [], [{ constraint_id: "unknown", kind: "length", value: 6 }], [{ constraint_id: "ref", kind: "radius", value: 6 }],
    [{ constraint_id: "ref", kind: "length", value: 6 }, { constraint_id: "extra", kind: "length", value: 3 }],
  ])("rejects missing, extra or mismatched measurement rows %#", async (...rows) => {
    const sketch = requestSource(); respond(result(rows)); const { previewSketch } = await import("./api");
    await expect(previewSketch(projectFixture().id, 1, sketch)).rejects.toThrow();
  });
});

describe("reference annotations use current solved geometry", () => {
  const render = (value?: number) => {
    const sketch = { ...source(), constraints: [reference()] };
    const solvedEntities = value === undefined ? undefined : sketch.entities.map((entity) => entity.entity_id === "line" ? { ...entity, end: [6, 0] } : entity);
    return renderToStaticMarkup(createElement(SketchCanvas, {
      sketch: sketch as unknown as Sketch, disabled: false, onChange: () => {}, selectedEntityIds: [], onSelectEntities: () => {},
      selectedConstraintId: null, onSelectConstraint: () => {}, solvedEntities: solvedEntities as Sketch["entities"] | undefined,
      referenceDimensions: value === undefined ? undefined : [{ constraint_id: "ref", kind: "length", value }],
    } as Parameters<typeof SketchCanvas>[0]));
  };
  it("labels real measured length rather than the authored length or nominal target", () => {
    const markup = render(6);
    expect(markup).toContain("REF"); expect(markup).toContain("6 mm"); expect(markup).not.toContain("10 mm");
    expect(markup).toContain('d="M 0 0 L 6 0"');
  });
  it("clears a stale measurement when there is no matching preview", () => {
    expect(render()).toContain("REF"); expect(render()).toContain("未求解");
  });
  it.each([true, false])("keeps simultaneous point, circle and arc labels apart with driving-first=%s", (drivingFirst) => {
    const entities = [
      { entity_id: "a", type: "point", position: [0, 0], construction: true },
      { entity_id: "b", type: "point", position: [0, 0], construction: true },
      { entity_id: "circle", type: "circle", center: [0, 0], radius: 5, construction: true },
      authorSketchArc({ entity_id: "arc", type: "arc", start: [6, 20], through: [0, 26], end: [-6, 20], construction: true }),
    ];
    const dimensions = [
      ["distance", ["a", "b"], 0], ["horizontal_distance", ["a", "b"], 0], ["vertical_distance", ["a", "b"], 0],
      ["radius", ["circle"], 5], ["diameter", ["circle"], 10], ["length", ["circle"], 10 * Math.PI],
      ["length", ["arc"], 6 * Math.PI], ["arc_angle", ["arc"], -180],
    ] as const;
    const driving = entities.map((entity) => ({ ...reference("fixed", [entity.entity_id]), constraint_id: `fixed_${entity.entity_id}`, driving: true }));
    const references = dimensions.map(([kind, ids], index) => ({ ...reference(kind, [...ids]), constraint_id: `ref_${index}` }));
    const constraints = drivingFirst ? [...driving, ...references] : [...references, ...driving];
    const sketch = { ...source(), entities, constraints } as unknown as Sketch;
    const markup = renderToStaticMarkup(createElement(SketchCanvas, {
      sketch, disabled: false, onChange: () => {}, selectedEntityIds: [], onSelectEntities: () => {},
      selectedConstraintId: null, onSelectConstraint: () => {}, solvedEntities: sketch.entities,
      referenceDimensions: dimensions.map(([kind, , value], index) => ({ constraint_id: `ref_${index}`, kind, value })),
    }));
    const view = markup.match(/viewBox="([^"]+)"/)![1].split(" ").map(Number);
    const boxes = [...markup.matchAll(/<g[^>]*class="sketch-dimension[^"]*"[^>]*><rect x="([^"]+)" y="([^"]+)" width="([^"]+)" height="([^"]+)"/g)]
      .map((match) => { const [x, y, width, height] = match.slice(1).map(Number); return { x, y, right: x + width, bottom: y + height }; });
    expect(boxes).toHaveLength(12);
    boxes.forEach((box, index) => {
      expect(box.x).toBeGreaterThanOrEqual(view[0]); expect(box.y).toBeGreaterThanOrEqual(view[1]);
      expect(box.right).toBeLessThanOrEqual(view[0] + view[2]); expect(box.bottom).toBeLessThanOrEqual(view[1] + view[3]);
      for (const other of boxes.slice(0, index))
        expect(box.x >= other.right || box.right <= other.x || box.y >= other.bottom || box.bottom <= other.y).toBe(true);
    });
  });
});

describe("reference dimensions saved version and draft protection", () => {
  const project = () => {
    const value = projectFixture();
    return { ...value, sketches: [{ ...source(), constraints: [reference()] }],
      geometry: { ...value.geometry!, sketch_reports: [report([{ constraint_id: "ref", kind: "length", value: 6 }])] } };
  };
  it("reads a saved measurement only with the matching source set and version", () => {
    expect(parseProject(project()).geometry!.sketch_reports[0].reference_dimensions[0].value).toBe(6);
    expect(() => parseProject({ ...project(), current_version: 2 })).toThrow();
  });
  it("rejects a missing, incomplete or mismatched saved report", () => {
    const valid = project();
    for (const sketch_reports of [[], [report()], [report([{ constraint_id: "ref", kind: "radius", value: 6 }])]])
      expect(() => parseProject({ ...valid, geometry: { ...valid.geometry, sketch_reports } })).toThrow();
  });
  it("rejects all orphan reports for a deleted source and accepts an empty evaluated set", () => {
    const valid = project();
    expect(() => parseProject({ ...valid, sketches: [] })).toThrow();
    expect(() => parseProject({ ...valid, sketches: [], geometry: { ...valid.geometry, sketch_reports: [report()] } })).toThrow("草图求解报告必须完整匹配");
    expect(() => parseProject({ ...valid, sketches: [], geometry: { ...valid.geometry, sketch_reports: [] } })).not.toThrow();
  });
  it("stores reference input, original parameter order and undo history without measurement output", async () => {
    const items = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (key: string) => items.get(key) ?? null, setItem: (key: string, value: string) => items.set(key, value) });
    const { writeDraft, readDraft } = await import("./draftHistory");
    const sketch = sketchSchema.parse({ ...source(), constraints: [reference("horizontal_distance", ["b", "a"], [0.25, 0.75])] });
    const changes = [{ tool: "update_sketch", arguments: { sketch }, label: "参考尺寸" }];
    writeDraft({ userId: "reference-user", projectId: "reference-project", baseVersion: 1, retryKey: crypto.randomUUID(), changes, undo: [changes, []], redo: [changes] }, null);
    const saved = readDraft("reference-user", "reference-project")!;
    expect(saved.changes).toEqual(changes); expect(saved.undo).toEqual([changes, []]); expect(saved.redo).toEqual([changes]);
    const serialized = JSON.stringify(saved);
    expect(serialized).toContain('"driving":false'); expect(serialized).not.toContain("reference_dimensions"); expect(serialized).not.toContain("measured_value");
  });
});
