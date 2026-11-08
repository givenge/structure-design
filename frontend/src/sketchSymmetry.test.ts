import { authorSketchArc } from "./sketchGeometry";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import SketchCanvas from "./SketchCanvas";
import { sketchSchema, type Sketch, type SketchPreview } from "./schema";
import { projectFixture } from "./schema.fixture";

const sketch = () => ({
  sketch_id: "symmetry", name: "两锚点对称", plane: "XY", origin: [0, 0, 0],
  entities: [
    { entity_id: "a", type: "point", position: [4, 6], construction: true },
    { entity_id: "b", type: "point", position: [-2, -2], construction: true },
    { entity_id: "center", type: "point", position: [1, 2], construction: true },
    { entity_id: "axis", type: "line", start: [1, -2], end: [5, 1], construction: true },
    { entity_id: "line", type: "line", start: [1, 2], end: [9, 10], construction: true },
    authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: true }),
    { entity_id: "circle", type: "circle", center: [2, 3], radius: 5, construction: true },
    { entity_id: "other_circle", type: "circle", center: [0, 1], radius: 2, construction: true },
  ], constraints: [], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z",
});
const relation = (entity_ids = ["a", "b", "center"], positions: number[] | null = [1, 0]) => ({
  constraint_id: "sym", driving: true, kind: "symmetry", entity_ids, value: null, positions,
});
const input = (constraint = relation()) => ({ ...sketch(), constraints: [constraint] });
afterEach(() => { vi.unstubAllGlobals(); vi.resetModules(); });

describe("symmetry three-role sketch contract", () => {
  it.each([
    ["a", "b", "center"], ["a", "line", "axis"], ["line", "arc", "center"],
    ["arc", "circle", "axis"], ["circle", "other_circle", "center"],
  ])("accepts ordered A/B/basis roles %s/%s/%s with only two anchor parameters", (a, b, basis) => {
    const source = input(relation([a, b, basis], [0.25, 0.75]));
    expect(sketchSchema.parse(source).constraints).toEqual(source.constraints);
    expect(sketchSchema.parse(input(relation([b, a, basis], [0.75, 0.25]))).constraints[0].entity_ids).toEqual([b, a, basis]);
  });
  it("keeps the omitted anchor pair default explicit at consumers and does not add a value", () => {
    expect(sketchSchema.parse(input(relation(["line", "arc", "center"], null))).constraints[0]).toEqual(relation(["line", "arc", "center"], null));
  });
  it.each(["line", "arc"])("allows the same %s in A/B only for different parameters and a distinct basis", (curve) => {
    expect(sketchSchema.parse(input(relation([curve, curve, "center"], [0.25, 0.75]))).constraints[0].entity_ids).toEqual([curve, curve, "center"]);
    expect(sketchSchema.parse(input(relation([curve, curve, "axis"], null))).constraints[0].positions).toBeNull();
  });
  it("rejects repeated center/ignored-parameter anchors and invalid basis roles", () => {
    for (const ids of [["a", "b", "a"], ["a", "a", "center"], ["circle", "circle", "center"],
      ["a", "b", "arc"], ["a", "b", "circle"], ["a", "missing", "center"], [], ["a"], ["a", "b"], ["a", "b", "center", "axis"]])
      expect(sketchSchema.safeParse(input(relation(ids))).success, ids.join(",")).toBe(false);
    for (const curve of ["line", "arc"])
      expect(sketchSchema.safeParse(input(relation([curve, curve, "center"], [0.5, 0.5]))).success).toBe(false);
  });
  it("rejects dimensions and invalid anchor parameter counts or bounds", () => {
    for (const patch of [{ value: 0 }, { value: 10 }, { positions: [0, 1, 0.5] },
      { positions: [-0.01, 1] }, { positions: [0, 1.01] }, { positions: [NaN, 0] }, { positions: [0, Infinity] }])
      expect(sketchSchema.safeParse({ ...sketch(), constraints: [{ ...relation(), ...patch }] }).success).toBe(false);
  });
  it("preserves the unique reference and full-circle point rules for old kinds", () => {
    for (const kind of ["distance", "horizontal_distance", "vertical_distance", "tangent", "concentric"])
      expect(sketchSchema.safeParse({ ...sketch(), constraints: [{ ...relation(["line", "line"]), kind, value: 1 }] }).success).toBe(false);
    expect(sketchSchema.safeParse({ ...sketch(), constraints: [{ ...relation(["circle", "a"]), kind: "distance", value: 2 }] }).success).toBe(false);
  });
  it("accepts a valid short infinite axis but rejects the dedicated symmetry degeneration boundary", () => {
    for (const [length, origin, valid] of [[1e-8, 9000, true], [1e-9, 0, false], [5e-10, 9000, false]] as const) {
      const source = input(relation(["a", "b", "axis"]));
      source.entities[3] = { entity_id: "axis", type: "line", start: [origin, origin], end: [origin + length, origin], construction: true };
      expect(sketchSchema.safeParse(source).success).toBe(valid);
      expect(sketchSchema.safeParse({ ...source, constraints: [] }).success).toBe(true);
    }
  });
});

describe("symmetry annotation roles", () => {
  const render = (source: ReturnType<typeof input>, solvedEntities?: Sketch["entities"]) => renderToStaticMarkup(createElement(SketchCanvas, {
    sketch: source as unknown as Sketch, disabled: false, onChange: () => {}, selectedEntityIds: [],
    onSelectEntities: () => {}, selectedConstraintId: null, onSelectConstraint: () => {}, solvedEntities,
  }));
  it("shows the actual two line parameter anchors and point center with a selectable relation", () => {
    const markup = render(input(relation(["line", "line", "center"], [0.25, 0.75])));
    expect(markup).toContain('aria-label="草图标注 1 两锚点对称"');
    expect(markup).toMatch(/<circle[^>]*cx="3"[^>]*cy="-4"[^>]*class="sketch-symmetry-anchor"/);
    expect(markup).toMatch(/<circle[^>]*cx="7"[^>]*cy="-8"[^>]*class="sketch-symmetry-anchor"/);
    expect(markup).toMatch(/<circle[^>]*cx="1"[^>]*cy="-2"[^>]*class="sketch-symmetry-center"/);
  });
  it("uses circle centers rather than their ignored parameter seam and shows the infinite axis", () => {
    const markup = render(input(relation(["circle", "other_circle", "axis"], [0.25, 0.75])));
    expect(markup).toMatch(/<circle[^>]*cx="2"[^>]*cy="-3"[^>]*class="sketch-symmetry-anchor"/);
    expect(markup).toMatch(/<circle[^>]*cx="0"[^>]*cy="-1"[^>]*class="sketch-symmetry-anchor"/);
    expect(markup).toContain("sketch-symmetry-axis");
    expect(markup).not.toContain("两锚点对称 0 mm");
  });
  it("keeps coincident anchors selectable and displays directed arc parameters", () => {
    const source = input(relation(["a", "b", "center"]));
    source.entities[1] = { ...source.entities[0], entity_id: "b" };
    expect(render(source)).toContain('aria-label="草图标注 1 两锚点对称"');
    const markup = render(input(relation(["arc", "a", "center"], [0.5, 0])));
    expect(markup).toMatch(/<circle[^>]*cx="[^\"]*"[^>]*cy="-5"[^>]*class="sketch-symmetry-anchor"/);
  });
  it("shows same-version solver anchors instead of the unadopted author coordinates", () => {
    const source = input(relation(["circle", "other_circle", "center"]));
    const solved = structuredClone(source.entities) as Sketch["entities"];
    if (solved[7].type !== "circle" || solved[2].type !== "point") throw new Error("Expected circle and point");
    solved[7].center = [4, 5]; solved[2].position = [3, 4];
    const markup = render(source, solved);
    expect(markup).toMatch(/<circle[^>]*cx="4"[^>]*cy="-5"[^>]*class="sketch-symmetry-anchor"/);
    expect(markup).toMatch(/<circle[^>]*cx="3"[^>]*cy="-4"[^>]*class="sketch-symmetry-center"/);
  });
});

describe("symmetry versioned preview client", () => {
  it("transports three original role references and only the two parameters without inventing dimensions", async () => {
    const source = input(relation(["line", "line", "center"], [0.25, 0.75])) as unknown as Sketch;
    const project = { ...projectFixture(), id: "project/1" };
    const result: SketchPreview = { source_version: 1, report: {
      sketch_id: "symmetry", plane: "XY", origin: [0, 0, 0], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "underconstrained", degrees_of_freedom: 23,
      redundant_constraints: 0, entity_count: 8, constraint_count: 1, wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [],
    }, entities: source.entities };
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ project, result })));
    vi.stubGlobal("fetch", fetcher);
    const { previewSketch } = await import("./api");
    expect(await previewSketch(project.id, 1, source)).toEqual(result);
    expect(JSON.parse(fetcher.mock.calls[0][1].body).arguments.sketch.constraints).toEqual(source.constraints);
  });
});
