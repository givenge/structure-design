import { expect, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

export async function runDraftLoginFlow(page: Page, username: string, password: string) {
  const otherUsername = `draft${randomUUID().replaceAll("-", "").slice(0, 12)}`;
  const otherPassword = `Draft-${randomUUID()}-Aa9!`;
  await page.evaluate(async (account) => {
    const response = await fetch("/api/v1/admin/users", { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      body: JSON.stringify(account) });
    if (!response.ok) throw new Error(`Create smoke account failed: ${response.status}`);
  }, { username: otherUsername, password: otherPassword });
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.12 账户草稿保护验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.12 账户草稿保护验收");
  const projectId = await page.getByLabel("切换项目").inputValue();
  await page.evaluate(() => {
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith("structure-design-draft:")) throw new DOMException("Test quota exceeded", "QuotaExceededError");
      return original.call(this, key, value);
    };
  });
  await page.getByRole("button", { name: "项目需求与澄清", exact: true }).click();
  await page.getByLabel("原始设计需求").fill("账户过期后仍需保留的唯一草稿");
  await page.getByRole("button", { name: "暂存需求与回答", exact: true }).click();
  const save = page.getByRole("button", { name: "保存1项修改为新版本", exact: true });
  await expect(page.locator(".draft-warning")).toContainText("仅保留在内存");
  const expire = async () => {
    await page.evaluate(async () => {
      const response = await fetch("/api/v1/auth/logout", { method: "POST",
        headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
      if (!response.ok) throw new Error(`Expire smoke session failed: ${response.status}`);
    });
    await save.click();
    await expect(page.getByText("登录结构设计平台", { exact: true })).toBeVisible();
  };
  const login = async (name: string, secret: string) => {
    await page.getByLabel("用户名").fill(name);
    await page.getByLabel("密码").fill(secret);
    await page.getByRole("button", { name: "登录", exact: true }).click();
  };

  await expire();
  const cancelledSession = page.waitForResponse((response) => response.url().endsWith("/auth/logout"));
  page.once("dialog", (dialog) => { expect(dialog.message()).toContain("切换账户将放弃修改"); return dialog.dismiss(); });
  await login(otherUsername, otherPassword);
  expect((await cancelledSession).status()).toBe(200);
  await expect(page.getByRole("alert")).toContainText("切换账户已取消");
  expect(await page.evaluate(() => sessionStorage.getItem("structure-design-session"))).toBeNull();
  await login(username, password);
  await expect(page.getByText(username, { exact: true })).toBeVisible();
  await expect(save).toBeEnabled();
  await expect(page.locator(".draft-warning")).toContainText("仅保留在内存");

  await expire();
  page.once("dialog", (dialog) => { expect(dialog.message()).toContain("切换账户将放弃修改"); return dialog.accept(); });
  await login(otherUsername, otherPassword);
  await expect(page.getByText(otherUsername, { exact: true })).toBeVisible();
  await expect(save).toHaveCount(0);
  await expect(page.locator(".draft-banner")).toHaveCount(0);
  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await login(username, password);
  await expect(page.getByText(username, { exact: true })).toBeVisible();
  await expect(save).toHaveCount(0);
  const saved = await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
    });
    if (!response.ok) throw new Error(`Read smoke project failed: ${response.status}`);
    return await response.json() as { current_version: number; design_brief: { request_text: string } };
  }, projectId);
  expect(saved.current_version).toBe(1);
  expect(saved.design_brief.request_text).not.toBe("账户过期后仍需保留的唯一草稿");
  await page.reload();
}
