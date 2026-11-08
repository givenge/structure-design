import { describe, expect, it } from "vitest";
import { sketchSchema } from "./schema";

const sketch = (ellipse = { entity_id: "oval", type: "ellipse", center: [2, 3], major_radius: 10,
  minor_radius: 5, rotation_degrees: 30, construction: false }) => sketchSchema.parse({
  sketch_id: "ellipse-sketch", name: "椭圆", plane: "XY", origin: [0, 0, 0], entities: [ellipse],
  constraints: [{ constraint_id: "fixed-oval", kind: "fixed", entity_ids: ["oval"], value: null, positions: null }],
  created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});

describe("ellipse sketch contract", () => {
  it("accepts a rotated full ellipse with a fixed constraint", () => {
    expect(sketch().entities[0]).toMatchObject({ type: "ellipse", major_radius: 10, minor_radius: 5, rotation_degrees: 30 });
  });
  it.each([
    { major_radius: 5, minor_radius: 5 },
    { major_radius: 4, minor_radius: 5 },
    { major_radius: 10001, minor_radius: 5 },
    { major_radius: 10, minor_radius: 5, rotation_degrees: 361 },
  ])("rejects invalid ellipse parameters %#", (values) => {
    const input = sketch();
    Object.assign(input.entities[0], values);
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
  it.each([
    { name: "below", major_radius: 8 + 5e-10, accepted: false },
    { name: "at", major_radius: 8 + 1e-9, accepted: false },
    { name: "above", major_radius: 8 + 2e-9, accepted: true },
  ])("checks the major-axis gap $name the backend 1e-9 boundary", ({ major_radius, accepted }) => {
    const input = sketch();
    Object.assign(input.entities[0], { major_radius, minor_radius: 8 });
    expect(sketchSchema.safeParse(input).success).toBe(accepted);
  });
  it("rejects unsupported ellipse constraints", () => {
    const input = sketch();
    input.constraints[0] = { ...input.constraints[0], kind: "length", value: 10 };
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
});
