import { expect, test } from "@playwright/test";
import { sketchPreviewSchema } from "../src/schema";

test("full circles can be constrained tangent through the sketch editor", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const needsSetup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: needsSetup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 整圆相切验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.5 整圆相切验收");
  const projectId = await page.getByLabel("切换项目").inputValue();
  await page.getByRole("button", { name: /^草图/ }).click();
  await page.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("整圆相切");
  await page.getByRole("button", { name: "添加圆", exact: true }).click();
  await page.getByRole("button", { name: "添加圆", exact: true }).click();
  for (const [label, value] of Object.entries({
    "圆 1 圆心 X": 0, "圆 1 圆心 Y": 0, "圆 1 半径": 5,
    "圆 2 圆心 X": 8, "圆 2 圆心 Y": 0.5, "圆 2 半径": 2,
  })) await page.getByLabel(label, { exact: true }).fill(String(value));

  const canvas = page.getByRole("application", { name: "草图画布" });
  for (const [index, multiple] of [[1, false], [2, true]] as const) {
    const entity = canvas.getByRole("button", { name: `草图实体 ${index} 圆`, exact: true });
    await entity.focus();
    await entity.press(multiple ? "Shift+Enter" : "Enter");
  }
  await page.getByLabel("选中实体的约束", { exact: true }).selectOption("tangent");
  await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  await expect(page.getByLabel("约束 1 类型", { exact: true })).toHaveValue("tangent");

  const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
    && response.request().postDataJSON()?.tool === "preview_sketch");
  await page.getByRole("button", { name: "求解草稿", exact: true }).click();
  const response = await responsePromise;
  expect(response.status(), await response.text()).toBe(200);
  const preview = sketchPreviewSchema.parse((await response.json()).result);
  expect(preview.report).toMatchObject({ status: "underconstrained", entity_count: 2, constraint_count: 1 });
  const circles = preview.entities.filter((entity) => entity.type === "circle");
  expect(circles).toHaveLength(2);
  if (circles[0]?.type === "circle" && circles[1]?.type === "circle") {
    expect(Math.hypot(circles[1].center[0] - circles[0].center[0], circles[1].center[1] - circles[0].center[1]))
      .toBeCloseTo(circles[0].radius + circles[1].radius, 5);
  }
  await expect(page.locator(".sketch-constraint-list .sketch-item")).toHaveCount(1);
});
