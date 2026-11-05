import { z } from "zod";
import { materialCatalogSchema, processCatalogSchema, type MaterialSnapshot, type ProcessCatalogEntry } from "./materials";
import type { Bom } from "./bom";
import { staticAnalysisRunSchema, sketchSchema, sketchPreviewSchema, referenceDimensionsMatch, toolResponseSchema,
  type StaticField, type Sketch, type SketchPreview } from "./schema";
const base = "/api/v1";
let token: string | null | undefined;
export class ServiceUnavailableError extends Error {}
export class AuthenticationError extends Error {}
export class VersionConflictError extends Error {}
export function setSessionToken(value: string | null) {
  token = value;
  if (typeof sessionStorage !== "undefined") {
    if (value) sessionStorage.setItem("structure-design-session", value);
    else sessionStorage.removeItem("structure-design-session");
  }
}
function sessionToken() {
  if (token === undefined)
    token = typeof sessionStorage === "undefined"
      ? null
      : sessionStorage.getItem("structure-design-session");
  return token || undefined;
}
export async function request(
  path: string,
  init: RequestInit = {},
  _retriedSession = false,
): Promise<unknown> {
  const headers = new Headers(init.headers);
  const activeToken = sessionToken();
  if (activeToken) headers.set("X-Session-Token", activeToken);
  if (typeof init.body === "string" && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, { ...init, headers });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ServiceUnavailableError(
      "设计服务未连接。请启动 FastAPI 服务后重试。",
    );
  }
  if (!response.ok) {
    if ([502, 503, 504].includes(response.status))
      throw new ServiceUnavailableError(
        "设计服务暂时不可用，请检查 FastAPI 进程后重新加载。",
      );
    const payload: unknown = await response.json().catch(() => ({}));
    const parsed = z
      .object({
        detail: z.union([
          z.string(),
          z
            .object({
              code: z.string().optional(),
              message: z.string().optional(),
              diagnostics: z.array(z.string()).optional(),
            })
            .passthrough(),
          z.array(z.unknown()),
        ]),
      })
      .safeParse(payload);
    const detail = parsed.success ? parsed.data.detail : "";
    if (response.status === 409 && typeof detail !== "string"
      && !Array.isArray(detail) && detail.code === "version_conflict")
      throw new VersionConflictError("版本已在其他操作中更新。请重新加载项目后再修改。");
    if (response.status === 401) setSessionToken(null);
    if (response.status === 401)
      throw new AuthenticationError(
        typeof detail === "string" && detail.trim()
          ? detail
          : typeof detail !== "string" && !Array.isArray(detail) && detail.message
            ? detail.message
            : "会话已失效，请重新登录",
      );
    throw new Error(
      typeof detail === "string" && detail.trim()
        ? detail
        : typeof detail !== "string" && !Array.isArray(detail) && detail.message
          ? [detail.message, ...(detail.diagnostics ?? [])].join("\n")
          : `请求失败 (${response.status})：参数或几何校验未通过`,
    );
  }
  return response.json();
}
export async function authStatus() {
  return z.object({ setup_required: z.boolean() }).parse(await request("/auth/status"));
}
export async function currentUser() {
  if (!sessionToken()) return null;
  try {
    return z.object({ id: z.string(), username: z.string(), is_admin: z.boolean(), created_at: z.string() })
      .parse(await request("/auth/me"));
  } catch (error) {
    if (error instanceof AuthenticationError) return null;
    throw error;
  }
}
export async function authenticate(username: string, password: string, setup: boolean) {
  const result = z.object({
    token: z.string(),
    user: z.object({ id: z.string(), username: z.string(), is_admin: z.boolean(), created_at: z.string() }),
  }).parse(await request(setup ? "/auth/setup" : "/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  }));
  setSessionToken(result.token);
  return result.user;
}
export async function logout() {
  try {
    await request("/auth/logout", { method: "POST" });
  } finally {
    setSessionToken(null);
  }
}
export async function loadMaterialCatalog(): Promise<MaterialSnapshot[]> {
  return materialCatalogSchema.parse(await request("/catalog/materials"));
}
export async function loadProcessCatalog(): Promise<ProcessCatalogEntry[]> {
  return processCatalogSchema.parse(await request("/catalog/processes"));
}
export async function loadBom(projectId: string, version: number): Promise<Bom> {
  if (!Number.isInteger(version) || version < 1) throw new Error("设计版本必须是正整数");
  const { bomSchema } = await import("./bom");
  const bom = bomSchema.parse(await request(`/projects/${encodeURIComponent(projectId)}/bom?version=${version}`));
  if (bom.project_id !== projectId || bom.design_version !== version) throw new Error("返回的 BOM 与请求的项目或版本不同");
  return bom;
}
export async function previewSketch(projectId: string, expectedVersion: number, sketch: Sketch, signal?: AbortSignal): Promise<SketchPreview> {
  if (!Number.isInteger(expectedVersion) || expectedVersion < 1) throw new Error("设计版本必须是正整数");
  const source = sketchSchema.parse(sketch);
  const response = toolResponseSchema.parse(await request(`/projects/${encodeURIComponent(projectId)}/tools`, {
    method: "POST", signal,
    body: JSON.stringify({ tool: "preview_sketch", expected_version: expectedVersion, arguments: { sketch: source } }),
  }));
  const preview = sketchPreviewSchema.parse(response.result), report = preview.report;
  if (response.project.id !== projectId || response.project.current_version !== expectedVersion
    || preview.source_version !== expectedVersion)
    throw new VersionConflictError("草图预览与请求的项目或版本不同，请重新求解");
  if (report.sketch_id !== source.sketch_id || report.plane !== source.plane
    || report.origin.some((value, axis) => value !== source.origin[axis])
    || report.datum_definition_id !== source.datum_definition_id || report.datum_id !== source.datum_id
    || report.entity_count !== source.entities.length || report.constraint_count !== source.constraints.length)
    throw new Error("草图预览报告与请求的草图不同");
  if (!referenceDimensionsMatch(source, report)) throw new Error("参考尺寸实测报告与请求的草图不同");
  if (["contradictory", "invalid_geometry"].includes(report.status)) {
    if (preview.entities.length) throw new Error("失败的草图预览不能包含求解实体");
  } else {
    const entities = new Map(source.entities.map((entity) => [entity.entity_id, entity]));
    if (preview.entities.length !== source.entities.length || preview.entities.some((entity) => {
      const original = entities.get(entity.entity_id);
      return !original || original.type !== entity.type || original.construction !== entity.construction;
    })) throw new Error("草图预览实体与请求的草图不同");
    sketchSchema.parse({ ...source, entities: preview.entities });
  }
  return preview;
}
export async function download(
  projectId: string,
  version: number,
  format: string,
  partInstanceId?: string,
  toleranceMm?: number,
): Promise<string | null> {
  const query = new URLSearchParams({ version: String(version) });
  if (format === "pdf" && toleranceMm !== undefined)
    query.set("tolerance_mm", String(toleranceMm));
  const path = ["part-fdm-stl", "part-cnc-step", "part-sheet-dxf"].includes(format)
    ? partInstanceId
      ? `/projects/${encodeURIComponent(projectId)}/parts/${encodeURIComponent(partInstanceId)}/export/${
        format === "part-cnc-step" ? "cnc-step" : format === "part-sheet-dxf" ? "sheet-dxf" : "fdm-stl"}?${query}`
      : null
    : `/projects/${encodeURIComponent(projectId)}/export/${encodeURIComponent(format)}?${query}`;
  if (!path) throw new Error("零件导出需要零件实例标识");
  const response = await fetch(`${base}${path}`, {
    headers: sessionToken() ? { "X-Session-Token": sessionToken()! } : {},
  });
  if (response.status === 401) {
    setSessionToken(null);
    throw new AuthenticationError("会话已失效，请重新登录");
  }
  if (!response.ok)
    throw new Error(`导出失败 (${response.status})，请检查当前几何状态`);
  const drawingSha256 = format === "pdf" ? response.headers.get("X-Drawing-Content-SHA256") : null;
  if (format === "pdf" && !/^[0-9a-f]{64}$/.test(drawingSha256 ?? ""))
    throw new Error("PDF 缺少可用于审签的内容摘要");
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = ["part-fdm-stl", "part-cnc-step", "part-sheet-dxf"].includes(format)
    ? `${partInstanceId}-v${version}.${format === "part-cnc-step" ? "step" : format === "part-sheet-dxf" ? "dxf" : "stl"}`
    : `design-v${version}.${format === "bom" ? "csv" : format}`;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return drawingSha256;
}

export async function loadStaticField(projectId: string, runId: string): Promise<StaticField> {
  const response = await fetch(`${base}/projects/${encodeURIComponent(projectId)}/analyses/static/${encodeURIComponent(runId)}/field`, {
    headers: sessionToken() ? { "X-Session-Token": sessionToken()! } : {},
  });
  if (response.status === 401) {
    setSessionToken(null);
    throw new AuthenticationError("会话已失效，请重新登录");
  }
  if (!response.ok) throw new Error(`静力场读取失败 (${response.status})`);
  const buffer = await response.arrayBuffer();
  if (buffer.byteLength < 12 || buffer.byteLength > 50 * 1024 * 1024)
    throw new Error("静力场文件大小无效");
  const view = new DataView(buffer);
  if (String.fromCharCode(...new Uint8Array(buffer, 0, 4)) !== "SDF1")
    throw new Error("静力场文件标识无效");
  const vertices = view.getUint32(4, true), triangleCount = view.getUint32(8, true);
  if (vertices < 4 || vertices > 1_000_000 || triangleCount < 1 || triangleCount > 2_000_000
    || 12 + vertices * 28 + triangleCount * 12 !== buffer.byteLength)
    throw new Error("静力场网格计数无效");
  const positions = new Float32Array(vertices * 3), stresses = new Float32Array(vertices),
    triangles = new Uint32Array(triangleCount * 3);
  let offset = 12;
  for (let i = 0; i < positions.length; i++) {
    const value = view.getFloat32(offset, true) * 1000;
    if (!Number.isFinite(value)) throw new Error("静力场包含非有限坐标");
    positions[i] = value;
    offset += 4;
  }
  offset += vertices * 12;
  for (let i = 0; i < stresses.length; i++) {
    const value = view.getFloat32(offset, true);
    if (!Number.isFinite(value) || value < 0) throw new Error("静力场应力包含无效值");
    stresses[i] = value;
    offset += 4;
  }
  for (let i = 0; i < triangles.length; i++) {
    const index = view.getUint32(offset, true);
    if (index >= vertices) throw new Error("静力场三角索引无效");
    triangles[i] = index;
    offset += 4;
  }
  const run = await request(`/projects/${encodeURIComponent(projectId)}/analyses/static/${encodeURIComponent(runId)}`);
  const parsed = staticAnalysisRunSchema.parse(run);
  if (parsed.status !== "completed" || parsed.result === null)
    throw new Error("静力分析尚未完成");
  return { instance_id: parsed.result.instance_id, design_version: parsed.design_version,
    positions_mm: positions, triangle_indices: triangles, von_mises_pa: stresses,
    minimum_von_mises_pa: parsed.result.field_file.minimum_von_mises_pa,
    maximum_von_mises_pa: parsed.result.field_file.maximum_von_mises_pa };
}

export function importStep(
  filename: string,
  file: Blob,
  unit: string,
  project?: { id: string; current_version: number },
) {
  const query = new URLSearchParams({ filename, unit });
  const path = project
    ? `/projects/${encodeURIComponent(project.id)}/imports/step?expected_version=${project.current_version}&${query}`
    : `/projects/imports/step?${query}`;
  return request(path, { method: "POST", body: file, headers: { "Content-Type": "application/step" } });
}

export async function importJson(file: Blob) {
  if (!file.size) throw new Error("JSON 文件不能为空");
  if (file.size > 150 * 1024 * 1024) throw new Error("JSON 文件不能超过 150 MiB");
  return request("/projects/imports/json", {
    method: "POST", body: file, headers: { "Content-Type": "application/json" },
  });
}
