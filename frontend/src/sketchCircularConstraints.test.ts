import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { sketchSchema } from "./schema";
import { arcGeometry } from "./sketchGeometry";

const sketch = () => sketchSchema.parse({
  sketch_id: "circular", name: "同心和直径", plane: "XY", origin: [0, 0, 0],
  entities: [
    { entity_id: "ref", type: "circle", center: [10, 8], radius: 2, construction: true },
    { entity_id: "circle", type: "circle", center: [1, 1], radius: 5, construction: false },
    authorSketchArc({ entity_id: "arc", type: "arc", start: [15, 8], through: [13, 12], end: [10, 13], construction: false }),
    authorSketchArc({ entity_id: "other_arc", type: "arc", start: [3, 0], through: [0, -3], end: [-3, 0], construction: true }),
    { entity_id: "line", type: "line", start: [0, 0], end: [4, 0], construction: true },
    { entity_id: "point", type: "point", position: [0, 0], construction: true },
  ], constraints: [], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z",
});

describe("circular constraints contract", () => {
  it.each([["ref", "circle"], ["ref", "arc"], ["arc", "other_arc"]])("accepts distinct concentric curves %s/%s in either order without equating their radii", (first, second) => {
    for (const entity_ids of [[first, second], [second, first]]) {
      const input = sketch();
      const parsed = sketchSchema.parse({ ...input, constraints: [{ constraint_id: "centers", driving: true, kind: "concentric", entity_ids, value: null, positions: null }] });
      expect(parsed.entities).toEqual(input.entities);
      expect(parsed.constraints[0]).toEqual({ constraint_id: "centers", driving: true, kind: "concentric", entity_ids, value: null, positions: null });
    }
  });
  it.each(["circle", "arc"])("accepts a positive diameter on %s alongside an existing radius", (entity) => {
    const input = sketch();
    const constraints = [
      { constraint_id: "r", driving: true, kind: "radius", entity_ids: [entity], value: 5, positions: null },
      { constraint_id: "d", driving: true, kind: "diameter", entity_ids: [entity], value: 10, positions: null },
    ];
    expect(sketchSchema.parse({ ...input, constraints }).constraints).toEqual(constraints);
  });
  it("keeps the existing circle radius bound without adding an arbitrary arc diameter bound", () => {
    const input = sketch();
    const circle = { entity_id: "large", type: "circle", center: [0, 0], radius: 10000, construction: true };
    const dimension = { constraint_id: "d", driving: true, kind: "diameter", entity_ids: ["large"], value: 20000, positions: null };
    expect(sketchSchema.parse({ ...input, entities: [circle], constraints: [dimension] }).constraints[0].value).toBe(20000);
    expect(sketchSchema.safeParse({ ...input, entities: [{ ...circle, radius: 10000.01 }], constraints: [dimension] }).success).toBe(false);
    const arc = authorSketchArc({ entity_id: "large", type: "arc", start: [-1, 0], through: [0, 0.00001], end: [1, 0], construction: true });
    expect(sketchSchema.parse({ ...input, entities: [arc], constraints: [{ ...dimension, value: 100000 }] }).constraints[0].value).toBe(100000);
  });
  it.each(["concentric", "diameter"])("rejects %s incompatible, duplicated, missing and wrong-count references", (kind) => {
    const pairs = kind === "concentric"
      ? [["ref"], ["ref", "ref"], ["ref", "missing"], ["ref", "line"], ["ref", "point"], ["arc", "circle", "ref"]]
      : [[], ["circle", "arc"], ["missing"], ["line"], ["point"]];
    for (const entity_ids of pairs) expect(sketchSchema.safeParse({ ...sketch(), constraints: [
      { constraint_id: "bad", driving: true, kind, entity_ids, value: kind === "diameter" ? 10 : null, positions: null },
    ] }).success, entity_ids.join(",")).toBe(false);
  });
  it.each(["concentric", "diameter"])("rejects %s unexpected or invalid dimensional parameters", (kind) => {
    const entity_ids = kind === "concentric" ? ["ref", "circle"] : ["arc"];
    const parameters = kind === "concentric"
      ? [{ value: 0, positions: null }, { value: 10, positions: null }, { value: null, positions: [0.5, 0.5] }]
      : [...[null, 0, -1, Infinity, NaN].map((value) => ({ value, positions: null })), { value: 10, positions: [0.5, 0.5] }];
    for (const values of parameters) expect(sketchSchema.safeParse({ ...sketch(), constraints: [
      { constraint_id: "bad", driving: true, kind, entity_ids, ...values },
    ] }).success).toBe(false);
  });
  it("uses the actual circular support radius for arc diameter, distinct from chord or bounding-box span", () => {
    const arc = sketch().entities[2];
    if (arc.type !== "arc") throw new Error("Expected arc fixture");
    const geometry = arcGeometry(arc)!;
    expect(geometry.center).toEqual([10, 8]);
    expect(2 * geometry.radius).toBeCloseTo(10, 10);
    expect(Math.hypot(arc.end[0] - arc.start[0], arc.end[1] - arc.start[1])).toBeCloseTo(Math.sqrt(50), 10);
    const clockwise = arcGeometry({ ...arc, start: arc.end, end: arc.start })!;
    expect(2 * clockwise.radius).toBeCloseTo(10, 10);
    expect(clockwise.sweep).toBeLessThan(0);
  });
});
