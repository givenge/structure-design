import { authorSketchArc } from "./sketchGeometry";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, filletSketchLines, pointDistance, type SketchPoint } from "./sketchGeometry";

type Line = Extract<SketchEntity, { type: "line" }>;
type Arc = Extract<SketchEntity, { type: "arc" }>;
const line = (entity_id: string, start: SketchPoint, end: SketchPoint, construction = false): Line =>
  ({ entity_id, type: "line", start, end, construction });
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "fillet", name: "圆角", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-07T00:00:00Z", modified_at: "2026-11-07T00:00:00Z",
});
const corner = (extras: SketchEntity[] = []) => sketch([line("a", [0, 0], [20, 0]), line("b", [20, 0], [20, 10]), ...extras]);
const fixed = (constraint_id: string, entity_id: string): Sketch["constraints"][number] =>
  ({ constraint_id, kind: "fixed", entity_ids: [entity_id], value: null, positions: null, driving: true });
function propose(input: Sketch, sourceIds = ["a", "b"], radius = 2) {
  const result = filletSketchLines(input, sourceIds, radius);
  if ("error" in result) throw new Error(result.error);
  return result;
}
function reject(input: Sketch, sourceIds = ["a", "b"], radius = 2) {
  const before = structuredClone(input), entities = input.entities, constraints = input.constraints;
  const result = filletSketchLines(input, sourceIds, radius);
  expect(result).toHaveProperty("error");
  expect(result).not.toHaveProperty("sketch");
  expect(input).toEqual(before);
  expect(input.entities).toBe(entities);
  expect(input.constraints).toBe(constraints);
  return "error" in result ? result.error : "";
}
const at = (input: Sketch, id: string) => input.entities.find((entity) => entity.entity_id === id)!;
function geometry(result: ReturnType<typeof propose>) {
  const arc = at(result.sketch, result.connectorId) as Arc;
  expect(arc.type).toBe("arc");
  const actual = arcGeometry(arc);
  expect(actual).not.toBeNull();
  return { arc, actual: actual! };
}
afterEach(() => vi.restoreAllMocks());

describe("finite line fillet proposal", () => {
  it.each([["start", "start"], ["start", "end"], ["end", "start"], ["end", "end"]] as const)
    ("preserves source direction at %s/%s and adds a tangent R2 quarter", (aEnd, bEnd) => {
      const c: SketchPoint = [20, 0], aOther: SketchPoint = [0, 0], bOther: SketchPoint = [20, 10];
      const a = line("a", aEnd === "start" ? c : aOther, aEnd === "end" ? c : aOther);
      const b = line("b", bEnd === "start" ? c : bOther, bEnd === "end" ? c : bOther);
      const input = sketch([b, a]), before = structuredClone(input), result = propose(input);
      const nextA = at(result.sketch, "a") as Line, nextB = at(result.sketch, "b") as Line;
      expect(nextA[aEnd][0]).toBeCloseTo(18, 12);
      expect(nextA[aEnd][1]).toBe(0);
      expect(nextB[bEnd][0]).toBe(20);
      expect(nextB[bEnd][1]).toBeCloseTo(2, 12);
      expect(nextA[aEnd === "start" ? "end" : "start"]).toBe(aOther);
      expect(nextB[bEnd === "start" ? "end" : "start"]).toBe(bOther);
      const { arc, actual } = geometry(result);
      expect(arc.start).toBe(nextA[aEnd]);
      expect(arc.end).toBe(nextB[bEnd]);
      expect(actual.center[0]).toBeCloseTo(18, 12);
      expect(actual.center[1]).toBeCloseTo(2, 12);
      expect(actual.radius).toBeCloseTo(2, 12);
      expect(actual.sweep).toBeCloseTo(Math.PI / 2, 12);
      expect(arc.through[0]).toBeCloseTo(18 + Math.SQRT2, 12);
      expect(arc.through[1]).toBeCloseTo(2 - Math.SQRT2, 12);
      expect(result.sketch.entities.map((entity) => entity.entity_id).slice(0, 2)).toEqual(["b", "a"]);
      expect(result.removedConstraintIds).toEqual([]);
      expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
      expect(input).toEqual(before);
    });

  it("reverses only the arc when the source selection order changes", () => {
    const input = corner(), forward = propose(input), reverse = propose(input, ["b", "a"]);
    expect(at(forward.sketch, "a")).toEqual(at(reverse.sketch, "a"));
    expect(at(forward.sketch, "b")).toEqual(at(reverse.sketch, "b"));
    const a = geometry(forward), b = geometry(reverse);
    expect(b.arc.start).toEqual(a.arc.end);
    expect(b.arc.end).toEqual(a.arc.start);
    expect(b.arc.through).toEqual(a.arc.through);
    expect(b.actual.sweep).toBeCloseTo(-a.actual.sweep, 12);
  });

  it.each([[60, Math.sqrt(3), 120], [120, 1 / Math.sqrt(3), 60], [90, 1, 90]])
    ("creates the interior tangent small arc for angle %s", (degrees, setback, sweepDegrees) => {
      const angle = degrees * Math.PI / 180;
      const input = sketch([line("a", [0, 0], [10, 0]), line("b", [0, 0], [10 * Math.cos(angle), 10 * Math.sin(angle)])]);
      const result = propose(input, ["a", "b"], 1), { arc, actual } = geometry(result);
      expect(pointDistance([0, 0], arc.start)).toBeCloseTo(setback, 12);
      expect(pointDistance([0, 0], arc.end)).toBeCloseTo(setback, 12);
      expect(actual.center[0]).toBeCloseTo(setback, 12);
      expect(actual.center[1]).toBeCloseTo(1, 12);
      expect(actual.radius).toBeCloseTo(1, 12);
      expect(actual.sweep).toBeCloseTo(-sweepDegrees * Math.PI / 180, 12);
      const radial = [arc.end[0] - actual.center[0], arc.end[1] - actual.center[1]];
      expect(radial[0] * Math.cos(angle) + radial[1] * Math.sin(angle)).toBeCloseTo(0, 12);
    });

  it.each([false, true])("keeps a common construction property %s", (construction) => {
    const input = sketch([line("a", [0, 0], [20, 0], construction), line("b", [20, 0], [20, 10], construction)]);
    expect(propose(input).sketch.entities.every((entity) => entity.construction === construction)).toBe(true);
  });

  it.each(["XY", "XZ", "YZ"] as const)("retains %s local plane, origin and datum metadata", (plane) => {
    const input = { ...corner(), plane, origin: [3, -7, 11] as [number, number, number], datum_definition_id: "part", datum_id: "face" };
    const result = propose(input);
    expect(result.sketch.origin).toBe(input.origin);
    expect(result.sketch).toMatchObject({ plane, datum_definition_id: "part", datum_id: "face",
      created_at: input.created_at, modified_at: input.modified_at });
  });

  it("allows a large finite radius when its actual arc and trimmed points stay in range", () => {
    const input = sketch([line("a", [0, 0], [1000, 10000]), line("b", [0, 0], [1000, -10000])]);
    const { actual } = geometry(propose(input, ["a", "b"], 20000));
    expect(actual.radius).toBeCloseTo(20000, 6);
    expect(Math.abs(actual.sweep)).toBeLessThan(Math.PI);
  });

  it("removes source relations once and leaves unrelated geometry and constraints unchanged on cancellation", () => {
    const p: SketchEntity = { entity_id: "p", type: "point", position: [20, 0], construction: true };
    const other = line("other", [30, 0], [30, 10]);
    const input = corner([p, other]);
    const linked: Sketch["constraints"] = [fixed("fixed_a", "a"),
      { constraint_id: "join", kind: "coincident", entity_ids: ["a", "b"], value: null, positions: null, driving: true },
      { constraint_id: "ref_b", kind: "length", entity_ids: ["b"], value: null, positions: null, driving: false }];
    const untouched = fixed("fixed_other", "other");
    input.constraints = [...linked, untouched];
    const before = structuredClone(input), result = propose(input);
    expect(result.removedConstraintIds).toEqual(linked.map((constraint) => constraint.constraint_id));
    expect(result.sketch.constraints).toEqual([untouched]);
    expect(result.sketch.constraints[0]).toBe(untouched);
    expect(at(result.sketch, "p")).toBe(p);
    expect(at(result.sketch, "other")).toBe(other);
    expect(input).toEqual(before);
    expect(at(input, "a")).toMatchObject({ end: [20, 0] });
  });
});

describe("finite line fillet rejection is atomic", () => {
  it.each([0, -1, 1e-9, NaN, Infinity, Number.MAX_VALUE])("rejects invalid or unusable radius %s", (radius) => {
    reject(corner(), ["a", "b"], radius);
  });
  it.each([[], ["a"], ["a", "a"], ["a", "missing"], ["a", "b", "p"]].map((selection) => ({ selection })))
    ("rejects selection $selection", ({ selection }) => { reject(corner(), selection); });
  it("rejects a non-line source and mixed construction", () => {
    reject(sketch([line("a", [0, 0], [20, 0]), { entity_id: "b", type: "circle", center: [20, 0], radius: 3, construction: false }]));
    reject(sketch([line("a", [0, 0], [20, 0]), line("b", [20, 0], [20, 10], true)]));
  });
  it.each([
    [line("a", [0, 0], [10, 0]), line("b", [Number.EPSILON, 0], [0, 10])],
    [line("a", [-10, 0], [10, 0]), line("b", [0, -10], [0, 10])],
    [line("a", [0, 0], [10, 0]), line("b", [10, 0], [0, 0])],
    [line("a", [0, 0], [10, 0]), line("b", [0, 0], [10, 1e-10])],
    [line("a", [0, 0], [1e-9, 0]), line("b", [0, 0], [0, 10])],
  ])("rejects near, internal, double, collinear or degenerate corners %j", (a, b) => { reject(sketch([a, b])); });
  it.each([10, 11, 10 - 5e-10])("rejects a radius that consumes the shorter line or leaves a degenerate remnant %s", (radius) => {
    reject(corner(), ["a", "b"], radius);
  });
  it("rejects a small arc below the existing three-point area gate", () => {
    expect(reject(corner(), ["a", "b"], 1e-6)).toContain("退化");
  });
  it.each([
    line("branch", [20, 0], [25, 5]), line("branch", [19, 0], [21, 0], true),
    authorSketchArc({ entity_id: "branch", type: "arc", start: [20, 0], through: [21, 1], end: [20, 2], construction: true }),
  ] as SketchEntity[])("rejects third-line/arc branches %j", (branch) => { reject(corner([branch])); });
  it("rejects an uncertain oblique third-line interior while accepting clearly separated finite lines", () => {
    const sources = [line("a", [-10, 0], [0, 0]), line("b", [0, 0], [0, 10])];
    reject(sketch([...sources, line("branch", [0.1, 0.3], [-0.2, -0.6])]));
    expect(propose(sketch([...sources, line("separate", [0.1, 0.3 + 1e-8], [-0.2, -0.6 + 1e-8])])).sketch.entities).toHaveLength(4);
  });
  it("validates the whole input and entity budget before producing a proposal", () => {
    reject(corner([{ entity_id: "bad", type: "circle", center: [NaN, 0], radius: 2, construction: true }]));
    const badConstraint = corner();
    badConstraint.constraints = [{ constraint_id: "bad", kind: "length", entity_ids: ["a"], value: 0, positions: null, driving: true }];
    reject(badConstraint);
    const extras: SketchEntity[] = Array.from({ length: 62 }, (_, index) => ({ entity_id: `p${index}`, type: "point", position: [index, 1], construction: true }));
    expect(propose(corner(extras.slice(0, 61))).sketch.entities).toHaveLength(64);
    reject(corner(extras));
  });
  it("rejects generated arc ID collisions through the complete proposal schema", () => {
    const uuid = "00000000-0000-0000-0000-000000000000", id = `arc_${uuid.replaceAll("-", "")}`;
    vi.spyOn(crypto, "randomUUID").mockReturnValue(uuid);
    const input = corner([line(id, [30, 0], [40, 0])]);
    expect(reject(input)).toContain("标识必须唯一");
  });
});
