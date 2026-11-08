import { describe, expect, it } from "vitest";
import { sketchSchema } from "./schema";

const sketch = () => sketchSchema.parse({
  sketch_id: "spline-sketch", name: "周期样条", plane: "XY", origin: [0, 0, 0],
  entities: [{ entity_id: "spline", type: "spline", control_points: [[10, 0], [0, 10], [-10, 0], [0, -10]], construction: false }],
  constraints: [{ constraint_id: "fixed-spline", kind: "fixed", entity_ids: ["spline"], value: null, positions: null }],
  created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});

describe("periodic spline sketch contract", () => {
  it("accepts a fixed closed spline with four distinct control points", () => {
    expect(sketch().entities[0]).toMatchObject({ type: "spline", control_points: [[10, 0], [0, 10], [-10, 0], [0, -10]] });
  });
  it.each([
    { control_points: [[10, 0], [0, 10], [-10, 0]] },
    { control_points: [[10, 0], [0, 10], [-10, 0], [0, 10]] },
    { control_points: [[10, 0], [0, 10], [-10, 0], [0, 10001]] },
  ])("rejects too few, repeated or out-of-range control points %#", ({ control_points }) => {
    const input = sketch();
    Object.assign(input.entities[0], { control_points });
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
  it("rejects constraints other than fixed", () => {
    const input = sketch();
    input.constraints[0] = { ...input.constraints[0], kind: "length", value: 20 };
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
});
