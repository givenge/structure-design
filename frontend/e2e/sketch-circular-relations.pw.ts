import { expect, test } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Project, type SketchPreview } from "../src/schema";
import { arcGeometry } from "../src/sketchGeometry";

test("concentric circles and radius/diameter switching preserve real CAD, drafts and failed versions", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 同心与直径验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.5 同心与直径验收");
  const projectId = await page.getByLabel("切换项目").inputValue();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Project read failed: ${response.status}`);
    return await response.json();
  }, projectId));
  const save = async (version: number) => {
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version);
  };
  const open = () => page.getByRole("button", { name: /^草图/ }).click();
  const canvas = page.getByRole("application", { name: "草图画布" });
  const select = async (label: string, multiple = false) => {
    const target = canvas.getByRole("button", { name: label, exact: true });
    await target.focus(); await target.press(multiple ? "Shift+Enter" : "Enter");
    await expect(target).toHaveAttribute("aria-pressed", "true");
  };
  let count = 0;
  const constrain = async (kind: string, first: string, second?: string) => {
    await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    await select(first); if (second) await select(second, true);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption(kind);
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
    count += 1;
    await expect(page.getByLabel(`约束 ${count} 类型`, { exact: true })).toHaveValue(kind);
  };
  const previews: SketchPreview[] = [];
  const solve = async () => {
    let reply: { status: number; body: string; version: number } | undefined;
    let failure: { cause: unknown } | undefined;
    await expect.poll(async () => {
      try {
        const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await page.getByRole("button", { name: "求解草稿", exact: true }).click();
        const response = await responsePromise;
        reply = { status: response.status(), body: await response.text(), version: response.request().postDataJSON().expected_version };
        if (reply.status !== 429) return true;
        try { return JSON.parse(reply.body).detail?.code !== "sketch_preview_busy"; }
        catch { return true; }
      } catch (cause) { failure = { cause }; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure.cause;
    expect(reply!.status, reply!.body).toBe(200);
    const result = sketchPreviewSchema.parse(JSON.parse(reply!.body).result);
    expect(result.source_version).toBe(reply!.version);
    expect(result.report.sketch_id).toBe(sketchId);
    previews.push(result);
    return result;
  };
  const adoptAndStage = async () => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  };
  const circleAt = (preview: SketchPreview, index: number, center: [number, number], radius: number) => {
    const circle = preview.entities[index];
    expect(circle.type).toBe("circle");
    if (circle.type !== "circle") throw new Error("Expected actual circle");
    circle.center.forEach((value, axis) => expect(value).toBeCloseTo(center[axis], 5));
    expect(circle.radius).toBeCloseTo(radius, 5);
  };
  const cylinder = (value: Project, center: [number, number], radius: number) => {
    expect(value.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
    expect(value.geometry!.exact!.volume_mm3).toBeCloseTo(Math.PI * radius * radius * 4, 5);
    const box = value.geometry!.bounding_box;
    box.min.forEach((value, axis) => expect(value).toBeCloseTo([center[0] - radius, center[1] - radius, 0][axis], 5));
    box.max.forEach((value, axis) => expect(value).toBeCloseTo([center[0] + radius, center[1] + radius, 4][axis], 5));
  };
  const downloadStep = async (name: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const bytes = await readFile((await (await download).path())!);
    expect(bytes.toString()).toContain("ISO-10303-21");
    await writeFile(test.info().outputPath(name), bytes);
    return bytes;
  };

  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  const feature = page.getByRole("dialog", { name: "添加参数化特征" });
  await feature.getByLabel("特征名称").fill("同心直径圆柱");
  await feature.getByRole("combobox", { name: "草图轮廓", exact: true }).selectOption("circle");
  await feature.getByLabel("半径").fill("5");
  await feature.getByLabel("拉伸/切除长度").fill("4");
  await feature.getByRole("button", { name: "暂存特征", exact: true }).click();
  await save(2);
  const body = await read();
  cylinder(body, [0, 0], 5);
  const sketchId = String(body.features.find((item) => item.type === "extrude")!.parameters.sketch_id);
  const originalSketch = body.sketches.find((item) => item.sketch_id === sketchId)!;
  expect(originalSketch.entities).toHaveLength(1);
  await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  for (let index = originalSketch.constraints.length; index > 0; index--) await page.getByRole("button", { name: `删除约束 ${index}`, exact: true }).click();
  await page.getByRole("button", { name: "添加圆", exact: true }).click();
  await page.getByLabel("圆 2 圆心 X", { exact: true }).fill("10");
  await page.getByLabel("圆 2 圆心 Y", { exact: true }).fill("8");
  await page.getByLabel("圆 2 半径", { exact: true }).fill("2");
  await page.getByLabel("圆 2 构造几何", { exact: true }).check();
  await page.getByRole("button", { name: "添加圆弧", exact: true }).click();
  const arcFields = { "起点 X": 23, "起点 Y": 0, "经过点 X": 21.8, "经过点 Y": 2.4, "终点 X": 20, "终点 Y": 3 };
  for (const [label, value] of Object.entries(arcFields)) await page.getByLabel(`圆弧 3 ${label}`, { exact: true }).fill(String(value));
  await page.getByLabel("圆弧 3 构造几何", { exact: true }).check();
  const target = "草图实体 1 圆", reference = "草图实体 2 圆", arc = "草图实体 3 圆弧";
  await constrain("diameter", arc);
  expect(Number(await page.getByLabel("约束 1 数值（mm）", { exact: true }).inputValue())).toBeCloseTo(6, 8);
  await page.getByLabel("约束 1 类型", { exact: true }).selectOption("radius");
  expect(Number(await page.getByLabel("约束 1 数值（mm）", { exact: true }).inputValue())).toBeCloseTo(3, 8);
  await page.getByLabel("约束 1 类型", { exact: true }).selectOption("diameter");
  const arcPreview = await solve(), actualArc = arcPreview.entities[2];
  expect(actualArc.type).toBe("arc");
  if (actualArc.type === "arc") expect(arcGeometry(actualArc)!.radius).toBeCloseTo(3, 5);
  await page.getByRole("button", { name: "删除约束 1", exact: true }).click(); count = 0;

  await page.getByRole("button", { name: "添加直线", exact: true }).click();
  await page.getByRole("button", { name: "添加参考点", exact: true }).click();
  await select("草图实体 5 参考点");
  await page.getByLabel("选中实体的约束", { exact: true }).selectOption("diameter");
  await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("适用于“直径”");
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(0);
  await page.getByRole("button", { name: "删除参考点 5", exact: true }).click();
  await page.getByRole("button", { name: "删除直线 4", exact: true }).click();
  await constrain("fixed", arc); await constrain("fixed", reference); await constrain("radius", target);
  await expect(page.getByLabel("约束 3 数值（mm）", { exact: true })).toHaveValue("5");
  await constrain("concentric", target, reference);
  await expect(page.getByLabel("约束 4 实体 1").locator("option:checked")).toHaveText("圆 1");
  await expect(page.getByLabel("约束 4 实体 2").locator("option:checked")).toHaveText("圆 2");
  await expect(page.getByLabel("约束 4 数值（mm）", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("约束 4 实体位置 1（0–1）", { exact: true })).toHaveCount(0);
  const radiusPreview = await solve();
  expect(radiusPreview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, redundant_constraints: 0, wire_count: 1, closed_wire_count: 1 });
  circleAt(radiusPreview, 0, [10, 8], 5); circleAt(radiusPreview, 1, [10, 8], 2);
  await page.getByLabel("约束 3 类型", { exact: true }).selectOption("diameter");
  await expect(page.getByLabel("约束 3 数值（mm）", { exact: true })).toHaveValue("10");
  circleAt(await solve(), 0, [10, 8], 5);
  await page.getByLabel("约束 3 类型", { exact: true }).selectOption("radius");
  await expect(page.getByLabel("约束 3 数值（mm）", { exact: true })).toHaveValue("5");
  circleAt(await solve(), 0, [10, 8], 5);
  await page.getByLabel("约束 3 类型", { exact: true }).selectOption("diameter");
  const diameterPreview = await solve(); circleAt(diameterPreview, 0, [10, 8], 5);
  await expect(canvas.getByRole("button", { name: "草图标注 3 直径 Ø10 mm", exact: true })).toBeVisible();
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("circular-preview.png") });
  await adoptAndStage();
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "重做已暂存草稿", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click();
  await save(3);
  const roundTrip = await read(); cylinder(roundTrip, [10, 8], 5);
  const roundTripSketch = roundTrip.sketches.find((item) => item.sketch_id === sketchId)!;
  expect(roundTripSketch.constraints[2]).toMatchObject({ kind: "diameter", value: 10, positions: null });
  await page.reload(); await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await expect(page.getByLabel("约束 3 类型", { exact: true })).toHaveValue("diameter");
  await page.getByLabel("约束 3 数值（mm）", { exact: true }).fill("12");
  await page.getByLabel("圆 2 圆心 X", { exact: true }).fill("12");
  await page.getByLabel("圆 2 圆心 Y", { exact: true }).fill("11");
  const changed = await solve();
  expect(changed.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, redundant_constraints: 0, wire_count: 1, closed_wire_count: 1 });
  circleAt(changed, 0, [12, 11], 6); circleAt(changed, 1, [12, 11], 2);
  await adoptAndStage(); await save(4);
  const saved = await read(); cylinder(saved, [12, 11], 6);
  const savedSketch = saved.sketches.find((item) => item.sketch_id === sketchId)!;
  expect(savedSketch.entities.map((entity) => entity.entity_id)).toEqual(roundTripSketch.entities.map((entity) => entity.entity_id));
  expect(savedSketch.created_at).toBe(originalSketch.created_at);
  const beforeStep = await downloadStep("circular-v4.step");
  const rejections: number[] = [];
  for (const mode of ["diameter_zero", "diameter_positions", "concentric_value"] as const) {
    const invalid = structuredClone(savedSketch);
    if (mode === "diameter_zero") invalid.constraints[2].value = 0;
    if (mode === "diameter_positions") invalid.constraints[2].positions = [0, 1];
    if (mode === "concentric_value") invalid.constraints[3].value = 1;
    const rejected = await page.evaluate(async ({ id, sketch }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "apply_design_changes", expected_version: 4,
          arguments: { changes: [{ tool: "update_sketch", arguments: { sketch } }] } }) });
      return response.status;
    }, { id: projectId, sketch: invalid });
    expect(rejected).toBe(422); rejections.push(rejected); expect(await read()).toEqual(saved);
  }
  await page.reload(); await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await constrain("radius", target);
  expect(Number(await page.getByLabel("约束 5 数值（mm）", { exact: true }).inputValue())).toBeCloseTo(6, 5);
  await page.getByLabel("约束 5 数值（mm）", { exact: true }).fill("5");
  const failedPreview = await solve();
  expect(failedPreview.report.status).toBe("contradictory"); expect(failedPreview.entities).toEqual([]);
  await expect(page.getByRole("button", { name: "采用求解位置", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  const failure = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  expect((await failure).status()).toBe(422);
  expect(await read()).toEqual(saved);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  expect(await downloadStep("circular-after-failure.step")).toEqual(beforeStep);
  await page.reload(); await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(4);
  await expect(canvas.getByRole("button", { name: "草图标注 3 直径 Ø12 mm", exact: true })).toBeVisible();
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("circular-saved.png") });
  await writeFile(test.info().outputPath("circular-previews.json"), JSON.stringify({ previews, rejections }, null, 2));
});
