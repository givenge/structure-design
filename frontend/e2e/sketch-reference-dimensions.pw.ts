import { test, expect, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, referenceDimensionKinds, sketchPreviewSchema, type Project, type SketchPreview } from "../src/schema";

async function begin(page: Page, name: string) {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill(name); await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText(name);
  const projectId = await page.getByLabel("切换项目").inputValue();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed ${response.status}`); return response.json();
  }, projectId));
  const save = async (version: number) => {
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version);
  };
  const canvas = page.getByRole("application", { name: "草图画布" });
  const open = async (sketchId?: string) => {
    await page.getByRole("button", { name: /^草图/ }).click();
    if (sketchId) await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  };
  const value = (index: number, angular = false) => page.getByLabel(`约束 ${index} 数值（${angular ? "°" : "mm"}）`, { exact: true });
  const measured = (index: number) => page.getByLabel(`约束 ${index} 参考实测`, { exact: true });
  const mode = (index: number) => page.getByLabel(`约束 ${index} 模式`, { exact: true });
  const kind = (index: number) => page.getByLabel(`约束 ${index} 类型`, { exact: true });
  const previews: SketchPreview[] = [], inputs: any[] = [];
  const solve = async () => {
    let reply: { status: number; body: string; version: number } | undefined, failure: unknown;
    await expect.poll(async () => {
      try {
        const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await page.getByRole("button", { name: "求解草稿", exact: true }).click();
        const response = await wait, input = response.request().postDataJSON(); inputs.push(input);
        reply = { status: response.status(), body: await response.text(), version: input.expected_version };
        return reply.status !== 429 || JSON.parse(reply.body).detail?.code !== "sketch_preview_busy";
      } catch (error) { failure = error; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure;
    expect(reply!.status, reply!.body).toBe(200);
    const preview = sketchPreviewSchema.parse(JSON.parse(reply!.body).result);
    expect(preview.source_version).toBe(reply!.version); previews.push(preview);
    await writeFile(test.info().outputPath("reference-previews.json"), JSON.stringify({ previews, inputs }, null, 2));
    return preview;
  };
  const constrain = async (type: string, labels: string[], nominal?: number, reference = false) => {
    await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    for (let index = 0; index < labels.length; index++) {
      const target = canvas.getByRole("button", { name: labels[index], exact: true });
      await target.focus(); await target.press(index ? "Shift+Enter" : "Enter"); await expect(target).toHaveAttribute("aria-pressed", "true");
    }
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption(type);
    if (referenceDimensionKinds.some((kind) => kind === type)) await page.getByLabel("新尺寸模式", { exact: true }).selectOption(reference ? "reference" : "driving");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
    const count = await page.locator(".sketch-constraint-list .sketch-item").count();
    await expect(kind(count)).toHaveValue(type);
    if (nominal !== undefined) await value(count, ["angle", "orientation", "arc_angle"].includes(type)).fill(String(nominal));
    if (reference) { await expect(mode(count)).toHaveValue("reference"); await expect(measured(count)).toHaveAttribute("readonly", ""); }
    return count;
  };
  const adoptAndStage = async () => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  };
  const downloadStep = async (name: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download"); await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const bytes = await readFile((await (await wait).path())!); expect(bytes.toString()).toContain("ISO-10303-21");
    await writeFile(test.info().outputPath(name), bytes); return bytes;
  };
  const measurement = (preview: SketchPreview, index: number) => {
    const constraint = inputs.at(-1).arguments.sketch.constraints[index - 1];
    expect(constraint).toMatchObject({ driving: false, value: null });
    const measured = preview.report.reference_dimensions.find((item) => item.constraint_id === constraint.constraint_id)!;
    expect(measured.kind).toBe(constraint.kind); return measured.value;
  };
  return { projectId, read, save, canvas, open, value, measured, mode, kind, solve, constrain, adoptAndStage, downloadStep, measurement, previews, inputs };
}
function box(project: Project, width: number, height: number) {
  expect(project.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(project.geometry!.exact!.volume_mm3).toBeCloseTo(width * height * 4, 5);
  project.geometry!.bounding_box.min.forEach((value) => expect(value).toBeCloseTo(0, 5));
  project.geometry!.bounding_box.max.forEach((value, axis) => expect(value).toBeCloseTo([width, height, 4][axis], 5));
}

async function checkLabelBounds(page: Page, expected: number, name: string) {
  const bounds = await page.getByRole("application", { name: "草图画布" }).locator(".sketch-dimension").evaluateAll((nodes) => {
    const box = (element: Element) => { const value = element.getBoundingClientRect(); return { left: value.left, right: value.right, top: value.top, bottom: value.bottom }; };
    return { svg: box(nodes[0].closest("svg")!), labels: nodes.map((node) => ({ name: node.getAttribute("aria-label"), rect: box(node.querySelector("rect")!), text: box(node.querySelector("text")!) })) };
  });
  expect(bounds.labels).toHaveLength(expected);
  bounds.labels.forEach((label, index) => {
    for (const item of [label.rect, label.text]) {
      expect(item.left, label.name!).toBeGreaterThanOrEqual(bounds.svg.left - 0.01); expect(item.right, label.name!).toBeLessThanOrEqual(bounds.svg.right + 0.01);
      expect(item.top, label.name!).toBeGreaterThanOrEqual(bounds.svg.top - 0.01); expect(item.bottom, label.name!).toBeLessThanOrEqual(bounds.svg.bottom + 0.01);
    }
    for (const other of bounds.labels.slice(0, index))
      expect(label.rect.right <= other.rect.left || other.rect.right <= label.rect.left || label.rect.bottom <= other.rect.top || other.rect.bottom <= label.rect.top,
        `${label.name} overlaps ${other.name}`).toBe(true);
  });
  await writeFile(test.info().outputPath(name), JSON.stringify(bounds, null, 2));
}

test("reference dimensions preserve rectangle material, signed and zero values, mode changes and versioned failure protection", async ({ page }) => {
  const ctx = await begin(page, "P9.5 参考尺寸矩形验收");
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  const feature = page.getByRole("dialog", { name: "添加参数化特征" });
  await feature.getByLabel("特征名称").fill("参考尺寸矩形实体");
  await feature.getByRole("combobox", { name: "草图轮廓", exact: true }).selectOption("rectangle");
  await feature.getByLabel("宽度").fill("20"); await feature.getByLabel("高度").fill("10");
  await feature.getByLabel("拉伸/切除长度").fill("4");
  await feature.getByRole("button", { name: "暂存特征", exact: true }).click(); await ctx.save(2);
  const original = await ctx.read(), originalSketch = original.sketches[0], sketchId = originalSketch.sketch_id;
  box(original, 20, 10); await ctx.open(sketchId);
  const lines = [1, 2, 3, 4].map((index) => `草图实体 ${index} 直线`);
  await ctx.constrain("fixed_point", [lines[0]], 0);
  for (let index = 0; index < 4; index++) {
    await ctx.constrain("coincident", [lines[index], lines[(index + 1) % 4]]);
    await ctx.constrain(index % 2 ? "vertical" : "horizontal", [lines[index]]);
  }
  await ctx.constrain("length", [lines[0]], 20); await ctx.constrain("length", [lines[1]], 10);
  const beforeReferences = await ctx.solve(); expect(beforeReferences.report.degrees_of_freedom).toBe(0);
  await ctx.constrain("length", [lines[0]], undefined, true);
  await ctx.constrain("horizontal_distance", [lines[1], lines[3]], undefined, true);
  await ctx.constrain("vertical_distance", [lines[2], lines[0]], undefined, true);
  await ctx.constrain("distance", [lines[0], lines[1]], undefined, true);
  await ctx.constrain("orientation", [lines[0]], undefined, true);
  await ctx.constrain("angle", [lines[0], lines[1]], undefined, true);
  const withReferences = await ctx.solve();
  expect(withReferences.report).toMatchObject({ degrees_of_freedom: beforeReferences.report.degrees_of_freedom,
    redundant_constraints: beforeReferences.report.redundant_constraints, entity_count: 4, constraint_count: 17, wire_count: 1, closed_wire_count: 1 });
  expect(withReferences.entities).toEqual(beforeReferences.entities);
  for (const [index, expected] of [[12, 20], [13, -20], [14, -10], [15, 0], [16, 0], [17, -90]]) {
    expect(ctx.measurement(withReferences, index)).toBeCloseTo(expected, 5);
    expect(parseFloat(await ctx.measured(index).inputValue())).toBeCloseTo(expected, 5);
  }
  await ctx.mode(15).selectOption("driving"); await expect(ctx.value(15)).toHaveValue("");
  await expect(page.getByRole("alert")).toContainText("明确输入数值");
  await ctx.mode(15).selectOption("reference"); await expect(ctx.measured(12)).toHaveValue("未求解");
  await ctx.solve(); await page.getByRole("button", { name: "适合草图", exact: true }).click();
  const zero = ctx.canvas.getByRole("button", { name: "草图标注 15 REF 间距 0 mm", exact: true }); await expect(zero).toBeVisible();
  const bounds = await zero.evaluate((node) => {
    const box = (element: Element) => { const value = element.getBoundingClientRect(); return { left: value.left, right: value.right, top: value.top, bottom: value.bottom }; };
    return { svg: box(node.closest("svg")!), text: box(node.querySelector("text")!), rect: box(node.querySelector("rect")!) };
  });
  for (const item of [bounds.text, bounds.rect]) {
    expect(item.left).toBeGreaterThanOrEqual(bounds.svg.left - 0.01); expect(item.right).toBeLessThanOrEqual(bounds.svg.right + 0.01);
    expect(item.top).toBeGreaterThanOrEqual(bounds.svg.top - 0.01); expect(item.bottom).toBeLessThanOrEqual(bounds.svg.bottom + 0.01);
  }
  await writeFile(test.info().outputPath("reference-zero-bounds.json"), JSON.stringify(bounds, null, 2));
  await checkLabelBounds(page, 17, "reference-rectangle-preview-label-bounds.json");
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("reference-rectangle-preview.png") });
  await ctx.adoptAndStage(); await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.reload(); await expect(page.getByRole("button", { name: "重做已暂存草稿", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click(); await ctx.save(3);
  const saved20 = await ctx.read(); box(saved20, 20, 10); const oldStep = await ctx.downloadStep("reference-rectangle-v3.step");
  await page.reload(); await ctx.open(sketchId); await expect(ctx.measured(12)).toHaveValue("20 mm");
  await ctx.value(10).fill("28"); await ctx.value(11).fill("14");
  await expect(ctx.measured(12)).toHaveValue("未求解");
  const changed = await ctx.solve();
  for (const [index, expected] of [[12, 28], [13, -28], [14, -14], [15, 0], [16, 0], [17, -90]]) expect(ctx.measurement(changed, index)).toBeCloseTo(expected, 5);
  await ctx.mode(12).selectOption("driving"); await expect(ctx.value(12)).toHaveValue("28");
  const duplicated = await ctx.solve(); expect(duplicated.report.reference_dimensions).toHaveLength(5);
  expect(duplicated.report.redundant_constraints).toBe(changed.report.redundant_constraints + 1);
  await ctx.mode(12).selectOption("reference"); await ctx.solve(); await ctx.adoptAndStage(); await ctx.save(4);
  const saved = await ctx.read(); box(saved, 28, 14);
  const savedSketch = saved.sketches[0]; expect(savedSketch.created_at).toBe(originalSketch.created_at);
  expect(savedSketch.entities.map((item) => item.entity_id)).toEqual(originalSketch.entities.map((item) => item.entity_id));
  expect(savedSketch.constraints.filter((item) => !item.driving)).toHaveLength(6);
  expect(savedSketch.constraints.filter((item) => !item.driving).every((item) => item.value === null)).toBe(true);
  const step = await ctx.downloadStep("reference-rectangle-v4.step");
  const history = await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}/export/step?version=3`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    return { status: response.status, bytes: [...new Uint8Array(await response.arrayBuffer())] };
  }, ctx.projectId);
  expect(history.status).toBe(200); expect(Buffer.from(history.bytes)).toEqual(oldStep);
  const invalid = structuredClone(savedSketch); invalid.constraints[11].value = 0;
  const rejected = await page.evaluate(async ({ id, sketch }) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 4,
        arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_sketch", arguments: { sketch } }] } }) });
    return { status: response.status, body: await response.json() };
  }, { id: ctx.projectId, sketch: invalid });
  expect(rejected.status).toBe(422); expect(rejected.body.detail.code).toBe("invalid_parameters"); expect(await ctx.read()).toEqual(saved);
  await page.reload(); await ctx.open(sketchId); await expect(ctx.measured(12)).toHaveValue("28 mm");
  await ctx.constrain("length", [lines[0]], 29);
  const failure = await ctx.solve(); expect(failure.report.status).toBe("contradictory");
  expect(failure.entities).toEqual([]); expect(failure.report.reference_dimensions).toEqual([]);
  await expect(ctx.measured(12)).toHaveValue("未求解");
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  const failedSave = page.waitForResponse((response) => response.url().endsWith(`/projects/${ctx.projectId}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存1项修改为新版本/ }).click();
  const failedResponse = await failedSave; expect(failedResponse.status()).toBe(422);
  expect((await failedResponse.json()).detail.code).toBe("geometry_failure");
  await expect(page.getByRole("alert")).toContainText("CAD 计算失败；已保留最近有效版本");
  expect(await ctx.read()).toEqual(saved); await page.reload();
  await expect(page.getByRole("button", { name: "放弃未保存修改", exact: true })).toBeVisible();
  const dialog = page.waitForEvent("dialog");
  const discarded = page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  const confirmation = await dialog; expect(confirmation.type()).toBe("confirm");
  expect(confirmation.message()).toBe("放弃已暂存草稿及其撤销历史，并删除本机草稿？");
  await confirmation.accept(); await discarded;
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toHaveCount(0);
  expect(await ctx.downloadStep("reference-rectangle-after-failure.step")).toEqual(step);
  await page.reload(); await ctx.open(sketchId); await expect(ctx.measured(12)).toHaveValue("28 mm");
  await checkLabelBounds(page, 17, "reference-rectangle-saved-label-bounds.json");
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("reference-rectangle-saved.png") });
});

test("reference measurements use real full circles and directed arcs while construction-only reload remains geometry-free", async ({ page }) => {
  const ctx = await begin(page, "P9.5 参考圆弧和点验收"); await ctx.open();
  await page.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByRole("button", { name: "添加参考点", exact: true }).click();
  await page.getByRole("button", { name: "添加参考点", exact: true }).click();
  await page.getByRole("button", { name: "添加圆", exact: true }).click();
  await page.getByLabel("圆 3 半径", { exact: true }).fill("3"); await page.getByLabel("圆 3 构造几何", { exact: true }).check();
  await page.getByRole("button", { name: "添加圆弧", exact: true }).click();
  for (const [label, value] of Object.entries({ "起点 X": 5, "起点 Y": 20, "经过点 X": 0, "经过点 Y": 25, "终点 X": -5, "终点 Y": 20 }))
    await page.getByLabel(`圆弧 4 ${label}`, { exact: true }).fill(String(value));
  await page.getByLabel("圆弧 4 构造几何", { exact: true }).check();
  const labels = ["草图实体 1 参考点", "草图实体 2 参考点", "草图实体 3 圆", "草图实体 4 圆弧"];
  for (const label of labels) await ctx.constrain("fixed", [label]);
  const baseline = await ctx.solve(); expect(baseline.report).toMatchObject({ degrees_of_freedom: 0, wire_count: 0, redundant_constraints: 0 });
  await ctx.constrain("distance", labels.slice(0, 2), undefined, true);
  await ctx.constrain("horizontal_distance", labels.slice(0, 2), undefined, true);
  await ctx.constrain("vertical_distance", labels.slice(0, 2), undefined, true);
  await ctx.constrain("radius", [labels[2]], undefined, true);
  await ctx.constrain("diameter", [labels[2]], undefined, true);
  await ctx.constrain("length", [labels[2]], undefined, true);
  await ctx.constrain("length", [labels[3]], undefined, true);
  await ctx.constrain("arc_angle", [labels[3]], undefined, true);
  const preview = await ctx.solve(); expect(preview.entities).toEqual(baseline.entities);
  expect(preview.report).toMatchObject({ degrees_of_freedom: 0, wire_count: 0, redundant_constraints: 0, constraint_count: 12 });
  for (const [index, expected] of [[5, 0], [6, 0], [7, 0], [8, 3], [9, 6], [10, 6 * Math.PI], [11, 5 * Math.PI], [12, -180]]) expect(ctx.measurement(preview, index)).toBeCloseTo(expected, 5);
  await ctx.kind(8).selectOption("diameter"); await expect(ctx.mode(8)).toHaveValue("reference"); await expect(ctx.measured(8)).toHaveValue("未求解");
  const diameter = await ctx.solve(); expect(ctx.measurement(diameter, 8)).toBeCloseTo(6, 5);
  await ctx.kind(8).selectOption("radius"); await ctx.solve();
  await page.getByLabel("圆 3 半径", { exact: true }).fill("5");
  for (const [label, value] of Object.entries({ "起点 X": 6, "经过点 Y": 26, "终点 X": -6 }))
    await page.getByLabel(`圆弧 4 ${label}`, { exact: true }).fill(String(value));
  await expect(ctx.measured(8)).toHaveValue("未求解");
  const changed = await ctx.solve();
  for (const [index, expected] of [[8, 5], [9, 10], [10, 10 * Math.PI], [11, 6 * Math.PI], [12, -180]]) expect(ctx.measurement(changed, index)).toBeCloseTo(expected, 5);
  await page.getByRole("button", { name: "适合草图", exact: true }).click();
  await checkLabelBounds(page, 12, "reference-circle-arc-preview-label-bounds.json");
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("reference-circle-arc-preview.png") });
  await ctx.adoptAndStage(); await ctx.save(2); const saved = await ctx.read();
  expect(saved.geometry).toBeNull(); expect(saved.sketches[0].constraints.filter((item) => !item.driving)).toHaveLength(8);
  expect(JSON.stringify(saved.sketches[0])).not.toContain("reference_dimensions");
  await page.reload(); await ctx.open(saved.sketches[0].sketch_id); await expect(ctx.measured(8)).toHaveValue("5 mm");
  await expect(ctx.measured(9)).toHaveValue("10 mm"); await expect(ctx.measured(12)).toHaveValue("-180°");
  await checkLabelBounds(page, 12, "reference-circle-arc-saved-label-bounds.json");
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("reference-circle-arc-saved.png") });
  expect(await ctx.read()).toEqual(saved);
});
