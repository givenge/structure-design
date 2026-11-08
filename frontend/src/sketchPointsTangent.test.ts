import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { sketchSchema, type Sketch } from "./schema";

const sketch = (): Sketch => sketchSchema.parse({
  sketch_id: "profile", name: "端点相切", plane: "XY", origin: [0, 0, 0],
  entities: [
    { entity_id: "reference", type: "point", position: [0, 5], construction: true },
    { entity_id: "line", type: "line", start: [0, 5], end: [20, 5], construction: false },
    authorSketchArc({ entity_id: "arc", type: "arc", start: [20, 5], through: [25, 0], end: [20, -5], construction: false }),
  ],
  constraints: [
    { constraint_id: "anchor", driving: true, kind: "fixed", entity_ids: ["reference"], value: null, positions: null },
    { constraint_id: "join", driving: true, kind: "coincident", entity_ids: ["reference", "line"], value: null, positions: null },
    { constraint_id: "tangent", driving: true, kind: "tangent", entity_ids: ["line", "arc"], value: null, positions: null },
  ],
  created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z",
});

describe("reference point and tangent contract", () => {
  it("preserves construction points, directed entity order and point distance parameters", () => {
    const input = sketch();
    input.constraints.push({ constraint_id: "spacing", driving: true, kind: "distance", entity_ids: ["reference", "arc"], value: 20, positions: [0.75, 0] });
    expect(sketchSchema.parse(input)).toEqual(input);
    const point = input.entities[0];
    const { construction: _construction, ...withoutFlag } = point;
    expect(sketchSchema.parse({ ...input, entities: [withoutFlag, ...input.entities.slice(1)] }).entities[0].construction).toBe(true);
  });
  it.each([false, 0, null])("rejects non-construction point flag %s", (construction) => {
    const input = sketch();
    expect(sketchSchema.safeParse({ ...input, entities: [{ ...input.entities[0], construction }, ...input.entities.slice(1)] }).success).toBe(false);
  });
  it.each(["fixed_point", "horizontal", "radius", "tangent"] as const)("rejects %s on a reference point", (kind) => {
    const input = sketch();
    input.constraints = [{ constraint_id: "bad", driving: true, kind, entity_ids: kind === "tangent" ? ["reference", "arc"] : ["reference"],
      value: kind === "fixed_point" ? 0 : kind === "radius" ? 5 : null, positions: null }];
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
  it.each(["line-line", "circle", "missing", "duplicate", "value", "positions"])("rejects invalid tangent %s", (failure) => {
    const input = sketch();
    const tangent = input.constraints[2];
    if (failure === "line-line") {
      input.entities.push({ entity_id: "other", type: "line", start: [20, 5], end: [25, 5], construction: false });
      tangent.entity_ids = ["line", "other"];
    }
    if (failure === "circle") {
      input.entities[2] = { entity_id: "arc", type: "circle", center: [20, 0], radius: 5, construction: false };
    }
    if (failure === "missing") tangent.entity_ids[1] = "missing";
    if (failure === "duplicate") tangent.entity_ids = ["arc", "arc"];
    if (failure === "value") tangent.value = 0;
    if (failure === "positions") tangent.positions = [1, 0];
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
  it("accepts circle-circle and circle-arc tangency", () => {
    const input = sketch();
    input.entities.push(
      { entity_id: "circle", type: "circle", center: [30, 0], radius: 5, construction: false },
      { entity_id: "other", type: "circle", center: [42, 0], radius: 2, construction: false },
    );
    input.constraints[2].entity_ids = ["circle", "arc"];
    expect(sketchSchema.safeParse(input).success).toBe(true);
    input.constraints[2].entity_ids = ["circle", "other"];
    expect(sketchSchema.safeParse(input).success).toBe(true);
  });
  it.each([10000.001, Infinity, NaN])("rejects out-of-range point coordinate %s", (coordinate) => {
    const input = sketch();
    if (input.entities[0].type === "point") input.entities[0].position[0] = coordinate;
    expect(sketchSchema.safeParse(input).success).toBe(false);
  });
});
