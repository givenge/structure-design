import type { TopologySelection } from "./Viewport";
import type { PartInstance, Project } from "./schema";

export type Vector3 = [number, number, number];
export type Quaternion = [number, number, number, number];

export function rotateVector([vx, vy, vz]: Vector3, [x, y, z, w]: Quaternion): Vector3 {
  const dot = x * vx + y * vy + z * vz, norm = x * x + y * y + z * z;
  const cross: Vector3 = [y * vz - z * vy, z * vx - x * vz, x * vy - y * vx];
  return [2 * dot * x + (w * w - norm) * vx + 2 * w * cross[0],
    2 * dot * y + (w * w - norm) * vy + 2 * w * cross[1],
    2 * dot * z + (w * w - norm) * vz + 2 * w * cross[2]];
}

function multiplyQuaternion([ax, ay, az, aw]: Quaternion, [bx, by, bz, bw]: Quaternion): Quaternion {
  return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
    aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz];
}

function referenceFrameInDefinition(project: Project, selection: TopologySelection): { point: Vector3; normal: Vector3 | null } | null {
  const instance = project.instances.find((item) => item.instance_id === selection.partId);
  const definition = instance && project.part_definitions.find((item) => item.definition_id === instance.definition_id);
  const part = project.geometry?.parts.find((item) => item.part_id === selection.partId);
  const { reference } = selection;
  if (!instance || !definition || !part || !reference.selectable || selection.designVersion !== project.current_version
    || reference.design_version !== project.current_version || project.geometry?.design_version !== project.current_version) return null;
  const chain: PartInstance[] = [];
  const seen = new Set<string>();
  let current: PartInstance | undefined = instance;
  while (current) {
    if (seen.has(current.instance_id)) return null;
    seen.add(current.instance_id);
    chain.unshift(current);
    const parentId: string | null = current.parent_instance_id;
    current = parentId ? project.instances.find((item) => item.instance_id === parentId) : undefined;
    if (parentId && !current) return null;
  }
  let translation: Vector3 = [0, 0, 0], rotation: Quaternion = [0, 0, 0, 1];
  for (const item of chain) {
    const translated = rotateVector(item.pose.translation_mm, rotation);
    translation = translation.map((value, axis) => value + translated[axis]) as Vector3;
    rotation = multiplyQuaternion(rotation, item.pose.rotation_xyzw);
  }
  const inverse = (q: Quaternion): Quaternion => [-q[0], -q[1], -q[2], q[3]];
  const invRotation = inverse(rotation);
  let point = rotateVector(reference.point_mm.map((value, axis) => value - translation[axis]) as Vector3, invRotation);
  let normal = reference.normal ? rotateVector(reference.normal, invRotation) : null;
  if (definition.source_part_id !== null) {
    if (chain.length !== 1 || !part.local_bbox) return null;
    const pivot = part.local_bbox.min, pose = instance.pose, localInverse = inverse(pose.rotation_xyzw);
    point = rotateVector(reference.point_mm.map((value, axis) => value - pivot[axis] - pose.translation_mm[axis]) as Vector3,
      localInverse).map((value, axis) => value + pivot[axis]) as Vector3;
    normal = reference.normal ? rotateVector(reference.normal, localInverse) : null;
  }
  return { point, normal };
}

export function faceFrameInDefinition(project: Project, selection: TopologySelection): { point: Vector3; normal: Vector3 } | null {
  if (selection.reference.kind !== "face" || selection.reference.geometry_type !== "PLANE") return null;
  const frame = referenceFrameInDefinition(project, selection);
  return frame?.normal ? { point: frame.point, normal: frame.normal } : null;
}

export function vertexPointInDefinition(project: Project, selection: TopologySelection): Vector3 | null {
  const reference = project.geometry?.parts.find((part) => part.part_id === selection.partId)?.topology_refs
    .find((item) => item.reference_id === selection.reference.reference_id);
  if (!reference || reference.kind !== "vertex" || reference.geometry_type !== "VERTEX"
    || reference.fingerprint !== selection.reference.fingerprint || reference.source_status !== "unique"
    || reference.source_keys?.length !== 1) return null;
  return referenceFrameInDefinition(project, { ...selection, reference })?.point ?? null;
}

export function derivedPointInDefinition(project: Project, selection: TopologySelection): Vector3 | null {
  const reference = project.geometry?.parts.find((part) => part.part_id === selection.partId)?.topology_refs
    .find((item) => item.reference_id === selection.reference.reference_id);
  const selected = selection.edgePoint;
  if (!reference || reference.kind !== "edge" || !selected
    || reference.fingerprint !== selection.reference.fingerprint || reference.source_status !== "unique"
    || reference.source_keys?.length !== 1) return null;
  const matches = reference.derived_points.filter((item) => item.point_role === selected.point_role
    && item.endpoint_source_key === selected.endpoint_source_key);
  const derived = matches.length === 1 ? matches[0] : undefined;
  if (!derived || derived.source_status !== "unique"
    || (derived.point_role === "center" ? reference.geometry_type !== "CIRCLE" || derived.endpoint_source_key !== null
      : !derived.endpoint_source_key)) return null;
  return referenceFrameInDefinition(project, { ...selection, reference: { ...reference, point_mm: derived.point_mm } })?.point ?? null;
}

export function quaternionForNormal(normal: Vector3): Quaternion {
  const norm = Math.hypot(...normal);
  if (norm < 1e-12) throw new Error("平面法向量不能为零");
  const n = normal.map((value) => value / norm) as Vector3;
  const axis: Vector3 = Math.abs(n[0]) <= Math.abs(n[1]) && Math.abs(n[0]) <= Math.abs(n[2]) ? [1, 0, 0]
    : Math.abs(n[1]) <= Math.abs(n[2]) ? [0, 1, 0] : [0, 0, 1];
  const projection = n.reduce((sum, value, index) => sum + value * axis[index], 0);
  const x: Vector3 = axis.map((value, index) => value - projection * n[index]) as Vector3;
  const xNorm = Math.hypot(...x); x.forEach((value, index) => { x[index] = value / xNorm; });
  const y: Vector3 = [n[1] * x[2] - n[2] * x[1], n[2] * x[0] - n[0] * x[2], n[0] * x[1] - n[1] * x[0]];
  const trace = x[0] + y[1] + n[2];
  let q: Quaternion;
  if (trace > 0) {
    const s = Math.sqrt(trace + 1) * 2;
    q = [(y[2] - n[1]) / s, (n[0] - x[2]) / s, (x[1] - y[0]) / s, s / 4];
  } else if (x[0] > y[1] && x[0] > n[2]) {
    const s = Math.sqrt(1 + x[0] - y[1] - n[2]) * 2;
    q = [s / 4, (x[1] + y[0]) / s, (x[2] + n[0]) / s, (y[2] - n[1]) / s];
  } else if (y[1] > n[2]) {
    const s = Math.sqrt(1 + y[1] - x[0] - n[2]) * 2;
    q = [(x[1] + y[0]) / s, s / 4, (y[2] + n[1]) / s, (n[0] - x[2]) / s];
  } else {
    const s = Math.sqrt(1 + n[2] - x[0] - y[1]) * 2;
    q = [(x[2] + n[0]) / s, (y[2] + n[1]) / s, s / 4, (x[1] - y[0]) / s];
  }
  const length = Math.hypot(...q);
  return q.map((value) => value / length) as Quaternion;
}
