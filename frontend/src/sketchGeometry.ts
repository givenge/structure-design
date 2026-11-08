import { isProjectedEntity, projectionLockedMessage, sketchEntitySchema, sketchSchema, type Sketch, type SketchEntity } from "./schema";
import { arcParameters, createArcSupport } from "./sketchArc";

export type SketchPoint = [number, number];
export type SketchView = { center: SketchPoint; scale: number };
export type SketchHandle = { key: "start" | "through" | "end" | "center" | "radius" | "position"; point: SketchPoint };
const tau = Math.PI * 2;
const positiveAngle = (angle: number) => (angle % tau + tau) % tau;
export const pointDistance = (a: SketchPoint, b: SketchPoint) => Math.hypot(a[0] - b[0], a[1] - b[1]);
function periodicSplinePoint(points: SketchPoint[], position: number): SketchPoint {
  const scaled = (((position % 1) + 1) % 1) * points.length, index = Math.floor(scaled), t = scaled - index;
  const p0 = points[(index - 1 + points.length) % points.length], p1 = points[index];
  const p2 = points[(index + 1) % points.length], p3 = points[(index + 2) % points.length];
  return [0, 1].map((axis) => 0.5 * (2 * p1[axis] + (-p0[axis] + p2[axis]) * t
    + (2 * p0[axis] - 5 * p1[axis] + 4 * p2[axis] - p3[axis]) * t ** 2
    + (-p0[axis] + 3 * p1[axis] - 3 * p2[axis] + p3[axis]) * t ** 3)) as SketchPoint;
}

export function sketchPointAt(client: SketchPoint, rect: { left: number; top: number; width: number; height: number }, view: SketchView): SketchPoint {
  return [view.center[0] + (client[0] - rect.left - rect.width / 2) / view.scale,
    view.center[1] - (client[1] - rect.top - rect.height / 2) / view.scale];
}

export function authorSketchArc(entity: Omit<Extract<SketchEntity, { type: "arc" }>, "support_circle">): Extract<SketchEntity, { type: "arc" }> {
  // Invalid numeric edits stay in the draft; schema validation prevents submitting them.
  return { ...entity, support_circle: createArcSupport(entity.start, entity.through, entity.end)
    ?? { center_mm: [NaN, NaN], radius_mm: NaN } };
}

export function arcGeometry(entity: Extract<SketchEntity, { type: "arc" }>) {
  return arcParameters(entity.start, entity.through, entity.end, entity.support_circle);
}

export function entityPath(entity: SketchEntity): string {
  if (entity.type === "point") return "";
  if (entity.type === "spline") {
    const controls = entity.control_points;
    if (controls.length < 4 || controls.some((point) => !point.every(Number.isFinite))) return "";
    const segments = controls.map((p1, index) => {
      const p0 = controls[(index - 1 + controls.length) % controls.length], p2 = controls[(index + 1) % controls.length];
      const p3 = controls[(index + 2) % controls.length];
      const c1: SketchPoint = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
      const c2: SketchPoint = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
      return `C ${c1[0]} ${-c1[1]} ${c2[0]} ${-c2[1]} ${p2[0]} ${-p2[1]}`;
    });
    return `M ${controls[0][0]} ${-controls[0][1]} ${segments.join(" ")} Z`;
  }
  const points = entity.type === "circle" || entity.type === "ellipse" ? [entity.center] : entity.type === "arc" ? [entity.start, entity.through, entity.end] : [entity.start, entity.end];
  if (points.some((point) => !point.every(Number.isFinite))
    || entity.type === "circle" && (!Number.isFinite(entity.radius) || entity.radius <= 0)
    || entity.type === "ellipse" && (![entity.major_radius, entity.minor_radius, entity.rotation_degrees].every(Number.isFinite)
      || entity.major_radius <= entity.minor_radius || entity.minor_radius <= 0)) return "";
  if (entity.type === "line") return `M ${entity.start[0]} ${-entity.start[1]} L ${entity.end[0]} ${-entity.end[1]}`;
  if (entity.type === "circle") return `M ${entity.center[0] + entity.radius} ${-entity.center[1]} a ${entity.radius} ${entity.radius} 0 1 0 ${-2 * entity.radius} 0 a ${entity.radius} ${entity.radius} 0 1 0 ${2 * entity.radius} 0`;
  if (entity.type === "ellipse") {
    const points = Array.from({ length: 4 }, (_, index) => entityPoint(entity, index / 4));
    return `M ${points[0][0]} ${-points[0][1]} ${points.slice(1).map((point) => `A ${entity.major_radius} ${entity.minor_radius} ${-entity.rotation_degrees} 0 0 ${point[0]} ${-point[1]}`).join(" ")} A ${entity.major_radius} ${entity.minor_radius} ${-entity.rotation_degrees} 0 0 ${points[0][0]} ${-points[0][1]} Z`;
  }
  const arc = arcGeometry(entity);
  if (!arc) return "";
  const first = entityPoint(entity, 0), last = entityPoint(entity, 1);
  return `M ${first[0]} ${-first[1]} A ${arc.radius} ${arc.radius} 0 ${Math.abs(arc.sweep) > Math.PI ? 1 : 0} ${arc.sweep > 0 ? 0 : 1} ${last[0]} ${-last[1]}`;
}

export function entityHandles(entity: SketchEntity): SketchHandle[] {
  if (entity.type === "point") return [{ key: "position", point: entity.position }];
  if (entity.type === "circle") return [{ key: "center", point: entity.center }, { key: "radius", point: [entity.center[0] + entity.radius, entity.center[1]] }];
  if (entity.type === "ellipse") return [{ key: "center", point: entity.center }];
  if (entity.type === "spline") return [];
  return entity.type === "line" ? [{ key: "start", point: entity.start }, { key: "end", point: entity.end }]
    : [{ key: "start", point: entity.start }, { key: "through", point: entity.through }, { key: "end", point: entity.end }];
}

export function entityPoint(entity: SketchEntity, position = 0.5): SketchPoint {
  if (entity.type === "point") return entity.position;
  if (entity.type === "line") return [entity.start[0] + (entity.end[0] - entity.start[0]) * position, entity.start[1] + (entity.end[1] - entity.start[1]) * position];
  if (entity.type === "ellipse") {
    const angle = position * tau, rotation = entity.rotation_degrees * Math.PI / 180;
    return [entity.center[0] + entity.major_radius * Math.cos(angle) * Math.cos(rotation) - entity.minor_radius * Math.sin(angle) * Math.sin(rotation),
      entity.center[1] + entity.major_radius * Math.cos(angle) * Math.sin(rotation) + entity.minor_radius * Math.sin(angle) * Math.cos(rotation)];
  }
  if (entity.type === "spline") return periodicSplinePoint(entity.control_points, position);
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

type SketchLine = Extract<SketchEntity, { type: "line" }>;
type SketchArc = Extract<SketchEntity, { type: "arc" }>;
type LineEdit = { entity: SketchLine } | { error: string };
type ArcEdit = { entity: SketchArc } | { error: string };
function lineIntersection(target: SketchLine, boundary: SketchLine) {
  const [px, py] = target.start, [rx, ry] = [target.end[0] - px, target.end[1] - py];
  const [qx, qy] = boundary.start, [sx, sy] = [boundary.end[0] - qx, boundary.end[1] - qy];
  const cross = (x: number, y: number, a: number, b: number) => x * b - y * a;
  const denominator = cross(rx, ry, sx, sy);
  if (Math.abs(denominator) <= Math.hypot(rx, ry) * Math.hypot(sx, sy) * 1e-10) return null;
  const t = cross(qx - px, qy - py, sx, sy) / denominator;
  const u = cross(qx - px, qy - py, rx, ry) / denominator;
  return Number.isFinite(t) && Number.isFinite(u) && u >= -1e-9 && u <= 1 + 1e-9
    ? { point: [px + t * rx, py + t * ry] as SketchPoint, parameter: t } : null;
}

function lineCircleIntersections(line: SketchLine, center: SketchPoint, radius: number) {
  const [dx, dy] = [line.end[0] - line.start[0], line.end[1] - line.start[1]];
  const [x, y] = [line.start[0] - center[0], line.start[1] - center[1]];
  const length2 = dx * dx + dy * dy;
  if (!Number.isFinite(length2) || length2 <= 0) return [];
  const closestParameter = -(x * dx + y * dy) / length2;
  const closest: SketchPoint = [x + closestParameter * dx, y + closestParameter * dy];
  const height2 = radius * radius - closest[0] * closest[0] - closest[1] * closest[1];
  const tolerance = 1e-12 * Math.max(1, radius * radius, closest[0] * closest[0] + closest[1] * closest[1]);
  if (height2 < -tolerance) return [];
  const roots = height2 <= tolerance ? [closestParameter] : [
    closestParameter - Math.sqrt(height2 / length2), closestParameter + Math.sqrt(height2 / length2),
  ];
  return roots.map((parameter) => ({
    point: [line.start[0] + parameter * dx, line.start[1] + parameter * dy] as SketchPoint,
    parameter,
  }));
}

type CircleSupport = { center: SketchPoint; radius: number };
type CurveIntersections = { points: SketchPoint[] } | { error: string };
function sumParts(a: number, b: number): SketchPoint {
  const sum = a + b, recovered = sum - a;
  return [sum, (a - (sum - recovered)) + (b - recovered)];
}

function exactCircleTangency(a: CircleSupport, b: CircleSupport): boolean {
  const x = sumParts(b.center[0], -a.center[0]), y = sumParts(b.center[1], -a.center[1]);
  const separations = [sumParts(a.radius, b.radius), sumParts(b.radius, -a.radius)];
  const axis = x[0] === 0 && x[1] === 0 ? y : y[0] === 0 && y[1] === 0 ? x : null;
  if (axis) {
    const distance = axis[0] < 0 ? [-axis[0], -axis[1]] : axis;
    return separations.some(([value, error]) => value > 0 && distance[0] === value && distance[1] === error);
  }
  const squared = x[0] * x[0] + y[0] * y[0];
  return x[1] === 0 && y[1] === 0 && [x[0], y[0], x[0] * x[0], y[0] * y[0], squared].every(Number.isSafeInteger)
    && separations.some(([value, error]) => value > 0 && error === 0 && Number.isSafeInteger(value)
      && Number.isSafeInteger(value * value) && squared === value * value);
}

function circleCircleIntersections(first: CircleSupport, second: CircleSupport): CurveIntersections {
  if (![...first.center, ...second.center, first.radius, second.radius].every(Number.isFinite)
    || first.radius <= 0 || second.radius <= 0) return { error: "边界支撑圆几何无效" };
  const [small, large] = first.radius <= second.radius ? [first, second] : [second, first];
  const dx = large.center[0] - small.center[0], dy = large.center[1] - small.center[1], distance = Math.hypot(dx, dy);
  const resolution = 16 * Number.EPSILON * Math.max(1, small.radius, large.radius, distance,
    ...small.center.map(Math.abs), ...large.center.map(Math.abs));
  if (!Number.isFinite(distance) || !Number.isFinite(resolution)) return { error: "圆边界交点数值不确定" };
  if (distance <= resolution) return Math.abs(large.radius - small.radius) <= resolution
    ? { error: "同圆或过于接近的圆边界无法确定唯一交点" } : { points: [] };
  const outside = distance - large.radius - small.radius, inside = large.radius - distance - small.radius;
  if (outside > resolution || inside > resolution) return { points: [] };
  const along = (small.radius * small.radius + (distance - large.radius) * (distance + large.radius)) / (2 * distance);
  const height2 = (small.radius - along) * (small.radius + along);
  const errorBound = 32 * Number.EPSILON * Math.max(1, small.radius * small.radius, along * along)
    + 4 * (small.radius + Math.abs(along)) * resolution;
  if (![along, height2, errorBound].every(Number.isFinite)) return { error: "圆边界交点数值不确定" };
  const tangent = exactCircleTangency(small, large);
  if (!tangent && (outside > 0 || inside > 0 || height2 <= errorBound)) return { error: "圆边界交点数值不确定" };
  const height = tangent ? 0 : Math.sqrt(height2), ux = dx / distance, uy = dy / distance;
  const base: SketchPoint = [small.center[0] + along * ux, small.center[1] + along * uy];
  const points: SketchPoint[] = tangent ? [base] : [
    [base[0] - height * uy, base[1] + height * ux], [base[0] + height * uy, base[1] - height * ux],
  ];
  if (points.some((point) => !point.every(Number.isFinite)
    || [small, large].some((circle) => Math.abs(pointDistance(point, circle.center) - circle.radius)
      > 32 * Number.EPSILON * Math.max(1, circle.radius, ...circle.center.map(Math.abs), ...point.map(Math.abs))))
    || points.length === 2 && pointDistance(points[0], points[1]) === 0)
    return { error: "圆边界交点数值不确定" };
  return { points };
}

function arcBoundaryIntersections(target: CircleSupport, boundary: SketchEntity): CurveIntersections {
  if (boundary.type === "line") return { points: lineCircleIntersections(boundary, target.center, target.radius)
    .filter((item) => item.parameter >= -1e-9 && item.parameter <= 1 + 1e-9).map((item) => item.point) };
  if (boundary.type === "circle") return circleCircleIntersections(target, boundary);
  if (boundary.type !== "arc") return { points: [] };
  const geometry = arcGeometry(boundary);
  if (!geometry) return { error: "边界圆弧几何无效" };
  const intersections = circleCircleIntersections(target, geometry);
  return "error" in intersections ? intersections
    : { points: intersections.points.filter((point) => arcParameterAtPoint(boundary, point)) };
}

function arcParameterAtPoint(arc: SketchArc, point: SketchPoint) {
  const geometry = arcGeometry(arc);
  if (!geometry || Math.abs(geometry.sweep) <= 1e-12) return null;
  const angle = Math.atan2(point[1] - geometry.center[1], point[0] - geometry.center[0]);
  const offset = geometry.sweep >= 0 ? positiveAngle(angle - geometry.start) : positiveAngle(geometry.start - angle);
  if (offset > Math.abs(geometry.sweep) + 1e-9) return null;
  const projected: SketchPoint = [geometry.center[0] + geometry.radius * Math.cos(angle),
    geometry.center[1] + geometry.radius * Math.sin(angle)];
  return { point: projected, parameter: Math.min(1, offset / Math.abs(geometry.sweep)), geometry };
}

function arcAtParameters(entity: SketchArc, geometry: NonNullable<ReturnType<typeof arcGeometry>>,
  startParameter: number, endParameter: number, boundaryPoint: SketchPoint, endpoint: "start" | "end") {
  const sweep = geometry.sweep * (endParameter - startParameter);
  if (Math.abs(sweep) <= 1e-9 || Math.abs(sweep) >= tau - 1e-9) return null;
  const at = (parameter: number): SketchPoint => {
    const angle = geometry.start + geometry.sweep * parameter;
    return [geometry.center[0] + geometry.radius * Math.cos(angle), geometry.center[1] + geometry.radius * Math.sin(angle)];
  };
  const result = { ...entity,
    support_circle: { center_mm: [...geometry.center] as SketchPoint, radius_mm: geometry.radius },
    start: endpoint === "start" ? boundaryPoint : entity.start,
    through: at((startParameter + endParameter) / 2),
    end: endpoint === "end" ? boundaryPoint : entity.end,
  };
  if ([result.start, result.through, result.end].some((point) => point.some((value) => !Number.isFinite(value) || Math.abs(value) > 10000))) return null;
  return sketchEntitySchema.safeParse(result).success && arcGeometry(result) ? result : null;
}

function lineBoundaryIntersections(target: SketchLine, boundary: SketchEntity) {
  if (boundary.type === "line") {
    const intersection = lineIntersection(target, boundary);
    return intersection ? [intersection] : [];
  }
  if (boundary.type === "circle") return lineCircleIntersections(target, boundary.center, boundary.radius);
  if (boundary.type !== "arc") return [];
  const arc = arcGeometry(boundary);
  return arc ? lineCircleIntersections(target, arc.center, arc.radius).filter(({ point }) => arcParameterAtPoint(boundary, point)) : [];
}

export function trimLineAtIntersection(entities: SketchEntity[], point: SketchPoint, tolerance: number, targetId?: string, sketch?: Sketch): LineEdit {
  const lines = entities.filter((entity): entity is SketchLine => entity.type === "line");
  const targets = lines.map((entity) => ({ entity, projection: projectPointToLine(entity, point) }))
    .filter((item) => (!targetId || item.entity.entity_id === targetId) && item.projection
      && item.projection.parameter >= -1e-9 && item.projection.parameter <= 1 + 1e-9
      && pointDistance(item.projection.point, point) <= tolerance)
    .map((item) => ({ ...item, distance: pointDistance(item.projection!.point, point) }))
    .sort((a, b) => a.distance - b.distance);
  if (!targets.length) return { error: "请点击要修剪的直线段" };
  if (targets.length > 1 && Math.abs(targets[0].distance - targets[1].distance) <= 1e-9)
    return { error: "点击位置附近有多条直线，无法确定修剪目标" };
  const { entity, projection } = targets[0];
  if (sketch && isProjectedEntity(sketch, entity.entity_id)) return { error: projectionLockedMessage };
  const intersections = entities.filter((boundary) => boundary.entity_id !== entity.entity_id)
    .flatMap((boundary) => lineBoundaryIntersections(entity, boundary))
    .filter((item) => item.parameter > 1e-9 && item.parameter < 1 - 1e-9);
  if (!intersections.length) return { error: "目标直线与其它线段没有内部交点" };
  if (intersections.length !== 1) return { error: "目标直线有多个交点，请先简化草图" };
  const intersection = intersections[0]!;
  if (pointDistance(intersection.point, point) <= tolerance) return { error: "请点击交点一侧要移除的线段" };
  return projection!.parameter < intersection.parameter
    ? { entity: { ...entity, start: intersection.point } }
    : { entity: { ...entity, end: intersection.point } };
}

export function extendLineAtIntersection(entities: SketchEntity[], point: SketchPoint, tolerance: number, targetId?: string, sketch?: Sketch): LineEdit {
  const lines = entities.filter((entity): entity is SketchLine => entity.type === "line");
  const endpoints = lines.flatMap((entity) => [
    { entity, endpoint: "start" as const, point: entity.start },
    { entity, endpoint: "end" as const, point: entity.end },
  ]).filter((item) => (!targetId || item.entity.entity_id === targetId) && pointDistance(item.point, point) <= tolerance);
  if (!endpoints.length) return { error: "请点击要延伸的直线端点附近" };
  if (endpoints.length !== 1) return { error: "点击位置附近有多个直线端点，无法确定延伸目标" };
  const { entity, endpoint } = endpoints[0];
  if (sketch && isProjectedEntity(sketch, entity.entity_id)) return { error: projectionLockedMessage };
  const intersections = entities.filter((boundary) => boundary.entity_id !== entity.entity_id)
    .flatMap((boundary) => lineBoundaryIntersections(entity, boundary))
    .filter((item) => endpoint === "start" ? item.parameter < -1e-9 : item.parameter > 1 + 1e-9);
  if (!intersections.length) return { error: "端点延长方向上没有边界线段交点" };
  if (intersections.length !== 1) return { error: "延长方向有多个边界交点，请先简化草图" };
  return endpoint === "start"
    ? { entity: { ...entity, start: intersections[0]!.point } }
    : { entity: { ...entity, end: intersections[0]!.point } };
}

// shortcut: trim/extend require one usable hit; add splitting when selecting multiple retained segments.
export function trimArcAtIntersection(entities: SketchEntity[], point: SketchPoint, tolerance: number, targetId?: string, sketch?: Sketch): ArcEdit {
  const targets = entities.filter((entity): entity is SketchArc => entity.type === "arc")
    .filter((entity) => !targetId || entity.entity_id === targetId)
    .map((entity) => ({ entity, projection: arcParameterAtPoint(entity, point) }))
    .filter((item) => item.projection && pointDistance(item.projection.point, point) <= tolerance)
    .map((item) => ({ ...item, distance: pointDistance(item.projection!.point, point) }))
    .sort((a, b) => a.distance - b.distance);
  if (!targets.length) return { error: "请点击要修剪的圆弧" };
  if (!targetId && targets.length > 1 && Math.abs(targets[0].distance - targets[1].distance) <= 1e-9)
    return { error: "点击位置附近有多条圆弧，无法确定修剪目标" };
  const { entity, projection } = targets[0];
  if (sketch && isProjectedEntity(sketch, entity.entity_id)) return { error: projectionLockedMessage };
  const boundaries = entities.filter((boundary) => boundary.entity_id !== entity.entity_id)
    .map((boundary) => arcBoundaryIntersections(projection!.geometry, boundary));
  for (const boundary of boundaries) if ("error" in boundary) return boundary;
  const intersections = boundaries.flatMap((boundary) => "points" in boundary ? boundary.points : [])
    .flatMap((point) => {
      const target = arcParameterAtPoint(entity, point);
      return target ? [{ point, parameter: target.parameter }] : [];
    })
    .filter((item) => item.parameter > 1e-9 && item.parameter < 1 - 1e-9);
  if (!intersections.length) return { error: "目标圆弧与边界没有内部交点" };
  if (intersections.length !== 1) return { error: "目标圆弧有多个交点，请先简化草图" };
  const intersection = intersections[0]!;
  if (pointDistance(intersection.point, point) <= tolerance) return { error: "请点击交点一侧要移除的圆弧" };
  const trimmed = projection!.parameter < intersection.parameter
    ? arcAtParameters(entity, projection!.geometry, intersection.parameter, 1, intersection.point, "start")
    : arcAtParameters(entity, projection!.geometry, 0, intersection.parameter, intersection.point, "end");
  return trimmed ? { entity: trimmed } : { error: "修剪会生成退化圆弧" };
}

export function extendArcAtIntersection(entities: SketchEntity[], point: SketchPoint, tolerance: number, targetId?: string, sketch?: Sketch): ArcEdit {
  const arcs = entities.filter((entity): entity is SketchArc => entity.type === "arc").filter((entity) => !targetId || entity.entity_id === targetId);
  const endpoints = arcs.flatMap((entity) => [
    { entity, endpoint: "start" as const, point: entity.start },
    { entity, endpoint: "end" as const, point: entity.end },
  ]).filter((item) => pointDistance(item.point, point) <= tolerance);
  if (!endpoints.length) return { error: "请点击要延伸的圆弧端点附近" };
  if (endpoints.length !== 1) return { error: "点击位置附近有多个圆弧端点，无法确定延伸目标" };
  const { entity, endpoint } = endpoints[0];
  const geometry = arcGeometry(entity);
  if (sketch && isProjectedEntity(sketch, entity.entity_id)) return { error: projectionLockedMessage };
  if (!geometry || Math.abs(geometry.sweep) <= 1e-12) return { error: "目标圆弧几何无效" };
  const span = Math.abs(geometry.sweep), sign = Math.sign(geometry.sweep);
  const boundaries = entities.filter((boundary) => boundary.entity_id !== entity.entity_id)
    .map((boundary) => arcBoundaryIntersections(geometry, boundary));
  for (const boundary of boundaries) if ("error" in boundary) return boundary;
  const candidates = boundaries.flatMap((boundary) => "points" in boundary ? boundary.points : [])
    .flatMap((point) => {
      const angle = Math.atan2(point[1] - geometry.center[1], point[0] - geometry.center[0]);
      const offset = sign > 0 ? positiveAngle(angle - geometry.start) : positiveAngle(geometry.start - angle);
      return offset > span + 1e-9 && offset < tau - 1e-9 ? [{ point, offset }] : [];
    });
  if (!candidates.length) return { error: "圆弧端点延长方向上没有边界交点" };
  if (candidates.length !== 1) return { error: "圆弧延长方向有多个边界交点，请先简化草图" };
  const candidate = candidates[0]!;
  const startParameter = endpoint === "start" ? (candidate.offset - tau) / span : 0;
  const endParameter = endpoint === "end" ? candidate.offset / span : 1;
  const extended = arcAtParameters(entity, geometry, startParameter, endParameter, candidate.point, endpoint);
  return extended ? { entity: extended } : { error: "延伸会生成退化圆弧" };
}

export function moveEntity(entity: SketchEntity, delta: SketchPoint, sketch?: Sketch): SketchEntity {
  if (sketch && isProjectedEntity(sketch, entity.entity_id)) return entity;
  const move = (point: SketchPoint): SketchPoint => [point[0] + delta[0], point[1] + delta[1]];
  if (entity.type === "point") return { ...entity, position: move(entity.position) };
  if (entity.type === "circle") return { ...entity, center: move(entity.center) };
  if (entity.type === "ellipse") return { ...entity, center: move(entity.center) };
  if (entity.type === "spline") return { ...entity, control_points: entity.control_points.map(move) };
  if (entity.type === "arc") return { ...entity, start: move(entity.start), through: move(entity.through), end: move(entity.end),
    support_circle: { center_mm: move(entity.support_circle.center_mm), radius_mm: entity.support_circle.radius_mm } };
  return { ...entity, start: move(entity.start), end: move(entity.end) };
}

export function linearPatternSketchEntities(sketch: Sketch, sourceIds: string[], count: number, step: SketchPoint):
  { sketch: Sketch; patternId: string; copiedIds: string[] } | { error: string } {
  if (sourceIds.some((id) => isProjectedEntity(sketch, id))) return { error: projectionLockedMessage };
  if (!sourceIds.length || sourceIds.length > 32 || new Set(sourceIds).size !== sourceIds.length)
    return { error: "请选择 1–32 个不同的阵列源实体" };
  if (!Number.isInteger(count) || count < 2 || count * sourceIds.length > 64)
    return { error: "阵列数量须为至少 2 的整数，全部阵列实体不超过 64 个" };
  if (step.length !== 2 || step.some((value) => !Number.isFinite(value) || Math.abs(value) > 10000) || Math.hypot(...step) <= 1e-9)
    return { error: "阵列步距须为非零有限向量，分量位于 ±10000 mm 内" };
  const sources = sourceIds.map((id) => sketch.entities.find((entity) => entity.entity_id === id));
  if (sources.some((entity) => !entity || !["line", "arc", "circle"].includes(entity.type)))
    return { error: "阵列当前支持直线、圆弧和圆" };
  const newId = (prefix: string) => `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
  const copies: SketchEntity[] = [];
  for (let group = 1; group < count; group++) for (const source of sources) {
    if (!source) return { error: "阵列源实体不存在" };
    copies.push({ ...moveEntity(source, [group * step[0], group * step[1]], sketch), entity_id: newId("pattern") });
  }
  const copiedIds = copies.map((entity) => entity.entity_id), patternId = newId("constraint");
  const next: Sketch = { ...sketch, entities: [...sketch.entities, ...copies], constraints: [...sketch.constraints, {
    constraint_id: patternId, kind: "linear_pattern", entity_ids: [...sourceIds, ...copiedIds],
    value: null, positions: null, driving: true, pattern: { source_count: sourceIds.length, step_mm: [...step] },
  }] };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, patternId, copiedIds } : { error: parsed.error.issues[0]?.message ?? "阵列输入无效" };
}

export function resizeLinearSketchPattern(sketch: Sketch, patternId: string, count: number, step: SketchPoint):
  { sketch: Sketch; copiedIds: string[]; removedEntityIds: string[]; removedConstraintIds: string[] } | { error: string } {
  const current = sketchSchema.safeParse(sketch);
  if (!current.success) return { error: current.error.issues[0]?.message ?? "草图输入无效" };
  const relation = sketch.constraints.find((constraint) => constraint.constraint_id === patternId);
  if (relation?.kind !== "linear_pattern" || !relation.pattern) return { error: "线性阵列约束不存在" };
  const sourceCount = relation.pattern.source_count;
  if (!Number.isInteger(count) || count < 2 || count * sourceCount > 64)
    return { error: "阵列数量须为至少 2 的整数，全部阵列实体不超过 64 个" };
  if (step.length !== 2 || step.some((value) => !Number.isFinite(value) || Math.abs(value) > 10000) || Math.hypot(...step) <= 1e-9)
    return { error: "阵列步距须为非零有限向量，分量位于 ±10000 mm 内" };
  const previousCount = relation.entity_ids.length / sourceCount;
  const entityIds = relation.entity_ids.slice(0, count * sourceCount), removedEntityIds = relation.entity_ids.slice(count * sourceCount);
  const copies: SketchEntity[] = [];
  for (let group = previousCount; group < count; group++) for (const sourceId of relation.entity_ids.slice(0, sourceCount)) {
    const source = sketch.entities.find((entity) => entity.entity_id === sourceId)!;
    const entity_id = `pattern_${crypto.randomUUID().replaceAll("-", "")}`;
    copies.push({ ...moveEntity(source, [group * step[0], group * step[1]], sketch), entity_id });
    entityIds.push(entity_id);
  }
  const removedConstraintIds = sketch.constraints.filter((constraint) => constraint.constraint_id !== patternId
    && constraint.entity_ids.some((id) => removedEntityIds.includes(id))).map((constraint) => constraint.constraint_id);
  const next: Sketch = { ...sketch,
    entities: [...sketch.entities.filter((entity) => !removedEntityIds.includes(entity.entity_id)), ...copies],
    constraints: sketch.constraints.filter((constraint) => !removedConstraintIds.includes(constraint.constraint_id)).map((constraint) =>
      constraint.constraint_id === patternId ? { ...constraint, entity_ids: entityIds, pattern: { source_count: sourceCount, step_mm: [...step] } } : constraint),
  };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, copiedIds: entityIds.slice(sourceCount), removedEntityIds, removedConstraintIds }
    : { error: parsed.error.issues[0]?.message ?? "阵列输入无效" };
}

function circularPatternError(sourceCount: number, count: number, center: SketchPoint, stepDegrees: number): string | null {
  if (!Number.isInteger(count) || count < 2 || count * sourceCount > 64)
    return "阵列数量须为至少 2 的整数，全部阵列实体不超过 64 个";
  if (center.length !== 2 || center.some((value) => !Number.isFinite(value) || Math.abs(value) > 10000))
    return "阵列圆心须为有限坐标，分量位于 ±10000 mm 内";
  if (!Number.isFinite(stepDegrees) || stepDegrees === 0 || Math.abs(stepDegrees) >= 360)
    return "阵列角步距须为非零有限数，且绝对值小于 360°";
  for (let group = 1; group < count; group++) {
    const angle = group * stepDegrees;
    if (Math.abs(angle - 360 * Math.round(angle / 360)) <= 1e-9) return "阵列组角不能重合";
  }
  return null;
}

function rotatePatternEntity(entity: SketchEntity, center: SketchPoint, degrees: number): SketchEntity | null {
  const radians = degrees * Math.PI / 180, cosine = Math.cos(radians), sine = Math.sin(radians);
  const rotate = (point: SketchPoint): SketchPoint => [center[0] + cosine * (point[0] - center[0]) - sine * (point[1] - center[1]),
    center[1] + sine * (point[0] - center[0]) + cosine * (point[1] - center[1])];
  if (entity.type === "circle") return { ...entity, center: rotate(entity.center) };
  if (entity.type === "arc") return { ...entity, start: rotate(entity.start), through: rotate(entity.through), end: rotate(entity.end),
    support_circle: { center_mm: rotate(entity.support_circle.center_mm), radius_mm: entity.support_circle.radius_mm } };
  if (entity.type === "line") return { ...entity, start: rotate(entity.start), end: rotate(entity.end) };
  return null;
}

export function circularPatternSketchEntities(sketch: Sketch, sourceIds: string[], count: number, center: SketchPoint, stepDegrees: number):
  { sketch: Sketch; patternId: string; copiedIds: string[] } | { error: string } {
  if (sourceIds.some((id) => isProjectedEntity(sketch, id))) return { error: projectionLockedMessage };
  if (!sourceIds.length || sourceIds.length > 32 || new Set(sourceIds).size !== sourceIds.length)
    return { error: "请选择 1–32 个不同的阵列源实体" };
  const error = circularPatternError(sourceIds.length, count, center, stepDegrees);
  if (error) return { error };
  const sources = sourceIds.map((id) => sketch.entities.find((entity) => entity.entity_id === id));
  const newId = (prefix: string) => `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
  const copies: SketchEntity[] = [];
  for (let group = 1; group < count; group++) for (const source of sources) {
    const rotated = source && rotatePatternEntity(source, center, group * stepDegrees);
    if (!rotated) return { error: "阵列当前支持直线、圆弧和圆" };
    copies.push({ ...rotated, entity_id: newId("pattern") });
  }
  const copiedIds = copies.map((entity) => entity.entity_id), patternId = newId("constraint");
  const next: Sketch = { ...sketch, entities: [...sketch.entities, ...copies], constraints: [...sketch.constraints, {
    constraint_id: patternId, kind: "circular_pattern", entity_ids: [...sourceIds, ...copiedIds],
    value: null, positions: null, driving: true, pattern: { source_count: sourceIds.length, center_mm: [...center], step_degrees: stepDegrees },
  }] };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, patternId, copiedIds } : { error: parsed.error.issues[0]?.message ?? "阵列输入无效" };
}

export function resizeCircularSketchPattern(sketch: Sketch, patternId: string, count: number, center: SketchPoint, stepDegrees: number):
  { sketch: Sketch; copiedIds: string[]; removedEntityIds: string[]; removedConstraintIds: string[] } | { error: string } {
  const current = sketchSchema.safeParse(sketch);
  if (!current.success) return { error: current.error.issues[0]?.message ?? "草图输入无效" };
  const relation = sketch.constraints.find((constraint) => constraint.constraint_id === patternId);
  if (relation?.kind !== "circular_pattern" || !relation.pattern) return { error: "圆周阵列约束不存在" };
  const sourceCount = relation.pattern.source_count;
  const error = circularPatternError(sourceCount, count, center, stepDegrees);
  if (error) return { error };
  const previousCount = relation.entity_ids.length / sourceCount;
  const entityIds = relation.entity_ids.slice(0, count * sourceCount), removedEntityIds = relation.entity_ids.slice(count * sourceCount);
  const copies: SketchEntity[] = [];
  for (let group = previousCount; group < count; group++) for (const sourceId of relation.entity_ids.slice(0, sourceCount)) {
    const rotated = rotatePatternEntity(sketch.entities.find((entity) => entity.entity_id === sourceId)!, center, group * stepDegrees);
    if (!rotated) return { error: "阵列当前支持直线、圆弧和圆" };
    const entity_id = `pattern_${crypto.randomUUID().replaceAll("-", "")}`;
    copies.push({ ...rotated, entity_id });
    entityIds.push(entity_id);
  }
  const removedConstraintIds = sketch.constraints.filter((constraint) => constraint.constraint_id !== patternId
    && constraint.entity_ids.some((id) => removedEntityIds.includes(id))).map((constraint) => constraint.constraint_id);
  const next: Sketch = { ...sketch,
    entities: [...sketch.entities.filter((entity) => !removedEntityIds.includes(entity.entity_id)), ...copies],
    constraints: sketch.constraints.filter((constraint) => !removedConstraintIds.includes(constraint.constraint_id)).map((constraint) =>
      constraint.constraint_id === patternId ? { ...constraint, entity_ids: entityIds,
        pattern: { source_count: sourceCount, center_mm: [...center], step_degrees: stepDegrees } } : constraint),
  };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, copiedIds: entityIds.slice(sourceCount), removedEntityIds, removedConstraintIds }
    : { error: parsed.error.issues[0]?.message ?? "阵列输入无效" };
}

function rectangularPatternError(sourceCount: number, columns: number, rows: number, step: SketchPoint): string | null {
  if (!Number.isInteger(columns) || !Number.isInteger(rows) || columns < 1 || rows < 1
    || columns * rows < 2 || columns * rows * sourceCount > 64)
    return "阵列行列数须为正整数，至少 2 组且全部阵列实体不超过 64 个";
  if (step.length !== 2 || step.some((value) => !Number.isFinite(value) || Math.abs(value) > 10000))
    return "阵列步距须为有限数，分量位于 ±10000 mm 内";
  if ((columns > 1 && Math.abs(step[0]) <= 1e-9) || (rows > 1 && Math.abs(step[1]) <= 1e-9))
    return "有多个阵列位置的方向须设置非零步距";
  return null;
}

export function rectangularPatternSketchEntities(sketch: Sketch, sourceIds: string[], columns: number, rows: number, step: SketchPoint):
  { sketch: Sketch; patternId: string; copiedIds: string[] } | { error: string } {
  if (sourceIds.some((id) => isProjectedEntity(sketch, id))) return { error: projectionLockedMessage };
  if (!sourceIds.length || sourceIds.length > 32 || new Set(sourceIds).size !== sourceIds.length)
    return { error: "请选择 1–32 个不同的阵列源实体" };
  const error = rectangularPatternError(sourceIds.length, columns, rows, step);
  if (error) return { error };
  const sources = sourceIds.map((id) => sketch.entities.find((entity) => entity.entity_id === id));
  if (sources.some((entity) => !entity || !["line", "arc", "circle"].includes(entity.type)))
    return { error: "阵列当前支持直线、圆弧和圆" };
  const newId = (prefix: string) => `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
  const copies: SketchEntity[] = [];
  for (let row = 0; row < rows; row++) for (let column = 0; column < columns; column++) {
    if (row === 0 && column === 0) continue;
    for (const source of sources) {
      if (!source) return { error: "阵列源实体不存在" };
      copies.push({ ...moveEntity(source, [column * step[0], row * step[1]], sketch), entity_id: newId("pattern") });
    }
  }
  const copiedIds = copies.map((entity) => entity.entity_id), patternId = newId("constraint");
  const next: Sketch = { ...sketch, entities: [...sketch.entities, ...copies], constraints: [...sketch.constraints, {
    constraint_id: patternId, kind: "rectangular_pattern", entity_ids: [...sourceIds, ...copiedIds],
    value: null, positions: null, driving: true, pattern: { source_count: sourceIds.length, column_count: columns, step_mm: [...step] },
  }] };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, patternId, copiedIds } : { error: parsed.error.issues[0]?.message ?? "阵列输入无效" };
}

export function resizeRectangularSketchPattern(sketch: Sketch, patternId: string, columns: number, rows: number, step: SketchPoint):
  { sketch: Sketch; copiedIds: string[]; removedEntityIds: string[]; removedConstraintIds: string[] } | { error: string } {
  const current = sketchSchema.safeParse(sketch);
  if (!current.success) return { error: current.error.issues[0]?.message ?? "草图输入无效" };
  const relation = sketch.constraints.find((constraint) => constraint.constraint_id === patternId);
  if (relation?.kind !== "rectangular_pattern" || !relation.pattern || !("column_count" in relation.pattern))
    return { error: "矩形阵列约束不存在" };
  const sourceCount = relation.pattern.source_count, previousColumns = relation.pattern.column_count;
  const error = rectangularPatternError(sourceCount, columns, rows, step);
  if (error) return { error };
  const previousRows = relation.entity_ids.length / sourceCount / previousColumns;
  const sources = relation.entity_ids.slice(0, sourceCount).map((id) => sketch.entities.find((entity) => entity.entity_id === id)!);
  const entityIds: string[] = [], copies: SketchEntity[] = [];
  for (let row = 0; row < rows; row++) for (let column = 0; column < columns; column++) {
    // Column changes must preserve cell identities across every row.
    if (column < previousColumns && row < previousRows) {
      const offset = (row * previousColumns + column) * sourceCount;
      entityIds.push(...relation.entity_ids.slice(offset, offset + sourceCount));
    } else for (const source of sources) {
      const entity_id = `pattern_${crypto.randomUUID().replaceAll("-", "")}`;
      copies.push({ ...moveEntity(source, [column * step[0], row * step[1]], sketch), entity_id });
      entityIds.push(entity_id);
    }
  }
  const keptIds = new Set(entityIds), removedEntityIds = relation.entity_ids.filter((id) => !keptIds.has(id));
  const removedConstraintIds = sketch.constraints.filter((constraint) => constraint.constraint_id !== patternId
    && constraint.entity_ids.some((id) => removedEntityIds.includes(id))).map((constraint) => constraint.constraint_id);
  const next: Sketch = { ...sketch,
    entities: [...sketch.entities.filter((entity) => !removedEntityIds.includes(entity.entity_id)), ...copies],
    constraints: sketch.constraints.filter((constraint) => !removedConstraintIds.includes(constraint.constraint_id)).map((constraint) =>
      constraint.constraint_id === patternId ? { ...constraint, entity_ids: entityIds,
        pattern: { source_count: sourceCount, column_count: columns, step_mm: [...step] } } : constraint),
  };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, copiedIds: entityIds.slice(sourceCount), removedEntityIds, removedConstraintIds }
    : { error: parsed.error.issues[0]?.message ?? "阵列输入无效" };
}

export function mirrorSketchEntities(sketch: Sketch, sourceIds: string[], axisId: string):
  { sketch: Sketch; mirroredIds: string[] } | { error: string } {
  if (sourceIds.some((id) => isProjectedEntity(sketch, id))) return { error: projectionLockedMessage };
  const axis = sketch.entities.find((entity) => entity.entity_id === axisId);
  if (!axis || axis.type !== "line") return { error: "镜像轴必须是草图直线" };
  if (pointDistance(axis.start, axis.end) <= 1e-9) return { error: "镜像轴不能退化" };
  if (!sourceIds.length || new Set(sourceIds).size !== sourceIds.length) return { error: "请选择要镜像的实体" };
  if (sourceIds.includes(axisId)) return { error: "镜像轴不能包含在源实体中" };
  const sources = sketch.entities.filter((entity) => sourceIds.includes(entity.entity_id));
  if (sources.length !== sourceIds.length || sources.some((entity) => !["line", "arc", "circle"].includes(entity.type)))
    return { error: "镜像当前支持直线、圆弧和圆" };
  const reflect = (point: SketchPoint): SketchPoint => {
    const projected = projectPointToLine(axis, point);
    return projected ? [2 * projected.point[0] - point[0], 2 * projected.point[1] - point[1]] : [NaN, NaN];
  };
  const newId = (prefix: string) => `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
  const copies: SketchEntity[] = [], constraints = [...sketch.constraints];
  for (const source of sources) {
    const entity_id = newId("mirror");
    if (source.type === "line") copies.push({ ...source, entity_id, start: reflect(source.start), end: reflect(source.end) });
    else if (source.type === "arc") copies.push({ ...source, entity_id,
      start: reflect(source.start), through: reflect(source.through), end: reflect(source.end),
      support_circle: { center_mm: reflect(source.support_circle.center_mm), radius_mm: source.support_circle.radius_mm } });
    else if (source.type === "circle") copies.push({ ...source, entity_id, center: reflect(source.center) });
    const positions = source.type === "arc" ? [0, 0.5, 1] : source.type === "line" ? [0, 1] : [0];
    for (const position of positions) constraints.push({
      constraint_id: newId("constraint"), kind: "symmetry", entity_ids: [source.entity_id, entity_id, axisId],
      positions: [position, position], value: null, driving: true,
    });
    if (source.type === "circle") constraints.push({
      constraint_id: newId("constraint"), kind: "equal", entity_ids: [source.entity_id, entity_id],
      positions: null, value: null, driving: true,
    });
  }
  const parsed = sketchSchema.safeParse({ ...sketch, entities: [...sketch.entities, ...copies], constraints });
  return parsed.success ? { sketch: parsed.data, mirroredIds: copies.map((entity) => entity.entity_id) }
    : { error: parsed.error.issues[0]?.message ?? "镜像输入无效" };
}

export function offsetSketchEntity(sketch: Sketch, sourceId: string, distance: number):
  { sketch: Sketch; offsetId: string } | { error: string } {
  if (isProjectedEntity(sketch, sourceId)) return { error: projectionLockedMessage };
  if (!Number.isFinite(distance) || distance === 0 || Math.abs(distance) > 10000)
    return { error: "偏移距离必须为非零有限数，且位于 ±10000 mm 内" };
  const source = sketch.entities.find((entity) => entity.entity_id === sourceId);
  if (!source || !["line", "arc", "circle"].includes(source.type))
    return { error: "偏移当前支持直线、圆弧和圆" };
  const newId = (prefix: string) => `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
  const offsetId = newId("offset");
  let copy: SketchEntity;
  if (source.type === "line") {
    const dx = source.end[0] - source.start[0], dy = source.end[1] - source.start[1], length = Math.hypot(dx, dy);
    if (!Number.isFinite(length) || length <= 1e-9) return { error: "偏移直线不能退化" };
    const move = (point: SketchPoint): SketchPoint => [point[0] - distance * dy / length, point[1] + distance * dx / length];
    copy = { ...source, entity_id: offsetId, start: move(source.start), end: move(source.end) };
  } else if (source.type === "circle" || source.type === "arc") {
    const geometry = source.type === "circle" ? source : arcGeometry(source);
    if (!geometry || !Number.isFinite(geometry.radius) || geometry.radius + distance <= 1e-9)
      return { error: "偏移后圆或圆弧半径必须大于 0.000000001 mm" };
    if (source.type === "circle") copy = { ...source, entity_id: offsetId, radius: geometry.radius + distance };
    else {
      const scale = (geometry.radius + distance) / geometry.radius;
      const move = (point: SketchPoint): SketchPoint => [geometry.center[0] + (point[0] - geometry.center[0]) * scale,
        geometry.center[1] + (point[1] - geometry.center[1]) * scale];
      copy = { ...source, entity_id: offsetId, start: move(source.start), through: move(source.through), end: move(source.end),
        support_circle: { center_mm: [...geometry.center] as SketchPoint, radius_mm: geometry.radius + distance } };
    }
  } else return { error: "偏移当前支持直线、圆弧和圆" };
  const next: Sketch = { ...sketch, entities: [...sketch.entities, copy], constraints: [...sketch.constraints, {
    constraint_id: newId("constraint"), kind: "offset", entity_ids: [sourceId, offsetId],
    value: distance, positions: null, driving: true,
  }] };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, offsetId } : { error: parsed.error.issues[0]?.message ?? "偏移输入无效" };
}

export function moveHandle(entity: SketchEntity, key: SketchHandle["key"], point: SketchPoint, sketch?: Sketch): SketchEntity {
  if (sketch && isProjectedEntity(sketch, entity.entity_id)) return entity;
  if (entity.type === "point") return key === "position" ? { ...entity, position: point } : entity;
  if (entity.type === "circle") return key === "radius" ? { ...entity, radius: pointDistance(point, entity.center) } : { ...entity, center: point };
  if (entity.type === "ellipse") return key === "center" ? { ...entity, center: point } : entity;
  if (entity.type === "arc" && (key === "start" || key === "through" || key === "end"))
    return authorSketchArc({ ...entity, [key]: point });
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

export function chamferSketchLines(sketch: Sketch, sourceIds: string[], distanceA: number, distanceB: number):
  { sketch: Sketch; connectorId: string; removedConstraintIds: string[] } | { error: string } {
  if (sourceIds.some((id) => isProjectedEntity(sketch, id))) return { error: projectionLockedMessage };
  const current = sketchSchema.safeParse(sketch);
  if (!current.success) return { error: current.error.issues[0]?.message ?? "草图输入无效" };
  if (sourceIds.length !== 2 || new Set(sourceIds).size !== 2) return { error: "请选择两条不同的直线" };
  const [first, second] = sourceIds.map((id) => sketch.entities.find((entity) => entity.entity_id === id));
  if (first?.type !== "line" || second?.type !== "line") return { error: "倒角需要两条现有直线" };
  if (first.construction !== second.construction) return { error: "两条直线的构造属性须一致" };
  if ([distanceA, distanceB].some((distance) => !Number.isFinite(distance) || distance <= 1e-9))
    return { error: "倒角距离须为大于 1e-9 mm 的有限数" };
  const samePoint = (a: SketchPoint, b: SketchPoint) => a[0] === b[0] && a[1] === b[1];
  const endpoints = ["start", "end"] as const;
  const shared: { first: "start" | "end"; second: "start" | "end" }[] = [];
  for (const a of endpoints) for (const b of endpoints)
    if (samePoint(first[a], second[b])) shared.push({ first: a, second: b });
  if (shared.length !== 1) return { error: "两条直线须有唯一且完全重合的共享端点" };
  const endpoint = shared[0], corner = first[endpoint.first];
  const otherA = first[endpoint.first === "start" ? "end" : "start"];
  const otherB = second[endpoint.second === "start" ? "end" : "start"];
  const vectorA: SketchPoint = [otherA[0] - corner[0], otherA[1] - corner[1]];
  const vectorB: SketchPoint = [otherB[0] - corner[0], otherB[1] - corner[1]];
  const lengthA = Math.hypot(...vectorA), lengthB = Math.hypot(...vectorB);
  if ([lengthA, lengthB].some((length) => !Number.isFinite(length) || length <= 1e-9))
    return { error: "倒角源直线不能退化" };
  if (distanceA >= lengthA || distanceB >= lengthB) return { error: "倒角距离须小于对应直线长度" };
  const unitA: SketchPoint = [vectorA[0] / lengthA, vectorA[1] / lengthA];
  const unitB: SketchPoint = [vectorB[0] / lengthB, vectorB[1] / lengthB];
  if (Math.abs(unitA[0] * unitB[1] - unitA[1] * unitB[0]) <= 1e-10)
    return { error: "平行或近共线的直线不能倒角" };
  for (const entity of sketch.entities) {
    if (sourceIds.includes(entity.entity_id) || (entity.type !== "line" && entity.type !== "arc")) continue;
    if (samePoint(entity.start, corner) || samePoint(entity.end, corner)) return { error: "共享角连接了其它直线或圆弧" };
    if (entity.type === "line") {
      const dx = entity.end[0] - entity.start[0], dy = entity.end[1] - entity.start[1];
      const left = dx * (corner[1] - entity.start[1]), right = dy * (corner[0] - entity.start[0]);
      const roundoff = Math.max(Number.MIN_VALUE, 8 * Number.EPSILON * (Math.abs(left) + Math.abs(right)));
      if (Math.abs(left - right) <= roundoff && corner.every((value, axis) => value >= Math.min(entity.start[axis], entity.end[axis])
        && value <= Math.max(entity.start[axis], entity.end[axis])))
        return { error: "共享角位于其它直线内部或位置数值不确定" };
    }
  }
  const pointA: SketchPoint = [corner[0] + distanceA * unitA[0], corner[1] + distanceA * unitA[1]];
  const pointB: SketchPoint = [corner[0] + distanceB * unitB[0], corner[1] + distanceB * unitB[1]];
  const lengths = [pointDistance(corner, pointA), pointDistance(corner, pointB), pointDistance(pointA, otherA),
    pointDistance(pointB, otherB), pointDistance(pointA, pointB)];
  if ([...pointA, ...pointB].some((value) => !Number.isFinite(value))
    || lengths.some((length) => !Number.isFinite(length) || length <= 1e-9))
    return { error: "倒角会生成退化直线" };
  const connectorId = `line_${crypto.randomUUID().replaceAll("-", "")}`;
  const connector: SketchLine = { entity_id: connectorId, type: "line", start: pointA, end: pointB, construction: first.construction };
  const removedConstraintIds = sketch.constraints.filter((constraint) => constraint.entity_ids.some((id) => sourceIds.includes(id)))
    .map((constraint) => constraint.constraint_id);
  const next: Sketch = { ...sketch,
    entities: [...sketch.entities.map((entity) => entity === first ? { ...first, [endpoint.first]: pointA }
      : entity === second ? { ...second, [endpoint.second]: pointB } : entity), connector],
    constraints: sketch.constraints.filter((constraint) => !removedConstraintIds.includes(constraint.constraint_id)),
  };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, connectorId, removedConstraintIds }
    : { error: parsed.error.issues[0]?.message ?? "倒角输入无效" };
}

// shortcut: ordinary shared-line corner only; add curve pairs and driving radius when those tools are implemented.
export function filletSketchLines(sketch: Sketch, sourceIds: string[], radius: number):
  { sketch: Sketch; connectorId: string; removedConstraintIds: string[] } | { error: string } {
  if (sourceIds.some((id) => isProjectedEntity(sketch, id))) return { error: projectionLockedMessage };
  const current = sketchSchema.safeParse(sketch);
  if (!current.success) return { error: current.error.issues[0]?.message ?? "草图输入无效" };
  if (!Number.isFinite(radius) || radius <= 1e-9) return { error: "圆角半径须为大于 1e-9 mm 的有限数" };
  if (sourceIds.length !== 2 || new Set(sourceIds).size !== 2) return { error: "请选择两条不同的直线" };
  const [first, second] = sourceIds.map((id) => sketch.entities.find((entity) => entity.entity_id === id));
  if (first?.type !== "line" || second?.type !== "line") return { error: "圆角需要两条现有直线" };
  const shared = (["start", "end"] as const).flatMap((a) => (["start", "end"] as const)
    .filter((b) => first[a][0] === second[b][0] && first[a][1] === second[b][1]).map((b) => ({ a, b })));
  if (shared.length !== 1) return { error: "两条直线须有唯一且完全重合的共享端点" };
  const { a, b } = shared[0], corner = first[a];
  const otherA = first[a === "start" ? "end" : "start"], otherB = second[b === "start" ? "end" : "start"];
  const vectors: SketchPoint[] = [otherA, otherB].map((point) => [point[0] - corner[0], point[1] - corner[1]]);
  const lengths = vectors.map((vector) => Math.hypot(...vector));
  if (lengths.some((length) => !Number.isFinite(length) || length <= 1e-9)) return { error: "圆角源直线不能退化" };
  const [unitA, unitB] = vectors.map((vector, index) => vector.map((value) => value / lengths[index]) as SketchPoint);
  const cross = Math.abs(unitA[0] * unitB[1] - unitA[1] * unitB[0]);
  if (cross <= 1e-10) return { error: "平行或近共线的直线不能圆角" };
  const angle = Math.atan2(cross, unitA[0] * unitB[0] + unitA[1] * unitB[1]);
  const retreat = radius / Math.tan(angle / 2);
  const proposal = chamferSketchLines(sketch, sourceIds, retreat, retreat);
  if ("error" in proposal) return { error: proposal.error.replaceAll("倒角", "圆角") };
  const connector = proposal.sketch.entities.find((entity) => entity.entity_id === proposal.connectorId) as SketchLine;
  const bisector: SketchPoint = [unitA[0] + unitB[0], unitA[1] + unitB[1]];
  const bisectorLength = Math.hypot(...bisector);
  const center: SketchPoint = [corner[0] + bisector[0] * radius / cross, corner[1] + bisector[1] * radius / cross];
  const arc: SketchArc = { ...connector, entity_id: proposal.connectorId.replace(/^line_/, "arc_"), type: "arc",
    support_circle: { center_mm: center, radius_mm: radius },
    through: [center[0] - bisector[0] * radius / bisectorLength, center[1] - bisector[1] * radius / bisectorLength] };
  const geometry = arcGeometry(arc);
  if (!geometry || Math.abs(geometry.radius - radius) > 1e-7 * radius || pointDistance(geometry.center, center) > 1e-7 * radius
    || Math.abs(geometry.sweep) <= 1e-9 || Math.abs(geometry.sweep) >= Math.PI
    || [arc.start, arc.through, arc.end].some((point) => point.some((value) => !Number.isFinite(value)))
    || [arc.start, arc.end].some((point, index) => Math.abs((point[0] - geometry.center[0]) * [unitA, unitB][index][0]
      + (point[1] - geometry.center[1]) * [unitA, unitB][index][1]) > 1e-7 * radius))
    return { error: "圆角几何退化或相切位置数值不确定" };
  const next: Sketch = { ...proposal.sketch, entities: proposal.sketch.entities.map((entity) => entity === connector ? arc : entity) };
  const parsed = sketchSchema.safeParse(next);
  return parsed.success ? { sketch: next, connectorId: arc.entity_id, removedConstraintIds: proposal.removedConstraintIds }
    : { error: parsed.error.issues[0]?.message ?? "圆角输入无效" };
}
