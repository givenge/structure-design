import { describe, expect, it } from "vitest";
import { sketchEntitySchema, sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcGeometry, authorSketchArc, circularPatternSketchEntities, entityPoint, extendArcAtIntersection,
  linearPatternSketchEntities, mirrorSketchEntities, moveEntity, moveHandle, offsetSketchEntity,
  rectangularPatternSketchEntities, trimArcAtIntersection } from "./sketchGeometry";

type Arc = Extract<SketchEntity, { type: "arc" }>;
const quarter = () => authorSketchArc({ entity_id: "target", type: "arc", start: [10, 0],
  through: [Math.sqrt(50), -Math.sqrt(50)], end: [0, -10], construction: true });
const boundary = () => authorSketchArc({ entity_id: "boundary", type: "arc", start: [0, 0],
  through: [10 - Math.sqrt(50), -Math.sqrt(50)], end: [10, -10], construction: true });
const circle: SketchEntity = { entity_id: "extend", type: "circle", center: [15, 0], radius: 5, construction: true };
const at = (degrees: number): [number, number] => [10 * Math.cos(degrees * Math.PI / 180), 10 * Math.sin(degrees * Math.PI / 180)];
const sketch = (entities: SketchEntity[]): Sketch => sketchSchema.parse({ sketch_id: "support", name: "实际圆支撑",
  plane: "XY", origin: [0, 0, 0], entities, constraints: [], created_at: "2026-11-07", modified_at: "2026-11-07" });
function resultArc(result: ReturnType<typeof trimArcAtIntersection>): Arc {
  if ("error" in result) throw new Error(result.error);
  return result.entity;
}
function proposal(result: { sketch: Sketch } | { error: string }) {
  if ("error" in result) throw new Error(result.error);
  return result.sketch;
}

describe("persistent actual arc support", () => {
  it("keeps the original literal CW creation and each operation through five JSON reloads", () => {
    const initial = quarter(), finite = boundary(), before = structuredClone(initial);
    expect(initial.support_circle).toEqual({ center_mm: [0, 0], radius_mm: 10 });
    expect(finite.support_circle).toEqual({ center_mm: [10, 0], radius_mm: 10 });
    const reload = (arc: Arc) => {
      for (let round = 0; round < 5; round++) arc = sketchEntitySchema.parse(JSON.parse(JSON.stringify(arc))) as Arc;
      expect(arc.support_circle).toEqual(initial.support_circle);
      return arc;
    };
    const short = reload(resultArc(trimArcAtIntersection([initial, finite], at(-20), 0.01, "target")));
    const restored = reload(resultArc(extendArcAtIntersection([short, circle], short.start, 0.01, "target")));
    const final = reload(resultArc(trimArcAtIntersection([restored, finite], at(-80), 0.01, "target")));
    expect(arcGeometry(restored)!.sweep).toBeCloseTo(-Math.PI / 2, 12);
    expect(arcGeometry(final)!.sweep).toBeCloseTo(-Math.PI / 3, 12);
    expect(final.entity_id).toBe(initial.entity_id); expect(final.construction).toBe(true);
    expect(initial).toEqual(before);
  });

  it("rejects absent or stale support without changing the witness points", () => {
    const source = quarter();
    const { support_circle: _support, ...incomplete } = source;
    expect(sketchEntitySchema.safeParse(incomplete).success).toBe(false);
    expect(sketchEntitySchema.safeParse({ ...source, support_circle: { center_mm: [1, 0], radius_mm: 10 } }).success).toBe(false);
    expect(sketchEntitySchema.safeParse({ ...source, through: [0, -12] }).success).toBe(false);
    expect(source.through).toEqual([Math.sqrt(50), -Math.sqrt(50)]);
  });

  it("reports coordinate bounds for an arc pattern beyond the sketch limits", () => {
    const input = sketch([quarter()]), before = structuredClone(input);
    const next = linearPatternSketchEntities(input, ["target"], 2, [10000, 0]);
    if (!("error" in next)) throw new Error("Expected an out-of-range pattern rejection");
    expect(next.error).toMatch(/10000|坐标|越界|范围/);
    expect(input).toEqual(before);
  });

  it("reauthors a moved witness and preserves an invalid edit as an unsavable draft", () => {
    const source = authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: false });
    const moved = moveHandle(source, "through", [0, 6]) as Arc;
    const geometry = arcGeometry(moved)!;
    expect(geometry.center[0]).toBe(0); expect(geometry.center[1]).toBeCloseTo(11 / 12, 12);
    expect(geometry.radius).toBeCloseTo(Math.sqrt(25 + (11 / 12) ** 2), 12);
    expect(source.support_circle).toEqual({ center_mm: [0, 0], radius_mm: 5 });
    const invalid = moveHandle(source, "through", [0, 0]) as Arc;
    expect(invalid.through).toEqual([0, 0]); expect(sketchEntitySchema.safeParse(invalid).success).toBe(false);
  });

  it("translates actual support and keeps a non-midpoint through witness", () => {
    const source = authorSketchArc({ entity_id: "arc", type: "arc", start: [12, -2], through: [10, 2], end: [7, 3], construction: false });
    const translated = moveEntity(source, [13, -9]) as Arc;
    expect(translated.support_circle).toEqual({ center_mm: [20, -11], radius_mm: 5 });
    expect(translated.through).toEqual([23, -7]);
    expect(translated.through).not.toEqual(entityPoint(translated, 0.5));
    expect(sketchEntitySchema.safeParse(translated).success).toBe(true);
  });

  it("reflects the current center and reverses the arc direction", () => {
    const source = authorSketchArc({ entity_id: "arc", type: "arc", start: [12, -2], through: [10, 2], end: [7, 3], construction: false });
    const axis: SketchEntity = { entity_id: "axis", type: "line", start: [-20, 0], end: [20, 0], construction: true };
    const next = proposal(mirrorSketchEntities(sketch([source, axis]), [source.entity_id], axis.entity_id));
    const reflected = next.entities[2] as Arc;
    expect(reflected.support_circle).toEqual({ center_mm: [7, 2], radius_mm: 5 });
    expect(reflected.through).toEqual([10, -2]);
    expect(arcGeometry(reflected)!.sweep).toBeCloseTo(-arcGeometry(source)!.sweep, 12);
  });

  it("changes offset radius while preserving the actual center", () => {
    const source = quarter(), next = proposal(offsetSketchEntity(sketch([source]), "target", 3));
    const offset = next.entities[1] as Arc;
    expect(offset.support_circle).toEqual({ center_mm: [0, 0], radius_mm: 13 });
    expect(offset.start).toEqual([13, 0]); expect(offset.end).toEqual([0, -13]);
    expect(arcGeometry(offset)!.sweep).toBeCloseTo(-Math.PI / 2, 12);
    expect(next.entities[0]).toEqual(source);
  });

  it("uses current support in linear, rectangular and circular pattern copies", () => {
    const source = authorSketchArc({ entity_id: "arc", type: "arc", start: [12, -2], through: [10, 2], end: [7, 3], construction: false });
    const input = sketch([source]);
    const linear = proposal(linearPatternSketchEntities(input, ["arc"], 3, [20, 30]));
    expect((linear.entities[2] as Arc).support_circle).toEqual({ center_mm: [47, 58], radius_mm: 5 });
    const rectangular = proposal(rectangularPatternSketchEntities(input, ["arc"], 2, 2, [20, 30]));
    expect((rectangular.entities[3] as Arc).support_circle).toEqual({ center_mm: [27, 28], radius_mm: 5 });
    const circular = proposal(circularPatternSketchEntities(input, ["arc"], 2, [0, 0], 90));
    const rotated = circular.entities[1] as Arc;
    expect(rotated.support_circle.center_mm[0]).toBeCloseTo(2, 12);
    expect(rotated.support_circle.center_mm[1]).toBeCloseTo(7, 12);
    expect(rotated.support_circle.radius_mm).toBe(5);
    expect(arcGeometry(rotated)!.sweep).toBeCloseTo(arcGeometry(source)!.sweep, 12);
    expect(input.entities[0]).toEqual(source);
  });
});
