import { expect, test, type Page, type Locator } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import * as THREE from "three";
import { parseProject, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

const GAP = 0.5e-6;

async function begin(page: Page) {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.3 solver 焊接扫掠");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.3 solver 焊接扫掠");
  const projectId = await page.getByLabel("切换项目").inputValue(), projects: Project[] = [], writes: unknown[] = [];
  const read = async (id = projectId) => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed ${response.status}`); return response.json();
  }, id));
  const record = async (project: Project) => {
    projects.push(project); await writeFile(test.info().outputPath("solver-weld-sweep-version-chain.json"), JSON.stringify({ projects, writes }, null, 2));
  };
  const save = async (expectedVersion: number, tools: string[]) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await click(page.getByRole("button", { name: /保存\d+项修改为新版本/ }));
    const response = await wait, input = response.request().postDataJSON(); writes.push(input);
    expect(input.expected_version).toBe(expectedVersion); expect(input.arguments.changes.map((change: { tool: string }) => change.tool)).toEqual(tools);
    expect(response.status(), await response.text()).toBe(200);
    await expect.poll(async () => (await read()).current_version).toBe(expectedVersion + 1);
    const project = await read(); await record(project); return project;
  };
  const open = async (sketchId?: string) => {
    await page.getByRole("button", { name: /^草图/ }).click();
    if (sketchId) await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
    await expect(page.getByRole("dialog", { name: "参数化草图", exact: true })).toBeVisible();
  };
  const solve = async () => {
    let reply: { status: number; body: string; version: number } | undefined, failure: unknown;
    await expect.poll(async () => {
      try {
        const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await click(page.getByRole("button", { name: "求解草稿", exact: true }));
        const response = await wait, input = response.request().postDataJSON();
        reply = { status: response.status(), body: await response.text(), version: input.expected_version };
        return reply.status !== 429 || JSON.parse(reply.body).detail?.code !== "sketch_preview_busy";
      } catch (error) { failure = error; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure;
    expect(reply!.status, reply!.body).toBe(200);
    const preview = sketchPreviewSchema.parse(JSON.parse(reply!.body).result); expect(preview.source_version).toBe(reply!.version);
    await writeFile(test.info().outputPath(`solver-weld-sweep-preview-${reply!.version}-${preview.report.status}.json`), JSON.stringify(preview, null, 2));
    return preview;
  };
  const step = async (name: string) => {
    await click(page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true }));
    const menu = page.locator(".export-menu"); await expect(menu).toBeVisible();
    const wait = page.waitForEvent("download"); await click(menu.getByRole("button", { name: "STEP 精确实体", exact: true }));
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


async function click(control: Locator) {
  await expect(control).toBeVisible(); await expect(control).toBeEnabled(); await control.click();
}

async function pick(page: Page, project: Project, reference: BrepReference, preset: "iso" | "top" | "right") {
  await click(page.getByRole("button", { name: preset === "iso" ? "等轴" : preset === "top" ? "顶" : "右", exact: true }));
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true }); if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(); await expect(canvas).toBeVisible();
  await canvas.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  const rect = (await canvas.boundingBox())!, geometry = project.geometry!, part = geometry.parts[0], bounds = geometry.bounding_box;
  const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
  const direction = preset === "iso" ? [1, -1.35, 1.1] : preset === "top" ? [0.001, -0.001, 1] : [1, 0, 0.001];
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(...direction).normalize().multiplyScalar(span * 2.3));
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


async function annotationUi(page: Page, ctx: Awaited<ReturnType<typeof begin>>, project: Project, source: Project, label: string, foreign: boolean) {
  await click(page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true }));
  const menu = page.locator(".export-menu"); await expect(menu).toBeVisible();
  await click(menu.getByRole("button", { name: "图纸公差与 GD&T", exact: true }));
  const dialog = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true }); await expect(dialog).toBeVisible();
  const list = dialog.locator(".drawing-annotation-list"); await expect(list).toBeVisible();
  if (foreign) {
    await expect(list).toContainText("来源项目 " + source.id + " · 源修订 v8 · 位置引用失效 · 需重新选择");
    await expect(list).not.toContainText("±0.1");
  } else {
    await expect(list).toContainText("±0.1 mm"); await expect(list).not.toContainText("需重新选择"); await expect(list).not.toContainText("来源项目");
  }
  await expect(list).not.toContainText("topo_"); await expect(list).not.toContainText("brep_");
  const row = list.getByRole("listitem"); await expect(row).toHaveCount(1);
  await row.scrollIntoViewIfNeeded(); await expect(row).toBeInViewport();
  const bounds = await row.evaluate((element) => {
    const box = (node: Element) => { const rect = node.getBoundingClientRect(); return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom }; };
    return { dialog: box(element.closest('[role="dialog"]')!), content: box(element.closest(".modal-content")!),
      viewport: { left: 0, top: 0, right: innerWidth, bottom: innerHeight }, row: box(element),
      target: box(element.querySelector("strong")!), status: box(element.querySelector("small")!) };
  });
  for (const item of [bounds.row, bounds.target, bounds.status]) for (const limit of [bounds.dialog, bounds.content, bounds.viewport]) {
    expect(item.left).toBeGreaterThanOrEqual(limit.left - 0.01); expect(item.right).toBeLessThanOrEqual(limit.right + 0.01);
    expect(item.top).toBeGreaterThanOrEqual(limit.top - 0.01); expect(item.bottom).toBeLessThanOrEqual(limit.bottom + 0.01);
  }
  const name = "solver-weld-sweep-" + label;
  await writeFile(test.info().outputPath(name + "-bounds.json"), JSON.stringify(bounds, null, 2));
  await dialog.screenshot({ path: test.info().outputPath(name + ".png") });
  await click(dialog.locator("footer").getByRole("button", { name: "完成", exact: true }));
  await page.reload(); expect(await ctx.read(project.id)).toEqual(project);
}

function profileRecipe(radius: number) {
  const point = (degrees: number, r: number) => [r * Math.cos(degrees * Math.PI / 180), r * Math.sin(degrees * Math.PI / 180)];
  return [
    { type: "arc", start: point(30, 3), through: point(90, 3), end: point(150, 3) },
    { type: "line", start: point(150, 3), end: point(30, 3) },
    { type: "arc", start: point(150, 3), through: point(90, 3), end: point(30, 3) },
    { type: "line", start: point(30, 3), end: point(30, radius) },
    { type: "arc", start: point(30, radius), through: point(90, radius), end: point(150, radius) },
    { type: "line", start: point(150, radius), end: point(150, 3) },
  ];
}

function pathRecipe(length: number) {
  return [{ type: "line", start: [0, 0], end: [0, length - GAP] },
    { type: "line", start: [0, length], end: [6, length + 6] }];
}

async function fillCoordinates(dialog: Locator, entities: ReturnType<typeof profileRecipe> | ReturnType<typeof pathRecipe>) {
  for (let index = 0; index < entities.length; index++) {
    const entity = entities[index], label = (entity.type === "arc" ? "圆弧 " : "直线 ") + (index + 1);
    for (const [field, values] of [["起点", entity.start], ["终点", entity.end],
      ...("through" in entity && entity.through ? [["经过点", entity.through]] : [])] as [string, number[]][])
      for (let axis = 0; axis < 2; axis++) {
        const control = dialog.getByLabel(label + " " + field + " " + ["X", "Y"][axis], { exact: true });
        await expect(control).toBeEnabled(); await control.fill(String(values[axis]));
      }
  }
}

async function createInput(page: Page, ctx: Awaited<ReturnType<typeof begin>>, kind: "profile" | "path") {
  await ctx.open(); const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(dialog.getByRole("button", { name: "新建草图", exact: true }));
  const name = kind === "profile" ? "共享圆弧截面" : "开放两线焊接路径";
  await dialog.getByLabel("草图名称", { exact: true }).fill(name);
  await dialog.getByLabel("草图平面", { exact: true }).selectOption(kind === "profile" ? "XY" : "XZ");
  const entities = kind === "profile" ? profileRecipe(5) : pathRecipe(8);
  for (const entity of entities) await click(dialog.getByRole("button", { name: entity.type === "arc" ? "添加圆弧" : "添加直线", exact: true }));
  await fillCoordinates(dialog, entities);
  for (let index = 0; index < entities.length; index++) {
    await click(dialog.getByRole("button", { name: (entities[index].type === "arc" ? "圆弧 " : "直线 ") + (index + 1), exact: true }));
    await dialog.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await click(dialog.getByRole("button", { name: "约束选中实体", exact: true }));
  }
  const preview = await ctx.solve();
  expect(preview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 1, closed_wire_count: kind === "profile" ? 1 : 0 });
  expect(preview.entities).toHaveLength(entities.length);
  await click(dialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const project = await ctx.save(kind === "profile" ? 1 : 2, ["create_sketch"]);
  const sketch = project.sketches.find((item) => item.name === name)!;
  expect(sketch).toBeDefined(); expect(sketch.constraints).toHaveLength(entities.length);
  expect(sketch.entities.map((entity) => entity.type)).toEqual(entities.map((entity) => entity.type));
  sketch.entities.forEach((entity, index) => expect(entity).toMatchObject({ ...entities[index], construction: false }));
  sketch.constraints.forEach((constraint, index) => expect(constraint).toMatchObject({ kind: "fixed", entity_ids: [sketch.entities[index].entity_id], value: null, driving: true }));
  if (kind === "path") {
    const [first, second] = sketch.entities;
    expect(first.type).toBe("line"); expect(second.type).toBe("line");
    if (first.type === "line" && second.type === "line") expect(second.start[1] - first.end[1]).toBeCloseTo(GAP, 12);
  }
  return sketch;
}

function sourceKey(origin: unknown[]) { return "topo_" + createHash("sha256").update(JSON.stringify(origin)).digest("hex"); }

function checkSweep(project: Project) {
  expect(project.geometry).toMatchObject({ design_version: project.current_version, exact: { valid: true, solid_count: 1 } });
  const root = project.features.find((feature) => feature.type === "sweep")!;
  const profile = project.sketches.find((sketch) => sketch.sketch_id === root.parameters.profile_sketch_id)!;
  const path = project.sketches.find((sketch) => sketch.sketch_id === root.parameters.path_sketch_id)!;
  expect(profile.entities).toHaveLength(6); expect(path.entities).toHaveLength(2);
  const generation = [root.created_at, profile.created_at, path.created_at];
  const origin = ["sweep", root.feature_id, profile.sketch_id, path.sketch_id, generation];
  const refs = project.geometry!.parts[0].topology_refs;
  const find = (kind: "face" | "edge", role: unknown[], status: "unique" | "ambiguous") => {
    const key = sourceKey([...origin, ...role]), matches = refs.filter((item) => item.kind === kind && item.source_keys?.includes(key));
    expect(matches, "Actual sweep source " + key).toHaveLength(1);
    expect(matches[0]).toMatchObject({ source_status: status, selectable: true, design_version: project.current_version });
    if (status === "unique") expect(matches[0].source_keys).toEqual([key]);
    return matches[0];
  };
  const caps = ["start", "end"].map((role) => find("face", ["cap", role], "unique"));
  expect(caps.every((item) => item.geometry_type === "PLANE" && item.normal)).toBe(true);
  const authors = [1, 3, 4, 5].map((index) => profile.entities[index]);
  const sides = authors.flatMap((entity) => path.entities.map((segment) => find("face", ["entity", entity.entity_id, "path", segment.entity_id, "side"], "unique")));
  const pathIds = path.entities.map((entity) => entity.entity_id).sort();
  const joints = authors.map((entity) => find("edge", ["entity", entity.entity_id, "path_vertex", pathIds], "ambiguous"));
  expect(sides).toHaveLength(8); expect(joints).toHaveLength(4);
  for (const index of [0, 2]) for (const segment of path.entities) {
    const removedKey = sourceKey([...origin, "entity", profile.entities[index].entity_id, "path", segment.entity_id, "side"]);
    expect(refs.every((item) => !item.source_keys?.includes(removedKey))).toBe(true);
  }
  expect(joints.every((item) => item.derived_points.every((point) => point.source_status !== "unique"))).toBe(true);
  return { root, profile, path, refs, caps, sides, joints };
}

test("solver welded sweep follows real UI sources, revisions, JSON and downloads", async ({ page }) => {
  const ctx = await begin(page);
  for (const kind of ["profile", "path"] as const) {
    await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
    const empty = page.getByRole("dialog", { name: "添加参数化特征", exact: true });
    await expect(empty.getByLabel("特征类型").locator('option[value="sweep"]')).toHaveCount(0);
    await click(empty.getByLabel("关闭", { exact: true }));
    await createInput(page, ctx, kind);
  }
  const saved = await ctx.read(); expect(saved.current_version).toBe(3); expect(saved.features).toHaveLength(0);
  await page.reload(); expect(await ctx.read()).toEqual(saved);
  await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
  const dialog = page.getByRole("dialog", { name: "添加参数化特征", exact: true }), type = dialog.getByLabel("特征类型");
  await writeFile(test.info().outputPath("solver-weld-sweep-entry-options.json"), JSON.stringify({ saved_version: 3, options: await type.locator("option").evaluateAll((items) => items.map((item) => ({ value: (item as HTMLOptionElement).value, label: item.textContent }))) }, null, 2));
  await expect(type.locator('option[value="sweep"]')).toHaveCount(1);
  if (process.env.STRUCTURE_E2E_SWEEP_ENTRY_ONLY === "1") return;
  await type.selectOption("sweep"); await dialog.getByLabel("特征名称", { exact: true }).fill("共享截面焊接扫掠");
  await dialog.getByLabel("扫掠截面", { exact: true }).selectOption(saved.sketches[0].sketch_id);
  await dialog.getByLabel("扫掠路径", { exact: true }).selectOption(saved.sketches[1].sketch_id);
  await dialog.screenshot({ path: test.info().outputPath("solver-weld-sweep-entry.png") });
  await click(dialog.getByRole("button", { name: "暂存特征", exact: true }));
  const original = await ctx.save(3, ["create_feature"]), catalogue = checkSweep(original);
  expect(catalogue.root).toMatchObject({ type: "sweep", depends_on: [], parameters: { operation: "add", profile_sketch_id: saved.sketches[0].sketch_id, path_sketch_id: saved.sketches[1].sketch_id } });
  const oldStep = await ctx.step("solver-weld-sweep-v4.step"), endCap = catalogue.caps[1], capKey = endCap.source_keys![0];
  await pick(page, original, catalogue.joints[1], "right");
  await expect(page.locator(".topology-selection-panel")).toContainText("来源不唯一");
  for (const index of [1, 2]) await expect(page.getByRole("button", { name: "派生端点 " + index, exact: true })).toBeDisabled();
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("solver-weld-sweep-joint-ambiguous.png") });
  await pick(page, original, endCap, "iso"); await ctx.open(catalogue.profile.sketch_id);
  const sketchDialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(sketchDialog.getByRole("button", { name: "从选中面建立基准", exact: true }));
  await click(sketchDialog.getByLabel("关闭", { exact: true }));
  const withDatum = await ctx.save(4, ["create_datum"]), definition = withDatum.part_definitions[0], datum = definition.datums[0];
  expect(datum).toMatchObject({ status: "valid", topology_source: { source_key: capKey, design_version: 5 } });
  datum.pose.translation_mm.forEach((value, axis) => expect(value).toBeCloseTo(endCap.point_mm[axis], 5));
  await ctx.open(); await click(sketchDialog.getByRole("button", { name: "新建草图", exact: true }));
  await sketchDialog.getByLabel("草图名称", { exact: true }).fill("扫掠端盖关联圆");
  await sketchDialog.getByLabel("草图局部基准面", { exact: true }).selectOption(definition.definition_id + "|" + datum.datum_id);
  await click(sketchDialog.getByRole("button", { name: "添加圆", exact: true }));
  await sketchDialog.getByLabel("圆 1 半径", { exact: true }).fill("0.3");
  await click(sketchDialog.getByRole("button", { name: "圆 1", exact: true }));
  await sketchDialog.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
  await click(sketchDialog.getByRole("button", { name: "约束选中实体", exact: true }));
  const circlePreview = await ctx.solve(); expect(circlePreview.report.status).toBe("fully_constrained");
  circlePreview.report.plane_frame!.origin_mm.forEach((value, axis) => expect(value).toBeCloseTo(datum.pose.translation_mm[axis], 5));
  await click(sketchDialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const withSketch = await ctx.save(5, ["create_sketch"]), circle = withSketch.sketches.find((item) => item.name === "扫掠端盖关联圆")!;
  const currentCap = withSketch.geometry!.parts[0].topology_refs.find((item) => item.kind === "face" && item.source_keys?.includes(capKey))!;
  await pick(page, withSketch, currentCap, "iso");
  await click(page.locator(".viewport-panel").getByRole("button", { name: "标注选中的 B-rep 面、边或顶点", exact: true }));
  const annotationDialog = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true });
  await annotationDialog.getByRole("combobox", { name: "标注类型", exact: true }).selectOption("linear");
  await annotationDialog.getByRole("textbox", { name: "来源与条款", exact: true }).fill("浏览器明确给定扫掠端盖位置公差");
  await click(annotationDialog.getByRole("button", { name: "暂存标注", exact: true }));
  await click(annotationDialog.locator("footer").getByRole("button", { name: "完成", exact: true }));
  const annotated = await ctx.save(6, ["add_drawing_annotation"]);
  expect(annotated.drawing_annotations[0]).toMatchObject({ brep_source_key: capKey, brep_design_version: 7, topology_origin: null });
  for (const kind of ["profile", "path"] as const) {
    await ctx.open(catalogue[kind].sketch_id);
    await fillCoordinates(sketchDialog, kind === "profile" ? profileRecipe(6) : pathRecipe(12));
    const preview = await ctx.solve(); expect(preview.report.status).toBe("fully_constrained");
    await click(sketchDialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  }
  const current = await ctx.save(7, ["update_sketch", "update_sketch"]), changed = checkSweep(current);
  for (const kind of ["profile", "path"] as const) {
    expect(changed[kind].created_at).toEqual(catalogue[kind].created_at);
    expect(changed[kind].entities.map((item) => item.entity_id)).toEqual(catalogue[kind].entities.map((item) => item.entity_id));
  }
  expect(changed.caps[1].source_keys).toEqual([capKey]);
  const moved = current.part_definitions[0].datums[0], normal = datum.topology_source!.source_plane!.normal;
  expect(moved).toMatchObject({ status: "valid", topology_source: { source_key: capKey, design_version: 8 } });
  moved.pose.translation_mm.forEach((value, axis) => expect(value).toBeCloseTo(datum.pose.translation_mm[axis] + normal[axis] * 4 * normal[2], 5));
  moved.pose.rotation_xyzw.forEach((value, axis) => expect(value).toBeCloseTo(datum.pose.rotation_xyzw[axis], 7));
  const circleReport = current.geometry!.sketch_reports.find((item) => item.sketch_id === circle.sketch_id)!;
  expect(circleReport.status).toBe("fully_constrained");
  circleReport.plane_frame!.origin_mm.forEach((value, axis) => expect(value).toBeCloseTo(moved.pose.translation_mm[axis], 5));
  expect(current.drawing_annotations[0]).toMatchObject({ brep_source_key: capKey, brep_reference_id: changed.caps[1].reference_id, brep_design_version: 8, topology_origin: null });
  await page.reload(); expect(await ctx.read()).toEqual(current); await ctx.open(circle.sketch_id);
  await sketchDialog.locator(".sketch-solve-report").screenshot({ path: test.info().outputPath("solver-weld-sweep-circle-frame-v8.png") });
  await click(sketchDialog.getByLabel("关闭", { exact: true }));
  const latestStep = await ctx.step("solver-weld-sweep-v8.step"); await ctx.pdf("solver-weld-sweep-v8.pdf");
  await annotationUi(page, ctx, current, current, "v8-annotation", false);
  const stale = await page.evaluate(async ({ id, featureId }) => {
    const response = await fetch("/api/v1/projects/" + id + "/tools", { method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 7, arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_feature_parameters", arguments: { feature_id: featureId, parameters: { operation: "add" } } }] } }) });
    return { status: response.status, body: await response.json() };
  }, { id: ctx.projectId, featureId: catalogue.root.feature_id });
  expect(stale.status).toBe(409); expect(stale.body.detail.code).toBe("version_conflict"); expect(await ctx.read()).toEqual(current);
  await ctx.open(catalogue.path.sketch_id); await click(sketchDialog.getByRole("button", { name: "直线 1", exact: true }));
  await sketchDialog.getByLabel("选中实体的约束", { exact: true }).selectOption("length");
  await sketchDialog.getByLabel("新尺寸模式", { exact: true }).selectOption("driving");
  await click(sketchDialog.getByRole("button", { name: "约束选中实体", exact: true }));
  await sketchDialog.getByLabel("约束 3 数值（mm）", { exact: true }).fill("13");
  const failure = await ctx.solve(); expect(failure.report.status).toBe("contradictory"); expect(failure.entities).toEqual([]);
  await click(sketchDialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const failedSave = page.waitForResponse((response) => response.url().endsWith("/projects/" + ctx.projectId + "/tools") && response.request().postDataJSON()?.tool === "apply_design_changes");
  await click(page.getByRole("button", { name: /保存1项修改为新版本/ }));
  const response = await failedSave; expect(response.status()).toBe(422); expect((await response.json()).detail.code).toBe("geometry_failure");
  await expect(page.getByRole("alert")).toContainText("CAD 计算失败；已保留最近有效版本"); expect(await ctx.read()).toEqual(current);
  await page.reload(); const confirmation = page.waitForEvent("dialog"), discard = page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  const prompt = await confirmation; expect(prompt.message()).toBe("放弃已暂存草稿及其撤销历史，并删除本机草稿？"); await prompt.accept(); await discard;
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toHaveCount(0);
  expect(await ctx.step("solver-weld-sweep-after-failure.step")).toEqual(latestStep); expect(await ctx.read()).toEqual(current);
  const document = await ctx.json("solver-weld-sweep-v8.json"), origin = { project_id: current.id, design_version: 8 };
  const imported = await ctx.importJson(document, "solver-weld-sweep-unique.json"), importedCatalogue = checkSweep(imported);
  expect(imported.part_definitions[0].datums[0]).toMatchObject({ status: "valid", pose: moved.pose, topology_source: { source_key: capKey, design_version: 1 } });
  expect(imported.drawing_annotations[0]).toEqual({ ...current.drawing_annotations[0], brep_reference_id: importedCatalogue.caps[1].reference_id, brep_design_version: 1, topology_origin: null });
  await ctx.step("solver-weld-sweep-json-unique.step"); await ctx.pdf("solver-weld-sweep-json-unique.pdf"); await annotationUi(page, ctx, imported, current, "json-unique-annotation", false);
  document.project.sketches.find((sketch) => sketch.sketch_id === catalogue.path.sketch_id)!.created_at = "2026-11-04T03:00:00Z";
  const missing = await ctx.importJson(document, "solver-weld-sweep-missing.json"); checkSweep(missing);
  const missingDatum = missing.part_definitions[0].datums[0]; expect(missingDatum.status).toBe("invalid"); expect(missingDatum.invalid_reason).toContain("missing"); expect(missingDatum.pose).toEqual(moved.pose);
  expect(missing.geometry!.parts[0].topology_refs.every((item) => !item.source_keys?.includes(capKey))).toBe(true);
  const lostCircle = missing.geometry!.sketch_reports.find((item) => item.sketch_id === circle.sketch_id)!;
  expect(lostCircle.plane_frame).toEqual(circleReport.plane_frame); expect(lostCircle.diagnostics).toContain(missingDatum.invalid_reason);
  expect(missing.drawing_annotations[0]).toEqual({ ...current.drawing_annotations[0], topology_origin: origin });
  await ctx.step("solver-weld-sweep-json-missing.step"); await ctx.pdf("solver-weld-sweep-json-missing.pdf"); await annotationUi(page, ctx, missing, current, "json-missing-origin", true);
  const repeated = await ctx.importJson(await ctx.json("solver-weld-sweep-json-missing.json"), "solver-weld-sweep-repeated.json"); checkSweep(repeated);
  expect(repeated.drawing_annotations).toEqual(missing.drawing_annotations); expect(repeated.part_definitions[0].datums[0]).toMatchObject({ status: "invalid", pose: moved.pose });
  await ctx.step("solver-weld-sweep-json-repeated.step"); await annotationUi(page, ctx, repeated, current, "json-repeated-origin", true);
  expect(await ctx.read()).toEqual(current);
  const preserved = await page.evaluate(async (id) => Promise.all([4, 8].map(async (version) => {
    const response = await fetch("/api/v1/projects/" + id + "/export/step?version=" + version, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    return { version, status: response.status, bytes: [...new Uint8Array(await response.arrayBuffer())] };
  })), ctx.projectId);
  for (const result of preserved) {
    expect(result.status).toBe(200); const bytes = Buffer.from(result.bytes); expect(bytes).toEqual(result.version === 4 ? oldStep : latestStep);
    await writeFile(test.info().outputPath("solver-weld-sweep-preserved-v" + result.version + ".step"), bytes);
  }
});
