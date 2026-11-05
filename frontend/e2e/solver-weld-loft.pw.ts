import { expect, test, type Page, type Locator } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import * as THREE from "three";
import { parseProject, sketchSchema, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

const GAP = 0.5e-6;

async function begin(page: Page, mode: string) {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.3 solver 焊接放样 " + mode);
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.3 solver 焊接放样 " + mode);
  const projectId = await page.getByLabel("切换项目").inputValue(), projects: Project[] = [], writes: unknown[] = [];
  const read = async (id = projectId) => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed ${response.status}`); return response.json();
  }, id));
  const record = async (project: Project) => {
    projects.push(project); await writeFile(test.info().outputPath("solver-weld-loft-version-chain.json"), JSON.stringify({ projects, writes }, null, 2));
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
    await writeFile(test.info().outputPath(`solver-weld-loft-preview-${reply!.version}-${preview.report.status}.json`), JSON.stringify(preview, null, 2));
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

async function pick(page: Page, project: Project, reference: BrepReference, preset: "top" | "right") {
  await click(page.getByRole("button", { name: preset === "top" ? "顶" : "右", exact: true }));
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


async function createSection(page: Page, ctx: Awaited<ReturnType<typeof begin>>, index: number) {
  await ctx.open();
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(dialog.getByRole("button", { name: "新建草图", exact: true }));
  await dialog.getByLabel("草图名称", { exact: true }).fill("四线焊接截面 " + index);
  await dialog.getByLabel("草图原点 Z", { exact: true }).fill(String(8 * index));
  for (let count = 0; count < 4; count++) await click(dialog.getByRole("button", { name: "添加直线", exact: true }));
  const points = [[0, 0], [10, 0], [10, 8], [0, 8]];
  for (let line = 0; line < 4; line++) {
    const start = points[line], end = line === 0 ? [10 - GAP, 0] : points[(line + 1) % 4];
    for (const [name, values] of [["起点", start], ["终点", end]] as const)
      for (let axis = 0; axis < 2; axis++) {
        const field = dialog.getByLabel("直线 " + (line + 1) + " " + name + " " + ["X", "Y"][axis], { exact: true });
        await expect(field).toBeVisible(); await expect(field).toBeEnabled(); await field.fill(String(values[axis]));
      }
    await click(dialog.getByRole("button", { name: "直线 " + (line + 1), exact: true }));
    const kind = dialog.getByLabel("选中实体的约束", { exact: true }); await expect(kind).toBeEnabled(); await kind.selectOption("fixed");
    await click(dialog.getByRole("button", { name: "约束选中实体", exact: true }));
  }
  const preview = await ctx.solve();
  expect(preview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 1, closed_wire_count: 1 });
  expect(preview.entities).toHaveLength(4);
  await click(dialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const project = await ctx.save(index + 1, ["create_sketch"]);
  expect(project.features).toHaveLength(0); expect(project.sketches).toHaveLength(index + 1);
  const sketch = project.sketches.find((item) => item.name === "四线焊接截面 " + index)!;
  expect(sketch).toBeDefined(); expect(sketch.origin).toEqual([0, 0, 8 * index]);
  expect(sketch.entities).toHaveLength(4); expect(sketch.constraints).toHaveLength(4);
  expect(sketch.entities.every((entity) => entity.type === "line" && !entity.construction)).toBe(true);
  expect(sketch.constraints.every((constraint) => constraint.kind === "fixed")).toBe(true);
  const line = sketch.entities[0]; expect(line.type).toBe("line");
  if (line.type === "line") expect(10 - line.end[0]).toBeCloseTo(GAP, 12);
  return sketch;
}

for (const ruled of [false, true]) {
  const mode = ruled ? "ruled" : "smooth";
  test("solver welded " + mode + " loft can first be created from two UI sections", async ({ page }) => {
    const ctx = await begin(page, mode), sections = [];
    for (const index of [0, 1]) {
      if (process.env.STRUCTURE_E2E_LOFT_ENTRY_ONLY !== "1") {
        await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
        const emptyDialog = page.getByRole("dialog", { name: "添加参数化特征", exact: true });
        await expect(emptyDialog.getByLabel("特征类型").locator('option[value="loft"]')).toHaveCount(0);
        await click(emptyDialog.getByLabel("关闭", { exact: true }));
      }
      sections.push(await createSection(page, ctx, index));
    }
    const saved = await ctx.read(); expect(saved.current_version).toBe(3); expect(saved.features).toHaveLength(0);
    await page.reload(); expect(await ctx.read()).toEqual(saved);
    await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
    const dialog = page.getByRole("dialog", { name: "添加参数化特征", exact: true }); await expect(dialog).toBeVisible();
    const type = dialog.getByLabel("特征类型"); await expect(type).toBeVisible(); await expect(type).toBeEnabled();
    const options = await type.locator("option").evaluateAll((items) => items.map((item) => ({ value: (item as HTMLOptionElement).value, label: item.textContent })));
    await writeFile(test.info().outputPath("solver-weld-loft-entry-options.json"), JSON.stringify({ mode, saved_version: 3, section_ids: sections.map((item) => item.sketch_id), options }, null, 2));
    await dialog.screenshot({ path: test.info().outputPath("solver-weld-loft-entry.png") });
    await expect(type.locator('option[value="loft"]')).toHaveCount(1);
    // This dedicated baseline stops before the new backend provenance is available.
    if (process.env.STRUCTURE_E2E_LOFT_ENTRY_ONLY === "1") return;
    await type.selectOption("loft");
    await dialog.getByLabel("特征名称", { exact: true }).fill("四线焊接放样 " + mode);
    await dialog.getByLabel("放样截面 ID（逗号分隔）", { exact: true }).fill(sections.map((item) => item.sketch_id).join(", "));
    await dialog.getByLabel("直纹", { exact: true }).selectOption(String(ruled));
    await click(dialog.getByRole("button", { name: "暂存特征", exact: true }));
    const original = await ctx.save(3, ["create_feature"]);
    expect(original.current_version).toBe(4); expect(original.features).toHaveLength(1);
    expect(original.features[0]).toMatchObject({ type: "loft", depends_on: [], parameters: {
      section_sketch_ids: sections.map((item) => item.sketch_id), ruled, operation: "add" } });
    expect(original.geometry).toMatchObject({ design_version: 4, exact: { valid: true, solid_count: 1 } });
    const oldStep = await ctx.step("solver-weld-loft-" + mode + "-v4.step");
    await completeLoftFlow(page, ctx, original, oldStep, mode);
  });
}

function sourceKey(origin: unknown[]) { return "topo_" + createHash("sha256").update(JSON.stringify(origin)).digest("hex"); }

function checkLoft(project: Project, width: number, depth: number, height: number) {
  expect(project.geometry).toMatchObject({ design_version: project.current_version, exact: { valid: true, solid_count: 1 } });
  expect(Math.abs(project.geometry!.exact.volume_mm3 - width * depth * height)).toBeLessThan(1e-4);
  const root = project.features.find((item) => item.type === "loft")!, ids = root.parameters.section_sketch_ids as string[];
  expect(ids).toHaveLength(2);
  const refs = project.geometry!.parts[0].topology_refs, caps: BrepReference[] = [], boundaries: BrepReference[] = [];
  for (let index = 0; index < 2; index++) {
    const section = project.sketches.find((item) => item.sketch_id === ids[index])!;
    const origin = ["loft", root.feature_id, section.sketch_id, [root.created_at, section.created_at]];
    for (const [kind, role] of [["face", ["cap", index === 0 ? "start" : "end"]],
      ...section.entities.map((entity) => ["edge", ["section", section.sketch_id, "entity", entity.entity_id, "boundary"]])] as [string, unknown[]][]) {
      const key = sourceKey([...origin, ...role]), matches = refs.filter((item) => item.kind === kind && item.source_keys?.includes(key));
      expect(matches, "Expected actual formal source " + key).toHaveLength(1);
      expect(matches[0]).toMatchObject({ source_status: "unique", selectable: true, design_version: project.current_version });
      expect(matches[0].source_keys).toEqual([key]);
      if (kind === "face") caps.push(matches[0]); else boundaries.push(matches[0]);
    }
  }
  expect(caps).toHaveLength(2); expect(boundaries).toHaveLength(8);
  expect(caps.every((item) => item.geometry_type === "PLANE")).toBe(true);
  const vertices = refs.filter((item) => item.kind === "vertex");
  expect(vertices).toHaveLength(8); expect(vertices.every((item) => item.source_status === "untracked" && item.selectable && !item.source_keys?.length)).toBe(true);
  expect(boundaries.every((item) => item.derived_points.every((point) => point.source_status !== "unique"))).toBe(true);
  const trajectories = refs.filter((item) => item.kind === "edge" && !boundaries.includes(item));
  expect(trajectories).toHaveLength(4);
  expect(trajectories.every((item) => item.source_status === "ambiguous" && item.selectable && !!item.source_keys?.length)).toBe(true);
  return { refs, caps, boundaries, vertices, trajectories };
}

async function annotationUi(page: Page, ctx: Awaited<ReturnType<typeof begin>>, project: Project, source: Project, mode: string, label: string, foreign: boolean) {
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
  const name = "solver-weld-loft-" + mode + "-" + label;
  await writeFile(test.info().outputPath(name + "-bounds.json"), JSON.stringify(bounds, null, 2));
  await dialog.screenshot({ path: test.info().outputPath(name + ".png") });
  await click(dialog.locator("footer").getByRole("button", { name: "完成", exact: true }));
  await page.reload(); expect(await ctx.read(project.id)).toEqual(project);
}

async function completeLoftFlow(page: Page, ctx: Awaited<ReturnType<typeof begin>>, original: Project, oldStep: Buffer, mode: string) {
  const catalogue = checkLoft(original, 10, 8, 8), root = original.features[0], ids = root.parameters.section_sketch_ids as string[];
  const endCap = catalogue.caps[1], capKey = endCap.source_keys![0], name = "solver-weld-loft-" + mode + "-";
  const vertex = catalogue.vertices.find((item) => item.point_mm[2] > 7.9 && item.point_mm[0] < 1e-5 && item.point_mm[1] < 1e-5)!;
  await pick(page, original, vertex, "top");
  await expect(page.getByRole("button", { name: "从选中顶点创建点基准", exact: true })).toBeDisabled();
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath(name + "vertex-untracked.png") });
  const rim = catalogue.boundaries.find((item) => item.point_mm[2] > 7.9 && item.point_mm[1] < 1e-5)!;
  await pick(page, original, rim, "top");
  for (const index of [1, 2]) await expect(page.getByRole("button", { name: "派生端点 " + index, exact: true })).toBeDisabled();
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath(name + "boundary-endpoints-nonunique.png") });
  const trajectory = catalogue.trajectories.find((item) => item.point_mm[0] > 9.9 && item.point_mm[1] < 1e-5)!;
  await pick(page, original, trajectory, "right");
  await expect(page.locator(".topology-selection-panel")).toContainText("来源不唯一");
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath(name + "trajectory-ambiguous.png") });
  await pick(page, original, endCap, "top"); await ctx.open(ids[0]);
  const sketchDialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(sketchDialog.getByRole("button", { name: "从选中面建立基准", exact: true }));
  await click(sketchDialog.getByLabel("关闭", { exact: true }));
  const withDatum = await ctx.save(4, ["create_datum"]), definition = withDatum.part_definitions[0], datum = definition.datums[0];
  expect(datum).toMatchObject({ status: "valid", topology_source: { source_key: capKey, design_version: 5 } });
  datum.pose.translation_mm.forEach((value, axis) => expect(value).toBeCloseTo([5, 4, 8][axis], 5));
  await ctx.open(); await click(sketchDialog.getByRole("button", { name: "新建草图", exact: true }));
  await sketchDialog.getByLabel("草图名称", { exact: true }).fill("端盖关联检查圆");
  await sketchDialog.getByLabel("草图局部基准面", { exact: true }).selectOption(definition.definition_id + "|" + datum.datum_id);
  await click(sketchDialog.getByRole("button", { name: "添加圆", exact: true }));
  await sketchDialog.getByLabel("圆 1 半径", { exact: true }).fill("0.3");
  await click(sketchDialog.getByRole("button", { name: "圆 1", exact: true }));
  await sketchDialog.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
  await click(sketchDialog.getByRole("button", { name: "约束选中实体", exact: true }));
  const circlePreview = await ctx.solve(); expect(circlePreview.report.status).toBe("fully_constrained");
  circlePreview.report.plane_frame!.origin_mm.forEach((value, axis) => expect(value).toBeCloseTo(datum.pose.translation_mm[axis], 5));
  await click(sketchDialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const withSketch = await ctx.save(5, ["create_sketch"]), circle = withSketch.sketches.find((item) => item.name === "端盖关联检查圆")!;
  expect(circle).toMatchObject({ datum_definition_id: definition.definition_id, datum_id: datum.datum_id });
  const currentCap = withSketch.geometry!.parts[0].topology_refs.find((item) => item.kind === "face" && item.source_keys?.includes(capKey))!;
  await pick(page, withSketch, currentCap, "top");
  await click(page.locator(".viewport-panel").getByRole("button", { name: "标注选中的 B-rep 面、边或顶点", exact: true }));
  const annotationDialog = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true }); await expect(annotationDialog).toBeVisible();
  await annotationDialog.getByRole("combobox", { name: "标注类型", exact: true }).selectOption("linear");
  await annotationDialog.getByRole("textbox", { name: "来源与条款", exact: true }).fill("浏览器明确给定 " + mode + " 放样端盖位置公差");
  await click(annotationDialog.getByRole("button", { name: "暂存标注", exact: true }));
  await click(annotationDialog.locator("footer").getByRole("button", { name: "完成", exact: true }));
  const annotated = await ctx.save(6, ["add_drawing_annotation"]);
  expect(annotated.drawing_annotations[0]).toMatchObject({ brep_source_key: capKey, brep_design_version: 7, topology_origin: null });
  for (let section = 0; section < 2; section++) {
    await ctx.open(ids[section]);
    const points = [[0, 0], [12, 0], [12, 9], [0, 9]];
    for (let index = 0; index < 4; index++) for (const [field, point] of [["起点", points[index]], ["终点", index === 0 ? [12 - GAP, 0] : points[(index + 1) % 4]]] as const)
      for (let axis = 0; axis < 2; axis++) await sketchDialog.getByLabel("直线 " + (index + 1) + " " + field + " " + ["X", "Y"][axis], { exact: true }).fill(String(point[axis]));
    if (section === 1) await sketchDialog.getByLabel("草图原点 Z", { exact: true }).fill("11");
    const preview = await ctx.solve(); expect(preview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 1, closed_wire_count: 1 });
    await click(sketchDialog.getByRole("button", { name: "暂存草图修改", exact: true }));
    if (section === 0) {
      expect(await ctx.read()).toEqual(annotated);
      await click(page.getByRole("button", { name: "撤销已暂存草稿", exact: true }));
      await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toHaveCount(0);
      await click(page.getByRole("button", { name: "重做已暂存草稿", exact: true }));
      await page.reload(); await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toBeEnabled();
      expect(await ctx.read()).toEqual(annotated);
    }
  }
  const current = await ctx.save(7, ["update_sketch", "update_sketch"]); checkLoft(current, 12, 9, 11);
  for (const id of ids) {
    const before = original.sketches.find((item) => item.sketch_id === id)!, after = current.sketches.find((item) => item.sketch_id === id)!;
    expect(after.created_at).toBe(before.created_at); expect(after.entities.map((item) => item.entity_id)).toEqual(before.entities.map((item) => item.entity_id));
  }
  const recovered = current.geometry!.parts[0].topology_refs.filter((item) => item.kind === "face" && item.source_keys?.includes(capKey));
  expect(recovered).toHaveLength(1);
  const moved = current.part_definitions[0].datums[0]; expect(moved.datum_id).toBe(datum.datum_id); expect(moved.status).toBe("valid");
  expect(moved.topology_source).toMatchObject({ source_key: capKey, reference_id: recovered[0].reference_id, design_version: 8 });
  moved.pose.translation_mm.forEach((value, axis) => expect(value).toBeCloseTo([5, 4, 11][axis], 5));
  expect(moved.pose.rotation_xyzw).toEqual(datum.pose.rotation_xyzw);
  const circleReport = current.geometry!.sketch_reports.find((item) => item.sketch_id === circle.sketch_id)!;
  expect(circleReport.status).toBe("fully_constrained");
  circleReport.plane_frame!.origin_mm.forEach((value, axis) => expect(value).toBeCloseTo([5, 4, 11][axis], 5));
  expect(current.drawing_annotations[0]).toMatchObject({ annotation_id: annotated.drawing_annotations[0].annotation_id,
    brep_source_key: capKey, brep_reference_id: recovered[0].reference_id, brep_design_version: 8, topology_origin: null });
  await page.reload(); expect(await ctx.read()).toEqual(current); await ctx.open(circle.sketch_id);
  await expect(page.locator(".sketch-solve-report")).toContainText("全局平面原点：5.00, 4.00, 11.00 mm");
  await sketchDialog.locator(".sketch-solve-report").screenshot({ path: test.info().outputPath(name + "circle-frame-v8.png") });
  await click(sketchDialog.getByLabel("关闭", { exact: true }));
  const latestStep = await ctx.step(name + "v8.step"); await ctx.pdf(name + "v8.pdf");
  await annotationUi(page, ctx, current, current, mode, "v8-annotation", false);
  const stale = await page.evaluate(async ({ id, featureId, ruled }) => {
    const response = await fetch("/api/v1/projects/" + id + "/tools", { method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 7, arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_feature_parameters", arguments: { feature_id: featureId, parameters: { ruled } } }] } }) });
    return { status: response.status, body: await response.json() };
  }, { id: ctx.projectId, featureId: root.feature_id, ruled: !root.parameters.ruled });
  expect(stale.status).toBe(409); expect(stale.body.detail.code).toBe("version_conflict"); expect(await ctx.read()).toEqual(current);
  await ctx.open(ids[0]); await click(sketchDialog.getByRole("button", { name: "直线 1", exact: true }));
  await sketchDialog.getByLabel("选中实体的约束", { exact: true }).selectOption("length");
  await sketchDialog.getByLabel("新尺寸模式", { exact: true }).selectOption("driving");
  await click(sketchDialog.getByRole("button", { name: "约束选中实体", exact: true }));
  await sketchDialog.getByLabel("约束 5 数值（mm）", { exact: true }).fill("13");
  const failure = await ctx.solve(); expect(failure.report.status).toBe("contradictory"); expect(failure.entities).toEqual([]);
  await click(sketchDialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const failedSave = page.waitForResponse((response) => response.url().endsWith("/projects/" + ctx.projectId + "/tools") && response.request().postDataJSON()?.tool === "apply_design_changes");
  await click(page.getByRole("button", { name: /保存1项修改为新版本/ }));
  const response = await failedSave; expect(response.status()).toBe(422); expect((await response.json()).detail.code).toBe("geometry_failure");
  await expect(page.getByRole("alert")).toContainText("CAD 计算失败；已保留最近有效版本"); expect(await ctx.read()).toEqual(current);
  await page.reload(); const confirmation = page.waitForEvent("dialog"), discard = page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  const prompt = await confirmation; expect(prompt.message()).toBe("放弃已暂存草稿及其撤销历史，并删除本机草稿？"); await prompt.accept(); await discard;
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toHaveCount(0);
  expect(await ctx.step(name + "after-failure.step")).toEqual(latestStep); expect(await ctx.read()).toEqual(current);
  const document = await ctx.json(name + "v8.json"), origin = { project_id: current.id, design_version: 8 };
  const imported = await ctx.importJson(document, "solver-weld-loft-unique.json"); checkLoft(imported, 12, 9, 11);
  const importedDatum = imported.part_definitions[0].datums[0], importedCap = imported.geometry!.parts[0].topology_refs.find((item) => item.source_keys?.includes(capKey))!;
  expect(importedDatum).toMatchObject({ status: "valid", pose: moved.pose, topology_source: { source_key: capKey, design_version: 1 } });
  expect(imported.drawing_annotations[0]).toEqual({ ...current.drawing_annotations[0], brep_reference_id: importedCap.reference_id, brep_design_version: 1, topology_origin: null });
  expect(imported.geometry!.sketch_reports.find((item) => item.sketch_id === circle.sketch_id)!.plane_frame).toEqual(circleReport.plane_frame);
  await ctx.step(name + "json-unique.step"); await ctx.pdf(name + "json-unique.pdf"); await annotationUi(page, ctx, imported, current, mode, "json-unique-annotation", false);
  document.project.sketches.find((item) => item.sketch_id === ids[1])!.created_at = "2026-11-04T03:00:00Z";
  const missing = await ctx.importJson(document, "solver-weld-loft-missing.json"); checkLoft(missing, 12, 9, 11);
  const missingDatum = missing.part_definitions[0].datums[0]; expect(missingDatum.status).toBe("invalid"); expect(missingDatum.invalid_reason).toContain("missing");
  expect(missingDatum.pose).toEqual(moved.pose); expect(missing.geometry!.parts[0].topology_refs.every((item) => !item.source_keys?.includes(capKey))).toBe(true);
  const lostCircleReport = missing.geometry!.sketch_reports.find((item) => item.sketch_id === circle.sketch_id)!;
  expect(lostCircleReport.plane_frame).toEqual(circleReport.plane_frame);
  expect(lostCircleReport.diagnostics).toContain(missingDatum.invalid_reason);
  expect(missing.drawing_annotations[0]).toEqual({ ...current.drawing_annotations[0], topology_origin: origin });
  await ctx.step(name + "json-missing.step"); await ctx.pdf(name + "json-missing.pdf"); await annotationUi(page, ctx, missing, current, mode, "json-missing-origin", true);
  const repeatedDocument = await ctx.json(name + "json-missing.json"), repeated = await ctx.importJson(repeatedDocument, "solver-weld-loft-repeated.json");
  checkLoft(repeated, 12, 9, 11); expect(repeated.drawing_annotations).toEqual(missing.drawing_annotations);
  expect(repeated.part_definitions[0].datums[0]).toMatchObject({ status: "invalid", pose: moved.pose });
  await ctx.step(name + "json-repeated.step"); await annotationUi(page, ctx, repeated, current, mode, "json-repeated-origin", true);
  expect(await ctx.read()).toEqual(current);
  const preserved = await page.evaluate(async (id) => Promise.all([4, 8].map(async (version) => {
    const response = await fetch("/api/v1/projects/" + id + "/export/step?version=" + version, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    return { version, status: response.status, bytes: [...new Uint8Array(await response.arrayBuffer())] };
  })), ctx.projectId);
  for (const result of preserved) {
    expect(result.status).toBe(200); const bytes = Buffer.from(result.bytes); expect(bytes).toEqual(result.version === 4 ? oldStep : latestStep);
    await writeFile(test.info().outputPath(name + "preserved-v" + result.version + ".step"), bytes);
  }
}
