import { expect, test } from "@playwright/test";
import { readFile, stat } from "node:fs/promises";
import { randomUUID } from "node:crypto";

test("first-run admin creates a CAD project and downloads STEP and PDF", async ({ page }) => {
  const username = `e2e${randomUUID().replaceAll("-", "").slice(0, 12)}`;
  const password = `P8-${randomUUID()}-Aa9!`;

  await page.goto("/");
  await expect(page.getByText("创建项目管理员", { exact: true })).toBeVisible();
  await page.getByLabel("用户名").fill(username);
  await page.getByLabel("密码").fill(password);
  await page.getByRole("button", { name: "创建管理员并登录" }).click();
  await expect(page.getByText(username, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "新建项目" }).click();
  await page.getByLabel("项目名称").fill("P8 浏览器验收外壳");
  await page.getByLabel("起始项目").selectOption("enclosure");
  await page.getByRole("button", { name: "创建并生成实体" }).click();
  await expect(page.getByText(/OCCT · \d+ 个制造实体 · 几何 v1/)).toBeVisible();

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
});
