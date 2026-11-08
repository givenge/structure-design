import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import type { SketchEntity } from "./schema";
import { arcGeometry, entityHandles, entityPath, entityPoint, fitSketch, moveEntity, moveHandle, projectPointToLine, sketchPointAt, snapSketchPoint } from "./sketchGeometry";

const line: SketchEntity = { entity_id: "line", type: "line", start: [1, 2], end: [11, 2], construction: false };
const circle: SketchEntity = { entity_id: "circle", type: "circle", center: [20, 10], radius: 5, construction: false };
const ellipse: SketchEntity = { entity_id: "ellipse", type: "ellipse", center: [2, 3], major_radius: 10, minor_radius: 5, rotation_degrees: 30, construction: false };
const spline: SketchEntity = { entity_id: "spline", type: "spline", control_points: [[10, 0], [0, 10], [-10, 0], [0, -10]], construction: false };
const arc: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: false });
const referencePoint: SketchEntity = { entity_id: "reference", type: "point", position: [30, -10], construction: true };

describe("sketch screen and geometry", () => {
  it("projects on the infinite supporting line rather than clamping to the segment", () => {
    const diagonal = { ...line, type: "line" as const, start: [0, 0] as [number, number], end: [6, 8] as [number, number] };
    expect(projectPointToLine(diagonal, [17, 6])).toEqual({ point: [9, 12], parameter: 1.5 });
    expect(projectPointToLine(diagonal, [-7, -1])).toEqual({ point: [-3, -4], parameter: -0.5 });
    expect(projectPointToLine({ ...diagonal, start: diagonal.end, end: diagonal.start }, [17, 6])).toEqual({ point: [9, 12], parameter: -0.5 });
    expect(projectPointToLine({ ...diagonal, end: diagonal.start }, [1, 2])).toBeNull();
    expect(projectPointToLine(diagonal, [NaN, 2])).toBeNull();
  });
  it("uses half the actual major arc sweep, including clockwise arcs, for midpoint labels", () => {
    const major: Extract<SketchEntity, { type: "arc" }> = authorSketchArc({ ...arc, start: [10, 0], through: [0, 10], end: [0, -10] });
    const ccw = entityPoint(major, 0.5);
    expect(ccw[0]).toBeCloseTo(-Math.sqrt(50), 8); expect(ccw[1]).toBeCloseTo(Math.sqrt(50), 8);
    expect(ccw).not.toEqual(major.through); expect(ccw).not.toEqual([5, -5]);
    const clockwise = entityPoint({ ...major, through: [0, -10], end: [0, 10] }, 0.5);
    expect(clockwise[0]).toBeCloseTo(-Math.sqrt(50), 8); expect(clockwise[1]).toBeCloseTo(-Math.sqrt(50), 8);
  });
  it("edits and snaps a reference point without treating it as a curve", () => {
    expect(entityPath(referencePoint)).toBe("");
    expect(entityHandles(referencePoint)).toEqual([{ key: "position", point: [30, -10] }]);
    expect(entityPoint(referencePoint, 0)).toEqual([30, -10]);
    expect(entityPoint(referencePoint, 1)).toEqual([30, -10]);
    expect(moveEntity(referencePoint, [-2, 3])).toEqual({ ...referencePoint, position: [28, -7] });
    expect(moveHandle(referencePoint, "position", [4, 8])).toEqual({ ...referencePoint, position: [4, 8] });
    expect(moveHandle(referencePoint, "start", [4, 8])).toBe(referencePoint);
    expect(snapSketchPoint([30.1, -10.1], [referencePoint], 0.3, 5)).toEqual({ point: [30, -10], label: "参考点" });
    expect(fitSketch([referencePoint], 800, 400)).toEqual({ center: [30, -10], scale: 14 });
    expect(referencePoint.position).toEqual([30, -10]);
  });
  it("maps client coordinates to the current plane with upward positive v", () => {
    const rect = { left: 100, top: 200, width: 800, height: 400 }, view = { center: [10, 20] as [number, number], scale: 5 };
    expect(sketchPointAt([500, 400], rect, view)).toEqual([10, 20]);
    expect(sketchPointAt([550, 350], rect, view)).toEqual([20, 30]);
  });
  it("preserves the chosen three-point arc rather than taking the shorter arc", () => {
    const upper = arcGeometry(arc)!;
    expect(upper.center).toEqual([0, 0]); expect(upper.radius).toBe(5); expect(upper.sweep).toBeCloseTo(Math.PI);
    const major = { ...arc, end: [0, -5] as [number, number] };
    expect(arcGeometry(major)!.sweep).toBeCloseTo(1.5 * Math.PI);
    expect(entityPath(major)).toContain(" A 5 5 0 1 0 ");
    const clockwise = { ...arc, through: [0, -5] as [number, number] };
    expect(arcGeometry(clockwise)!.sweep).toBeCloseTo(-Math.PI);
    expect(entityPath(clockwise)).toContain(" A 5 5 0 0 1 ");
  });
  it("does not emit an invalid SVG arc for collinear or non-finite points", () => {
    const invalid = { ...arc, through: [0, 0] as [number, number] };
    expect(arcGeometry(invalid)).toBeNull(); expect(entityPath(invalid)).toBe("");
    expect(arcGeometry({ ...arc, through: [NaN, 0] })).toBeNull();
    expect(entityPath({ ...line, type: "line", start: [NaN, 0], end: [0, 1] })).toBe("");
    expect(entityPath({ ...circle, type: "circle", center: [0, 0], radius: NaN })).toBe("");
  });
  it("interpolates a line or arc using solver endpoint positions", () => {
    expect(entityPoint(line, 0)).toEqual([1, 2]); expect(entityPoint(line, 1)).toEqual([11, 2]);
    expect(entityPoint(line, 0.25)).toEqual([3.5, 2]);
    expect(entityPoint(arc)[0]).toBeCloseTo(0); expect(entityPoint(arc)[1]).toBeCloseTo(5);
  });
  it("moves a circle center separately from its radius and retains source entities", () => {
    expect(moveHandle(circle, "radius", [20, 20])).toEqual({ ...circle, radius: 10 });
    expect(moveHandle(circle, "center", [4, 8])).toEqual({ ...circle, center: [4, 8] });
    expect(moveEntity(arc, [3, -1])).toMatchObject({ start: [8, -1], through: [3, 4], end: [-2, -1] });
    expect(arc.start).toEqual([5, 0]); expect(circle.center).toEqual([20, 10]);
  });
  it("draws, samples and moves a rotated ellipse using its major/minor axes", () => {
    const point = entityPoint(ellipse, 0);
    expect(point[0]).toBeCloseTo(2 + 10 * Math.cos(Math.PI / 6), 8);
    expect(point[1]).toBeCloseTo(3 + 10 * Math.sin(Math.PI / 6), 8);
    expect(entityPoint(ellipse, 0.25)[0]).toBeCloseTo(-0.5, 8);
    expect(entityPoint(ellipse, 0.25)[1]).toBeCloseTo(7.3301270189, 8);
    expect(entityPath(ellipse)).toContain("A 10 5 -30 0 0");
    expect((entityPath(ellipse).match(/ A /g) ?? []).length).toBe(4);
    expect(entityHandles(ellipse)).toEqual([{ key: "center", point: [2, 3] }]);
    expect(moveEntity(ellipse, [3, -2])).toMatchObject({ center: [5, 1], major_radius: 10, minor_radius: 5 });
    expect(moveHandle(ellipse, "center", [4, 8])).toMatchObject({ center: [4, 8] });
    fitSketch([ellipse], 800, 400).center.forEach((value, index) => expect(value).toBeCloseTo([2, 3][index], 8));
  });
  it("renders a closed periodic spline and moves all interpolation points together", () => {
    expect(entityPoint(spline, 0)).toEqual([10, 0]);
    expect(entityPoint(spline, 0.25)).toEqual([0, 10]);
    expect(entityPath(spline)).toMatch(/^M 10 0 C /);
    expect(entityPath(spline)).toContain(" Z");
    expect((entityPath(spline).match(/ C /g) ?? []).length).toBe(4);
    const moved = moveEntity(spline, [2, -3]);
    expect(moved.type === "spline" ? moved.control_points : []).toEqual([[12, -3], [2, 7], [-8, -3], [2, -13]]);
    expect(moveHandle(spline, "center", [0, 0])).toBe(spline);
  });
  it("changes only the selected arc control point", () => {
    expect(moveHandle(arc, "through", [1, 6])).toEqual(authorSketchArc({ ...arc, through: [1, 6] }));
    expect(moveHandle(line, "through", [1, 6])).toEqual(line);
  });
  it("prioritizes nearest endpoints and centers over the grid", () => {
    expect(snapSketchPoint([1.1, 2.1], [line], 0.3, 5)).toEqual({ point: [1, 2], label: "端点" });
    expect(snapSketchPoint([20.1, 10.1], [circle], 0.3, 1)).toEqual({ point: [20, 10], label: "圆心" });
    expect(snapSketchPoint([2.8, 3.2], [line], 0.1, 0.5)).toEqual({ point: [3, 3], label: "网格" });
    expect(snapSketchPoint([2.8, 3.2], [], 0.1, 0)).toEqual({ point: [2.8, 3.2], label: "" });
  });
  it("offers the radius as an edit handle without treating it as a snap endpoint", () => {
    expect(entityHandles(circle)).toEqual([{ key: "center", point: [20, 10] }, { key: "radius", point: [25, 10] }]);
    expect(snapSketchPoint([25.1, 10.1], [circle], 0.3, 0).label).toBe("");
  });
  it("fits circles and major arcs including intermediate extrema", () => {
    const view = fitSketch([circle], 800, 400);
    expect(view.center).toEqual([20, 10]); expect(view.scale).toBe(14);
    const major = { ...arc, end: [0, -5] as [number, number] };
    const fitted = fitSketch([major], 800, 400);
    expect(fitted.center[0]).toBeCloseTo(0, 2); expect(fitted.center[1]).toBeCloseTo(0, 2);
    expect(fitSketch([], 800, 400)).toEqual({ center: [0, 0], scale: 5 });
  });
});
