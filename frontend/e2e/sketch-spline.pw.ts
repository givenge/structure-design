import { expect, test } from "@playwright/test";
import { parseProject, sketchPreviewSchema } from "../src/schema";

test("closed periodic splines can be drawn, fixed and extruded", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const needsSetup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: needsSetup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 周期样条验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.5 周期样条验收");
  const projectId = await page.getByLabel("切换项目").inputValue();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Project read failed: ${response.status}`);
    return response.json();
  }, projectId));
  const save = async (version: number) => {
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version);
  };

  await page.getByRole("button", { name: /^草图/ }).click();
  await page.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("周期样条截面");
  const canvas = page.getByRole("application", { name: "草图画布" });
  const position = async (u: number, v: number) => {
    await canvas.scrollIntoViewIfNeeded();
    const box = (await canvas.boundingBox())!;
    const cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    const scale = Number(await canvas.getAttribute("data-scale"));
    return { x: box.x + box.width / 2 + (u - cx) * scale, y: box.y + box.height / 2 - (v - cy) * scale };
  };
  const clickAt = async (u: number, v: number) => { const point = await position(u, v); await page.mouse.click(point.x, point.y); };
  await page.getByRole("toolbar", { name: "草图绘图工具" }).getByRole("button", { name: "画闭合样条", exact: true }).click();
  const controlPoints: [number, number][] = [[10, 0], [7, 7], [0, 9], [-7, 6], [-10, 0], [-5, -7], [2, -8], [8, -5]];
  for (const point of controlPoints) await clickAt(...point);
  await canvas.press("Enter");
  await expect(canvas.getByRole("button", { name: "草图实体 1 周期样条", exact: true })).toBeVisible();
  await expect(canvas.locator("path.sketch-entity-path")).toHaveAttribute("d", /Z$/);

  const entity = canvas.getByRole("button", { name: "草图实体 1 周期样条", exact: true });
  await entity.focus(); await entity.press("Enter");
  await page.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
  await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  await expect(page.getByLabel("约束 1 类型", { exact: true })).toHaveValue("fixed");
  const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "preview_sketch");
  await page.getByRole("button", { name: "求解草稿", exact: true }).click();
  const response = await responsePromise;
  expect(response.status(), await response.text()).toBe(200);
  const preview = sketchPreviewSchema.parse((await response.json()).result);
  expect(preview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, closed_wire_count: 1 });
  expect(preview.entities[0]).toMatchObject({ type: "spline", control_points: controlPoints });
  await page.locator(".sketch-canvas-panel").screenshot({ path: test.info().outputPath("periodic-spline-preview.png") });
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
  await save(2);

  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
  await page.getByLabel("轮廓来源").selectOption({ label: "周期样条截面" });
  await page.getByLabel("特征名称").fill("周期样条拉伸");
  await page.getByLabel("拉伸/切除长度").fill("4");
  await page.getByRole("button", { name: "暂存特征", exact: true }).click();
  await save(3);
  const project = await read();
  expect(project.geometry?.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(project.geometry!.exact!.volume_mm3).toBeGreaterThan(0);
});
