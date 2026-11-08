import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { parseProject, sketchPreviewSchema, type Sketch } from "../src/schema";

export async function beginCornerSketch(page: Page, name: string) {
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
  const finish = async (expectedVolume: number, solids: number, basename: string) => {
    await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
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
  return { dialog, canvas, toolbar, tool, clickAt, select, fix, solve, finish };
}
