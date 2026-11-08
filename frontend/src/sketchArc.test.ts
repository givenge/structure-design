import { describe, expect, it } from "vitest";
import fixture from "../../fixtures/arc-support-creation.json";
import { arcParameters, createArcSupport, validateArcSupport, type ArcPoint, type ArcSupport } from "./sketchArc";
import { sketchEntitySchema, sketchSchema } from "./schema";
import { arcGeometry } from "./sketchGeometry";

const bits = (value: number) => {
  const view = new DataView(new ArrayBuffer(8));
  view.setFloat64(0, value);
  return view.getBigUint64(0).toString(16).padStart(16, "0");
};
const point = (angle: number, radius = 10, center: ArcPoint = [0, 0]): ArcPoint => [center[0] + radius * Math.cos(angle), center[1] + radius * Math.sin(angle)];

describe("one-time exact three-point circle creation", () => {
  it.each(fixture.cases)("matches independent Fraction/isqrt binary64 values: $name", (sample) => {
    const [a, b, c] = [sample.start, sample.through, sample.end] as ArcPoint[];
    const original = JSON.stringify([a, b, c]), support = createArcSupport(a, b, c);
    expect(support).toEqual(sample.support_circle);
    expect(JSON.stringify([a, b, c])).toBe(original);
    if (support) {
      expect([...support.center_mm, support.radius_mm].map(bits)).toEqual(sample.bits);
      expect(validateArcSupport(a, b, c, support)).toBe(true);
    }
  });

  it.each([-7, -5, -3, -1, 1, 3, 5, 7])("rounds a center at exact half-grid to even for numerator %s", (numerator) => {
    const x = numerator * 2 ** -50;
    const support = createArcSupport([x + 1, 0], [x, 1], [x - 1, 0])!;
    const expectedIndex = [-4, -2, -2, 0, 0, 2, 2, 4][[-7, -5, -3, -1, 1, 3, 5, 7].indexOf(numerator)];
    expect(support).toEqual({ center_mm: [expectedIndex * 2 ** -49 || 0, 0], radius_mm: 1 });
    expect(bits(support.center_mm[0])).not.toBe("8000000000000000");
  });

  it.each([1, 3])("rounds a radius at exact half-grid to even for numerator %s", (numerator) => {
    const radius = 1 + numerator * 2 ** -49;
    const support = createArcSupport([radius, 0], [0, radius], [-radius, 0])!;
    expect(support).toEqual({ center_mm: [0, 0], radius_mm: numerator === 1 ? 1 : 1 + 2 ** -47 });
  });

  it.each([2 - 2 ** -52, 2, 2 + 2 ** -51])("handles the exact chord power-of-two boundary %s", (length) => {
    expect(createArcSupport([0, 0], [1, 1], [length, 0])).toEqual({ center_mm: [1, 0], radius_mm: 1 });
  });

  it("keeps nominal small-circle identity across deterministic non-midpoint inputs", () => {
    let state = 48271;
    for (let index = 0; index < 32; index++) {
      state = state * 48271 % 2147483647;
      const through = (0.1 + state / 2147483647 * 0.8) * Math.PI / 2;
      const a: ArcPoint = [10, 0], b = point(through), c: ArcPoint = [0, 10];
      const support = createArcSupport(a, b, c)!;
      expect(support).not.toBeNull();
      expect(Math.hypot(...support.center_mm)).toBeLessThan(1e-10);
      expect(support.radius_mm).toBeCloseTo(10, 10);
      expect(validateArcSupport(a, b, c, support)).toBe(true);
    }
  });

  it.each([1, -1])("preserves a near-start witness with a %s signed angle below one ULP of tau", (sign) => {
    const a: ArcPoint = [10000, 0], b: ArcPoint = [10000, sign * 1e-12], c: ArcPoint = [0, sign * 10000];
    const support: ArcSupport = { center_mm: [0, 0], radius_mm: 10000 };
    expect(createArcSupport(a, b, c)).toEqual(support);
    expect(validateArcSupport(a, b, c, support)).toBe(true);
    expect(arcParameters(a, b, c, support)!.sweep).toBeCloseTo(sign * Math.PI / 2, 14);
  });

  it("uses the exact area threshold consistently for creation, entity and full sketch loading", () => {
    const a: ArcPoint = [0, 0], b: ArcPoint = [1, 0], c: ArcPoint = [0, 1e-9];
    const support = createArcSupport(a, b, c)!;
    const entity = { entity_id: "threshold", type: "arc" as const, start: a, through: b, end: c, support_circle: support, construction: false };
    expect(support).not.toBeNull();
    expect(sketchEntitySchema.safeParse(entity).success).toBe(true);
    expect(sketchSchema.safeParse({ sketch_id: "threshold", name: "threshold", plane: "XY", origin: [0, 0, 0],
      datum_definition_id: null, datum_id: null, entities: [entity], constraints: [], created_at: "2026-11-07", modified_at: "2026-11-07" }).success).toBe(true);
    expect(arcGeometry(entity)).not.toBeNull();
    const below: ArcPoint = [0, 9.999999999999999e-10];
    expect(createArcSupport(a, b, below)).toBeNull();
    expect(validateArcSupport(a, b, below, support)).toBe(false);
    expect(sketchEntitySchema.safeParse({ ...entity, end: below }).success).toBe(false);
  });

  it.each([NaN, Infinity, -Infinity, 10000.01])("rejects invalid author coordinates %s without throwing", (value) => {
    expect(createArcSupport([value, 0], [0, 10], [-10, 0])).toBeNull();
  });
});

describe("authoritative persistent support", () => {
  const a: ArcPoint = [10, 0], b: ArcPoint = [0, 10], c: ArcPoint = [-10, 0];
  const support: ArcSupport = { center_mm: [0, 0], radius_mm: 10 };

  it("accepts JSON round trips without deriving another circle", () => {
    const restored = JSON.parse(JSON.stringify({ a, b, c, support }));
    expect(validateArcSupport(restored.a, restored.b, restored.c, restored.support)).toBe(true);
    expect(arcParameters(restored.a, restored.b, restored.c, restored.support)).toEqual({ center: [0, 0], radius: 10, start: 0, sweep: Math.PI });
  });

  it("allows the fixed radial witness budget and rejects stale/forged support", () => {
    expect(validateArcSupport(a, [0, 10 + 0.5e-9], c, support)).toBe(true);
    expect(validateArcSupport(a, [0, 10 + 2e-9], c, support)).toBe(false);
    expect(validateArcSupport(a, b, c, { ...support, radius_mm: 11 })).toBe(false);
    expect(validateArcSupport(a, b, c, { ...support, center_mm: [0.001, 0] })).toBe(false);
  });

  it.each([0, -1, NaN, Infinity])("rejects invalid radius %s", (radius) => {
    expect(validateArcSupport(a, b, c, { ...support, radius_mm: radius })).toBe(false);
    expect(arcParameters(a, b, c, { ...support, radius_mm: radius })).toBeNull();
  });

  it("rejects malformed, nonfinite and degenerate data", () => {
    expect(validateArcSupport(a, b, c, null as unknown as ArcSupport)).toBe(false);
    expect(validateArcSupport(a, b, c, { ...support, center_mm: [NaN, 0] })).toBe(false);
    expect(validateArcSupport(a, a, c, support)).toBe(false);
    expect(validateArcSupport([0, 0], [1, 0], [2, 0], support)).toBe(false);
  });

  it("reads near-full arcs while the author constructor conservatively rejects them", () => {
    const almostFull = point((360 - 1e-8) * Math.PI / 180);
    expect(validateArcSupport(a, b, almostFull, support)).toBe(true);
    expect(arcParameters(a, b, almostFull, support)!.sweep).toBeGreaterThan(2 * Math.PI - 1e-9);
    expect(createArcSupport(a, b, almostFull)).toBeNull();
  });

  it("keeps CW, CCW and major-arc direction from the non-midpoint through witness", () => {
    expect(arcParameters(a, point(-Math.PI / 7), [0, -10], support)!.sweep).toBeCloseTo(-Math.PI / 2, 14);
    expect(arcParameters(a, point(Math.PI / 7), [0, 10], support)!.sweep).toBeCloseTo(Math.PI / 2, 14);
    expect(arcParameters(a, point(-Math.PI), [0, 10], support)!.sweep).toBeCloseTo(-3 * Math.PI / 2, 14);
  });

  it("does not add a 10000mm radius or center cap to a derived circle", () => {
    const a: ArcPoint = [-1, 0], b: ArcPoint = [0, 1e-5], c: ArcPoint = [1, 0];
    const support = createArcSupport(a, b, c)!;
    expect(support.radius_mm).toBeGreaterThan(10000);
    expect(validateArcSupport(a, b, c, support)).toBe(true);
  });
});
