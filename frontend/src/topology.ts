import type { TopologySelection } from "./Viewport";
import type { PartInstance, Project, Sketch, SketchProjectionRequest, CircleSectionRequest, EllipseSectionRequest, LoopSectionRequest } from "./schema";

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

export function modelProjectionSelection(project: Project, selection: TopologySelection | null, sketch: Sketch):
  Omit<SketchProjectionRequest, "entity_id" | "constraint_id"> | null {
  if (!selection || !sketch.datum_definition_id || !sketch.datum_id) return null;
  const instance = project.instances.find((item) => item.instance_id === selection.partId);
  const definition = project.part_definitions.find((item) => item.definition_id === sketch.datum_definition_id);
  const datum = definition?.datums.find((item) => item.datum_id === sketch.datum_id);
  const reference = project.geometry?.parts.find((part) => part.part_id === selection.partId)?.topology_refs
    .find((item) => item.reference_id === selection.reference.reference_id);
  if (!instance || instance.definition_id !== definition?.definition_id || !definition.source_part_id || definition.import_id
    || definition.kind === "reference" || datum?.kind !== "plane" || datum.status !== "valid"
    || !reference || reference.kind !== "edge" || !["LINE", "CIRCLE"].includes(reference.geometry_type) || !reference.selectable
    || reference.fingerprint !== selection.reference.fingerprint || reference.source_status !== "unique" || reference.source_keys?.length !== 1
    || !referenceFrameInDefinition(project, { ...selection, reference })) return null;
  const endpoints = reference.derived_points.filter((item) => item.point_role === "endpoint");
  if ((reference.geometry_type === "LINE" ? endpoints.length !== 2 : ![0, 2].includes(endpoints.length))
    || endpoints.some((item) => item.source_status !== "unique" || !item.endpoint_source_key)
    || endpoints.length === 2 && endpoints[0].endpoint_source_key === endpoints[1].endpoint_source_key) return null;
  const roots = project.features.filter((feature) => definition.source_feature_ids.includes(feature.feature_id) && feature.type === "extrude"
    && feature.depends_on.length === 0);
  if (roots.length !== 1) return null;
  const root = roots[0], profile = project.sketches.find((item) => item.sketch_id === root.parameters.sketch_id);
  const sourceKey = reference.source_keys[0];
  const boundary = profile?.entities;
  const supportedProfile = boundary && (boundary.length === 4 && boundary.every((entity) => entity.type === "line")
    || boundary.length === 1 && boundary[0].type === "circle"
    || boundary.length === 2 && boundary.filter((entity) => entity.type === "arc").length === 1 && boundary.filter((entity) => entity.type === "line").length === 1);
  if (root.parameters.sketch_id === sketch.sketch_id || !supportedProfile || boundary!.some((entity) => entity.construction)) return null;
  if (sketch.constraints.some((constraint) => constraint.kind === "model_projection"
    && constraint.projection_source?.source_feature_id === root.feature_id && constraint.projection_source.source_key === sourceKey)) return null;
  return { source_feature_id: root.feature_id, part_id: selection.partId, reference_id: reference.reference_id,
    fingerprint: reference.fingerprint, design_version: project.current_version };
}

export function modelSectionSelection(project: Project, selection: TopologySelection | null, sketch: Sketch):
  Omit<CircleSectionRequest, "entity_id" | "constraint_id"> | null {
  if (!selection || !sketch.datum_definition_id || !sketch.datum_id) return null;
  const instance = project.instances.find((item) => item.instance_id === selection.partId);
  const definition = project.part_definitions.find((item) => item.definition_id === sketch.datum_definition_id);
  const datum = definition?.datums.find((item) => item.datum_id === sketch.datum_id);
  const reference = project.geometry?.parts.find((part) => part.part_id === selection.partId)?.topology_refs
    .find((item) => item.reference_id === selection.reference.reference_id);
  if (!instance || instance.parent_instance_id !== null || instance.definition_id !== definition?.definition_id
    || !definition.source_part_id || definition.import_id || definition.kind === "reference"
    || datum?.kind !== "plane" || datum.status !== "valid" || datum.topology_source !== null
    || !reference || reference.kind !== "face" || reference.geometry_type !== "CYLINDER" || !reference.selectable
    || reference.fingerprint !== selection.reference.fingerprint || reference.source_status !== "unique"
    || reference.source_keys?.length !== 1 || !referenceFrameInDefinition(project, { ...selection, reference })) return null;
  const roots = project.features.filter((feature) => definition.source_feature_ids.includes(feature.feature_id)
    && feature.type === "extrude" && feature.depends_on.length === 0);
  if (roots.length !== 1) return null;
  const root = roots[0], profile = project.sketches.find((item) => item.sketch_id === root.parameters.sketch_id);
  const sourceFaceKey = reference.source_keys[0];
  if (root.feature_id !== definition.source_part_id || profile?.sketch_id === sketch.sketch_id
    || profile?.entities.length !== 1 || profile.entities[0].type !== "circle" || profile.entities[0].construction
    || profile.constraints.some((item) => item.kind === "model_projection" || item.kind === "model_section")
    || sketch.constraints.some((item) => item.kind === "model_section"
      && item.section_source?.source_feature_id === root.feature_id && "source_face_key" in item.section_source
      && item.section_source.source_face_key === sourceFaceKey)) return null;
  return { definition_id: definition.definition_id, source_feature_id: root.feature_id, part_id: selection.partId,
    reference_id: reference.reference_id, fingerprint: reference.fingerprint, design_version: project.current_version };
}

export function modelEllipseSectionSelection(project: Project, selection: TopologySelection | null, sketch: Sketch):
  Omit<EllipseSectionRequest, "entity_id" | "constraint_id"> | null {
  const source = modelSectionSelection(project, selection, sketch);
  return source ? { ...source, curve_type: "ellipse" } : null;
}

export type LineSectionSelection = Omit<LoopSectionRequest, "constraint_id" | "face_references"> & {
  face_references: Omit<LoopSectionRequest["face_references"][number], "entity_id">[];
};
export async function topologySourceKey(...origin: unknown[]): Promise<string> {
  // Match Python's compact ensure_ascii JSON used by native authored source_key.
  const serialized = JSON.stringify(origin).replace(/[\u0080-\uffff]/g,
    (character) => `\\u${character.charCodeAt(0).toString(16).padStart(4, "0")}`);
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(serialized));
  return `topo_${Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}
export async function modelLineSectionSelection(project: Project, selection: TopologySelection | null, sketch: Sketch): Promise<LineSectionSelection | null> {
  if (!selection || !sketch.datum_definition_id || !sketch.datum_id) return null;
  const instance = project.instances.find((item) => item.instance_id === selection.partId);
  const definition = project.part_definitions.find((item) => item.definition_id === sketch.datum_definition_id);
  const datum = definition?.datums.find((item) => item.datum_id === sketch.datum_id);
  const references = project.geometry?.parts.find((part) => part.part_id === selection.partId)?.topology_refs ?? [];
  const selected = references.find((item) => item.reference_id === selection.reference.reference_id);
  if (!instance || instance.parent_instance_id !== null || instance.definition_id !== definition?.definition_id
    || !definition.source_part_id || definition.import_id || definition.kind === "reference"
    || datum?.kind !== "plane" || datum.status !== "valid" || datum.topology_source !== null
    || !selected || selected.kind !== "face" || selected.geometry_type !== "PLANE" || selected.fingerprint !== selection.reference.fingerprint
    || selected.source_status !== "unique" || selected.source_keys?.length !== 1
    || !referenceFrameInDefinition(project, { ...selection, reference: selected })) return null;
  const roots = project.features.filter((item) => definition.source_feature_ids.includes(item.feature_id)
    && item.type === "extrude" && item.depends_on.length === 0);
  if (roots.length !== 1) return null;
  const root = roots[0], profile = project.sketches.find((item) => item.sketch_id === root.parameters.sketch_id);
  if (root.feature_id !== definition.source_part_id || !profile || profile.sketch_id === sketch.sketch_id
    || profile.entities.length !== 4 || profile.entities.some((item) => item.type !== "line" || item.construction)
    || profile.constraints.some((item) => ["model_projection", "model_section"].includes(item.kind))) return null;
  const keys = await Promise.all(profile.entities.map((entity) => topologySourceKey("prism", root.feature_id, profile.sketch_id,
    [root.created_at, profile.created_at], "entity", entity.entity_id, "side")));
  if (new Set(keys).size !== 4 || !keys.includes(selected.source_keys[0])
    || sketch.constraints.some((item) => item.kind === "model_section" && item.section_source?.source_feature_id === root.feature_id
      && "components" in item.section_source && item.section_source.components.some((component) => keys.includes(component.source_face_key)))) return null;
  const faces = keys.sort().map((key) => references.filter((item) => item.source_keys?.includes(key)));
  if (faces.some((matches) => matches.length !== 1)) return null;
  const canonical = faces.map((matches) => matches[0]);
  if (canonical.some((reference) => reference.kind !== "face" || reference.geometry_type !== "PLANE"
    || reference.source_status !== "unique" || reference.source_keys?.length !== 1
    || !referenceFrameInDefinition(project, { ...selection, reference }))) return null;
  return { definition_id: definition.definition_id, source_feature_id: root.feature_id, part_id: selection.partId,
    design_version: project.current_version, face_references: canonical.map((item) => ({ reference_id: item.reference_id, fingerprint: item.fingerprint })) };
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
