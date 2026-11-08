import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it, vi } from "vitest";
import { sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, entityPoint, linearPatternSketchEntities, moveEntity, resizeLinearSketchPattern, type SketchPoint } from "./sketchGeometry";

const line = (entity_id: string, start: SketchPoint = [0, 0], end: SketchPoint = [2, 0], construction = false): SketchEntity =>
  ({ entity_id, type: "line", start, end, construction });
const circle = (entity_id: string, center: SketchPoint = [0, 0]): SketchEntity =>
  ({ entity_id, type: "circle", center, radius: 2, construction: true });
const arc = (entity_id: string): SketchEntity =>
  (authorSketchArc({ entity_id, type: "arc", start: [1, 0], through: [0, 1], end: [-1, 0], construction: false }));
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "pattern", name: "阵列", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});
const fixed = (constraint_id: string, entity_id: string): Sketch["constraints"][number] =>
  ({ constraint_id, kind: "fixed", entity_ids: [entity_id], value: null, positions: null, driving: true });
const relation = (entity_ids: string[], source_count = 1, step_mm: SketchPoint = [5, -3]): Sketch["constraints"][number] => ({
  constraint_id: "pattern_relation", kind: "linear_pattern", entity_ids, value: null, positions: null, driving: true,
  pattern: { source_count, step_mm },
});
function create(input: Sketch, sourceIds: string[], count = 3, step: SketchPoint = [5, -3]) {
  const result = linearPatternSketchEntities(input, sourceIds, count, step);
  if ("error" in result) throw new Error(result.error);
  return result;
}
function resize(input: Sketch, patternId: string, count: number, step: SketchPoint = [5, -3]) {
  const result = resizeLinearSketchPattern(input, patternId, count, step);
  if ("error" in result) throw new Error(result.error);
  return result;
}

describe("linear pattern schema", () => {
  it("accepts mixed source groups with corresponding types and an ordered persisted relation", () => {
    const input = sketch([line("l"), arc("a"), circle("c"), line("l1"), arc("a1"), circle("c1"), line("l2"), arc("a2"), circle("c2")]);
    input.constraints = [relation(input.entities.map((entity) => entity.entity_id), 3)];
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(input)))).toEqual(input);
    for (const step_mm of [[-10000, 0], [10000, 0], [0, -10000], [0, 10000], [-10000, 10000], [1.01e-9, 0]] as SketchPoint[])
      expect(sketchSchema.safeParse({ ...input, constraints: [relation(input.constraints[0].entity_ids, 3, step_mm)] }).success).toBe(true);
  });

  it("accepts 32 sources repeated twice and one source repeated 64 times", () => {
    const entities = Array.from({ length: 64 }, (_, index) => line(`l${index}`, [0, index], [2, index]));
    for (const sourceCount of [1, 32])
      expect(sketchSchema.safeParse({ ...sketch(entities), constraints: [relation(entities.map((entity) => entity.entity_id), sourceCount)] }).success).toBe(true);
  });

  it("requires complete distinct groups, an existing ID and matching column types", () => {
    const input = sketch([line("l"), line("l1"), line("l2"), arc("a"), arc("a1"), circle("c"), circle("c1")]);
    const invalid = [
      relation([]), relation(["l"]), relation(["l", "l"]), relation(["l", "missing"]),
      relation(["l", "l1", "l2"], 2), relation(["l", "l1"], 2),
      relation(["l", "a"]), relation(["l", "c"]), relation(["a", "c"]),
      relation(["l", "a", "a1", "l1"], 2), relation(["l", "a", "l1", "a1", "l2", "c1"], 2),
    ];
    for (const constraint of invalid)
      expect(sketchSchema.safeParse({ ...input, constraints: [constraint] }).success, JSON.stringify(constraint)).toBe(false);
  });

  it("rejects unsupported source types, including mixed groups", () => {
    const unsupported: SketchEntity[] = [
      { entity_id: "p", type: "point", position: [0, 0], construction: true },
      { entity_id: "e", type: "ellipse", center: [0, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false },
      { entity_id: "s", type: "spline", control_points: [[0, 0], [2, 0], [2, 2], [0, 2]], construction: false },
    ];
    for (const source of unsupported) {
      const copy = { ...source, entity_id: `${source.entity_id}1` };
      const input = sketch([source, copy, line("l"), line("l1")]);
      for (const constraint of [relation([source.entity_id, copy.entity_id]), relation(["l", source.entity_id, "l1", copy.entity_id], 2)])
        expect(sketchSchema.safeParse({ ...input, constraints: [constraint] }).success).toBe(false);
    }
  });

  it("requires nullable value/positions, driving and a strict bounded parameter object", () => {
    const input = sketch([line("l"), line("l1")]), constraint = relation(["l", "l1"]);
    const invalid = [
      { value: 1 }, { positions: [0, 1] }, { driving: false }, { pattern: null }, { pattern: undefined },
      { pattern: {} }, { pattern: { source_count: 1 } }, { pattern: { step_mm: [1, 0] } },
      ...[0, -1, 1.5, 33, NaN, Infinity].map((source_count) => ({ pattern: { source_count, step_mm: [1, 0] } })),
      ...[[0, 0], [1e-9, 0], [5e-10, 5e-10], [NaN, 1], [Infinity, 1], [-Infinity, 1], [10000.001, 0], [-10000.001, 0], [1], [1, 0, 1]].map((step_mm) => ({ pattern: { source_count: 1, step_mm } })),
      { pattern: { source_count: 1, step_mm: [1, 0], count: 2 } }, { count: 2 },
    ];
    for (const change of invalid)
      expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, ...change }] }).success, JSON.stringify(change)).toBe(false);
    expect(sketchSchema.parse({ ...input, constraints: [{ ...constraint, driving: undefined }] }).constraints[0].driving).toBe(true);
  });

  it("keeps pattern optional and nullable on existing kinds but rejects parameters there", () => {
    const input = sketch([line("l")]), constraint = fixed("fixed", "l");
    expect(sketchSchema.parse({ ...input, constraints: [constraint] }).constraints[0]).toEqual(constraint);
    expect(sketchSchema.parse({ ...input, constraints: [{ ...constraint, pattern: null }] }).constraints[0].pattern).toBeNull();
    expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, pattern: { source_count: 1, step_mm: [1, 0] } }] }).success).toBe(false);
  });

  it.each([0, 1e-9, 5e-10])("rejects source line length %s without tightening unrelated line constraints", (length) => {
    const input = sketch([line("l", [0, 0], [length, 0]), line("l1")]);
    expect(sketchSchema.safeParse({ ...input, constraints: [relation(["l", "l1"])] }).success).toBe(false);
    if (length > 0) expect(sketchSchema.safeParse({ ...input, constraints: [fixed("fixed", "l")] }).success).toBe(true);
  });
});

describe("linear pattern creation", () => {
  it("retains every original object and appends one relation and unique copies in selected group order", () => {
    const input = sketch([line("l", [0, 0], [2, 1]), arc("a"), circle("c"), line("other")]);
    input.constraints = [fixed("source_fixed", "l"), { constraint_id: "reference", kind: "radius", entity_ids: ["c"], value: null, positions: null, driving: false }];
    const before = structuredClone(input), step: SketchPoint = [5, -3], selected = ["c", "l", "a"];
    const result = create(input, selected, 3, step);
    expect(input).toEqual(before);
    expect(result.sketch).not.toBe(input);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    input.constraints.forEach((constraint, index) => expect(result.sketch.constraints[index]).toBe(constraint));
    expect(result.copiedIds).toEqual(result.sketch.entities.slice(input.entities.length).map((entity) => entity.entity_id));
    expect(result.sketch.constraints).toHaveLength(3);
    expect(result.sketch.constraints[2]).toEqual({
      constraint_id: result.patternId, kind: "linear_pattern", entity_ids: [...selected, ...result.copiedIds],
      value: null, positions: null, driving: true, pattern: { source_count: 3, step_mm: step },
    });
    for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++) {
      const source = input.entities.find((entity) => entity.entity_id === selected[slot])!;
      const copy = result.sketch.entities[input.entities.length + (group - 1) * 3 + slot];
      expect(copy).toEqual({ ...moveEntity(source, [group * step[0], group * step[1]]), entity_id: result.copiedIds[(group - 1) * 3 + slot] });
      expect(copy).not.toBe(source);
    }
    step[0] = 99;
    selected.reverse();
    expect(result.sketch.constraints[2].pattern).toMatchObject({ step_mm: [5, -3] });
    expect(result.sketch.constraints[2].entity_ids.slice(0, 3)).toEqual(["c", "l", "a"]);
    const second = create(result.sketch, ["l"], 2);
    expect(new Set(second.sketch.entities.map((entity) => entity.entity_id)).size).toBe(11);
    expect(new Set(second.sketch.constraints.map((constraint) => constraint.constraint_id)).size).toBe(4);
  });

  it.each([1, -1])("preserves the authored through point and signed major arc sweep %s", (sign) => {
    const at = (degrees: number): SketchPoint => [8 + 3 * Math.cos(degrees * Math.PI / 180), -2 + 3 * Math.sin(degrees * Math.PI / 180)];
    const source: SketchEntity = authorSketchArc({ entity_id: "a", type: "arc", start: at(350 * sign), through: at(75 * sign), end: at(250 * sign), construction: true });
    const geometry = arcGeometry(source)!;
    expect(Math.abs(geometry.sweep)).toBeGreaterThan(Math.PI);
    expect(source.through).not.toEqual(entityPoint(source, 0.5));
    const result = create(sketch([source]), ["a"], 3, [-5, 7]);
    for (let group = 1; group < 3; group++) {
      const copy = result.sketch.entities[group];
      if (copy.type !== "arc") throw new Error("Expected arc");
      const translated = arcGeometry(copy)!;
      expect(translated.radius).toBeCloseTo(geometry.radius, 10);
      expect(translated.start).toBeCloseTo(geometry.start, 10);
      expect(translated.sweep).toBeCloseTo(geometry.sweep, 10);
      for (const key of ["start", "through", "end"] as const)
        expect(copy[key]).toEqual([source[key][0] - group * 5, source[key][1] + group * 7]);
      for (const parameter of [0, 0.25, 0.5, 0.75, 1]) {
        const a = entityPoint(source, parameter), b = entityPoint(copy, parameter);
        expect(b[0]).toBeCloseTo(a[0] - group * 5, 10);
        expect(b[1]).toBeCloseTo(a[1] + group * 7, 10);
      }
    }
  });

  it.each(([[0, 10000], [0, -10000], [10000, 0], [-10000, 0]] as SketchPoint[]).map((step) => [step]))("accepts signed boundary step %j when coordinates fit", (step) => {
    const start: SketchPoint = step[0] > 0 ? [-2, 0] : [0, 0];
    expect(create(sketch([line("l", start, [start[0] + 2, 0])]), ["l"], 2, step).copiedIds).toHaveLength(1);
  });

  it("accepts exact entity and constraint budgets", () => {
    const single = sketch([line("l")]);
    single.constraints = Array.from({ length: 127 }, (_, index) => fixed(`fixed${index}`, "l"));
    const result = create(single, ["l"], 64, [0, 2]);
    expect(result.sketch.entities).toHaveLength(64);
    expect(result.sketch.constraints).toHaveLength(128);
    const many = sketch(Array.from({ length: 32 }, (_, index) => line(`l${index}`, [0, index], [2, index])));
    expect(create(many, many.entities.map((entity) => entity.entity_id), 2).sketch.entities).toHaveLength(64);
  });

  it.each([-1, 0, 1, 1.5, 65, NaN, Infinity])("rejects count %s atomically", (count) => {
    const input = sketch([line("l")]), before = structuredClone(input);
    expect(linearPatternSketchEntities(input, ["l"], count, [1, 0])).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it.each(([[0, 0], [1e-9, 0], [NaN, 1], [Infinity, 1], [0, -Infinity], [10000.001, 0], [0, -10000.001]] as SketchPoint[]).map((step) => [step]))("rejects step %j atomically", (step) => {
    const input = sketch([line("l")]), before = structuredClone(input);
    expect(linearPatternSketchEntities(input, ["l"], 2, step)).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it("rejects empty, repeated, missing, oversized or unsupported source sets", () => {
    const input = sketch([line("l"),
      { entity_id: "p", type: "point", position: [0, 0], construction: true },
      { entity_id: "e", type: "ellipse", center: [0, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false },
      { entity_id: "s", type: "spline", control_points: [[0, 0], [2, 0], [2, 2], [0, 2]], construction: false },
    ]);
    const before = structuredClone(input);
    for (const ids of [[], ["l", "l"], ["missing"], ["p"], ["e"], ["s"], ["l", "p"], Array.from({ length: 33 }, (_, index) => `l${index}`)])
      expect(linearPatternSketchEntities(input, ids, 2, [1, 0])).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it("rejects degenerate or out-of-bounds geometry, unrelated invalid data and whole-sketch budget overflow atomically", () => {
    const inputs = [
      sketch([line("l", [0, 0], [0, 0])]), sketch([line("l", [0, 0], [1e-9, 0])]),
      sketch([line("l", [0, 0], [NaN, 0])]), sketch([authorSketchArc({ ...arc("l"), type: "arc", start: [0, 0], through: [1, 0], end: [2, 0] })]),
      sketch([line("l", [9998, 0], [10000, 0])]), sketch([circle("l", [10000, 0])]),
      sketch([line("l"), line("bad", [0, 0], [0, 0])]),
      sketch(Array.from({ length: 64 }, (_, index) => line(index ? `l${index}` : "l", [0, index], [2, index]))),
      { ...sketch([line("l")]), constraints: Array.from({ length: 128 }, (_, index) => fixed(`fixed${index}`, "l")) },
      { ...sketch([line("l")]), constraints: [fixed("bad", "missing")] },
    ];
    for (const input of inputs) {
      const before = structuredClone(input);
      expect(linearPatternSketchEntities(input, ["l"], 2, [1, 0])).toHaveProperty("error");
      expect(input).toEqual(before);
    }
    expect(linearPatternSketchEntities(sketch([line("a"), line("b")]), ["a", "b"], 33, [1, 0])).toHaveProperty("error");
  });

  it("rejects generated ID collisions atomically", () => {
    const uuid = "00000000-0000-4000-8000-000000000000";
    const input = sketch([line("l"), line(`pattern_${uuid.replaceAll("-", "")}`)]), before = structuredClone(input);
    const spy = vi.spyOn(crypto, "randomUUID").mockReturnValue(uuid);
    try {
      expect(linearPatternSketchEntities(input, ["l"], 2, [1, 0])).toHaveProperty("error");
      expect(input).toEqual(before);
    } finally { spy.mockRestore(); }
  });
});

describe("linear pattern resizing", () => {
  it("updates only its relation and retains source/copy IDs and objects when the step changes", () => {
    const created = create(sketch([line("l"), arc("a"), circle("c")]), ["c", "l", "a"]);
    const input = created.sketch;
    input.constraints.unshift(fixed("other", "l"));
    const before = structuredClone(input), step: SketchPoint = [-8, 7];
    const result = resize(input, created.patternId, 3, step);
    expect(input).toEqual(before);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    expect(result.sketch.constraints[0]).toBe(input.constraints[0]);
    expect(result.sketch.constraints[1]).not.toBe(input.constraints[1]);
    expect(result.sketch.constraints[1]).toEqual({ ...input.constraints[1], pattern: { source_count: 3, step_mm: step } });
    expect(result.copiedIds).toEqual(created.copiedIds);
    expect(result.removedEntityIds).toEqual([]);
    expect(result.removedConstraintIds).toEqual([]);
    step[0] = 99;
    expect(result.sketch.constraints[1].pattern).toMatchObject({ step_mm: [-8, 7] });
  });

  it("adds only missing groups translated from the current source and keeps old authored copy positions", () => {
    const created = create(sketch([line("l"), circle("c")]), ["c", "l"], 2), input = created.sketch;
    input.entities[0] = line("l", [10, 11], [14, 11]);
    input.entities[2] = circle(created.copiedIds[0], [123, 456]);
    const before = structuredClone(input), result = resize(input, created.patternId, 4, [-3, 4]);
    expect(input).toEqual(before);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    expect(result.copiedIds.slice(0, 2)).toEqual(created.copiedIds);
    expect(result.copiedIds).toHaveLength(6);
    for (let group = 2; group < 4; group++) for (let slot = 0; slot < 2; slot++) {
      const source = input.entities[slot ? 0 : 1], copy = result.sketch.entities[4 + (group - 2) * 2 + slot];
      expect(copy).toEqual({ ...moveEntity(source, [-3 * group, 4 * group]), entity_id: result.copiedIds[(group - 1) * 2 + slot] });
    }
    expect(result.removedEntityIds).toEqual([]);
    expect(result.removedConstraintIds).toEqual([]);
    expect(new Set(result.sketch.entities.map((entity) => entity.entity_id)).size).toBe(8);
  });

  it("removes tail groups and reports all their referencing constraints, preserving other-pattern entities", () => {
    const created = create(sketch([line("l"), circle("c"), line("other")]), ["c", "l"], 4);
    const removed = created.copiedIds.slice(2), input = created.sketch, originalRelation = input.constraints[0];
    const dependent = create(input, [removed[1]], 2);
    const dependentEntity = dependent.sketch.entities.at(-1)!;
    input.entities.push(dependentEntity);
    input.constraints.push(
      fixed("keep", "other"), fixed("drop_fixed", removed[0]),
      { constraint_id: "drop_equal", kind: "equal", entity_ids: ["l", removed[1]], value: null, positions: null, driving: true },
      { constraint_id: "drop_reference", kind: "length", entity_ids: [removed[3]], value: null, positions: null, driving: false },
      dependent.sketch.constraints.at(-1)!,
    );
    const before = structuredClone(input), result = resize(input, created.patternId, 2, [7, 8]);
    expect(input).toEqual(before);
    expect(result.removedEntityIds).toEqual(removed);
    expect(result.removedConstraintIds).toEqual(["drop_fixed", "drop_equal", "drop_reference", dependent.patternId]);
    expect(result.copiedIds).toEqual(created.copiedIds.slice(0, 2));
    expect(result.sketch.entities.at(-1)).toBe(dependentEntity);
    for (const entity of input.entities.filter((entity) => !removed.includes(entity.entity_id)))
      expect(result.sketch.entities.find((kept) => kept.entity_id === entity.entity_id)).toBe(entity);
    expect(result.sketch.constraints[1]).toBe(input.constraints[1]);
    expect(result.sketch.constraints[0]).toEqual({ ...originalRelation, entity_ids: ["c", "l", ...created.copiedIds.slice(0, 2)], pattern: { source_count: 2, step_mm: [7, 8] } });
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
  });

  it("retains remaining IDs after shrinking and allocates fresh IDs when growing again", () => {
    const created = create(sketch([line("l")]), ["l"], 4), shrunk = resize(created.sketch, created.patternId, 2);
    const grown = resize(shrunk.sketch, created.patternId, 4);
    expect(grown.copiedIds[0]).toBe(created.copiedIds[0]);
    expect(grown.copiedIds.slice(1).some((id) => created.copiedIds.slice(1).includes(id))).toBe(false);
    shrunk.sketch.entities.forEach((entity, index) => expect(grown.sketch.entities[index]).toBe(entity));
  });

  it("accepts the exact budget without appending another relation", () => {
    const created = create(sketch([line("l")]), ["l"], 2), input = created.sketch;
    input.constraints.push(...Array.from({ length: 127 }, (_, index) => fixed(`fixed${index}`, "l")));
    const result = resize(input, created.patternId, 64, [0, 2]);
    expect(result.sketch.entities).toHaveLength(64);
    expect(result.sketch.constraints).toHaveLength(128);
  });

  it("rejects bad counts, steps and relation IDs atomically", () => {
    const created = create(sketch([line("l")]), ["l"], 2), input = created.sketch, before = structuredClone(input);
    input.constraints.push(fixed("fixed", "l"));
    for (const count of [-1, 0, 1, 1.5, 65, NaN, Infinity])
      expect(resizeLinearSketchPattern(input, created.patternId, count, [1, 0])).toHaveProperty("error");
    for (const step of [[0, 0], [1e-9, 0], [NaN, 1], [Infinity, 0], [0, -Infinity], [10000.001, 0], [0, -10000.001]] as SketchPoint[])
      expect(resizeLinearSketchPattern(input, created.patternId, 2, step)).toHaveProperty("error");
    for (const id of ["missing", "fixed"])
      expect(resizeLinearSketchPattern(input, id, 2, [1, 0])).toHaveProperty("error");
    expect(input).toEqual({ ...before, constraints: [...before.constraints, fixed("fixed", "l")] });
  });

  it("rejects new coordinate overflow, whole-sketch overflow and invalid original data atomically", () => {
    const created = create(sketch([line("l")]), ["l"], 2);
    const crowded = structuredClone(created.sketch);
    crowded.entities.push(...Array.from({ length: 62 }, (_, index) => line(`other${index}`, [0, index], [2, index])));
    const badSource = structuredClone(created.sketch); badSource.entities[0] = line("l", [0, 0], [1e-9, 0]);
    const badConstraint = structuredClone(created.sketch); badConstraint.constraints.push(fixed("bad", "missing"));
    const badCopy = structuredClone(created.sketch); badCopy.entities[1] = circle(created.copiedIds[0]);
    const duplicate = structuredClone(created.sketch); duplicate.entities.push(line("l"));
    for (const [input, count, step] of [
      [created.sketch, 3, [10000, 0]], [crowded, 3, [1, 0]], [badSource, 3, [1, 0]],
      [badConstraint, 2, [1, 0]], [badCopy, 2, [1, 0]], [duplicate, 2, [1, 0]],
    ] as [Sketch, number, SketchPoint][]) {
      const before = structuredClone(input);
      expect(resizeLinearSketchPattern(input, created.patternId, count, step)).toHaveProperty("error");
      expect(input).toEqual(before);
    }
  });

  it("rejects generated copy ID collisions atomically", () => {
    const uuid = "00000000-0000-4000-8000-000000000000", created = create(sketch([line("l")]), ["l"], 2);
    created.sketch.entities.push(line(`pattern_${uuid.replaceAll("-", "")}`));
    const before = structuredClone(created.sketch), spy = vi.spyOn(crypto, "randomUUID").mockReturnValue(uuid);
    try {
      expect(resizeLinearSketchPattern(created.sketch, created.patternId, 3, [1, 0])).toHaveProperty("error");
      expect(created.sketch).toEqual(before);
    } finally { spy.mockRestore(); }
  });
});
