import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { sketchSchema, type Sketch } from "./schema";

const sketch = (): Sketch => sketchSchema.parse({
  sketch_id: "point_curve", name: "点与曲线", plane: "XY", origin: [0, 0, 0],
  entities: [
    { entity_id: "p", type: "point", position: [15, 3], construction: true },
    { entity_id: "q", type: "point", position: [2, 4], construction: true },
    { entity_id: "line", type: "line", start: [0, 0], end: [10, 0], construction: true },
    { entity_id: "other_line", type: "line", start: [0, 4], end: [10, 4], construction: true },
    authorSketchArc({ entity_id: "arc", type: "arc", start: [10, 0], through: [0, 10], end: [0, -10], construction: true }),
    { entity_id: "circle", type: "circle", center: [0, 0], radius: 10, construction: true },
  ], constraints: [], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z",
});

describe("point and curve constraint contract", () => {
  it.each(["midpoint", "point_on_line"] as const)("accepts %s with either entity order and existing fixed/distance constraints", (kind) => {
    for (const entity_ids of [["p", "line"], ["line", "p"]]) {
      const input = sketch();
      input.constraints = [
        { constraint_id: "relation", driving: true, kind, entity_ids, value: null, positions: null },
        { constraint_id: "fixed", driving: true, kind: "fixed", entity_ids: ["p"], value: null, positions: null },
        { constraint_id: "spacing", driving: true, kind: "distance", entity_ids: ["p", "q"], value: 8, positions: [0, 1] },
      ];
      expect(sketchSchema.parse(input)).toEqual(input);
    }
  });
  it("accepts major-arc midpoint but rejects arc point-on-line", () => {
    const input = sketch();
    input.constraints = [{ constraint_id: "mid", driving: true, kind: "midpoint", entity_ids: ["arc", "p"], value: null, positions: null }];
    expect(sketchSchema.parse(input)).toEqual(input);
    input.constraints[0].kind = "point_on_line";
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
  it.each(["midpoint", "point_on_line"] as const)("rejects %s malformed pair and parameters", (kind) => {
    for (const entity_ids of [["p"], ["p", "q"], ["line", "other_line"], ["p", "circle"], ["p", "missing"], ["p", "p"], ["p", "line", "arc"]]) {
      const input = sketch();
      input.constraints = [{ constraint_id: "bad", driving: true, kind, entity_ids, value: null, positions: null }];
      expect(sketchSchema.safeParse(input).success, entity_ids.join(",")).toBe(false);
    }
    for (const parameters of [{ value: 0, positions: null }, { value: null, positions: [0.5, 0.5] }]) {
      const input = sketch();
      expect(sketchSchema.safeParse({ ...input, constraints: [{ constraint_id: "bad", driving: true, kind, entity_ids: ["p", "line"], ...parameters }] }).success).toBe(false);
    }
  });
});
