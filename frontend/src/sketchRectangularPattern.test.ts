import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it, vi } from "vitest";
import { sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, entityPoint, linearPatternSketchEntities, moveEntity, rectangularPatternSketchEntities,
  resizeRectangularSketchPattern, type SketchPoint } from "./sketchGeometry";

const line = (entity_id: string, start: SketchPoint = [0, 0], end: SketchPoint = [2, 0], construction = false): SketchEntity =>
  ({ entity_id, type: "line", start, end, construction });
const circle = (entity_id: string, center: SketchPoint = [1, 2]): SketchEntity =>
  ({ entity_id, type: "circle", center, radius: 2, construction: true });
const arc = (entity_id: string): SketchEntity =>
  (authorSketchArc({ entity_id, type: "arc", start: [1, 0], through: [0, 1], end: [-1, 0], construction: false }));
const sketch = (entities: SketchEntity[]): Sketch => ({
  sketch_id: "pattern", name: "阵列", plane: "XY", origin: [0, 0, 0], datum_definition_id: null, datum_id: null,
  entities, constraints: [], created_at: "2026-11-06T00:00:00Z", modified_at: "2026-11-06T00:00:00Z",
});
const fixed = (constraint_id: string, entity_id: string): Sketch["constraints"][number] =>
  ({ constraint_id, kind: "fixed", entity_ids: [entity_id], value: null, positions: null, driving: true });
const relation = (entity_ids: string[], source_count = 1, column_count = 2, step_mm: SketchPoint = [5, -3]): Sketch["constraints"][number] => ({
  constraint_id: "pattern_relation", kind: "rectangular_pattern", entity_ids, value: null, positions: null, driving: true,
  pattern: { source_count, column_count, step_mm },
});
function create(input: Sketch, sourceIds: string[], columns = 2, rows = 2, step: SketchPoint = [5, -3]) {
  const result = rectangularPatternSketchEntities(input, sourceIds, columns, rows, step);
  if ("error" in result) throw new Error(result.error);
  return result;
}
function resize(input: Sketch, patternId: string, columns: number, rows: number, step: SketchPoint = [5, -3]) {
  const result = resizeRectangularSketchPattern(input, patternId, columns, rows, step);
  if ("error" in result) throw new Error(result.error);
  return result;
}
const at = (input: Sketch, entityId: string) => input.entities.find((entity) => entity.entity_id === entityId)!;
const group = (input: Sketch, patternId: string, column: number, row: number) => {
  const constraint = input.constraints.find((item) => item.constraint_id === patternId)!;
  const pattern = constraint.pattern!;
  if (!("column_count" in pattern)) throw new Error("Missing rectangular pattern parameters");
  const offset = (row * pattern.column_count + column) * pattern.source_count;
  return constraint.entity_ids.slice(offset, offset + pattern.source_count);
};

describe("rectangular pattern schema", () => {
  it("persists row-major mixed source groups and derives rows from references", () => {
    const input = sketch([line("l"), arc("a"), circle("c"), line("l1"), arc("a1"), circle("c1"),
      line("l2"), arc("a2"), circle("c2"), line("l3"), arc("a3"), circle("c3")]);
    input.constraints = [relation(input.entities.map((entity) => entity.entity_id), 3)];
    expect(sketchSchema.parse(JSON.parse(JSON.stringify(input)))).toEqual(input);
    expect(input.constraints[0].pattern).toEqual({ source_count: 3, column_count: 2, step_mm: [5, -3] });
  });

  it("accepts the 64-reference and 32-source boundaries with one active axis", () => {
    const entities = Array.from({ length: 64 }, (_, index) => line(`l${index}`, [0, index], [2, index]));
    for (const [sourceCount, columns, step] of [[1, 64, [1, 0]], [1, 1, [0, -1]], [32, 2, [-1, 0]], [32, 1, [0, 1]]] as [number, number, SketchPoint][])
      expect(sketchSchema.safeParse({ ...sketch(entities), constraints: [relation(entities.map((entity) => entity.entity_id), sourceCount, columns, step)] }).success).toBe(true);
  });

  it("allows unused zero axes and signed finite step boundaries", () => {
    const input = sketch([line("l"), line("l1"), line("l2"), line("l3")]);
    for (const [columns, step] of [[4, [-10000, 0]], [1, [0, 10000]], [2, [-10000, 10000]],
      [2, [1.01e-9, -1.01e-9]]] as [number, SketchPoint][])
      expect(sketchSchema.safeParse({ ...input, constraints: [relation(["l", "l1", "l2", "l3"], 1, columns, step)] }).success).toBe(true);
  });

  it("rejects incomplete cells, duplicate or missing references and mismatched entity types", () => {
    const input = sketch([line("l"), line("l1"), line("l2"), arc("a"), arc("a1"), circle("c")]);
    for (const constraint of [relation([]), relation(["l"]), relation(["l", "l"]), relation(["l", "missing"]),
      relation(["l", "l1", "l2"], 1, 2), relation(["l", "l1", "l2"], 2, 1),
      relation(["l", "l1"], 2, 1), relation(["l", "a"]), relation(["a", "c"]),
      relation(["l", "a", "a1", "l1"], 2)])
      expect(sketchSchema.safeParse({ ...input, constraints: [constraint] }).success).toBe(false);
  });

  it("rejects unsupported point ellipse and spline sources", () => {
    const entities: SketchEntity[] = [
      { entity_id: "p", type: "point", position: [0, 0], construction: true },
      { entity_id: "e", type: "ellipse", center: [0, 0], major_radius: 2, minor_radius: 1, rotation_degrees: 0, construction: false },
      { entity_id: "s", type: "spline", control_points: [[0, 0], [2, 0], [2, 2], [0, 2]], construction: false },
    ];
    for (const source of entities) {
      const copy = { ...source, entity_id: `${source.entity_id}1` };
      expect(sketchSchema.safeParse({ ...sketch([source, copy]), constraints: [relation([source.entity_id, copy.entity_id])] }).success).toBe(false);
      expect(rectangularPatternSketchEntities(sketch([source]), [source.entity_id], 2, 1, [1, 0])).toHaveProperty("error");
    }
  });

  it("requires strict rectangular parameters and a driving relation", () => {
    const input = sketch([line("l"), line("l1"), line("l2"), line("l3")]), constraint = relation(["l", "l1", "l2", "l3"]);
    const invalid = [
      { pattern: null }, { pattern: undefined }, { value: 1 }, { positions: [0, 1] }, { driving: false },
      ...[0, 1.5, 33, "1", true].map((source_count) => ({ pattern: { source_count, column_count: 2, step_mm: [1, 1] } })),
      ...[0, 1.5, 3, 65, "2", true].map((column_count) => ({ pattern: { source_count: 1, column_count, step_mm: [1, 1] } })),
      ...[[0, 1], [1, 0], [1e-9, 1], [1, -1e-9], [NaN, 1], [1, Infinity], [10000.1, 1], [1, -10000.1], [1], [1, 1, 1]]
        .map((step_mm) => ({ pattern: { source_count: 1, column_count: 2, step_mm } })),
      { pattern: { source_count: 1, column_count: 2, step_mm: [1, 1], rows: 2 } },
      { pattern: { source_count: 1, column_count: 2, step_mm: [1, 1], count: 4 } },
      { pattern: { source_count: 1, column_count: 2, step_mm: [1, 1], center_mm: [0, 0], step_degrees: 90 } },
    ];
    for (const change of invalid)
      expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, ...change }] }).success, JSON.stringify(change)).toBe(false);
    expect(sketchSchema.parse({ ...input, constraints: [{ ...constraint, driving: undefined }] }).constraints[0].driving).toBe(true);
  });

  it("rejects rectangular parameters on linear circular and ordinary constraints", () => {
    const input = sketch([line("l"), line("l1")]), constraint = relation(["l", "l1"]);
    for (const kind of ["linear_pattern", "circular_pattern", "fixed"])
      expect(sketchSchema.safeParse({ ...input, constraints: [{ ...constraint, kind }] }).success).toBe(false);
  });

  it.each([0, 1e-9, 5e-10])("rejects pattern source length %s", (length) => {
    const input = sketch([line("l", [0, 0], [length, 0]), line("l1")]);
    expect(sketchSchema.safeParse({ ...input, constraints: [relation(["l", "l1"])] }).success).toBe(false);
  });
});

describe("rectangular pattern creation", () => {
  it("translates mixed groups in row-major order and preserves sources and authored constraints", () => {
    const input = sketch([line("l"), arc("a"), circle("c"), line("other")]);
    input.constraints = [fixed("source_fixed", "l")];
    const before = structuredClone(input), sourceIds = ["c", "l", "a"], step: SketchPoint = [5, -3];
    const result = create(input, sourceIds, 2, 2, step);
    expect(input).toEqual(before);
    expect(result.copiedIds).toHaveLength(9);
    expect(new Set([...sourceIds, ...result.copiedIds]).size).toBe(12);
    input.entities.forEach((entity, index) => expect(result.sketch.entities[index]).toBe(entity));
    expect(result.sketch.constraints[0]).toBe(input.constraints[0]);
    expect(result.sketch.constraints).toHaveLength(2);
    expect(result.sketch.constraints[1]).toMatchObject({ constraint_id: result.patternId, kind: "rectangular_pattern",
      entity_ids: [...sourceIds, ...result.copiedIds], value: null, positions: null, driving: true,
      pattern: { source_count: 3, column_count: 2, step_mm: step } });
    const pattern = result.sketch.constraints[1].pattern!;
    expect("step_mm" in pattern && pattern.step_mm).not.toBe(step);
    for (const [column, row] of [[1, 0], [0, 1], [1, 1]]) {
      group(result.sketch, result.patternId, column, row).forEach((id, index) => {
        const source = at(input, sourceIds[index]), copy = at(result.sketch, id), delta: SketchPoint = [column * 5, row * -3];
        expect(copy).toEqual({ ...moveEntity(source, delta), entity_id: id });
        expect(copy.construction).toBe(source.construction);
        for (const parameter of [0, 0.25, 0.5, 0.75, 1]) {
          const expected = entityPoint(source, parameter), actual = entityPoint(copy, parameter);
          expect(actual[0]).toBeCloseTo(expected[0] + delta[0], 10);
          expect(actual[1]).toBeCloseTo(expected[1] + delta[1], 10);
        }
        if (source.type === "arc" && copy.type === "arc") {
          expect(copy.through).toEqual([source.through[0] + delta[0], source.through[1] + delta[1]]);
          expect(arcGeometry(copy)!.sweep).toBeCloseTo(arcGeometry(source)!.sweep, 12);
        }
      });
    }
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
    // Cancellation discards the proposed sketch, leaving the caller's draft unchanged.
    expect(input).toEqual(before);
  });

  it.each([[2, 1, [-5, 0]], [1, 2, [0, -3]], [1, 64, [0, 1]], [64, 1, [1, 0]]] as [number, number, SketchPoint][])
    ("accepts %s columns and %s rows with one active axis", (columns, rows, step) => {
      const result = create(sketch([line("l")]), ["l"], columns, rows, step);
      expect(result.copiedIds).toHaveLength(columns * rows - 1);
      expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
    });

  it("rejects invalid counts, active-axis steps and source selections without modifying the draft", () => {
    const input = sketch([line("l"), arc("a")]), before = structuredClone(input);
    for (const ids of [[], ["l", "l"], ["missing"], Array.from({ length: 33 }, (_, index) => `l${index}`)])
      expect(rectangularPatternSketchEntities(input, ids, 2, 2, [1, 1])).toHaveProperty("error");
    for (const [columns, rows, step] of [[1, 1, [1, 1]], [0, 2, [1, 1]], [2, -1, [1, 1]], [2.5, 2, [1, 1]],
      [2, 1.5, [1, 1]], [65, 1, [1, 0]], [8, 9, [1, 1]], [2, 2, [0, 1]], [2, 2, [1, 0]],
      [2, 1, [1e-9, 0]], [1, 2, [0, -1e-9]], [2, 2, [NaN, 1]], [2, 2, [1, Infinity]],
      [2, 2, [10000.1, 1]], [2, 2, [1, -10000.1]], [2, 2, [1]], [2, 2, [1, 1, 1]]] as [number, number, SketchPoint][])
      expect(rectangularPatternSketchEntities(input, ["l"], columns, rows, step)).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it("checks full-sketch entity, constraint and coordinate budgets", () => {
    const input = sketch([line("l"), line("other")]), before = structuredClone(input);
    expect(rectangularPatternSketchEntities(input, ["l"], 8, 8, [1, 1])).toHaveProperty("error");
    expect(rectangularPatternSketchEntities(input, ["l", "other"], 8, 8, [1, 1])).toHaveProperty("error");
    const constrained = { ...input, constraints: Array.from({ length: 128 }, (_, index) => fixed(`f${index}`, "l")) };
    expect(rectangularPatternSketchEntities(constrained, ["l"], 2, 1, [5, 0])).toHaveProperty("error");
    expect(rectangularPatternSketchEntities(sketch([line("l", [9998, 0], [10000, 0])]), ["l"], 2, 1, [1, 0])).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it("rejects generated entity and constraint ID collisions atomically", () => {
    const uuid = "00000000-0000-0000-0000-000000000001", suffix = uuid.replaceAll("-", "");
    const random = vi.spyOn(crypto, "randomUUID").mockReturnValue(uuid);
    try {
      const input = sketch([line("l"), line(`pattern_${suffix}`)]), before = structuredClone(input);
      expect(rectangularPatternSketchEntities(input, ["l"], 2, 1, [5, 0])).toHaveProperty("error");
      expect(input).toEqual(before);
      expect(rectangularPatternSketchEntities(sketch([line("l")]), ["l"], 2, 2, [5, 3])).toHaveProperty("error");
      const constrained = sketch([line("l")]); constrained.constraints = [fixed(`constraint_${suffix}`, "l")];
      expect(rectangularPatternSketchEntities(constrained, ["l"], 2, 1, [5, 0])).toHaveProperty("error");
    } finally { random.mockRestore(); }
  });
});

describe("rectangular pattern resizing", () => {
  it("inserts columns and rows while preserving IDs and objects in every existing cell", () => {
    const created = create(sketch([line("l"), circle("c")]), ["c", "l"]), input = created.sketch;
    const before = structuredClone(input), result = resize(input, created.patternId, 3, 3, [7, -4]);
    expect(input).toEqual(before);
    expect(result.copiedIds).toHaveLength(16);
    expect(result.removedEntityIds).toEqual([]); expect(result.removedConstraintIds).toEqual([]);
    for (const [column, row] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      const ids = group(input, created.patternId, column, row);
      expect(group(result.sketch, created.patternId, column, row)).toEqual(ids);
      ids.forEach((id) => expect(at(result.sketch, id)).toBe(at(input, id)));
    }
    for (const [column, row] of [[2, 0], [2, 1], [0, 2], [1, 2], [2, 2]])
      group(result.sketch, created.patternId, column, row).forEach((id, index) => {
        expect(created.copiedIds).not.toContain(id);
        expect(at(result.sketch, id)).toEqual({ ...moveEntity(at(input, ["c", "l"][index]), [column * 7, row * -4]), entity_id: id });
      });
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
  });

  it("uses current sources for new cells and keeps old authored positions after changing step", () => {
    const created = create(sketch([line("l"), circle("c")]), ["c", "l"], 2, 2), input = created.sketch;
    input.entities[0] = line("l", [10, 11], [14, 11]);
    input.entities[1] = circle("c", [20, 21]);
    input.entities[2] = circle(created.copiedIds[0], [123, 456]);
    const before = structuredClone(input), result = resize(input, created.patternId, 3, 2, [-6, 8]);
    expect(input).toEqual(before);
    input.entities.forEach((entity) => expect(at(result.sketch, entity.entity_id)).toBe(entity));
    expect(at(result.sketch, group(result.sketch, created.patternId, 2, 1)[0])).toMatchObject({ center: [8, 29] });
    expect(at(result.sketch, group(result.sketch, created.patternId, 2, 1)[1])).toMatchObject({ start: [-2, 19], end: [2, 19] });
    const sameSize = resize(input, created.patternId, 2, 2, [-6, 8]);
    expect(sameSize.copiedIds).toEqual(created.copiedIds);
    input.entities.forEach((entity) => expect(at(sameSize.sketch, entity.entity_id)).toBe(entity));
    expect(sameSize.sketch.constraints[0].pattern).toEqual({ source_count: 2, column_count: 2, step_mm: [-6, 8] });
  });

  it("removes the rightmost cells in each row and drops every referencing constraint", () => {
    const created = create(sketch([line("l"), circle("c")]), ["l", "c"], 3, 2), input = created.sketch;
    const removed = [...group(input, created.patternId, 2, 0), ...group(input, created.patternId, 2, 1)];
    const dependent = linearPatternSketchEntities(input, [removed[0]], 2, [1, 0]);
    if ("error" in dependent) throw new Error(dependent.error);
    const dependentEntity = dependent.sketch.entities.at(-1)!;
    input.entities.push(dependentEntity);
    input.constraints.push(fixed("keep_fixed", "l"), fixed("drop_fixed", removed[0]),
      { constraint_id: "drop_equal", kind: "equal", entity_ids: [removed[1], "c"], value: null, positions: null, driving: true },
      { constraint_id: "drop_reference", kind: "length", entity_ids: [removed[2]], value: null, positions: null, driving: false },
      dependent.sketch.constraints.at(-1)!);
    const before = structuredClone(input), result = resize(input, created.patternId, 2, 2, [7, 8]);
    expect(input).toEqual(before);
    expect(result.removedEntityIds).toEqual(removed);
    expect(result.removedConstraintIds).toEqual(["drop_fixed", "drop_equal", "drop_reference", dependent.patternId]);
    expect(result.copiedIds).toEqual([...group(input, created.patternId, 1, 0), ...group(input, created.patternId, 0, 1), ...group(input, created.patternId, 1, 1)]);
    expect(result.sketch.entities.at(-1)).toBe(dependentEntity);
    input.entities.filter((entity) => !removed.includes(entity.entity_id)).forEach((entity) => expect(at(result.sketch, entity.entity_id)).toBe(entity));
    expect(result.sketch.constraints[1]).toBe(input.constraints[1]);
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
    expect(input).toEqual(before);
  });

  it("changes both dimensions by removing old cells and creating only newly present cells", () => {
    const created = create(sketch([arc("a")]), ["a"], 3, 2), input = created.sketch;
    const removed = [...group(input, created.patternId, 2, 0), ...group(input, created.patternId, 2, 1)];
    const result = resize(input, created.patternId, 2, 3, [4, -7]);
    expect(result.removedEntityIds).toEqual(removed);
    for (const [column, row] of [[0, 0], [1, 0], [0, 1], [1, 1]])
      expect(group(result.sketch, created.patternId, column, row)).toEqual(group(input, created.patternId, column, row));
    for (const [column, row] of [[0, 2], [1, 2]]) {
      const id = group(result.sketch, created.patternId, column, row)[0];
      expect(at(result.sketch, id)).toEqual({ ...moveEntity(at(input, "a"), [column * 4, row * -7]), entity_id: id });
    }
  });

  it("removes rows and supports switching from one active axis to the other", () => {
    const created = create(sketch([line("l")]), ["l"], 1, 3, [0, -3]), input = created.sketch;
    const result = resize(input, created.patternId, 3, 1, [-5, 0]);
    expect(result.removedEntityIds).toEqual(created.copiedIds);
    expect(result.copiedIds).toHaveLength(2);
    expect(result.copiedIds.every((id) => !created.copiedIds.includes(id))).toBe(true);
    expect(at(result.sketch, "l")).toBe(at(input, "l"));
    expect(at(result.sketch, group(result.sketch, created.patternId, 2, 0)[0])).toMatchObject({ start: [-10, 0], end: [-8, 0] });
    expect(sketchSchema.safeParse(result.sketch).success).toBe(true);
  });

  it("rejects invalid dimensions, steps, relations and full-sketch overflow without mutation", () => {
    const created = create(sketch([line("l"), line("other")]), ["l"]), input = created.sketch, before = structuredClone(input);
    for (const [columns, rows, step] of [[1, 1, [0, 0]], [0, 2, [1, 1]], [2.5, 2, [1, 1]], [2, 1.5, [1, 1]],
      [8, 8, [1, 1]], [65, 1, [1, 0]], [2, 2, [0, 1]], [2, 2, [1, 0]], [2, 2, [NaN, 1]],
      [2, 2, [10000.1, 1]], [2, 2, [1, Infinity]]] as [number, number, SketchPoint][])
      expect(resizeRectangularSketchPattern(input, created.patternId, columns, rows, step)).toHaveProperty("error");
    for (const patternId of ["missing", "fixed"])
      expect(resizeRectangularSketchPattern({ ...input, constraints: [...input.constraints, fixed("fixed", "l")] }, patternId, 2, 2, [1, 1])).toHaveProperty("error");
    expect(resizeRectangularSketchPattern({ ...input, constraints: [{ ...input.constraints[0], entity_ids: ["missing", ...created.copiedIds] }] }, created.patternId, 2, 2, [1, 1])).toHaveProperty("error");
    const linear = linearPatternSketchEntities(sketch([line("l")]), ["l"], 2, [1, 0]);
    if ("error" in linear) throw new Error(linear.error);
    expect(resizeRectangularSketchPattern(linear.sketch, linear.patternId, 2, 2, [1, 1])).toHaveProperty("error");
    expect(input).toEqual(before);
  });

  it("rechecks new-cell coordinates and UUID uniqueness before returning a draft", () => {
    const created = create(sketch([line("l")]), ["l"], 2, 1, [1, 0]), input = created.sketch;
    input.entities[0] = line("l", [9998, 0], [10000, 0]);
    const before = structuredClone(input);
    expect(resizeRectangularSketchPattern(input, created.patternId, 3, 1, [1, 0])).toHaveProperty("error");
    expect(input).toEqual(before);
    const random = vi.spyOn(crypto, "randomUUID").mockReturnValue("00000000-0000-0000-0000-000000000001");
    try {
      expect(resizeRectangularSketchPattern(created.sketch, created.patternId, 2, 2, [-5, 3])).toHaveProperty("error");
    } finally { random.mockRestore(); }
    expect(input).toEqual(before);
  });
});
