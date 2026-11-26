import { z } from "zod";
import { bindingKey, bindingTargetExists, namedParameterUnits, reservedParameterNames } from "./namedParameters";
import { validateArcSupport } from "./sketchArc";
import { manufacturingSettingsSchema, sheetMetalBendDataSchema } from "./materials";
import { materialSourceSchema } from "./materials";
const number = z.number().finite();
const point = z.tuple([number, number, number]);
const box = z.object({ min: point, max: point });
export const massPropertiesSchema = z.object({
  center_of_mass_mm: point,
  inertia_tensor_mm5: z.array(z.array(number).length(3)).length(3),
}).strict().superRefine((properties, ctx) => {
  const matrix = properties.inertia_tensor_mm5;
  const scale = Math.max(1, ...matrix.flat().map(Math.abs));
  for (let i = 0; i < 3; i++) {
    if (matrix[i][i] <= 0 || matrix[i][i] > matrix[(i + 1) % 3][(i + 1) % 3] + matrix[(i + 2) % 3][(i + 2) % 3] + 1e-10 * scale)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["inertia_tensor_mm5"], message: "惯量矩阵的主对角项无效" });
    for (let j = 0; j < 3; j++) if (Math.abs(matrix[i][j] - matrix[j][i]) > 1e-10 * scale)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["inertia_tensor_mm5"], message: "惯量矩阵必须对称" });
  }
});
export type MassProperties = z.infer<typeof massPropertiesSchema>;
const flatPatternSchema = z.object({
  design_version: z.number().int().positive(),
  status: z.enum(["available", "not_checked", "invalid_data", "overlap"]),
  reason: z.enum(["missing_bend_data", "source_mismatch", "developed_overlap"]).nullable().default(null),
  file_name: z.string().regex(/^(?:model|part-sheet-[A-Za-z0-9_-]+)\.dxf$/).nullable().default(null),
  size: z.number().int().positive().nullable().default(null),
  sha256: z.string().regex(/^[0-9a-f]{64}$/).nullable().default(null),
  source: sheetMetalBendDataSchema.nullable().default(null),
  bend_allowances: z.array(z.object({
    feature_id: z.string().min(1), angle_degrees: z.literal(90), inside_radius_mm: number.positive(),
    thickness_mm: number.positive(), k_factor: number.positive().lt(1), allowance_mm: number.positive(),
  }).strict()).default([]),
}).strict().superRefine((pattern, ctx) => {
  const hasFile = pattern.file_name !== null && pattern.size !== null && pattern.sha256 !== null;
  if ((pattern.status === "available") !== hasFile)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "展开图文件信息与可用状态不一致" });
  if (pattern.bend_allowances.length && pattern.source === null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "折弯展开量缺少来源记录" });
});
const fdmPrintResultSchema = z.object({
  design_version: z.number().int().positive(),
  orientation: z.enum(["z_up", "x_up", "y_up"]),
  build_bbox: box,
  support_required: z.boolean().nullable(),
  unsupported_triangle_count: z.number().int().nonnegative().nullable(),
}).strict().superRefine((result, ctx) => {
  if ((result.support_required === null) !== (result.unsupported_triangle_count === null)
    || (result.support_required !== null && result.support_required !== (result.unsupported_triangle_count! > 0)))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "FDM 支撑需求与网格结果不一致" });
});
const partFdmExportSchema = z.object({
  design_version: z.number().int().positive(),
  definition_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  instance_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  file_name: z.string().regex(/^part-fdm-[A-Za-z0-9_-]+\.stl$/),
  size: z.number().int().positive().max(50 * 1024 * 1024),
  sha256: z.string().regex(/^[0-9a-f]{64}$/),
  orientation: z.enum(["z_up", "x_up", "y_up"]),
  build_bbox: box,
  support_required: z.boolean().nullable().default(null),
  unsupported_triangle_count: z.number().int().nonnegative().nullable().default(null),
}).strict().superRefine((result, ctx) => {
  if (result.file_name !== `part-fdm-${result.instance_id}.stl`)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["file_name"], message: "FDM 零件文件名必须匹配实例标识" });
  if ((result.support_required === null) !== (result.unsupported_triangle_count === null)
    || (result.support_required !== null && result.support_required !== (result.unsupported_triangle_count! > 0)))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "FDM 零件支撑结果与三角面计数不一致" });
});
const partCncExportSchema = z.object({
  design_version: z.number().int().positive(),
  definition_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  instance_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  file_name: z.string().regex(/^part-cnc-[A-Za-z0-9_-]+\.step$/),
  size: z.number().int().positive().max(50 * 1024 * 1024),
  sha256: z.string().regex(/^[0-9a-f]{64}$/),
}).strict().superRefine((result, ctx) => {
  if (result.file_name !== `part-cnc-${result.instance_id}.step`)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["file_name"], message: "CNC 零件文件名必须匹配实例标识" });
});
const partSheetExportSchema = z.object({
  design_version: z.number().int().positive(),
  definition_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  instance_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  flat_pattern: flatPatternSchema,
}).strict().superRefine((result, ctx) => {
  if (result.flat_pattern.design_version !== result.design_version
    || (result.flat_pattern.status === "available" && result.flat_pattern.file_name !== `part-sheet-${result.instance_id}.dxf`))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "钣金零件 DXF 必须匹配零件标识与修订" });
});
const topologyOriginSchema = z.object({
  project_id: z.string().min(1).max(100),
  design_version: z.number().int().positive(),
}).strict();
export const featureSchema = z.object({
  feature_id: z.string(),
  name: z.string(),
  type: z.string(),
  parameters: z.record(z.string(), z.union([number, z.string(), z.boolean(), z.array(z.string())])),
  depends_on: z.array(z.string()),
  target_definition_id: z.string().nullable().default(null),
  topology_origin: topologyOriginSchema.nullable().optional(),
  suppressed: z.boolean().default(false),
  status: z.string(),
  diagnostics: z.array(z.string()).default([]),
  created_at: z.string(),
  modified_at: z.string(),
}).superRefine((feature, ctx) => {
  if (feature.suppressed !== (feature.status === "suppressed"))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["status"], message: "特征抑制状态必须一致" });
});
export type Feature = z.infer<typeof featureSchema>;
export const checkSchema = z.object({
  rule_id: z.string(),
  category: z.enum(["geometry", "empirical_dfm", "simulation"]),
  status: z.enum(["pass", "fail", "not_checked"]),
  severity: z.enum(["info", "warning", "error"]),
  feature_ids: z.array(z.string()),
  position: point.nullable(),
  message: z.string(),
  suggestion: z.string(),
  design_version: z.number().int(),
  rule_set_id: z.string(),
  rule_set_version: z.string(),
});
export type Check = z.infer<typeof checkSchema>;
const meshSchema = z
  .object({
    vertices: z.array(number).min(9),
    triangles: z.array(z.number().int().nonnegative()).min(3),
    triangle_reference_indices: z.array(z.number().int().nonnegative()).default([]),
    edge_segments: z.array(number).default([]),
    edge_reference_indices: z.array(z.number().int().nonnegative()).default([]),
  })
  .superRefine((mesh, ctx) => {
    if (
      mesh.vertices.length % 3 ||
      mesh.triangles.length % 3 ||
      mesh.triangles.some((i) => i >= mesh.vertices.length / 3)
    )
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "CAD 网格索引或坐标无效",
      });
    if (mesh.triangle_reference_indices.length
      && mesh.triangle_reference_indices.length !== mesh.triangles.length / 3)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["triangle_reference_indices"], message: "面引用数必须与三角面数量一致" });
    if (mesh.edge_segments.length % 6 || mesh.edge_reference_indices.length !== mesh.edge_segments.length / 6)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["edge_reference_indices"], message: "边引用数必须与线段数量一致" });
  });
export const derivedEdgePointSchema = z.object({
  point_role: z.enum(["endpoint", "center"]),
  point_mm: point,
  endpoint_source_key: z.string().regex(/^topo_[a-f0-9]{64}$/).nullable().default(null),
  source_status: z.enum(["unique", "ambiguous", "untracked"]),
}).strict().superRefine((derived, ctx) => {
  if ((derived.point_role === "center" && derived.endpoint_source_key !== null)
    || (derived.point_role === "endpoint" && derived.source_status === "unique" && !derived.endpoint_source_key))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "派生点角色与端点来源不一致" });
});
export type DerivedEdgePoint = z.infer<typeof derivedEdgePointSchema>;
export const brepReferenceSchema = z.object({
  reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/),
  fingerprint: z.string().regex(/^[a-f0-9]{64}$/),
  design_version: z.number().int().positive(),
  kind: z.enum(["face", "edge", "vertex"]),
  geometry_type: z.string().min(1).max(32),
  point_mm: point,
  normal: point.nullable().optional(),
  area_mm2: number.nonnegative().nullable().optional(),
  length_mm: number.nonnegative().nullable().optional(),
  selectable: z.boolean(),
  source_keys: z.array(z.string().regex(/^topo_[a-f0-9]{64}$/)).max(1024).optional(),
  source_status: z.enum(["unique", "ambiguous", "untracked"]).optional(),
  derived_points: z.array(derivedEdgePointSchema).max(3).default([]),
}).strict().superRefine((reference, ctx) => {
  const keys = reference.source_keys ?? [], status = reference.source_status ?? "untracked";
  if (new Set(keys).size !== keys.length || (status === "untracked") !== (keys.length === 0)
    || (status === "unique" && keys.length !== 1))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["source_keys"], message: "拓扑来源与唯一性状态不一致" });
  const endpoints = reference.derived_points.filter((item) => item.point_role === "endpoint");
  const centers = reference.derived_points.filter((item) => item.point_role === "center");
  const endpointKeys = endpoints.flatMap((item) => item.source_status === "unique" && item.endpoint_source_key ? [item.endpoint_source_key] : []);
  if ((reference.kind !== "edge" && reference.derived_points.length > 0) || endpoints.length > 2 || centers.length > 1
    || (centers.length > 0 && reference.geometry_type !== "CIRCLE") || new Set(endpointKeys).size !== endpointKeys.length)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["derived_points"], message: "派生端点与圆心必须属于真实边几何且来源不重复" });
  if (reference.kind === "face" && (reference.area_mm2 == null || reference.length_mm != null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "面引用必须包含面积" });
  if (reference.kind === "edge" && (reference.length_mm == null || reference.area_mm2 != null || reference.normal != null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "边引用必须包含长度" });
  if (reference.kind === "vertex" && (reference.geometry_type !== "VERTEX" || reference.normal != null
    || reference.area_mm2 != null || reference.length_mm != null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "顶点引用只包含精确位置" });
});
export type BrepReference = z.infer<typeof brepReferenceSchema>;
export const partSchema = z.object({
  part_id: z.string(),
  feature_ids: z.array(z.string()),
  name: z.string(),
  kind: z.enum(["manufactured", "purchased", "envelope"]),
  bbox: box,
  local_bbox: box.nullable().optional(),
  mesh: meshSchema,
  topology_refs: z.array(brepReferenceSchema).max(200_000).default([]),
  volume_mm3: number.optional(),
  solid_count: z.number().int().nonnegative().default(1),
  mass_properties: massPropertiesSchema.nullable().default(null),
}).superRefine((part, ctx) => {
  const ids = new Set(part.topology_refs.map((reference) => reference.reference_id));
  if (ids.size !== part.topology_refs.length)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["topology_refs"], message: "B-rep 引用标识不能重复" });
  const sourceCounts = new Map<string, number>();
  for (const reference of part.topology_refs)
    for (const key of reference.source_keys ?? []) {
      const identity = `${reference.kind}:${key}`;
      sourceCounts.set(identity, (sourceCounts.get(identity) ?? 0) + 1);
    }
  if (part.topology_refs.some((reference) => reference.source_status === "unique"
    && sourceCounts.get(`${reference.kind}:${reference.source_keys?.[0]}`) !== 1))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["topology_refs"], message: "分裂为多个目标的来源不能标记唯一" });
  const validReference = (index: number, kind: "face" | "edge") =>
    part.topology_refs[index]?.kind === kind;
  if (part.mesh.triangle_reference_indices.some((index) => !validReference(index, "face")))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["mesh", "triangle_reference_indices"], message: "三角面必须引用本零件的 B-rep 面" });
  if (part.mesh.edge_reference_indices.some((index) => !validReference(index, "edge")))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["mesh", "edge_reference_indices"], message: "显示边必须引用本零件的 B-rep 边" });
});
export type Part = z.infer<typeof partSchema>;
const featureBoundsSchema = z.object({
  feature_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  part_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  bbox: box,
}).strict();
export const referenceDimensionKinds = ["length", "radius", "diameter", "distance", "horizontal_distance", "vertical_distance", "angle", "orientation", "arc_angle"] as const;
export const sketchSolveReportSchema = z.object({
  sketch_id: z.string(),
  plane: z.enum(["XY", "XZ", "YZ"]),
  origin: z.tuple([number, number, number]),
  plane_frame: z.object({ origin_mm: point, x_dir: point, normal: point }).nullable().default(null),
  datum_definition_id: z.string().nullable().default(null),
  datum_id: z.string().nullable().default(null),
  status: z.enum(["fully_constrained", "underconstrained", "overconstrained", "contradictory", "invalid_geometry"]),
  degrees_of_freedom: z.number().int().nonnegative(),
  redundant_constraints: z.number().int().nonnegative().default(0),
  entity_count: z.number().int().nonnegative(),
  constraint_count: z.number().int().nonnegative(),
  wire_count: z.number().int().nonnegative(),
  closed_wire_count: z.number().int().nonnegative(),
  diagnostics: z.array(z.string()),
  reference_dimensions: z.array(z.object({
    constraint_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
    kind: z.enum(referenceDimensionKinds), value: number,
  }).strict()).max(128).default([]),
}).strict().superRefine((report, ctx) => {
  if (new Set(report.reference_dimensions.map((item) => item.constraint_id)).size !== report.reference_dimensions.length
    || (["contradictory", "invalid_geometry"].includes(report.status) && report.reference_dimensions.length))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["reference_dimensions"], message: "参考尺寸实测标识必须唯一，失败报告不能包含实测值" });
});
export type SketchSolveReport = z.infer<typeof sketchSolveReportSchema>;
export const geometrySchema = z.object({
  protocol_version: z.literal("1"),
  design_version: z.number().int(),
  status: z.enum([
    "success",
    "geometry_failure",
    "rule_failure",
    "internal_error",
  ]),
  kernel: z.record(z.string(), z.unknown()),
  exact: z.object({
    format: z.literal("B-rep"),
    valid: z.boolean(),
    solid_count: z.number().int(),
    volume_mm3: number,
  }),
  parts: z.array(partSchema),
  bounding_box: box,
  diagnostics: z.array(z.string()),
  recomputed_feature_ids: z.array(z.string()).default([]),
  sketch_reports: z.array(sketchSolveReportSchema).default([]),
  flat_pattern: flatPatternSchema.optional(),
  fdm_print: fdmPrintResultSchema.optional(),
  part_fdm_exports: z.array(partFdmExportSchema).max(128).default([]),
  part_cnc_exports: z.array(partCncExportSchema).max(128).default([]),
  part_sheet_exports: z.array(partSheetExportSchema).max(128).default([]),
  feature_bounds: z.array(featureBoundsSchema).max(12_800).default([]),
  channel_checks: z.array(z.object({
    channel_group_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
    part_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
    feature_ids: z.array(z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/)).min(1).max(100),
    connected_component_count: z.number().int().nonnegative().max(100).nullable(),
    status: z.enum(["connected", "disconnected", "not_checked"]),
    external_port_count: z.number().int().nonnegative().max(100).nullable().optional().default(null),
    expected_port_count: z.number().int().positive().max(100).nullable().optional().default(null),
    port_measurements: z.array(z.object({
      port_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
      source_feature_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
      source_index: z.string().min(1).max(220),
      center_mm: point.nullable(),
      outward_normal: point.nullable(),
      opening_diameter_mm: number.positive().nullable(),
      bore_diameter_mm: number.positive().nullable(),
      seat_diameter_mm: number.positive().nullable(),
      seat_length_mm: number.positive().nullable(),
      target_bore_diameter_mm: number.positive().nullable(),
      target_seat_diameter_mm: number.positive().nullable(),
      target_seat_length_mm: number.positive().nullable(),
      status: z.enum(["pass", "fail", "not_checked"]),
    }).strict()).max(100).default([]),
  }).strict()).max(100).default([]),
});
export type Geometry = z.infer<typeof geometrySchema>;
const dimensions = z.object({
  length: number.positive(),
  width: number.positive(),
  height: number.positive(),
});
export const fdmPrintSettingsSchema = z.object({
  orientation: z.enum(["z_up", "x_up", "y_up"]).default("z_up"),
  build_volume_mm: dimensions.nullable().default(null),
  minimum_wall_thickness_mm: number.positive().nullable().default(null),
  minimum_feature_size_mm: number.positive().nullable().default(null),
  max_overhang_from_vertical_degrees: number.min(0).max(90).nullable().default(null),
}).strict();
const point2 = z.tuple([number, number]);
const identifier = z.string().min(1).max(100).regex(/^[a-zA-Z0-9_-]+$/);
export const sketchProjectionRequestSchema = z.object({
  source_feature_id: identifier, part_id: identifier,
  reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/),
  fingerprint: z.string().regex(/^[a-f0-9]{64}$/),
  design_version: z.number().int().positive(), entity_id: identifier, constraint_id: identifier,
}).strict();
export type SketchProjectionRequest = z.infer<typeof sketchProjectionRequestSchema>;
const circleSectionRequestSchema = sketchProjectionRequestSchema.extend({ definition_id: identifier }).strict();
export type CircleSectionRequest = z.infer<typeof circleSectionRequestSchema>;
const ellipseSectionRequestSchema = circleSectionRequestSchema.extend({ curve_type: z.literal("ellipse") }).strict();
export type EllipseSectionRequest = z.infer<typeof ellipseSectionRequestSchema>;
const sectionFaceRequestSchema = z.object({ entity_id: identifier, reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/),
  fingerprint: z.string().regex(/^[a-f0-9]{64}$/) }).strict();
const loopSectionRequestSchema = z.object({ definition_id: identifier, source_feature_id: identifier, part_id: identifier,
  design_version: z.number().int().positive(), constraint_id: identifier,
  face_references: z.array(sectionFaceRequestSchema).length(4) }).strict().superRefine((request, ctx) => {
  if (["entity_id", "reference_id"].some((key) => new Set(request.face_references.map((item) => item[key as keyof typeof item])).size !== 4))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["face_references"], message: "交线须引用四个不同的面和实体" });
});
export type LoopSectionRequest = z.infer<typeof loopSectionRequestSchema>;
export const sketchSectionRequestSchema = z.union([circleSectionRequestSchema, ellipseSectionRequestSchema, loopSectionRequestSchema]);
export type SketchSectionRequest = z.infer<typeof sketchSectionRequestSchema>;
const circleSectionSourceSchema = z.object({
  definition_id: identifier, part_id: identifier, source_feature_id: identifier,
  source_feature_created_at: z.string().min(1).max(100),
  source_face_key: z.string().regex(/^topo_[a-f0-9]{64}$/), component_source_key: z.string().regex(/^topo_[a-f0-9]{64}$/),
  endpoint_source_keys: z.tuple([]), reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/),
  fingerprint: z.string().regex(/^[a-f0-9]{64}$/), design_version: z.number().int().positive(),
  topology_origin: topologyOriginSchema.nullable(),
}).strict().superRefine((source, ctx) => {
  if (source.source_face_key === source.component_source_key)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["component_source_key"], message: "交线组件不能使用父面来源" });
});
export type CircleSectionSource = z.infer<typeof circleSectionSourceSchema>;
const ellipseSectionSourceSchema = circleSectionSourceSchema.safeExtend({ curve_type: z.literal("ellipse") }).strict();
export type EllipseSectionSource = z.infer<typeof ellipseSectionSourceSchema>;
const topologyKey = z.string().regex(/^topo_[a-f0-9]{64}$/);
const loopComponentSchema = z.object({ entity_id: identifier, source_face_key: topologyKey, component_source_key: topologyKey,
  endpoint_source_keys: z.tuple([topologyKey, topologyKey]), reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/),
  fingerprint: z.string().regex(/^[a-f0-9]{64}$/) }).strict();
const loopSectionSourceSchema = z.object({ definition_id: identifier, part_id: identifier, source_feature_id: identifier,
  source_feature_created_at: z.string().min(1).max(100), design_version: z.number().int().positive(), topology_origin: topologyOriginSchema.nullable(),
  components: z.array(loopComponentSchema).length(4),
  endpoints: z.array(z.object({ endpoint_source_key: topologyKey, source_axial_edge_key: topologyKey }).strict()).length(4),
}).strict().superRefine((source, ctx) => {
  const faces = source.components.map((item) => item.source_face_key), edges = source.components.map((item) => item.component_source_key);
  const endpoints = source.endpoints.map((item) => item.endpoint_source_key), axes = source.endpoints.map((item) => item.source_axial_edge_key);
  const invalid = () => ctx.addIssue({ code: z.ZodIssueCode.custom, message: "交线须以四个独立来源形成共享端点闭环" });
  if ([faces, edges, endpoints, axes, source.components.map((item) => item.entity_id), source.components.map((item) => item.reference_id)]
    .some((values) => new Set(values).size !== 4)
    || faces.some((key, index) => key !== [...faces].sort()[index]) || endpoints.some((key, index) => key !== [...endpoints].sort()[index])
    || faces.some((key) => axes.includes(key))
    || [...edges, ...endpoints].some((key) => [...faces, ...axes].includes(key)) || edges.some((key) => endpoints.includes(key))) invalid();
  const graph = new Map(endpoints.map((key) => [key, new Set<string>()])), incidence = new Map(endpoints.map((key) => [key, 0]));
  for (const item of source.components) {
    const [a, b] = item.endpoint_source_keys;
    if (a >= b || !graph.has(a) || !graph.has(b)) { invalid(); continue; }
    graph.get(a)!.add(b); graph.get(b)!.add(a);
    incidence.set(a, incidence.get(a)! + 1); incidence.set(b, incidence.get(b)! + 1);
  }
  const pending = [endpoints[0]], seen = new Set<string>();
  while (pending.length) { const key = pending.pop()!; if (!seen.has(key)) { seen.add(key); pending.push(...(graph.get(key) ?? [])); } }
  if (seen.size !== 4 || [...graph].some(([key, neighbours]) => neighbours.size !== 2 || incidence.get(key) !== 2)) invalid();
});
export type LoopSectionSource = z.infer<typeof loopSectionSourceSchema>;
const sectionSourceSchema = z.union([circleSectionSourceSchema, ellipseSectionSourceSchema, loopSectionSourceSchema]);
export const isModelDerivedConstraint = (constraint: { kind: string }) => ["model_projection", "model_section"].includes(constraint.kind);
const projectionSourceSchema = z.object({
  definition_id: identifier, part_id: identifier, source_feature_id: identifier,
  source_feature_created_at: z.string().min(1).max(100), source_key: z.string().regex(/^topo_[a-f0-9]{64}$/),
  endpoint_source_keys: z.union([z.tuple([]), z.tuple([z.string().regex(/^topo_[a-f0-9]{64}$/), z.string().regex(/^topo_[a-f0-9]{64}$/)])]),
  reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/), fingerprint: z.string().regex(/^[a-f0-9]{64}$/),
  design_version: z.number().int().positive(), topology_origin: topologyOriginSchema.nullable(),
}).strict().superRefine((source, ctx) => {
  if (source.endpoint_source_keys.length === 2 && source.endpoint_source_keys[0] === source.endpoint_source_keys[1])
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["endpoint_source_keys"], message: "投影来源端点必须互不相同" });
});
export const sketchEntitySchema = z.discriminatedUnion("type", [
  z.object({ entity_id: z.string(), type: z.literal("point"), position: point2, construction: z.literal(true).default(true) }).strict(),
  z.object({ entity_id: z.string(), type: z.literal("line"), start: point2, end: point2, construction: z.boolean() }).strict(),
  z.object({ entity_id: z.string(), type: z.literal("arc"), start: point2, through: point2, end: point2, construction: z.boolean(),
    support_circle: z.object({ center_mm: point2, radius_mm: number.positive() }).strict(),
  }).strict().superRefine((arc, ctx) => {
    if (!validateArcSupport(arc.start, arc.through, arc.end, arc.support_circle))
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: [arc.start, arc.through, arc.end].flat().some((value) => Math.abs(value) > 10000)
        ? "圆弧作者点坐标须位于 ±10000 mm 内" : "圆弧退化或与实际支撑不一致，需要三个不同且不共线的点" });
  }),
  z.object({ entity_id: z.string(), type: z.literal("circle"), center: point2, radius: number.positive(), construction: z.boolean() }).strict(),
  z.object({ entity_id: z.string(), type: z.literal("ellipse"), center: point2, major_radius: number.positive(), minor_radius: number.positive(),
    rotation_degrees: number.min(-360).max(360), construction: z.boolean() }).strict(),
  z.object({ entity_id: z.string(), type: z.literal("spline"), control_points: z.array(point2).min(4).max(32), construction: z.boolean() }).strict(),
]);
export type SketchEntity = z.infer<typeof sketchEntitySchema>;
export const sketchSchema = z.object({
  sketch_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  name: z.string().min(1).max(100),
  plane: z.enum(["XY", "XZ", "YZ"]),
  origin: z.tuple([number, number, number]),
  datum_definition_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/).nullable().default(null),
  datum_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/).nullable().default(null),
  entities: z.array(sketchEntitySchema).min(1).max(64),
  constraints: z.array(z.object({
    constraint_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
    kind: z.enum(["fixed", "fixed_point", "coincident", "angle", "length", "distance", "horizontal_distance", "vertical_distance", "radius", "orientation", "arc_angle",
      "horizontal", "vertical", "parallel", "perpendicular", "equal", "tangent", "midpoint", "point_on_line", "concentric", "diameter", "symmetry", "offset", "linear_pattern", "circular_pattern", "rectangular_pattern", "model_projection", "model_section"]),
    entity_ids: z.array(z.string()).max(64),
    value: number.nullable(),
    positions: z.tuple([number, number]).nullable(),
    driving: z.boolean().default(true),
    pattern: z.union([z.object({
      source_count: z.number().int().min(1).max(32),
      step_mm: z.tuple([number.min(-10000).max(10000), number.min(-10000).max(10000)]),
    }).strict(), z.object({
      source_count: z.number().int().min(1).max(32),
      center_mm: z.tuple([number.min(-10000).max(10000), number.min(-10000).max(10000)]),
      step_degrees: number.gt(-360).lt(360),
    }).strict(), z.object({
      source_count: z.number().int().min(1).max(32),
      column_count: z.number().int().min(1).max(64),
      step_mm: z.tuple([number.min(-10000).max(10000), number.min(-10000).max(10000)]),
    }).strict()]).nullable().optional(),
    projection_source: projectionSourceSchema.nullable().optional(),
    section_source: sectionSourceSchema.nullable().optional(),
  }).strict()).max(128),
  created_at: z.string(),
  modified_at: z.string(),
}).superRefine((sketch, ctx) => {
  const issue = (path: (string | number)[], message: string) =>
    ctx.addIssue({ code: z.ZodIssueCode.custom, path, message });
  if ((sketch.datum_definition_id === null) !== (sketch.datum_id === null))
    issue(["datum_id"], "草图局部基准必须同时指定零件定义和基准标识");
  if (sketch.origin.some((value) => Math.abs(value) > 10000))
    issue(["origin"], "草图原点必须位于 ±10000 mm 内");
  const types = new Map<string, SketchEntity["type"]>();
  sketch.entities.forEach((entity, index) => {
    if (types.has(entity.entity_id)) issue(["entities", index, "entity_id"], "草图实体标识必须唯一");
    types.set(entity.entity_id, entity.type);
    const points = entity.type === "point" ? [entity.position] : entity.type === "circle" || entity.type === "ellipse" ? [entity.center]
      : entity.type === "line" ? [entity.start, entity.end] : entity.type === "arc" ? [entity.start, entity.through, entity.end] : entity.control_points;
    if (points.some((point) => point.some((value) => Math.abs(value) > 10000)))
      issue(["entities", index], "草图坐标必须位于 ±10000 mm 内");
    if (entity.type === "line" && entity.start[0] === entity.end[0] && entity.start[1] === entity.end[1])
      issue(["entities", index], "直线端点不能重合");
    if (entity.type === "circle" && entity.radius > 10000)
      issue(["entities", index, "radius"], "圆半径不能超过 10000 mm");
    if (entity.type === "ellipse" && (entity.major_radius > 10000 || entity.minor_radius > 10000 || entity.major_radius <= entity.minor_radius + 1e-9))
      issue(["entities", index], "椭圆长半轴须大于短半轴，且均不超过 10000 mm");
    if (entity.type === "spline" && (new Set(entity.control_points.map((point) => point.join(","))).size !== entity.control_points.length))
      issue(["entities", index, "control_points"], "周期样条控制点必须互不重合");
  });
  const constraintIds = new Set<string>();
  const projectedIds = new Set<string>();
  const projectedSources = new Set<string>();
  const allProjectedIds = new Set(sketch.constraints.filter(isModelDerivedConstraint).flatMap((constraint) => constraint.entity_ids));
  sketch.constraints.forEach((constraint, index) => {
    if (constraintIds.has(constraint.constraint_id)) issue(["constraints", index, "constraint_id"], "约束标识必须唯一");
    constraintIds.add(constraint.constraint_id);
    if (constraint.kind === "model_projection") {
      const entityId = constraint.entity_ids[0];
      const sourceId = JSON.stringify([constraint.projection_source?.source_feature_id, constraint.projection_source?.source_key]);
      const entityType = types.get(entityId);
      if (!constraint.projection_source || constraint.section_source != null || constraint.entity_ids.length !== 1 || !entityType || !["line", "circle", "arc"].includes(entityType)
        || constraint.projection_source.endpoint_source_keys.length !== (entityType === "circle" ? 0 : 2)
        || !constraint.driving || constraint.value !== null || constraint.positions !== null || constraint.pattern != null
        || projectedIds.has(entityId) || projectedSources.has(sourceId)
        || sketch.datum_definition_id !== constraint.projection_source?.definition_id || !sketch.datum_id)
        issue(["constraints", index], "模型投影须以独立来源绑定同一定义平面基准中的一条直线、圆或圆弧");
      projectedIds.add(entityId);
      projectedSources.add(sourceId);
    } else if (constraint.kind === "model_section") {
      const section = constraint.section_source, components = section && "components" in section ? section.components : null;
      const ellipse = section && "curve_type" in section && section.curve_type === "ellipse";
      const entityIds = components ? components.map((item) => item.entity_id) : [constraint.entity_ids[0]];
      const faces = components ? components.map((item) => item.source_face_key) : [section && "source_face_key" in section ? section.source_face_key : null];
      const sourceIds = faces.map((key) => JSON.stringify(["section", section?.source_feature_id, key]));
      if (!section || constraint.projection_source != null || JSON.stringify(constraint.entity_ids) !== JSON.stringify(entityIds)
        || entityIds.some((id) => types.get(id) !== (components ? "line" : ellipse ? "ellipse" : "circle"))
        || !constraint.driving || constraint.value !== null || constraint.positions !== null || constraint.pattern != null
        || entityIds.some((id) => projectedIds.has(id)) || sourceIds.some((id) => projectedSources.has(id))
        || sketch.datum_definition_id !== section.definition_id || !sketch.datum_id)
        issue(["constraints", index], "模型交线须绑定同一定义平面中的一个圆、椭圆或四线闭环");
      if (ellipse) {
        const entity = sketch.entities.find((item) => item.entity_id === entityIds[0]);
        if (entity?.type === "ellipse" && (entity.rotation_degrees < 0 || entity.rotation_degrees >= 180))
          issue(["constraints", index], "椭圆交线方向须位于 [0°, 180°)");
      }
      if (components) {
        const points = new Map<string, number[]>();
        for (const component of components) {
          const entity = sketch.entities.find((item) => item.entity_id === component.entity_id);
          if (entity?.type !== "line") continue;
          component.endpoint_source_keys.forEach((key, slot) => {
            const point = slot === 0 ? entity.start : entity.end, previous = points.get(key);
            if (previous && (previous[0] !== point[0] || previous[1] !== point[1]))
              issue(["constraints", index], "交线共享端点坐标必须相同");
            points.set(key, point);
          });
        }
      }
      entityIds.forEach((id) => projectedIds.add(id)); sourceIds.forEach((id) => projectedSources.add(id));
    } else if (constraint.projection_source != null) {
      issue(["constraints", index, "projection_source"], "只有模型投影可设置模型来源");
    }
    if (constraint.kind !== "model_section" && constraint.section_source != null)
      issue(["constraints", index, "section_source"], "只有模型交线可设置交线来源");
    if (["offset", "linear_pattern", "circular_pattern", "rectangular_pattern"].includes(constraint.kind)
      && constraint.entity_ids.some((id) => allProjectedIds.has(id)))
      issue(["constraints", index, "entity_ids"], "关联投影不能参与偏移或阵列复制");
    const twoEntities = ["coincident", "angle", "distance", "horizontal_distance", "vertical_distance", "parallel", "perpendicular", "equal", "tangent", "midpoint", "point_on_line", "concentric", "offset"].includes(constraint.kind);
    const needsValue = ["fixed_point", "angle", "length", "distance", "horizontal_distance", "vertical_distance", "radius", "diameter", "orientation", "arc_angle", "offset"].includes(constraint.kind);
    const pointDistance = ["distance", "horizontal_distance", "vertical_distance"].includes(constraint.kind);
    const symmetry = constraint.kind === "symmetry";
    const linearPattern = constraint.kind === "linear_pattern", circularPattern = constraint.kind === "circular_pattern";
    const rectangularPattern = constraint.kind === "rectangular_pattern";
    const isPattern = linearPattern || circularPattern || rectangularPattern, sourceCount = constraint.pattern?.source_count;
    if ((isPattern ? !sourceCount || constraint.entity_ids.length < 2 * sourceCount || constraint.entity_ids.length % sourceCount !== 0
      : constraint.entity_ids.length !== (constraint.kind === "model_section" && constraint.section_source && "components" in constraint.section_source ? 4 : symmetry ? 3 : twoEntities ? 2 : 1))
      || (!symmetry && new Set(constraint.entity_ids).size !== constraint.entity_ids.length))
      issue(["constraints", index, "entity_ids"], "约束引用的实体数量无效");
    if (!isPattern && constraint.pattern != null)
      issue(["constraints", index, "pattern"], "只有阵列约束可设置阵列参数");
    if (linearPattern && constraint.pattern && (!("step_mm" in constraint.pattern) || "column_count" in constraint.pattern)
      || circularPattern && constraint.pattern && !("center_mm" in constraint.pattern)
      || rectangularPattern && constraint.pattern && !("column_count" in constraint.pattern))
      issue(["constraints", index, "pattern"], "阵列参数与类型不匹配");
    if (constraint.entity_ids.some((id) => !types.has(id)))
      issue(["constraints", index, "entity_ids"], "约束引用了不存在的草图实体");
    if (!constraint.driving && !referenceDimensionKinds.some((kind) => kind === constraint.kind))
      issue(["constraints", index, "driving"], "只有尺寸约束可切换为参考尺寸");
    if ((needsValue && constraint.driving) !== (constraint.value !== null))
      issue(["constraints", index, "value"], "约束数值与类型不匹配");
    if (["length", "distance", "radius", "diameter"].includes(constraint.kind) && constraint.value !== null && constraint.value <= 0)
      issue(["constraints", index, "value"], "长度、间距、半径和直径必须为正数");
    if (constraint.kind === "fixed_point" && constraint.value !== null && (constraint.value < 0 || constraint.value > 1))
      issue(["constraints", index, "value"], "固定点位置必须在 0 到 1 之间");
    if ((pointDistance || symmetry) && constraint.positions !== null
      && constraint.positions.some((value) => value < 0 || value > 1))
      issue(["constraints", index, "positions"], "间距位置参数必须在 0 到 1 之间");
    if (!pointDistance && !symmetry && constraint.positions !== null)
      issue(["constraints", index, "positions"], "只有间距约束可设置位置参数");
    if (["angle", "orientation", "arc_angle"].includes(constraint.kind)
      && constraint.value !== null && Math.abs(constraint.value) > 360)
      issue(["constraints", index, "value"], "角度约束必须在 ±360° 内");
    const entityTypes = constraint.entity_ids.map((id) => types.get(id));
    if (isPattern && constraint.pattern) {
      if (linearPattern && "step_mm" in constraint.pattern && Math.hypot(...constraint.pattern.step_mm) <= 1e-9)
        issue(["constraints", index, "pattern", "step_mm"], "阵列步距不能退化");
      if (rectangularPattern && "column_count" in constraint.pattern) {
        const groups = constraint.entity_ids.length / constraint.pattern.source_count, columns = constraint.pattern.column_count;
        if (groups % columns !== 0)
          issue(["constraints", index, "pattern", "column_count"], "矩形阵列必须包含完整行列");
        if (columns > 1 && Math.abs(constraint.pattern.step_mm[0]) <= 1e-9
          || groups / columns > 1 && Math.abs(constraint.pattern.step_mm[1]) <= 1e-9)
          issue(["constraints", index, "pattern", "step_mm"], "矩形阵列活动方向的步距不能退化");
      }
      if ("step_degrees" in constraint.pattern) {
        const groups = constraint.entity_ids.length / constraint.pattern.source_count;
        for (let difference = 1; difference < groups; difference++) {
          const angle = difference * constraint.pattern.step_degrees;
          if (Math.abs(angle - 360 * Math.round(angle / 360)) <= 1e-9) {
            issue(["constraints", index, "pattern", "step_degrees"], "阵列角步距不能生成重复方向的组");
            break;
          }
        }
      }
      if (entityTypes.some((type, slot) => !["line", "arc", "circle"].includes(type ?? "")
        || type !== entityTypes[slot % constraint.pattern!.source_count]))
        issue(["constraints", index, "entity_ids"], "阵列各组对应实体必须为同类型的直线、圆弧或圆");
      for (const id of constraint.entity_ids.slice(0, constraint.pattern.source_count)) {
        const source = sketch.entities.find((entity) => entity.entity_id === id);
        if (source?.type === "line" && Math.hypot(source.end[0] - source.start[0], source.end[1] - source.start[1]) <= 1e-9)
          issue(["constraints", index, "entity_ids"], "阵列源直线不能退化");
      }
    }
    if (constraint.kind === "offset") {
      if (entityTypes[0] !== entityTypes[1] || !["line", "arc", "circle"].includes(entityTypes[0] ?? ""))
        issue(["constraints", index, "entity_ids"], "偏移约束需要两条同类型的直线、圆弧或圆");
      if (constraint.value !== null && (constraint.value === 0 || Math.abs(constraint.value) > 10000))
        issue(["constraints", index, "value"], "偏移距离须非零且位于 ±10000 mm 内");
      const source = sketch.entities.find((entity) => entity.entity_id === constraint.entity_ids[0]);
      if (source?.type === "line" && Math.hypot(source.end[0] - source.start[0], source.end[1] - source.start[1]) <= 1e-9)
        issue(["constraints", index, "entity_ids", 0], "偏移源直线不能退化");
    }
    const ellipseSection = constraint.kind === "model_section" && constraint.section_source
      && "curve_type" in constraint.section_source && constraint.section_source.curve_type === "ellipse";
    if (entityTypes.some((type) => type === "ellipse" || type === "spline") && constraint.kind !== "fixed" && !ellipseSection)
      issue(["constraints", index], "椭圆和周期样条目前只支持固定约束");
    if (entityTypes.includes("point") && !["fixed", "coincident", "distance", "horizontal_distance", "vertical_distance", "midpoint", "point_on_line", "symmetry"].includes(constraint.kind))
      issue(["constraints", index], "参考点只支持固定、重合、间距、轴向距离、中点和点在线上约束");
    if (symmetry) {
      const [a, b, basis] = constraint.entity_ids, positions = constraint.positions ?? [1, 0];
      if (basis === a || basis === b || (a === b && (!["line", "arc"].includes(entityTypes[0] ?? "") || positions[0] === positions[1])))
        issue(["constraints", index, "entity_ids"], "对称中心 / 轴必须独立；同一曲线的两个锚点参数必须不同");
      if (entityTypes[2] !== "point" && entityTypes[2] !== "line")
        issue(["constraints", index, "entity_ids", 2], "对称的第三引用必须为参考点中心或直线轴");
      const axis = sketch.entities.find((entity) => entity.entity_id === basis);
      if (axis?.type === "line" && Math.hypot(axis.end[0] - axis.start[0], axis.end[1] - axis.start[1]) <= 1e-9)
        issue(["constraints", index, "entity_ids", 2], "对称轴不能退化");
    }
    if (["midpoint", "point_on_line"].includes(constraint.kind)
      && (entityTypes.filter((type) => type === "point").length !== 1
        || entityTypes.filter((type) => type === "line" || (constraint.kind === "midpoint" && type === "arc")).length !== 1))
      issue(["constraints", index], constraint.kind === "midpoint" ? "中点约束需要一个参考点和一条直线或圆弧" : "点在线上约束需要一个参考点和一条直线");
    if (constraint.kind === "tangent" && (entityTypes.includes("circle")
      ? !entityTypes.every((type) => type === "circle" || type === "arc")
      : !entityTypes.every((type) => type === "line" || type === "arc") || !entityTypes.includes("arc")))
      issue(["constraints", index], "相切需要线/弧端点配对，或圆与圆/弧配对");
    if (["horizontal", "vertical", "parallel", "perpendicular"].includes(constraint.kind)
      && entityTypes.some((type) => type !== "line"))
      issue(["constraints", index], "水平、竖直、平行和垂直约束仅适用于直线");
    if (constraint.kind === "equal" && !(entityTypes.every((type) => type === "line")
      || entityTypes.every((type) => type === "arc" || type === "circle")))
      issue(["constraints", index], "相等约束需要两条直线，或两个圆弧/圆");
    if (constraint.kind === "orientation" && entityTypes[0] !== "line")
      issue(["constraints", index], "方向角约束仅适用于直线");
    if (constraint.kind === "arc_angle" && entityTypes[0] !== "arc")
      issue(["constraints", index], "圆弧角约束仅适用于圆弧");
    if (constraint.kind === "radius" && entityTypes.some((type) => type !== "arc" && type !== "circle"))
      issue(["constraints", index], "半径约束仅适用于圆弧或圆");
    if (["concentric", "diameter"].includes(constraint.kind) && entityTypes.some((type) => type !== "arc" && type !== "circle"))
      issue(["constraints", index], "同心和直径约束仅适用于圆弧或圆");
    if (constraint.kind === "angle" && entityTypes.includes("circle"))
      issue(["constraints", index], "夹角约束仅适用于直线或圆弧");
    if (["fixed_point", "coincident", "distance", "horizontal_distance", "vertical_distance"].includes(constraint.kind) && entityTypes.includes("circle"))
      issue(["constraints", index], "整圆不支持点约束");
  });
});
export type Sketch = z.infer<typeof sketchSchema>;
export const sketchProjectionDraftSchema = sketchSchema.safeExtend({ entities: z.array(sketchEntitySchema).max(64) });
export const projectionLockedMessage = "关联几何由模型驱动";
export function isProjectedEntity(sketch: Pick<Sketch, "constraints">, entityId: string) {
  return sketch.constraints.some((constraint) => isModelDerivedConstraint(constraint) && constraint.entity_ids.includes(entityId));
}
export function sameSketchConstraints(first: Sketch["constraints"], second: Sketch["constraints"]) {
  const normalize = (constraints: Sketch["constraints"]) => constraints.map((constraint) => {
    const { pattern, projection_source, section_source, ...identity } = constraint;
    return { ...identity, pattern: pattern ?? null, projection_source: projection_source ?? null, section_source: section_source ?? null };
  });
  return JSON.stringify(normalize(first)) === JSON.stringify(normalize(second));
}
export function projectionGeometryUnchanged(source: Sketch, next: Sketch) {
  return source.constraints.filter(isModelDerivedConstraint).every((constraint) => {
    const retained = constraint.entity_ids.map((id) => next.entities.find((item) => item.entity_id === id));
    if (retained.every((item) => !item)) return !next.constraints.some((item) => item.constraint_id === constraint.constraint_id);
    return retained.every((entity, index) => {
      const original = source.entities.find((item) => item.entity_id === constraint.entity_ids[index]);
      const ellipseSection = constraint.kind === "model_section" && constraint.section_source
        && "curve_type" in constraint.section_source && constraint.section_source.curve_type === "ellipse";
      if (!original || !entity || original.type !== entity.type
        || !["line", "circle", "arc"].includes(original.type) && !(original.type === "ellipse" && ellipseSection)) return false;
      const { construction: _originalConstruction, ...originalGeometry } = original;
      const { construction: _construction, ...geometry } = entity;
      return JSON.stringify(geometry) === JSON.stringify(originalGeometry);
    }) && sameSketchConstraints(next.constraints.filter((item) => item.constraint_id === constraint.constraint_id), [constraint]);
  });
}
export function removeSketchEntities(sketch: Sketch, entityIds: string[]): Sketch {
  const removed = new Set(entityIds);
  sketch.constraints.filter(isModelDerivedConstraint).forEach((constraint) => {
    if (constraint.entity_ids.some((id) => removed.has(id))) constraint.entity_ids.forEach((id) => removed.add(id));
  });
  return { ...sketch, entities: sketch.entities.filter((item) => !removed.has(item.entity_id)),
    constraints: sketch.constraints.filter((item) => !item.entity_ids.some((id) => removed.has(id))) };
}
export function referenceDimensionsMatch(sketch: Sketch, report: SketchSolveReport) {
  if (["contradictory", "invalid_geometry"].includes(report.status)) return report.reference_dimensions.length === 0;
  const references = sketch.constraints.filter((item) => !item.driving);
  return references.length === report.reference_dimensions.length && report.reference_dimensions.every((measurement) =>
    references.some((item) => item.constraint_id === measurement.constraint_id && item.kind === measurement.kind));
}
export const sketchPreviewSchema = z.object({
  source_version: z.number().int().positive(),
  report: sketchSolveReportSchema,
  entities: z.array(sketchEntitySchema).max(64),
  sketch: sketchSchema.optional(),
}).strict();
export type SketchPreview = z.infer<typeof sketchPreviewSchema>;
export const poseSchema = z.object({
  translation_mm: point.default([0, 0, 0]),
  rotation_xyzw: z.tuple([number, number, number, number]).default([0, 0, 0, 1]),
}).strict().superRefine((pose, ctx) => {
  const norm = Math.hypot(...pose.rotation_xyzw);
  if (pose.translation_mm.some((value) => Math.abs(value) > 1_000_000))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["translation_mm"], message: "位姿平移不能超过 1,000,000 mm" });
  if (Math.abs(norm - 1) > 1e-8) ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["rotation_xyzw"], message: "位姿四元数必须是单位长度" });
});
export type Pose = z.infer<typeof poseSchema>;
const brepDatumSourceSchema = z.object({
  kind: z.enum(["face", "edge", "vertex"]).default("face"),
  part_id: identifier,
  reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/),
  fingerprint: z.string().regex(/^[a-f0-9]{64}$/),
  design_version: z.number().int().positive(),
  topology_origin: topologyOriginSchema.nullable().default(null),
  source_key: z.string().regex(/^topo_[a-f0-9]{64}$/).nullable().optional(),
  source_plane: z.object({
    normal: z.tuple([number, number, number]).refine((value) => Math.abs(Math.hypot(...value) - 1) <= 1e-8,
      "来源平面法向必须是单位长度"),
    offset_mm: number,
  }).strict().nullable().optional(),
  source_point_mm: point.nullable().optional(),
  point_role: z.enum(["endpoint", "center"]).nullable().optional(),
  endpoint_source_key: z.string().regex(/^topo_[a-f0-9]{64}$/).nullable().optional(),
}).strict().superRefine((source, ctx) => {
  if (source.topology_origin && source.topology_origin.design_version !== source.design_version)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["topology_origin"], message: "基准来源版本必须与导入来源审计一致" });
  if (source.kind === "edge" ? !source.point_role
    || (source.point_role === "endpoint" ? !source.endpoint_source_key : source.endpoint_source_key != null)
    : source.point_role != null || source.endpoint_source_key != null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "派生点基准必须声明边角色与端点来源" });
  if (source.kind === "face" ? source.source_point_mm != null : source.source_plane != null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "基准来源类型与局部参考几何不一致" });
});
export const datumSchema = z.object({
  datum_id: identifier,
  name: z.string().min(1).max(100),
  kind: z.enum(["point", "axis", "plane", "frame"]),
  pose: poseSchema.default({ translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }),
  topology_source: brepDatumSourceSchema.nullable().default(null),
  status: z.enum(["valid", "invalid"]).default("valid"),
  invalid_reason: z.string().min(1).max(1000).nullable().default(null),
}).strict().superRefine((datum, ctx) => {
  if ((datum.status === "invalid") !== !!datum.invalid_reason?.trim())
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["invalid_reason"], message: "基准状态必须与失效原因一致" });
  if (datum.topology_source !== null && (datum.topology_source.kind === "face"
    ? datum.kind !== "plane" : datum.kind !== "point"))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["topology_source"], message: "B-rep 面/顶点/边派生来源必须分别绑定到平面/点基准" });
});
const jointLimitsSchema = z.object({
  lower: number.nullable().default(null),
  upper: number.nullable().default(null),
}).strict().superRefine((limits, ctx) => {
  if (limits.lower === null && limits.upper === null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "关节限位至少需要一个边界" });
  if (limits.lower !== null && limits.upper !== null && limits.lower >= limits.upper)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "关节下限必须小于上限" });
});
const jointDriveSchema = z.object({
  mode: z.enum(["position", "velocity", "force", "torque"]),
  value: number.min(-1e12).max(1e12),
}).strict();
export const jointSchema = z.object({
  joint_id: identifier,
  name: z.string().min(1).max(100),
  kind: z.enum(["fixed", "revolute", "prismatic"]),
  parent_instance_id: identifier,
  child_instance_id: identifier,
  parent_datum_id: identifier,
  child_datum_id: identifier,
  limits: jointLimitsSchema.nullable().default(null),
  drive: jointDriveSchema.nullable().default(null),
  status: z.enum(["valid", "invalid"]).default("valid"),
  invalid_reason: z.string().min(1).max(1000).nullable().default(null),
}).strict().superRefine((joint, ctx) => {
  if ((joint.status === "invalid") !== !!joint.invalid_reason?.trim())
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["invalid_reason"], message: "关节状态必须与失效原因一致" });
  if (joint.parent_instance_id === joint.child_instance_id)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["child_instance_id"], message: "关节必须连接两个不同实例" });
  if (joint.kind === "fixed" && (joint.limits !== null || joint.drive !== null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "固定关节不能设置运动限位或驱动" });
  if (joint.drive !== null) {
    const allowed = joint.kind === "revolute" ? ["position", "velocity", "torque"] : ["position", "velocity", "force"];
    if (!allowed.includes(joint.drive.mode))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["drive", "mode"], message: "驱动类型与关节类型不匹配" });
    if (joint.drive.mode === "position" && joint.limits !== null
      && ((joint.limits.lower !== null && joint.drive.value < joint.limits.lower)
        || (joint.limits.upper !== null && joint.drive.value > joint.limits.upper)))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["drive", "value"], message: "位置驱动必须在关节限位内" });
  }
});
export const partDefinitionSchema = z.object({
  definition_id: identifier,
  name: z.string().min(1).max(100),
  kind: z.enum(["manufactured", "purchased", "reference"]),
  source_part_id: identifier.nullable().default(null),
  source_feature_ids: z.array(identifier).max(100).default([]),
  import_id: identifier.nullable().default(null),
  source_node_id: identifier.nullable().default(null),
  source_has_geometry: z.boolean().default(false),
  manufacturing: manufacturingSettingsSchema.nullable().default(null),
  datums: z.array(datumSchema).max(1000).default([]),
}).strict().superRefine((part, ctx) => {
  if ((part.source_part_id === null) !== (part.source_feature_ids.length === 0))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "CAD 零件来源与特征引用必须同时提供" });
  if (part.kind === "purchased" && part.source_part_id !== null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "采购件不能引用生成 CAD 的来源" });
  const imported = part.import_id !== null || part.source_node_id !== null;
  if ((part.import_id === null) !== (part.source_node_id === null) || (imported && part.source_part_id !== null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "STEP 来源引用必须完整且不能同时指向生成特征" });
  if (part.source_has_geometry && (!imported || part.kind === "reference"))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "只有物理 STEP 零件可以携带几何" });
  if (part.manufacturing !== null && (part.kind !== "manufactured" || (!part.source_part_id && !part.source_has_geometry)))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "制造设置必须绑定有几何的制造零件" });
  if (imported && !part.source_has_geometry && part.kind !== "reference")
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "无实体的导入装配节点必须作为参考节点" });
  if (new Set(part.source_feature_ids).size !== part.source_feature_ids.length || new Set(part.datums.map((datum) => datum.datum_id)).size !== part.datums.length)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "零件来源特征或基准标识重复" });
});
export const partInstanceSchema = z.object({
  instance_id: identifier,
  definition_id: identifier,
  name: z.string().min(1).max(100),
  pose: poseSchema.default({ translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }),
  parent_instance_id: identifier.nullable().default(null),
}).strict();
export type PartDefinition = z.infer<typeof partDefinitionSchema>;
export type PartInstance = z.infer<typeof partInstanceSchema>;
export type Datum = z.infer<typeof datumSchema>;
export type Joint = z.infer<typeof jointSchema>;
export const assemblyMateSchema = z.object({
  mate_id: identifier,
  name: z.string().min(1).max(100),
  kind: z.enum(["coincident", "coaxial", "distance", "angle"]),
  parent_instance_id: identifier,
  child_instance_id: identifier,
  parent_datum_id: identifier,
  child_datum_id: identifier,
  value: number.min(0).max(1_000_000).nullable().default(null),
  status: z.enum(["valid", "invalid"]).default("valid"),
  invalid_reason: z.string().min(1).max(1000).nullable().default(null),
}).strict().superRefine((mate, ctx) => {
  if ((mate.status === "invalid") !== !!mate.invalid_reason?.trim())
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["invalid_reason"], message: "配合状态必须与失效原因一致" });
  if ((mate.kind === "distance" || mate.kind === "angle") !== (mate.value !== null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["value"], message: "距离/角度配合需要数值，其它配合不能填写数值" });
  if (mate.kind === "angle" && mate.value !== null && mate.value > 180)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["value"], message: "配合角度必须在0到180度之间" });
  if (mate.parent_instance_id === mate.child_instance_id)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["child_instance_id"], message: "配合必须连接两个不同实例" });
});
export type AssemblyMate = z.infer<typeof assemblyMateSchema>;
export const mateSolveReportSchema = z.object({
  status: z.enum(["solved", "underconstrained", "overconstrained", "conflict", "no_mates", "invalid"]),
  source_version: z.number().int().positive(),
  design_version: z.number().int().positive(),
  locked_instance_ids: z.array(identifier).max(128),
  degrees_of_freedom: z.number().int().nonnegative().max(768),
  maximum_position_error_mm: number.nonnegative(),
  maximum_angle_error_degrees: number.min(0).max(180),
  residuals: z.array(z.object({
    mate_id: identifier,
    position_error_mm: number.nonnegative().nullable().default(null),
    angle_error_degrees: number.min(0).max(180).nullable().default(null),
  }).strict()).max(2000),
  diagnostics: z.array(z.string().min(1).max(1000)).max(20),
}).strict();
export type MateSolveReport = z.infer<typeof mateSolveReportSchema>;
const stepUnitSchema = z.enum(["MM", "CM", "M", "KM", "INCH", "FT", "MI", "UM", "NM"]);
export const stepImportSchema = z.object({
  import_id: identifier,
  original_name: z.string().min(1).max(128),
  file_name: z.string().min(1).max(128).regex(/^step-[A-Za-z0-9_-]+\.step$/),
  source_version: z.number().int().positive(),
  size: z.number().int().positive().max(50 * 1024 * 1024),
  sha256: z.string().regex(/^[0-9a-f]{64}$/),
  source_units: z.array(z.string().min(1).max(40)).max(8),
  assumed_unit: stepUnitSchema,
  unit_assumed: z.boolean(),
}).strict().superRefine((source, ctx) => {
  if (source.file_name !== `step-${source.import_id}.step`)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["file_name"], message: "STEP 文件名必须由导入标识生成" });
  if (source.unit_assumed !== (source.source_units.length === 0))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["unit_assumed"], message: "单位假设状态与原文件声明不一致" });
  if (new Set(source.source_units).size !== source.source_units.length)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["source_units"], message: "原文件单位不能重复" });
  if (/[\\/\u0000-\u001f\u007f]/.test(source.original_name))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["original_name"], message: "原始文件名不能包含路径或控制字符" });
});
export const specSchema = z.object({
  product_category: z.enum(["electronic_enclosure", "mechanical_assembly"]),
  process: z.enum(["injection_molding", "cnc", "sheet_metal", "fdm", "unspecified"]),
  material: z.object({
    name: z.string(),
    density_g_cm3: number.positive().nullable(),
    price_per_kg: number.nonnegative().nullable(),
  }),
  sheet_metal_bend_data: sheetMetalBendDataSchema.nullable().optional(),
  fdm_print: fdmPrintSettingsSchema.default({ orientation: "z_up", build_volume_mm: null, minimum_wall_thickness_mm: null,
    minimum_feature_size_mm: null, max_overhang_from_vertical_degrees: null }),
  max_dimensions: dimensions,
  wall_range: z.object({ min: number.positive(), max: number.positive() }),
  min_clearance: number.nonnegative(),
  objectives: z.record(z.string(), number),
  unknowns: z.array(z.string()),
  confirmed_assumptions: z.array(z.string()),
});
export const designBriefSchema = z.object({
  request_text: z.string().max(12000),
  extracted_requirements: z.array(z.object({
    category: z.enum(["dimensions", "process", "material", "function", "other", "clarification"]),
    value: z.string().min(1).max(1000),
  })),
  clarification_questions: z.array(z.string().min(1).max(500)),
  assumptions: z.array(z.string().min(1).max(500)),
});
export const drawingAnnotationSchema = z.object({
  annotation_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/),
  feature_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/).nullable().optional(),
  parameter: z.string().min(1).max(100).regex(/^[A-Za-z0-9_]+$/).nullable().optional(),
  sketch_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/).nullable().optional(),
  constraint_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/).nullable().optional(),
  brep_part_id: z.string().min(1).max(100).regex(/^[A-Za-z0-9_-]+$/).nullable().optional(),
  brep_reference_id: z.string().regex(/^brep_[a-f0-9]{64}$/).nullable().optional(),
  brep_design_version: z.number().int().positive().nullable().optional(),
  brep_source_key: z.string().regex(/^topo_[a-f0-9]{64}$/).nullable().optional(),
  brep_point_role: z.enum(["endpoint", "center"]).nullable().optional(),
  brep_endpoint_source_key: z.string().regex(/^topo_[a-f0-9]{64}$/).nullable().optional(),
  topology_origin: topologyOriginSchema.nullable().optional(),
  kind: z.enum(["linear", "angular", "geometric"]),
  value: number.positive().max(1000),
  symbol: z.enum(["flatness", "parallelism", "perpendicularity", "position"]).nullable(),
  datum_ids: z.array(z.string().min(1).max(100)).max(3),
  source_kind: z.enum(["user_instruction", "standard", "document"]),
  source_reference: z.string().min(1).max(120),
}).strict().superRefine((annotation, ctx) => {
  const featureTarget = !!annotation.feature_id && !!annotation.parameter;
  const sketchTarget = !!annotation.sketch_id && !!annotation.constraint_id;
  const brepTarget = !!annotation.brep_part_id && !!annotation.brep_reference_id && !!annotation.brep_design_version;
  if (annotation.brep_point_role ? !brepTarget || annotation.kind !== "linear"
    || (annotation.brep_point_role === "endpoint" ? !annotation.brep_endpoint_source_key : annotation.brep_endpoint_source_key != null)
    : annotation.brep_endpoint_source_key != null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "派生点仅支持声明角色与端点来源的 B-rep 线性位置标注" });
  if (annotation.brep_source_key && !brepTarget)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["brep_source_key"], message: "来源身份必须绑定 B-rep 标注目标" });
  if (annotation.topology_origin && !brepTarget)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["topology_origin"], message: "来源项目必须绑定完整 B-rep 标注目标" });
  if (Number(featureTarget) + Number(sketchTarget) + Number(brepTarget) !== 1
    || (!!annotation.feature_id !== !!annotation.parameter)
    || (!!annotation.sketch_id !== !!annotation.constraint_id)
    || (!!annotation.brep_part_id !== !!annotation.brep_reference_id)
    || (!!annotation.brep_part_id !== !!annotation.brep_design_version))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "必须且只能引用一个特征参数、草图约束或 B-rep 面/边" });
  if (sketchTarget && ((annotation.kind !== "linear" && annotation.kind !== "angular")
    || annotation.symbol !== null || annotation.datum_ids.length > 0))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "草图尺寸约束只支持线性或角度公差" });
  if ((annotation.kind === "geometric") !== (annotation.symbol !== null)
    || (annotation.kind !== "geometric" && annotation.datum_ids.length > 0)
    || (annotation.symbol === "flatness" && annotation.datum_ids.length > 0)
    || (["parallelism", "perpendicularity", "position"].includes(annotation.symbol ?? "")
      && annotation.datum_ids.length === 0))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "公差类型与基准引用不匹配" });
});
export type DrawingAnnotation = z.infer<typeof drawingAnnotationSchema>;
export const drawingApprovalSchema = z.object({
  created_at: z.string(), actor: z.string().min(1), design_version: z.number().int().positive(),
  scope: z.literal("design_review"), drawing_sha256: z.string().regex(/^[0-9a-f]{64}$/),
  step_sha256: z.string().regex(/^[0-9a-f]{64}$/), tolerance_mm: number.positive().max(100).nullable(),
}).strict();
export const namedParameterSchema = z.object({
  name: z.string().min(1).max(64).regex(/^[A-Za-z_][A-Za-z0-9_]*$/)
    .refine((name) => name.trim() === name && !reservedParameterNames.has(name) && !name.startsWith("_dimension_"), "参数名称无效或与保留名称冲突"),
  expression: z.string().min(1).max(512).refine((value) => value.trim().length > 0, "表达式不能为空"),
  unit: z.enum(namedParameterUnits), value: number.nullable().default(null),
}).strict();
export type NamedParameter = z.infer<typeof namedParameterSchema>;
export const parameterBindingSchema = z.object({
  target: z.enum(["feature", "sketch_constraint"]), target_id: identifier, field: identifier,
  expression: z.string().min(1).max(512).refine((value) => value.trim().length > 0, "表达式不能为空"),
}).strict();
export type ParameterBinding = z.infer<typeof parameterBindingSchema>;
export const namedParameterArgumentsSchema = z.object({
  parameters: z.array(namedParameterSchema).max(100), bindings: z.array(parameterBindingSchema).max(200),
}).strict().superRefine((args, ctx) => {
  const names = new Set<string>(), targets = new Set<string>();
  args.parameters.forEach((parameter, index) => {
    if (names.has(parameter.name)) ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["parameters", index, "name"], message: "参数名称重复" });
    names.add(parameter.name);
  });
  args.bindings.forEach((binding, index) => {
    const key = bindingKey(binding);
    if (targets.has(key)) ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["bindings", index], message: "尺寸绑定重复" });
    targets.add(key);
  });
});
type FeatureHistory = { features: Feature[]; rollback_before_feature_id?: string | null };
export function activeFeatures(project: FeatureHistory): Feature[] {
  const anchor = project.rollback_before_feature_id;
  const end = anchor == null ? project.features.length : project.features.findIndex((feature) => feature.feature_id === anchor);
  return project.features.slice(0, Math.max(0, end)).filter((feature) => !feature.suppressed);
}
export function evaluationSketchIds(project: FeatureHistory & { sketches: Sketch[] }): Set<string> {
  if (project.rollback_before_feature_id == null) return new Set(project.sketches.map((sketch) => sketch.sketch_id));
  const ids = new Set<string>();
  for (const feature of activeFeatures(project)) {
    for (const key of ["sketch_id", "profile_sketch_id", "path_sketch_id"])
      if (typeof feature.parameters[key] === "string") ids.add(feature.parameters[key]);
    const sections = feature.parameters.section_sketch_ids;
    if (Array.isArray(sections)) sections.forEach((id) => ids.add(id));
  }
  for (const sketch of project.sketches)
    if (!sketch.datum_id && !sketch.datum_definition_id && !sketch.constraints.some(isModelDerivedConstraint)) ids.add(sketch.sketch_id);
  return ids;
}
export function inactiveDefinitionIds(project: FeatureHistory & { part_definitions: PartDefinition[] }): Set<string> {
  const features = new Map(project.features.map((feature) => [feature.feature_id, feature]));
  const active = activeFeatures(project), activeIds = new Set(active.map((feature) => feature.feature_id));
  const consumed = new Set(active.flatMap((feature) => feature.type === "boolean"
    ? [feature.parameters.tool_feature_id, ...(feature.parameters.operation === "split" ? [feature.parameters.target_feature_id] : [])] : []));
  return new Set(project.part_definitions.filter((definition) => {
    const root = definition.source_part_id ? features.get(definition.source_part_id) : undefined;
    const inactive = root ? !activeIds.has(root.feature_id) : definition.source_feature_ids.some((id) => {
      const feature = features.get(id);
      return feature?.type === "boolean" && feature.parameters.operation === "split" && !activeIds.has(id);
    });
    return inactive || (definition.source_part_id !== null && consumed.has(definition.source_part_id));
  }).map((definition) => definition.definition_id));
}
export const projectSchema = z
  .object({
    schema_version: z.literal("1.0"),
    id: z.string(),
    name: z.string(),
    template_id: z.enum(["blank", "enclosure", "step_import"]),
    design_brief: designBriefSchema.nullable(),
    units: z.literal("mm"),
    created_at: z.string(),
    current_version: z.number().int().positive(),
    status: z.string(),
    spec: specSchema,
    rule_set: z.object({
      rule_set_id: z.string(),
      version: z.string(),
      source: z.string(),
      process: z.string(),
      material: z.string(),
      wall_range: z.object({ min: number.positive(), max: number.positive() }).strict()
        .superRefine((range, ctx) => {
          if (range.min > range.max) ctx.addIssue({ code: z.ZodIssueCode.custom, message: "wall_range.min must not exceed max" });
        }),
    }).strict(),
    features: z.array(featureSchema),
    rollback_before_feature_id: identifier.nullable().default(null),
    sketches: z.array(sketchSchema).default([]),
    named_parameters: z.array(namedParameterSchema).max(100).default([]),
    parameter_bindings: z.array(parameterBindingSchema).max(200).default([]),
    part_definitions: z.array(partDefinitionSchema).max(1000).default([]),
    instances: z.array(partInstanceSchema).max(128).default([]),
    joints: z.array(jointSchema).max(1000).default([]),
    mates: z.array(assemblyMateSchema).max(2000).default([]),
    mate_solution: mateSolveReportSchema.nullable().default(null),
    step_imports: z.array(stepImportSchema).max(8).default([]),
    drawing_annotations: z.array(drawingAnnotationSchema).max(500).default([]),
    assembly: z.array(z.unknown()),
    geometry: geometrySchema.nullable(),
    checks: z.array(checkSchema),
    history: z.array(z.unknown()),
    locked_parameters: z.array(z.string()).default([]),
    ai_paused: z.boolean().default(false),
  })
  .superRefine((project, ctx) => {
    const active = activeFeatures(project), activeIds = new Set(active.map((feature) => feature.feature_id));
    const evaluatedSketchIds = evaluationSketchIds(project);
    const inactive = inactiveDefinitionIds(project);
    if (project.rollback_before_feature_id !== null && !project.features.some((feature) => feature.feature_id === project.rollback_before_feature_id))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["rollback_before_feature_id"], message: "回滚位置必须引用现有特征" });
    if (project.geometry && (new Set(project.geometry.sketch_reports.map((report) => report.sketch_id)).size !== project.geometry.sketch_reports.length
      || project.geometry.sketch_reports.length !== evaluatedSketchIds.size
      || project.geometry.sketch_reports.some((report) => !evaluatedSketchIds.has(report.sketch_id))))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "sketch_reports"], message: "草图求解报告必须完整匹配本版有效草图" });
    const named = namedParameterArgumentsSchema.safeParse({ parameters: project.named_parameters, bindings: project.parameter_bindings });
    if (!named.success) named.error.issues.forEach((issue) => ctx.addIssue({ ...issue,
      path: [issue.path[0] === "parameters" ? "named_parameters" : "parameter_bindings", ...issue.path.slice(1)] }));
    project.parameter_bindings.forEach((binding, index) => {
      if (!bindingTargetExists(project, binding)) ctx.addIssue({ code: z.ZodIssueCode.custom,
        path: ["parameter_bindings", index], message: "尺寸绑定目标不存在或不可驱动" });
    });
    if (project.geometry && (project.geometry.sketch_reports.some((report) => {
      const sketch = project.sketches.find((item) => item.sketch_id === report.sketch_id);
      return report.reference_dimensions.length > 0 && (!sketch || !referenceDimensionsMatch(sketch, report));
    }) || project.sketches.some((sketch) => {
      if (!evaluatedSketchIds.has(sketch.sketch_id)) return false;
      if (!sketch.constraints.some((item) => !item.driving)) return false;
      const reports = project.geometry!.sketch_reports.filter((item) => item.sketch_id === sketch.sketch_id);
      return reports.length !== 1 || !referenceDimensionsMatch(sketch, reports[0]);
    })))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "sketch_reports"], message: "参考尺寸实测报告必须完整匹配本版草图" });
    if (
      project.geometry &&
      project.geometry.design_version !== project.current_version
    )
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["geometry", "design_version"],
        message: "几何结果与设计版本不同，已拒绝显示过期模型",
      });
    if (project.geometry?.parts.some((part) => part.topology_refs.some(
      (reference) => reference.design_version !== project.current_version,
    )))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "parts"], message: "B-rep 面/边引用与当前设计版本不同" });
    if (project.geometry && [project.geometry.flat_pattern, project.geometry.fdm_print].some(
      (output) => output !== undefined && output.design_version !== project.current_version,
    ))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry"], message: "制造输出与设计版本不同" });
    const partFdmExports = project.geometry?.part_fdm_exports ?? [];
    if (new Set(partFdmExports.map((output) => output.instance_id)).size !== partFdmExports.length
      || partFdmExports.some((output) => {
        const instance = project.instances.find((item) => item.instance_id === output.instance_id);
        const definition = project.part_definitions.find((item) => item.definition_id === output.definition_id);
        return output.design_version !== project.current_version || !instance || instance.definition_id !== output.definition_id
          || !definition || inactive.has(definition.definition_id) || definition.kind !== "manufactured" || definition.manufacturing?.process !== "fdm";
      }))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "part_fdm_exports"], message: "FDM 零件文件必须绑定当前制造实例与修订" });
    const partCncExports = project.geometry?.part_cnc_exports ?? [];
    if (new Set(partCncExports.map((output) => output.instance_id)).size !== partCncExports.length
      || partCncExports.some((output) => {
        const instance = project.instances.find((item) => item.instance_id === output.instance_id);
        const definition = project.part_definitions.find((item) => item.definition_id === output.definition_id);
        return output.design_version !== project.current_version || !instance || instance.definition_id !== output.definition_id
          || !definition || inactive.has(definition.definition_id) || definition.kind !== "manufactured" || definition.manufacturing?.process !== "cnc";
      }))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "part_cnc_exports"], message: "CNC 零件文件必须绑定当前制造实例与修订" });
    const partSheetExports = project.geometry?.part_sheet_exports ?? [];
    if (new Set(partSheetExports.map((output) => output.instance_id)).size !== partSheetExports.length
      || partSheetExports.some((output) => {
        const instance = project.instances.find((item) => item.instance_id === output.instance_id);
        const definition = project.part_definitions.find((item) => item.definition_id === output.definition_id);
        return output.design_version !== project.current_version || !instance || instance.definition_id !== output.definition_id
          || !definition || inactive.has(definition.definition_id) || definition.kind !== "manufactured" || definition.manufacturing?.process !== "sheet_metal";
      }))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "part_sheet_exports"], message: "钣金零件输出必须绑定当前制造实例与修订" });
    if (
      project.checks.some(
        (check) => check.design_version !== project.current_version,
      )
    )
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["checks"],
        message: "检查报告与设计版本不同，已拒绝过期报告",
      });
    const ids = project.features.map((f) => f.feature_id);
    if (new Set(ids).size !== ids.length)
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: "重复的特征标识" });
    if (project.rollback_before_feature_id !== null && project.geometry?.feature_bounds.some((bounds) => ids.includes(bounds.feature_id) && !activeIds.has(bounds.feature_id)))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "feature_bounds"], message: "特征范围不能包含未参与本版构建的特征" });
    const annotationTargets = project.drawing_annotations.map((item) =>
      JSON.stringify([item.brep_reference_id ? "brep" : item.feature_id ? "feature" : "sketch",
        item.brep_part_id ?? item.feature_id ?? item.sketch_id,
        item.brep_reference_id ?? item.parameter ?? item.constraint_id, item.brep_point_role, item.brep_endpoint_source_key,
        item.kind, item.symbol, item.datum_ids]));
    const sketchIds = new Set(project.sketches.map((item) => item.sketch_id));
    const featureSketchReferences = new Map(project.features.flatMap((feature) =>
      typeof feature.parameters.sketch_id === "string" ? [[feature.parameters.sketch_id, feature.feature_id] as const] : []));
    const invalidAnnotationTarget = project.drawing_annotations.some((item) => {
      if (item.brep_reference_id) {
        if (!item.brep_part_id || !item.brep_design_version) return true;
        if (item.topology_origin) return item.topology_origin.project_id === project.id
          || item.brep_design_version > item.topology_origin.design_version;
        if (item.brep_design_version > project.current_version) return true;
        if (item.kind === "geometric" && item.datum_ids.length) {
          const instance = project.instances.find((entry) => entry.instance_id === item.brep_part_id);
          const definition = project.part_definitions.find((entry) => entry.definition_id === instance?.definition_id
            || entry.source_part_id === item.brep_part_id);
          if (!definition || !item.datum_ids.every((datumId) => definition.datums.some((datum) =>
            datum.datum_id === datumId && datum.status === "valid"))) return true;
        }
        if (item.brep_design_version < project.current_version) return false;
        const reference = project.geometry?.parts.find((part) => part.part_id === item.brep_part_id)
          ?.topology_refs.find((entry) => entry.reference_id === item.brep_reference_id);
        return !reference || reference.design_version !== project.current_version || !reference.selectable
          || (reference.kind === "vertex" && item.kind !== "linear")
          || (!!item.brep_point_role && (reference.kind !== "edge" || !item.brep_source_key
            || reference.derived_points.filter((derived) => derived.point_role === item.brep_point_role
              && derived.endpoint_source_key === (item.brep_endpoint_source_key ?? null)
              && derived.source_status === "unique").length !== 1))
          || (!!item.brep_source_key && (reference.source_status !== "unique"
            || reference.source_keys?.length !== 1 || reference.source_keys[0] !== item.brep_source_key));
      }
      if (item.feature_id) return !ids.includes(item.feature_id);
      const sketch = project.sketches.find((entry) => entry.sketch_id === item.sketch_id);
      const constraint = sketch?.constraints.find((entry) => entry.constraint_id === item.constraint_id);
      if (constraint?.driving === false) return true;
      const drivingConstraints = sketch?.constraints.filter((entry) => entry.driving) ?? [];
      const entity = sketch?.entities.find((entry) => entry.entity_id === constraint?.entity_ids[0]);
      const consumers = project.features.filter((feature) => (feature.type === "cut" || feature.type === "hole")
        && feature.parameters.sketch_id === item.sketch_id);
      const definition = consumers.length === 1
        ? project.part_definitions.find((part) => part.definition_id === consumers[0].target_definition_id)
        : undefined;
      const profile = sketch?.entities.filter((entry) => !entry.construction) ?? [];
      const lines = new Map(profile.filter((entry) => entry.type === "line").map((entry) => [entry.entity_id, entry]));
      const rectangle = profile.length === 4 && lines.size === 4;
      const dimensionConstraints = drivingConstraints.length !== 0
        && drivingConstraints.every((entry) => (entry.kind === "length" || entry.kind === "distance"
          || entry.kind === "angle" || entry.kind === "orientation")
          && entry.value !== null);
      const lineTarget = constraint?.kind === "length" && constraint.value !== null && entity?.type === "line"
        && consumers[0]?.type === "cut" && dimensionConstraints;
      const distanceTarget = constraint?.kind === "distance" && constraint.value !== null
        && consumers[0]?.type === "cut" && rectangle && dimensionConstraints
        && constraint.entity_ids.length === 2 && constraint.entity_ids.every((id) => lines.has(id));
      const axisDistanceTarget = (constraint?.kind === "horizontal_distance" || constraint?.kind === "vertical_distance")
        && constraint.value !== null && consumers[0]?.type === "cut"
        && profile.length >= 3 && lines.size === profile.length
        && constraint.entity_ids.length === 2 && constraint.entity_ids.every((id) => lines.has(id));
      const angleTarget = constraint?.kind === "angle" && constraint.value !== null
        && consumers[0]?.type === "cut" && rectangle && dimensionConstraints
        && constraint.entity_ids.length === 2 && constraint.entity_ids.every((id) => lines.has(id));
      const orientationLine = constraint?.kind === "orientation" ? lines.get(constraint.entity_ids[0]) : undefined;
      const orientationDegrees = orientationLine
        ? Math.atan2(orientationLine.end[1] - orientationLine.start[1],
          orientationLine.end[0] - orientationLine.start[0]) * 180 / Math.PI : null;
      const orientationMatches = orientationDegrees !== null && constraint?.kind === "orientation"
        && constraint.value !== null && Math.abs(constraint.value) < 360 - 1e-8
        && Math.abs((orientationDegrees - constraint.value + 540) % 360 - 180) <= 1e-5;
      const orientationTarget = constraint?.kind === "orientation" && constraint.value !== null
        && consumers[0]?.type === "cut" && rectangle && dimensionConstraints && orientationMatches;
      const circle = profile.length === 1 && profile[0].type === "circle" ? profile[0] : undefined;
      const closeRadius = (value: number | null, target: number | null) => value !== null && target !== null
        && Math.abs(value - target) <= Math.max(1e-4, Math.abs(target) * 1e-7);
      const radialValue = (entry: { kind: string; value: number | null }) => entry.value === null ? null
        : entry.value / (entry.kind === "diameter" ? 2 : 1);
      const circleTarget = (constraint?.kind === "radius" || constraint?.kind === "diameter") && constraint.value !== null
        && entity?.type === "circle" && entity.entity_id === circle?.entity_id
        && drivingConstraints.length !== 0
        && drivingConstraints.every((entry) => (entry.kind === "radius" || entry.kind === "diameter")
          && entry.entity_ids[0] === circle?.entity_id && closeRadius(radialValue(entry), radialValue(constraint)));
      const arc = profile.length === 2 ? profile.find((entry) => entry.type === "arc") : undefined;
      const chord = profile.length === 2 ? profile.find((entry) => entry.type === "line") : undefined;
      const joins = drivingConstraints.filter((entry) => entry.kind === "coincident") ?? [];
      const arcDimensions = drivingConstraints.filter((entry) => entry.kind === "radius" || entry.kind === "diameter" || entry.kind === "arc_angle") ?? [];
      const arcDimensionTarget = (constraint?.kind === "radius" || constraint?.kind === "diameter" || constraint?.kind === "arc_angle")
        && constraint.value !== null
        && entity?.type === "arc" && !!arc && !!chord && entity.entity_id === arc.entity_id
        && consumers[0]?.type === "cut" && drivingConstraints.length === 2 + arcDimensions.length
        && arcDimensions.length > 0 && arcDimensions.length <= 2
        && new Set(arcDimensions.map((entry) => entry.kind === "diameter" ? "radius" : entry.kind)).size === arcDimensions.length
        && arcDimensions.every((entry) => entry.entity_ids[0] === arc.entity_id && entry.value !== null)
        && arcDimensions.some((entry) => entry.constraint_id === constraint.constraint_id) && joins.length === 2
        && joins.every((entry) => entry.entity_ids.length === 2
          && entry.entity_ids.includes(arc.entity_id) && entry.entity_ids.includes(chord.entity_id))
        && ((Math.hypot(arc.start[0] - chord.start[0], arc.start[1] - chord.start[1]) <= 1e-7
          && Math.hypot(arc.end[0] - chord.end[0], arc.end[1] - chord.end[1]) <= 1e-7)
          || (Math.hypot(arc.start[0] - chord.end[0], arc.start[1] - chord.end[1]) <= 1e-7
            && Math.hypot(arc.end[0] - chord.start[0], arc.end[1] - chord.start[1]) <= 1e-7));
      const wrongSketchUnit = constraint !== undefined
        && (constraint.kind === "angle" || constraint.kind === "arc_angle" || constraint.kind === "orientation")
        !== (item.kind === "angular");
      return !sketch || sketch.plane !== "XY" || !constraint
        || !(lineTarget || distanceTarget || axisDistanceTarget || angleTarget || orientationTarget || circleTarget || arcDimensionTarget) || wrongSketchUnit
        || consumers.length !== 1 || definition?.manufacturing?.process !== "cnc";
    });
    if (new Set(project.drawing_annotations.map((item) => item.annotation_id)).size !== project.drawing_annotations.length
      || new Set(annotationTargets).size !== annotationTargets.length
      || invalidAnnotationTarget
      || project.drawing_annotations.some((item) => !item.feature_id && !item.brep_reference_id
        && (!item.sketch_id || !sketchIds.has(item.sketch_id)
        || !featureSketchReferences.has(item.sketch_id))))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["drawing_annotations"], message: "图纸标注标识重复或引用不存在的目标" });
    const definitions = new Map(project.part_definitions.map((part) => [part.definition_id, part]));
    if (definitions.size !== project.part_definitions.length ||
        new Set(project.part_definitions.flatMap((part) => part.source_part_id ? [part.source_part_id] : [])).size !== project.part_definitions.filter((part) => part.source_part_id).length)
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: "零件定义标识或 CAD 来源重复" });
    const evaluationDatums = new Set(project.sketches.filter((sketch) => evaluatedSketchIds.has(sketch.sketch_id) && sketch.datum_id)
      .map((sketch) => `${sketch.datum_definition_id}:${sketch.datum_id}`));
    for (const feature of active) {
      const definition = project.part_definitions.find((part) => part.source_part_id
        && (part.source_part_id === feature.feature_id || feature.depends_on.includes(part.source_part_id)));
      for (const key of feature.type === "draft" ? ["axis_datum_id", "neutral_plane_datum_id"] : feature.type === "pattern" ? ["datum_id"] : [])
        if (definition && typeof feature.parameters[key] === "string") evaluationDatums.add(`${definition.definition_id}:${feature.parameters[key]}`);
    }
    for (const definition of project.part_definitions) for (const datum of definition.datums) {
      const source = datum.topology_source;
      if (!source || datum.status !== "valid") continue;
      if (source.topology_origin?.project_id === project.id)
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["part_definitions"], message: "导入基准来源不能声明当前项目为外部来源" });
      if (project.rollback_before_feature_id !== null && !evaluationDatums.has(`${definition.definition_id}:${datum.datum_id}`)) continue;
      const instance = project.instances.find((item) => item.instance_id === source.part_id);
      const part = project.geometry?.parts.find((item) => item.part_id === source.part_id);
      const reference = part?.topology_refs.find((item) => item.reference_id === source.reference_id);
      if (instance?.definition_id !== definition.definition_id || source.topology_origin !== null || source.design_version !== project.current_version
        || project.geometry?.design_version !== project.current_version || reference?.kind !== source.kind
        || (source.kind === "face" && reference.geometry_type !== "PLANE")
        || (source.kind === "edge" && (!source.source_key || reference.derived_points.filter((derived) =>
          derived.point_role === source.point_role && derived.endpoint_source_key === (source.endpoint_source_key ?? null)
          && derived.source_status === "unique").length !== 1))
        || reference.fingerprint !== source.fingerprint || reference.design_version !== project.current_version
        || !reference.selectable || (!!source.source_key && (reference.source_status !== "unique"
          || reference.source_keys?.length !== 1 || reference.source_keys[0] !== source.source_key)))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["part_definitions"], message: "有效局部基准必须引用自身零件上的唯一当前 B-rep 平面、顶点或边派生点" });
    }
    for (const sketch of project.sketches) {
      if (!sketch.datum_id || !sketch.datum_definition_id) continue;
      const definition = definitions.get(sketch.datum_definition_id);
      const datum = definition?.datums.find((item) => item.datum_id === sketch.datum_id);
      if (!definition || definition.kind === "reference" || (datum && datum.kind !== "plane"))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["sketches"], message: "草图必须引用有效的零件局部平面基准" });
      if (!datum || datum.status !== "valid") continue;
      const consumers = project.features.filter((feature) => feature.parameters.sketch_id === sketch.sketch_id
        || feature.parameters.profile_sketch_id === sketch.sketch_id || feature.parameters.path_sketch_id === sketch.sketch_id
        || (Array.isArray(feature.parameters.section_sketch_ids) && feature.parameters.section_sketch_ids.includes(sketch.sketch_id)));
      const ownerDefinition = (feature: Feature) => feature.target_definition_id
        ?? project.part_definitions.find((part) => part.source_part_id !== null && feature.depends_on.includes(part.source_part_id))?.definition_id;
      if (consumers.some((feature) => ownerDefinition(feature) !== sketch.datum_definition_id))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["features"], message: "使用局部基准面的特征必须归属同一零件定义" });
    }
    for (const sketch of project.sketches) for (const constraint of sketch.constraints) {
      if (constraint.kind !== "model_section" || !constraint.section_source) continue;
      const source = constraint.section_source, definition = definitions.get(source.definition_id);
      const instance = project.instances.find((item) => item.instance_id === source.part_id);
      const datum = definition?.datums.find((item) => item.datum_id === sketch.datum_id);
      const root = project.features.find((item) => item.feature_id === source.source_feature_id);
      const profile = project.sketches.find((item) => item.sketch_id === root?.parameters.sketch_id);
      const invalidAudit = source.topology_origin ? source.topology_origin.project_id === project.id
        || source.design_version > source.topology_origin.design_version : source.design_version > project.current_version;
      if (!definition || definition.kind === "reference" || definition.import_id || definition.source_part_id !== root?.feature_id
        || instance?.definition_id !== definition.definition_id || instance.parent_instance_id !== null
        || datum?.kind !== "plane" || datum.status !== "valid" || datum.topology_source !== null
        || root?.type !== "extrude" || root.depends_on.length !== 0 || root.created_at !== source.source_feature_created_at
        || profile?.sketch_id === sketch.sketch_id || profile?.entities.length !== ("components" in source ? 4 : 1)
        || profile.entities.some((item) => item.type !== ("components" in source ? "line" : "circle") || item.construction)
        || profile.constraints.some(isModelDerivedConstraint) || invalidAudit
        || project.features.some((feature) => feature.parameters.sketch_id === sketch.sketch_id
          && !feature.depends_on.includes(source.source_feature_id)))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["sketches"], message: "模型交线必须引用自身原生单圆或四线拉伸及独立平面基准" });
    }
    for (const feature of project.features) {
      const parameters = feature.parameters;
      const kind = ["fillet", "chamfer"].includes(feature.type) && parameters.edge_set === "selected" ? "edge"
        : (["fillet", "chamfer"].includes(feature.type) && parameters.edge_set === "face")
          || feature.type === "draft" || (feature.type === "hollow" && parameters.face_reference_id) ? "face" : null;
      if (!kind) {
        if (feature.topology_origin)
          ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["features"], message: "拓扑来源上下文必须绑定选定面或边" });
        continue;
      }
      const label = kind === "edge" ? "边" : "面";
      const partId = parameters[`${kind}_part_id`];
      const designVersion = parameters[kind === "edge" ? "topology_design_version" : "face_topology_design_version"];
      const referenceId = parameters[`${kind}_reference_id`], fingerprint = parameters[`${kind}_fingerprint`];
      const sourceKey = parameters[`${kind}_source_key`];
      const instance = typeof partId === "string" ? project.instances.find((item) => item.instance_id === partId) : undefined;
      const definition = instance && project.part_definitions.find((item) => item.definition_id === instance.definition_id);
      const origin = feature.topology_origin;
      if (typeof designVersion !== "number" || !Number.isInteger(designVersion) || designVersion < 1
        || designVersion > (origin?.design_version ?? project.current_version) || origin?.project_id === project.id || !definition
        || definition.source_part_id !== parameters.target_feature_id
        || !feature.depends_on.includes(String(parameters.target_feature_id))
        || (sourceKey && (typeof sourceKey !== "string" || !/^topo_[a-f0-9]{64}$/.test(sourceKey)))) {
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["features"], message: `选定${label}必须属于目标零件和有效来源修订` });
        continue;
      }
      if (!origin && designVersion === project.current_version && activeIds.has(feature.feature_id)) {
        const reference = project.geometry?.parts.find((part) => part.part_id === partId)
          ?.topology_refs.find((item) => item.reference_id === referenceId);
        if (project.geometry?.design_version !== project.current_version || reference?.kind !== kind
          || reference.fingerprint !== fingerprint || !reference.selectable
          || (!!sourceKey && (reference.source_status !== "unique"
            || reference.source_keys?.length !== 1 || reference.source_keys[0] !== sourceKey)))
          ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["features"], message: `选定${label}必须是当前几何中的唯一 B-rep ${label}` });
      }
    }
    const imports = new Map(project.step_imports.map((source) => [source.import_id, source]));
    if (imports.size !== project.step_imports.length ||
        project.step_imports.some((source) => source.source_version > project.current_version) ||
        project.step_imports.reduce((sum, source) => sum + source.size, 0) > 100 * 1024 * 1024)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["step_imports"], message: "STEP 导入记录重复、版本无效或超过项目容量" });
    if (project.part_definitions.some((part) => part.import_id !== null && !imports.has(part.import_id)))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["part_definitions"], message: "零件定义引用了不存在的 STEP 源" });
    if (new Set(project.instances.map((instance) => instance.instance_id)).size !== project.instances.length ||
        project.instances.some((instance) => !definitions.has(instance.definition_id)))
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: "实例标识重复或引用不存在的零件定义" });
    const instances = new Map(project.instances.map((instance) => [instance.instance_id, instance]));
    if (new Set(project.joints.map((joint) => joint.joint_id)).size !== project.joints.length)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["joints"], message: "关节标识重复" });
    for (const joint of project.joints) {
      if (joint.status === "invalid") continue;
      const parent = instances.get(joint.parent_instance_id);
      const child = instances.get(joint.child_instance_id);
      const parentDefinition = parent ? definitions.get(parent.definition_id) : undefined;
      const childDefinition = child ? definitions.get(child.definition_id) : undefined;
      const parentDatum = parentDefinition?.datums.find((datum) => datum.datum_id === joint.parent_datum_id);
      const childDatum = childDefinition?.datums.find((datum) => datum.datum_id === joint.child_datum_id);
      const allowed = joint.kind === "fixed" ? ["frame"] : ["axis", "frame"];
      if (!parent || !child || !parentDefinition || !childDefinition || parentDefinition.kind === "reference"
        || childDefinition.kind === "reference" || !parentDatum || !childDatum
        || parentDatum.status !== "valid" || childDatum.status !== "valid"
        || !allowed.includes(parentDatum.kind) || !allowed.includes(childDatum.kind))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["joints"], message: "有效关节必须引用当前的实体实例与兼容基准" });
    }
    if (new Set(project.mates.map((mate) => mate.mate_id)).size !== project.mates.length)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["mates"], message: "配合标识重复" });
    for (const mate of project.mates) {
      if (mate.status === "invalid") continue;
      const parent = instances.get(mate.parent_instance_id), child = instances.get(mate.child_instance_id);
      const parentDefinition = parent ? definitions.get(parent.definition_id) : undefined;
      const childDefinition = child ? definitions.get(child.definition_id) : undefined;
      const parentDatum = parentDefinition?.datums.find((datum) => datum.datum_id === mate.parent_datum_id);
      const childDatum = childDefinition?.datums.find((datum) => datum.datum_id === mate.child_datum_id);
      const allowed = mate.kind === "distance" ? ["point", "frame"]
        : mate.kind === "coaxial" ? ["axis", "frame"] : ["axis", "plane", "frame"];
      const compatible = !!parentDatum && !!childDatum && (mate.kind === "coincident"
        ? ((parentDatum.kind === "plane" || childDatum.kind === "plane")
          ? ["plane", "point"].includes(parentDatum.kind) && ["plane", "point"].includes(childDatum.kind)
          : ["point", "frame"].includes(parentDatum.kind) && ["point", "frame"].includes(childDatum.kind))
        : allowed.includes(parentDatum.kind) && allowed.includes(childDatum.kind));
      if (!parent || !child || parent.instance_id === child.instance_id || !parentDefinition || !childDefinition
        || parentDefinition.kind === "reference" || childDefinition.kind === "reference"
        || !parentDatum || !childDatum || parentDatum.status !== "valid" || childDatum.status !== "valid"
        || !compatible)
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["mates"], message: "有效配合必须引用当前实体实例上的兼容基准" });
    }
    if (project.mate_solution && project.mate_solution.design_version !== project.current_version)
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["mate_solution"], message: "配合求解报告必须属于当前版本" });
    if (project.instances.some((instance) => {
      if (instance.parent_instance_id === null) return false;
      const parent = instances.get(instance.parent_instance_id);
      return !parent || definitions.get(instance.definition_id)?.import_id === null ||
        definitions.get(instance.definition_id)?.import_id !== definitions.get(parent.definition_id)?.import_id;
    }))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["instances"], message: "STEP 实例父级必须属于同一导入文件" });
    for (const instance of project.instances) {
      const seen = new Set([instance.instance_id]);
      let parent = instance.parent_instance_id ? instances.get(instance.parent_instance_id) : undefined;
      while (parent) {
        if (seen.has(parent.instance_id)) {
          ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["instances"], message: "装配实例不能形成循环层级" });
          break;
        }
        seen.add(parent.instance_id);
        parent = parent.parent_instance_id ? instances.get(parent.parent_instance_id) : undefined;
      }
    }
    if (project.part_definitions.some((part) => part.source_feature_ids.some((featureId) => !ids.includes(featureId))))
      ctx.addIssue({ code: z.ZodIssueCode.custom, message: "零件定义引用了不存在的来源特征" });
    if (project.features.some((feature) => {
      if (feature.target_definition_id === null) return false;
      const target = definitions.get(feature.target_definition_id);
      if (!target?.source_has_geometry) return true;
      if (["extrude", "cut", "hole"].includes(feature.type)) return false;
      if (target.manufacturing?.process === "cnc" && ["pocket", "counterbore"].includes(feature.type)) return false;
      if (target.manufacturing?.process === "sheet_metal" && ["sheet_blank", "flange", "sheet_cutout"].includes(feature.type)) return false;
      return true;
    }))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["features"], message: "附加特征必须引用有实体的导入零件" });
    for (const feature of project.features.filter((item) => item.target_definition_id !== null
      && ["sheet_blank", "flange", "sheet_cutout"].includes(item.type))) {
      const targetId = feature.target_definition_id!;
      const blanks = project.features.filter((item) => item.type === "sheet_blank" && item.target_definition_id === targetId);
      if (blanks.length > 1 || (feature.type === "sheet_blank" && (blanks.length !== 1 || feature.depends_on.length !== 0))
        || (feature.type !== "sheet_blank" && (blanks.length !== 1 || !feature.depends_on.includes(blanks[0].feature_id))))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["features"], message: "导入钣金特征必须依赖该零件唯一的显式平板" });
    }
    if (project.geometry && project.part_definitions.length) {
      const expected = project.instances.filter((instance) => {
        const definition = definitions.get(instance.definition_id);
        return definition !== undefined && !inactive.has(instance.definition_id)
          && (definition.source_part_id !== null || definition.source_has_geometry);
      }).map((instance) => instance.instance_id);
      const actual = project.geometry.parts.map((part) => part.part_id);
      if (new Set(actual).size !== actual.length || new Set(expected).size !== expected.length ||
          actual.length !== expected.length || actual.some((partId) => !expected.includes(partId)))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "parts"], message: "几何零件必须与当前生成零件实例一致" });
      const solidCount = project.geometry.parts.filter((part) => part.kind !== "envelope").reduce((sum, part) => sum + part.solid_count, 0);
      if (solidCount !== project.geometry.exact.solid_count)
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["geometry", "exact", "solid_count"], message: "精确实体数量必须与物理零件一致" });
    }
  });
export type Project = z.infer<typeof projectSchema>;
export const authUserSchema = z.object({
  id: z.string(),
  username: z.string(),
  is_admin: z.boolean(),
  created_at: z.string(),
});
export type AuthUser = z.infer<typeof authUserSchema>;
export const summarySchema = z.object({
  id: z.string(),
  name: z.string(),
  current_version: z.number().int(),
  created_at: z.string().optional(),
  role: z.enum(["admin", "owner", "editor", "viewer"]).optional(),
});
export const projectManagementSummarySchema = summarySchema.extend({
  role: z.enum(["admin", "owner", "editor", "viewer"]),
  archived_at: z.string().nullable(),
});
export type ProjectManagementSummary = z.infer<typeof projectManagementSummarySchema>;
export const versionSchema = z.object({
  version: z.number().int(),
  created_at: z.string(),
  message: z.string(),
});
export type Version = z.infer<typeof versionSchema>;
export const candidateSchema = z
  .object({
    candidate_id: z.string(),
    parameters: z.record(z.string(), number),
    variable_values: z.record(z.string(), number),
    feasible: z.boolean(),
    failures: z.array(z.string()),
    objectives: z.object({
      mass_g: number.optional(),
      cost: number.optional(),
      space_utilization: number.optional(),
      complexity: number.optional(),
    }),
    score: number.nullable().optional(),
    checks: z.array(checkSchema).default([]),
    analysis_results: z.object({
      dynamics: z.object({
        source_run_id: z.string(), input_sha256: z.string().regex(/^[0-9a-f]{64}$/).optional(),
        status: z.enum(["clear", "collision", "near", "inconclusive", "failed", "timed_out"]),
        trajectory_status: z.enum(["clear", "collision", "near", "inconclusive", "failed"]).optional(),
        coverage_complete: z.boolean().optional(), checked_sample_count: z.number().int().nonnegative().optional(),
        final_time_s: number.nonnegative().optional(), error: z.string().optional(),
      }).strict().optional(),
      static: z.object({
        source_run_id: z.string(), input_sha256: z.string().regex(/^[0-9a-f]{64}$/).optional(),
        status: z.enum(["passed", "over_limit", "failed", "timed_out"]),
        maximum_von_mises_mpa: number.nonnegative().optional(), limit_mpa: number.positive().optional(),
        force_balance_relative_error: number.nonnegative().optional(),
        moment_balance_relative_error: number.nonnegative().optional(), error: z.string().optional(),
      }).strict().optional(),
    }).strict(),
    geometry: geometrySchema
      .extend({ candidate_id: z.string().optional() })
      .nullable()
      .optional(),
  })
  .superRefine((c, ctx) => {
    if (c.geometry?.candidate_id && c.geometry.candidate_id !== c.candidate_id)
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "候选几何标识不一致",
      });
    if (
      c.feasible &&
      (c.score == null ||
        ["mass_g", "cost", "space_utilization", "complexity"].some(
          (key) => c.objectives[key as keyof typeof c.objectives] === undefined,
        ))
    )
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "可行候选缺少评分或目标明细",
      });
    if (!c.feasible && c.score != null)
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "不可行候选不能评分",
      });
  });
export type Candidate = z.infer<typeof candidateSchema>;
export const optimizationSchema = z
  .object({
    run_id: z.string(),
    project_id: z.string(),
    design_version: z.number().int(),
    source_project_sha256: z.string().regex(/^[0-9a-f]{64}$/),
    input_sha256: z.string().regex(/^[0-9a-f]{64}$/),
    seed: z.number().int(),
    count: z.number().int(),
    algorithm: z.literal("random_sampling"),
    variables: z.record(z.string(), z.array(number)),
    constraints: z.array(z.string()),
    objective_definitions: z.record(z.string(), z.string()),
    objective_weights: z.object({
      mass: number,
      cost: number,
      space: number,
      complexity: number,
    }),
    analysis_constraints: z.object({
      dynamics_run_id: z.string().optional(), static_run_id: z.string().optional(),
      static_max_von_mises_mpa: number.positive().optional(), budget_s: number.positive().nullable(),
    }).strict(),
    candidates: z.array(candidateSchema),
    created_at: z.string(),
  })
  .superRefine((run, ctx) => {
    const { dynamics_run_id, static_run_id, static_max_von_mises_mpa, budget_s } = run.analysis_constraints;
    if ((static_run_id !== undefined) !== (static_max_von_mises_mpa !== undefined)
      || ((dynamics_run_id !== undefined || static_run_id !== undefined) !== (budget_s !== null))
      || ((dynamics_run_id !== undefined || static_run_id !== undefined) && run.count > 2))
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["analysis_constraints"], message: "求解约束来源、限值、预算或候选数量无效" });
    if (
      run.candidates.some(
        (c) =>
          (c.geometry && c.geometry.design_version !== run.design_version) ||
          c.checks.some((check) => check.design_version !== run.design_version),
      )
    )
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: "候选几何或报告版本不同",
      });
    for (const [index, candidate] of run.candidates.entries()) {
      const dynamics = candidate.analysis_results.dynamics;
      if (candidate.feasible && run.analysis_constraints.dynamics_run_id
        && (dynamics?.source_run_id !== run.analysis_constraints.dynamics_run_id
          || dynamics?.status !== "clear" || dynamics?.coverage_complete !== true))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["candidates", index], message: "可行候选缺少通过的同版动力学约束" });
      const staticRunId = run.analysis_constraints.static_run_id;
      const staticResult = candidate.analysis_results.static;
      if (candidate.feasible && staticRunId
        && (staticResult?.source_run_id !== staticRunId || staticResult?.status !== "passed"
          || staticResult?.limit_mpa !== run.analysis_constraints.static_max_von_mises_mpa
          || staticResult?.maximum_von_mises_mpa === undefined
          || staticResult.maximum_von_mises_mpa > run.analysis_constraints.static_max_von_mises_mpa!))
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["candidates", index], message: "可行候选缺少通过的同版静力约束" });
    }
  });
export type Optimization = z.infer<typeof optimizationSchema>;
export const toolResponseSchema = z.object({
  project: projectSchema,
  result: z.unknown(),
});
export const agentResponseSchema = z.object({
  project: projectSchema,
  messages: z.array(z.string()),
  tool_calls: z.array(z.unknown()),
});
export const taskSchema = z.object({
  id: z.string(),
  project_id: z.string(),
  user_id: z.string(),
  kind: z.literal("agent"),
  status: z.enum(["queued", "running", "paused", "cancelled", "completed", "failed"]),
  stage: z.string(),
  source_version: z.number().int(),
  payload: z.object({ message: z.string(), attempt: z.number().int() }).passthrough(),
  conversation: z.record(z.string(), z.unknown()),
  result: agentResponseSchema.nullable(),
  error: z.object({ code: z.string(), message: z.string() }).passthrough().nullable(),
  cancel_requested: z.boolean(),
  pause_requested: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});
export const taskSummarySchema = taskSchema.pick({
  id: true,
  project_id: true,
  user_id: true,
  kind: true,
  status: true,
  stage: true,
  source_version: true,
  payload: true,
  cancel_requested: true,
  pause_requested: true,
  created_at: true,
  updated_at: true,
});
export const taskEventSchema = z.object({
  sequence: z.number().int().positive(),
  event: z.string(),
  data: z.record(z.string(), z.unknown()),
  created_at: z.string(),
});
const vector3Schema = z.tuple([z.number(), z.number(), z.number()]);
export const springDamperSchema = z.discriminatedUnion("kind", [
  z.object({ spring_id: z.string(), kind: z.literal("linear"), parent_instance_id: z.string(), child_instance_id: z.string(),
    parent_datum_id: z.string(), child_datum_id: z.string(), stiffness_n_m: z.number().min(0),
    damping_n_s_m: z.number().min(0), rest_length_m: z.number().min(0) }).strict(),
  z.object({ spring_id: z.string(), kind: z.literal("rotational"), parent_instance_id: z.string(), child_instance_id: z.string(),
    parent_datum_id: z.string(), child_datum_id: z.string(), stiffness_n_m_rad: z.number().min(0),
    damping_n_m_s_rad: z.number().min(0), rest_angle_rad: z.number() }).strict(),
]);
export type SpringDamper = z.infer<typeof springDamperSchema>;
const trajectoryPairResultSchema = z.object({
  part_ids: z.tuple([z.string(), z.string()]),
  first_sampled_collision_time_s: number.min(0).nullable(),
  initial_interference_volume_mm3: number.min(0),
  maximum_interference_volume_mm3: number.min(0),
  minimum_distance_mm: number.min(0).nullable(),
  closest_time_s: number.min(0).nullable(),
}).strict();
const trajectoryCheckSchema = z.object({
  status: z.enum(["clear", "collision", "near", "inconclusive", "failed"]),
  design_version: number.int().positive(),
  initial_time_s: number.min(0), final_time_s: number.min(0), last_checked_time_s: number.min(0),
  solver_sample_count: number.int().min(2).max(2001),
  checked_sample_count: number.int().min(0).max(20000),
  interpolated_sample_count: number.int().min(0).max(20000),
  pair_count: number.int().min(0).max(8128), pair_check_count: number.int().min(0).max(1_000_000),
  clearance_threshold_mm: number.min(0).max(50), requested_surface_motion_mm: number.positive().max(50),
  maximum_surface_motion_mm: number.min(0), coverage_complete: z.boolean(),
  initial_penetrations: z.array(trajectoryPairResultSchema).max(8128),
  collisions: z.array(trajectoryPairResultSchema).max(8128),
  near_pairs: z.array(trajectoryPairResultSchema).max(8128), diagnostics: z.array(z.string()).max(20),
}).strict().superRefine((trajectory, ctx) => {
  if (trajectory.final_time_s < trajectory.initial_time_s
    || trajectory.last_checked_time_s < trajectory.initial_time_s
    || trajectory.last_checked_time_s > trajectory.final_time_s)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "轨迹检查时间区间无效" });
  if (trajectory.status === "clear" && (!trajectory.coverage_complete || trajectory.collisions.length)
    || trajectory.status === "collision" && !trajectory.collisions.length
    || trajectory.status === "near" && (!trajectory.coverage_complete || trajectory.collisions.length || !trajectory.near_pairs.length)
    || trajectory.status === "inconclusive" && trajectory.coverage_complete
    || trajectory.status === "failed" && !trajectory.diagnostics.length)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "轨迹状态与检查数据不一致" });
});
export const dynamicsRunSchema = z.object({
  run_id: z.string(),
  project_id: z.string(),
  user_id: z.string(),
  design_version: z.number().int().positive(),
  status: z.enum(["running", "completed", "failed", "timed_out", "cancelled"]),
  request: z.object({
    expected_version: z.number().int().positive(),
    duration_s: z.number().positive(),
    time_step_s: z.number().positive(),
    gravity_m_s2: vector3Schema,
    ground_instance_ids: z.array(z.string()),
    springs: z.array(springDamperSchema),
    clearance_threshold_mm: number.min(0).max(50),
    max_surface_motion_mm: number.positive().max(50),
  }).strict(),
  input_sha256: z.string().regex(/^[0-9a-f]{64}$/),
  material_revisions: z.record(z.string(), z.string()),
  result: z.object({
    protocol_version: z.literal("1"),
    solver: z.literal("PyChrono 10.0.0"),
    design_version: z.number().int().positive(),
    samples: z.array(z.object({
      time_s: z.number().nonnegative(),
      bodies: z.array(z.object({
        instance_id: z.string(), position_m: vector3Schema, velocity_m_s: vector3Schema,
        acceleration_m_s2: vector3Schema,
        rotation_xyzw: z.tuple([z.number(), z.number(), z.number(), z.number()]),
        angular_velocity_rad_s: vector3Schema, angular_acceleration_rad_s2: vector3Schema,
      }).strict()),
      joint_reactions: z.array(z.object({
        joint_id: z.string(), frame: z.literal("joint_frame_on_child"),
        force_n: vector3Schema.nullable(), torque_nm: vector3Schema.nullable(),
        actuator_force_n: z.number().nullable(), actuator_torque_nm: z.number().nullable(),
      }).strict()),
      spring_reactions: z.array(z.object({
        spring_id: z.string(), force_n: z.number().nullable(), torque_nm: z.number().nullable(),
      }).strict()),
    }).strict()).min(2).max(2001),
    trajectory: trajectoryCheckSchema,
  }).strict().nullable(),
  error: z.object({ code: z.string(), message: z.string() }).strict().nullable(),
  stale: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
}).strict().superRefine((run, ctx) => {
  if ((run.status === "completed") !== (run.result !== null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["result"], message: "完成的分析必须包含 Chrono 结果" });
  if (["failed", "timed_out", "cancelled"].includes(run.status) !== (run.error !== null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["error"], message: "失败的分析必须包含诊断" });
  if (run.result && run.result.design_version !== run.design_version)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["result", "design_version"], message: "分析结果版本必须与来源设计一致" });
});
export type DynamicsRun = z.infer<typeof dynamicsRunSchema>;
export const dynamicsRunSummarySchema = z.object({
  run_id: z.string(), design_version: z.number().int().positive(),
  status: z.enum(["running", "completed", "failed", "timed_out", "cancelled"]),
  stale: z.boolean(), created_at: z.string(), updated_at: z.string(),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
}).strict();
const staticRegionSchema = z.object({
  region_id: identifier,
  name: z.string().min(1).max(100),
  origin_mm: vector3Schema,
  normal: vector3Schema,
}).strict();
const staticBoundarySchema = z.object({
  boundary_id: identifier,
  region_id: identifier,
  kind: z.enum(["fixed", "displacement", "pressure", "force", "moment", "dynamic_wrench"]),
  displacement_mm: z.tuple([number.nullable(), number.nullable(), number.nullable()]).nullable(),
  pressure_pa: number.nullable(),
  force_n: vector3Schema.nullable(),
  moment_nm: vector3Schema.nullable(),
}).strict();
const staticDynamicsSnapshotSchema = z.object({
  run_id: z.string().regex(/^[0-9a-f-]{36}$/), sample_time_s: number.positive(),
  bindings: z.array(z.object({
    source_type: z.enum(["joint_reaction", "joint_actuator", "spring"]), source_id: identifier,
    region_id: identifier,
  }).strict()).max(256),
}).strict();
export const staticAnalysisRequestSchema = z.object({
  expected_version: z.number().int().positive(),
  instance_id: identifier,
  regions: z.array(staticRegionSchema).min(2).max(32),
  boundaries: z.array(staticBoundarySchema).min(2).max(64),
  target_element_size_mm: number.positive().max(1000),
  minimum_thickness_mm: number.positive().max(1000).nullable(),
  thickness_axis: vector3Schema.nullable(),
  elements_through_thickness: z.number().int().min(2).max(10),
  isotropic_assumption_confirmed: z.boolean(),
  dynamics_snapshot: staticDynamicsSnapshotSchema.nullable().optional(),
}).strict();
export type StaticAnalysisRequest = z.infer<typeof staticAnalysisRequestSchema>;
const staticMeshResultSchema = z.object({
  gmsh_version: z.literal("4.15.2"), element_type: z.literal("C3D10"),
  node_count: z.number().int().min(4).max(1_000_000),
  element_count: z.number().int().min(1).max(500_000),
  estimated_element_count: z.number().int().min(1).max(500_000),
  minimum_scaled_jacobian: number.positive().max(1), target_element_size_m: number.positive(),
  elements_through_thickness: z.number().int().min(2).max(10),
  thickness_projection_span_m: number.nonnegative().nullable(),
  maximum_element_projection_m: number.nonnegative().nullable(),
  regions: z.record(z.string(), z.object({ surface_count: z.number().int().positive(), area_m2: number.positive() }).strict()),
}).strict();
const staticFieldFileSchema = z.object({
  file_name: z.literal("field.bin"), size: z.number().int().positive().max(50 * 1024 * 1024),
  sha256: z.string().regex(/^[0-9a-f]{64}$/), vertex_count: z.number().int().min(4).max(1_000_000),
  triangle_count: z.number().int().min(1).max(2_000_000),
  minimum_von_mises_pa: number.nonnegative(), maximum_von_mises_pa: number.nonnegative(),
  maximum_displacement_m: number.nonnegative(),
}).strict();
const staticAnalysisResultSchema = z.object({
  protocol_version: z.literal("1"), solver: z.literal("CalculiX 2.23"),
  design_version: z.number().int().positive(), instance_id: identifier,
  material_id: identifier, material_revision: z.string().min(1), material_source: materialSourceSchema,
  data_scope: z.enum(["bulk", "printed", "unspecified"]), test_conditions: z.string(),
  mesh: staticMeshResultSchema, converged: z.literal(true), increments: z.number().int().positive(),
  maximum_displacement_m: number.nonnegative(), maximum_von_mises_pa: number.nonnegative(),
  allowable_stress_pa: number.positive().nullable(), allowable_source: materialSourceSchema.nullable(),
  safety_factor: number.nonnegative().nullable(),
  reactions: z.array(z.object({ region_id: identifier, force_n: vector3Schema, moment_nm: vector3Schema }).strict()).min(1).max(64),
  force_balance_relative_error: number.nonnegative(), moment_balance_relative_error: number.nonnegative(),
  dynamics_snapshot: z.object({
    run_id: z.string().regex(/^[0-9a-f-]{36}$/), design_version: z.number().int().positive(),
    sample_time_s: number.positive(), target_instance_id: identifier,
    dynamics_input_sha256: z.string().regex(/^[0-9a-f]{64}$/), center_of_mass_m: vector3Schema,
    body_force_n: vector3Schema, body_moment_about_com_nm: vector3Schema,
    connections: z.array(z.object({
      source_type: z.enum(["joint_reaction", "joint_actuator", "spring"]), source_id: identifier,
      region_id: identifier, force_n: vector3Schema, moment_nm: vector3Schema, point_m: vector3Schema,
    }).strict()).max(256), omitted_support_joint_ids: z.array(identifier).max(128),
  }).strict().nullable().optional(),
  field_file: staticFieldFileSchema, diagnostics: z.array(z.string()).max(100),
}).strict().superRefine((result, ctx) => {
  if (result.field_file.maximum_von_mises_pa > result.maximum_von_mises_pa * (1 + 1e-6) + 1e-9
    || result.field_file.maximum_displacement_m > result.maximum_displacement_m * (1 + 1e-6) + 1e-12)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "静力场与结果包络值不一致" });
  if ((result.allowable_stress_pa === null) !== (result.allowable_source === null)
    || (result.allowable_stress_pa === null || result.maximum_von_mises_pa === 0) !== (result.safety_factor === null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "安全系数必须绑定有效设计允许应力来源" });
  if (result.safety_factor !== null && result.allowable_stress_pa !== null
    && Math.abs(result.safety_factor - result.allowable_stress_pa / result.maximum_von_mises_pa) > 1e-8)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "安全系数与材料允许应力/结果应力不一致" });
});
export const staticAnalysisRunSchema = z.object({
  analysis_type: z.literal("static"), run_id: z.string(), project_id: z.string(), user_id: z.string(),
  design_version: z.number().int().positive(), status: z.enum(["running", "completed", "failed", "timed_out", "cancelled"]),
  request: staticAnalysisRequestSchema, input_sha256: z.string().regex(/^[0-9a-f]{64}$/).nullable(),
  material_revisions: z.record(z.string(), z.string()), result: staticAnalysisResultSchema.nullable(),
  error: z.object({ code: z.string(), message: z.string() }).strict().nullable(), stale: z.boolean(),
  created_at: z.string(), updated_at: z.string(),
}).strict().superRefine((run, ctx) => {
  if ((run.status === "completed") !== (run.result !== null)
    || (run.status === "completed") !== (run.input_sha256 !== null)
    || (["failed", "timed_out", "cancelled"].includes(run.status) !== (run.error !== null))
    || (run.result && run.result.design_version !== run.design_version))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "静力分析状态、来源版本与结果不一致" });
});
export type StaticAnalysisRun = z.infer<typeof staticAnalysisRunSchema>;
export const staticAnalysisRunSummarySchema = z.object({
  run_id: z.string(), design_version: z.number().int().positive(),
  status: z.enum(["running", "completed", "failed", "timed_out", "cancelled"]),
  stale: z.boolean(), created_at: z.string(), updated_at: z.string(),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
}).strict();
export type StaticField = {
  instance_id: string;
  design_version: number;
  positions_mm: Float32Array;
  triangle_indices: Uint32Array;
  von_mises_pa: Float32Array;
  minimum_von_mises_pa: number;
  maximum_von_mises_pa: number;
};
export const configSchema = z
  .object({
    model: z.string(),
    base_url: z.string(),
    api_key_configured: z.boolean(),
    mode: z.enum(["local", "openai_compatible"]),
    temperature: number,
  })
  .passthrough();
export const parseProject = (value: unknown) => projectSchema.parse(value);

export const operationSchema = z.object({
  id: z.string(),
  created_at: z.string(),
  actor: z.string(),
  tool: z.string(),
  version: z.number().int(),
  status: z.string(),
  message: z.string(),
});
export type Operation = z.infer<typeof operationSchema>;
