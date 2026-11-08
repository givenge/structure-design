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
  const pattern = async (indices: number[], types: string[], count: number, step: [number, number]) => {
    await select(indices, types); await tool("线性阵列");
    await page.getByLabel("阵列数量（含原件）", { exact: true }).fill(String(count));
    await page.getByLabel("阵列步距 X", { exact: true }).fill(String(step[0]));
    await page.getByLabel("阵列步距 Y", { exact: true }).fill(String(step[1]));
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
      if (constraint.kind === "linear_pattern") {
        const n = index + 1, relation = constraint.pattern!;
        await expect(row.locator("strong")).toHaveText(`约束 ${n} · 线性阵列`);
        await expect(page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true })).toHaveValue(String(constraint.entity_ids.length / relation.source_count));
        await expect(page.getByLabel(`约束 ${n} 步距 X（mm）`, { exact: true })).toHaveValue(String(relation.step_mm[0]));
        await expect(page.getByLabel(`约束 ${n} 步距 Y（mm）`, { exact: true })).toHaveValue(String(relation.step_mm[1]));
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

function translated(source: SketchEntity, copy: SketchEntity, step: [number, number]) {
  expect(copy.type).toBe(source.type);
  expect(copy.entity_id).not.toBe(source.entity_id);
  const point = (actual: number[], from: number[]) => closePoint(actual, [from[0] + step[0], from[1] + step[1]]);
  if (source.type === "line" && copy.type === "line") { point(copy.start, source.start); point(copy.end, source.end); }
  else if (source.type === "arc" && copy.type === "arc") {
    point(copy.start, source.start); point(entityPoint(copy, .5), entityPoint(source, .5)); point(copy.end, source.end);
    point(copy.support_circle.center_mm, source.support_circle.center_mm);
    expect(arcGeometry(copy)!.radius).toBeCloseTo(arcGeometry(source)!.radius, 6);
    expect(arcGeometry(copy)!.sweep).toBeCloseTo(arcGeometry(source)!.sweep, 6);
  } else if (source.type === "circle" && copy.type === "circle") { point(copy.center, source.center); expect(copy.radius).toBeCloseTo(source.radius, 6); }
  else throw new Error("Expected line, arc, or circle translation");
}

test("linked rectangle pattern follows source and step edits, updates quantity atomically, and exports three exact STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 矩形关联线性阵列");
  await expect(ctx.toolbar.getByRole("button", { name: "线性阵列", exact: true })).toBeDisabled();
  await expect(page.getByLabel("选中实体的约束", { exact: true }).locator('option[value="linear_pattern"]')).toHaveCount(0);
  await ctx.tool("画矩形"); await ctx.clickAt(0, 0); await ctx.clickAt(10, 6);
  for (const index of [1, 2, 3, 4]) await ctx.fix(index);
  const original = await ctx.solve("rectangle-source");
  expect(original.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
  await ctx.select([1, 2, 3, 4]); await ctx.tool("线性阵列");
  await expect(page.getByLabel("阵列数量（含原件）", { exact: true })).toHaveValue("3");
  await expect(page.getByLabel("阵列步距 X", { exact: true })).toHaveValue("20");
  await expect(page.getByLabel("阵列步距 Y", { exact: true })).toHaveValue("0");
  await page.getByLabel("阵列步距 Y", { exact: true }).fill("-2");
  await page.getByLabel("阵列步距 Y", { exact: true }).press("Escape");
  await expect(page.getByLabel("阵列数量（含原件）", { exact: true })).toBeHidden();
  await expect(ctx.dialog).toBeVisible();
  const cancelled = await ctx.solve("rectangle-tool-cancelled");
  expect(cancelled.input.entities).toEqual(original.input.entities); expect(cancelled.input.constraints).toEqual(original.input.constraints);
  await ctx.pattern([1, 2, 3, 4], Array(4).fill("直线"), 3, [20, 0]);
  const patterned = await ctx.solve("rectangle-patterned"), n = original.input.constraints.length + 1;
  expect(patterned.input.entities.slice(0, 4)).toEqual(original.input.entities);
  expect(patterned.input.constraints.slice(0, n - 1)).toEqual(original.input.constraints);
  expect(patterned.input.constraints).toHaveLength(n);
  expect(patterned.input.constraints[n - 1]).toMatchObject({ kind: "linear_pattern", entity_ids: patterned.input.entities.map((entity) => entity.entity_id), pattern: { source_count: 4, step_mm: [20, 0] }, value: null, positions: null, driving: true });
  expect(new Set(patterned.input.entities.map((entity) => entity.entity_id)).size).toBe(12);
  expect(patterned.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 3 });
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 4; slot++)
    translated(patterned.preview.entities[slot], patterned.preview.entities[group * 4 + slot], [group * 20, 0]);
  const widthFields = ["直线 1 终点 X", "直线 2 起点 X", "直线 2 终点 X", "直线 3 起点 X"];
  for (const label of widthFields) await page.getByLabel(label, { exact: true }).fill("12");
  await page.getByLabel(`约束 ${n} 步距 X（mm）`, { exact: true }).fill("24");
  await page.getByLabel(`约束 ${n} 步距 Y（mm）`, { exact: true }).fill("-3");
  await page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
  const changed = await ctx.solve("rectangle-source-step-changed");
  expect(changed.input.entities.slice(4)).toEqual(patterned.input.entities.slice(4));
  expect(changed.input.constraints.slice(0, n - 1)).toEqual(original.input.constraints);
  expect(changed.input.constraints[n - 1]).toMatchObject({ pattern: { source_count: 4, step_mm: [24, -3] } });
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 4; slot++)
    translated(changed.preview.entities[slot], changed.preview.entities[group * 4 + slot], [group * 24, -group * 3]);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true }).fill("4");
  await page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
  const increased = await ctx.solve("rectangle-count-increased");
  expect(increased.input.entities.slice(0, 12)).toEqual(changed.preview.entities);
  expect(new Set(increased.input.entities.map((entity) => entity.entity_id)).size).toBe(16);
  expect(increased.input.constraints[n - 1].entity_ids).toEqual(increased.input.entities.map((entity) => entity.entity_id));
  expect(increased.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  await ctx.fix(13);
  const withLinked = await ctx.solve("rectangle-count-linked-fixed");
  expect(withLinked.input.constraints).toHaveLength(n + 1);
  await page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true }).fill("3");
  const cancelWait = page.waitForEvent("dialog");
  const cancelClick = page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
  const cancelConfirm = await cancelWait;
  expect(cancelConfirm.message()).toBe("减少数量会删除 4 个副本，并移除 1 个关联约束。继续？");
  await cancelConfirm.dismiss(); await cancelClick;
  const rejected = await ctx.solve("rectangle-count-cancelled");
  expect(rejected.input.entities).toEqual(withLinked.input.entities); expect(rejected.input.constraints).toEqual(withLinked.input.constraints);
  await page.getByLabel(`约束 ${n} 数量（含原件）`, { exact: true }).fill("3");
  const acceptWait = page.waitForEvent("dialog");
  const acceptClick = page.getByRole("button", { name: `约束 ${n} 更新阵列`, exact: true }).click();
  const acceptConfirm = await acceptWait;
  expect(acceptConfirm.message()).toBe("减少数量会删除 4 个副本，并移除 1 个关联约束。继续？");
  await acceptConfirm.accept(); await acceptClick;
  const decreased = await ctx.solve("rectangle-count-decreased");
  expect(decreased.input.entities).toEqual(withLinked.input.entities.slice(0, 12));
  expect(decreased.input.constraints.slice(0, n - 1)).toEqual(original.input.constraints);
  expect(decreased.input.constraints).toHaveLength(n);
  expect(decreased.input.constraints[n - 1].entity_ids).toEqual(decreased.input.entities.map((entity) => entity.entity_id));
  expect(decreased.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 3 });
  const project = await ctx.finish(3 * 12 * 6 * 4, 3, "rectangle-linear-pattern");
  closePoint(project.geometry!.bounding_box.min, [0, -6, 0]); closePoint(project.geometry!.bounding_box.max, [60, 6, 4]);
});

test("mixed arc chord circle pattern preserves directed arcs and construction, rejects invalid drafts, and exports four exact STEP solids", async ({ page }) => {
  const ctx = await begin(page, "P9.5 圆弧整圆关联线性阵列");
  await ctx.tool("画圆弧"); await ctx.clickAt(0, 0); await ctx.clickAt(10, 10); await ctx.clickAt(10, 0);
  await ctx.tool("画直线"); await ctx.clickAt(10, 0); await ctx.clickAt(0, 0);
  await ctx.tool("画圆"); await ctx.clickAt(5, -15); await ctx.clickAt(8, -15);
  const types = ["圆弧", "直线", "圆"];
  for (let slot = 0; slot < 3; slot++) {
    await page.getByLabel(`${types[slot]} ${slot + 1} 构造几何`, { exact: true }).check();
    await ctx.fix(slot + 1, types[slot]);
  }
  const original = await ctx.solve("circular-source");
  const originalArc = original.preview.entities[0];
  if (originalArc.type !== "arc") throw new Error("Expected source arc");
  expect(arcGeometry(originalArc)!.sweep).toBeCloseTo(-1.5 * Math.PI, 6);
  for (const invalid of [
    { count: 1, step: [-25, 20] as [number, number], error: /数量|至少.*2/ },
    { count: 3, step: [0, 0] as [number, number], error: /步距|非零/ },
    { count: 2, step: [10000, 0] as [number, number], error: /10000|坐标|越界|范围/ },
  ]) {
    await ctx.pattern([1, 2, 3], types, invalid.count, invalid.step);
    await expect(page.locator(".sketch-canvas-panel")).toContainText(invalid.error);
    await expect(ctx.canvas.locator(".sketch-entity-hit")).toHaveCount(3);
    await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(3);
    await page.getByLabel("阵列步距 X", { exact: true }).press("Escape");
    await expect(ctx.dialog).toBeVisible();
  }
  const invalidDrafts = await ctx.solve("circular-invalid-drafts");
  expect(invalidDrafts.input.entities).toEqual(original.input.entities); expect(invalidDrafts.input.constraints).toEqual(original.input.constraints);
  await ctx.pattern([1, 2, 3], types, 3, [-25, 20]);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++) {
    const construction = page.getByLabel(`${types[slot]} ${group * 3 + slot + 1} 构造几何`, { exact: true });
    await expect(construction).toBeChecked(); await construction.uncheck();
  }
  const patterned = await ctx.solve("circular-patterned");
  expect(patterned.input.entities.slice(0, 3)).toEqual(original.input.entities);
  expect(patterned.input.constraints.slice(0, 3)).toEqual(original.input.constraints);
  expect(patterned.input.constraints).toHaveLength(4);
  expect(patterned.input.constraints[3]).toMatchObject({ kind: "linear_pattern", entity_ids: patterned.input.entities.map((entity) => entity.entity_id), pattern: { source_count: 3, step_mm: [-25, 20] }, value: null, positions: null, driving: true });
  expect(new Set(patterned.input.entities.map((entity) => entity.entity_id)).size).toBe(9);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++)
    translated(patterned.preview.entities[slot], patterned.preview.entities[group * 3 + slot], [-group * 25, group * 20]);
  expect(patterned.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  await page.getByLabel("约束 4 步距 X（mm）", { exact: true }).fill("0");
  await page.getByLabel("约束 4 步距 Y（mm）", { exact: true }).fill("0");
  await page.getByRole("button", { name: "约束 4 更新阵列", exact: true }).click();
  await expect(ctx.dialog).toContainText(/步距|非零/);
  const invalidUpdate = await ctx.solve("circular-invalid-update");
  expect(invalidUpdate.input.entities).toEqual(patterned.input.entities); expect(invalidUpdate.input.constraints).toEqual(patterned.input.constraints);
  await page.getByLabel("约束 4 步距 X（mm）", { exact: true }).fill("-25");
  await page.getByLabel("约束 4 步距 Y（mm）", { exact: true }).fill("20");
  const coordinates: Record<string, number> = {
    "圆弧 1 起点 X": 0, "圆弧 1 起点 Y": 1,
    "圆弧 1 经过点 X": 6, "圆弧 1 经过点 Y": 7,
    "圆弧 1 终点 X": 12, "圆弧 1 终点 Y": 1,
    "直线 2 起点 X": 12, "直线 2 起点 Y": 1,
    "直线 2 终点 X": 0, "直线 2 终点 Y": 1,
    "圆 3 圆心 X": 6, "圆 3 半径": 4,
  };
  for (const [label, value] of Object.entries(coordinates)) await page.getByLabel(label, { exact: true }).fill(String(value));
  const changed = await ctx.solve("circular-source-changed");
  expect(changed.input.entities.slice(3)).toEqual(patterned.input.entities.slice(3));
  expect(changed.input.constraints).toEqual(patterned.input.constraints);
  const sourceArc = changed.preview.entities[0], sourceCircle = changed.preview.entities[2];
  if (sourceArc.type !== "arc" || sourceCircle.type !== "circle") throw new Error("Expected circular source entities");
  expect(arcGeometry(sourceArc)!.sweep).toBeCloseTo(-Math.PI, 6); expect(arcGeometry(sourceArc)!.radius).toBeCloseTo(6, 6);
  closePoint(sourceCircle.center, [6, -15]); expect(sourceCircle.radius).toBeCloseTo(4, 6);
  for (let group = 1; group < 3; group++) for (let slot = 0; slot < 3; slot++) {
    translated(changed.preview.entities[slot], changed.preview.entities[group * 3 + slot], [-group * 25, group * 20]);
    expect(changed.preview.entities[slot].construction).toBe(true); expect(changed.preview.entities[group * 3 + slot].construction).toBe(false);
  }
  expect(changed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 4 });
  const project = await ctx.finish(2 * (Math.PI * 6 ** 2 / 2 + Math.PI * 4 ** 2) * 4, 4, "circular-linear-pattern");
  closePoint(project.geometry!.bounding_box.min, [-50, 1, 0]); closePoint(project.geometry!.bounding_box.max, [-13, 47, 4]);
});
