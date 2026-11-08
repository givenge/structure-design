import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Sketch } from "../src/schema";
import { arcGeometry } from "../src/sketchGeometry";

async function begin(page: Page, name: string) {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  const projectSelect = page.getByLabel("切换项目");
  const previousId = await projectSelect.inputValue();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill(name);
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(projectSelect.locator("option:checked")).toHaveText(name);
  await expect(projectSelect).not.toHaveValue(previousId);
  const projectId = await projectSelect.inputValue();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed: ${response.status}`);
    return response.json();
  }, projectId));
  expect((await read()).name).toBe(name);
  const save = async (version: number, basename: string) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    const response = await wait;
    expect(response.status(), await response.text()).toBe(200);
    expect(response.request().postDataJSON().expected_version).toBe(version - 1);
    await expect.poll(async () => (await read()).current_version).toBe(version);
    await writeFile(test.info().outputPath(`${basename}-save-v${version}.json`), JSON.stringify(response.request().postDataJSON(), null, 2));
  };
  await page.getByRole("button", { name: /^草图/ }).click();
  await page.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill(name);
  await page.getByLabel("捕捉", { exact: true }).uncheck();
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  const canvas = page.getByRole("application", { name: "草图画布" });
  const toolbar = page.getByRole("toolbar", { name: "草图绘图工具" });
  const tool = (name: string) => toolbar.getByRole("button", { name, exact: true }).click();
  const clickAt = async (u: number, v: number) => {
    await canvas.scrollIntoViewIfNeeded();
    const box = (await canvas.boundingBox())!;
    const cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    const scale = Number(await canvas.getAttribute("data-scale"));
    await page.mouse.click(box.x + box.width / 2 + (u - cx) * scale, box.y + box.height / 2 - (v - cy) * scale);
  };
  const select = async (index: number, type = "直线") => {
    await tool("选择 / 拖动");
    const entity = canvas.getByRole("button", { name: `草图实体 ${index} ${type}`, exact: true });
    await entity.focus(); await entity.press("Enter");
    await expect(entity).toHaveAttribute("aria-pressed", "true");
  };
  const fix = async (index: number, type = "直线") => {
    await select(index, type);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  };
  const solve = async (basename: string) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "preview_sketch");
    await page.getByRole("button", { name: "求解草稿", exact: true }).click();
    const response = await wait;
    expect(response.status(), await response.text()).toBe(200);
    const input = response.request().postDataJSON();
    const preview = sketchPreviewSchema.parse((await response.json()).result);
    expect(preview.source_version).toBe(input.expected_version);
    expect(preview.source_version).toBe((await read()).current_version);
    await writeFile(test.info().outputPath(`${basename}.json`), JSON.stringify({ input, preview }, null, 2));
    return { input: input.arguments.sketch as Sketch, preview };
  };
  const offset = async (index: number, type: string, distance: number) => {
    await select(index, type); await tool("偏移");
    await page.getByLabel("偏移距离", { exact: true }).fill(String(distance));
    await page.getByRole("button", { name: "创建偏移", exact: true }).click();
  };
  const finish = async (expectedVolume: number, solids: number, basename: string) => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    await page.getByRole("button", { name: "适合草图", exact: true }).click();
    await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath(`${basename}.png`) });
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click(); await save(2, basename);
    const saved = (await read()).sketches[0];
    await page.getByRole("button", { name: /^草图/ }).click();
    await expect(canvas.locator(".sketch-entity-hit")).toHaveCount(saved.entities.length);
    await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(saved.constraints.length);
    for (const [index, constraint] of saved.constraints.entries()) {
      await expect(page.locator(`.sketch-constraint-list [data-constraint-id="${constraint.constraint_id}"]`)).toBeVisible();
      if (constraint.kind === "offset") {
        await expect(page.getByLabel(`约束 ${index + 1} 类型`, { exact: true })).toHaveValue("offset");
        await expect(page.getByLabel(`约束 ${index + 1} 数值（mm）`, { exact: true })).toHaveValue(String(constraint.value));
        for (const [slot, entityId] of constraint.entity_ids.entries())
          await expect(page.getByLabel(`约束 ${index + 1} 实体 ${slot + 1}`, { exact: true })).toHaveValue(entityId);
      }
    }
    await dialog.getByRole("button", { name: "关闭", exact: true }).last().click();
    await expect(dialog).toBeHidden();
    await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
    await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
    await page.getByLabel("轮廓来源").selectOption({ label: name });
    await page.getByLabel("特征名称").fill(`${name}实体`);
    await page.getByLabel("拉伸/切除长度").fill("4");
    await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save(3, basename);
    const project = await read();
    expect(project.geometry?.exact).toMatchObject({ valid: true, solid_count: solids });
    expect(project.geometry!.exact!.volume_mm3).toBeCloseTo(expectedVolume, 5);
    expect(project.sketches[0]).toEqual(saved);
    const stale = await page.evaluate(async ({ id, sketch }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, {
        method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "update_sketch", expected_version: 2, arguments: { sketch } }),
      });
      return { status: response.status, body: await response.json() };
    }, { id: projectId, sketch: saved });
    expect(stale.status).toBe(409);
    expect(stale.body.detail.code).toBe("version_conflict");
    expect(await read()).toEqual(project);
    await writeFile(test.info().outputPath(`${basename}-stale.json`), JSON.stringify(stale, null, 2));
    await writeFile(test.info().outputPath(`${basename}-project.json`), JSON.stringify(project, null, 2));
    await page.screenshot({ path: test.info().outputPath(`${basename}-solid.png`) });
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const step = await wait;
    await step.saveAs(test.info().outputPath(`${basename}.step`));
    expect(await readFile((await step.path())!, "utf8")).toContain("ISO-10303-21");
    return project;
  };
  return { canvas, toolbar, tool, clickAt, select, fix, solve, offset, finish };
}

function closePoint(actual: number[], expected: number[]) {
  actual.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 6));
}

test("signed line offset preserves its source and drivers, follows source edits, and closes a real rectangle STEP", async ({ page }) => {
  const ctx = await begin(page, "P9.5 直线关联偏移");
  await expect(ctx.toolbar.getByRole("button", { name: "偏移", exact: true })).toBeDisabled();
  await ctx.tool("画直线"); await ctx.clickAt(0, 0); await ctx.clickAt(10, 0);
  await ctx.fix(1);
  const original = await ctx.solve("line-source");
  await ctx.select(1); await ctx.tool("偏移");
  await page.getByLabel("偏移距离", { exact: true }).fill("-9");
  await page.getByLabel("偏移距离", { exact: true }).press("Escape");
  await expect(page.getByLabel("偏移距离", { exact: true })).toBeHidden();
  await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(1);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(1);
  const cancelled = await ctx.solve("line-cancelled");
  expect(cancelled.input.entities).toEqual(original.input.entities);
  expect(cancelled.input.constraints).toEqual(original.input.constraints);
  await ctx.offset(1, "直线", 0);
  await expect(page.locator(".sketch-canvas-panel")).toContainText("偏移距离必须为非零有限数");
  await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(1);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(1);
  await page.getByLabel("偏移距离", { exact: true }).press("Escape");
  await ctx.offset(1, "直线", -9);
  const offset = await ctx.solve("line-offset");
  expect(offset.input.entities[0]).toEqual(original.input.entities[0]);
  expect(offset.input.constraints.slice(0, 1)).toEqual(original.input.constraints);
  expect(offset.input.constraints[1]).toMatchObject({ kind: "offset", entity_ids: offset.input.entities.map((entity) => entity.entity_id), value: -9, positions: null, driving: true });
  expect(new Set(offset.input.entities.map((entity) => entity.entity_id)).size).toBe(2);
  const initialCopy = offset.preview.entities[1];
  if (initialCopy.type !== "line") throw new Error("Expected offset line");
  closePoint(initialCopy.start, [0, -9]); closePoint(initialCopy.end, [10, -9]);
  expect(initialCopy.construction).toBe(false);
  expect(offset.preview.report.degrees_of_freedom).toBe(0);
  await page.getByLabel("直线 1 终点 X", { exact: true }).fill("20");
  const changed = await ctx.solve("line-changed");
  expect(changed.input.entities[1]).toEqual(offset.input.entities[1]);
  expect(changed.input.constraints).toEqual(offset.input.constraints);
  const source = changed.preview.entities[0], copy = changed.preview.entities[1];
  if (source.type !== "line" || copy.type !== "line") throw new Error("Expected linked line pair");
  closePoint(source.start, [0, 0]); closePoint(source.end, [20, 0]);
  closePoint(copy.start, [0, -9]); closePoint(copy.end, [20, -9]);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await ctx.tool("画直线"); await ctx.clickAt(20, 0); await ctx.clickAt(20, -9);
  await ctx.clickAt(0, -9); await ctx.clickAt(0, 0);
  await ctx.fix(3); await ctx.fix(4);
  const closed = await ctx.solve("line-closed");
  expect(closed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
  expect(closed.input.constraints.filter((constraint) => constraint.kind === "fixed").map((constraint) => constraint.entity_ids[0]))
    .toEqual([closed.input.entities[0].entity_id, closed.input.entities[2].entity_id, closed.input.entities[3].entity_id]);
  const project = await ctx.finish(720, 1, "line-offset");
  closePoint(project.geometry!.bounding_box.min, [0, -9, 0]);
  closePoint(project.geometry!.bounding_box.max, [20, 0, 4]);
});

test("arc and circle offsets preserve construction, reject radius collapse, and follow source edits into two STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 圆弧整圆关联偏移");
  await ctx.tool("画圆弧"); await ctx.clickAt(0, 0); await ctx.clickAt(5, 5); await ctx.clickAt(10, 0);
  await page.getByLabel("圆弧 1 构造几何", { exact: true }).check();
  await ctx.tool("画圆"); await ctx.clickAt(30, -8); await ctx.clickAt(35, -8);
  await page.getByLabel("圆 2 构造几何", { exact: true }).check();
  await ctx.fix(1, "圆弧"); await ctx.fix(2, "圆");
  const original = await ctx.solve("circular-source");
  await ctx.offset(2, "圆", -5);
  await expect(page.locator(".sketch-canvas-panel")).toContainText(/偏移.*半径|半径.*(大于|退化)/);
  await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(2);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(2);
  await page.getByLabel("偏移距离", { exact: true }).press("Escape");
  await ctx.offset(1, "圆弧", 2);
  await expect(page.getByLabel("圆弧 3 构造几何", { exact: true })).toBeChecked();
  await ctx.offset(2, "圆", -1);
  await expect(page.getByLabel("圆 4 构造几何", { exact: true })).toBeChecked();
  await page.getByLabel("圆弧 3 构造几何", { exact: true }).uncheck();
  await page.getByLabel("圆 4 构造几何", { exact: true }).uncheck();
  const offset = await ctx.solve("circular-offset");
  expect(offset.input.entities.slice(0, 2)).toEqual(original.input.entities);
  expect(offset.input.constraints.slice(0, 2)).toEqual(original.input.constraints);
  expect(new Set(offset.input.entities.map((entity) => entity.entity_id)).size).toBe(4);
  for (const [index, distance] of [2, -1].entries())
    expect(offset.input.constraints[index + 2]).toMatchObject({ kind: "offset", entity_ids: [offset.input.entities[index].entity_id, offset.input.entities[index + 2].entity_id], value: distance, positions: null, driving: true });
  const coordinates: Record<string, number> = {
    "圆弧 1 起点 X": 0, "圆弧 1 起点 Y": 1,
    "圆弧 1 经过点 X": 6, "圆弧 1 经过点 Y": 7,
    "圆弧 1 终点 X": 12, "圆弧 1 终点 Y": 1,
    "圆 2 圆心 Y": -5, "圆 2 半径": 8,
  };
  for (const [label, value] of Object.entries(coordinates)) await page.getByLabel(label, { exact: true }).fill(String(value));
  const changed = await ctx.solve("circular-changed");
  expect(changed.input.entities.slice(2)).toEqual(offset.input.entities.slice(2));
  expect(changed.input.constraints).toEqual(offset.input.constraints);
  const sourceArc = changed.preview.entities[0], sourceCircle = changed.preview.entities[1];
  const copyArc = changed.preview.entities[2], copyCircle = changed.preview.entities[3];
  if (sourceArc.type !== "arc" || sourceCircle.type !== "circle" || copyArc.type !== "arc" || copyCircle.type !== "circle") throw new Error("Expected linked circular pairs");
  expect(sourceArc.construction).toBe(true); expect(sourceCircle.construction).toBe(true);
  expect(copyArc.construction).toBe(false); expect(copyCircle.construction).toBe(false);
  closePoint(copyArc.start, [-2, 1]); closePoint(copyArc.through, [6, 9]); closePoint(copyArc.end, [14, 1]);
  expect(arcGeometry(sourceArc)!.radius).toBeCloseTo(6, 6);
  expect(arcGeometry(copyArc)!.radius).toBeCloseTo(8, 6);
  expect(arcGeometry(copyArc)!.sweep).toBeCloseTo(arcGeometry(sourceArc)!.sweep, 6);
  closePoint(sourceCircle.center, [30, -5]); closePoint(copyCircle.center, [30, -5]);
  expect(copyCircle.radius).toBeCloseTo(7, 6);
  expect(changed.preview.report.degrees_of_freedom).toBe(0);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await ctx.tool("画直线"); await ctx.clickAt(14, 1); await ctx.clickAt(-2, 1);
  await ctx.fix(5);
  const closed = await ctx.solve("circular-closed");
  expect(closed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 2 });
  expect(closed.input.constraints.filter((constraint) => constraint.kind === "fixed").map((constraint) => constraint.entity_ids[0]))
    .toEqual([closed.input.entities[0].entity_id, closed.input.entities[1].entity_id, closed.input.entities[4].entity_id]);
  const project = await ctx.finish(324 * Math.PI, 2, "circular-offset");
  closePoint(project.geometry!.bounding_box.min, [-2, -12, 0]);
  closePoint(project.geometry!.bounding_box.max, [37, 9, 4]);
});
