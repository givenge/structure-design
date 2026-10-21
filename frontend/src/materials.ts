import { z } from "zod";

const text = (maximum: number) => z.string().refine((value) => {
  const length = [...value].length;
  return length >= 1 && length <= maximum;
}, `文本长度必须为1至${maximum}个字符`);
const number = z.number().finite();
const digest = z.string().length(64).regex(/^[0-9a-f]{64}$/);
const date = z.string().length(10).regex(/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/).refine((value) => {
  const parsed = new Date(`${value}T00:00:00.000Z`);
  return Number.isFinite(parsed.getTime()) && parsed.getUTCFullYear() >= 1
    && parsed.toISOString().slice(0, 10) === value;
}, "日期必须是真实的 ISO 日历日期");
const sourceUrl = z.string().refine((value) => {
  if ([...value].length > 2000 || /[\s\u0085\u0000-\u001f\u007f\\]/u.test(value) || !/^https?:\/\/[^/?#]/i.test(value)) return false;
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) && Boolean(url.hostname) && !url.username && !url.password;
  } catch {
    return false;
  }
}, "材料来源必须是无凭据的 HTTP(S) URL");

export const processSchema = z.enum(["injection_molding", "cnc", "sheet_metal", "fdm"]);
export const sheetMetalBendDataSchema = z.object({
  material_grade: text(100),
  thickness_mm: number.positive(),
  inside_radius_mm: number.positive(),
  k_factor: number.positive().lt(1),
  source_title: text(300),
  source_revision: text(100),
  source_url: sourceUrl,
  retrieved_on: date,
}).strict();
export const materialSourceSchema = z.object({
  kind: z.enum(["manufacturer", "reference", "user"]),
  title: text(300),
  publisher: text(100),
  revision: text(100),
  retrieved_on: date.nullable().default(null),
  url: sourceUrl.nullable().default(null),
  sha256: digest.nullable().default(null),
}).strict().superRefine((source, ctx) => {
  if (["manufacturer", "reference"].includes(source.kind) && (!source.url || !source.sha256 || !source.retrieved_on))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "公开材料资料需要来源 URL、获取日期和文档摘要" });
});
export const materialPriceSchema = z.object({
  per_kg: number.min(0).max(1e9),
  currency: z.string().length(3).regex(/^[A-Z]{3}$/),
  as_of: date,
  source: materialSourceSchema,
}).strict();
export const materialSnapshotSchema = z.object({
  material_id: text(100).refine((value) => !/[^A-Za-z0-9_-]/.test(value), "无效材料标识"),
  revision: text(100),
  family: text(100),
  grade: text(100),
  condition: text(300),
  process: processSchema,
  data_scope: z.enum(["bulk", "printed", "unspecified"]).default("unspecified"),
  density_g_cm3: number.positive().max(30).nullable().default(null),
  young_modulus_mpa: number.positive().max(1e6).nullable().default(null),
  poisson_ratio: number.gt(-1).lt(0.5).nullable().default(null),
  allowable_stress_mpa: number.positive().max(1e6).nullable().default(null),
  allowable_source: materialSourceSchema.nullable().default(null),
  source: materialSourceSchema,
  test_conditions: text(2000).default("未提供"),
  notes: z.array(z.string()).max(30).default([]),
  price: materialPriceSchema.nullable().default(null),
}).strict().superRefine((material, ctx) => {
  if ((material.allowable_stress_mpa === null) !== (material.allowable_source === null))
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "设计强度允许值需要独立来源" });
  if (material.data_scope === "printed" && material.process !== "fdm")
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "打印材料数据仅适用于 FDM" });
});
export const manufacturingSettingsSchema = z.object({
  process: processSchema,
  material: materialSnapshotSchema,
  sheet_metal_bend_data: sheetMetalBendDataSchema.nullable().default(null),
}).strict().superRefine((settings, ctx) => {
  if (settings.process !== settings.material.process)
    ctx.addIssue({ code: z.ZodIssueCode.custom, message: "材料资料不适用于该制造工艺" });
  if (settings.process !== "sheet_metal" && settings.sheet_metal_bend_data !== null)
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["sheet_metal_bend_data"], message: "折弯资料仅适用于钣金" });
  if (settings.sheet_metal_bend_data && settings.sheet_metal_bend_data.material_grade.trim().toLowerCase()
    !== settings.material.grade.trim().toLowerCase())
    ctx.addIssue({ code: z.ZodIssueCode.custom, path: ["sheet_metal_bend_data", "material_grade"], message: "折弯来源牌号必须匹配钣金材料" });
});
export const materialCatalogSchema = z.array(materialSnapshotSchema).refine(
  (materials) => new Set(materials.map((material) => material.material_id)).size === materials.length,
  "材料目录标识重复",
);
export const processCatalogSchema = z.array(z.object({
  process: processSchema,
  name: z.string(),
  scope: z.string(),
  cad_support: z.enum(["enclosure_template_only", "cnc_3axis_milling_drilling", "sheet_metal_bend_dxf", "fdm_print_checks"]),
}).strict());

export type Process = z.infer<typeof processSchema>;
export type MaterialSource = z.infer<typeof materialSourceSchema>;
export type MaterialPrice = z.infer<typeof materialPriceSchema>;
export type MaterialSnapshot = z.infer<typeof materialSnapshotSchema>;
export type ManufacturingSettings = z.infer<typeof manufacturingSettingsSchema>;
export type SheetMetalBendData = z.infer<typeof sheetMetalBendDataSchema>;
export type ProcessCatalogEntry = z.infer<typeof processCatalogSchema>[number];
