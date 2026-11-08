import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, entityPoint, offsetSketchEntity, type SketchPoint } from "./sketchGeometry";

const line = (entity_id: string, start: SketchPoint, end: SketchPoint, construction = false): SketchEntity =>
  ({ entity_id, type: "line", start, end, construction });
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "offset", name: "偏移", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});

describe("associative sketch offsets", () => {
  it("validates persisted offset references, signed values and driving-only flags", () => {
    const sources: SketchEntity[] = [
      line("line_a", [0, 0], [2, 0]),
      authorSketchArc({ entity_id: "arc_a", type: "arc", start: [1, 0], through: [0, 1], end: [-1, 0], construction: false }),
      { entity_id: "circle_a", type: "circle", center: [0, 0], radius: 2, construction: false },
      { entity_id: "point_a", type: "point", position: [0, 0], construction: true },
      { entity_id: "ellipse_a", type: "ellipse", center: [0, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false },
      { entity_id: "spline_a", type: "spline", control_points: [[0, 0], [2, 0], [2, 2], [0, 2]], construction: false },
    ];
    const input = sketch([...sources, ...sources.map((entity) => ({ ...entity, entity_id: `${entity.type}_b` }))]);
    const constraint: Sketch["constraints"][number] = {
      constraint_id: "offset_relation", kind: "offset", entity_ids: ["line_a", "line_b"], value: 2, positions: null, driving: true,
    };
    for (const type of ["line", "arc", "circle"]) for (const value of [-10000, -2, 2, 10000]) {
      const saved = { ...input, constraints: [{ ...constraint, entity_ids: [`${type}_a`, `${type}_b`], value }] };
      expect(sketchSchema.parse(JSON.parse(JSON.stringify(saved))).constraints[0]).toEqual(saved.constraints[0]);
    }
    const invalid: Partial<Sketch["constraints"][number]>[] = [
      ...[[], ["line_a"], ["line_a", "line_b", "arc_a"], ["line_a", "line_a"], ["line_a", "missing"],
        ["line_a", "arc_a"], ["line_a", "circle_a"], ["arc_a", "circle_a"],
        ["point_a", "point_b"], ["ellipse_a", "ellipse_b"], ["spline_a", "spline_b"]].map((entity_ids) => ({ entity_ids })),
      ...[null, 0, NaN, Infinity, -Infinity, 10000.001, -10000.001].map((value) => ({ value })),
      { positions: [0, 1] }, { driving: false },
    ];
    for (const change of invalid)
      expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, ...change }] }).success, JSON.stringify(change)).toBe(false);
  });

  it.each([
    [[0, 0], [4, 0], 2, [0, 2], [4, 2]],
    [[4, 0], [0, 0], 2, [4, -2], [0, -2]],
    [[1, -2], [1, 3], -2, [3, -2], [3, 3]],
    [[2, -1], [5, 3], 5, [-2, 2], [1, 6]],
    [[5, 3], [2, -1], -5, [1, 6], [-2, 2]],
  ] as [SketchPoint, SketchPoint, number, SketchPoint, SketchPoint][])(
    "offsets oriented line %j→%j by %s along its left normal", (start, end, distance, expectedStart, expectedEnd) => {
      const input = sketch([line("source", start, end, true)]);
      const result = offsetSketchEntity(input, "source", distance);
      if ("error" in result) throw new Error(result.error);
      expect(result.sketch.entities[1]).toEqual({ ...input.entities[0], entity_id: result.offsetId, start: expectedStart, end: expectedEnd });
      expect(result.sketch.constraints[0]).toMatchObject({ kind: "offset", value: distance, entity_ids: ["source", result.offsetId] });
    },
  );

  it.each([2, -2])("changes circle radius by the signed distance %s with the same center", (distance) => {
    const source: SketchEntity = { entity_id: "circle", type: "circle", center: [3, -4], radius: 5, construction: false };
    const result = offsetSketchEntity(sketch([source]), "circle", distance);
    if ("error" in result) throw new Error(result.error);
    expect(result.sketch.entities[1]).toEqual({ ...source, entity_id: result.offsetId, radius: 5 + distance });
  });

  it.each([1, -1])("preserves a major arc with direction %s and its authored through point", (sign) => {
    const at = (degrees: number): SketchPoint => [8 + 3 * Math.cos(degrees * Math.PI / 180), -2 + 3 * Math.sin(degrees * Math.PI / 180)];
    const source: SketchEntity = authorSketchArc({ entity_id: "arc", type: "arc", start: at(350 * sign), through: at(75 * sign), end: at(250 * sign), construction: true });
    const geometry = arcGeometry(source)!;
    expect(Math.abs(geometry.sweep)).toBeGreaterThan(Math.PI);
    expect(source.through).not.toEqual(entityPoint(source, 0.5));
    for (const distance of [2, -2]) {
      const result = offsetSketchEntity(sketch([source]), "arc", distance);
      if ("error" in result) throw new Error(result.error);
      const copy = result.sketch.entities[1];
      if (copy.type !== "arc") throw new Error("Expected arc");
      const offsetGeometry = arcGeometry(copy)!;
      expect(copy.construction).toBe(true);
      expect(offsetGeometry.center[0]).toBeCloseTo(geometry.center[0], 10);
      expect(offsetGeometry.center[1]).toBeCloseTo(geometry.center[1], 10);
      expect(offsetGeometry.radius).toBeCloseTo(geometry.radius + distance, 10);
      expect(offsetGeometry.start).toBeCloseTo(geometry.start, 10);
      expect(offsetGeometry.sweep).toBeCloseTo(geometry.sweep, 10);
      for (const key of ["start", "through", "end"] as const)
        for (const axis of [0, 1] as const)
          expect(copy[key][axis]).toBeCloseTo(geometry.center[axis] + (source[key][axis] - geometry.center[axis]) * (geometry.radius + distance) / geometry.radius, 10);
      for (const parameter of [0, 0.25, 0.5, 0.75, 1]) {
        const a = entityPoint(source, parameter), b = entityPoint(copy, parameter);
        for (const axis of [0, 1] as const)
          expect(b[axis]).toBeCloseTo(geometry.center[axis] + (a[axis] - geometry.center[axis]) * (geometry.radius + distance) / geometry.radius, 10);
      }
    }
  });

  it("retains original entities and constraints and appends only a unique driving offset relation", () => {
    const input = sketch([line("source", [0, 0], [3, 4], true), line("other", [2, 1], [3, 1])]);
    input.constraints = [
      { constraint_id: "fixed_source", kind: "fixed", entity_ids: ["source"], value: null, positions: null, driving: true },
      { constraint_id: "reference_length", kind: "length", entity_ids: ["other"], value: null, positions: null, driving: false },
    ];
    const original = structuredClone(input);
    const result = offsetSketchEntity(input, "source", 2);
    if ("error" in result) throw new Error(result.error);
    expect(input).toEqual(original);
    expect(result.sketch).not.toBe(input);
    expect(result.offsetId).not.toBe("source");
    expect(result.sketch.entities.slice(0, 2)).toEqual(input.entities);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    input.constraints.forEach((constraint, index) => expect(result.sketch.constraints[index]).toBe(constraint));
    expect(result.sketch.entities[2].construction).toBe(true);
    expect(result.sketch.constraints).toHaveLength(3);
    expect(result.sketch.constraints[2]).toEqual({
      constraint_id: expect.any(String), kind: "offset", entity_ids: ["source", result.offsetId], value: 2, positions: null, driving: true,
    });
    const second = offsetSketchEntity(result.sketch, "source", -2);
    if ("error" in second) throw new Error(second.error);
    expect(new Set(second.sketch.entities.map((entity) => entity.entity_id)).size).toBe(4);
    expect(new Set(second.sketch.constraints.map((constraint) => constraint.constraint_id)).size).toBe(4);
  });

  it.each([0, NaN, Infinity, -Infinity, 10000.001, -10000.001])("rejects invalid distance %s atomically", (distance) => {
    const input = sketch([line("source", [0, 0], [1, 0])]), original = structuredClone(input);
    expect(offsetSketchEntity(input, "source", distance)).toHaveProperty("error");
    expect(input).toEqual(original);
  });

  it.each([10000, -10000])("accepts the distance boundary %s when resulting coordinates fit", (distance) => {
    const result = offsetSketchEntity(sketch([line("source", [0, 0], [1, 0])]), "source", distance);
    expect(result).not.toHaveProperty("error");
  });

  it("rejects missing and unsupported sources", () => {
    const input = sketch([
      { entity_id: "point", type: "point", position: [0, 0], construction: true },
      { entity_id: "ellipse", type: "ellipse", center: [2, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false },
      { entity_id: "spline", type: "spline", control_points: [[0, 0], [2, 0], [2, 2], [0, 2]], construction: false },
    ]);
    for (const id of ["missing", "point", "ellipse", "spline"])
      expect(offsetSketchEntity(input, id, 1)).toHaveProperty("error");
  });

  it("rejects degenerate lines, collinear arcs and collapsed radii atomically", () => {
    const inputs = [
      sketch([line("source", [0, 0], [0, 0])]), sketch([line("source", [0, 0], [1e-9, 0])]),
      sketch([line("source", [0, 0], [NaN, 0])]),
      sketch([authorSketchArc({ entity_id: "source", type: "arc", start: [0, 0], through: [1, 0], end: [2, 0], construction: false })]),
      sketch([{ entity_id: "source", type: "circle", center: [0, 0], radius: 1, construction: false }]),
      sketch([authorSketchArc({ entity_id: "source", type: "arc", start: [1, 0], through: [0, 1], end: [-1, 0], construction: false })]),
    ];
    for (const input of inputs) {
      const original = structuredClone(input);
      expect(offsetSketchEntity(input, "source", -1)).toHaveProperty("error");
      expect(input).toEqual(original);
    }
    for (const distance of [-2, -1 + 5e-10])
      expect(offsetSketchEntity(inputs[4], "source", distance)).toHaveProperty("error");
  });

  it("rejects transformed coordinate/radius bounds and entity/constraint budget overflow atomically", () => {
    const lineOutside = sketch([line("source", [0, 10000], [1, 10000])]);
    const circleOutside = sketch([{ entity_id: "source", type: "circle", center: [0, 0], radius: 10000, construction: false }]);
    const arcOutside = sketch([authorSketchArc({ entity_id: "source", type: "arc", start: [10000, 0], through: [9999, 1], end: [9998, 0], construction: false })]);
    const crowded = sketch(Array.from({ length: 64 }, (_, index) => line(index ? `line${index}` : "source", [0, index], [1, index])));
    const constrained = sketch([line("source", [0, 0], [1, 0])]);
    constrained.constraints = Array.from({ length: 128 }, (_, index) => ({
      constraint_id: `fixed${index}`, kind: "fixed", entity_ids: ["source"], positions: null, value: null, driving: true,
    }));
    for (const input of [lineOutside, circleOutside, arcOutside, crowded, constrained]) {
      const original = structuredClone(input);
      expect(offsetSketchEntity(input, "source", 1)).toHaveProperty("error");
      expect(input).toEqual(original);
    }
  });
});
