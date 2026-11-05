import { expect, test } from "@playwright/test";
import { readFile, stat } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { runSketchFlow } from "./p9-sketch-flow";
import { runDraftFlow } from "./p9-draft-flow";
import { runDraftLoginFlow } from "./p9-draft-login-flow";
import { runVertexFlow } from "./p9-vertex-flow";

test("first-run admin creates a CAD project and downloads STEP and PDF", async ({ page }) => {
  const username = process.env.STRUCTURE_E2E_USERNAME!;
  const password = process.env.STRUCTURE_E2E_PASSWORD!;
  await page.goto("/");
  await expect(page.getByText("创建项目管理员", { exact: true })).toBeVisible();
  await page.getByLabel("用户名").fill(username);
  await page.getByLabel("密码").fill(password);
  await page.getByRole("button", { name: "创建管理员并登录" }).click();
  await expect(page.getByText(username, { exact: true })).toBeVisible();
  await runVertexFlow(page);

  await page.getByRole("button", { name: "新建项目" }).click();
  await page.getByLabel("项目名称").fill("P8 浏览器验收外壳");
  await page.getByLabel("起始项目").selectOption("enclosure");
  await page.getByRole("button", { name: "创建并生成实体" }).click();
  await expect(page.getByText(/OCCT · \d+ 个制造实体 · 几何 v1/)).toBeVisible();
  const shellFeature = page.locator(".feature-row.root-feature .feature-select").first();
  await shellFeature.click();
  await expect(shellFeature).toHaveAttribute("aria-pressed", "true");
  await expect(shellFeature.locator("xpath=..")).toHaveClass(/selected/);
  const bossFeature = page.getByRole("button", { name: "螺丝柱 1", exact: true });
  await bossFeature.click();
  await expect(bossFeature).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: "添加特征" }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "圆孔" });
  await page.getByLabel("通道组 ID").fill("main-passage");
  await page.getByLabel("目标外部端口数量（组内一次）").fill("2");
  await page.getByLabel("目标端口 ID").fill("inlet");
  await page.getByLabel("目标通径").fill("14.4");
  await page.getByLabel("目标承口直径").fill("16.2");
  await page.getByLabel("目标承口长度").fill("23");
  await page.getByRole("button", { name: "取消" }).click();

  await page.getByRole("button", { name: "导出设计文件" }).click();
  const stepDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "STEP 精确实体" }).click();
  const step = await stepDownload;
  const stepPath = await step.path();
  expect(stepPath).not.toBeNull();
  expect((await stat(stepPath!)).size).toBeGreaterThan(0);
  expect(step.suggestedFilename()).toMatch(/\.step$/);

  await page.getByRole("button", { name: "导出设计文件" }).click();
  const pdfDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "工程图 PDF" }).click();
  const pdf = await pdfDownload;
  const pdfPath = await pdf.path();
  expect(pdfPath).not.toBeNull();
  expect((await readFile(pdfPath!)).subarray(0, 5).toString()).toBe("%PDF-");
  expect(pdf.suggestedFilename()).toMatch(/\.pdf$/);

  await page.reload();
  await expect(page.getByText(username, { exact: true })).toBeVisible();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P8 浏览器验收外壳");

  const addDatum = async (instanceName: string, datumName: string) => {
    await page.getByRole("button", { name: new RegExp(instanceName) }).first().click();
    await expect(page.getByLabel("基准名称")).toBeVisible();
    await page.getByLabel("基准名称").fill(datumName);
    await page.getByRole("button", { name: "暂存基准" }).click();
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  };
  await addDatum("下壳", "求解固定框架");
  await addDatum("独立盖板", "求解活动框架");
  await page.getByRole("button", { name: /下壳/ }).first().click();
  const mateForm = page.locator("form").filter({ has: page.getByLabel("配合类型") });
  await mateForm.getByLabel("配合到实例").selectOption({ label: "独立盖板" });
  await mateForm.getByLabel("本零件基准").selectOption({ label: "求解固定框架 · frame" });
  await mateForm.getByLabel("对方零件基准").selectOption({ label: "求解活动框架 · frame" });
  await mateForm.getByLabel("配合名称").fill("盖板框架重合");
  await mateForm.getByRole("button", { name: "添加配合" }).click();
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  await page.getByText("显式固定装配中的实例").click();
  const mateLocks = page.locator(".mate-lock-list label");
  for (let index = 0; index < await mateLocks.count(); index++) {
    const row = mateLocks.nth(index);
    if (!(await row.innerText()).includes("独立盖板")) await row.locator("input").check();
  }
  await page.getByRole("button", { name: "求解装配配合" }).click();
  await expect(page.getByText("配合已求解", { exact: true })).toBeVisible();

  for (const z of [50, 70]) {
    await page.getByRole("button", { name: "添加特征" }).first().click();
    await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
    await page.getByLabel("目标零件 / 创建独立零件").selectOption({ label: "新建独立零件" });
    await page.getByLabel("Z 法向位置").fill(String(z));
    await page.getByRole("button", { name: "暂存特征" }).click();
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect(page.getByText(new RegExp(`OCCT · ${z === 50 ? 3 : 4} 个制造实体 · 几何 v${z === 50 ? 6 : 7}`))).toBeVisible();
  }

  await page.getByRole("button", { name: "顶", exact: true }).click();
  await page.getByRole("button", { name: "切换 B-rep 面边顶点定位" }).click();
  const viewport = page.locator(".viewport-panel canvas").first();
  const viewportBounds = await viewport.boundingBox();
  expect(viewportBounds).not.toBeNull();
  await page.mouse.click(viewportBounds!.x + viewportBounds!.width / 2, viewportBounds!.y + viewportBounds!.height / 2);
  await page.getByRole("button", { name: /草图/ }).click();
  await expect(page.getByRole("dialog", { name: "参数化草图" })).toBeVisible();
  await expect(page.getByRole("button", { name: "从选中面建立基准" })).toBeEnabled();
  await page.getByRole("button", { name: "从选中面建立基准" }).click();
  await expect(page.getByLabel("草图局部基准面").locator("option", { hasText: "平面面基准" })).toHaveCount(1);
  await page.getByRole("button", { name: "新建草图" }).click();
  await page.getByLabel("草图名称").fill("P2.9 局部面草图");
  await page.getByRole("button", { name: "添加直线", exact: true }).click();
  const faceDatum = page.getByLabel("草图局部基准面").locator("option", { hasText: "平面面基准" });
  await page.getByLabel("草图局部基准面").selectOption((await faceDatum.getAttribute("value"))!);
  await page.getByRole("button", { name: "暂存草图修改" }).click();
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  await page.getByRole("button", { name: /草图/ }).click();
  await page.getByLabel("选择草图").selectOption({ label: "P2.9 局部面草图" });
  await expect(page.getByText(/全局平面原点：/)).toBeVisible();
  await expect(page.getByText(/法向 0\.000, 0\.000, 1\.000/)).toBeVisible();
  await page.getByRole("dialog", { name: "参数化草图" }).getByRole("button", { name: "关闭", exact: true }).last().click();

  await page.getByRole("button", { name: "添加特征" }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "圆角" });
  await page.getByLabel("处理目标").selectOption("face");
  await page.getByRole("button", { name: "在视口选择一个面" }).click();
  await page.mouse.click(viewportBounds!.x + viewportBounds!.width / 2, viewportBounds!.y + viewportBounds!.height / 2);
  await expect(page.getByRole("dialog", { name: "添加参数化特征" })).toBeVisible();
  await page.getByLabel("特征类型").selectOption({ label: "圆角" });
  await expect(page.getByRole("button", { name: "暂存特征" })).toBeEnabled();
  await page.getByRole("button", { name: "取消" }).click();

  await page.getByRole("button", { name: /草图/ }).click();
  await page.getByRole("button", { name: "新建草图" }).click();
  await page.getByLabel("草图名称").fill("P2.8 可编辑草图");
  await page.getByRole("button", { name: "添加直线", exact: true }).click();
  await page.getByLabel("草图平面").selectOption("XZ");
  await page.getByRole("button", { name: "添加圆弧" }).click();
  await page.getByRole("button", { name: "添加圆", exact: true }).click();
  await page.getByLabel("直线 1 构造几何").check();
  await page.getByRole("button", { name: "添加约束" }).click();
  await page.getByLabel("约束 1 类型").selectOption("length");
  await page.getByLabel("约束 1 数值（mm）").fill("12");
  await page.getByRole("button", { name: "添加约束" }).click();
  await page.getByLabel("约束 2 实体 1").selectOption({ label: "圆 3" });
  await page.getByRole("button", { name: "添加约束" }).click();
  await page.getByLabel("约束 3 实体 1").selectOption({ label: "圆弧 2" });
  await page.getByRole("button", { name: "暂存草图修改" }).click();
  await expect(page.getByRole("button", { name: /保存\d+项修改为新版本/ })).toBeEnabled();
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  await page.getByRole("button", { name: /草图/ }).click();
  await page.getByLabel("选择草图").selectOption({ label: "P2.8 可编辑草图" });
  await expect(page.getByText(/求解：欠约束 · \d+ 个自由度/)).toBeVisible();
  await expect(page.getByText("3 个实体 · 3 个约束 · 2 个轮廓 · 1 个闭合轮廓")).toBeVisible();
  await page.getByLabel("圆 3 半径").fill("6");
  await page.getByRole("button", { name: "暂存草图修改" }).click();
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  await page.getByRole("button", { name: /草图/ }).click();
  await page.getByLabel("选择草图").selectOption({ label: "P2.8 可编辑草图" });
  await expect(page.getByText("3 个实体 · 3 个约束 · 2 个轮廓 · 1 个闭合轮廓")).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "删除约束 3" }).click();
  await page.getByRole("button", { name: "删除圆 3" }).click();
  await page.getByRole("button", { name: "暂存草图修改" }).click();
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  await page.getByRole("button", { name: /草图/ }).click();
  await page.getByLabel("选择草图").selectOption({ label: "P2.8 可编辑草图" });
  await expect(page.getByText("2 个实体 · 1 个约束 · 1 个轮廓 · 0 个闭合轮廓")).toBeVisible();
  await page.getByRole("dialog", { name: "参数化草图" }).getByRole("button", { name: "关闭", exact: true }).last().click();

  await page.getByRole("button", { name: "添加特征" }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "布尔运算 / 拆分" });
  await page.getByLabel("目标零件").selectOption({ index: 1 });
  await page.getByLabel("工具零件").selectOption({ index: 1 });
  await page.getByLabel("运算", { exact: true }).selectOption("fuse");
  await page.getByLabel("特征名称").fill("两个独立零件并集");
  await page.getByRole("button", { name: "暂存特征" }).click();
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  await expect(page.locator(".tree-root .mono")).toHaveText("5");
  await expect(page.getByText(/OCCT · 4 个制造实体 · 几何 v\d+/)).toBeVisible();
  await runSketchFlow(page);
  await runDraftFlow(page);
  await runDraftLoginFlow(page, username, password);
});
