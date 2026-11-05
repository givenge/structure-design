import { expect, test, type Dialog, type Page } from "@playwright/test";
import type { SavedDraft } from "../src/draftHistory";
import type { Project } from "../src/schema";

export async function runDraftFlow(page: Page) {
  const acceptDialog = (dialog: Dialog) => void dialog.accept();
  page.on("dialog", acceptDialog);
  try {
    await page.getByRole("button", { name: "新建项目", exact: true }).click();
    await page.getByLabel("项目名称").fill("P9.12 已暂存草稿验收");
    await page.getByLabel("起始项目").selectOption("blank");
    await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
    await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.12 已暂存草稿验收");
    const projectId = await page.getByLabel("切换项目").inputValue();
    const readProject = () => page.evaluate(async (id) => {
      const response = await fetch(`/api/v1/projects/${id}`, {
        headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      });
      if (!response.ok) throw new Error(`Read project failed: ${response.status}`);
      return await response.json() as Project;
    }, projectId);
    const readDraft = () => page.evaluate((id) => {
      const key = Object.keys(localStorage).find((item) => item.startsWith("structure-design-draft:1:") && item.endsWith(`:${encodeURIComponent(id)}`));
      return key ? JSON.parse(localStorage.getItem(key)!) as SavedDraft : null;
    }, projectId);
    const stageBrief = async (text: string) => {
      await page.getByRole("button", { name: "项目需求与澄清", exact: true }).click();
      await page.getByLabel("原始设计需求").fill(text);
      await page.getByRole("button", { name: "暂存需求与回答", exact: true }).click();
      await expect(page.getByRole("dialog", { name: "项目需求与澄清", exact: true })).toHaveCount(0);
    };
    const undo = page.getByRole("button", { name: "撤销已暂存草稿", exact: true });
    const redo = page.getByRole("button", { name: "重做已暂存草稿", exact: true });
    const save = page.getByRole("button", { name: /保存\d+项修改为新版本/ });
    const discard = page.getByRole("button", { name: "放弃未保存修改", exact: true });

    await stageBrief("为传感器支架预留安装间隙");
    await page.getByRole("button", { name: /^草图/ }).click();
    await page.getByRole("button", { name: "新建草图", exact: true }).click();
    await page.getByLabel("草图名称").fill("草稿恢复轮廓");
    await page.getByRole("button", { name: "添加圆", exact: true }).click();
    await page.getByLabel("圆 1 半径", { exact: true }).fill("8");
    await page.getByRole("button", { name: "暂存草图修改", exact: true }).click();
    await expect(save).toHaveAttribute("aria-label", "保存2项修改为新版本");
    expect((await readProject()).current_version).toBe(1);
    expect((await readProject()).sketches).toHaveLength(0);
    expect((await readDraft())?.changes.map((change) => change.tool)).toEqual(["update_design_brief", "create_sketch"]);
    await undo.click();
    await expect(save).toHaveAttribute("aria-label", "保存1项修改为新版本");
    await expect(redo).toBeEnabled();
    await redo.click();
    await expect(save).toHaveAttribute("aria-label", "保存2项修改为新版本");
    await undo.click();

    await page.reload();
    await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.12 已暂存草稿验收");
    await expect(page.getByRole("status").filter({ hasText: "已恢复本机草稿" })).toBeVisible();
    await expect(page.getByText("草稿历史只记录已暂存命令；弹窗内尚未暂存的编辑不在此历史中。", { exact: true })).toBeVisible();
    await expect(redo).toBeEnabled();
    await page.screenshot({ path: test.info().outputPath("p9-draft-recovered.png") });
    await redo.click();
    await expect(save).toHaveAttribute("aria-label", "保存2项修改为新版本");
    const retryKey = (await readDraft())!.retryKey;
    await expect.poll(async () => {
      const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`)
        && response.request().postDataJSON()?.tool === "apply_design_changes");
      await save.click();
      const response = await responsePromise;
      expect(response.request().postDataJSON().arguments.idempotency_key).toBe(retryKey);
      if (response.status() === 429) {
        expect((await response.json()).detail.code).toBe("sketch_preview_busy");
        expect((await readDraft())!.retryKey).toBe(retryKey);
        expect((await readProject()).current_version).toBe(1);
      } else expect(response.status(), await response.text()).toBe(200);
      return response.status();
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(200);
    await expect.poll(async () => (await readProject()).current_version).toBe(2);
    await expect(save).toHaveCount(0);
    expect(await readDraft()).toBeNull();
    const savedProject = await readProject();
    expect(savedProject.design_brief?.request_text).toBe("为传感器支架预留安装间隙");
    expect(savedProject.sketches[0].name).toBe("草稿恢复轮廓");
    expect(savedProject.sketches[0].entities[0]).toMatchObject({ type: "circle", radius: 8 });
    const versions = await page.evaluate(async (id) => {
      const response = await fetch(`/api/v1/projects/${id}/versions`, {
        headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
      });
      if (!response.ok) throw new Error(`Read versions failed: ${response.status}`);
      return await response.json() as { version: number }[];
    }, projectId);
    expect(versions.map((item) => item.version).sort()).toEqual([1, 2]);

    await stageBrief("只保留在撤销历史中的修改");
    await undo.click();
    await expect(save).toHaveCount(0);
    await expect(discard).toBeVisible();
    await page.reload();
    await expect(undo).toBeDisabled();
    await expect(redo).toBeEnabled();
    await expect(discard).toBeVisible();
    expect((await readDraft())?.changes).toHaveLength(0);
    await discard.click();
    await expect(discard).toHaveCount(0);
    expect(await readDraft()).toBeNull();
    expect((await readProject()).current_version).toBe(2);

    await stageBrief("旧版本上的本机草稿");
    const externalVersion = await page.evaluate(async (id) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, {
        method: "POST", headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
        body: JSON.stringify({ tool: "update_design_brief", expected_version: 2, arguments: { request_text: "另一位编辑者已保存的需求" } }),
      });
      if (!response.ok) throw new Error(`Concurrent edit failed: ${response.status} ${await response.text()}`);
      return (await response.json()).project.current_version as number;
    }, projectId);
    expect(externalVersion).toBe(3);
    await save.click();
    await expect(page.locator(".error-banner")).toContainText("版本已在其他操作中更新");
    await expect(save).toBeDisabled();
    await expect(undo).toBeDisabled();
    await expect(redo).toBeDisabled();
    expect((await readDraft())?.baseVersion).toBe(2);
    expect((await readProject()).design_brief?.request_text).toBe("另一位编辑者已保存的需求");
    await page.reload();
    await expect(page.getByRole("status").filter({ hasText: "已找回基于 v2" })).toContainText("当前为 v3");
    await expect(save).toBeDisabled();
    await expect(undo).toBeDisabled();
    await expect(redo).toBeDisabled();
    await page.screenshot({ path: test.info().outputPath("p9-draft-conflict.png") });
    await discard.click();
    await expect(discard).toHaveCount(0);
    expect(await readDraft()).toBeNull();
    expect((await readProject()).current_version).toBe(3);

    await page.evaluate(() => {
      const original = Storage.prototype.setItem;
      Storage.prototype.setItem = function (key, value) {
        if (key.startsWith("structure-design-draft:")) throw new DOMException("Test quota exceeded", "QuotaExceededError");
        return original.call(this, key, value);
      };
    });
    await stageBrief("存储满时仍保留内存草稿");
    await expect(page.locator(".draft-warning")).toContainText("修改仅保留在内存");
    await expect(save).toBeEnabled();
    await page.screenshot({ path: test.info().outputPath("p9-draft-storage-warning.png") });
    await discard.click();
    await expect(discard).toHaveCount(0);
    await page.reload();
    await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.12 已暂存草稿验收");
    await expect(page.locator(".draft-banner")).toHaveCount(0);
    expect((await readProject()).current_version).toBe(3);
  } finally {
    page.off("dialog", acceptDialog);
  }
}
