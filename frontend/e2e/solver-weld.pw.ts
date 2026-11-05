import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, sketchSchema, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

const GAP = 0.5e-6;

async function begin(page: Page) {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.3 solver 焊接来源浏览器验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.3 solver 焊接来源浏览器验收");
  const projectId = await page.getByLabel("切换项目").inputValue(), projects: Project[] = [], writes: unknown[] = [];
  const read = async (id = projectId) => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed ${response.status}`); return response.json();
  }, id));
  const record = async (project: Project) => {
    projects.push(project); await writeFile(test.info().outputPath("solver-weld-version-chain.json"), JSON.stringify({ projects, writes }, null, 2));
  };
  const save = async (expectedVersion: number, tools: string[]) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    const response = await wait, input = response.request().postDataJSON(); writes.push(input);
    expect(input.expected_version).toBe(expectedVersion); expect(input.arguments.changes.map((change: { tool: string }) => change.tool)).toEqual(tools);
    expect(response.status(), await response.text()).toBe(200);
    await expect.poll(async () => (await read()).current_version).toBe(expectedVersion + 1);
    const project = await read(); await record(project); return project;
  };
  const open = async () => {
    await page.getByRole("button", { name: /^草图/ }).click();
    await page.getByLabel("选择草图", { exact: true }).selectOption("profile");
  };
  const solve = async () => {
    let reply: { status: number; body: string; version: number } | undefined, failure: unknown;
    await expect.poll(async () => {
      try {
        const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await page.getByRole("button", { name: "求解草稿", exact: true }).click();
        const response = await wait, input = response.request().postDataJSON();
        reply = { status: response.status(), body: await response.text(), version: input.expected_version };
        return reply.status !== 429 || JSON.parse(reply.body).detail?.code !== "sketch_preview_busy";
      } catch (error) { failure = error; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure;
    expect(reply!.status, reply!.body).toBe(200);
    const preview = sketchPreviewSchema.parse(JSON.parse(reply!.body).result); expect(preview.source_version).toBe(reply!.version);
    await writeFile(test.info().outputPath(`solver-weld-preview-${reply!.version}-${preview.report.status}.json`), JSON.stringify(preview, null, 2));
    return preview;
  };
  const step = async (name: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download"); await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const bytes = await readFile((await (await wait).path())!); expect(bytes.toString()).toContain("ISO-10303-21");
    await writeFile(test.info().outputPath(name), bytes); return bytes;
  };
  const json = async (name: string) => {
    const exportButton = page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true });
    await expect(exportButton).toBeEnabled(); await exportButton.click();
    const exportMenu = page.locator(".export-menu"); await expect(exportMenu).toBeVisible();
    const jsonButton = exportMenu.getByRole("button", { name: "完整项目 JSON", exact: true }); await expect(jsonButton).toBeEnabled();
    const wait = page.waitForEvent("download"); await jsonButton.click();
    const bytes = await readFile((await (await wait).path())!); await writeFile(test.info().outputPath(name), bytes);
    return JSON.parse(bytes.toString()) as { project: Project };
  };
  const pdf = async (name: string) => {
    const exportButton = page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true });
    await expect(exportButton).toBeEnabled(); await exportButton.click();
    const exportMenu = page.locator(".export-menu"); await expect(exportMenu).toBeVisible();
    const pdfButton = exportMenu.getByRole("button", { name: "工程图 PDF", exact: true }); await expect(pdfButton).toBeEnabled();
    const wait = page.waitForEvent("download"); await pdfButton.click();
    const bytes = await readFile((await (await wait).path())!); expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
    await writeFile(test.info().outputPath(name), bytes);
  };
  const importJson = async (document: { project: Project }, name: string) => {
    const importButton = page.locator(".app-header").getByRole("button", { name: "导入 JSON", exact: true });
    await expect(importButton).toBeEnabled(); await importButton.click();
    const dialog = page.getByRole("dialog", { name: "导入 JSON 项目", exact: true }); await expect(dialog).toBeVisible();
    const fileInput = dialog.getByLabel("项目 JSON 文件", { exact: true }); await expect(fileInput).toBeVisible();
    await fileInput.setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(JSON.stringify(document)) });
    const createButton = dialog.getByRole("button", { name: "从 JSON 新建项目", exact: true }); await expect(createButton).toBeEnabled();
    const wait = page.waitForResponse((response) => response.url().endsWith("/projects/imports/json"));
    await createButton.click();
    const response = await wait; expect(response.status(), await response.text()).toBe(200);
    const project = parseProject(await response.json()); await expect(page.getByLabel("切换项目")).toHaveValue(project.id);
    await expect(dialog).toHaveCount(0);
    await record(project); return project;
  };
  return { projectId, read, record, save, open, solve, step, json, pdf, importJson };
}

function checkMaterialAndSources(project: Project, width: number, depth: number, height: number) {
  expect(project.geometry!.design_version).toBe(project.current_version);
  expect(project.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(Math.abs(project.geometry!.exact.volume_mm3 - width * depth * height)).toBeLessThan(1e-4);
  project.geometry!.bounding_box.min.forEach((value) => expect(value).toBeCloseTo(0, 5));
  project.geometry!.bounding_box.max.forEach((value, axis) => expect(value).toBeCloseTo([width, depth, height][axis], 5));
  const refs = project.geometry!.parts[0].topology_refs, faces = refs.filter((item) => item.kind === "face");
  expect(faces).toHaveLength(6);
  expect(faces.every((item) => item.geometry_type === "PLANE" && item.source_status === "unique" && item.selectable && item.source_keys?.length === 1)).toBe(true);
  const vertices = refs.filter((item) => item.kind === "vertex"); expect(vertices).toHaveLength(8);
  expect(vertices.every((item) => item.source_status === "ambiguous" && item.selectable && !!item.source_keys?.length)).toBe(true);
  const boundaries = refs.filter((item) => item.kind === "edge" && item.source_status === "unique"); expect(boundaries).toHaveLength(8);
  expect(boundaries.every((item) => item.selectable && item.derived_points.length === 2
    && item.derived_points.every((derived) => derived.point_role === "endpoint" && derived.source_status === "ambiguous"))).toBe(true);
  const trajectories = refs.filter((item) => item.kind === "edge" && item.source_status === "ambiguous");
  expect(trajectories).toHaveLength(4); expect(trajectories.every((item) => item.selectable)).toBe(true);
  return { refs, faces, vertices, boundaries };
}

async function pick(page: Page, project: Project, reference: BrepReference, preset: "top" | "right") {
  await page.getByRole("button", { name: preset === "top" ? "顶" : "右", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true }); if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(); await expect(canvas).toBeVisible();
  await canvas.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  const rect = (await canvas.boundingBox())!, geometry = project.geometry!, part = geometry.parts[0], bounds = geometry.bounding_box;
  const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(...(preset === "top" ? [0.001, -0.001, 1] : [1, 0, 0.001])).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  let samples: number[][] = [reference.point_mm];
  if (reference.kind === "edge") {
    const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
    const segment = part.mesh.edge_reference_indices.findIndex((index) => index === referenceIndex); expect(segment).toBeGreaterThanOrEqual(0);
    const ends = part.mesh.edge_segments.slice(segment * 6, segment * 6 + 6);
    samples = [0.5, 0.2, 0.8].map((fraction) => ends.slice(0, 3).map((value, axis) => value + (ends[axis + 3] - value) * fraction));
  }
  let clicked = false;
  for (const sample of samples) {
    const point = new THREE.Vector3(...sample).project(camera);
    const position = { x: rect.x + (point.x + 1) * rect.width / 2, y: rect.y + (1 - point.y) * rect.height / 2 };
    if (!await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.tagName === "CANVAS", position)) continue;
    await page.mouse.click(position.x, position.y); clicked = true; break;
  }
  expect(clicked).toBe(true);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true }); if (await expand.isVisible()) await expand.click();
  const panel = page.locator(".topology-selection-panel"); await expect(panel).toContainText(reference.reference_id);
  await expect(panel).toContainText(`v${project.current_version}`); await expect(panel).not.toContainText("topo_");
}

test("solver welded prism keeps selectable formal faces and ambiguous points through the real UI version chain", async ({ page }) => {
  const ctx = await begin(page), now = new Date().toISOString();
  const corners = [[0, 0], [10, 0], [10, 8], [0, 8]];
  const entities = corners.map((start, index) => ({ entity_id: `line${index}`, type: "line", start, end: corners[(index + 1) % 4], construction: false }));
  entities[0].end = [10 - GAP, 0];
  const sketch = sketchSchema.parse({ sketch_id: "profile", name: "四线固定焊接轮廓", plane: "XY", origin: [0, 0, 0],
    datum_definition_id: null, datum_id: null, entities, constraints: entities.map((entity) => ({ constraint_id: `fixed_${entity.entity_id}`,
      kind: "fixed", entity_ids: [entity.entity_id], value: null, positions: null, driving: true })), created_at: now, modified_at: now });
  const seeded = await page.evaluate(async ({ id, sketch }) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1, arguments: { idempotency_key: crypto.randomUUID(), changes: [
        { tool: "create_sketch", arguments: { sketch } }, { tool: "create_feature", arguments: { feature: {
          feature_id: "weld", name: "焊接轮廓拉伸", type: "extrude", depends_on: [], parameters: { sketch_id: "profile", length: 5, reverse: false } } } },
      ] } }) });
    return { status: response.status, body: await response.json() };
  }, { id: ctx.projectId, sketch });
  expect(seeded.status, JSON.stringify(seeded.body)).toBe(200); await page.reload();
  const original = await ctx.read(); expect(original.current_version).toBe(2); await ctx.record(original);
  const catalogue = checkMaterialAndSources(original, 10, 8, 5), oldStep = await ctx.step("solver-weld-v2.step");
  const vertex = catalogue.vertices.find((item) => item.point_mm[2] > 4.9 && item.point_mm[0] < 1e-5 && item.point_mm[1] < 1e-5)!;
  await pick(page, original, vertex, "top");
  await expect(page.locator(".topology-selection-panel")).toContainText("该顶点没有唯一可证明的来源，不能创建关联点基准");
  await expect(page.getByRole("button", { name: "从选中顶点创建点基准" })).toBeDisabled();
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("solver-weld-vertex-ambiguous.png") });
  const rim = catalogue.boundaries.find((item) => item.point_mm[2] > 4.9 && item.point_mm[1] < 1e-5)!;
  await pick(page, original, rim, "top");
  for (const index of [1, 2]) await expect(page.getByRole("button", { name: `派生端点 ${index}`, exact: true })).toBeDisabled();
  await expect(page.locator(".topology-selection-panel")).toContainText("部分派生点来源不唯一");
  await expect(page.getByRole("button", { name: "从选中顶点创建点基准" })).toBeDisabled();
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("solver-weld-derived-ambiguous.png") });
  const cap = catalogue.faces.find((item) => item.normal![2] > 0.9)!; await pick(page, original, cap, "top");
  const side = catalogue.faces.find((item) => item.normal![0] > 0.9)!, sideKey = side.source_keys![0];
  await pick(page, original, side, "right"); await ctx.open();
  await expect(page.getByRole("button", { name: "从选中面建立基准", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "从选中面建立基准", exact: true }).click();
  await page.getByRole("dialog", { name: "参数化草图" }).getByLabel("关闭", { exact: true }).click();
  const withDatum = await ctx.save(2, ["create_datum"]), datum = withDatum.part_definitions[0].datums[0];
  expect(datum.status).toBe("valid"); expect(datum.topology_source!.source_key).toBe(sideKey);
  expect(datum.topology_source!.design_version).toBe(3);
  datum.pose.translation_mm.forEach((value, axis) => expect(value).toBeCloseTo([10, 4, 2.5][axis], 5));
  await page.reload(); expect((await ctx.read()).part_definitions[0].datums[0]).toEqual(datum);
  await pick(page, withDatum, withDatum.geometry!.parts[0].topology_refs.find((item) => item.kind === "face" && item.source_keys?.includes(sideKey))!, "right");
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("solver-weld-side-datum-v3.png") });
  const annotateButton = page.locator(".viewport-panel").getByRole("button", { name: "标注选中的 B-rep 面、边或顶点", exact: true });
  await expect(annotateButton).toBeEnabled(); await annotateButton.click();
  const annotationDialog = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true }); await expect(annotationDialog).toBeVisible();
  const annotationKind = annotationDialog.getByRole("combobox", { name: "标注类型", exact: true });
  await expect(annotationKind).toBeEnabled(); await annotationKind.selectOption("linear");
  const annotationSource = annotationDialog.getByRole("textbox", { name: "来源与条款", exact: true });
  await expect(annotationSource).toBeEnabled(); await annotationSource.fill("浏览器明确给定焊接侧面位置公差");
  const stageAnnotation = annotationDialog.getByRole("button", { name: "暂存标注", exact: true }); await expect(stageAnnotation).toBeEnabled(); await stageAnnotation.click();
  await annotationDialog.locator("footer").getByRole("button", { name: "完成", exact: true }).click();
  const annotated = await ctx.save(3, ["add_drawing_annotation"]);
  expect(annotated.drawing_annotations[0]).toMatchObject({ brep_source_key: sideKey, brep_design_version: 4, topology_origin: null });
  await ctx.open();
  for (const [index, start, end] of [[1, [0, 0], [12 - GAP, 0]], [2, [12, 0], [12, 9]], [3, [12, 9], [0, 9]], [4, [0, 9], [0, 0]]] as const)
    for (const [field, point] of [["起点", start], ["终点", end]] as const)
      for (const [axis, value] of [["X", point[0]], ["Y", point[1]]] as const) await page.getByLabel(`直线 ${index} ${field} ${axis}`, { exact: true }).fill(String(value));
  const preview = await ctx.solve(); expect(preview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 1, closed_wire_count: 1 });
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  await page.locator(".feature-row .feature-select").filter({ hasText: "焊接轮廓拉伸" }).last().click();
  await page.getByLabel("拉伸长度", { exact: true }).fill("7"); await page.getByRole("button", { name: "暂存参数修改", exact: true }).click();
  const current = await ctx.save(4, ["update_sketch", "update_feature_parameters"]); checkMaterialAndSources(current, 12, 9, 7);
  expect(current.sketches[0].created_at).toBe(original.sketches[0].created_at);
  expect(current.sketches[0].entities.map((item) => item.entity_id)).toEqual(original.sketches[0].entities.map((item) => item.entity_id));
  const recovered = current.geometry!.parts[0].topology_refs.filter((item) => item.kind === "face" && item.source_keys?.includes(sideKey));
  expect(recovered).toHaveLength(1); expect(recovered[0]).toMatchObject({ source_status: "unique", selectable: true, design_version: 5 });
  const moved = current.part_definitions[0].datums[0]; expect(moved.datum_id).toBe(datum.datum_id); expect(moved.status).toBe("valid");
  expect(moved.topology_source).toMatchObject({ source_key: sideKey, design_version: 5, reference_id: recovered[0].reference_id });
  moved.pose.translation_mm.forEach((value, axis) => expect(value).toBeCloseTo([12, 4, 2.5][axis], 5));
  expect(moved.pose.rotation_xyzw).toEqual(datum.pose.rotation_xyzw);
  expect(current.drawing_annotations[0]).toMatchObject({ annotation_id: annotated.drawing_annotations[0].annotation_id,
    brep_source_key: sideKey, brep_reference_id: recovered[0].reference_id, brep_design_version: 5, topology_origin: null });
  await page.reload(); expect(await ctx.read()).toEqual(current); await pick(page, current, recovered[0], "right");
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("solver-weld-side-datum-v5.png") });
  const latestStep = await ctx.step("solver-weld-v5.step");
  const history = await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}/export/step?version=2`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    return { status: response.status, bytes: [...new Uint8Array(await response.arrayBuffer())] };
  }, ctx.projectId);
  expect(history.status).toBe(200); expect(Buffer.from(history.bytes)).toEqual(oldStep);
  const stale = await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 4, arguments: { idempotency_key: crypto.randomUUID(),
        changes: [{ tool: "update_feature_parameters", arguments: { feature_id: "weld", parameters: { length: 8 } } }] } }) });
    return { status: response.status, body: await response.json() };
  }, ctx.projectId);
  expect(stale.status).toBe(409); expect(stale.body.detail.code).toBe("version_conflict"); expect(await ctx.read()).toEqual(current);
  await ctx.open(); const canvas = page.getByRole("application", { name: "草图画布" });
  const first = canvas.getByRole("button", { name: "草图实体 1 直线", exact: true }); await first.focus(); await first.press("Enter");
  await page.getByLabel("选中实体的约束", { exact: true }).selectOption("length");
  await page.getByLabel("新尺寸模式", { exact: true }).selectOption("driving");
  await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  await page.getByLabel("约束 5 数值（mm）", { exact: true }).fill("13");
  const failure = await ctx.solve(); expect(failure.report.status).toBe("contradictory"); expect(failure.entities).toEqual([]);
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  const failedSave = page.waitForResponse((response) => response.url().endsWith(`/projects/${ctx.projectId}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存1项修改为新版本/ }).click();
  const failedResponse = await failedSave; expect(failedResponse.status()).toBe(422); expect((await failedResponse.json()).detail.code).toBe("geometry_failure");
  await expect(page.getByRole("alert")).toContainText("CAD 计算失败；已保留最近有效版本"); expect(await ctx.read()).toEqual(current);
  await page.reload(); const dialog = page.waitForEvent("dialog");
  const discarded = page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  const confirmation = await dialog; expect(confirmation.type()).toBe("confirm");
  expect(confirmation.message()).toBe("放弃已暂存草稿及其撤销历史，并删除本机草稿？"); await confirmation.accept(); await discarded;
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toHaveCount(0);
  expect(await ctx.step("solver-weld-after-failure.step")).toEqual(latestStep);
  expect(await ctx.read()).toEqual(current);

  const document = await ctx.json("solver-weld-v5.json"), origin = { project_id: current.id, design_version: 5 };
  const imported = await ctx.importJson(document, "solver-weld-unique.json"); checkMaterialAndSources(imported, 12, 9, 7);
  const importedDatum = imported.part_definitions[0].datums[0];
  expect(imported.current_version).toBe(1); expect(importedDatum.status).toBe("valid");
  expect(importedDatum.pose).toEqual(moved.pose);
  expect(importedDatum.topology_source).toMatchObject({ source_key: sideKey, design_version: 1 });
  const importedFaces = imported.geometry!.parts[0].topology_refs.filter((reference) => reference.kind === "face" && reference.source_keys?.includes(sideKey));
  expect(importedFaces).toHaveLength(1);
  expect(importedFaces[0]).toMatchObject({ source_status: "unique", selectable: true, design_version: 1 });
  expect(imported.drawing_annotations[0]).toEqual({ ...current.drawing_annotations[0], brep_reference_id: importedFaces[0].reference_id,
    brep_design_version: 1, topology_origin: null });
  await ctx.step("solver-weld-json-unique.step"); await ctx.pdf("solver-weld-json-unique.pdf");
  const checkAnnotationUi = async (project: Project, name: string, foreign: boolean) => {
    const exportButton = page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true });
    await expect(exportButton).toBeEnabled(); await exportButton.click();
    const exportMenu = page.locator(".export-menu"); await expect(exportMenu).toBeVisible();
    const drawingButton = exportMenu.getByRole("button", { name: "图纸公差与 GD&T", exact: true }); await expect(drawingButton).toBeEnabled(); await drawingButton.click();
    const dialog = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true }); await expect(dialog).toBeVisible();
    const list = dialog.locator(".drawing-annotation-list"); await expect(list).toBeVisible();
    if (foreign) {
      await expect(list).toContainText(`来源项目 ${current.id} · 源修订 v5 · 位置引用失效 · 需重新选择`);
      await expect(list).not.toContainText("±0.1");
    } else {
      await expect(list).toContainText("±0.1 mm"); await expect(list).not.toContainText("需重新选择"); await expect(list).not.toContainText("来源项目");
    }
    await expect(list).not.toContainText("topo_"); await expect(list).not.toContainText("brep_");
    const row = list.getByRole("listitem"); await expect(row).toHaveCount(1);
    await row.scrollIntoViewIfNeeded(); await expect(row).toBeInViewport();
    const bounds = await row.evaluate((element) => {
      const box = (node: Element) => {
        const rect = node.getBoundingClientRect(); return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom };
      };
      return { dialog: box(element.closest('[role="dialog"]')!), content: box(element.closest(".modal-content")!),
        viewport: { left: 0, top: 0, right: innerWidth, bottom: innerHeight },
        row: box(element), target: box(element.querySelector("strong")!), status: box(element.querySelector("small")!) };
    });
    for (const item of [bounds.row, bounds.target, bounds.status]) for (const limit of [bounds.dialog, bounds.content, bounds.viewport]) {
      expect(item.left).toBeGreaterThanOrEqual(limit.left - 0.01); expect(item.right).toBeLessThanOrEqual(limit.right + 0.01);
      expect(item.top).toBeGreaterThanOrEqual(limit.top - 0.01); expect(item.bottom).toBeLessThanOrEqual(limit.bottom + 0.01);
    }
    await writeFile(test.info().outputPath(name.replace(".png", "-bounds.json")), JSON.stringify(bounds, null, 2));
    await dialog.screenshot({ path: test.info().outputPath(name) });
    await dialog.locator("footer").getByRole("button", { name: "完成", exact: true }).click();
    await page.reload(); expect(await ctx.read(project.id)).toEqual(project);
  };
  await checkAnnotationUi(imported, "solver-weld-json-unique-annotation.png", false);
  document.project.features[0].created_at = "2026-11-04T03:00:00Z";
  const missing = await ctx.importJson(document, "solver-weld-missing.json"); checkMaterialAndSources(missing, 12, 9, 7);
  const missingDatum = missing.part_definitions[0].datums[0];
  expect(missingDatum.status).toBe("invalid"); expect(missingDatum.invalid_reason).toContain("missing"); expect(missingDatum.pose).toEqual(moved.pose);
  expect(missing.geometry!.parts[0].topology_refs.every((reference) => !reference.source_keys?.includes(sideKey))).toBe(true);
  expect(missing.drawing_annotations[0]).toEqual({ ...current.drawing_annotations[0], topology_origin: origin });
  await ctx.step("solver-weld-json-missing.step"); await ctx.pdf("solver-weld-json-missing.pdf"); await checkAnnotationUi(missing, "solver-weld-json-missing-origin.png", true);
  const repeatedDocument = await ctx.json("solver-weld-json-missing.json"), repeated = await ctx.importJson(repeatedDocument, "solver-weld-repeated.json");
  checkMaterialAndSources(repeated, 12, 9, 7); expect(repeated.drawing_annotations).toEqual(missing.drawing_annotations);
  expect(repeated.part_definitions[0].datums[0].status).toBe("invalid"); expect(repeated.part_definitions[0].datums[0].pose).toEqual(moved.pose);
  await ctx.step("solver-weld-json-repeated.step"); await checkAnnotationUi(repeated, "solver-weld-json-repeated-origin.png", true);
  expect(await ctx.read()).toEqual(current);
  const preservedSteps = await page.evaluate(async (id) => Promise.all([2, 5].map(async (version) => {
    const response = await fetch(`/api/v1/projects/${id}/export/step?version=${version}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
    });
    return { version, status: response.status, bytes: [...new Uint8Array(await response.arrayBuffer())] };
  })), ctx.projectId);
  for (const result of preservedSteps) {
    expect(result.status).toBe(200); expect(Buffer.from(result.bytes)).toEqual(result.version === 2 ? oldStep : latestStep);
    await writeFile(test.info().outputPath(`solver-weld-preserved-v${result.version}.step`), Buffer.from(result.bytes));
  }
});
