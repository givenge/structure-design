import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, sketchSchema, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

async function pickCylinderFace(page: Page, project: Project, reference: BrepReference) {
  await page.getByRole("button", { name: "前", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(); await expect(canvas).toBeVisible();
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
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(0, -1, 0.001).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  const point = centers[0].project(camera);
  await page.mouse.click(rect.x + (point.x + 1) * rect.width / 2, rect.y + (1 - point.y) * rect.height / 2);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
  await expect(page.locator(".topology-selection-panel")).toContainText("面 · CYLINDER");
}

for (const kind of ["circle"] as const) test(`${kind} model Section locks its face source and rebuilds the ordinary native STEP consumer`, async ({ page }) => {
  page.setDefaultTimeout(30_000); page.on("dialog", (dialog) => dialog.accept());
  // External font delivery is not part of the CAD flow; use the CSS system fallback deterministically.
  await page.route(/^https:\/\/fonts\.(?:googleapis|gstatic)\.com\//, (route) => route.abort());
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录", exact: true }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill(`P9.5 ${kind} 模型关联交线`);
  await page.getByLabel("起始项目").selectOption("blank");
  const projectWait = page.waitForResponse((response) => response.url().endsWith("/api/v1/projects") && response.request().method() === "POST");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  const projectResponse = await projectWait; expect(projectResponse.status(), await projectResponse.text()).toBe(200);
  const projectId = parseProject(await projectResponse.json()).id;
  await expect(page.getByLabel("切换项目")).toHaveValue(projectId);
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
  const now = new Date().toISOString();
  const source = sketchSchema.parse({ sketch_id: "section-source", name: "曲线来源截面", plane: "XY", origin: [0, 0, 0],
    entities: kind === "circle" ? [{ entity_id: "source_curve", type: "circle", center: [0, 0], radius: 8, construction: false }]
      : [{ entity_id: "source_curve", type: "arc", start: [10, 0], through: [0, 10], end: [-10, 0],
        support_circle: { center_mm: [0, 0], radius_mm: 10 }, construction: false },
      { entity_id: "source_chord", type: "line", start: [-10, 0], end: [10, 0], construction: false }],
    constraints: (kind === "circle" ? ["source_curve"] : ["source_curve", "source_chord"]).map((entity_id) =>
      ({ constraint_id: `fixed_${entity_id}`, kind: "fixed", entity_ids: [entity_id], value: null, positions: null, driving: true })),
    created_at: now, modified_at: now });
  const seeded = await change([{ tool: "create_sketch", arguments: { sketch: source } }, { tool: "create_feature", arguments: { feature: {
    feature_id: "section-root", name: "圆交线根体", type: "extrude", depends_on: [], parameters: { sketch_id: source.sketch_id, length: 4, reverse: false } } } }]);
  expect(seeded.status, JSON.stringify(seeded.body)).toBe(200);
  const native = (await read()).part_definitions.find((definition) => definition.source_feature_ids.includes("section-root"))!;
  const datum = await change([{ tool: "create_datum", arguments: { definition_id: native.definition_id,
    datum: { datum_id: "section-plane", name: "交线平面", kind: "plane", pose: { translation_mm: [0, 0, 2], rotation_xyzw: [0, 0, 0, 1] } } } }]);
  expect(datum.status, JSON.stringify(datum.body)).toBe(200); await page.reload();
  const initial = await read(), initialVersion = initial.current_version;
  const part = initial.geometry!.parts.find((item) => item.feature_ids.includes("section-root"))!;
  const face = part.topology_refs.find((reference) => reference.kind === "face" && reference.geometry_type === "CYLINDER"
    && reference.source_status === "unique" && reference.selectable)!;
  expect(face).toBeDefined(); await pickCylinderFace(page, initial, face);
  const initialSolveWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "preview_sketch" && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
  await page.getByRole("button", { name: /^草图/ }).click();
  const initialSolve = await initialSolveWait; expect(initialSolve.status(), await initialSolve.text()).toBe(200);
  await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await dialog.getByRole("button", { name: "新建草图", exact: true }).click();
  const targetName = `${kind} 交线驱动轮廓`;
  await page.getByLabel("草图名称", { exact: true }).fill(targetName);
  await page.getByLabel("草图局部基准面", { exact: true }).selectOption(`${native.definition_id}|section-plane`);
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(0);
  const proposalWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.section);
  await page.getByRole("button", { name: "模型交线", exact: true }).click();
  const proposalResponse = await proposalWait; expect(proposalResponse.status(), await proposalResponse.text()).toBe(200);
  const proposalInput = proposalResponse.request().postDataJSON(), proposalBody = await proposalResponse.json();
  const proposal = sketchPreviewSchema.parse(proposalBody.result);
  expect(proposalInput.arguments.sketch.entities).toEqual([]); expect(proposal.entities[0]).toMatchObject({ type: kind, construction: true });
  const audit = structuredClone(proposal.sketch!.constraints[0].section_source!);
  expect(audit).toMatchObject({ definition_id: native.definition_id, source_feature_id: "section-root", source_face_key: face.source_keys![0],
    reference_id: face.reference_id, fingerprint: face.fingerprint, design_version: initialVersion, topology_origin: null });
  expect(audit.endpoint_source_keys).toEqual([]);
  expect(audit.component_source_key).not.toBe(audit.source_face_key);
  expect(proposalInput.arguments).not.toHaveProperty("projection");
  expect(proposalInput.arguments.section.definition_id).toBe(native.definition_id);
  expect(proposal.sketch!.created_at).toBe(proposal.sketch!.modified_at);
  await writeFile(test.info().outputPath(`${kind}-first-proposal.json`), JSON.stringify({ input: proposalInput,
    response: proposalBody, preview: proposal }, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  const canvas = page.getByRole("application", { name: "草图画布" }), toolbar = page.getByRole("toolbar", { name: "草图绘图工具" });
  const tool = (name: string) => toolbar.getByRole("button", { name, exact: true }).click();
  const typeName = kind === "circle" ? "圆" : "圆弧";
  const select = async (indices: number[]) => {
    await tool("选择 / 拖动");
    for (let index = 0; index < indices.length; index++) {
      const label = indices[index] === 1 ? typeName : kind === "circle" ? "圆" : "直线";
      const entity = canvas.getByRole("button", { name: `草图实体 ${indices[index]} ${label}`, exact: true });
      await entity.focus(); await entity.press(index ? "Shift+Enter" : "Enter");
    }
  };
  await select([1]);
  const labels = kind === "circle" ? ["圆 1 圆心 X", "圆 1 圆心 Y", "圆 1 半径"]
    : ["起点", "经过点", "终点"].flatMap((point) => [`圆弧 1 ${point} X`, `圆弧 1 ${point} Y`]);
  for (const label of labels) await expect(page.getByLabel(label, { exact: true })).toBeDisabled();
  for (const name of ["修剪", "延伸", "镜像", "偏移", "倒角", "圆角", "线性阵列", "圆周阵列", "矩形阵列"])
    await expect(toolbar.getByRole("button", { name, exact: true })).toBeDisabled();
  await expect(canvas.locator(".sketch-handle")).toHaveCount(0);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(0);
  const construction = page.getByLabel(`${typeName} 1 构造几何`, { exact: true });
  await construction.uncheck(); await construction.check();
  const pointAt = async (u: number, v: number) => {
    await canvas.scrollIntoViewIfNeeded(); const box = (await canvas.boundingBox())!;
    const scale = Number(await canvas.getAttribute("data-scale")), cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    return { x: box.x + box.width / 2 + (u - cx) * scale, y: box.y + box.height / 2 - (v - cy) * scale };
  };
  const projected = proposal.entities[0];
  if (projected.type !== "circle" && projected.type !== "arc") throw new Error("Expected an authoritative circular curve");
  const lockedField = page.getByLabel(kind === "circle" ? "圆 1 半径" : "圆弧 1 经过点 Y", { exact: true });
  const lockedValue = await lockedField.inputValue();
  const dragStart = await pointAt(0, 8), dragEnd = await pointAt(3, 10);
  await page.mouse.move(dragStart.x, dragStart.y); await page.mouse.down(); await page.mouse.move(dragEnd.x, dragEnd.y, { steps: 4 }); await page.mouse.up();
  expect(await lockedField.inputValue()).toBe(lockedValue);
  if (kind === "circle") {
    await tool("画圆");
    for (const [u, v] of [[0, 0], [8, 0]]) { const point = await pointAt(u, v); await page.mouse.click(point.x, point.y); }
  } else {
    if (projected.type !== "arc") throw new Error("Expected an authoritative finite arc");
    await construction.uncheck(); await tool("画直线");
    for (const [u, v] of [projected.end, projected.start]) { const point = await pointAt(u, v); await page.mouse.click(point.x, point.y); }
  }
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(2);
  const constrain = async (indices: number[], constraint: string, reference = false) => {
    await select(indices); await page.getByLabel("选中实体的约束", { exact: true }).selectOption(constraint);
    if (reference) await page.getByLabel("新尺寸模式", { exact: true }).selectOption("reference");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  };
  if (kind === "circle") { await constrain([1, 2], "equal"); await constrain([1, 2], "concentric"); }
  else { await constrain([1, 2], "coincident"); await constrain([2, 1], "coincident"); }
  await constrain([1], "radius", true);
  const solveWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.tool === "preview_sketch");
  await page.getByRole("button", { name: "求解草稿", exact: true }).click();
  const solvedResponse = await solveWait; expect(solvedResponse.status(), await solvedResponse.text()).toBe(200);
  const solved = sketchPreviewSchema.parse((await solvedResponse.json()).result);
  expect(solved.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
  expect(solved.report.reference_dimensions.at(-1)?.value).toBeCloseTo(8, 7); expect(solved.sketch!.constraints[0].section_source).toEqual(audit);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click(); await select([1]);
  await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath(`${kind}-projection-locked.png`) });
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click(); await page.reload();
  const save = async () => {
    const version = (await read()).current_version;
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version + 1);
  };
  await save(); const target = (await read()).sketches.find((item) => item.name === targetName)!;
  expect(target.constraints[0].section_source).toEqual(audit);
  expect(target.created_at).toBe(proposal.sketch!.created_at);
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
  await page.getByRole("dialog", { name: "添加参数化特征", exact: true }).locator("label")
    .filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption("body:section-root");
  await page.getByLabel("轮廓来源").selectOption({ label: target.name });
  await page.getByLabel("特征名称").fill("圆交线消费者"); await page.getByLabel("拉伸/切除长度").fill("6");
  await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save();
  const before = await read(); expect(before.features.find((feature) => feature.name === "圆交线消费者")!.depends_on).toContain("section-root");
  expect(before.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(before.geometry!.exact!.volume_mm3).toBeCloseTo(512 * Math.PI, 6);
  const exported = async (label: string, filename: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click(); const wait = page.waitForEvent("download");
    await page.getByRole("button", { name: label, exact: true }).click(); const download = await wait;
    const bytes = await readFile((await download.path())!); await writeFile(test.info().outputPath(filename), bytes); return bytes;
  };
  await exported("STEP 精确实体", `${kind}-before.step`);
  const changedSource = structuredClone(source); changedSource.modified_at = new Date().toISOString();
  changedSource.entities.forEach((entity) => {
    if (entity.type === "circle") entity.radius = 10;
    if (entity.type === "arc") { entity.start = [12, 0]; entity.through = [0, 12]; entity.end = [-12, 0]; entity.support_circle.radius_mm = 12; }
    if (entity.type === "line") { entity.start = [-12, 0]; entity.end = [12, 0]; }
  });
  const updated = await change([{ tool: "update_sketch", arguments: { sketch: changedSource } }]);
  expect(updated.status, JSON.stringify(updated.body)).toBe(200); await page.reload();
  const current = await read(), currentTarget = current.sketches.find((item) => item.sketch_id === target.sketch_id)!;
  expect(currentTarget.constraints[0].section_source).toEqual(audit);
  expect(current.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(current.geometry!.exact!.volume_mm3).toBeCloseTo(800 * Math.PI, 6);
  expect(current.geometry!.sketch_reports.find((report) => report.sketch_id === target.sketch_id)!.reference_dimensions.at(-1)?.value).toBeCloseTo(10, 7);
  await exported("STEP 精确实体", `${kind}-after.step`);
  const stale = await change([{ tool: "update_sketch", arguments: { sketch: changedSource } }], current.current_version - 1);
  expect(stale.status).toBe(409); expect(await read()).toEqual(current);
  const openTarget = async () => {
    const sourceWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
    await page.getByRole("button", { name: /^草图/ }).click(); const sourceResponse = await sourceWait;
    expect(sourceResponse.status(), await sourceResponse.text()).toBe(200); await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
    const targetWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === target.sketch_id);
    await page.getByLabel("选择草图", { exact: true }).selectOption(target.sketch_id);
    const response = await targetWait; expect(response.status(), await response.text()).toBe(200);
    const result = sketchPreviewSchema.parse((await response.json()).result); expect(result.sketch!.constraints[0].section_source).toEqual(audit);
    for (const entity of result.entities) {
      expect(entity.type).toBe("circle");
      if (entity.type === "circle") expect(entity.radius).toBeCloseTo(10, 7);
    }
    await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  };
  await openTarget(); await select([1]); for (const label of labels) await expect(page.getByLabel(label, { exact: true })).toBeDisabled();
  await toolbar.getByRole("button", { name: "删除选中", exact: true }).click(); await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(1);
  await dialog.getByLabel("关闭", { exact: true }).click(); await openTarget();
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(2); await select([1]);
  await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath(`${kind}-projection-rebuilt.png`) }); await dialog.getByLabel("关闭", { exact: true }).click();
  const document = JSON.parse((await exported("完整项目 JSON", `${kind}-current.json`)).toString());
  expect(document.project.sketches.find((item: { sketch_id: string }) => item.sketch_id === target.sketch_id).constraints[0].section_source).toEqual(audit);
  await page.locator(".app-header").getByRole("button", { name: "导入 JSON", exact: true }).click();
  const importDialog = page.getByRole("dialog", { name: "导入 JSON 项目", exact: true });
  await importDialog.getByLabel("项目 JSON 文件", { exact: true }).setInputFiles({ name: `${kind}.json`, mimeType: "application/json", buffer: Buffer.from(JSON.stringify(document)) });
  const importWait = page.waitForResponse((response) => response.url().endsWith("/projects/imports/json"));
  await importDialog.getByRole("button", { name: "从 JSON 新建项目", exact: true }).click();
  const importedResponse = await importWait; expect(importedResponse.status(), await importedResponse.text()).toBe(200);
  const imported = parseProject(await importedResponse.json());
  expect(imported.sketches.find((item) => item.sketch_id === target.sketch_id)!.constraints[0].section_source)
    .toEqual({ ...audit, topology_origin: { project_id: projectId, design_version: current.current_version } });
  expect(imported.geometry!.exact!.volume_mm3).toBeCloseTo(800 * Math.PI, 6);
  await writeFile(test.info().outputPath(`${kind}-projects.json`), JSON.stringify({ initial, before, current, imported }, null, 2));
});
