import { z } from "zod";
import { materialSnapshotSchema, processSchema } from "./materials";

const number = z.number().finite().nonnegative();
const name = z.string().refine((value) => [...value].length >= 1 && [...value].length <= 100, "文本长度必须为1至100个字符");
const identifier = name.refine((value) => !/[^A-Za-z0-9_-]/.test(value), "无效标识");
const equal = (actual: number | null, expected: number | null) => expected === null ? actual === null
  : actual !== null && Number.isFinite(expected) && Math.abs(actual - expected) <= Math.abs(expected) * 1e-9;

const bomRowSchema = z.object({
  definition_id: identifier,
  name,
  kind: z.enum(["manufactured", "purchased"]),
  instance_ids: z.array(identifier).min(1).max(10000),
  quantity: z.number().int().positive().max(10000),
  process: processSchema.nullable(),
  material: materialSnapshotSchema.nullable(),
  unit_volume_mm3: z.number().finite().positive().nullable(),
  unit_mass_g: number.nullable(),
  total_mass_g: number.nullable(),
  material_cost: z.object({
    amount: number,
    currency: z.string().length(3).regex(/^[A-Z]{3}$/),
  }).strict().nullable(),
  warnings: z.array(z.string()),
}).strict().superRefine((row, ctx) => {
  const issue = (message: string) => ctx.addIssue({ code: z.ZodIssueCode.custom, message });
  if (row.quantity !== row.instance_ids.length || new Set(row.instance_ids).size !== row.instance_ids.length) issue("BOM 数量必须与不重复的实例列表一致");
  if (row.process !== (row.material?.process ?? null)) issue("BOM 材料与制造工艺不一致");
  if (row.kind === "purchased" && (row.material !== null || row.unit_volume_mm3 !== null)) issue("采购件不能携带制造材料或 CAD 体积");
  const unitMass = row.unit_volume_mm3 !== null && row.material?.density_g_cm3 != null
    ? row.unit_volume_mm3 * row.material.density_g_cm3 / 1000 : null;
  const totalMass = unitMass === null ? null : unitMass * row.quantity;
  if (!equal(row.unit_mass_g, unitMass) || !equal(row.total_mass_g, totalMass)) issue("BOM 质量与体积、密度或数量不一致");
  const price = row.material?.price;
  const cost = price && totalMass !== null ? totalMass / 1000 * price.per_kg : null;
  if (!equal(row.material_cost?.amount ?? null, cost)
    || (row.material_cost !== null && row.material_cost.currency !== price?.currency)) issue("BOM 原料成本与带来源的价格或币种不一致");
});

export const bomSchema = z.object({
  schema_version: z.literal("1.0"),
  project_id: name,
  design_version: z.number().int().positive(),
  rows: z.array(bomRowSchema).max(1000),
  known_mass_g: number,
  total_mass_g: number.nullable(),
  mass_complete: z.boolean(),
  notes: z.array(z.string()),
}).strict().superRefine((bom, ctx) => {
  const issue = (message: string) => ctx.addIssue({ code: z.ZodIssueCode.custom, message });
  if (new Set(bom.rows.map((row) => row.definition_id)).size !== bom.rows.length) issue("BOM 零件定义重复");
  const ids = bom.rows.flatMap((row) => row.instance_ids);
  if (ids.length > 10000 || new Set(ids).size !== ids.length) issue("BOM 实例重复或数量超限");
  const knownMass = bom.rows.reduce((total, row) => total + (row.total_mass_g ?? 0), 0);
  const complete = bom.rows.every((row) => row.total_mass_g !== null);
  if (!equal(bom.known_mass_g, knownMass) || !equal(bom.total_mass_g, complete ? knownMass : null)
    || bom.mass_complete !== complete) issue("BOM 已知质量小计、完整性或总质量不一致");
});

export type Bom = z.infer<typeof bomSchema>;
