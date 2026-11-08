import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Sketch, type SketchEntity } from "../src/schema";
import { arcGeometry, entityPoint } from "../src/sketchGeometry";

async function begin(page: Page, name: string) {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  const projectSelect = page.getByLabel("切换项目"), previousId = await projectSelect.inputValue();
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
  const select = async (indices: number[], types: string[] = indices.map(() => "直线")) => {
    await tool("选择 / 拖动");
    for (let slot = 0; slot < indices.length; slot++) {
      const entity = canvas.getByRole("button", { name: `草图实体 ${indices[slot]} ${types[slot]}`, exact: true });
      await entity.focus(); await entity.press(slot ? "Shift+Enter" : "Enter");
      await expect(entity).toHaveAttribute("aria-pressed", "true");
    }
  };
  const fix = async (index: number, type = "直线") => {
    await select([index], [type]);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  };
  const solve = async (basename: string) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
      && response.request().postDataJSON()?.tool === "preview_sketch");
    await page.getByRole("button", { name: "求解草稿", exact: true }).click();
    const response = await wait;
    expect(response.status(), await response.text()).toBe(200);
    const input = response.request().postDataJSON(), preview = sketchPreviewSchema.parse((await response.json()).result);
    expect(preview.source_version).toBe(input.expected_version);
    expect(preview.source_version).toBe((await read()).current_version);
    await writeFile(test.info().outputPath(`${basename}.json`), JSON.stringify({ input, preview }, null, 2));
    return { input: input.arguments.sketch as Sketch, preview };
  };
  const pattern = async (indices: number[], types: string[], count: number, center: [number, number], step: number) => {
    await select(indices, types); await tool("圆周阵列");
    await page.getByLabel("阵列数量（含原件）", { exact: true }).fill(String(count));
    await page.getByLabel("阵列圆心 X", { exact: true }).fill(String(center[0]));
    await page.getByLabel("阵列圆心 Y", { exact: true }).fill(String(center[1]));
    await page.getByLabel("阵列角步距", { exact: true }).fill(String(step));
    await page.getByRole("button", { name: "创建阵列", exact: true }).click();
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
      const row = page.locator(`.sketch-constraint-list [data-constraint-id="${constraint.constraint_id}"]`);
      await expect(row).toBeVisible();
      if (constraint.kind === "circular_pattern") {
        const n = index + 1, relation = constraint.pattern!;
        if (!("center_mm" in relation)) throw new Error("Expected circular pattern parameters");
        await expect(row.locator("strong")).toHaveText(`约束 ${n} · 圆周阵列`);
        await expect(page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true })).toHaveValue(String(constraint.entity_ids.length / relation.source_count));
        await expect(page.getByLabel(`约束 ${n} 圆心 X（mm）`, { exact: true })).toHaveValue(String(relation.center_mm[0]));
        await expect(page.getByLabel(`约束 ${n} 圆心 Y（mm）`, { exact: true })).toHaveValue(String(relation.center_mm[1]));
        await expect(page.getByLabel(`约束 ${n} 角步距（°）`, { exact: true })).toHaveValue(String(relation.step_degrees));
        await row.getByRole("button", { name: "选择源实体", exact: true }).click();
        await expect(canvas.locator('.sketch-entity-hit[aria-pressed="true"]')).toHaveCount(relation.source_count);
        for (const id of constraint.entity_ids.slice(0, relation.source_count)) {
          const index = saved.entities.findIndex((entity) => entity.entity_id === id), entity = saved.entities[index];
          const type = entity.type === "line" ? "直线" : entity.type === "arc" ? "圆弧" : "圆";
          await expect(canvas.getByRole("button", { name: `草图实体 ${index + 1} ${type}`, exact: true })).toHaveAttribute("aria-pressed", "true");
        }
      }
    }
    const reopened = await solve(`${basename}-reopened`);
    expect(reopened.input.entities).toEqual(saved.entities); expect(reopened.input.constraints).toEqual(saved.constraints);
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
    expect(stale.status).toBe(409); expect(stale.body.detail.code).toBe("version_conflict");
    expect(await read()).toEqual(project);
    await writeFile(test.info().outputPath(`${basename}-stale.json`), JSON.stringify(stale, null, 2));
    await writeFile(test.info().outputPath(`${basename}-project.json`), JSON.stringify(project, null, 2));
    await page.screenshot({ path: test.info().outputPath(`${basename}-solid.png`) });
    for (const [format, label] of [["step", "STEP 精确实体"], ["json", "完整项目 JSON"]]) {
      await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
      const downloadWait = page.waitForEvent("download");
      const responseWait = page.waitForResponse((response) => response.url().includes(`/projects/${projectId}/export/${format}?`));
      await page.getByRole("button", { name: label, exact: true }).click();
      const download = await downloadWait, response = await responseWait;
      expect(response.status()).toBe(200); expect(new URL(response.url()).searchParams.get("version")).toBe("3");
      await download.saveAs(test.info().outputPath(`${basename}-v3.${format}`));
      const contents = await readFile((await download.path())!, "utf8");
      if (format === "step") expect(contents).toContain("ISO-10303-21");
      else expect(parseProject(JSON.parse(contents).project)).toEqual({ ...project, geometry: null, assembly: [], checks: [], history: [] });
    }
    return project;
  };
  return { dialog, canvas, toolbar, tool, clickAt, select, fix, solve, pattern, finish };
}

function closePoint(actual: number[], expected: number[]) {
  expect(actual).toHaveLength(expected.length);
  actual.forEach((value, index) => expect(value).toBeCloseTo(expected[index], 6));
}

function rotated(source: SketchEntity, copy: SketchEntity, center: [number, number], degrees: number) {
  expect(copy.type).toBe(source.type);
  expect(copy.entity_id).not.toBe(source.entity_id);
  const angle = degrees * Math.PI / 180, c = Math.cos(angle), s = Math.sin(angle);
  const point = (actual: number[], from: number[]) => closePoint(actual, [
    center[0] + c * (from[0] - center[0]) - s * (from[1] - center[1]),
    center[1] + s * (from[0] - center[0]) + c * (from[1] - center[1]),
  ]);
  if (source.type === "line" && copy.type === "line") { point(copy.start, source.start); point(copy.end, source.end); }
  else if (source.type === "arc" && copy.type === "arc") {
    point(copy.start, source.start); point(entityPoint(copy, .5), entityPoint(source, .5)); point(copy.end, source.end);
    point(copy.support_circle.center_mm, source.support_circle.center_mm);
    expect(arcGeometry(copy)!.radius).toBeCloseTo(arcGeometry(source)!.radius, 6);
    expect(arcGeometry(copy)!.sweep).toBeCloseTo(arcGeometry(source)!.sweep, 6);
  } else if (source.type === "circle" && copy.type === "circle") { point(copy.center, source.center); expect(copy.radius).toBeCloseTo(source.radius, 6); }
  else throw new Error("Expected line, arc, or circle rotation");
}

test("rectangle circular pattern follows source center and signed angle, preserves quantity cancellation, and exports three exact STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 矩形关联圆周阵列");
  await expect(ctx.toolbar.getByRole("button", { name: "圆周阵列", exact: true })).toBeDisabled();
  await expect(page.getByLabel("选中实体的约束", { exact: true }).locator('option[value="circular_pattern"]')).toHaveCount(0);
  await ctx.tool("画矩形"); await ctx.clickAt(20, 0); await ctx.clickAt(30, 6);
  for (const index of [1, 2, 3, 4]) await ctx.fix(index);
  const original = await ctx.solve("rectangle-source");
  await ctx.select([1, 2, 3, 4]); await ctx.tool("圆周阵列");
  await expect(page.getByLabel("阵列步距 X", { exact: true })).toHaveCount(0);
  await page.getByLabel("阵列圆心 X", { exact: true }).fill("2");
  await page.getByLabel("阵列圆心 X", { exact: true }).press("Escape");
  await expect(page.getByLabel("阵列数量（含原件）", { exact: true })).toBeHidden();
  await expect(ctx.dialog).toBeVisible();
  const cancelled = await ctx.solve("rectangle-tool-cancelled");
  expect(cancelled.input.entities).toEqual(original.input.entities); expect(cancelled.input.constraints).toEqual(original.input.constraints);
  await ctx.pattern([1, 2, 3, 4], Array(4).fill("直线"), 3, [0, 0], 90);
  const patterned = await ctx.solve("rectangle-patterned"), n = original.input.constraints.length + 1;
  expect(patterned.input.entities.slice(0, 4)).toEqual(original.input.entities);
  expect(patterned.input.constraints.slice(0, n - 1)).toEqual(original.input.constraints);
  expect(patterned.input.constraints[n - 1]).toMatchObject({ kind: "circular_pattern", pattern: { source_count: 4, center_mm: [0, 0], step_degrees: 90 }, value: null, positions: null, driving: true });
  expect(patterned.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 3 });
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 4; slot++)
    rotated(patterned.preview.entities[slot], patterned.preview.entities[group * 4 + slot], [0, 0], group * 90);
  for (const label of ["直线 1 终点 X", "直线 2 起点 X", "直线 2 终点 X", "直线 3 起点 X"])
    await page.getByLabel(label, { exact: true }).fill("32");
  await page.getByLabel(`约束 ${n} 圆心 X（mm）`, { exact: true }).fill("2");
  await page.getByLabel(`约束 ${n} 圆心 Y（mm）`, { exact: true }).fill("-3");
  await page.getByLabel(`约束 ${n} 角步距（°）`, { exact: true }).fill("-90");
  await page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
  const changed = await ctx.solve("rectangle-source-center-angle-changed");
  expect(changed.input.entities.slice(4)).toEqual(patterned.input.entities.slice(4));
  expect(changed.input.constraints.slice(0, n - 1)).toEqual(original.input.constraints);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 4; slot++)
    rotated(changed.preview.entities[slot], changed.preview.entities[group * 4 + slot], [2, -3], -group * 90);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true }).fill("4");
  await page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
  const increased = await ctx.solve("rectangle-count-increased");
  expect(increased.input.entities.slice(0, 12)).toEqual(changed.preview.entities);
  expect(new Set(increased.input.entities.map((entity) => entity.entity_id)).size).toBe(16);
  expect(increased.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  await ctx.fix(13);
  const linked = await ctx.solve("rectangle-count-linked-fixed");
  for (const accept of [false, true]) {
    await page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true }).fill("3");
    const wait = page.waitForEvent("dialog"), click = page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
    const confirmation = await wait;
    expect(confirmation.message()).toBe("减少数量会删除 4 个副本，并移除 1 个关联约束。继续？");
    if (accept) await confirmation.accept(); else await confirmation.dismiss();
    await click;
    const result = await ctx.solve(accept ? "rectangle-count-decreased" : "rectangle-count-cancelled");
    expect(result.input.entities).toEqual(accept ? linked.input.entities.slice(0, 12) : linked.input.entities);
    expect(result.input.constraints).toHaveLength(accept ? n : n + 1);
    if (!accept) expect(result.input.constraints).toEqual(linked.input.constraints);
    else expect(result.input.constraints[n - 1].entity_ids).toEqual(result.input.entities.map((entity) => entity.entity_id));
  }
  const project = await ctx.finish(864, 3, "rectangle-circular-pattern");
  closePoint(project.geometry!.bounding_box.min, [-28, -33, 0]); closePoint(project.geometry!.bounding_box.max, [32, 6, 4]);
});

test("mixed circular pattern preserves construction and directed major arcs, rejects bad parameters, and exports four exact STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 圆弧整圆关联圆周阵列");
  await ctx.tool("画圆弧"); await ctx.clickAt(20, 0); await ctx.clickAt(30, 10); await ctx.clickAt(30, 0);
  await ctx.tool("画直线"); await ctx.clickAt(30, 0); await ctx.clickAt(20, 0);
  await ctx.tool("画圆"); await ctx.clickAt(25, -15); await ctx.clickAt(28, -15);
  const types = ["圆弧", "直线", "圆"];
  for (let slot = 0; slot < 3; slot++) {
    await page.getByLabel(`${types[slot]} ${slot + 1} 构造几何`, { exact: true }).check();
    await ctx.fix(slot + 1, types[slot]);
  }
  const original = await ctx.solve("mixed-source"), first = original.preview.entities[0];
  if (first.type !== "arc") throw new Error("Expected source arc");
  expect(arcGeometry(first)!.sweep).toBeCloseTo(-1.5 * Math.PI, 6);
  for (const [count, center, angle] of [
    [1, [0, 0], 90], [3, [0, 0], 0], [3, [0, 0], 360], [3, [0, 0], -360],
    [4, [0, 0], 120], [3, [10001, 0], 90],
  ] as [number, [number, number], number][]) {
    await ctx.pattern([1, 2, 3], types, count, center, angle);
    await expect(page.locator(".sketch-canvas-panel")).toContainText(/数量|角|非零|10000|圆心|重合/);
    await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(3);
    await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(3);
    await page.getByLabel("阵列角步距", { exact: true }).press("Escape");
    await expect(ctx.dialog).toBeVisible();
  }
  const invalidDrafts = await ctx.solve("mixed-invalid-drafts");
  expect(invalidDrafts.input.entities).toEqual(original.input.entities); expect(invalidDrafts.input.constraints).toEqual(original.input.constraints);
  await ctx.pattern([1, 2, 3], types, 3, [0, 0], 90);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++) {
    const construction = page.getByLabel(`${types[slot]} ${group * 3 + slot + 1} 构造几何`, { exact: true });
    await expect(construction).toBeChecked(); await construction.uncheck();
  }
  const patterned = await ctx.solve("mixed-patterned");
  expect(patterned.input.entities.slice(0, 3)).toEqual(original.input.entities);
  expect(patterned.input.constraints.slice(0, 3)).toEqual(original.input.constraints);
  expect(patterned.input.constraints).toHaveLength(4);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++) {
    rotated(patterned.input.entities[slot], patterned.input.entities[group * 3 + slot], [0, 0], group * 90);
    rotated(patterned.preview.entities[slot], patterned.preview.entities[group * 3 + slot], [0, 0], group * 90);
  }
  expect(patterned.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  await page.getByLabel("约束 4 角步距（°）", { exact: true }).fill("180");
  await page.getByRole("button", { name: "约束 4 更新阵列", exact: true }).click();
  await expect(ctx.dialog).toContainText(/角|重合|重复/);
  const invalidUpdate = await ctx.solve("mixed-invalid-update");
  expect(invalidUpdate.input.entities).toEqual(patterned.input.entities); expect(invalidUpdate.input.constraints).toEqual(patterned.input.constraints);
  await page.getByLabel("约束 4 圆心 X（mm）", { exact: true }).fill("99");
  await page.getByLabel("约束 4 角步距（°）", { exact: true }).press("Escape");
  await expect(page.getByLabel("约束 4 圆心 X（mm）", { exact: true })).toHaveValue("0");
  await expect(page.getByLabel("约束 4 角步距（°）", { exact: true })).toHaveValue("90");
  await expect(ctx.dialog).toBeVisible();
  const coordinates: Record<string, number> = {
    "圆弧 1 起点 X": 20, "圆弧 1 起点 Y": 1,
    "圆弧 1 经过点 X": 26, "圆弧 1 经过点 Y": 7,
    "圆弧 1 终点 X": 32, "圆弧 1 终点 Y": 1,
    "直线 2 起点 X": 32, "直线 2 起点 Y": 1,
    "直线 2 终点 X": 20, "直线 2 终点 Y": 1,
    "圆 3 圆心 X": 26, "圆 3 半径": 4,
  };
  for (const [label, value] of Object.entries(coordinates)) await page.getByLabel(label, { exact: true }).fill(String(value));
  await page.getByLabel("约束 4 圆心 X（mm）", { exact: true }).fill("2");
  await page.getByLabel("约束 4 圆心 Y（mm）", { exact: true }).fill("-3");
  await page.getByLabel("约束 4 角步距（°）", { exact: true }).fill("-90");
  await page.getByRole("button", { name: "约束 4 更新阵列", exact: true }).click();
  const changed = await ctx.solve("mixed-source-center-angle-changed");
  expect(changed.input.entities.slice(3)).toEqual(patterned.input.entities.slice(3));
  const arc = changed.preview.entities[0];
  if (arc.type !== "arc") throw new Error("Expected source arc");
  expect(arcGeometry(arc)!.sweep).toBeCloseTo(-Math.PI, 6); expect(arcGeometry(arc)!.radius).toBeCloseTo(6, 6);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++) {
    rotated(changed.preview.entities[slot], changed.preview.entities[group * 3 + slot], [2, -3], -group * 90);
    expect(changed.preview.entities[slot].construction).toBe(true); expect(changed.preview.entities[group * 3 + slot].construction).toBe(false);
  }
  expect(changed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  const project = await ctx.finish(272 * Math.PI, 4, "mixed-circular-pattern");
  closePoint(project.geometry!.bounding_box.min, [-28, -33, 0]); closePoint(project.geometry!.bounding_box.max, [12, 13, 4]);
});
