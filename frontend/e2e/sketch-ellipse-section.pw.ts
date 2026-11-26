import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, sketchPreviewSchema, sketchSchema, type BrepReference, type Project } from "../src/schema";

const RADIUS = 8;
const HEIGHT = 16;
const TILT = 20;

// Independent world-to-UV reference for a +20 degree rotation about X through the cylinder midplane.
function ellipseReference(tiltDegrees: number, height: number) {
  const radians = tiltDegrees * Math.PI / 180;
  return {
    frame: { origin_mm: [0, 0, height / 2], x_dir: [1, 0, 0], normal: [0, -Math.sin(radians), Math.cos(radians)] },
    entity: { center: [0, 0] as [number, number], major_radius: RADIUS / Math.cos(radians), minor_radius: RADIUS, rotation_degrees: 90 },
  };
}

async function pickCylinderFace(page: Page, project: Project, reference: BrepReference) {
  await page.getByRole("button", { name: "前", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first();
  await expect(canvas).toBeVisible();
  const rect = (await canvas.boundingBox())!, geometry = project.geometry!;
  const part = geometry.parts.find((item) => item.topology_refs.some((ref) => ref.reference_id === reference.reference_id))!;
  const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
  const centers = part.mesh.triangle_reference_indices.flatMap((index, triangle) => {
    if (index !== referenceIndex) return [];
    const vertices = part.mesh.triangles.slice(triangle * 3, triangle * 3 + 3)
      .map((vertex) => new THREE.Vector3(...part.mesh.vertices.slice(vertex * 3, vertex * 3 + 3)));
    return [vertices.reduce((sum, point) => sum.add(point), new THREE.Vector3()).divideScalar(3)];
  }).sort((a, b) => a.y - b.y);
  expect(centers.length).toBeGreaterThan(0);
  const bounds = geometry.bounding_box, center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
  camera.up.set(0, 0, 1);
  camera.position.copy(center).add(new THREE.Vector3(0, -1, 0.001).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  const point = centers[0].project(camera);
  await page.mouse.click(rect.x + (point.x + 1) * rect.width / 2, rect.y + (1 - point.y) * rect.height / 2);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
  await expect(page.locator(".topology-selection-panel")).toContainText("面 · CYLINDER");
}

test("typed ellipse Section keeps its native source through UI, save, consumer and STEP", async ({ page }) => {
  page.setDefaultTimeout(30_000); page.on("dialog", (dialog) => dialog.accept());
  await page.route(/^https:\/\/fonts\.(?:googleapis|gstatic)\.com\//, (route) => route.abort());
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录", exact: true }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 typed Ellipse 交线");
  await page.getByLabel("起始项目").selectOption("blank");
  const projectWait = page.waitForResponse((response) => response.url().endsWith("/api/v1/projects") && response.request().method() === "POST");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  const projectResponse = await projectWait; expect(projectResponse.status(), await projectResponse.text()).toBe(200);
  const projectId = parseProject(await projectResponse.json()).id;
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed: ${response.status}`); return response.json();
  }, projectId));
  const change = async (changes: unknown[], version?: number) => {
    const expected = version ?? (await read()).current_version;
    return page.evaluate(async ({ id, expected, changes }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "apply_design_changes", expected_version: expected, arguments: { idempotency_key: crypto.randomUUID(), changes } }) });
      return { status: response.status, body: await response.json() };
    }, { id: projectId, expected, changes });
  };
  const save = async () => {
    const version = (await read()).current_version;
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version + 1);
  };
  const now = new Date().toISOString();
  const source = sketchSchema.parse({ sketch_id: "ellipse-section-source", name: "圆柱根截面", plane: "XY", origin: [0, 0, 0],
    entities: [{ entity_id: "source_curve", type: "circle", center: [0, 0], radius: RADIUS, construction: false }],
    constraints: [{ constraint_id: "fixed_source_curve", kind: "fixed", entity_ids: ["source_curve"], value: null, positions: null, driving: true }],
    created_at: now, modified_at: now });
  const seeded = await change([{ tool: "create_sketch", arguments: { sketch: source } }, { tool: "create_feature", arguments: { feature: {
    feature_id: "ellipse-section-root", name: "椭圆交线根体", type: "extrude", depends_on: [],
    parameters: { sketch_id: source.sketch_id, length: HEIGHT, reverse: false } } } }]);
  expect(seeded.status, JSON.stringify(seeded.body)).toBe(200);
  const initial = await read(), native = initial.part_definitions.find((definition) => definition.source_feature_ids.includes("ellipse-section-root"))!;
  const datum = await change([{ tool: "create_datum", arguments: { definition_id: native.definition_id,
    datum: { datum_id: "ellipse-section-plane", name: "斜切基准", kind: "plane",
      pose: { translation_mm: [0, 0, HEIGHT / 2], rotation_xyzw: [Math.sin(TILT * Math.PI / 360), 0, 0, Math.cos(TILT * Math.PI / 360)] } } } }]);
  expect(datum.status, JSON.stringify(datum.body)).toBe(200); await page.reload();
  const prepared = await read(), part = prepared.geometry!.parts.find((item) => item.feature_ids.includes("ellipse-section-root"))!;
  const face = part.topology_refs.find((reference) => reference.kind === "face" && reference.geometry_type === "CYLINDER"
    && reference.source_status === "unique" && reference.source_keys?.length === 1 && reference.selectable)!;
  expect(face).toBeDefined(); await pickCylinderFace(page, prepared, face);
  const solveWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "preview_sketch" && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
  await page.getByRole("button", { name: /^草图/ }).click(); const opened = await solveWait; expect(opened.status(), await opened.text()).toBe(200);
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await dialog.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("椭圆交线驱动轮廓");
  await page.getByLabel("草图局部基准面", { exact: true }).selectOption(`${native.definition_id}|ellipse-section-plane`);
  await expect(page.getByRole("button", { name: "椭圆交线", exact: true })).toBeEnabled();
  const proposalWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.section);
  await page.getByRole("button", { name: "椭圆交线", exact: true }).click();
  const proposalResponse = await proposalWait; expect(proposalResponse.status(), await proposalResponse.text()).toBe(200);
  const proposalInput = proposalResponse.request().postDataJSON(), proposalBody = await proposalResponse.json();
  const proposal = sketchPreviewSchema.parse(proposalBody.result);
  expect(proposalInput.arguments.section).toMatchObject({ curve_type: "ellipse", part_id: prepared.instances[0].instance_id,
    reference_id: face.reference_id, design_version: prepared.current_version });
  expect(proposalInput.arguments).not.toHaveProperty("projection");
  expect(proposal.report).toMatchObject({ status: "fully_constrained", entity_count: 1, constraint_count: 1, degrees_of_freedom: 0 });
  expect(proposal.entities[0]).toMatchObject({ type: "ellipse", construction: true });
  const entity = proposal.entities[0];
  if (entity.type !== "ellipse") throw new Error("Expected native ELLIPSE");
  const reference = ellipseReference(TILT, HEIGHT);
  for (const key of ["center", "major_radius", "minor_radius", "rotation_degrees"] as const) {
    const actual = entity[key], expectedValue = reference.entity[key];
    if (key === "center") (actual as number[]).forEach((value, axis) => expect(value).toBeCloseTo(expectedValue[axis], 7));
    else expect(actual).toBeCloseTo(expectedValue, 7);
  }
  for (const key of ["origin_mm", "x_dir", "normal"] as const)
    reference.frame[key].forEach((value, axis) => expect(proposal.report.plane_frame![key][axis]).toBeCloseTo(value, 9));
  const audit = structuredClone(proposal.sketch!.constraints[0].section_source!);
  expect(audit).toMatchObject({ curve_type: "ellipse", definition_id: native.definition_id, source_feature_id: "ellipse-section-root",
    source_face_key: face.source_keys![0], reference_id: face.reference_id, fingerprint: face.fingerprint,
    design_version: prepared.current_version, topology_origin: null, endpoint_source_keys: [] });
  expect(audit.component_source_key).not.toBe(audit.source_face_key);
  await writeFile(test.info().outputPath("ellipse-first-proposal.json"), JSON.stringify({ input: proposalInput,
    response: proposalBody, preview: proposal }, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  const canvas = page.getByRole("application", { name: "草图画布" }), toolbar = page.getByRole("toolbar", { name: "草图绘图工具" });
  await toolbar.getByRole("button", { name: "选择 / 拖动", exact: true }).click();
  await canvas.getByRole("button", { name: "草图实体 1 椭圆", exact: true }).focus();
  await canvas.getByRole("button", { name: "草图实体 1 椭圆", exact: true }).press("Enter");
  for (const label of ["椭圆 1 长半轴", "椭圆 1 短半轴", "椭圆 1 旋转角"])
    await expect(page.getByLabel(label, { exact: true })).toBeDisabled();
  for (const name of ["修剪", "延伸", "镜像", "偏移", "倒角", "圆角", "线性阵列", "圆周阵列", "矩形阵列"])
    await expect(toolbar.getByRole("button", { name, exact: true })).toBeDisabled();
  await expect(canvas.locator(".sketch-handle")).toHaveCount(0);
  const construction = page.getByLabel("椭圆 1 构造几何", { exact: true });
  await construction.uncheck(); await construction.check();
  await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath("ellipse-section-locked.png") });
  // CAD does not yet accept a construction ellipse as an extrude profile; add an ordinary closed circle before saving.
  await toolbar.getByRole("button", { name: "画圆", exact: true }).click();
  const pointAt = async (u: number, v: number) => {
    await canvas.scrollIntoViewIfNeeded(); const box = (await canvas.boundingBox())!;
    const scale = Number(await canvas.getAttribute("data-scale")), cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    return { x: box.x + box.width / 2 + (u - cx) * scale, y: box.y + box.height / 2 - (v - cy) * scale };
  };
  for (const [u, v] of [[0, 0], [2, 0]]) { const point = await pointAt(u, v); await page.mouse.click(point.x, point.y); }
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(2);
  await expect(page.getByLabel("圆 2 构造几何", { exact: true })).not.toBeChecked();
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  await save();
  const target = (await read()).sketches.find((item) => item.name === "椭圆交线驱动轮廓")!;
  expect(target.constraints[0].section_source).toEqual(audit);
  expect(target.entities.filter((entity) => entity.type === "ellipse")).toHaveLength(1);
  expect(target.entities.filter((entity) => entity.type === "circle")).toHaveLength(1);
  await page.reload();
  await page.getByRole("button", { name: /^草图/ }).click();
  await page.getByLabel("选择草图", { exact: true }).selectOption(target.sketch_id);
  await page.getByRole("dialog", { name: "参数化草图", exact: true }).getByLabel("关闭", { exact: true }).click();
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
  const featureDialog = page.getByRole("dialog", { name: "添加参数化特征", exact: true });
  await featureDialog.locator("label").filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption(`body:${native.definition_id}`);
  await page.getByLabel("轮廓来源").selectOption({ label: target.name });
  await page.getByLabel("特征名称").fill("椭圆交线消费者"); await page.getByLabel("拉伸/切除长度").fill("2");
  await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save();
  const before = await read();
  expect(before.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(before.features.find((feature) => feature.name === "椭圆交线消费者")!.depends_on).toContain("ellipse-section-root");
  const exported = async (label: string, filename: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download");
    await page.getByRole("button", { name: label, exact: true }).click();
    const download = await wait;
    const bytes = await readFile((await download.path())!);
    await writeFile(test.info().outputPath(filename), bytes);
    return bytes;
  };
  const beforeStep = await exported("STEP 精确实体", "ellipse-before.step");
  expect(beforeStep.subarray(0, 12).toString()).toContain("ISO-10303-21");
  await page.reload();
  const reopened = await read(), reopenedTarget = reopened.sketches.find((item) => item.sketch_id === target.sketch_id)!;
  expect(reopenedTarget.constraints[0].section_source).toEqual(audit);
  await page.getByRole("button", { name: /^草图/ }).click();
  await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  const targetWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === target.sketch_id);
  await page.getByLabel("选择草图", { exact: true }).selectOption(target.sketch_id);
  const targetResponse = await targetWait; expect(targetResponse.status(), await targetResponse.text()).toBe(200);
  const rebuilt = sketchPreviewSchema.parse((await targetResponse.json()).result);
  // The section ellipse stays locked; the ordinary profile circle intentionally retains its 3 DOF.
  expect(rebuilt.report).toMatchObject({ status: "underconstrained", degrees_of_freedom: 3 });
  expect(rebuilt.sketch!.constraints[0].section_source).toEqual(audit);
  expect(rebuilt.entities[0]).toEqual(entity);
  await writeFile(test.info().outputPath("ellipse-rebuilt-preview.json"), JSON.stringify(rebuilt, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await dialog.getByLabel("关闭", { exact: true }).click();
  const document = JSON.parse((await exported("完整项目 JSON", "ellipse-current.json")).toString());
  expect(document.project.sketches.find((item: { sketch_id: string }) => item.sketch_id === target.sketch_id).constraints[0].section_source).toEqual(audit);
  await page.locator(".app-header").getByRole("button", { name: "导入 JSON", exact: true }).click();
  const importDialog = page.getByRole("dialog", { name: "导入 JSON 项目", exact: true });
  await importDialog.getByLabel("项目 JSON 文件", { exact: true }).setInputFiles({ name: "ellipse.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(document)) });
  const importWait = page.waitForResponse((response) => response.url().endsWith("/projects/imports/json"));
  await importDialog.getByRole("button", { name: "从 JSON 新建项目", exact: true }).click();
  const importedResponse = await importWait; expect(importedResponse.status(), await importedResponse.text()).toBe(200);
  const imported = parseProject(await importedResponse.json());
  expect(imported.sketches.find((item) => item.sketch_id === target.sketch_id)!.constraints[0].section_source)
    .toEqual({ ...audit, topology_origin: { project_id: projectId, design_version: reopened.current_version } });
  expect(imported.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  await writeFile(test.info().outputPath("ellipse-projects.json"), JSON.stringify({ initial, prepared, before, reopened, imported }, null, 2));
});
