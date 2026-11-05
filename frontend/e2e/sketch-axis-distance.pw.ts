import { expect, test } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Project, type SketchPreview } from "../src/schema";
import { entityPoint } from "../src/sketchGeometry";

test("signed axis anchors drive real CAD while keeping defaults, order, zero, drafts and failed versions", async ({ page }) => {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 有符号轴向距离验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.5 有符号轴向距离验收");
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
  const valueField = (index: number) => page.getByLabel(`约束 ${index} 数值（mm）`, { exact: true });
  const kindField = (index: number) => page.getByLabel(`约束 ${index} 类型`, { exact: true });
  const positionField = (index: number, slot: number) => page.getByLabel(`约束 ${index} 实体位置 ${slot}（0–1）`, { exact: true });
  const entityField = (index: number, slot: number) => page.getByLabel(`约束 ${index} 实体 ${slot}`, { exact: true });
  const constrain = async (kind: string, first: string, second?: string, value?: number) => {
    await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    await select(first); if (second) await select(second, true);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption(kind);
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click(); count += 1;
    await expect(kindField(count)).toHaveValue(kind);
    if (value !== undefined) await valueField(count).fill(String(value));
  };
  const previews: SketchPreview[] = [], previewInputs: unknown[] = [];
  const solve = async () => {
    let reply: { status: number; body: string; version: number } | undefined, failure: { cause: unknown } | undefined;
    await expect.poll(async () => {
      try {
        const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await page.getByRole("button", { name: "求解草稿", exact: true }).click();
        const response = await responsePromise, input = response.request().postDataJSON();
        reply = { status: response.status(), body: await response.text(), version: input.expected_version };
        previewInputs.push(input);
        if (reply.status !== 429) return true;
        try { return JSON.parse(reply.body).detail?.code !== "sketch_preview_busy"; } catch { return true; }
      } catch (cause) { failure = { cause }; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure.cause;
    expect(reply!.status, reply!.body).toBe(200);
    const result = sketchPreviewSchema.parse(JSON.parse(reply!.body).result);
    expect(result.source_version).toBe(reply!.version); expect(result.report.sketch_id).toBe(sketchId);
    previews.push(result);
    await writeFile(test.info().outputPath("axis-previews.json"), JSON.stringify({ previews, previewInputs }, null, 2));
    return result;
  };
  const adoptAndStage = async () => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  };
  const box = (value: Project, width: number, height: number) => {
    expect(value.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
    expect(value.geometry!.exact!.volume_mm3).toBeCloseTo(width * height * 4, 5);
    value.geometry!.bounding_box.min.forEach((n) => expect(n).toBeCloseTo(0, 5));
    value.geometry!.bounding_box.max.forEach((n, axis) => expect(n).toBeCloseTo([width, height, 4][axis], 5));
  };
  const downloadStep = async (name: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const download = page.waitForEvent("download"); await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const bytes = await readFile((await (await download).path())!);
    expect(bytes.toString()).toContain("ISO-10303-21"); await writeFile(test.info().outputPath(name), bytes); return bytes;
  };
  const axes = async () => {
    const dimensions = await canvas.locator("path[data-dimension-axis]").evaluateAll((paths) => paths.map((path) => ({
      axis: path.getAttribute("data-dimension-axis"), values: path.getAttribute("d")!.match(/[-+\d.e]+/g)!.map(Number),
    })));
    expect(dimensions).toHaveLength(3);
    for (const { axis, values } of dimensions) expect(axis === "x" ? values[1] : values[0]).toBe(axis === "x" ? values[3] : values[2]);
    expect(await canvas.locator(".sketch-axis-extension").count()).toBe(3);
  };
  const zeroLabelVisible = async () => {
    const label = canvas.getByRole("button", { name: "草图标注 12 ΔX 0 mm", exact: true });
    await expect(label).toBeVisible();
    const bounds = await label.evaluate((item) => {
      const box = (node: Element) => {
        const value = node.getBoundingClientRect();
        return { left: value.left, right: value.right, top: value.top, bottom: value.bottom };
      };
      return { svg: box(item.closest("svg")!), text: box(item.querySelector("text")!), rect: box(item.querySelector("rect")!) };
    });
    for (const item of [bounds.text, bounds.rect]) {
      expect(item.left).toBeGreaterThanOrEqual(bounds.svg.left - 0.01); expect(item.right).toBeLessThanOrEqual(bounds.svg.right + 0.01);
      expect(item.top).toBeGreaterThanOrEqual(bounds.svg.top - 0.01); expect(item.bottom).toBeLessThanOrEqual(bounds.svg.bottom + 0.01);
    }
    return bounds;
  };

  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  const feature = page.getByRole("dialog", { name: "添加参数化特征" });
  await feature.getByLabel("特征名称").fill("轴距矩形实体");
  await feature.getByRole("combobox", { name: "草图轮廓", exact: true }).selectOption("rectangle");
  await feature.getByLabel("宽度").fill("20"); await feature.getByLabel("高度").fill("10");
  await feature.getByLabel("拉伸/切除长度").fill("4");
  await feature.getByRole("button", { name: "暂存特征", exact: true }).click(); await save(2);
  const original = await read(); box(original, 20, 10);
  const sketchId = String(original.features.find((item) => item.type === "extrude")!.parameters.sketch_id);
  const originalSketch = original.sketches.find((item) => item.sketch_id === sketchId)!;
  await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  const labels = [1, 2, 3, 4].map((index) => `草图实体 ${index} 直线`);

  await page.getByRole("button", { name: "添加参考点", exact: true }).click();
  await page.getByLabel("参考点 5 位置 X", { exact: true }).fill("30");
  await page.getByLabel("参考点 5 位置 Y", { exact: true }).fill("8");
  await page.getByRole("button", { name: "添加圆弧", exact: true }).click();
  for (const [label, value] of Object.entries({ "起点 X": 5, "起点 Y": 20, "经过点 X": 0, "经过点 Y": 25, "终点 X": -5, "终点 Y": 20 }))
    await page.getByLabel(`圆弧 6 ${label}`, { exact: true }).fill(String(value));
  await page.getByLabel("圆弧 6 构造几何", { exact: true }).check();
  await constrain("horizontal_distance", "草图实体 6 圆弧", "草图实体 5 参考点");
  await expect(valueField(1)).toHaveValue("35"); await kindField(1).selectOption("vertical_distance");
  await expect(valueField(1)).toHaveValue("-12");
  await expect(entityField(1, 1).locator("option:checked")).toHaveText("圆弧 6");
  await expect(entityField(1, 2).locator("option:checked")).toHaveText("参考点 5");
  await positionField(1, 1).fill("0.25"); await positionField(1, 2).fill("0.75");
  await kindField(1).selectOption("horizontal_distance");
  expect(Number(await valueField(1).inputValue())).toBeCloseTo(30 - 5 * Math.SQRT1_2, 8);
  await kindField(1).selectOption("distance");
  expect(Number(await valueField(1).inputValue())).toBeCloseTo(Math.hypot(30 - 5 * Math.SQRT1_2, 8 - 20 - 5 * Math.SQRT1_2), 8);
  await page.getByLabel("圆弧 6 经过点 Y", { exact: true }).fill("15");
  await kindField(1).selectOption("vertical_distance");
  expect(Number(await valueField(1).inputValue())).toBeCloseTo(8 - 20 + 5 * Math.SQRT1_2, 8);
  await expect(positionField(1, 1)).toHaveValue("0.25"); await expect(positionField(1, 2)).toHaveValue("0.75");
  await page.getByRole("button", { name: "删除约束 1", exact: true }).click(); count = 0;
  await page.getByRole("button", { name: "删除圆弧 6", exact: true }).click();
  await page.getByRole("button", { name: "删除参考点 5", exact: true }).click();

  await constrain("horizontal_distance", labels[0], labels[1]); await expect(valueField(1)).toHaveValue("0");
  await expect(canvas.getByRole("button", { name: "草图标注 1 ΔX 0 mm", exact: true })).toBeVisible();
  await kindField(1).selectOption("distance"); await expect(kindField(1)).toHaveValue("horizontal_distance");
  await expect(page.getByRole("alert")).toContainText("欧式间距必须为正数");
  await page.getByRole("button", { name: "删除约束 1", exact: true }).click(); count = 0;

  await constrain("fixed_point", labels[0], undefined, 0);
  for (let index = 0; index < 4; index++) {
    await constrain("coincident", labels[index], labels[(index + 1) % 4]);
    await constrain(index % 2 ? "vertical" : "horizontal", labels[index]);
  }
  await constrain("horizontal_distance", labels[1], labels[3]); await expect(valueField(10)).toHaveValue("-20");
  await positionField(10, 1).fill("0.25"); await positionField(10, 2).fill("0.75");
  await constrain("vertical_distance", labels[2], labels[0]); await expect(valueField(11)).toHaveValue("-10");
  await kindField(11).selectOption("horizontal_distance"); await expect(valueField(11)).toHaveValue("0");
  await kindField(11).selectOption("distance"); await expect(valueField(11)).toHaveValue("10");
  await kindField(11).selectOption("vertical_distance"); await expect(valueField(11)).toHaveValue("-10");
  await expect(entityField(11, 1).locator("option:checked")).toHaveText("直线 3");
  await expect(entityField(11, 2).locator("option:checked")).toHaveText("直线 1");
  await constrain("horizontal_distance", labels[2], labels[0]); await expect(valueField(12)).toHaveValue("0");
  const beforeReverse = await solve();
  expect(beforeReverse.report).toMatchObject({ status: "overconstrained", degrees_of_freedom: 0, redundant_constraints: 1, wire_count: 1, closed_wire_count: 1 });
  expect((await read()).current_version).toBe(2);
  await entityField(10, 1).selectOption(originalSketch.entities[0].entity_id);
  await entityField(10, 2).selectOption(originalSketch.entities[1].entity_id);
  await entityField(10, 1).selectOption(originalSketch.entities[3].entity_id);
  await positionField(10, 1).fill("0.75"); await positionField(10, 2).fill("0.25"); await valueField(10).fill("20");
  const preview = await solve();
  preview.entities.forEach((entity, index) => {
    expect(entity.type).toBe("line"); if (entity.type !== "line") throw new Error("Expected real line");
    const prior = beforeReverse.entities[index]; if (prior.type !== "line") throw new Error("Expected real line");
    [...entity.start, ...entity.end].forEach((value, coordinate) => expect(value).toBeCloseTo([...prior.start, ...prior.end][coordinate], 5));
  });
  await axes(); await page.getByRole("button", { name: "适合草图", exact: true }).click();
  await expect(canvas.getByRole("button", { name: "草图标注 10 ΔX +20 mm", exact: true })).toBeVisible();
  await expect(canvas.getByRole("button", { name: "草图标注 11 ΔY -10 mm", exact: true })).toBeVisible();
  const previewZeroBounds = await zeroLabelVisible();
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("axis-preview.png") });
  await adoptAndStage(); await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.reload(); await expect(page.getByRole("button", { name: "重做已暂存草稿", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click(); await save(3);
  const saved20 = await read(); box(saved20, 20, 10);
  await page.reload(); await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await expect(positionField(10, 1)).toHaveValue("0.75"); await expect(positionField(10, 2)).toHaveValue("0.25");
  await valueField(10).fill("28"); await valueField(11).fill("-14");
  const changed = await solve();
  expect(changed.report).toMatchObject({ status: "overconstrained", degrees_of_freedom: 0, redundant_constraints: 1, wire_count: 1, closed_wire_count: 1 });
  const first = changed.entities.find((entity) => entity.entity_id === originalSketch.entities[3].entity_id)!, second = changed.entities[1];
  const a = entityPoint(first, 0.75), b = entityPoint(second, 0.25); expect(b[0] - a[0]).toBeCloseTo(28, 5);
  await adoptAndStage(); await save(4);
  const saved = await read(); box(saved, 28, 14);
  const savedSketch = saved.sketches.find((item) => item.sketch_id === sketchId)!;
  expect(savedSketch.created_at).toBe(originalSketch.created_at);
  expect(savedSketch.entities.map((entity) => entity.entity_id)).toEqual(originalSketch.entities.map((entity) => entity.entity_id));
  expect(savedSketch.constraints[9]).toMatchObject({ entity_ids: [originalSketch.entities[3].entity_id, originalSketch.entities[1].entity_id], positions: [0.75, 0.25], value: 28 });
  expect(savedSketch.constraints[11].value).toBe(0);
  const beforeStep = await downloadStep("axis-v4.step"), rejections: unknown[] = [];
  for (const mode of ["positions", "missing-value", "duplicate"] as const) {
    const invalid = structuredClone(savedSketch);
    if (mode === "positions") invalid.constraints[9].positions = [-0.1, 0];
    if (mode === "missing-value") invalid.constraints[9].value = null;
    if (mode === "duplicate") invalid.constraints[9].entity_ids[1] = invalid.constraints[9].entity_ids[0];
    const rejected = await page.evaluate(async ({ id, sketch }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
        headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "apply_design_changes", expected_version: 4,
          arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_sketch", arguments: { sketch } }] } }) });
      return { status: response.status, body: await response.json() };
    },
    { id: projectId, sketch: invalid });
    expect(rejected.status).toBe(422); expect(rejected.body.detail.code).toBe("invalid_parameters");
    expect(JSON.stringify(rejected.body)).toContain(mode === "positions" ? "Distance positions must be between 0 and 1"
      : mode === "missing-value" ? "requires a value only for dimensional constraints" : "wrong number of entity references");
    rejections.push({ mode, ...rejected }); expect(await read()).toEqual(saved);
  }
  const stale = await page.evaluate(async ({ id, sketch }) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 3,
        arguments: { idempotency_key: crypto.randomUUID(), changes: [{ tool: "update_sketch", arguments: { sketch } }] } }) });
    return { status: response.status, body: await response.json() };
  },
  { id: projectId, sketch: savedSketch });
  expect(stale.status).toBe(409); expect(stale.body.detail.code).toBe("version_conflict"); expect(await read()).toEqual(saved);
  await page.reload(); await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await constrain("horizontal_distance", labels[3], labels[1]); await valueField(13).fill("27");
  const failed = await solve(); expect(failed.report.status).toBe("contradictory"); expect(failed.entities).toEqual([]);
  await expect(page.getByRole("button", { name: "采用求解位置", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  const failureResponse = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  const failedSave = await failureResponse;
  expect(failedSave.status()).toBe(422); expect((await failedSave.json()).detail.code).toBe("geometry_failure");
  expect(await read()).toEqual(saved); await page.reload();
  await expect(page.getByRole("button", { name: /保存\d+项修改为新版本/ })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept()); await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  expect(await downloadStep("axis-after-failure.step")).toEqual(beforeStep);
  await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(12); await axes();
  await expect(canvas.getByRole("button", { name: "草图标注 10 ΔX +28 mm", exact: true })).toBeVisible();
  await expect(canvas.getByRole("button", { name: "草图标注 11 ΔY -14 mm", exact: true })).toBeVisible();
  const savedZeroBounds = await zeroLabelVisible();
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("axis-saved.png") });
  await writeFile(test.info().outputPath("axis-previews.json"), JSON.stringify({ previews, previewInputs, rejections, stale, previewZeroBounds, savedZeroBounds }, null, 2));
});
