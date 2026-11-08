import { authorSketchArc } from "./sketchGeometry";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { chamferSketchLines, pointDistance, type SketchPoint } from "./sketchGeometry";

type Line = Extract<SketchEntity, { type: "line" }>;
const line = (entity_id: string, start: SketchPoint, end: SketchPoint, construction = false): Line =>
  ({ entity_id, type: "line", start, end, construction });
const point = (entity_id: string, position: SketchPoint): SketchEntity =>
  ({ entity_id, type: "point", position, construction: true });
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "chamfer", name: "倒角", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});
const corner = (extra: SketchEntity[] = []) => sketch([line("a", [0, 0], [20, 0]), line("b", [20, 0], [20, 10]), ...extra]);
const fixed = (constraint_id: string, entity_id: string): Sketch["constraints"][number] =>
  ({ constraint_id, kind: "fixed", entity_ids: [entity_id], value: null, positions: null, driving: true });
function propose(input: Sketch, sourceIds = ["a", "b"], distanceA = 2, distanceB = 3) {
  const result = chamferSketchLines(input, sourceIds, distanceA, distanceB);
  if ("error" in result) throw new Error(result.error);
  return result;
}
function reject(input: Sketch, sourceIds = ["a", "b"], distanceA = 2, distanceB = 3) {
  const before = structuredClone(input), entities = input.entities, constraints = input.constraints;
  const result = chamferSketchLines(input, sourceIds, distanceA, distanceB);
  expect(result).toHaveProperty("error");
  expect(result).not.toHaveProperty("sketch");
  expect(input).toEqual(before);
  expect(input.entities).toBe(entities);
  expect(input.constraints).toBe(constraints);
  return "error" in result ? result.error : "";
}
const at = (input: Sketch, entityId: string) => input.entities.find((entity) => entity.entity_id === entityId)! as Line;
afterEach(() => vi.restoreAllMocks());

describe("finite line chamfer proposal", () => {
  it.each([
    ["start", "start"], ["start", "end"], ["end", "start"], ["end", "end"],
  ] as const)("retreats %s/%s endpoints and preserves the original directions and other point objects", (aEnd, bEnd) => {
    const c: SketchPoint = [20, 0], aOther: SketchPoint = [0, 0], bOther: SketchPoint = [20, 10];
    const a = line("a", aEnd === "start" ? c : aOther, aEnd === "end" ? c : aOther);
    const b = line("b", bEnd === "start" ? c : bOther, bEnd === "end" ? c : bOther);
    const unrelated = line("other", [30, 1], [30, 9]);
    const input = sketch([unrelated, b, a]), before = structuredClone(input), sourceIds = ["a", "b"];
    const result = propose(input, sourceIds), nextA = at(result.sketch, "a"), nextB = at(result.sketch, "b");
    expect(nextA[aEnd]).toEqual([18, 0]);
    expect(nextB[bEnd]).toEqual([20, 3]);
    expect(nextA[aEnd === "start" ? "end" : "start"]).toBe(aOther);
    expect(nextB[bEnd === "start" ? "end" : "start"]).toBe(bOther);
    expect(pointDistance(c, nextA[aEnd])).toBe(2);
    expect(pointDistance(c, nextB[bEnd])).toBe(3);
    expect(result.sketch.entities.slice(0, 3).map((entity) => entity.entity_id)).toEqual(["other", "b", "a"]);
    expect(result.sketch.entities[0]).toBe(unrelated);
    expect(nextA).toMatchObject({ entity_id: "a", type: "line", construction: false });
    expect(nextB).toMatchObject({ entity_id: "b", type: "line", construction: false });
    expect(result.connectorId).not.toBe("a");
    expect(result.connectorId).not.toBe("b");
    expect(at(result.sketch, result.connectorId)).toEqual({ entity_id: result.connectorId, type: "line",
      start: [18, 0], end: [20, 3], construction: false });
    expect(result.removedConstraintIds).toEqual([]);
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
    expect(input).toEqual(before);
    expect(sourceIds).toEqual(["a", "b"]);
  });

  it("binds each distance to selection order and reverses only the new connector when that order changes", () => {
    const input = corner(), first = propose(input), swapped = propose(input, ["b", "a"], 3, 2);
    expect(at(swapped.sketch, "a")).toEqual(at(first.sketch, "a"));
    expect(at(swapped.sketch, "b")).toEqual(at(first.sketch, "b"));
    expect(at(swapped.sketch, swapped.connectorId)).toMatchObject({ start: [20, 3], end: [18, 0] });
    const different = propose(input, ["b", "a"], 2, 3);
    expect(at(different.sketch, "a").end).toEqual([17, 0]);
    expect(at(different.sketch, "b").start).toEqual([20, 2]);
  });

  it.each([0.01, 1, 100])("measures retreats on oblique lines at scale %s", (scale) => {
    const c: SketchPoint = [123, -456];
    const input = sketch([line("a", c, [c[0] + 3 * scale, c[1] + 4 * scale]),
      line("b", [c[0] - 4 * scale, c[1] + 3 * scale], c)]);
    const result = propose(input, ["a", "b"], scale, 2 * scale);
    const a = at(result.sketch, "a"), b = at(result.sketch, "b");
    expect(a.start[0]).toBeCloseTo(c[0] + 0.6 * scale, 10);
    expect(a.start[1]).toBeCloseTo(c[1] + 0.8 * scale, 10);
    expect(b.end[0]).toBeCloseTo(c[0] - 1.6 * scale, 10);
    expect(b.end[1]).toBeCloseTo(c[1] + 1.2 * scale, 10);
    expect(pointDistance(c, a.start)).toBeCloseTo(scale, 10);
    expect(pointDistance(c, b.end)).toBeCloseTo(2 * scale, 10);
  });

  it.each([false, true])("preserves a common construction property %s", (construction) => {
    const input = sketch([line("a", [0, 0], [20, 0], construction), line("b", [20, 0], [20, 10], construction)]);
    const result = propose(input);
    expect(result.sketch.entities.every((entity) => entity.construction === construction)).toBe(true);
  });

  it.each(["XY", "XZ", "YZ"] as const)("retains %s plane, nonzero origin and datum metadata", (plane) => {
    const input = { ...corner(), plane, origin: [5, 7, -9] as [number, number, number],
      datum_definition_id: "definition", datum_id: "datum" };
    const result = propose(input);
    expect(result.sketch.origin).toBe(input.origin);
    expect(result.sketch).toMatchObject({ plane, datum_definition_id: "definition", datum_id: "datum",
      created_at: input.created_at, modified_at: input.modified_at });
  });

  it.each([false, true])("produces the independent 197 mm² rectangle section with reversed contour %s", (reverse) => {
    const input = corner([line("top", [20, 10], [0, 10]), line("left", [0, 10], [0, 0])]);
    if (reverse) input.entities = input.entities.map((entity) => {
      const source = entity as Line;
      return { ...source, start: source.end, end: source.start };
    }).reverse();
    const result = propose(input);
    const signedArea = result.sketch.entities.reduce((sum, entity) => {
      const edge = entity as Line;
      return sum + (edge.start[0] * edge.end[1] - edge.end[0] * edge.start[1]) / 2;
    }, 0);
    // Connector order follows selection; orient it for this independent contour-area calculation.
    const connector = at(result.sketch, result.connectorId);
    const connectorArea = (connector.start[0] * connector.end[1] - connector.end[0] * connector.start[1]) / 2;
    expect(reverse ? signedArea - 2 * connectorArea : signedArea).toBe(reverse ? -197 : 197);
    expect(at(result.sketch, "top")).toBe(input.entities.find((entity) => entity.entity_id === "top"));
    expect(at(result.sketch, "left")).toBe(input.entities.find((entity) => entity.entity_id === "left"));
    expect(Math.abs(reverse ? signedArea - 2 * connectorArea : signedArea) * 4).toBe(788);
  });

  it("allows finite retreats above 10000 mm when source lengths and result coordinates permit them", () => {
    const input = sketch([line("a", [-10000, 10000], [10000, 10000]), line("b", [10000, 10000], [10000, -10000])]);
    const result = propose(input, ["a", "b"], 15000, 12000);
    expect(at(result.sketch, "a").end).toEqual([-5000, 10000]);
    expect(at(result.sketch, "b").start).toEqual([10000, -2000]);
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
  });

  it("removes all linked constraints once and keeps unrelated relations, reference points and detached pattern copies", () => {
    const copies = [line("a_copy", [30, 0], [40, 0]), line("b_copy", [40, 0], [40, 10])];
    const input = corner([...copies, point("p", [20, 0]), point("q", [1, 1]), point("r", [2, 2]),
      { entity_id: "circle", type: "circle", center: [100, 100], radius: 3, construction: true }]);
    const linked: Sketch["constraints"] = [fixed("fixed_a", "a"),
      { constraint_id: "length_a", kind: "length", entity_ids: ["a"], value: 20, positions: null, driving: true },
      { constraint_id: "reference_b", kind: "length", entity_ids: ["b"], value: null, positions: null, driving: false },
      { constraint_id: "both", kind: "perpendicular", entity_ids: ["a", "b"], value: null, positions: null, driving: true },
      { constraint_id: "point_link", kind: "coincident", entity_ids: ["p", "a"], value: null, positions: null, driving: true },
      { constraint_id: "axis_link", kind: "symmetry", entity_ids: ["q", "r", "a"], value: null, positions: [0, 1], driving: true },
      { constraint_id: "offset_link", kind: "offset", entity_ids: ["a", "a_copy"], value: 5, positions: null, driving: true },
      { constraint_id: "pattern_link", kind: "rectangular_pattern", entity_ids: ["a", "b", "a_copy", "b_copy"],
        value: null, positions: null, driving: true, pattern: { source_count: 2, column_count: 2, step_mm: [5, 0] } },
    ];
    const unrelated = [fixed("point_fixed", "p"), { constraint_id: "radius_reference", kind: "radius" as const,
      entity_ids: ["circle"], value: null, positions: null, driving: false }];
    input.constraints = [...linked, ...unrelated];
    expect(sketchSchema.safeParse(input).success).toBe(true);
    const before = structuredClone(input), result = propose(input);
    expect(result.removedConstraintIds).toEqual(linked.map((constraint) => constraint.constraint_id));
    expect(result.removedConstraintIds.filter((id) => id === "both")).toHaveLength(1);
    expect(result.sketch.constraints).toEqual(unrelated);
    result.sketch.constraints.forEach((constraint, index) => expect(constraint).toBe(unrelated[index]));
    for (const entity of input.entities.slice(2)) expect(result.sketch.entities.find((item) => item.entity_id === entity.entity_id)).toBe(entity);
    expect(input).toEqual(before);
    // Dropping this proposal is the caller's cancellation: the original geometry and all relations are intact.
    expect(input.constraints).toHaveLength(linked.length + unrelated.length);
    expect(at(input, "a").end).toEqual([20, 0]);
  });

  it("accepts a finite line on the same supporting axis outside the corner and ignores reference points there", () => {
    const input = corner([line("outside", [21, 0], [22, 0]), point("reference", [20, 0])]);
    expect(propose(input).sketch.entities).toHaveLength(5);
  });
});

describe("finite line chamfer rejection is atomic", () => {
  it.each([[], ["a"], ["a", "b", "other"], ["a", "a"], ["a", "missing"]].map((selection) => ({ selection })))("rejects selection $selection", ({ selection }) => {
    reject(corner(), selection);
  });
  it.each(["point", "circle", "arc", "ellipse", "spline"] as const)("rejects a %s source", (type) => {
    const alternatives: Record<typeof type, SketchEntity> = {
      point: point("b", [20, 0]), circle: { entity_id: "b", type: "circle", center: [20, 0], radius: 2, construction: false },
      arc: authorSketchArc({ entity_id: "b", type: "arc", start: [20, 0], through: [21, 1], end: [20, 2], construction: false }),
      ellipse: { entity_id: "b", type: "ellipse", center: [20, 0], major_radius: 3, minor_radius: 2, rotation_degrees: 0, construction: false },
      spline: { entity_id: "b", type: "spline", control_points: [[0, 0], [1, 0], [1, 1], [0, 1]], construction: false },
    };
    reject(sketch([line("a", [0, 0], [20, 0]), alternatives[type]]));
  });
  it.each([0, -1, 1e-9, 5e-10, NaN, Infinity, -Infinity, Number.MAX_VALUE])("rejects invalid retreat %s in either role", (distance) => {
    reject(corner(), ["a", "b"], distance, 3);
    reject(corner(), ["a", "b"], 2, distance);
  });
  it.each([[20, 3], [21, 3], [2, 10], [2, 11]])("rejects retreat reaching or exceeding its own source %s/%s", (distanceA, distanceB) => {
    reject(corner(), ["a", "b"], distanceA, distanceB);
  });
  it.each([0, Number.MIN_VALUE, 5e-10, 1e-9])("rejects source length %s", (length) => {
    reject(sketch([line("a", [0, 0], [length, 0]), line("b", [0, 0], [0, 10])]));
  });
  it.each([[20 - 5e-10, 3], [2, 10 - 5e-10]])("rejects a residual segment no longer than 1e-9 mm %s/%s", (distanceA, distanceB) => {
    expect(reject(corner(), ["a", "b"], distanceA, distanceB)).toContain("退化");
  });
  it("rejects a retreat whose represented movement falls below the length gate", () => {
    const input = sketch([line("a", [2990, 0], [3000, 0]), line("b", [3000, 0], [3000, 10])]);
    expect(reject(input, ["a", "b"], 1.00000001e-9, 2)).toContain("退化");
  });
  it("rejects a connector that collapses even though both retreat distances and the angle pass their gates", () => {
    const input = sketch([line("a", [0, 0], [10, 0]), line("b", [0, 0], [10, 1e-5])]);
    expect(reject(input, ["a", "b"], 1.001e-9, 1.001e-9)).toContain("退化");
  });
  it.each([
    [[0, 0], [10, 0], [0, 0], [5, 0]],
    [[0, 0], [10, 0], [0, 0], [-5, 0]],
    [[0, 0], [10, 0], [0, 0], [10, 1e-10]],
    [[0, 0], [10, 0], [0, 0], [-10, 1e-10]],
  ] as [SketchPoint, SketchPoint, SketchPoint, SketchPoint][])("rejects parallel or near-collinear sources %j", (aStart, aEnd, bStart, bEnd) => {
    expect(reject(sketch([line("a", aStart, aEnd), line("b", bStart, bEnd)]), ["a", "b"], 2, 3)).toContain("近共线");
  });
  it("does not widen the existing relative angle gate", () => {
    const input = sketch([line("a", [0, 0], [10, 0]), line("b", [0, 0], [10, 2e-9])]);
    expect(propose(input).sketch.entities).toHaveLength(3);
  });
  it.each([
    [line("a", [0, 0], [10, 0]), line("b", [0, 1], [0, 10])],
    [line("a", [0, 0], [10, 0]), line("b", [Number.EPSILON, 0], [Number.EPSILON, 10])],
    [line("a", [-10, 0], [10, 0]), line("b", [0, -10], [0, 10])],
    [line("a", [0, 0], [10, 0]), line("b", [10, 0], [0, 0])],
  ])("rejects missing, merely near, internal or double shared endpoints %j", (a, b) => {
    expect(reject(sketch([a, b]))).toContain("共享端点");
  });
  it("rejects mixed construction sources", () => {
    const input = corner();
    input.entities[1] = { ...input.entities[1], construction: true };
    expect(reject(input)).toContain("构造属性");
  });
  it.each([
    line("branch", [20, 0], [22, 2]), line("branch", [22, 2], [20, 0], true),
    line("branch", [19, 0], [21, 0]), line("branch", [21, 1], [19, -1], true),
    authorSketchArc({ entity_id: "branch", type: "arc", start: [20, 0], through: [21, 1], end: [20, 2], construction: false }),
    authorSketchArc({ entity_id: "branch", type: "arc", start: [20, 2], through: [21, 1], end: [20, 0], construction: true }),
  ] as SketchEntity[])("rejects third line or arc branches %j", (branch) => {
    reject(corner([branch]));
  });
  it("rejects an interior third-line branch even when its squared length would underflow", () => {
    const input = sketch([line("a", [-10, 0], [0, 0]), line("b", [0, 0], [0, 10]),
      line("tiny_branch", [-Number.MIN_VALUE, 0], [Number.MIN_VALUE, 0], true)]);
    expect(sketchSchema.safeParse(input).success).toBe(true);
    expect(reject(input)).toContain("内部");
  });
  it("rejects an exact oblique branch whose local floating cross product is nonzero", () => {
    const input = sketch([line("a", [-10, 0], [0, 0]), line("b", [0, 0], [0, 10]),
      line("branch", [0.1, 0.3], [-0.2, -0.6])]);
    // The binary endpoints have an exact -2 ratio; ordinary local products leave a nonzero residual.
    expect((-0.2 - 0.1) * -0.3 - (-0.6 - 0.3) * -0.1).not.toBe(0);
    expect(reject(input)).toContain("内部");
  });
  it("allows an oblique third line whose finite segment is clearly separate from the shared corner", () => {
    const input = sketch([line("a", [-10, 0], [0, 0]), line("b", [0, 0], [0, 10]),
      line("separate", [0.1, 0.3 + 1e-8], [-0.2, -0.6 + 1e-8])]);
    expect(propose(input).sketch.entities).toHaveLength(4);
  });
  it.each([NaN, Infinity, 10001])("rejects invalid source coordinates %s", (coordinate) => {
    reject(sketch([line("a", [coordinate, 0], [20, 0]), line("b", [20, 0], [20, 10])]));
  });
  it("validates all input entities and linked constraints before removing any of them", () => {
    reject(corner([{ entity_id: "bad", type: "circle", center: [NaN, 0], radius: 2, construction: true }]));
    const badRelation = corner();
    badRelation.constraints = [{ constraint_id: "invalid_link", kind: "length", entity_ids: ["a"], value: 0, positions: null, driving: true }];
    reject(badRelation);
    const duplicate = corner();
    duplicate.entities.push(line("a", [30, 0], [40, 0]));
    reject(duplicate);
  });
  it("enforces the complete entity budget without returning a partial proposal", () => {
    const extras = Array.from({ length: 62 }, (_, index) => point(`p${index}`, [index, 1]));
    expect(propose(corner(extras.slice(0, 61))).sketch.entities).toHaveLength(64);
    reject(corner(extras));
  });
  it("does not add constraints and rejects an invalid input constraint budget even if all would be removed", () => {
    const valid = corner([point("p", [30, 1])]);
    valid.constraints = Array.from({ length: 128 }, (_, index) => fixed(`f${index}`, "p"));
    expect(propose(valid).sketch.constraints).toHaveLength(128);
    const oversized = corner();
    oversized.constraints = Array.from({ length: 129 }, (_, index) => fixed(`f${index}`, "a"));
    reject(oversized);
  });
  it("rejects a generated connector ID collision without retries or input mutation", () => {
    const uuid = "00000000-0000-0000-0000-000000000000", collision = `line_${uuid.replaceAll("-", "")}`;
    const input = corner();
    input.entities[0] = { ...input.entities[0], entity_id: collision };
    const random = vi.spyOn(crypto, "randomUUID").mockReturnValue(uuid);
    expect(reject(input, [collision, "b"])).toContain("标识必须唯一");
    expect(random).toHaveBeenCalledTimes(1);
  });
});
