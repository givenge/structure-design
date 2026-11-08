import { authorSketchArc } from "../src/sketchGeometry";
import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Project, type SketchPreview } from "../src/schema";
import { entityPoint } from "../src/sketchGeometry";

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
  const open = async (sketchId: string) => {
    await page.getByRole("button", { name: /^草图/ }).click();
    await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  };
  const previews: SketchPreview[] = [], inputs: unknown[] = [];
  const solve = async (sketchId: string) => {
    let reply: { status: number; body: string; version: number } | undefined, failure: unknown;
    await expect.poll(async () => {
      try {
        const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await page.getByRole("button", { name: "求解草稿", exact: true }).click();
        const response = await wait, input = response.request().postDataJSON();
        inputs.push(input); reply = { status: response.status(), body: await response.text(), version: input.expected_version };
        return reply.status !== 429 || JSON.parse(reply.body).detail?.code !== "sketch_preview_busy";
      } catch (error) { failure = error; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure;
    expect(reply!.status, reply!.body).toBe(200);
    const result = sketchPreviewSchema.parse(JSON.parse(reply!.body).result);
    expect(result.source_version).toBe(reply!.version); expect(result.report.sketch_id).toBe(sketchId);
    previews.push(result); await writeFile(test.info().outputPath("symmetry-previews.json"), JSON.stringify({ previews, inputs }, null, 2));
    return result;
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
  return { projectId, read, save, canvas, open, solve, adoptAndStage, downloadStep, previews, inputs };
}
const closePoint = (actual: number[], expected: number[]) => actual.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 5));
function box(project: Project, center: [number, number], width: number, height: number) {
  expect(project.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(project.geometry!.exact!.volume_mm3).toBeCloseTo(width * height * 4, 5);
  closePoint(project.geometry!.bounding_box.min, [center[0] - width / 2, center[1] - height / 2, 0]);
  closePoint(project.geometry!.bounding_box.max, [center[0] + width / 2, center[1] + height / 2, 4]);
}

test("three symmetry roles preserve same-curve parameters, circle centers, directed arcs and the real rectangle version chain", async ({ page }) => {
  const ctx = await begin(page, "P9.5 三引用对称矩形验收");
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  const feature = page.getByRole("dialog", { name: "添加参数化特征" });
  await feature.getByLabel("特征名称").fill("对称矩形实体");
  await feature.getByRole("combobox", { name: "草图轮廓", exact: true }).selectOption("rectangle");
  await feature.getByLabel("宽度").fill("20"); await feature.getByLabel("高度").fill("10");
  await feature.getByLabel("拉伸/切除长度").fill("4");
  await feature.getByRole("button", { name: "暂存特征", exact: true }).click(); await ctx.save(2);
  const original = await ctx.read(), source = original.sketches[0], sketchId = source.sketch_id;
  box(original, [10, 5], 20, 10); await ctx.open(sketchId);
  const kind = (index: number) => page.getByLabel(`约束 ${index} 类型`, { exact: true });
  const value = (index: number) => page.getByLabel(`约束 ${index} 数值（mm）`, { exact: true });
  const position = (index: number, slot: number) => page.getByLabel(`约束 ${index} 实体位置 ${slot}（0–1）`, { exact: true });
  const role = (index: number, slot: number) => page.getByLabel(`约束 ${index} ${["A 锚点", "B 锚点", "对称中心 / 轴"][slot - 1]}`, { exact: true });
  let count = 0;
  const constrain = async (type: string, labels: string[], nominal?: number) => {
    await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    for (let index = 0; index < labels.length; index++) {
      const target = ctx.canvas.getByRole("button", { name: labels[index], exact: true });
      await target.focus(); await target.press(index ? "Shift+Enter" : "Enter");
      await expect(target).toHaveAttribute("aria-pressed", "true");
    }
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption(type);
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click(); count += 1;
    await expect(kind(count)).toHaveValue(type); if (nominal !== undefined) await value(count).fill(String(nominal));
  };
  const clearConstraints = async () => { while (count) { await page.getByRole("button", { name: "删除约束 1", exact: true }).click(); count -= 1; } };
  const lineLabels = [1, 2, 3, 4].map((index) => `草图实体 ${index} 直线`);
  await page.getByRole("button", { name: "添加参考点", exact: true }).click();
  await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("0"); await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("0");
  await page.getByRole("button", { name: "添加直线", exact: true }).click();
  for (const [label, nominal] of Object.entries({ "起点 X": -4, "起点 Y": 0, "终点 X": 4, "终点 Y": 0 }))
    await page.getByLabel(`直线 6 ${label}`, { exact: true }).fill(String(nominal));
  await page.getByLabel("直线 6 构造几何", { exact: true }).check();
  await constrain("fixed", ["草图实体 6 直线"]); await kind(1).selectOption("symmetry");
  await expect(role(1, 3)).toHaveValue(""); await expect(value(1)).toHaveCount(0);
  await role(1, 2).selectOption({ label: "直线 6" }); await role(1, 3).selectOption({ label: "参考点 5" });
  await position(1, 1).fill("0.25"); await position(1, 2).fill("0.75");
  const sameCurve = await ctx.solve(sketchId), curve = sameCurve.entities[5];
  expect(curve.type).toBe("line");
  const ca = entityPoint(curve, 0.25), cb = entityPoint(curve, 0.75); closePoint([(ca[0] + cb[0]) / 2, (ca[1] + cb[1]) / 2], [0, 0]);
  expect(sameCurve.report.degrees_of_freedom).toBe(20);
  await ctx.canvas.getByRole("button", { name: "草图标注 1 两锚点对称", exact: true }).press("Enter");
  await expect(role(1, 1).locator("option:checked")).toHaveText("直线 6"); await expect(role(1, 2).locator("option:checked")).toHaveText("直线 6");
  await kind(1).selectOption("distance");
  const oldFirst = await page.getByLabel("约束 1 实体 1", { exact: true }).inputValue(), oldSecond = await page.getByLabel("约束 1 实体 2", { exact: true }).inputValue();
  expect(oldFirst).not.toBe(oldSecond); await expect(role(1, 3)).toHaveCount(0);
  await kind(1).selectOption("symmetry"); await expect(role(1, 3)).toHaveValue("");
  await expect(position(1, 1)).toHaveValue("0.25"); await expect(position(1, 2)).toHaveValue("0.75");
  await clearConstraints(); await page.getByRole("button", { name: "删除直线 6", exact: true }).click();

  await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("1"); await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("2");
  for (const [index, x, y, radius] of [[6, 2, 3, 2], [7, 0, 1, 5]]) {
    await page.getByRole("button", { name: "添加圆", exact: true }).click();
    await page.getByRole("spinbutton", { name: `圆 ${index} 圆心 X`, exact: true }).fill(String(x));
    await page.getByRole("spinbutton", { name: `圆 ${index} 圆心 Y`, exact: true }).fill(String(y));
    await page.getByRole("spinbutton", { name: `圆 ${index} 半径`, exact: true }).fill(String(radius));
    await page.getByLabel(`圆 ${index} 构造几何`, { exact: true }).check();
  }
  await constrain("fixed", ["草图实体 5 参考点"]); await constrain("fixed", ["草图实体 6 圆"]);
  await constrain("symmetry", ["草图实体 7 圆", "草图实体 6 圆", "草图实体 5 参考点"]);
  await expect(role(3, 1).locator("option:checked")).toHaveText("圆心 7"); await expect(role(3, 2).locator("option:checked")).toHaveText("圆心 6");
  await position(3, 1).fill("0.25"); await position(3, 2).fill("0.75");
  await ctx.solve(sketchId); await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("3"); await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("4");
  const circular = await ctx.solve(sketchId), circle = circular.entities[6];
  expect(circle.type).toBe("circle"); if (circle.type !== "circle") throw new Error("Expected solved circle");
  closePoint(circle.center, [4, 5]); expect(circle.radius).toBeCloseTo(5, 5);
  const renderedCenters = await ctx.canvas.locator(".sketch-symmetry-anchor").evaluateAll((nodes) => nodes.map((node) => [Number(node.getAttribute("cx")), -Number(node.getAttribute("cy"))]));
  closePoint(renderedCenters[0], [4, 5]); closePoint(renderedCenters[1], [2, 3]);
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("symmetry-circle-preview.png") });
  await kind(3).selectOption("concentric"); await expect(role(3, 3)).toHaveCount(0); await expect(position(3, 1)).toHaveCount(0);
  await kind(3).selectOption("symmetry"); await expect(role(3, 3)).toHaveValue(""); await expect(value(3)).toHaveCount(0);
  await page.getByRole("button", { name: "添加直线", exact: true }).click();
  for (const [label, nominal] of Object.entries({ "起点 X": -4, "起点 Y": 0, "终点 X": 4, "终点 Y": 0 }))
    await page.getByLabel(`直线 8 ${label}`, { exact: true }).fill(String(nominal));
  await page.getByLabel("直线 8 构造几何", { exact: true }).check();
  await role(3, 3).selectOption({ label: "直线 8" }); await constrain("fixed", ["草图实体 8 直线"]);
  const axisCircle = (await ctx.solve(sketchId)).entities[6];
  if (axisCircle.type !== "circle") throw new Error("Expected actual reflected circle"); closePoint(axisCircle.center, [2, -3]); expect(axisCircle.radius).toBeCloseTo(5, 5);
  const axisPath = await ctx.canvas.locator(".sketch-symmetry-axis").getAttribute("d");
  const axisNumbers = axisPath!.match(/[-+\d.e]+/g)!.map(Number);
  expect(axisNumbers[1]).toBe(axisNumbers[3]); expect(Math.abs(axisNumbers[2] - axisNumbers[0])).toBeGreaterThan(8);
  await page.getByLabel("直线 8 起点 X", { exact: true }).fill("4"); await page.getByLabel("直线 8 终点 X", { exact: true }).fill("-4");
  const reversedAxis = (await ctx.solve(sketchId)).entities[6]; if (reversedAxis.type !== "circle") throw new Error("Expected actual reflected circle"); closePoint(reversedAxis.center, [2, -3]);
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("symmetry-axis-preview.png") });
  await clearConstraints(); await page.getByRole("button", { name: "删除直线 8", exact: true }).click();
  await page.getByRole("button", { name: "删除圆 7", exact: true }).click(); await page.getByRole("button", { name: "删除圆 6", exact: true }).click();
  await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("0"); await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("0");
  await page.getByRole("button", { name: "添加圆弧", exact: true }).click();
  for (const [label, nominal] of Object.entries({ "起点 X": 5, "起点 Y": 20, "经过点 X": 0, "经过点 Y": 25, "终点 X": -5, "终点 Y": 20 }))
    await page.getByLabel(`圆弧 6 ${label}`, { exact: true }).fill(String(nominal));
  await page.getByLabel("圆弧 6 构造几何", { exact: true }).check();
  await page.getByRole("button", { name: "添加参考点", exact: true }).click();
  await constrain("fixed", ["草图实体 6 圆弧"]); await constrain("fixed", ["草图实体 5 参考点"]);
  await constrain("symmetry", ["草图实体 6 圆弧", "草图实体 7 参考点", "草图实体 5 参考点"]);
  await position(3, 1).fill("0.25"); await position(3, 2).fill("0.8");
  for (const [through, y] of [[25, -20 - 5 * Math.SQRT1_2], [15, -20 + 5 * Math.SQRT1_2]]) {
    await page.getByLabel("圆弧 6 经过点 Y", { exact: true }).fill(String(through));
    const actual = (await ctx.solve(sketchId)).entities[6]; if (actual.type !== "point") throw new Error("Expected actual point");
    closePoint(actual.position, [-5 * Math.SQRT1_2, y]);
  }
  await role(3, 1).selectOption({ label: "直线 1" }); await role(3, 2).selectOption({ label: "圆弧 6" }); await role(3, 1).selectOption({ label: "参考点 7" });
  await position(3, 1).fill("0.8"); await position(3, 2).fill("0.25");
  const reversed = (await ctx.solve(sketchId)).entities[6]; if (reversed.type !== "point") throw new Error("Expected actual point");
  closePoint(reversed.position, [-5 * Math.SQRT1_2, -20 + 5 * Math.SQRT1_2]);
  await clearConstraints(); await page.getByRole("button", { name: "删除参考点 7", exact: true }).click(); await page.getByRole("button", { name: "删除圆弧 6", exact: true }).click();

  await constrain("fixed", ["草图实体 5 参考点"]);
  for (let index = 0; index < 4; index++) {
    await constrain("coincident", [lineLabels[index], lineLabels[(index + 1) % 4]]);
    await constrain(index % 2 ? "vertical" : "horizontal", [lineLabels[index]]);
  }
  await constrain("horizontal_distance", [lineLabels[3], lineLabels[1]], 20);
  await constrain("vertical_distance", [lineLabels[0], lineLabels[2]], 10);
  await constrain("symmetry", [lineLabels[2], lineLabels[0], "草图实体 5 参考点"]);
  await position(12, 1).fill("0.5"); await position(12, 2).fill("0.5");
  await expect(role(12, 1).locator("option:checked")).toHaveText("直线 3"); await expect(role(12, 2).locator("option:checked")).toHaveText("直线 1");
  const centered = await ctx.solve(sketchId); expect(centered.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, redundant_constraints: 0, wire_count: 1, closed_wire_count: 1 });
  await page.getByRole("button", { name: "适合草图", exact: true }).click();
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("symmetry-rectangle-preview.png") });
  await ctx.adoptAndStage(); await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.reload(); await expect(page.getByRole("button", { name: "重做已暂存草稿", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click(); await ctx.save(3); box(await ctx.read(), [0, 0], 20, 10);
  await page.reload(); await ctx.open(sketchId); await expect(position(12, 1)).toHaveValue("0.5");
  await value(10).fill("28"); await value(11).fill("14");
  await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("12"); await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("11");
  const changed = await ctx.solve(sketchId); expect(changed.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 1, closed_wire_count: 1 });
  await ctx.adoptAndStage(); await ctx.save(4); const saved = await ctx.read(); box(saved, [12, 11], 28, 14);
  const savedSketch = saved.sketches.find((item) => item.sketch_id === sketchId)!;
  expect(savedSketch.created_at).toBe(source.created_at); expect(savedSketch.entities.slice(0, 4).map((item) => item.entity_id)).toEqual(source.entities.map((item) => item.entity_id));
  expect(savedSketch.constraints[11]).toMatchObject({ kind: "symmetry", entity_ids: [source.entities[2].entity_id, source.entities[0].entity_id, savedSketch.entities[4].entity_id], positions: [0.5, 0.5], value: null });
  const bytes = await ctx.downloadStep("symmetry-rectangle-v4.step"), rejected: unknown[] = [];
  for (const mode of ["value", "same-parameter", "basis-role"] as const) {
    const invalid = structuredClone(savedSketch), constraint = invalid.constraints[11];
    if (mode === "value") constraint.value = 0;
    if (mode === "same-parameter") constraint.entity_ids[1] = constraint.entity_ids[0];
    if (mode === "basis-role") { invalid.entities.push({ entity_id: "bad-circle-basis", type: "circle", center: [0, 0], radius: 1, construction: true }); constraint.entity_ids[2] = "bad-circle-basis"; }
    const result = await page.evaluate(async ({ id, sketch }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "apply_design_changes", expected_version: 4, arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_sketch", arguments: { sketch } }] } }) });
      return { status: response.status, body: await response.json() };
    }, { id: ctx.projectId, sketch: invalid });
    expect(result.status).toBe(422); expect(result.body.detail.code).toBe("invalid_parameters"); rejected.push({ mode, ...result }); expect(await ctx.read()).toEqual(saved);
  }
  const stale = await page.evaluate(async ({ id, sketch }) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 3, arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_sketch", arguments: { sketch } }] } }) });
    return { status: response.status, body: await response.json() };
  }, { id: ctx.projectId, sketch: savedSketch });
  expect(stale.status).toBe(409); expect(stale.body.detail.code).toBe("version_conflict"); expect(await ctx.read()).toEqual(saved);
  await page.reload(); await ctx.open(sketchId);
  await constrain("symmetry", [lineLabels[3], lineLabels[1], "草图实体 5 参考点"]);
  const failed = await ctx.solve(sketchId); expect(failed.report.status).toBe("contradictory"); expect(failed.entities).toEqual([]);
  await expect(page.getByRole("button", { name: "采用求解位置", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  const response = page.waitForResponse((result) => result.url().endsWith(`/projects/${ctx.projectId}/tools`) && result.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click(); const failedSave = await response;
  expect(failedSave.status()).toBe(422); expect((await failedSave.json()).detail.code).toBe("geometry_failure"); expect(await ctx.read()).toEqual(saved);
  await page.reload(); await expect(page.getByRole("button", { name: /保存\d+项修改为新版本/ })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept()); await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  expect(await ctx.downloadStep("symmetry-rectangle-after-failure.step")).toEqual(bytes); await ctx.open(sketchId);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(12);
  const label = ctx.canvas.getByRole("button", { name: "草图标注 12 两锚点对称", exact: true }); await expect(label).toBeVisible();
  const bounds = await label.evaluate((node) => {
    const box = (element: Element) => { const value = element.getBoundingClientRect(); return { left: value.left, right: value.right, top: value.top, bottom: value.bottom }; };
    return { svg: box(node.closest("svg")!), text: box(node.querySelector("text")!), rect: box(node.querySelector("rect")!) };
  });
  for (const item of [bounds.text, bounds.rect]) {
    expect(item.left).toBeGreaterThanOrEqual(bounds.svg.left - 0.01); expect(item.right).toBeLessThanOrEqual(bounds.svg.right + 0.01);
    expect(item.top).toBeGreaterThanOrEqual(bounds.svg.top - 0.01); expect(item.bottom).toBeLessThanOrEqual(bounds.svg.bottom + 0.01);
  }
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("symmetry-rectangle-saved.png") });
  await writeFile(test.info().outputPath("symmetry-previews.json"), JSON.stringify({ previews: ctx.previews, inputs: ctx.inputs, rejected, stale, bounds }, null, 2));
});

test("arc symmetry moves the actual tangent stadium with independent radii and keeps historical material", async ({ page }) => {
  const ctx = await begin(page, "P9.5 对称相切槽形验收");
  const sketch = { sketch_id: "symmetry-stadium", name: "中心对称相切槽形", plane: "XY", origin: [0, 0, 0], entities: [
    { entity_id: "bottom", type: "line", start: [-10, -5], end: [10, -5], construction: false },
    authorSketchArc({ entity_id: "right", type: "arc", start: [10, -5], through: [15, 0], end: [10, 5], construction: false }),
    { entity_id: "top", type: "line", start: [10, 5], end: [-10, 5], construction: false },
    authorSketchArc({ entity_id: "left", type: "arc", start: [-10, 5], through: [-15, 0], end: [-10, -5], construction: false }),
    { entity_id: "center", type: "point", position: [0, 0], construction: true },
  ], constraints: [
    { constraint_id: "fixed-center", kind: "fixed", entity_ids: ["center"], value: null, positions: null },
    { constraint_id: "sym", kind: "symmetry", entity_ids: ["left", "right", "center"], positions: [0.5, 0.5], value: null },
    ...[["bottom", "right"], ["right", "top"], ["top", "left"], ["left", "bottom"]].map((entity_ids, index) => ({ constraint_id: `tangent-${index}`, kind: "tangent", entity_ids, value: null, positions: null })),
    { constraint_id: "length", kind: "length", entity_ids: ["bottom"], value: 20, positions: null },
    { constraint_id: "radius", kind: "radius", entity_ids: ["right"], value: 5, positions: null },
    { constraint_id: "equal", kind: "equal", entity_ids: ["right", "left"], value: null, positions: null },
    { constraint_id: "horizontal", kind: "horizontal", entity_ids: ["bottom"], value: null, positions: null },
  ] };
  const response = await page.evaluate(async ({ id, sketch }) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1, arguments: { idempotency_key: crypto.randomUUID(), changes: [
        { tool: "create_sketch", arguments: { sketch } }, { tool: "create_feature", arguments: { feature: { feature_id: "stadium-solid", name: "对称相切槽形拉伸", type: "extrude", depends_on: [], parameters: { sketch_id: sketch.sketch_id, length: 4 } } } },
      ] } }) });
    return { status: response.status, body: await response.json() };
  }, { id: ctx.projectId, sketch });
  expect(response.status, JSON.stringify(response.body)).toBe(200); const original = await ctx.read(); expect(original.current_version).toBe(2);
  await page.reload(); const before = await ctx.downloadStep("symmetry-stadium-v2.step"); await ctx.open(sketch.sketch_id);
  await expect(page.getByLabel("约束 2 A 锚点", { exact: true }).locator("option:checked")).toHaveText("圆弧 4");
  await expect(page.getByLabel("约束 2 B 锚点", { exact: true }).locator("option:checked")).toHaveText("圆弧 2");
  await page.getByLabel("约束 7 数值（mm）", { exact: true }).fill("28"); await page.getByLabel("约束 8 数值（mm）", { exact: true }).fill("6");
  await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("12"); await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("11");
  const actual = await ctx.solve(sketch.sketch_id); expect(actual.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, redundant_constraints: 0, wire_count: 1, closed_wire_count: 1 });
  const right = actual.entities[1], left = actual.entities[3];
  if (right.type !== "arc" || left.type !== "arc") throw new Error("Expected actual directed arcs");
  closePoint(right.start, [26, 5]); closePoint(right.through, [32, 11]); closePoint(right.end, [26, 17]);
  closePoint(left.start, [-2, 17]); closePoint(left.through, [-8, 11]); closePoint(left.end, [-2, 5]);
  await page.getByRole("button", { name: "适合草图", exact: true }).click(); await ctx.adoptAndStage(); await ctx.save(3);
  const saved = await ctx.read(); expect(saved.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(saved.geometry!.exact!.volume_mm3).toBeCloseTo((28 * 12 + Math.PI * 36) * 4, 4);
  closePoint(saved.geometry!.bounding_box.min, [-8, 5, 0]); closePoint(saved.geometry!.bounding_box.max, [32, 17, 4]);
  const stored = saved.sketches.find((item) => item.sketch_id === sketch.sketch_id)!;
  expect(stored.created_at).toBe(original.sketches[0].created_at); expect(stored.constraints[1]).toMatchObject({ entity_ids: ["left", "right", "center"], positions: [0.5, 0.5], value: null });
  await page.reload(); await ctx.downloadStep("symmetry-stadium-v3.step"); await ctx.open(sketch.sketch_id);
  await expect(page.getByLabel("约束 2 实体位置 1（0–1）", { exact: true })).toHaveValue("0.5");
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("symmetry-stadium-saved.png") });
  const historical = await page.evaluate(async (id) => {
    const headers = { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" };
    const response = await fetch(`/api/v1/projects/${id}/versions/2`, { headers });
    const step = await fetch(`/api/v1/projects/${id}/export/step?version=2`, { headers });
    return { project: await response.json(), step: Array.from(new Uint8Array(await step.arrayBuffer())) };
  }, ctx.projectId);
  expect(parseProject(historical.project)).toEqual(original); expect(Buffer.from(historical.step)).toEqual(before);
});
