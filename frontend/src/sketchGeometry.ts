import type { SketchEntity } from "./schema";

export type SketchPoint = [number, number];
export type SketchView = { center: SketchPoint; scale: number };
export type SketchHandle = { key: "start" | "through" | "end" | "center" | "radius" | "position"; point: SketchPoint };
const tau = Math.PI * 2;
const positiveAngle = (angle: number) => (angle % tau + tau) % tau;
export const pointDistance = (a: SketchPoint, b: SketchPoint) => Math.hypot(a[0] - b[0], a[1] - b[1]);

export function sketchPointAt(client: SketchPoint, rect: { left: number; top: number; width: number; height: number }, view: SketchView): SketchPoint {
  return [view.center[0] + (client[0] - rect.left - rect.width / 2) / view.scale,
    view.center[1] - (client[1] - rect.top - rect.height / 2) / view.scale];
}

export function arcGeometry(entity: Extract<SketchEntity, { type: "arc" }>) {
  const [a, b, c] = [entity.start, entity.through, entity.end];
  const bx = b[0] - a[0], by = b[1] - a[1], cx = c[0] - a[0], cy = c[1] - a[1];
  const determinant = 2 * (bx * cy - by * cx);
  if (!Number.isFinite(determinant) || Math.abs(determinant) <= 2e-9) return null;
  const b2 = bx * bx + by * by, c2 = cx * cx + cy * cy;
  const center: SketchPoint = [a[0] + (cy * b2 - by * c2) / determinant, a[1] + (bx * c2 - cx * b2) / determinant];
  const radius = pointDistance(a, center);
  if (!Number.isFinite(radius) || radius <= 0) return null;
  const start = Math.atan2(a[1] - center[1], a[0] - center[0]);
  const end = positiveAngle(Math.atan2(c[1] - center[1], c[0] - center[0]) - start);
  const through = positiveAngle(Math.atan2(b[1] - center[1], b[0] - center[0]) - start);
  const sweep = through <= end + 1e-10 ? end : end - tau;
  return { center, radius, start, sweep };
}

export function entityPath(entity: SketchEntity): string {
  if (entity.type === "point") return "";
  const points = entity.type === "circle" ? [entity.center] : entity.type === "arc" ? [entity.start, entity.through, entity.end] : [entity.start, entity.end];
  if (points.some((point) => !point.every(Number.isFinite)) || (entity.type === "circle" && (!Number.isFinite(entity.radius) || entity.radius <= 0))) return "";
  if (entity.type === "line") return `M ${entity.start[0]} ${-entity.start[1]} L ${entity.end[0]} ${-entity.end[1]}`;
  if (entity.type === "circle") return `M ${entity.center[0] + entity.radius} ${-entity.center[1]} a ${entity.radius} ${entity.radius} 0 1 0 ${-2 * entity.radius} 0 a ${entity.radius} ${entity.radius} 0 1 0 ${2 * entity.radius} 0`;
  const arc = arcGeometry(entity);
  return arc ? `M ${entity.start[0]} ${-entity.start[1]} A ${arc.radius} ${arc.radius} 0 ${Math.abs(arc.sweep) > Math.PI ? 1 : 0} ${arc.sweep > 0 ? 0 : 1} ${entity.end[0]} ${-entity.end[1]}` : "";
}

export function entityHandles(entity: SketchEntity): SketchHandle[] {
  if (entity.type === "point") return [{ key: "position", point: entity.position }];
  if (entity.type === "circle") return [{ key: "center", point: entity.center }, { key: "radius", point: [entity.center[0] + entity.radius, entity.center[1]] }];
  return entity.type === "line" ? [{ key: "start", point: entity.start }, { key: "end", point: entity.end }]
    : [{ key: "start", point: entity.start }, { key: "through", point: entity.through }, { key: "end", point: entity.end }];
}

export function entityPoint(entity: SketchEntity, position = 0.5): SketchPoint {
  if (entity.type === "point") return entity.position;
  if (entity.type === "line") return [entity.start[0] + (entity.end[0] - entity.start[0]) * position, entity.start[1] + (entity.end[1] - entity.start[1]) * position];
  const arc = entity.type === "arc" ? arcGeometry(entity) : { center: entity.center, radius: entity.radius, start: 0, sweep: tau };
  if (!arc) return entity.type === "arc" ? entity.through : entity.center;
  const angle = arc.start + arc.sweep * position;
  return [arc.center[0] + arc.radius * Math.cos(angle), arc.center[1] + arc.radius * Math.sin(angle)];
}

export function projectPointToLine(line: Extract<SketchEntity, { type: "line" }>, point: SketchPoint) {
  const dx = line.end[0] - line.start[0], dy = line.end[1] - line.start[1], length2 = dx * dx + dy * dy;
  if (!Number.isFinite(length2) || length2 === 0) return null;
  const parameter = ((point[0] - line.start[0]) * dx + (point[1] - line.start[1]) * dy) / length2;
  const projected: SketchPoint = [line.start[0] + parameter * dx, line.start[1] + parameter * dy];
  return Number.isFinite(parameter) && projected.every(Number.isFinite) ? { point: projected, parameter } : null;
}

export function moveEntity(entity: SketchEntity, delta: SketchPoint): SketchEntity {
  const move = (point: SketchPoint): SketchPoint => [point[0] + delta[0], point[1] + delta[1]];
  if (entity.type === "point") return { ...entity, position: move(entity.position) };
  if (entity.type === "circle") return { ...entity, center: move(entity.center) };
  if (entity.type === "arc") return { ...entity, start: move(entity.start), through: move(entity.through), end: move(entity.end) };
  return { ...entity, start: move(entity.start), end: move(entity.end) };
}

export function moveHandle(entity: SketchEntity, key: SketchHandle["key"], point: SketchPoint): SketchEntity {
  if (entity.type === "point") return key === "position" ? { ...entity, position: point } : entity;
  if (entity.type === "circle") return key === "radius" ? { ...entity, radius: pointDistance(point, entity.center) } : { ...entity, center: point };
  return key === "start" || key === "end" || (key === "through" && entity.type === "arc") ? { ...entity, [key]: point } : entity;
}

export function snapSketchPoint(point: SketchPoint, entities: SketchEntity[], tolerance: number, grid: number) {
  const candidates: { point: SketchPoint; label: string }[] = [{ point: [0, 0], label: "原点" }];
  entities.forEach((entity) => {
    entityHandles(entity).filter((handle) => handle.key !== "radius").forEach((handle) => candidates.push({ point: handle.point, label: handle.key === "position" ? "参考点" : handle.key === "center" ? "圆心" : handle.key === "through" ? "圆弧经过点" : "端点" }));
    if (entity.type === "arc") {
      const arc = arcGeometry(entity);
      if (arc) candidates.push({ point: arc.center, label: "圆心" });
    }
  });
  const nearest = candidates.reduce<{ point: SketchPoint; label: string; distance: number } | null>((best, item) => {
    const distance = pointDistance(point, item.point);
    return distance <= tolerance && (!best || distance < best.distance) ? { ...item, distance } : best;
  }, null);
  if (nearest) return { point: [...nearest.point] as SketchPoint, label: nearest.label };
  if (grid > 0 && Number.isFinite(grid)) return { point: point.map((value) => Math.round(value / grid) * grid) as SketchPoint, label: "网格" };
  return { point, label: "" };
}

export function fitSketch(entities: SketchEntity[], width: number, height: number): SketchView {
  const points = entities.flatMap((entity) => entity.type === "point" ? [entity.position] : entity.type === "line" ? [entity.start, entity.end]
    : Array.from({ length: 65 }, (_, index) => entityPoint(entity, index / 64))).filter((point) => point.every(Number.isFinite));
  if (!points.length) return { center: [0, 0], scale: 5 };
  const minX = Math.min(...points.map((point) => point[0])), maxX = Math.max(...points.map((point) => point[0]));
  const minY = Math.min(...points.map((point) => point[1])), maxY = Math.max(...points.map((point) => point[1]));
  return { center: [(minX + maxX) / 2, (minY + maxY) / 2], scale: Math.min(30, Math.max(0.005, Math.min(width / Math.max(20, maxX - minX), height / Math.max(20, maxY - minY)) * 0.7)) };
}
