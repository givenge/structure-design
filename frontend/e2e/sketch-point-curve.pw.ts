import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type SketchPreview } from "../src/schema";

test("midpoint and infinite point-on-line constraints follow curve edits and preserve failed versions", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const needsSetup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: needsSetup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 点与曲线约束验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.5 点与曲线约束验收");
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
  let constraintCount = 0;
  const constrain = async (kind: string, first: string, second?: string, value?: number) => {
    await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    await select(first); if (second) await select(second, true);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption(kind);
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
    constraintCount += 1;
    await expect(page.getByLabel(`约束 ${constraintCount} 类型`, { exact: true })).toHaveValue(kind);
    if (value !== undefined) await page.getByLabel(`约束 ${constraintCount} 数值（mm）`, { exact: true }).fill(String(value));
  };
  const solve = async () => {
    let reply: { status: number; body: string } | undefined;
    let failure: { cause: unknown } | undefined;
    await expect.poll(async () => {
      try {
        const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await page.getByRole("button", { name: "求解草稿", exact: true }).click();
        const response = await responsePromise;
        reply = { status: response.status(), body: await response.text() };
        if (reply.status !== 429) return true;
        try { return JSON.parse(reply.body).detail?.code !== "sketch_preview_busy"; }
        catch { return true; }
      } catch (cause) { failure = { cause }; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure.cause;
    expect(reply!.status, reply!.body).toBe(200);
    return sketchPreviewSchema.parse(JSON.parse(reply!.body).result);
  };
  const adoptAndStage = async () => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  };
  const pointAt = (preview: SketchPreview, index: number, expected: [number, number]) => {
    const point = preview.entities[index];
    expect(point).toMatchObject({ type: "point", construction: true });
    if (point.type === "point") point.position.forEach((value, axis) => expect(value).toBeCloseTo(expected[axis], 5));
  };
  const downloadStep = async () => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const downloaded = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const bytes = await readFile((await (await downloaded).path())!);
    expect(bytes.toString()).toContain("ISO-10303-21");
    return bytes;
  };

  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  const feature = page.getByRole("dialog", { name: "添加参数化特征" });
  await feature.getByLabel("特征名称").fill("点约束同版本 CAD 实体");
  await feature.getByRole("combobox", { name: "草图轮廓", exact: true }).selectOption("circle");
  await feature.getByLabel("半径").fill("8");
  await feature.getByLabel("拉伸/切除长度").fill("20");
  await feature.getByRole("button", { name: "暂存特征", exact: true }).click();
  await save(2);
  const body = await read();
  expect(body.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });

  await open();
  await page.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("中点与延长线参考草图");
  await page.getByRole("button", { name: "添加直线", exact: true }).click();
  await page.getByLabel("直线 1 起点 X", { exact: true }).fill("-10");
  await page.getByLabel("直线 1 终点 X", { exact: true }).fill("10");
  await page.getByLabel("直线 1 构造几何", { exact: true }).check();
  await page.getByRole("button", { name: "添加圆弧", exact: true }).click();
  const arcFields = { "起点 X": 10, "起点 Y": 20, "经过点 X": 0, "经过点 Y": 30, "终点 X": 0, "终点 Y": 10 };
  for (const [label, value] of Object.entries(arcFields)) await page.getByLabel(`圆弧 2 ${label}`, { exact: true }).fill(String(value));
  await page.getByLabel("圆弧 2 构造几何", { exact: true }).check();
  for (const [index, position] of [[3, [1, 2]], [4, [25, 3]], [5, [1, 22]]] as const) {
    await page.getByRole("button", { name: "添加参考点", exact: true }).click();
    await page.getByLabel(`参考点 ${index} 位置 X`, { exact: true }).fill(String(position[0]));
    await page.getByLabel(`参考点 ${index} 位置 Y`, { exact: true }).fill(String(position[1]));
  }
  await expect(canvas.locator(".sketch-reference-point").nth(1)).toHaveAttribute("cx", "25");
  await page.getByRole("button", { name: "适合草图", exact: true }).click();
  const line = "草图实体 1 直线", arc = "草图实体 2 圆弧", mid = "草图实体 3 参考点", onLine = "草图实体 4 参考点", arcMid = "草图实体 5 参考点";
  await constrain("fixed", line); await constrain("fixed", arc);
  await select(mid); await select(onLine, true);
  await page.getByLabel("选中实体的约束").selectOption("midpoint");
  await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("一个参考点和一条直线或圆弧");
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(2);
  await constrain("midpoint", mid, line);
  await page.getByLabel("约束 3 类型", { exact: true }).selectOption("point_on_line");
  await expect(page.getByLabel("约束 3 实体 1").locator("option")).toHaveCount(3);
  await expect(page.getByLabel("约束 3 实体 2").locator("option")).toHaveCount(1);
  await page.getByLabel("约束 3 类型", { exact: true }).selectOption("midpoint");
  await constrain("midpoint", arc, arcMid);
  await expect(page.getByLabel("约束 4 实体 1").locator("option:checked")).toHaveText("圆弧 2");
  await expect(page.getByLabel("约束 4 实体 2").locator("option:checked")).toHaveText("参考点 5");
  await constrain("point_on_line", line, onLine);
  await expect(page.getByLabel("约束 5 数值（mm）", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("约束 5 实体位置 1（0–1）", { exact: true })).toHaveCount(0);
  await expect(canvas.locator(".sketch-line-extension")).toHaveAttribute("d", "M 10 0 L 25 0");
  const preview = await solve();
  expect(preview.report).toMatchObject({ status: "underconstrained", degrees_of_freedom: 1, redundant_constraints: 0, entity_count: 5, constraint_count: 5, wire_count: 0 });
  const freePoint = preview.entities[3];
  const freeX = freePoint.type === "point" ? freePoint.position[0] : NaN;
  expect(freeX).toBeGreaterThan(10);
  pointAt(preview, 2, [0, 0]); pointAt(preview, 3, [freeX, 0]); pointAt(preview, 4, [-Math.sqrt(50), 20 + Math.sqrt(50)]);
  await test.info().attach("underconstrained-point-preview", { body: JSON.stringify(preview), contentType: "application/json" });
  expect((await read()).current_version).toBe(2);
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("point-curve-preview.png") });
  const sketchId = preview.report.sketch_id;
  await adoptAndStage();
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "重做已暂存草稿", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click();
  await save(3);
  await page.reload(); await open();
  await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await expect(page.getByLabel("约束 4 类型", { exact: true })).toHaveValue("midpoint");
  await expect(page.getByLabel("约束 5 类型", { exact: true })).toHaveValue("point_on_line");
  expect(Number(await page.getByLabel("参考点 4 位置 X", { exact: true }).inputValue())).toBeCloseTo(freeX, 5);
  await constrain("distance", onLine, mid, 30);
  const located = await solve();
  expect(located.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 0 });
  pointAt(located, 3, [30, 0]);
  await adoptAndStage(); await save(4);

  await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await page.getByLabel("直线 1 终点 X", { exact: true }).fill("20");
  await page.getByLabel("圆弧 2 起点 X", { exact: true }).fill("14");
  await page.getByLabel("圆弧 2 经过点 X", { exact: true }).fill("0");
  await page.getByLabel("圆弧 2 经过点 Y", { exact: true }).fill("34");
  await page.getByLabel("圆弧 2 终点 Y", { exact: true }).fill("6");
  const changed = await solve();
  expect(changed.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 0 });
  pointAt(changed, 2, [5, 0]); pointAt(changed, 3, [35, 0]); pointAt(changed, 4, [-14 / Math.sqrt(2), 20 + 14 / Math.sqrt(2)]);
  await adoptAndStage(); await save(5);
  const saved = await read(), savedSketch = saved.sketches.find((sketch) => sketch.sketch_id === sketchId)!;
  expect(savedSketch.entities.map((entity) => entity.entity_id)).toEqual(preview.entities.map((entity) => entity.entity_id));
  expect(saved.geometry!.exact!.volume_mm3).toBeCloseTo(body.geometry!.exact!.volume_mm3, 5);
  expect(saved.geometry!.bounding_box).toEqual(body.geometry!.bounding_box);
  const beforeStep = await downloadStep();
  await page.reload(); await open();
  await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  expect(Number(await page.getByLabel("参考点 3 位置 X", { exact: true }).inputValue())).toBeCloseTo(5, 5);
  await constrain("fixed", mid);
  await page.getByLabel("直线 1 终点 X", { exact: true }).fill("22");
  const failedPreview = await solve();
  expect(failedPreview.report.status).toBe("contradictory"); expect(failedPreview.entities).toEqual([]);
  await expect(page.getByRole("button", { name: "采用求解位置", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  const failure = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  expect((await failure).status()).toBe(422);
  const failed = await read();
  expect(failed.current_version).toBe(5); expect(failed.sketches).toEqual(saved.sketches); expect(failed.geometry).toEqual(saved.geometry);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  expect(await downloadStep()).toEqual(beforeStep);
  await page.reload(); await open(); await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(6);
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("point-curve-saved.png") });
});
