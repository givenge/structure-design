import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, sketchSchema, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";
import { topologySourceKey } from "../src/topology";

async function pickAuthoredSide(page: Page, project: Project, reference: BrepReference) {
  await page.getByRole("button", { name: "前", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(), rect = (await canvas.boundingBox())!;
  const part = project.geometry!.parts.find((item) => item.topology_refs.some((ref) => ref.reference_id === reference.reference_id))!;
  const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
  // Mesh coordinates only position the test pointer; the selected identity is the authored B-rep reference.
  const triangle = part.mesh.triangle_reference_indices.findIndex((index) => index === referenceIndex);
  expect(triangle).toBeGreaterThanOrEqual(0);
  const point = part.mesh.triangles.slice(triangle * 3, triangle * 3 + 3).map((vertex) => new THREE.Vector3(...part.mesh.vertices.slice(vertex * 3, vertex * 3 + 3)))
    .reduce((sum, value) => sum.add(value), new THREE.Vector3()).divideScalar(3);
  const bounds = project.geometry!.bounding_box, center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * .84 * aspect, span * .84 * aspect, span * .84, -span * .84, .1, 10000);
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(0, -1, .001).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld(); point.project(camera);
  await page.mouse.click(rect.x + (point.x + 1) * rect.width / 2, rect.y + (1 - point.y) * rect.height / 2);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
  await expect(page.locator(".topology-selection-panel")).toContainText("面 · PLANE");
}

test("four authored side Faces create a protected Section group and rebuild its ordinary STEP consumer", async ({ page }) => {
  const confirmations: string[] = [];
  page.setDefaultTimeout(30_000); page.on("dialog", (dialog) => { confirmations.push(dialog.message()); void dialog.accept(); });
  await page.route(/^https:\/\/fonts\.(?:googleapis|gstatic)\.com\//, (route) => route.abort());
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录", exact: true }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!); await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 四线模型交线"); await page.getByLabel("起始项目").selectOption("blank");
  const projectWait = page.waitForResponse((response) => response.url().endsWith("/api/v1/projects") && response.request().method() === "POST");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  const created = await projectWait; expect(created.status(), await created.text()).toBe(200);
  const projectId = parseProject(await created.json()).id;
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed: ${response.status}`); return response.json();
  }, projectId));
  const change = async (changes: unknown[], version?: number) => {
    const expected = version ?? (await read()).current_version;
    return page.evaluate(async ({ id, expected, changes }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST", headers: { "Content-Type": "application/json",
        "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" }, body: JSON.stringify({ tool: "apply_design_changes",
        expected_version: expected, arguments: { idempotency_key: crypto.randomUUID(), changes } }) });
      return { status: response.status, body: await response.json() };
    }, { id: projectId, expected, changes });
  };
  const corners: [number, number][] = [[0, 0], [20, 0], [20, 10], [0, 10]], now = new Date().toISOString();
  const source = sketchSchema.parse({ sketch_id: "section-source", name: "四线根截面", plane: "XY", origin: [0, 0, 0],
    created_at: now, modified_at: now, entities: corners.map((start, index) => ({ entity_id: `side_${index}`, type: "line", start,
      end: corners[(index + 1) % 4], construction: false })), constraints: corners.map((_, index) => ({ constraint_id: `fixed_${index}`,
      kind: "fixed", entity_ids: [`side_${index}`], value: null, positions: null, driving: true })) });
  const seeded = await change([{ tool: "create_sketch", arguments: { sketch: source } }, { tool: "create_feature", arguments: { feature: {
    feature_id: "section-root", name: "四线交线根体", type: "extrude", depends_on: [], parameters: { sketch_id: source.sketch_id, length: 4, reverse: false } } } }]);
  expect(seeded.status, JSON.stringify(seeded.body)).toBe(200);
  const native = (await read()).part_definitions.find((item) => item.source_feature_ids.includes("section-root"))!;
  const datum = await change([{ tool: "create_datum", arguments: { definition_id: native.definition_id, datum: { datum_id: "section-plane",
    name: "交线平面", kind: "plane", pose: { translation_mm: [0, 0, 2], rotation_xyzw: [0, 0, 0, 1] } } } }]);
  expect(datum.status, JSON.stringify(datum.body)).toBe(200); await page.reload();
  const initial = await read(), root = initial.features.find((item) => item.feature_id === "section-root")!;
  const actualSource = initial.sketches.find((item) => item.sketch_id === source.sketch_id)!;
  const faceKeys = await Promise.all(actualSource.entities.map((entity) => topologySourceKey("prism", root.feature_id, actualSource.sketch_id,
    [root.created_at, actualSource.created_at], "entity", entity.entity_id, "side")));
  const part = initial.geometry!.parts.find((item) => item.feature_ids.includes(root.feature_id))!;
  const face = part.topology_refs.find((item) => item.kind === "face" && item.source_keys?.[0] === faceKeys[0])!;
  expect(face.source_status).toBe("unique"); await pickAuthoredSide(page, initial, face);
  const firstSolve = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
  await page.getByRole("button", { name: /^草图/ }).click(); const first = await firstSolve; expect(first.status(), await first.text()).toBe(200);
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  await dialog.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("四线交线驱动轮廓");
  await page.getByLabel("草图局部基准面", { exact: true }).selectOption(`${native.definition_id}|section-plane`);
  await expect(page.getByRole("button", { name: "模型交线", exact: true })).toBeEnabled();
  const proposalWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.section);
  await page.getByRole("button", { name: "模型交线", exact: true }).click();
  const proposalResponse = await proposalWait; expect(proposalResponse.status(), await proposalResponse.text()).toBe(200);
  const proposalInput = proposalResponse.request().postDataJSON(), proposalBody = await proposalResponse.json(), proposal = sketchPreviewSchema.parse(proposalBody.result);
  expect(proposal.entities).toHaveLength(4); expect(proposal.report).toMatchObject({ entity_count: 4, constraint_count: 1, degrees_of_freedom: 0 });
  const audit = structuredClone(proposal.sketch!.constraints[0].section_source!);
  if (!("components" in audit)) throw new Error("Expected a four-LINE source group");
  expect(audit.components.map((item) => item.source_face_key)).toEqual([...faceKeys].sort());
  expect(audit.endpoints).toHaveLength(4); expect(proposalInput.arguments.section.face_references).toHaveLength(4);
  expect(proposalInput.arguments).not.toHaveProperty("projection");
  expect(audit).toMatchObject({ definition_id: native.definition_id, source_feature_id: root.feature_id, design_version: initial.current_version, topology_origin: null });
  await writeFile(test.info().outputPath("line-first-proposal.json"), JSON.stringify({ input: proposalInput, response: proposalBody, preview: proposal }, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  const canvas = page.getByRole("application", { name: "草图画布" }), toolbar = page.getByRole("toolbar", { name: "草图绘图工具" });
  const select = async (indices: number[]) => {
    await toolbar.getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    for (let i = 0; i < indices.length; i++) { const entity = canvas.getByRole("button", { name: `草图实体 ${indices[i]} 直线`, exact: true });
      await entity.focus(); await entity.press(i ? "Shift+Enter" : "Enter"); }
  };
  for (let index = 1; index <= 4; index++) {
    await select([index]);
    for (const point of ["起点", "终点"]) for (const axis of ["X", "Y"])
      await expect(page.getByLabel(`直线 ${index} ${point} ${axis}`, { exact: true })).toBeDisabled();
    for (const name of ["修剪", "延伸", "镜像", "偏移", "倒角", "圆角", "线性阵列", "圆周阵列", "矩形阵列"])
      await expect(toolbar.getByRole("button", { name, exact: true })).toBeDisabled();
    await expect(canvas.locator(".sketch-handle")).toHaveCount(0);
    const construction = page.getByLabel(`直线 ${index} 构造几何`, { exact: true }); await construction.uncheck(); await construction.check();
  }
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(0);
  await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath("line-section-locked.png") });
  const pointAt = async (u: number, v: number) => {
    await canvas.scrollIntoViewIfNeeded(); const box = (await canvas.boundingBox())!;
    const scale = Number(await canvas.getAttribute("data-scale")), cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    return { x: box.x + box.width / 2 + (u - cx) * scale, y: box.y + box.height / 2 - (v - cy) * scale };
  };
  await toolbar.getByRole("button", { name: "画矩形", exact: true }).click();
  for (const [u, v] of [corners[0], corners[2]]) { const point = await pointAt(u, v); await page.mouse.click(point.x, point.y); }
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(8);
  for (let vertex = 0; vertex < 4; vertex++) {
    const componentIndex = audit.components.findIndex((item) => item.source_face_key === faceKeys[vertex]);
    const entity = proposal.entities[componentIndex]; if (entity.type !== "line") throw new Error("Expected actual LINE");
    const atStart = entity.start[0] === corners[vertex][0] && entity.start[1] === corners[vertex][1];
    const indices = atStart ? [5 + (vertex + 3) % 4, componentIndex + 1] : [componentIndex + 1, 5 + vertex];
    await select(indices); await page.getByLabel("选中实体的约束", { exact: true }).selectOption("coincident");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  }
  const solveWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.tool === "preview_sketch");
  await page.getByRole("button", { name: "求解草稿", exact: true }).click();
  const solvedResponse = await solveWait; expect(solvedResponse.status(), await solvedResponse.text()).toBe(200);
  const solved = sketchPreviewSchema.parse((await solvedResponse.json()).result);
  expect(solved.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1, entity_count: 8 });
  expect(solved.sketch!.constraints[0].section_source).toEqual(audit);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click(); await page.reload();
  const save = async () => { const version = (await read()).current_version; await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version + 1); };
  await save(); const target = (await read()).sketches.find((item) => item.name === "四线交线驱动轮廓")!;
  expect(target.constraints[0].section_source).toEqual(audit);
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
  await page.getByRole("dialog", { name: "添加参数化特征", exact: true }).locator("label").filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption("body:section-root");
  await page.getByLabel("轮廓来源").selectOption({ label: target.name }); await page.getByLabel("特征名称").fill("四线交线消费者");
  await page.getByLabel("拉伸/切除长度").fill("6"); await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save();
  const before = await read(); expect(before.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(before.geometry!.exact!.volume_mm3).toBeCloseTo(1600, 6);
  expect(before.features.find((item) => item.name === "四线交线消费者")!.depends_on).toContain(root.feature_id);
  const exported = async (label: string, filename: string) => { await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download"); await page.getByRole("button", { name: label, exact: true }).click(); const download = await wait;
    const bytes = await readFile((await download.path())!); await writeFile(test.info().outputPath(filename), bytes); return bytes; };
  await exported("STEP 精确实体", "line-before.step");
  const changed = structuredClone(actualSource); changed.modified_at = new Date().toISOString();
  changed.entities.forEach((entity) => { if (entity.type === "line") { entity.start = [entity.start[0] * 1.2, entity.start[1] * 1.2]; entity.end = [entity.end[0] * 1.2, entity.end[1] * 1.2]; } });
  const updated = await change([{ tool: "update_sketch", arguments: { sketch: changed } }]); expect(updated.status, JSON.stringify(updated.body)).toBe(200); await page.reload();
  const current = await read(); expect(current.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(current.geometry!.exact!.volume_mm3).toBeCloseTo(2304, 6);
  expect(current.sketches.find((item) => item.sketch_id === target.sketch_id)!.constraints[0].section_source).toEqual(audit);
  await exported("STEP 精确实体", "line-after.step");
  const stale = await change([{ tool: "update_sketch", arguments: { sketch: changed } }], current.current_version - 1);
  expect(stale.status).toBe(409); expect(await read()).toEqual(current);
  const openTarget = async () => {
    const sourceWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
    await page.getByRole("button", { name: /^草图/ }).click(); const sourceResponse = await sourceWait; expect(sourceResponse.status(), await sourceResponse.text()).toBe(200);
    await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
    const targetWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === target.sketch_id);
    await page.getByLabel("选择草图", { exact: true }).selectOption(target.sketch_id); const response = await targetWait; expect(response.status(), await response.text()).toBe(200);
    const result = sketchPreviewSchema.parse((await response.json()).result); expect(result.sketch!.constraints[0].section_source).toEqual(audit);
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  };
  await openTarget(); await select([4]); await toolbar.getByRole("button", { name: "删除选中", exact: true }).click();
  expect(confirmations.at(-1)).toMatch(/^删除 4 个实体，并移除 \d+ 个约束？$/);
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(4);
  await dialog.getByLabel("关闭", { exact: true }).click(); await openTarget(); await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(8);
  await select([4]); await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath("line-section-rebuilt.png") }); await dialog.getByLabel("关闭", { exact: true }).click();
  const document = JSON.parse((await exported("完整项目 JSON", "line-current.json")).toString());
  expect(document.project.sketches.find((item: { sketch_id: string }) => item.sketch_id === target.sketch_id).constraints[0].section_source).toEqual(audit);
  await writeFile(test.info().outputPath("line-projects.json"), JSON.stringify({ initial, before, current, expected_boxes: [[20, 10, 8], [24, 12, 8]] }, null, 2));
});
