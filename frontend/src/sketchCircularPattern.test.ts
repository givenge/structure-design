import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it, vi } from "vitest";
import { sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, circularPatternSketchEntities, entityPoint, linearPatternSketchEntities, resizeCircularSketchPattern, type SketchPoint } from "./sketchGeometry";

const line = (entity_id: string, start: SketchPoint = [5, 2], end: SketchPoint = [7, 3], construction = false): SketchEntity =>
  ({ entity_id, type: "line", start, end, construction });
const circle = (entity_id: string, center: SketchPoint = [6, 1]): SketchEntity =>
  ({ entity_id, type: "circle", center, radius: 2, construction: true });
const arc = (entity_id: string): SketchEntity =>
  (authorSketchArc({ entity_id, type: "arc", start: [6, 0], through: [4, 2], end: [2, 0], construction: false }));
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "pattern", name: "阵列", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});
const fixed = (constraint_id: string, entity_id: string): Sketch["constraints"][number] =>
  ({ constraint_id, kind: "fixed", entity_ids: [entity_id], value: null, positions: null, driving: true });
const relation = (entity_ids: string[], source_count = 1, center_mm: SketchPoint = [1, -2], step_degrees = 90): Sketch["constraints"][number] => ({
  constraint_id: "pattern_relation", kind: "circular_pattern", entity_ids, value: null, positions: null, driving: true,
  pattern: { source_count, center_mm, step_degrees },
});
function create(input: Sketch, sourceIds: string[], count = 3, center: SketchPoint = [1, -2], stepDegrees = 90) {
  const result = circularPatternSketchEntities(input, sourceIds, count, center, stepDegrees);
  if ("error" in result) throw new Error(result.error);
  return result;
}
function resize(input: Sketch, patternId: string, count: number, center: SketchPoint = [1, -2], stepDegrees = 90) {
  const result = resizeCircularSketchPattern(input, patternId, count, center, stepDegrees);
  if ("error" in result) throw new Error(result.error);
  return result;
}
const wrapped = (angle: number) => Math.atan2(Math.sin(angle), Math.cos(angle));

describe("circular pattern schema", () => {
  it("accepts ordered mixed columns and persists only circle parameters", () => {
    const input = sketch([line("l"), arc("a"), circle("c"), line("l1"), arc("a1"), circle("c1"), line("l2"), arc("a2"), circle("c2")]);
    input.constraints = [relation(input.entities.map((entity) => entity.entity_id), 3)];
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(input)))).toEqual(input);
    for (const step of [90, -90, 240, -240, 359.999, -359.999])
      expect(sketchSchema.safeParse({ ...input, constraints: [relation(input.constraints[0].entity_ids, 3, [10000, -10000], step)] }).success).toBe(true);
  });

  it("accepts complete 360 degree distribution and larger nonrepeating span", () => {
    const entities = Array.from({ length: 64 }, (_, index) => line(`l${index}`));
    for (const [count, sourceCount, step] of [[64, 1, 360 / 64], [4, 1, 90], [64, 32, 90], [5, 1, 100]]) {
      const input = sketch(entities.slice(0, count));
      input.constraints = [relation(input.entities.map((entity) => entity.entity_id), sourceCount, [0, 0], step)];
      expect(sketchSchema.safeParse(input).success).toBe(true);
    }
  });

  it("rejects incomplete groups, duplicated or missing IDs, and wrong column types", () => {
    const input = sketch([line("l"), line("l1"), line("l2"), arc("a"), arc("a1"), circle("c")]);
    for (const constraint of [relation([]), relation(["l"]), relation(["l", "l"]), relation(["l", "missing"]),
      relation(["l", "l1", "l2"], 2), relation(["l", "l1"], 2), relation(["l", "a"]), relation(["a", "c"]),
      relation(["l", "a", "a1", "l1"], 2)])
      expect(sketchSchema.safeParse({ ...input, constraints: [constraint] }).success).toBe(false);
  });

  it("rejects point ellipse and spline columns, including mixed groups", () => {
    const unsupported: SketchEntity[] = [
      { entity_id: "p", type: "point", position: [0, 0], construction: true },
      { entity_id: "e", type: "ellipse", center: [0, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false },
      { entity_id: "s", type: "spline", control_points: [[0, 0], [2, 0], [2, 2], [0, 2]], construction: false },
    ];
    for (const source of unsupported) {
      const input = sketch([source, { ...source, entity_id: `${source.entity_id}1` }, line("l"), line("l1")]);
      for (const ids of [[source.entity_id, `${source.entity_id}1`], ["l", source.entity_id, "l1", `${source.entity_id}1`]])
        expect(sketchSchema.safeParse({ ...input, constraints: [relation(ids, ids.length / 2)] }).success).toBe(false);
    }
  });

  it("requires driving null value and positions, and rejects foreign/extra parameter fields", () => {
    const input = sketch([line("l"), line("l1")]), constraint = relation(["l", "l1"]);
    const invalid = [{ value: 1 }, { positions: [0, 1] }, { driving: false }, { pattern: null }, { pattern: undefined },
      { pattern: {} }, { pattern: { source_count: 1, step_degrees: 90 } }, { pattern: { source_count: 1, center_mm: [0, 0] } },
      { pattern: { source_count: 1, step_mm: [1, 0] } }, { pattern: { source_count: 1, center_mm: [0, 0], step_degrees: 90, step_mm: [1, 0] } },
      { pattern: { source_count: 1, center_mm: [0, 0], step_degrees: 90, count: 2 } }, { count: 2 },
      ...[0, -1, 1.5, 33, NaN, Infinity].map((source_count) => ({ pattern: { source_count, center_mm: [0, 0], step_degrees: 90 } })),
    ];
    for (const change of invalid)
      expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, ...change }] }).success).toBe(false);
    expect(sketchSchema.parse({ ...input, constraints: [{ ...constraint, driving: undefined }] }).constraints[0].driving).toBe(true);
    expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, kind: "linear_pattern" }] }).success).toBe(false);
    expect(sketchSchema.safeParse({ ...input, constraints: [{ ...fixed("f", "l"), pattern: constraint.pattern }] }).success).toBe(false);
  });

  it.each([0, 1e-9, 5e-10, 360, -360, 360.001, -360.001, NaN, Infinity, -Infinity])("rejects step %s", (step) => {
    const input = sketch([line("l"), line("l1")]);
    expect(sketchSchema.safeParse({ ...input, constraints: [relation(["l", "l1"], 1, [0, 0], step)] }).success).toBe(false);
  });

  it("rejects pairwise repeated group angles and near repeats across zero", () => {
    const entities = Array.from({ length: 6 }, (_, index) => line(`l${index}`));
    for (const [count, step] of [[3, 180], [4, 120], [5, -90], [6, 72], [3, 180 + 2e-10]]) {
      const input = sketch(entities.slice(0, count));
      input.constraints = [relation(input.entities.map((entity) => entity.entity_id), 1, [0, 0], step)];
      expect(sketchSchema.safeParse(input).success).toBe(false);
    }
  });

  it("rejects invalid circle centers and short source lines", () => {
    const input = sketch([line("l"), line("l1")]);
    for (const center of [[NaN, 0], [Infinity, 0], [0, -Infinity], [10000.001, 0], [0, -10000.001], [0], [0, 0, 0]])
      expect(sketchSchema.safeParse({ ...input, constraints: [relation(["l", "l1"], 1, center as SketchPoint)] }).success).toBe(false);
    for (const length of [0, 5e-10, 1e-9])
      expect(sketchSchema.safeParse({ ...sketch([line("l", [0, 0], [length, 0]), line("l1")]), constraints: [relation(["l", "l1"])] }).success).toBe(false);
  });
});

describe("circular pattern creation", () => {
  it("preserves source objects and drivers and rotates every mixed column about an off-origin center", () => {
    const input = sketch([line("l"), arc("a"), circle("c"), line("other")]);
    input.constraints = [fixed("source_fixed", "l"), { constraint_id: "reference", kind: "radius", entity_ids: ["c"], value: null, positions: null, driving: false }];
    const before = structuredClone(input), center: SketchPoint = [1, -2], ids = ["c", "l", "a"];
    const result = create(input, ids, 4, center, 90);
    expect(input).toEqual(before);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    input.constraints.forEach((constraint, index) => expect(result.sketch.constraints[index]).toBe(constraint));
    expect(result.sketch.constraints[2]).toEqual({ constraint_id: result.patternId, kind: "circular_pattern", entity_ids: [...ids, ...result.copiedIds],
      value: null, positions: null, driving: true, pattern: { source_count: 3, center_mm: center, step_degrees: 90 } });
    expect(result.copiedIds).toHaveLength(9);
    expect(new Set(result.sketch.entities.map((entity) => entity.entity_id)).size).toBe(13);
    const transforms = [(p: SketchPoint): SketchPoint => [-p[1] - 1, p[0] - 3],
      (p: SketchPoint): SketchPoint => [2 - p[0], -4 - p[1]], (p: SketchPoint): SketchPoint => [p[1] + 3, -p[0] - 1]];
    for (let group = 1; group < 4; group++) for (let slot = 0; slot < 3; slot++) {
      const source = input.entities.find((entity) => entity.entity_id === ids[slot])!, copy = result.sketch.entities[4 + (group - 1) * 3 + slot];
      expect(copy.type).toBe(source.type);
      expect(copy.construction).toBe(source.construction);
      for (const parameter of [0, 0.25, 0.5, 0.75, 1]) {
        const expected = transforms[group - 1](entityPoint(source, parameter)), actual = entityPoint(copy, parameter);
        // Full-circle parameter seams remain local; its rotation is completely determined by its center and radius.
        if (source.type !== "circle") {
          expect(actual[0]).toBeCloseTo(expected[0], 10); expect(actual[1]).toBeCloseTo(expected[1], 10);
        }
      }
      if (source.type === "circle" && copy.type === "circle") {
        const expected = transforms[group - 1](source.center);
        expect(copy.center[0]).toBeCloseTo(expected[0], 10); expect(copy.center[1]).toBeCloseTo(expected[1], 10);
        expect(copy.radius).toBe(source.radius);
      }
    }
    center[0] = 99; ids.reverse();
    expect(result.sketch.constraints[2].pattern).toEqual({ source_count: 3, center_mm: [1, -2], step_degrees: 90 });
    expect(result.sketch.constraints[2].entity_ids.slice(0, 3)).toEqual(["c", "l", "a"]);
  });

  it.each([1, -1])("preserves authored through points and signed major arcs across the angular seam (%s)", (sign) => {
    const at = (degrees: number): SketchPoint => [8 + 3 * Math.cos(degrees * Math.PI / 180), -2 + 3 * Math.sin(degrees * Math.PI / 180)];
    const source: SketchEntity = authorSketchArc({ entity_id: "a", type: "arc", start: at(350 * sign), through: at(75 * sign), end: at(250 * sign), construction: true });
    const geometry = arcGeometry(source)!;
    expect(Math.abs(geometry.sweep)).toBeGreaterThan(Math.PI);
    expect(source.through).not.toEqual(entityPoint(source, 0.5));
    const result = create(sketch([source]), ["a"], 3, [8, -2], 45 * sign);
    for (let group = 1; group < 3; group++) {
      const copy = result.sketch.entities[group];
      if (copy.type !== "arc") throw new Error("Expected arc");
      const actual = arcGeometry(copy)!;
      expect(actual.center[0]).toBeCloseTo(8, 10); expect(actual.center[1]).toBeCloseTo(-2, 10);
      expect(actual.radius).toBeCloseTo(3, 10); expect(actual.sweep).toBeCloseTo(geometry.sweep, 10);
      expect(wrapped(actual.start - geometry.start - group * sign * Math.PI / 4)).toBeCloseTo(0, 10);
      for (const [key, angle] of [["start", 350], ["through", 75], ["end", 250]] as const) {
        const expected = at(sign * (angle + 45 * group));
        expect(copy[key][0]).toBeCloseTo(expected[0], 10); expect(copy[key][1]).toBeCloseTo(expected[1], 10);
      }
    }
  });

  it("accepts full-circle distribution at the exact budgets and copies with negative steps", () => {
    const input = sketch([line("l")]);
    input.constraints = Array.from({ length: 127 }, (_, index) => fixed(`f${index}`, "l"));
    const result = create(input, ["l"], 64, [0, 0], -360 / 64);
    expect(result.sketch.entities).toHaveLength(64); expect(result.sketch.constraints).toHaveLength(128);
    const source = line("l"), negative = create(sketch([source]), ["l"], 2, [1, -2], -90).sketch.entities[1];
    if (negative.type !== "line") throw new Error("Expected line");
    expect(negative.start[0]).toBeCloseTo(5, 10); expect(negative.start[1]).toBeCloseTo(-6, 10);
    expect(negative.end[0]).toBeCloseTo(6, 10); expect(negative.end[1]).toBeCloseTo(-8, 10);
  });

  it("rotates larger than one-turn spans without changing the requested group ordering", () => {
    const result = create(sketch([line("l", [5, 0], [6, 0])]), ["l"], 5, [0, 0], 100);
    const last = result.sketch.entities[4];
    if (last.type !== "line") throw new Error("Expected line");
    expect(last.start[0]).toBeCloseTo(5 * Math.cos(40 * Math.PI / 180), 10);
    expect(last.start[1]).toBeCloseTo(5 * Math.sin(40 * Math.PI / 180), 10);
    expect(result.sketch.constraints[0].entity_ids).toEqual(["l", ...result.copiedIds]);
    expect(result.sketch.constraints[0].pattern).toEqual({ source_count: 1, center_mm: [0, 0], step_degrees: 100 });
  });

  it("rejects invalid counts, centers, angle steps and source sets atomically", () => {
    const input = sketch([line("l"), { entity_id: "p", type: "point", position: [0, 0], construction: true }]), before = structuredClone(input);
    for (const count of [-1, 0, 1, 1.5, 65, NaN, Infinity])
      expect(circularPatternSketchEntities(input, ["l"], count, [0, 0], 90)).toHaveProperty("error");
    for (const center of [[NaN, 0], [0, Infinity], [10000.1, 0], [0, -10000.1], [0], [0, 0, 0]])
      expect(circularPatternSketchEntities(input, ["l"], 2, center as SketchPoint, 90)).toHaveProperty("error");
    for (const step of [0, 1e-9, 360, -360, Infinity, NaN, 180, 120])
      expect(circularPatternSketchEntities(input, ["l"], 4, [0, 0], step)).toHaveProperty("error");
    for (const ids of [[], ["l", "l"], ["missing"], ["p"], ["l", "p"], Array.from({ length: 33 }, (_, index) => `l${index}`)])
      expect(circularPatternSketchEntities(input, ids, 2, [0, 0], 90)).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it("rejects invalid geometry, generated bounds and whole-sketch budget overflow atomically", () => {
    const inputs = [sketch([line("l", [0, 0], [0, 0])]), sketch([line("l", [0, 0], [1e-9, 0])]),
      sketch([line("l", [0, 0], [NaN, 0])]), sketch([authorSketchArc({ ...arc("l"), type: "arc", start: [0, 0], through: [1, 0], end: [2, 0] })]),
      sketch([line("l", [9999, 9999], [10000, 9999])]),
      sketch([line("l"), line("bad", [0, 0], [0, 0])]),
      sketch(Array.from({ length: 64 }, (_, index) => line(index ? `l${index}` : "l"))),
      { ...sketch([line("l")]), constraints: Array.from({ length: 128 }, (_, index) => fixed(`f${index}`, "l")) },
      { ...sketch([line("l")]), constraints: [fixed("bad", "missing")] }];
    for (const input of inputs) {
      const before = structuredClone(input);
      expect(circularPatternSketchEntities(input, ["l"], 2, [0, 0], 45)).toHaveProperty("error");
      expect(input).toEqual(before);
    }
  });

  it("rejects generated ID collisions without changing the input", () => {
    const uuid = "00000000-0000-4000-8000-000000000000", input = sketch([line("l"), line(`pattern_${uuid.replaceAll("-", "")}`)]), before = structuredClone(input);
    const spy = vi.spyOn(crypto, "randomUUID").mockReturnValue(uuid);
    try { expect(circularPatternSketchEntities(input, ["l"], 2, [0, 0], 90)).toHaveProperty("error"); expect(input).toEqual(before); }
    finally { spy.mockRestore(); }
  });
});

describe("circular pattern resizing", () => {
  it("changes only relation parameters and retains existing source and copy IDs/objects", () => {
    const created = create(sketch([line("l"), arc("a"), circle("c")]), ["c", "l", "a"]), input = created.sketch;
    input.constraints.unshift(fixed("other", "l"));
    const before = structuredClone(input), center: SketchPoint = [-8, 7], result = resize(input, created.patternId, 3, center, -60);
    expect(input).toEqual(before);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    expect(result.sketch.constraints[0]).toBe(input.constraints[0]);
    expect(result.sketch.constraints[1]).toEqual({ ...input.constraints[1], pattern: { source_count: 3, center_mm: center, step_degrees: -60 } });
    expect(result.copiedIds).toEqual(created.copiedIds);
    expect(result.removedEntityIds).toEqual([]); expect(result.removedConstraintIds).toEqual([]);
    center[0] = 99;
    expect(result.sketch.constraints[1].pattern).toEqual({ source_count: 3, center_mm: [-8, 7], step_degrees: -60 });
  });

  it("adds only new groups from current sources and preserves old authored copy positions", () => {
    const created = create(sketch([line("l"), circle("c")]), ["c", "l"], 2), input = created.sketch;
    input.entities[0] = line("l", [10, 11], [14, 11]); input.entities[2] = circle(created.copiedIds[0], [123, 456]);
    const before = structuredClone(input), result = resize(input, created.patternId, 4, [1, -2], 90);
    expect(input).toEqual(before);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    expect(result.copiedIds.slice(0, 2)).toEqual(created.copiedIds); expect(result.copiedIds).toHaveLength(6);
    const expectedCenters = [[-4, -5], [4, -7]], expectedLines = [ [[-8, -15], [-12, -15]], [[14, -11], [14, -15]] ];
    for (let group = 0; group < 2; group++) {
      const copiedCircle = result.sketch.entities[4 + group * 2], copiedLine = result.sketch.entities[5 + group * 2];
      if (copiedCircle.type !== "circle" || copiedLine.type !== "line") throw new Error("Expected mixed group");
      copiedCircle.center.forEach((value, axis) => expect(value).toBeCloseTo(expectedCenters[group][axis], 10));
      copiedLine.start.forEach((value, axis) => expect(value).toBeCloseTo(expectedLines[group][0][axis], 10));
      copiedLine.end.forEach((value, axis) => expect(value).toBeCloseTo(expectedLines[group][1][axis], 10));
    }
  });

  it("returns the exact deletion list for confirmation and preserves unrelated dependent-pattern geometry", () => {
    const created = create(sketch([line("l"), circle("c"), line("other")]), ["c", "l"], 4), input = created.sketch;
    const removed = created.copiedIds.slice(2), dependent = linearPatternSketchEntities(input, [removed[1]], 2, [10, 0]);
    if ("error" in dependent) throw new Error(dependent.error);
    const dependentEntity = dependent.sketch.entities.at(-1)!;
    input.entities.push(dependentEntity);
    input.constraints.push(fixed("keep", "other"), fixed("drop_fixed", removed[0]),
      { constraint_id: "drop_equal", kind: "equal", entity_ids: ["l", removed[1]], value: null, positions: null, driving: true },
      { constraint_id: "drop_reference", kind: "length", entity_ids: [removed[3]], value: null, positions: null, driving: false }, dependent.sketch.constraints.at(-1)!);
    const before = structuredClone(input), result = resize(input, created.patternId, 2, [7, 8], -90);
    expect(input).toEqual(before);
    expect(result.removedEntityIds).toEqual(removed);
    expect(result.removedConstraintIds).toEqual(["drop_fixed", "drop_equal", "drop_reference", dependent.patternId]);
    expect(result.copiedIds).toEqual(created.copiedIds.slice(0, 2));
    expect(result.sketch.entities.at(-1)).toBe(dependentEntity);
    input.entities.filter((entity) => !removed.includes(entity.entity_id)).forEach((entity) =>
      expect(result.sketch.entities.find((kept) => kept.entity_id === entity.entity_id)).toBe(entity));
    expect(result.sketch.constraints[1]).toBe(input.constraints[1]);
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
    // The caller can cancel by discarding this proposed result; no geometry or relation in its draft was mutated.
    expect(input).toEqual(before);
  });

  it("rechecks repeated angles when count increases and accepts changing angle in the same update", () => {
    const created = create(sketch([line("l")]), ["l"], 3, [0, 0], 120), before = structuredClone(created.sketch);
    expect(resizeCircularSketchPattern(created.sketch, created.patternId, 4, [0, 0], 120)).toHaveProperty("error");
    expect(created.sketch).toEqual(before);
    expect(resize(created.sketch, created.patternId, 4, [0, 0], 90).copiedIds).toHaveLength(3);
  });

  it("rejects invalid updates, wrong relations and whole-sketch overflow without modifying input", () => {
    const created = create(sketch([line("l"), line("other")]), ["l"], 2), input = created.sketch, before = structuredClone(input);
    for (const [count, center, step] of [[1, [0, 0], 90], [2.5, [0, 0], 90], [64, [0, 0], 360 / 64], [2, [NaN, 0], 90], [2, [10000.1, 0], 90], [2, [0, 0], 0], [2, [0, 0], 360]] as [number, SketchPoint, number][])
      expect(resizeCircularSketchPattern(input, created.patternId, count, center, step)).toHaveProperty("error");
    for (const patternId of ["missing", "fixed"])
      expect(resizeCircularSketchPattern({ ...input, constraints: [...input.constraints, fixed("fixed", "l")] }, patternId, 2, [0, 0], 90)).toHaveProperty("error");
    expect(resizeCircularSketchPattern({ ...input, constraints: [{ ...input.constraints[0], entity_ids: ["missing", created.copiedIds[0]] }] }, created.patternId, 2, [0, 0], 90)).toHaveProperty("error");
    expect(input).toEqual(before);
  });
});
