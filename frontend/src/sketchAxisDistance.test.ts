import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { sketchSchema } from "./schema";
import { entityPoint } from "./sketchGeometry";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import SketchCanvas from "./SketchCanvas";

const sketch = () => ({
  sketch_id: "axis", name: "轴向距离", plane: "XY", origin: [0, 0, 0],
  entities: [
    { entity_id: "point", type: "point", position: [8, 5], construction: true },
    { entity_id: "line", type: "line", start: [1, 2], end: [7, 10], construction: true },
    authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: true }),
    { entity_id: "circle", type: "circle", center: [0, 0], radius: 5, construction: true },
  ], constraints: [], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z",
});
const constraint = (kind: string, value: number | null = -3, entity_ids = ["line", "point"], positions: number[] | null = [1, 0]) => ({
  constraint_id: "axis_dimension", driving: true, kind, entity_ids, value, positions,
});

describe("signed sketch axis distance contract", () => {
  it.each(["horizontal_distance", "vertical_distance"])("accepts %s positive, negative and zero values with ordered parameter anchors", (kind) => {
    for (const value of [-6, 0, 8]) for (const positions of [null, [1, 0], [0.25, 0.75]]) {
      const input = constraint(kind, value, ["line", "point"], positions);
      expect(sketchSchema.parse({ ...sketch(), constraints: [input] }).constraints[0]).toEqual(input);
    }
  });
  it.each(["horizontal_distance", "vertical_distance"])("accepts %s point/line/arc pairs in authored order", (kind) => {
    for (const entity_ids of [["point", "line"], ["arc", "line"], ["line", "arc"], ["arc", "point"]]) {
      const input = constraint(kind, -3, entity_ids, [0.4, 0.8]);
      expect(sketchSchema.parse({ ...sketch(), constraints: [input] }).constraints[0]).toEqual(input);
    }
  });
  it.each(["horizontal_distance", "vertical_distance"])("rejects %s missing values, nonfinite values, invalid anchors and unsupported references", (kind) => {
    for (const value of [null, Infinity, -Infinity, NaN])
      expect(sketchSchema.safeParse({ ...sketch(), constraints: [constraint(kind, value)] }).success).toBe(false);
    for (const entity_ids of [[], ["line"], ["line", "line"], ["missing", "point"], ["circle", "point"], ["line", "arc", "point"]])
      expect(sketchSchema.safeParse({ ...sketch(), constraints: [constraint(kind, -3, entity_ids)] }).success).toBe(false);
    for (const positions of [[-0.01, 0], [0, 1.01], [NaN, 0], [0], [0, 1, 0]])
      expect(sketchSchema.safeParse({ ...sketch(), constraints: [constraint(kind, -3, undefined, positions)] }).success).toBe(false);
  });
  it("keeps the positive Euclidean distance contract and positions gate on other kinds", () => {
    for (const value of [-3, 0]) expect(sketchSchema.safeParse({ ...sketch(), constraints: [constraint("distance", value)] }).success).toBe(false);
    expect(sketchSchema.safeParse({ ...sketch(), constraints: [constraint("distance", 3)] }).success).toBe(true);
    expect(sketchSchema.safeParse({ ...sketch(), constraints: [constraint("fixed", null, ["line"], [1, 0])] }).success).toBe(false);
  });
  it("uses the same directed line/arc anchors for reversed IDs and exchanged positions", () => {
    const input = sketchSchema.parse({ ...sketch(), constraints: [] });
    const [point, line, arc] = input.entities;
    const at = entityPoint(line, 0.25), bt = entityPoint(arc, 0.75);
    expect(at).toEqual([2.5, 4]);
    expect(bt[0]).toBeCloseTo(-Math.SQRT1_2 * 5, 10);
    expect(bt[1]).toBeCloseTo(Math.SQRT1_2 * 5, 10);
    expect(entityPoint(point, 0.99)).toEqual([8, 5]);
    for (const axis of [0, 1]) expect(at[axis] - bt[axis]).toBe(-(bt[axis] - at[axis]));
    if (arc.type !== "arc") throw new Error("Expected arc fixture");
    const reversed = { ...arc, start: arc.end, end: arc.start };
    entityPoint(reversed, 0.25).forEach((value, axis) => expect(value).toBeCloseTo(bt[axis], 10));
  });
  it.each([["horizontal_distance", "x", -3], ["vertical_distance", "y", 0]] as const)("draws %s on its axis with perpendicular extensions and a selectable signed label", (kind, axis, value) => {
    const input = sketchSchema.parse({ ...sketch(), constraints: [constraint(kind, value)] });
    const markup = renderToStaticMarkup(createElement(SketchCanvas, { sketch: input, disabled: false,
      onChange: () => {}, selectedEntityIds: [], onSelectEntities: () => {}, selectedConstraintId: null, onSelectConstraint: () => {} }));
    const dimension = markup.match(/data-dimension-axis="[xy]" d="M ([\d.e+-]+) ([\d.e+-]+) L ([\d.e+-]+) ([\d.e+-]+)"/);
    expect(dimension).not.toBeNull();
    const [x1, y1, x2, y2] = dimension!.slice(1).map(Number);
    expect(axis === "x" ? y1 : x1).toBe(axis === "x" ? y2 : x2);
    expect(markup).toContain('class="sketch-axis-extension"');
    expect(markup).toContain(`aria-label="草图标注 1 Δ${axis.toUpperCase()} ${value} mm"`);
    expect(markup).toContain('role="button" tabindex="0"');
    const bounds = markup.match(/viewBox="([\d.e+ -]+)"/)![1].split(" ").map(Number);
    const label = markup.match(/class="sketch-dimension[^\"]*"[^>]*><rect x="([\d.e+-]+)" y="([\d.e+-]+)" width="([\d.e+-]+)" height="([\d.e+-]+)"/)!;
    const [x, y, width, height] = label.slice(1).map(Number);
    expect(x).toBeGreaterThanOrEqual(bounds[0]); expect(y).toBeGreaterThanOrEqual(bounds[1]);
    expect(x + width).toBeLessThanOrEqual(bounds[0] + bounds[2]); expect(y + height).toBeLessThanOrEqual(bounds[1] + bounds[3]);
  });
  it.each([[20, 10], [28, 14]])("keeps the twelfth zero axis label inside the fitted %s×%s view", (width, height) => {
    const input = sketchSchema.parse({ ...sketch(), entities: [
      { entity_id: "bottom", type: "line", start: [0, 0], end: [width, 0], construction: false },
      { entity_id: "top", type: "line", start: [width, height], end: [0, height], construction: false },
    ], constraints: [
      ...Array.from({ length: 11 }, (_, index) => ({ constraint_id: `fixed_${index}`, driving: true, kind: "fixed", entity_ids: ["bottom"], value: null, positions: null })),
      constraint("horizontal_distance", 0, ["top", "bottom"], [1, 0]),
    ] });
    const markup = renderToStaticMarkup(createElement(SketchCanvas, { sketch: input, disabled: false,
      onChange: () => {}, selectedEntityIds: [], onSelectEntities: () => {}, selectedConstraintId: null, onSelectConstraint: () => {} }));
    const bounds = markup.match(/viewBox="([\d.e+ -]+)"/)![1].split(" ").map(Number);
    const zero = markup.slice(markup.indexOf('aria-label="草图标注 12 ΔX 0 mm"'));
    const label = zero.match(/<rect x="([\d.e+-]+)" y="([\d.e+-]+)" width="([\d.e+-]+)" height="([\d.e+-]+)"/)!;
    const [x, y, w, h] = label.slice(1).map(Number);
    expect(x).toBeGreaterThanOrEqual(bounds[0]); expect(y).toBeGreaterThanOrEqual(bounds[1]);
    expect(x + w).toBeLessThanOrEqual(bounds[0] + bounds[2]); expect(y + h).toBeLessThanOrEqual(bounds[1] + bounds[3]);
  });
});
