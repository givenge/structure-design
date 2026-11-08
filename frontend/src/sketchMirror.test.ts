import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, entityPoint, mirrorSketchEntities, type SketchPoint } from "./sketchGeometry";

const line = (entity_id: string, start: SketchPoint, end: SketchPoint, construction = false): SketchEntity =>
  ({ entity_id, type: "line", start, end, construction });
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "mirror", name: "镜像", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});

describe("associative sketch mirrors", () => {
  it("creates new line identities and endpoint relations while retaining source constraints", () => {
    const input = sketch([line("source", [4, 0], [6, 2], true), line("axis", [2, 0], [2, 1], true)]);
    input.constraints = [{ constraint_id: "fixed_source", kind: "fixed", entity_ids: ["source"], value: null, positions: null, driving: true }];
    const original = structuredClone(input);
    const result = mirrorSketchEntities(input, ["source"], "axis");
    expect("error" in result).toBe(false);
    if ("error" in result) throw new Error(result.error);
    expect(input).toEqual(original);
    expect(result.mirroredIds).toHaveLength(1);
    const copyId = result.mirroredIds[0];
    expect(copyId).not.toBe("source");
    expect(result.sketch.entities[2]).toEqual({ ...input.entities[0], entity_id: copyId, start: [0, 0], end: [-2, 2] });
    expect(result.sketch.constraints[0]).toEqual(input.constraints[0]);
    expect(result.sketch.constraints.slice(1)).toEqual([0, 1].map((position) => ({
      constraint_id: expect.any(String), kind: "symmetry", entity_ids: ["source", copyId, "axis"],
      value: null, positions: [position, position], driving: true,
    })));
  });

  it("reflects circles about an offset diagonal axis and links center and radius", () => {
    const input = sketch([{ entity_id: "circle", type: "circle", center: [3, 0], radius: 2, construction: false }, line("axis", [1, 0], [2, 1], true)]);
    const result = mirrorSketchEntities(input, ["circle"], "axis");
    if ("error" in result) throw new Error(result.error);
    expect(result.sketch.entities[2]).toMatchObject({ type: "circle", center: [1, 2], radius: 2, construction: false });
    expect(result.sketch.constraints).toEqual([
      { constraint_id: expect.any(String), kind: "symmetry", entity_ids: ["circle", result.mirroredIds[0], "axis"], value: null, positions: [0, 0], driving: true },
      { constraint_id: expect.any(String), kind: "equal", entity_ids: ["circle", result.mirroredIds[0]], value: null, positions: null, driving: true },
    ]);
  });

  it.each([1, -1])("reflects a large arc with direction %s and a nonmidpoint authored through point", (sign) => {
    const at = (degrees: number): SketchPoint => [8 + 3 * Math.cos(degrees * Math.PI / 180), 3 * Math.sin(degrees * Math.PI / 180)];
    const source: SketchEntity = authorSketchArc({ entity_id: "arc", type: "arc", start: at(350 * sign), through: at(75 * sign), end: at(250 * sign), construction: false });
    const result = mirrorSketchEntities(sketch([source, line("axis", [0, -1], [0, 1], true)]), ["arc"], "axis");
    if ("error" in result) throw new Error(result.error);
    const copy = result.sketch.entities[2];
    if (copy.type !== "arc") throw new Error("Expected arc");
    const geometry = arcGeometry(source)!, reflected = arcGeometry(copy)!;
    expect(Math.abs(geometry.sweep)).toBeGreaterThan(Math.PI);
    expect(reflected.sweep).toBeCloseTo(-geometry.sweep, 10);
    expect(reflected.radius).toBeCloseTo(geometry.radius, 10);
    expect(copy.through[0]).toBeCloseTo(-source.through[0], 10);
    expect(copy.through[1]).toBeCloseTo(source.through[1], 10);
    for (const parameter of [0, 0.25, 0.5, 0.75, 1]) {
      const a = entityPoint(source, parameter), b = entityPoint(copy, parameter);
      expect(b[0]).toBeCloseTo(-a[0], 10); expect(b[1]).toBeCloseTo(a[1], 10);
    }
    expect(result.sketch.constraints.map((constraint) => constraint.positions)).toEqual([[0, 0], [0.5, 0.5], [1, 1]]);
  });

  it("preserves all sources in a mixed selection and creates unique relation identities", () => {
    const input = sketch([line("axis", [0, -1], [0, 1], true), line("a", [2, 0], [3, 1]),
      { entity_id: "b", type: "circle", center: [5, 0], radius: 1, construction: true }]);
    const result = mirrorSketchEntities(input, ["b", "a"], "axis");
    if ("error" in result) throw new Error(result.error);
    expect(result.sketch.entities.slice(0, 3)).toEqual(input.entities);
    expect(result.sketch.entities).toHaveLength(5);
    expect(new Set(result.sketch.entities.map((entity) => entity.entity_id)).size).toBe(5);
    expect(new Set(result.sketch.constraints.map((constraint) => constraint.constraint_id)).size).toBe(4);
    expect(result.sketch.entities[4].construction).toBe(true);
  });

  it("rejects missing, degenerate, selected and nonline axes without changing the sketch", () => {
    const input = sketch([line("source", [2, 0], [3, 1]), line("tiny", [0, 0], [1e-10, 0], true),
      { entity_id: "circle", type: "circle", center: [0, 0], radius: 1, construction: true }]);
    const original = structuredClone(input);
    for (const axis of ["missing", "tiny", "source", "circle"])
      expect(mirrorSketchEntities(input, ["source"], axis)).toHaveProperty("error");
    expect(input).toEqual(original);
  });

  it("rejects stale, empty, duplicate and unsupported selections", () => {
    const input = sketch([line("source", [2, 0], [3, 1]), line("axis", [0, -1], [0, 1], true),
      { entity_id: "ellipse", type: "ellipse", center: [2, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false }]);
    for (const ids of [[], ["missing"], ["source", "source"], ["ellipse"]])
      expect(mirrorSketchEntities(input, ids, "axis")).toHaveProperty("error");
  });

  it("rejects transformed coordinates and entity/constraint budget overflow atomically", () => {
    const outside = sketch([line("source", [9000, 0], [9001, 1]), line("axis", [-9000, 0], [-9000, 1], true)]);
    const crowded = sketch([line("axis", [0, -1], [0, 1], true), ...Array.from({ length: 32 }, (_, index) => line(`line${index}`, [2, index], [3, index]))]);
    const constrained = sketch([line("axis", [0, -1], [0, 1], true), line("source", [2, 0], [3, 1])]);
    constrained.constraints = Array.from({ length: 127 }, (_, index) => ({ constraint_id: `fixed${index}`, kind: "fixed", entity_ids: ["source"], positions: null, value: null, driving: true }));
    for (const [input, ids] of [[outside, ["source"]], [crowded, crowded.entities.slice(1).map((entity) => entity.entity_id)], [constrained, ["source"]]] as const) {
      const original = structuredClone(input);
      expect(mirrorSketchEntities(input, [...ids], "axis")).toHaveProperty("error");
      expect(input).toEqual(original);
    }
  });
});
