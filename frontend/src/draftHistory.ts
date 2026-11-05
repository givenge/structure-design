import { z } from "zod";

export const stagedTools = new Set([
  "update_design_spec", "update_design_brief", "create_sketch", "update_sketch", "delete_sketch", "create_feature",
  "update_feature_parameters", "delete_feature", "recompute_model", "create_part_instance",
  "update_part_instance_pose", "delete_part_instance", "update_part_manufacturing", "set_parameter_locks",
  "create_datum", "update_datum", "delete_datum", "create_joint", "update_joint", "delete_joint",
  "create_mate", "update_mate", "delete_mate", "add_drawing_annotation", "delete_drawing_annotation",
]);
export const pendingChangeSchema = z.object({
  tool: z.string().refine((value) => stagedTools.has(value)),
  arguments: z.record(z.string(), z.json()),
  label: z.string().max(500),
}).strict();
export type PendingChange = z.infer<typeof pendingChangeSchema>;
const changes = z.array(pendingChangeSchema).max(50);
const draftSchema = z.object({
  format: z.literal(1),
  userId: z.string().min(1).max(100), projectId: z.string().min(1).max(100),
  baseVersion: z.number().int().positive(), retryKey: z.string().uuid(),
  revision: z.string().uuid(), changes,
  undo: z.array(changes).max(50), redo: z.array(changes).max(50),
}).strict();
export type SavedDraft = z.infer<typeof draftSchema>;
const maximumCharacters = 2_000_000;
const key = (userId: string, projectId: string) => `structure-design-draft:1:${encodeURIComponent(userId)}:${encodeURIComponent(projectId)}`;
const storage = () => {
  if (typeof localStorage === "undefined") throw new Error("当前浏览器无法保存本机草稿");
  return localStorage;
};

export function readDraft(userId: string, projectId: string): SavedDraft | null {
  let raw: string | null;
  try { raw = storage().getItem(key(userId, projectId)); }
  catch { throw new Error("当前浏览器无法读取本机草稿"); }
  if (raw === null) return null;
  if (raw.length > maximumCharacters) throw new Error("本机草稿超过读取上限，未加载");
  let json: unknown;
  try { json = JSON.parse(raw); }
  catch { throw new Error("本机草稿格式无效，未加载"); }
  const parsed = draftSchema.safeParse(json);
  if (!parsed.success || parsed.data.userId !== userId || parsed.data.projectId !== projectId)
    throw new Error("本机草稿格式或账户/项目绑定无效，未加载");
  return parsed.data;
}

export function writeDraft(draft: Omit<SavedDraft, "format" | "revision">, expectedRevision: string | null): string {
  // shortcut: localStorage comparison is not atomic across tabs; use transactional storage if concurrent draft editing is required.
  const previous = readDraft(draft.userId, draft.projectId);
  if ((previous?.revision ?? null) !== expectedRevision)
    throw new Error("另一窗口已更改本机草稿，本窗口修改仅保留在内存，请先保存项目版本");
  const revision = crypto.randomUUID();
  const serialized = JSON.stringify(draftSchema.parse({ ...draft, format: 1, revision }));
  if (serialized.length > maximumCharacters) throw new Error("草稿历史超过本机存储上限，本次修改仅保留在内存，请保存项目版本");
  try { storage().setItem(key(draft.userId, draft.projectId), serialized); }
  catch { throw new Error("本机草稿写入失败，存储可能已满或不可用；修改仅保留在内存，请保存项目版本"); }
  return revision;
}

export function removeDraft(userId: string, projectId: string, expectedRevision: string | null): void {
  const previous = readDraft(userId, projectId);
  if (previous && previous.revision !== expectedRevision)
    throw new Error("另一窗口的较新草稿已保留，未从本机删除");
  try { storage().removeItem(key(userId, projectId)); }
  catch { throw new Error("本机草稿未能删除，请在浏览器恢复存储权限后再次处理"); }
}
