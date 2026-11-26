import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { parseProject } from "../src/schema";

test("feature suppression preserves drafts, real STEP material and failed restoration", async ({ page }) => {
  page.setDefaultTimeout(20_000);
  page.on("dialog", (dialog) => void dialog.accept());
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.6 特征抑制恢复");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.6 特征抑制恢复");
  const id = await page.getByLabel("切换项目").inputValue();
  await page.evaluate(async (id) => {
    const points = [[0, 0], [20, 0], [20, 20], [0, 20]];
    const changes = [
      { tool: "create_sketch", arguments: { sketch: { sketch_id: "profile", name: "块体截面", plane: "XY",
        entities: points.map((start, i) => ({ entity_id: `e${i}`, type: "line", start, end: points[(i + 1) % 4] })),
        constraints: points.map((_, i) => ({ kind: "fixed", entity_ids: [`e${i}`] })) } } },
      { tool: "create_feature", arguments: { feature: { feature_id: "block", name: "块体", type: "extrude",
        parameters: { sketch_id: "profile", length: 20 }, depends_on: [] } } },
      { tool: "create_sketch", arguments: { sketch: { sketch_id: "hole-profile", name: "圆孔截面", plane: "XY",
        entities: [{ entity_id: "rim", type: "circle", center: [10, 10], radius: 2 }],
        constraints: [{ kind: "fixed", entity_ids: ["rim"] }] } } },
      { tool: "create_feature", arguments: { feature: { feature_id: "hole", name: "圆孔", type: "hole",
        parameters: { sketch_id: "hole-profile", length: 20 }, depends_on: ["block"] } } },
    ];
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1,
        arguments: { idempotency_key: "suppression-browser-seed", changes } }) });
    if (!response.ok) throw new Error(await response.text());
  }, id);
  await page.reload();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session")! } });
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  }, id));
  const select = async (name: string) => { await page.locator(".feature-select[aria-pressed]").filter({ hasText: name }).click(); };
  const save = async (version: number, status = 200) => {
    const pending = page.waitForResponse((r) => r.url().endsWith(`/projects/${id}/tools`)
      && r.request().postDataJSON()?.tool === "apply_design_changes");
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    const response = await pending;
    expect(response.status(), await response.text()).toBe(status);
    await expect.poll(async () => (await read()).current_version).toBe(version);
  };
  const downloadAndCheck = async (label: string, hole: boolean) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const pending = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const path = test.info().outputPath(`${label}.step`);
    await (await pending).saveAs(path);
    const receipt = execFileSync(resolve("../.venv/bin/python"), ["-c", `
import sys,json,math
import cadquery as cq
actual=cq.importers.importStep(sys.argv[1]).val()
expected=cq.Solid.makeBox(20,20,20)
if sys.argv[2]=='hole': expected=expected.cut(cq.Solid.makeCylinder(2,20,cq.Vector(10,10,0)))
assert actual.isValid() and len(actual.Solids())==1
assert abs(actual.Volume()-expected.Volume())<=1e-7
diff=[actual.cut(expected).Volume(),expected.cut(actual).Volume()]
assert max(diff)<=1e-7,diff
print(json.dumps({'volume_mm3':actual.Volume(),'bidirectional_material_mm3':diff}))
`, path, hole ? "hole" : "solid"], { encoding: "utf-8" });
    writeFileSync(test.info().outputPath(`${label}-material.json`), receipt);
  };
  const initial = await read();
  await downloadAndCheck("initial", true);
  await select("圆孔");
  await page.getByRole("button", { name: "抑制 圆孔", exact: true }).click();
  await expect(page.getByRole("button", { name: "恢复 圆孔", exact: true })).toBeVisible();
  expect((await read()).current_version).toBe(2);
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await expect(page.getByRole("button", { name: "抑制 圆孔", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click();
  await page.reload();
  await select("圆孔");
  await expect(page.getByRole("button", { name: "恢复 圆孔", exact: true })).toBeVisible();
  await save(3);
  await downloadAndCheck("suppressed", false);
  await page.screenshot({ path: test.info().outputPath("suppressed.png"), animations: "disabled" });
  await select("圆孔");
  await page.getByRole("button", { name: "恢复 圆孔", exact: true }).click();
  await save(4);
  await downloadAndCheck("restored", true);
  const restored = await read();
  expect(restored.instances).toEqual(initial.instances);
  expect(restored.features.map(({ feature_id, created_at, parameters }) => ({ feature_id, created_at, parameters })))
    .toEqual(initial.features.map(({ feature_id, created_at, parameters }) => ({ feature_id, created_at, parameters })));
  await select("圆孔");
  await page.getByRole("button", { name: "抑制 圆孔", exact: true }).click();
  await save(5);
  await page.evaluate(async ({ id, sketch }) => {
    const circle = sketch.entities[0];
    if (circle.type !== "circle") throw new Error("expected circle");
    circle.center = [100, 100];
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
      body: JSON.stringify({ tool: "update_sketch", expected_version: 5, arguments: { sketch } }) });
    if (!response.ok) throw new Error(await response.text());
  }, { id, sketch: restored.sketches.find((s) => s.sketch_id === "hole-profile")! });
  await page.reload();
  await select("圆孔");
  const before = await read();
  await page.getByRole("button", { name: "恢复 圆孔", exact: true }).click();
  await save(6, 422);
  expect(await read()).toEqual(before);
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("restore-failed.png"), animations: "disabled" });
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await downloadAndCheck("failed-kept", false);
});
