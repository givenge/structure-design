import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, sketchSchema, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

async function pickEdge(page: Page, project: Project, reference: BrepReference) {
  await page.getByRole("button", { name: "顶", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(); await expect(canvas).toBeVisible();
  const rect = (await canvas.boundingBox())!, geometry = project.geometry!;
  const part = geometry.parts.find((item) => item.topology_refs.some((ref) => ref.reference_id === reference.reference_id))!;
  const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
  const segment = part.mesh.edge_reference_indices.findIndex((index) => index === referenceIndex);
  expect(segment).toBeGreaterThanOrEqual(0);
  const endpoints = part.mesh.edge_segments.slice(segment * 6, segment * 6 + 6), bounds = geometry.bounding_box;
  const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(0.001, -0.001, 1).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  const midpoint = endpoints.slice(0, 3).map((value, axis) => (value + endpoints[axis + 3]) / 2);
  const point = new THREE.Vector3(...midpoint).project(camera);
  await page.mouse.click(rect.x + (point.x + 1) * rect.width / 2, rect.y + (1 - point.y) * rect.height / 2);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
  await expect(page.locator(".topology-selection-panel")).toContainText("边 · LINE");
}

test("finite model line projection preserves audit, locks edits and drives a rebuilt STEP consumer", async ({ page }) => {
  page.setDefaultTimeout(30_000);
  page.on("dialog", (dialog) => dialog.accept());
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录", exact: true }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 模型直线关联投影");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  const projectId = await page.getByLabel("切换项目").inputValue();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed: ${response.status}`); return response.json();
  }, projectId));
  const change = async (changes: unknown[], version?: number) => {
    const expected = version ?? (await read()).current_version;
    return page.evaluate(async ({ id, expected, changes }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "apply_design_changes", expected_version: expected,
          arguments: { idempotency_key: crypto.randomUUID(), changes } }) });
      return { status: response.status, body: await response.json() };
    }, { id: projectId, expected, changes });
  };
  const now = new Date().toISOString(), corners = [[0, 0], [20, 0], [20, 10], [0, 10]];
  const source = sketchSchema.parse({ sketch_id: "projection-source", name: "模型来源截面", plane: "XY", origin: [0, 0, 0],
    entities: corners.map((start, index) => ({ entity_id: `source_${index}`, type: "line", start, end: corners[(index + 1) % 4], construction: false })),
    constraints: corners.map((_, index) => ({ constraint_id: `fixed_${index}`, kind: "fixed", entity_ids: [`source_${index}`], value: null, positions: null, driving: true })),
    created_at: now, modified_at: now });
  const seeded = await change([{ tool: "create_sketch", arguments: { sketch: source } }, { tool: "create_feature", arguments: { feature: {
    feature_id: "projection-root", name: "投影来源根体", type: "extrude", depends_on: [], parameters: { sketch_id: source.sketch_id, length: 4, reverse: false } } } }]);
  expect(seeded.status, JSON.stringify(seeded.body)).toBe(200);
  const native = (await read()).part_definitions.find((definition) => definition.source_feature_ids.includes("projection-root"))!;
  const datum = await change([{ tool: "create_datum", arguments: { definition_id: native.definition_id,
    datum: { datum_id: "projection-plane", name: "投影平面", kind: "plane", pose: { translation_mm: [0, 0, 4], rotation_xyzw: [0, 0, 0, 1] } } } }]);
  expect(datum.status, JSON.stringify(datum.body)).toBe(200); await page.reload();
  const initial = await read(), initialVersion = initial.current_version;
  const part = initial.geometry!.parts.find((item) => item.feature_ids.includes("projection-root"))!;
  const edge = part.topology_refs.find((reference) => reference.kind === "edge" && reference.geometry_type === "LINE"
    && reference.source_status === "unique" && reference.derived_points.length === 2
    && reference.derived_points.every((point) => point.source_status === "unique" && Math.abs(point.point_mm[1]) < 1e-6 && Math.abs(point.point_mm[2] - 4) < 1e-6))!;
  expect(edge).toBeDefined(); await pickEdge(page, initial, edge);
  const initialSolveWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "preview_sketch" && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
  await page.getByRole("button", { name: /^草图/ }).click();
  const initialSolve = await initialSolveWait; expect(initialSolve.status(), await initialSolve.text()).toBe(200);
  await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await dialog.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("模型投影驱动轮廓");
  await page.getByLabel("草图局部基准面", { exact: true }).selectOption(`${native.definition_id}|projection-plane`);
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(0);
  const proposalWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.arguments?.projection);
  await page.getByRole("button", { name: "投影选中边", exact: true }).click();
  const proposalResponse = await proposalWait; expect(proposalResponse.status(), await proposalResponse.text()).toBe(200);
  const proposalInput = proposalResponse.request().postDataJSON(), proposal = sketchPreviewSchema.parse((await proposalResponse.json()).result);
  expect(proposalInput.arguments.sketch.entities).toEqual([]); expect(proposal.sketch!.entities).toHaveLength(1);
  expect(proposal.entities[0]).toMatchObject({ type: "line", construction: true }); expect((await read()).current_version).toBe(initialVersion);
  const audit = structuredClone(proposal.sketch!.constraints[0].projection_source!);
  expect(audit).toMatchObject({ definition_id: native.definition_id, source_feature_id: "projection-root", source_key: edge.source_keys![0],
    reference_id: edge.reference_id, fingerprint: edge.fingerprint, design_version: initialVersion, topology_origin: null });
  expect(new Set(audit.endpoint_source_keys)).toEqual(new Set(edge.derived_points.map((point) => point.endpoint_source_key)));
  await writeFile(test.info().outputPath("first-proposal.json"), JSON.stringify({ input: proposalInput, preview: proposal }, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  const canvas = page.getByRole("application", { name: "草图画布" }), toolbar = page.getByRole("toolbar", { name: "草图绘图工具" });
  const tool = (name: string) => toolbar.getByRole("button", { name, exact: true }).click();
  const select = async (indices: number[]) => {
    await tool("选择 / 拖动");
    for (let index = 0; index < indices.length; index++) {
      const entity = canvas.getByRole("button", { name: `草图实体 ${indices[index]} 直线`, exact: true });
      await entity.focus(); await entity.press(index ? "Shift+Enter" : "Enter");
    }
  };
  await select([1]);
  for (const label of ["直线 1 起点 X", "直线 1 起点 Y", "直线 1 终点 X", "直线 1 终点 Y"]) await expect(page.getByLabel(label, { exact: true })).toBeDisabled();
  for (const name of ["修剪", "延伸", "镜像", "偏移", "倒角", "圆角", "线性阵列", "圆周阵列", "矩形阵列"])
    await expect(toolbar.getByRole("button", { name, exact: true })).toBeDisabled();
  await expect(canvas.locator(".sketch-handle")).toHaveCount(0);
  await expect(page.getByLabel("选中实体的约束").locator('option[value="model_projection"]')).toHaveCount(0);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(0);
  await page.getByLabel("直线 1 构造几何", { exact: true }).uncheck(); await page.getByLabel("直线 1 构造几何", { exact: true }).check();
  const pointAt = async (u: number, v: number) => {
    await canvas.scrollIntoViewIfNeeded(); const box = (await canvas.boundingBox())!;
    const scale = Number(await canvas.getAttribute("data-scale")), cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    return { x: box.x + box.width / 2 + (u - cx) * scale, y: box.y + box.height / 2 - (v - cy) * scale };
  };
  const line = proposal.entities[0]; if (line.type !== "line") throw new Error("Expected authority line");
  const midpoint = await pointAt((line.start[0] + line.end[0]) / 2, (line.start[1] + line.end[1]) / 2);
  const moved = await pointAt((line.start[0] + line.end[0]) / 2 + 3, (line.start[1] + line.end[1]) / 2 + 2);
  await page.mouse.move(midpoint.x, midpoint.y); await page.mouse.down(); await page.mouse.move(moved.x, moved.y, { steps: 5 }); await page.mouse.up();
  await expect(page.getByLabel("直线 1 起点 X", { exact: true })).toHaveValue(String(line.start[0]));
  await tool("画矩形");
  for (const [u, v] of [[0, 0], [20, 5]]) { const point = await pointAt(u, v); await page.mouse.click(point.x, point.y); }
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(5);
  const constrain = async (indices: number[], kind: string, reference = false) => {
    await select(indices); await page.getByLabel("选中实体的约束", { exact: true }).selectOption(kind);
    if (reference) await page.getByLabel("新尺寸模式", { exact: true }).selectOption("reference");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  };
  await constrain([1, 2], "equal"); await constrain([2], "fixed_point"); await constrain([3], "length"); await constrain([1], "length", true);
  const solvedWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "preview_sketch");
  await page.getByRole("button", { name: "求解草稿", exact: true }).click();
  const solvedResponse = await solvedWait; expect(solvedResponse.status(), await solvedResponse.text()).toBe(200);
  const solved = sketchPreviewSchema.parse((await solvedResponse.json()).result);
  expect(solved.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
  expect(solved.report.reference_dimensions.at(-1)?.value).toBeCloseTo(20, 7);
  expect(solved.sketch!.constraints[0].projection_source).toEqual(audit);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await page.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath("line-projection-locked.png") });
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click();
  await page.reload();
  const save = async () => {
    const version = (await read()).current_version;
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version + 1);
  };
  await save(); const target = (await read()).sketches.find((item) => item.name === "模型投影驱动轮廓")!;
  expect(target.constraints[0].projection_source).toEqual(audit);
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
  await page.getByRole("dialog", { name: "添加参数化特征", exact: true }).locator("label")
    .filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption("body:projection-root");
  await page.getByLabel("轮廓来源").selectOption({ label: target.name });
  await page.getByLabel("特征名称").fill("投影驱动消费者"); await page.getByLabel("拉伸/切除长度").fill("2");
  await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save();
  const before = await read(); expect(before.features.find((feature) => feature.name === "投影驱动消费者")!.depends_on).toContain("projection-root");
  expect(before.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(before.geometry!.exact!.volume_mm3).toBeCloseTo(1000, 6);
  const exported = async (label: string, filename: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click(); const wait = page.waitForEvent("download");
    await page.getByRole("button", { name: label, exact: true }).click(); const download = await wait;
    const bytes = await readFile((await download.path())!); await writeFile(test.info().outputPath(filename), bytes); return bytes;
  };
  const oldStep = await exported("STEP 精确实体", "projection-before.step");
  const changedSource = structuredClone(source); changedSource.modified_at = new Date().toISOString();
  changedSource.entities.forEach((entity) => { if (entity.type === "line") for (const point of [entity.start, entity.end]) if (point[0] === 20) point[0] = 24; });
  const updated = await change([{ tool: "update_sketch", arguments: { sketch: changedSource } }]);
  expect(updated.status, JSON.stringify(updated.body)).toBe(200); await page.reload();
  const current = await read(), resolvedTarget = current.sketches.find((item) => item.sketch_id === target.sketch_id)!;
  expect(resolvedTarget.constraints[0].projection_source).toEqual(audit);
  expect(current.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 }); expect(current.geometry!.exact!.volume_mm3).toBeCloseTo(1200, 6);
  expect(current.geometry!.sketch_reports.find((report) => report.sketch_id === target.sketch_id)!.reference_dimensions.at(-1)?.value).toBeCloseTo(24, 7);
  const currentStep = await exported("STEP 精确实体", "projection-after.step"); expect(currentStep).not.toEqual(oldStep);
  const stale = await change([{ tool: "update_feature_parameters", arguments: { feature_id: "projection-root", parameters: { length: 9 } } }], current.current_version - 1);
  expect(stale.status).toBe(409); expect(await read()).toEqual(current);
  const openTarget = async () => {
    const sourceWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "preview_sketch" && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
    await page.getByRole("button", { name: /^草图/ }).click(); const sourceResponse = await sourceWait;
    expect(sourceResponse.status(), await sourceResponse.text()).toBe(200); await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
    const targetWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "preview_sketch" && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === target.sketch_id);
    await page.getByLabel("选择草图", { exact: true }).selectOption(target.sketch_id); const response = await targetWait;
    expect(response.status(), await response.text()).toBe(200);
    const preview = sketchPreviewSchema.parse((await response.json()).result); expect(preview.sketch!.constraints[0].projection_source).toEqual(audit);
    await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  };
  await openTarget();
  await select([1]); await toolbar.getByRole("button", { name: "删除选中", exact: true }).click();
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(4);
  await dialog.getByLabel("关闭", { exact: true }).click(); await openTarget();
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(5); await select([1]);
  await expect(page.getByLabel("直线 1 起点 X", { exact: true })).toBeDisabled();
  await dialog.screenshot({ path: test.info().outputPath("line-projection-rebuilt.png") }); await dialog.getByLabel("关闭", { exact: true }).click();
  const document = JSON.parse((await exported("完整项目 JSON", "projection-current.json")).toString());
  expect(document.project.sketches.find((item: { sketch_id: string }) => item.sketch_id === target.sketch_id).constraints[0].projection_source).toEqual(audit);
  await page.locator(".app-header").getByRole("button", { name: "导入 JSON", exact: true }).click();
  const importDialog = page.getByRole("dialog", { name: "导入 JSON 项目", exact: true });
  await importDialog.getByLabel("项目 JSON 文件", { exact: true }).setInputFiles({ name: "projection.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(document)) });
  const importWait = page.waitForResponse((response) => response.url().endsWith("/projects/imports/json"));
  await importDialog.getByRole("button", { name: "从 JSON 新建项目", exact: true }).click();
  const importedResponse = await importWait; expect(importedResponse.status(), await importedResponse.text()).toBe(200);
  const imported = parseProject(await importedResponse.json()), importedTarget = imported.sketches.find((item) => item.sketch_id === target.sketch_id)!;
  expect(importedTarget.constraints[0].projection_source).toEqual({ ...audit, topology_origin: { project_id: projectId, design_version: current.current_version } });
  expect(imported.geometry!.exact!.volume_mm3).toBeCloseTo(1200, 6);
  await writeFile(test.info().outputPath("projection-projects.json"), JSON.stringify({ initial, before, current, imported }, null, 2));
});
