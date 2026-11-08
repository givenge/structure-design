import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import type { SketchEntity } from "./schema";
import { arcGeometry, extendArcAtIntersection, extendLineAtIntersection, trimArcAtIntersection, trimLineAtIntersection } from "./sketchGeometry";

const line = (entity_id: string, start: [number, number], end: [number, number]): SketchEntity =>
  ({ entity_id, type: "line", start, end, construction: false });

describe("single-intersection line trim and extend", () => {
  it("trims the clicked side to one finite boundary intersection", () => {
    const entities = [line("target", [-10, 0], [10, 0]), line("boundary", [0, -5], [0, 5])];
    expect(trimLineAtIntersection(entities, [-5, 0], 0.1)).toEqual({
      entity: { ...entities[0], start: [0, 0] },
    });
    expect(trimLineAtIntersection(entities, [5, 0], 0.1)).toEqual({
      entity: { ...entities[0], end: [0, 0] },
    });
  });

  it("extends either endpoint only to a finite boundary segment", () => {
    expect(extendLineAtIntersection([
      line("target", [2, 0], [8, 0]), line("boundary", [0, -5], [0, 5]),
    ], [2, 0], 0.1)).toEqual({
      entity: { ...line("target", [2, 0], [8, 0]), start: [0, 0] },
    });
    expect(extendLineAtIntersection([
      line("target", [0, 0], [8, 0]), line("boundary", [12, -5], [12, 5]),
    ], [8, 0], 0.1)).toEqual({
      entity: { ...line("target", [0, 0], [8, 0]), end: [12, 0] },
    });
  });

  it("rejects a cursor on the intersection and multiple boundaries", () => {
    expect(trimLineAtIntersection([
      line("target", [-10, 0], [10, 0]), line("boundary", [0, -5], [0, 5]),
    ], [0.05, 0], 0.1)).toMatchObject({ error: expect.stringContaining("一侧") });
    expect(trimLineAtIntersection([
      line("target", [-10, 0], [10, 0]), line("boundary", [0, -5], [0, 5]),
    ], [0, 0], 0.1)).toMatchObject({ error: expect.stringContaining("无法确定修剪目标") });
    expect(trimLineAtIntersection([
      line("target", [-10, 0], [10, 0]), line("left", [-5, -5], [-5, 5]), line("right", [5, -5], [5, 5]),
    ], [-8, 0], 0.1)).toMatchObject({ error: expect.stringContaining("多个交点") });
    expect(extendLineAtIntersection([
      line("target", [2, 0], [8, 0]), line("left", [0, -5], [0, 5]), line("left2", [-2, -5], [-2, 5]),
    ], [2, 0], 0.1)).toMatchObject({ error: expect.stringContaining("多个边界交点") });
  });

  it("rejects lines without a finite crossing boundary", () => {
    expect(trimLineAtIntersection([
      line("target", [-10, 0], [10, 0]), line("parallel", [-10, 2], [10, 2]),
    ], [-5, 0], 0.1)).toMatchObject({ error: expect.stringContaining("没有内部交点") });
    expect(extendLineAtIntersection([
      line("target", [2, 0], [8, 0]), line("boundary", [0, 2], [0, 5]),
    ], [2, 0], 0.1)).toMatchObject({ error: expect.stringContaining("没有边界线段交点") });
  });

  it("uses circle roots and filters intersections to the authored arc sweep", () => {
    const circle: SketchEntity = { entity_id: "circle", type: "circle", center: [0, 0], radius: 5, construction: true };
    expect(trimLineAtIntersection([
      line("tangent", [-10, 5], [10, 5]), circle,
    ], [-5, 5], 0.1)).toEqual({
      entity: { ...line("tangent", [-10, 5], [10, 5]), start: [0, 5] },
    });
    expect(trimLineAtIntersection([
      line("crossing", [-10, 0], [10, 0]), circle,
    ], [-8, 0], 0.1)).toMatchObject({ error: expect.stringContaining("多个交点") });

    const quarterArc: SketchEntity = authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [4, 3], end: [0, 5], construction: true });
    const trimmed = trimLineAtIntersection([
      line("target", [-10, 3], [10, 3]), quarterArc,
    ], [-5, 3], 0.1);
    expect("entity" in trimmed).toBe(true);
    if ("entity" in trimmed) { expect(trimmed.entity.start[0]).toBeCloseTo(4, 8); expect(trimmed.entity.start[1]).toBeCloseTo(3, 8); }
    const extended = extendLineAtIntersection([
      line("target", [0, 0], [0, 2]), quarterArc,
    ], [0, 2], 0.1);
    expect("entity" in extended).toBe(true);
    if ("entity" in extended) { expect(extended.entity.end[0]).toBeCloseTo(0, 8); expect(extended.entity.end[1]).toBeCloseTo(5, 8); }
  });

  it("trims an arc at one finite line intersection and rebuilds its through point", () => {
    const semicircle: SketchEntity = authorSketchArc({ entity_id: "arc", type: "arc", start: [-5, 0], through: [0, 5], end: [5, 0], construction: false });
    const boundary = line("boundary", [0, 4], [0, 5]);
    const left = trimArcAtIntersection([semicircle, boundary], [-Math.SQRT1_2 * 5, Math.SQRT1_2 * 5], 0.1);
    expect("entity" in left).toBe(true);
    if ("entity" in left) {
      expect(left.entity.start).toEqual([0, 5]); expect(left.entity.end).toEqual([5, 0]);
      expect(left.entity.through[0]).toBeCloseTo(Math.SQRT1_2 * 5, 8);
      expect(left.entity.through[1]).toBeCloseTo(Math.SQRT1_2 * 5, 8);
    }
    const right = trimArcAtIntersection([semicircle, boundary], [Math.SQRT1_2 * 5, Math.SQRT1_2 * 5], 0.1);
    expect("entity" in right).toBe(true);
    if ("entity" in right) {
      expect(right.entity.start).toEqual([-5, 0]); expect(right.entity.end).toEqual([0, 5]);
      expect(right.entity.through[0]).toBeCloseTo(-Math.SQRT1_2 * 5, 8);
      expect(right.entity.through[1]).toBeCloseTo(Math.SQRT1_2 * 5, 8);
    }
  });

  it("extends either arc endpoint to a finite line and rejects multiple roots", () => {
    const quarter: SketchEntity = authorSketchArc({ entity_id: "arc", type: "arc", start: [0, 5],
      through: [Math.SQRT1_2 * 5, Math.SQRT1_2 * 5], end: [5, 0], construction: false });
    const startExtension = extendArcAtIntersection([
      quarter, line("start-boundary", [-3, 3], [-3, 5]),
    ], [0, 5], 0.1);
    expect("entity" in startExtension).toBe(true);
    if ("entity" in startExtension) {
      expect(startExtension.entity.start[0]).toBeCloseTo(-3, 8);
      expect(startExtension.entity.start[1]).toBeCloseTo(4, 8);
    }
    const endExtension = extendArcAtIntersection([
      quarter, line("end-boundary", [3, -5], [3, -3]),
    ], [5, 0], 0.1);
    expect("entity" in endExtension).toBe(true);
    if ("entity" in endExtension) {
      expect(endExtension.entity.end[0]).toBeCloseTo(3, 8);
      expect(endExtension.entity.end[1]).toBeCloseTo(-4, 8);
    }
    expect(extendArcAtIntersection([
      quarter, line("ambiguous-boundary", [-3, -5], [-3, 5]),
    ], [0, 5], 0.1)).toMatchObject({ error: expect.stringContaining("多个边界交点") });
  });
});

describe("single-intersection arc trim and extend", () => {
  const circlePoint = (degrees: number): [number, number] =>
    [5 * Math.cos(degrees * Math.PI / 180), 5 * Math.sin(degrees * Math.PI / 180)];
  const major: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({
    entity_id: "major", type: "arc", start: circlePoint(-30), through: [0, 5],
    end: circlePoint(240), construction: true,
  });

  it.each([[30, 150, "start"], [180, 120, "end"]] as const)(
    "trims a CCW major arc across zero from cursor %i degrees", (cursor, sweep, endpoint) => {
      const result = trimArcAtIntersection([major, line("boundary", [0, 4], [0, 5])], circlePoint(cursor), 0.1);
      expect("entity" in result).toBe(true);
      if ("entity" in result) {
        expect(result.entity[endpoint][0]).toBeCloseTo(0, 8);
        expect(result.entity[endpoint][1]).toBeCloseTo(5, 8);
        expect(result.entity[endpoint === "start" ? "end" : "start"]).toEqual(major[endpoint === "start" ? "end" : "start"]);
        const geometry = arcGeometry(result.entity);
        expect(geometry?.radius).toBeCloseTo(5, 8);
        expect(geometry?.sweep).toBeCloseTo(sweep * Math.PI / 180, 8);
        expect(result.entity.construction).toBe(true);
      }
    },
  );

  it.each([["start", 330], ["end", 300]] as const)(
    "extends a CCW major arc at its %s endpoint", (endpoint, sweep) => {
      const result = extendArcAtIntersection([major, line("boundary", [0, -4], [0, -5])], major[endpoint], 0.1);
      expect("entity" in result).toBe(true);
      if ("entity" in result) {
        expect(result.entity[endpoint][0]).toBeCloseTo(0, 8);
        expect(result.entity[endpoint][1]).toBeCloseTo(-5, 8);
        expect(result.entity[endpoint === "start" ? "end" : "start"]).toEqual(major[endpoint === "start" ? "end" : "start"]);
        const geometry = arcGeometry(result.entity);
        expect(geometry?.radius).toBeCloseTo(5, 8);
        expect(geometry?.sweep).toBeCloseTo(sweep * Math.PI / 180, 8);
      }
    },
  );

  it("requires an intersection on the finite segment and the correct arc portion", () => {
    expect(trimArcAtIntersection([major, line("outside", [0, 6], [0, 7])], circlePoint(30), 0.1))
      .toMatchObject({ error: expect.stringContaining("没有内部交点") });
    expect(trimArcAtIntersection([major, line("gap", [0, -4], [0, -5])], circlePoint(30), 0.1))
      .toMatchObject({ error: expect.stringContaining("没有内部交点") });
    expect(extendArcAtIntersection([major, line("outside", [0, -6], [0, -7])], major.end, 0.1))
      .toMatchObject({ error: expect.stringContaining("没有边界交点") });
    expect(extendArcAtIntersection([major, line("internal", [0, 4], [0, 5])], major.end, 0.1))
      .toMatchObject({ error: expect.stringContaining("没有边界交点") });
  });

  it("rejects duplicate boundary hits and multiple distinct intersections", () => {
    expect(trimArcAtIntersection([
      major, line("one", [0, 4], [0, 5]), line("same", [0, 5], [0, 6]),
    ], circlePoint(30), 0.1)).toMatchObject({ error: expect.stringContaining("多个交点") });
    expect(trimArcAtIntersection([major, line("two", [-6, 0], [6, 0])], circlePoint(30), 0.1))
      .toMatchObject({ error: expect.stringContaining("多个交点") });
    expect(extendArcAtIntersection([
      major, line("one", [0, -4], [0, -5]), line("same", [0, -5], [0, -6]),
    ], major.end, 0.1)).toMatchObject({ error: expect.stringContaining("多个边界交点") });
  });

  it("uses an explicit target ID to resolve equally near concentric arc targets without modifying inputs", () => {
    const scaled = (point: [number, number]): [number, number] => [point[0] * 1.2, point[1] * 1.2];
    const duplicate = authorSketchArc({ ...major, entity_id: "duplicate", start: scaled(major.start), through: scaled(major.through), end: scaled(major.end) });
    const cursor = (point: [number, number]): [number, number] => [point[0] * 1.1, point[1] * 1.1];
    const trimEntities = [major, duplicate, line("boundary", [0, 4], [0, 6])];
    const original = structuredClone(trimEntities);
    expect(trimArcAtIntersection(trimEntities, cursor(circlePoint(30)), 0.6))
      .toMatchObject({ error: expect.stringContaining("无法确定修剪目标") });
    expect(trimArcAtIntersection(trimEntities, cursor(circlePoint(30)), 0.6, "duplicate"))
      .toMatchObject({ entity: { entity_id: "duplicate" } });
    expect(trimEntities).toEqual(original);
    const extendEntities = [major, duplicate, line("boundary", [0, -4], [0, -6])];
    expect(extendArcAtIntersection(extendEntities, cursor(major.end), 0.6))
      .toMatchObject({ error: expect.stringContaining("无法确定延伸目标") });
    expect(extendArcAtIntersection(extendEntities, cursor(major.end), 0.6, "duplicate"))
      .toMatchObject({ entity: { entity_id: "duplicate" } });
  });

  it("rejects intersection clicks and degenerate source arcs", () => {
    expect(trimArcAtIntersection([major, line("boundary", [0, 4], [0, 5])], [0, 5], 0.1))
      .toMatchObject({ error: expect.stringContaining("一侧") });
    const degenerate: SketchEntity = authorSketchArc({ entity_id: "bad", type: "arc", start: [-5, 0], through: [0, 0], end: [5, 0], construction: false });
    expect(trimArcAtIntersection([degenerate, line("boundary", [0, 4], [0, 5])], [-3, 0], 0.1))
      .toMatchObject({ error: expect.stringContaining("请点击") });
    expect(extendArcAtIntersection([degenerate, line("boundary", [0, 4], [0, 5])], [5, 0], 0.1))
      .toMatchObject({ error: expect.stringContaining("几何无效") });
  });

  it("rejects a short retained arc whose rebuilt points become collinear within the geometry tolerance", () => {
    const at = (angle: number): [number, number] => [Math.cos(angle), Math.sin(angle)];
    const short: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({
      entity_id: "short", type: "arc", start: at(0), through: at(0.005), end: at(0.01), construction: false,
    });
    expect(arcGeometry(short)).not.toBeNull();
    const crossing = at(0.0099);
    const boundary = line("boundary", [crossing[0] * 0.99, crossing[1] * 0.99], [crossing[0] * 1.01, crossing[1] * 1.01]);
    expect(trimArcAtIntersection([short, boundary], at(0.0098), 1e-8, "short"))
      .toMatchObject({ error: expect.stringContaining("退化圆弧") });
  });
});

describe("arc targets with circle and finite arc boundaries", () => {
  const circle = (entity_id: string, center: [number, number], radius: number): SketchEntity =>
    ({ entity_id, type: "circle", center, radius, construction: true });
  const at = (degrees: number, radius = 10, center: [number, number] = [0, 0]): [number, number] =>
    [center[0] + radius * Math.cos(degrees * Math.PI / 180), center[1] + radius * Math.sin(degrees * Math.PI / 180)];
  const arc = (entity_id: string, start: number, through: number, end: number, radius = 10, center: [number, number] = [0, 0]): Extract<SketchEntity, { type: "arc" }> =>
    (authorSketchArc({ entity_id, type: "arc", start: at(start, radius, center), through: at(through, radius, center), end: at(end, radius, center), construction: true }));
  const half: Extract<SketchEntity, { type: "arc" }> =
    authorSketchArc({ entity_id: "target", type: "arc", start: [10, 0], through: [0, 10], end: [-10, 0], construction: true });
  function edited(result: ReturnType<typeof trimArcAtIntersection>) {
    expect(result).toHaveProperty("entity");
    if ("error" in result) throw new Error(result.error);
    return result.entity;
  }
  function expectGeometry(entity: Extract<SketchEntity, { type: "arc" }>, radius: number, sweep: number, center: [number, number] = [0, 0]) {
    const geometry = arcGeometry(entity)!;
    expect(geometry.radius).toBeCloseTo(radius, 7);
    expect(geometry.center[0]).toBeCloseTo(center[0], 7); expect(geometry.center[1]).toBeCloseTo(center[1], 7);
    expect(geometry.sweep).toBeCloseTo(sweep * Math.PI / 180, 8);
  }

  it.each([[45, "start", 90], [135, "end", 90]] as const)("trims either side of an exact external tangent from %s degrees", (cursor, endpoint, sweep) => {
    const entities = [half, circle("boundary", [0, 15], 5)], before = structuredClone(entities);
    const result = edited(trimArcAtIntersection(entities, at(cursor), 0.01, "target"));
    expect(result[endpoint]).toEqual([0, 10]);
    expect(result[endpoint === "start" ? "end" : "start"]).toBe(half[endpoint === "start" ? "end" : "start"]);
    expect(result.entity_id).toBe("target"); expect(result.construction).toBe(true);
    expectGeometry(result, 10, sweep);
    expect(entities).toEqual(before);
  });

  it("accepts exact internal and diagonal Pythagorean tangencies without duplicating the root", () => {
    const internal = edited(trimArcAtIntersection([half, circle("internal", [0, 5], 5)], at(45), 0.01, "target"));
    expect(internal.start).toEqual([0, 10]); expectGeometry(internal, 10, 90);
    const small = authorSketchArc({ ...half, start: [5, 0] as [number, number], through: [0, 5] as [number, number], end: [-5, 0] as [number, number] });
    const diagonal = edited(trimArcAtIntersection([small, circle("diagonal", [6, 8], 5)], at(20, 5), 0.01, "target"));
    expect(diagonal.start).toEqual([3, 4]);
    expect(arcGeometry(diagonal)?.radius).toBeCloseTo(5, 8);
  });

  it.each([1, -1])("filters circle roots against a %s directed target with non-midpoint through", (sign) => {
    const target = arc("target", 0, 20 * sign, 180 * sign), boundary = circle("boundary", [10, 0], 10);
    const before = structuredClone(target);
    const head = edited(trimArcAtIntersection([target, boundary], at(10 * sign), 0.01, "target"));
    expect(head.start[0]).toBeCloseTo(5, 8); expect(head.start[1]).toBeCloseTo(sign * Math.sqrt(75), 8);
    expectGeometry(head, 10, 120 * sign);
    const tail = edited(trimArcAtIntersection([target, boundary], at(100 * sign), 0.01, "target"));
    expect(tail.end[0]).toBeCloseTo(5, 8); expect(tail.end[1]).toBeCloseTo(sign * Math.sqrt(75), 8);
    expectGeometry(tail, 10, 60 * sign);
    expect(target).toEqual(before);
    expect(head.through).not.toEqual(target.through);
  });

  it.each([1, -1])("filters a finite %s boundary sweep and accepts its endpoint", (sign) => {
    const target = { ...half, through: [0, sign * 10] as [number, number] };
    const boundary = arc("boundary", 180, 160 * sign + (sign < 0 ? 360 : 0), sign > 0 ? 120 : 240, 10, [10, 0]);
    const result = edited(trimArcAtIntersection([target, boundary], at(20 * sign), 0.01, "target"));
    expect(result.start[0]).toBeCloseTo(5, 8); expect(result.start[1]).toBeCloseTo(sign * Math.sqrt(75), 8);
    expectGeometry(result, 10, 120 * sign);
  });

  it("keeps only the root on a CW target and a CCW finite boundary", () => {
    const target = arc("target", 0, -45, -90), boundary = arc("boundary", 180, 225, 270, 10, [10, 0]);
    const result = edited(trimArcAtIntersection([target, boundary], at(-20), 0.01, "target"));
    expect(result.start[0]).toBeCloseTo(5, 8); expect(result.start[1]).toBeCloseTo(-Math.sqrt(75), 8);
    expectGeometry(result, 10, -30);
  });

  it.each([1, -1])("extends either endpoint of a %s directed major arc using the missing interval", (sign) => {
    const target = arc("target", -30 * sign, 90 * sign, 240 * sign), boundary = circle("boundary", [10, 0], 10);
    for (const [endpoint, sweep] of [["start", 300], ["end", 330]] as const) {
      const result = edited(extendArcAtIntersection([target, boundary], target[endpoint], 0.01, "target"));
      expect(result[endpoint][0]).toBeCloseTo(5, 8); expect(result[endpoint][1]).toBeCloseTo(-sign * Math.sqrt(75), 8);
      expect(result[endpoint === "start" ? "end" : "start"]).toBe(target[endpoint === "start" ? "end" : "start"]);
      expectGeometry(result, 10, sign * sweep);
    }
  });

  it("extends a quarter arc to a finite curved boundary without using tangent-ray direction", () => {
    const target = arc("target", 0, -45, -90), boundary = arc("boundary", 90, 135, 180, 10, [10, 0]);
    const result = edited(extendArcAtIntersection([target, boundary], target.start, 0.01, "target"));
    expect(result.start[0]).toBeCloseTo(5, 8); expect(result.start[1]).toBeCloseTo(Math.sqrt(75), 8);
    expectGeometry(result, 10, -150);
  });

  it("rejects roots outside the boundary sweep, original target portion and existing endpoints", () => {
    const narrow = arc("boundary", 170, 180, 190, 10, [10, 0]);
    expect(trimArcAtIntersection([half, narrow], at(30), 0.01, "target")).toHaveProperty("error");
    expect(trimArcAtIntersection([half, circle("endpoint", [15, 0], 5)], at(30), 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("没有内部交点") });
    expect(extendArcAtIntersection([half, circle("internal", [0, 15], 5)], half.end, 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("没有边界交点") });
    expect(extendArcAtIntersection([half, circle("endpoint", [-15, 0], 5)], half.end, 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("没有边界交点") });
  });

  it("rejects two usable roots and duplicate hits from different boundary types", () => {
    const major = arc("target", -150, 0, 150);
    expect(trimArcAtIntersection([major, circle("two", [10, 0], 10)], at(0), 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("多个交点") });
    const quarter = arc("target", 0, 45, 90);
    expect(extendArcAtIntersection([quarter, circle("two", [-10, 0], 10)], quarter.end, 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("多个边界交点") });
    expect(trimArcAtIntersection([half, circle("circle", [0, 15], 5), line("line", [0, 9], [0, 11])], at(45), 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("多个交点") });
    expect(extendArcAtIntersection([half, circle("circle", [0, -15], 5), line("line", [0, -9], [0, -11])], half.end, 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("多个边界交点") });
  });

  it("does not ignore same-circle or near-coincident boundaries when another line has one hit", () => {
    const boundaries = [circle("same-circle", [0, 0], 10), { ...half, entity_id: "same-arc" },
      circle("near-circle", [1e-14, 0], 10), arc("same-support", 210, 230, 250)];
    for (const boundary of boundaries) {
      expect(trimArcAtIntersection([half, boundary, line("line", [0, 9], [0, 11])], at(45), 0.01, "target"))
        .toMatchObject({ error: expect.stringContaining("同圆") });
      expect(extendArcAtIntersection([half, boundary, line("line", [0, -9], [0, -11])], half.end, 0.01, "target"))
        .toMatchObject({ error: expect.stringContaining("同圆") });
    }
  });

  it("ignores clearly separate and concentric unequal supports while preserving a valid line hit", () => {
    for (const boundary of [circle("outside", [30, 0], 5), circle("contained", [0, 0], 5),
      circle("contains", [0, 0], 20), circle("inside", [1, 0], 2)]) {
      expect(edited(trimArcAtIntersection([half, boundary, line("line", [0, 9], [0, 11])], at(45), 0.01, "target")).start).toEqual([0, 10]);
    }
  });

  it("retains two near-tangent R5000 roots separated by about 0.01 mm", () => {
    const large = authorSketchArc({ ...half, start: [5000, 0] as [number, number], through: [0, 5000] as [number, number], end: [-5000, 0] as [number, number] });
    expect(trimArcAtIntersection([large, circle("near-tangent", [0, 10000 - 5e-9], 5000)], at(45, 5000), 0.001, "target"))
      .toMatchObject({ error: expect.stringContaining("多个交点") });
    expect(trimArcAtIntersection([large, circle("outside", [0, 10000 + 5e-9], 5000)], at(45, 5000), 0.001, "target"))
      .toMatchObject({ error: expect.stringContaining("没有内部交点") });
  });

  it("rejects a zero h² produced by rounded hypot rather than calling it a tangent", () => {
    const small = authorSketchArc({ ...half, start: [5, 0] as [number, number], through: [0, 5] as [number, number], end: [-5, 0] as [number, number] });
    expect(trimArcAtIntersection([small, circle("rounded", [10, 1e-8], 5), line("line", [0, 4], [0, 6])], at(45, 5), 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("数值不确定") });
  });

  it("keeps continuous trim-extend tangent rounding explicit and leaves the proposed draft intact", () => {
    const quarter = edited(trimArcAtIntersection([half, circle("trim", [0, 15], 5)], at(135), 0.01, "target"));
    const before = structuredClone(quarter);
    const result = extendArcAtIntersection([quarter, circle("extend", [-15, 0], 5)], quarter.end, 0.01, "target");
    console.info(JSON.stringify({ case: "quarter-tangent-chain", quarter, support: arcGeometry(quarter), result }));
    expectGeometry(edited(result), 10, 180);
    expect(quarter).toEqual(before);
  });

  it("preserves the real CW trim-head, tangent-extend-head and trim-tail chain", () => {
    const quarter: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({ ...half, through: [Math.sqrt(50), -Math.sqrt(50)], end: [0, -10] });
    const boundary: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({ ...half, entity_id: "boundary", start: [0, 0],
      through: [10 - Math.sqrt(50), -Math.sqrt(50)], end: [10, -10] });
    const short = edited(trimArcAtIntersection([quarter, boundary], at(-20), 0.01, "target"));
    const extended = extendArcAtIntersection([short, circle("extend", [15, 0], 5)], short.start, 0.01, "target");
    console.info(JSON.stringify({ case: "clockwise-trim-extend-chain", short, support: arcGeometry(short), result: extended }));
    const restored = edited(extended);
    expectGeometry(restored, 10, -90);
    const final = edited(trimArcAtIntersection([restored, boundary], at(-80), 0.01, "target"));
    expectGeometry(final, 10, -60);
    expect(final.entity_id).toBe("target"); expect(final.construction).toBe(true);
  });

  it("accepts large translated supports without a new 10000 mm radius or center limit", () => {
    const center: [number, number] = [0, -20000];
    const target = arc("target", 70, 83, 110, 25000, center);
    const boundary = circle("boundary", [0, 5000], 1000);
    const source = arcGeometry(target)!;
    expect(source.radius).toBeGreaterThan(10000); expect(Math.abs(source.center[1])).toBeGreaterThan(10000);
    expect(trimArcAtIntersection([target, boundary], at(72, 25000, center), 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("多个交点") });
    const finite: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({ ...half, entity_id: "finite", start: [0, 4000],
      through: [1000, 5000], end: [0, 6000] });
    const result = edited(trimArcAtIntersection([target, finite], at(72, 25000, center), 0.01, "target"));
    expect(result.start[0]).toBeGreaterThan(0); expect(result.start[0]).toBeLessThan(1000);
    expect(arcGeometry(result)?.radius).toBeCloseTo(source.radius, 7);
    expect(arcGeometry(result)?.center[1]).toBeCloseTo(source.center[1], 7);
    expect(result.end).toBe(target.end);
  });

  it("filters a major boundary across zero before applying the target's finite sweep", () => {
    const boundary = arc("boundary", -150, 20, 150, 10, [10, 0]);
    const result = edited(trimArcAtIntersection([half, boundary], at(20), 0.01, "target"));
    expect(result.start[0]).toBeCloseTo(5, 8); expect(result.start[1]).toBeCloseTo(Math.sqrt(75), 8);
    expectGeometry(result, 10, 120);
  });

  it("rejects extension to nearly one full turn and safely handles a huge near-collinear support", () => {
    const nearFull = { ...half, start: at(0), through: at(90), end: at(360 - 1e-8) };
    expect(arcGeometry(nearFull)).not.toBeNull();
    expect(extendArcAtIntersection([nearFull, circle("boundary", [20, 0], 10)], nearFull.end, 1e-12, "target")).toHaveProperty("error");
    const huge: Extract<SketchEntity, { type: "arc" }> = { ...half, start: [-1, 0], through: [0, 1e-9], end: [1, 0],
      support_circle: { center_mm: [0, -5e8], radius_mm: 5e8 } };
    expect(arcGeometry(huge)?.radius).toBeGreaterThan(1e8);
    const result = trimArcAtIntersection([huge, circle("boundary", [0, 0], 0.5)], [-0.75, 0], 1e-5, "target");
    expect(result).toHaveProperty("error");
    if ("error" in result) expect(result.error).toMatch(/多个交点|数值不确定|退化圆弧/);
  });

  it("rejects nonfinite curve supports and output coordinates beyond the existing sketch bound", () => {
    for (const boundary of [circle("bad", [NaN, 0], 5), circle("bad", [0, Infinity], 5), circle("bad", [0, 15], Infinity), circle("bad", [0, 15], 0)])
      expect(trimArcAtIntersection([half, boundary], at(45), 0.01, "target")).toMatchObject({ error: expect.stringContaining("几何无效") });
    const outside = { ...half, start: [10010, 0] as [number, number], through: [10000, 10] as [number, number], end: [9990, 0] as [number, number],
      support_circle: { center_mm: [10000, 0] as [number, number], radius_mm: 10 } };
    expect(trimArcAtIntersection([outside, circle("boundary", [10000, 15], 5)], [10000 - Math.sqrt(50), Math.sqrt(50)], 0.01, "target"))
      .toMatchObject({ error: expect.stringContaining("退化圆弧") });
  });

  it("continues to skip unsupported ellipse and spline boundaries", () => {
    const unsupported: SketchEntity[] = [
      { entity_id: "ellipse", type: "ellipse", center: [0, 0], major_radius: 10, minor_radius: 5, rotation_degrees: 0, construction: true },
      { entity_id: "spline", type: "spline", control_points: [[0, 0], [1, 0], [1, 1], [0, 1]], construction: true },
    ];
    const result = edited(trimArcAtIntersection([half, ...unsupported, circle("boundary", [0, 15], 5)], at(45), 0.01, "target"));
    expect(result.start).toEqual([0, 10]);
  });
});
