import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Sketch, type SketchEntity } from "../src/schema";
import { arcGeometry } from "../src/sketchGeometry";

async function begin(page: Page, name: string) {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill(name);
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText(name);
  const projectId = await page.getByLabel("切换项目").inputValue();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed: ${response.status}`);
    return response.json();
  }, projectId));
  const save = async (version: number) => {
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version);
  };
  await page.getByRole("button", { name: /^草图/ }).click();
  await page.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill(name);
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
  const select = async (indices: number[], types: string[] = indices.map(() => "直线")) => {
    await tool("选择 / 拖动");
    for (let index = 0; index < indices.length; index++) {
      const entity = canvas.getByRole("button", { name: `草图实体 ${indices[index]} ${types[index]}`, exact: true });
      await entity.focus(); await entity.press(index ? "Shift+Enter" : "Enter");
      await expect(entity).toHaveAttribute("aria-pressed", "true");
    }
  };
  const fix = async (index: number, type = "直线") => {
    await select([index], [type]);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  };
  const solve = async (name: string) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "preview_sketch");
    await page.getByRole("button", { name: "求解草稿", exact: true }).click();
    const response = await wait;
    expect(response.status(), await response.text()).toBe(200);
    const input = response.request().postDataJSON();
    const preview = sketchPreviewSchema.parse((await response.json()).result);
    expect(preview.source_version).toBe(input.expected_version);
    await writeFile(test.info().outputPath(name), JSON.stringify({ input, preview }, null, 2));
    return { input: input.arguments.sketch as Sketch, preview };
  };
  const mirror = async (sources: number[], types: string[], axis: number) => {
    await select(sources, types); await tool("镜像");
    const line = canvas.getByRole("button", { name: `草图实体 ${axis} 直线`, exact: true });
    await line.focus(); await line.press("Enter");
  };
  const finish = async (expectedVolume: number, solids: number, basename: string) => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    await page.getByRole("button", { name: "适合草图", exact: true }).click();
    await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath(`${basename}.png`) });
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click(); await save(2);
    const saved = (await read()).sketches[0];
    await page.getByRole("button", { name: /^草图/ }).click();
    await expect(canvas.locator(".sketch-entity-hit")).toHaveCount(saved.entities.length);
    await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(saved.constraints.length);
    await page.getByRole("dialog").getByRole("button", { name: "关闭", exact: true }).last().click();
    await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
    await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
    await page.getByLabel("轮廓来源").selectOption({ label: name });
    await page.getByLabel("特征名称").fill(`${name}实体`);
    await page.getByLabel("拉伸/切除长度").fill("4");
    await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save(3);
    const project = await read();
    expect(project.geometry?.exact).toMatchObject({ valid: true, solid_count: solids });
    expect(project.geometry!.exact!.volume_mm3).toBeCloseTo(expectedVolume, 5);
    await writeFile(test.info().outputPath(`${basename}-project.json`), JSON.stringify(project, null, 2));
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const step = await wait;
    await step.saveAs(test.info().outputPath(`${basename}.step`));
    expect(await readFile((await step.path())!, "utf8")).toContain("ISO-10303-21");
    return project;
  };
  return { canvas, toolbar, tool, clickAt, select, fix, solve, mirror, finish };
}

function closePoint(actual: number[], expected: number[]) {
  actual.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 6));
}

test("linked rectangle mirror preserves drivers and follows source and axis edits into two STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 矩形关联镜像");
  await expect(ctx.toolbar.getByRole("button", { name: "镜像", exact: true })).toBeDisabled();
  await ctx.tool("画矩形"); await ctx.clickAt(10, 0); await ctx.clickAt(20, 10);
  await ctx.tool("画直线"); await ctx.clickAt(0, -5); await ctx.clickAt(0, 15);
  await page.getByLabel("直线 5 构造几何", { exact: true }).check();
  for (const index of [1, 2, 3, 4, 5]) await ctx.fix(index);
  const initial = await ctx.solve("rectangle-source.json");
  expect(initial.input.constraints).toHaveLength(13);
  expect(initial.preview.report.closed_wire_count).toBe(1);
  await ctx.select([1, 2, 3, 4]); await ctx.tool("镜像"); await ctx.canvas.press("Escape");
  await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(5);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(13);
  await ctx.mirror([1, 2, 3, 4], ["直线", "直线", "直线", "直线"], 5);
  await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(9);
  const mirrored = await ctx.solve("rectangle-mirrored.json");
  expect(mirrored.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 2 });
  expect(mirrored.input.constraints.slice(0, 13)).toEqual(initial.input.constraints);
  expect(mirrored.input.constraints.slice(13).map((item) => item.kind)).toEqual(Array(8).fill("symmetry"));
  const sourceIds = initial.input.entities.map((item) => item.entity_id);
  expect(new Set(mirrored.input.entities.map((item) => item.entity_id)).size).toBe(9);
  expect(mirrored.input.constraints.filter((item) => item.kind === "fixed").every((item) => item.entity_ids.every((id) => sourceIds.includes(id)))).toBe(true);
  const rightCoordinates: Record<string, number> = {
    "直线 1 终点 X": 25, "直线 2 起点 X": 25, "直线 2 终点 X": 25, "直线 3 起点 X": 25,
    "直线 5 起点 X": 2, "直线 5 终点 X": 2, "直线 5 起点 Y": 2, "直线 5 终点 Y": 3,
  };
  for (const [label, value] of Object.entries(rightCoordinates)) await page.getByLabel(label, { exact: true }).fill(String(value));
  const changed = await ctx.solve("rectangle-changed.json");
  expect(changed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 2 });
  const corners = [[[10, 0], [25, 0]], [[25, 0], [25, 10]], [[25, 10], [10, 10]], [[10, 10], [10, 0]]];
  for (let index = 0; index < 4; index++) {
    const source = changed.preview.entities[index], copy = changed.preview.entities[index + 5];
    expect(source.type).toBe("line"); expect(copy.type).toBe("line");
    if (source.type !== "line" || copy.type !== "line") throw new Error("Expected mirrored line pair");
    closePoint(source.start, corners[index][0]); closePoint(source.end, corners[index][1]);
    closePoint(copy.start, [4 - source.start[0], source.start[1]]);
    closePoint(copy.end, [4 - source.end[0], source.end[1]]);
    expect(copy.construction).toBe(false);
  }
  const project = await ctx.finish(1200, 2, "rectangle-mirror");
  expect(project.sketches[0].constraints.slice(0, 13)).toEqual(initial.input.constraints);
  closePoint(project.geometry!.bounding_box.min, [-21, 0, 0]);
  closePoint(project.geometry!.bounding_box.max, [25, 10, 4]);
});

test("linked arc and circle mirror follows directed arc points and equal radius into four STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 圆弧整圆关联镜像");
  await ctx.tool("画圆弧"); await ctx.clickAt(10, 0); await ctx.clickAt(15, 5); await ctx.clickAt(20, 0);
  await ctx.tool("画直线"); await ctx.clickAt(20, 0); await ctx.clickAt(10, 0);
  await ctx.tool("画圆"); await ctx.clickAt(15, -15); await ctx.clickAt(18, -15);
  await ctx.tool("画直线"); await ctx.clickAt(0, -25); await ctx.clickAt(0, 10);
  await page.getByLabel("直线 4 构造几何", { exact: true }).check();
  for (const [index, type] of [[1, "圆弧"], [2, "直线"], [3, "圆"], [4, "直线"]] as const) await ctx.fix(index, type);
  const original = await ctx.solve("circular-source.json");
  await ctx.select([1, 2, 3], ["圆弧", "直线", "圆"]); await ctx.tool("镜像");
  await ctx.clickAt(0, -20);
  const mirrored = await ctx.solve("circular-mirrored.json");
  expect(mirrored.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  expect(mirrored.input.constraints.slice(0, 4)).toEqual(original.input.constraints);
  expect(mirrored.input.constraints.filter((item) => item.kind === "symmetry")).toHaveLength(6);
  expect(mirrored.input.constraints.filter((item) => item.kind === "equal")).toHaveLength(1);
  const values: Record<string, number> = {
    "圆弧 1 起点 X": 10, "圆弧 1 起点 Y": 1,
    "圆弧 1 经过点 X": 16, "圆弧 1 经过点 Y": 7,
    "圆弧 1 终点 X": 22, "圆弧 1 终点 Y": 1,
    "直线 2 起点 X": 22, "直线 2 起点 Y": 1,
    "直线 2 终点 X": 10, "直线 2 终点 Y": 1,
    "圆 3 圆心 X": 16, "圆 3 半径": 4,
    "直线 4 起点 X": 2, "直线 4 终点 X": 2, "直线 4 起点 Y": 0, "直线 4 终点 Y": 1,
  };
  for (const [label, value] of Object.entries(values)) await page.getByLabel(label, { exact: true }).fill(String(value));
  const changed = await ctx.solve("circular-changed.json");
  const entities: SketchEntity[] = changed.preview.entities;
  const sourceArc = entities[0], copyArc = entities[4], sourceCircle = entities[2], copyCircle = entities[6];
  if (sourceArc.type !== "arc" || copyArc.type !== "arc" || sourceCircle.type !== "circle" || copyCircle.type !== "circle") throw new Error("Expected mirrored circular entities");
  closePoint(copyArc.start, [-6, 1]); closePoint(copyArc.through, [-12, 7]); closePoint(copyArc.end, [-18, 1]);
  expect(arcGeometry(sourceArc)!.sweep).toBeCloseTo(-Math.PI, 6);
  expect(arcGeometry(copyArc)!.sweep).toBeCloseTo(Math.PI, 6);
  expect(arcGeometry(copyArc)!.radius).toBeCloseTo(6, 6);
  closePoint(sourceCircle.center, [16, -15]); closePoint(copyCircle.center, [-12, -15]);
  expect(sourceCircle.radius).toBeCloseTo(4, 6); expect(copyCircle.radius).toBeCloseTo(4, 6);
  expect(changed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  await ctx.finish(272 * Math.PI, 4, "circular-mirror");
});
