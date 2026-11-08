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
  const setArc = async (index: number, points: number[][]) => {
    for (const [slot, label] of ["起点", "经过点", "终点"].entries()) {
      for (const [axis, name] of ["X", "Y"].entries()) {
        await page.getByLabel(`圆弧 ${index} ${label} ${name}`, { exact: true }).fill(String(points[slot][axis]));
      }
    }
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
    for (const entity of input.arguments.sketch.entities as SketchEntity[]) {
      if (entity.type !== "arc") continue;
      const solved = preview.entities.find((item) => item.entity_id === entity.entity_id);
      expect(solved?.type).toBe("arc");
      if (solved?.type !== "arc") throw new Error("Missing solved arc");
      expect(solved.support_circle).toEqual(entity.support_circle);
      for (const key of ["start", "through", "end"] as const) {
        expect(Math.hypot(solved[key][0] - entity[key][0], solved[key][1] - entity[key][1])).toBeLessThanOrEqual(1e-9);
      }
    }
    await writeFile(test.info().outputPath(`${basename}.json`), JSON.stringify({ input, preview }, null, 2));
    return { input: input.arguments.sketch as Sketch, preview };
  };
  const finish = async (expectedVolume: number, solids: number, basename: string) => {
    const baseline = await solve(`${basename}-before-adopt`);
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    for (let cycle = 0; cycle < 5; cycle++) {
      const next = await solve(`${basename}-adopt-cycle-${cycle}`);
      for (const entity of baseline.input.entities) {
        if (entity.type !== "arc") continue;
        for (const entities of [next.input.entities, next.preview.entities]) {
          const actual = entities.find((item) => item.entity_id === entity.entity_id);
          if (actual?.type !== "arc") throw new Error("Missing adopted arc");
          expect(actual.support_circle).toEqual(entity.support_circle);
          for (const key of ["start", "through", "end"] as const) {
            expect(Math.hypot(actual[key][0] - entity[key][0], actual[key][1] - entity[key][1])).toBeLessThanOrEqual(1e-9);
          }
        }
      }
      await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
    }
    await page.getByRole("button", { name: "适合草图", exact: true }).click();
    await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath(`${basename}.png`) });
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click(); await save(2, basename);
    const saved = (await read()).sketches[0];
    await page.getByRole("button", { name: /^草图/ }).click();
    await expect(canvas.locator(".sketch-entity-hit")).toHaveCount(saved.entities.length);
    await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(saved.constraints.length);
    for (const constraint of saved.constraints) await expect(page.locator(`.sketch-constraint-list [data-constraint-id="${constraint.constraint_id}"]`)).toBeVisible();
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
  return { dialog, canvas, toolbar, tool, clickAt, select, fix, setArc, solve, finish };
}

function checkArc(entity: SketchEntity, start: number[], end: number[], sweep: number) {
  if (entity.type !== "arc") throw new Error("Expected arc");
  expect(entity.support_circle).toEqual({ center_mm: [0, 0], radius_mm: 10 });
  for (const axis of [0, 1]) { expect(entity.start[axis]).toBeCloseTo(start[axis], 6); expect(entity.end[axis]).toBeCloseTo(end[axis], 6); }
  const geometry = arcGeometry(entity)!;
  expect(geometry.center[0]).toBeCloseTo(0, 6); expect(geometry.center[1]).toBeCloseTo(0, 6);
  expect(geometry.radius).toBeCloseTo(10, 6); expect(geometry.sweep).toBeCloseTo(sweep, 6);
}

async function confirmEdit(page: Page, tool: () => Promise<void>, click: () => Promise<void>, accept = true) {
  await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "选择 / 拖动", exact: true }).click();
  const target = page.getByRole("application", { name: "草图画布" }).getByRole("button", { name: "草图实体 1 圆弧", exact: true });
  await target.focus(); await target.press("Enter");
  await tool();
  const wait = page.waitForEvent("dialog", { timeout: 10_000 }), action = click();
  const confirmation = await wait;
  expect(confirmation.message()).toMatch(/移除 1 条关联约束/);
  if (accept) await confirmation.accept(); else await confirmation.dismiss();
  await action;
}

test("tangent circle boundaries trim and extend a CCW arc with cancellation and retain a quarter-cylinder STEP", async ({ page }) => {
  const ctx = await begin(page, "P9.5 圆切点修剪延伸");
  await page.getByLabel("捕捉", { exact: true }).uncheck();
  await ctx.tool("画圆弧"); await ctx.clickAt(10, 0); await ctx.clickAt(0, 10); await ctx.clickAt(-10, 0);
  await ctx.tool("画圆"); await ctx.clickAt(0, 15); await ctx.clickAt(0, 20);
  await page.getByLabel("圆 2 构造几何", { exact: true }).check();
  await ctx.fix(1, "圆弧"); await ctx.fix(2, "圆");
  const original = await ctx.solve("circle-source");
  const trim = () => ctx.tool("修剪"), extend = () => ctx.tool("延伸");
  const trimClick = () => ctx.clickAt(-Math.sqrt(50), Math.sqrt(50));
  await confirmEdit(page, trim, trimClick, false);
  const cancelled = await ctx.solve("circle-trim-cancelled"); expect(cancelled.input).toEqual(original.input);
  await confirmEdit(page, trim, trimClick);
  const trimmed = await ctx.solve("circle-trimmed");
  expect(trimmed.input.entities[0].entity_id).toBe(original.input.entities[0].entity_id);
  expect(trimmed.input.entities.slice(1)).toEqual(original.input.entities.slice(1));
  expect(trimmed.input.constraints).toEqual(original.input.constraints.slice(1));
  checkArc(trimmed.input.entities[0], [10, 0], [0, 10], Math.PI / 2);
  await ctx.fix(1, "圆弧");
  await ctx.tool("画圆"); await ctx.clickAt(-15, 0); await ctx.clickAt(-20, 0);
  await page.getByLabel("圆 3 构造几何", { exact: true }).check(); await ctx.fix(3, "圆");
  await confirmEdit(page, extend, () => ctx.clickAt(0, 10));
  const extended = await ctx.solve("circle-extended"); checkArc(extended.input.entities[0], [10, 0], [-10, 0], Math.PI);
  await ctx.fix(1, "圆弧"); await confirmEdit(page, trim, trimClick);
  const final = await ctx.solve("circle-final-quarter"); checkArc(final.input.entities[0], [10, 0], [0, 10], Math.PI / 2);
  await ctx.fix(1, "圆弧");
  await ctx.tool("画直线"); await ctx.clickAt(0, 10); await ctx.clickAt(0, 0); await ctx.fix(4);
  await ctx.tool("画直线"); await ctx.clickAt(0, 0); await ctx.clickAt(10, 0); await ctx.fix(5);
  const closed = await ctx.solve("circle-quarter-closed");
  expect(closed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
  const project = await ctx.finish(100 * Math.PI, 1, "circle-boundary-quarter");
  expect(project.sketches[0].entities[0].entity_id).toBe(original.input.entities[0].entity_id);
  for (const axis of [0, 1, 2]) {
    expect(project.geometry!.bounding_box.min[axis]).toBeCloseTo(0, 6);
    expect(project.geometry!.bounding_box.max[axis]).toBeCloseTo([10, 10, 4][axis], 6);
  }
});

test("a finite arc boundary filters the second root and edits both CW arc endpoints into a sixty-degree STEP sector", async ({ page }) => {
  const ctx = await begin(page, "P9.5 圆弧边界修剪延伸");
  await page.getByLabel("捕捉", { exact: true }).uncheck();
  const root50 = Math.sqrt(50), root75 = Math.sqrt(75);
  await ctx.tool("画圆弧"); await ctx.clickAt(10, 0); await ctx.clickAt(root50, -root50); await ctx.clickAt(0, -10);
  await ctx.setArc(1, [[10, 0], [root50, -root50], [0, -10]]);
  await ctx.tool("画圆弧"); await ctx.clickAt(0, 0); await ctx.clickAt(10 - root50, -root50); await ctx.clickAt(10, -10);
  await ctx.setArc(2, [[0, 0], [10 - root50, -root50], [10, -10]]);
  await page.getByLabel("圆弧 2 构造几何", { exact: true }).check();
  await ctx.fix(1, "圆弧"); await ctx.fix(2, "圆弧");
  const original = await ctx.solve("arc-source");
  await ctx.tool("画圆"); await ctx.clickAt(0, 0); await ctx.clickAt(10, 0); await page.getByLabel("圆 3 构造几何", { exact: true }).check();
  const beforeCoincident = await ctx.solve("arc-coincident-before");
  await ctx.select([1], ["圆弧"]);
  await ctx.tool("修剪"); await ctx.clickAt(root50, -root50);
  await expect(page.locator(".sketch-canvas-panel").getByRole("alert")).toContainText(/同圆|重合/);
  const rejected = await ctx.solve("arc-coincident-rejected"); expect(rejected.input).toEqual(beforeCoincident.input);
  await ctx.select([3], ["圆"]); await ctx.tool("删除选中");
  await confirmEdit(page, () => ctx.tool("修剪"), () => ctx.clickAt(Math.sqrt(75), -5));
  const trimmed = await ctx.solve("arc-start-trimmed");
  checkArc(trimmed.input.entities[0], [5, -root75], [0, -10], -Math.PI / 6);
  expect(trimmed.input.entities[0].entity_id).toBe(original.input.entities[0].entity_id);
  expect(trimmed.input.entities[1]).toEqual(original.input.entities[1]);
  await ctx.fix(1, "圆弧");
  await ctx.tool("画圆"); await ctx.clickAt(15, 0); await ctx.clickAt(20, 0);
  await page.getByLabel("圆 3 构造几何", { exact: true }).check(); await ctx.fix(3, "圆");
  const beforeExtend = await ctx.solve("arc-tangent-extend-before");
  try {
    await confirmEdit(page, () => ctx.tool("延伸"), () => ctx.clickAt(5, -root75));
  } catch (error) {
    const feedback = await page.locator(".sketch-canvas-panel").getByRole("alert").innerText();
    const afterExtend = await ctx.solve("arc-tangent-extend-rejected");
    expect(afterExtend.input).toEqual(beforeExtend.input);
    await writeFile(test.info().outputPath("arc-tangent-extend-unaccepted.json"), JSON.stringify({ feedback, draftUnchanged: true, completeChain: false }, null, 2));
    await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("arc-tangent-extend-unaccepted.png") });
    throw error;
  }
  const extended = await ctx.solve("arc-start-extended"); checkArc(extended.input.entities[0], [10, 0], [0, -10], -Math.PI / 2);
  await ctx.fix(1, "圆弧");
  const angle = -80 * Math.PI / 180;
  await confirmEdit(page, () => ctx.tool("修剪"), () => ctx.clickAt(10 * Math.cos(angle), 10 * Math.sin(angle)));
  const final = await ctx.solve("arc-final-sector"); checkArc(final.input.entities[0], [10, 0], [5, -root75], -Math.PI / 3);
  await ctx.fix(1, "圆弧");
  await ctx.tool("画直线"); await ctx.clickAt(5, -root75); await ctx.clickAt(0, 0); await ctx.fix(4);
  await ctx.tool("画直线"); await ctx.clickAt(0, 0); await ctx.clickAt(10, 0); await ctx.fix(5);
  const closed = await ctx.solve("arc-sector-closed"); expect(closed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
  const project = await ctx.finish(200 * Math.PI / 3, 1, "arc-boundary-sector");
  for (const axis of [0, 1, 2]) {
    expect(project.geometry!.bounding_box.min[axis]).toBeCloseTo([0, -root75, 0][axis], 6);
    expect(project.geometry!.bounding_box.max[axis]).toBeCloseTo([10, 0, 4][axis], 6);
  }
});
