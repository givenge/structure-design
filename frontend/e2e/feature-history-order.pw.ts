import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { parseProject } from "../src/schema";

test("history insertion and reorder preserve drafts, real STEP and failed versions", async ({ page }) => {
  page.setDefaultTimeout(20_000);
  page.on("dialog", (dialog) => void dialog.accept());
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.6 特征历史顺序");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.6 特征历史顺序");
  const id = await page.getByLabel("切换项目").inputValue();
  await page.evaluate(async (id) => {
    const points = [[0, 0], [20, 0], [20, 20], [0, 20]];
    const changes = [
      { tool: "create_sketch", arguments: { sketch: { sketch_id: "profile", name: "块体截面", plane: "XY",
        entities: points.map((start, index) => ({ entity_id: `e${index}`, type: "line", start, end: points[(index + 1) % 4] })),
        constraints: points.map((_, index) => ({ kind: "fixed", entity_ids: [`e${index}`] })) } } },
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
        arguments: { idempotency_key: "history-order-browser-seed", changes } }) });
    if (!response.ok) throw new Error(await response.text());
  }, id);
  await page.reload();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session")! } });
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  }, id));
  const orderNames = async () => page.locator(".feature-tree .feature-select[aria-pressed] > span:last-of-type").allTextContents();
  const openOrder = async () => {
    await page.getByRole("button", { name: "特征顺序", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "特征顺序", exact: true })).toBeVisible();
  };
  const stageOrder = async () => {
    await page.getByRole("button", { name: "暂存顺序", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "特征顺序", exact: true })).toHaveCount(0);
  };
  const save = async (version: number, status = 200) => {
    const pending = page.waitForResponse((response) => response.url().endsWith(`/projects/${id}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    const response = await pending;
    expect(response.status(), await response.text()).toBe(status);
    expect(response.request().postDataJSON().expected_version).toBe(status === 200 ? version - 1 : version);
    await expect.poll(async () => (await read()).current_version).toBe(version);
    return response.request().postDataJSON();
  };
  const downloadAndCheck = async (label: string, holeFirst: boolean) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const pending = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const path = test.info().outputPath(`${label}.step`);
    await (await pending).saveAs(path);
    const receipt = execFileSync(resolve("../.venv/bin/python"), ["-c", `
import sys,json
import cadquery as cq
actual=cq.importers.importStep(sys.argv[1]).val()
body=cq.Workplane('XY').newObject([cq.Solid.makeBox(20,20,20)])
hole=cq.Solid.makeCylinder(2,20,cq.Vector(10,10,0))
if sys.argv[2]=='hole-first': body=body.cut(hole).edges().chamfer(0.5)
else: body=body.edges().chamfer(0.5).cut(hole)
expected=body.val()
assert actual.isValid() and len(actual.Solids())==1
assert abs(actual.Volume()-expected.Volume())<=1e-7
diff=[actual.cut(expected).Volume(),expected.cut(actual).Volume()]
assert max(diff)<=1e-7,diff
cone_count=sum(face.geomType()=='CONE' for face in actual.Faces())
assert cone_count==(2 if sys.argv[2]=='hole-first' else 0)
print(json.dumps({'volume_mm3':actual.Volume(),'bidirectional_material_mm3':diff,'hole_mouth_cones':cone_count}))
`, path, holeFirst ? "hole-first" : "chamfer-first"], { encoding: "utf-8" });
    writeFileSync(test.info().outputPath(`${label}-material.json`), receipt);
    return JSON.parse(receipt) as { volume_mm3: number };
  };

  const initial = await read();
  await page.getByRole("navigation", { name: "设计工具" }).getByRole("button", { name: "添加特征", exact: true }).click();
  await page.getByLabel("特征类型").selectOption("chamfer");
  await page.getByLabel("特征名称", { exact: true }).fill("倒角");
  await page.getByLabel("倒角尺寸", { exact: true }).fill("0.5");
  await page.getByLabel("插入位置").selectOption("hole");
  await page.screenshot({ path: test.info().outputPath("insertion-draft.png"), animations: "disabled" });
  await page.getByRole("button", { name: "暂存特征", exact: true }).click();
  expect((await read()).current_version).toBe(2);
  await openOrder();
  await expect(page.getByRole("button", { name: "暂存顺序", exact: true })).toBeDisabled();
  await expect(page.getByRole("dialog", { name: "特征顺序", exact: true })).toContainText("请先保存新增或删除的特征");
  await page.keyboard.press("Escape");
  const insertionRequest = await save(3);
  expect(insertionRequest.arguments.changes).toContainEqual(expect.objectContaining({ tool: "create_feature",
    arguments: expect.objectContaining({ before_feature_id: "hole" }) }));
  const inserted = await read();
  const chamfer = inserted.features.find((feature) => feature.name === "倒角")!;
  expect(inserted.features.map((feature) => feature.feature_id)).toEqual(["block", chamfer.feature_id, "hole"]);
  expect(inserted.features.filter((feature) => feature.feature_id !== chamfer.feature_id)
    .map(({ feature_id, created_at, parameters }) => ({ feature_id, created_at, parameters })))
    .toEqual(initial.features.map(({ feature_id, created_at, parameters }) => ({ feature_id, created_at, parameters })));
  const chamferFirst = await downloadAndCheck("inserted-chamfer-first", false);

  await openOrder();
  await page.getByRole("button", { name: "上移 圆孔", exact: true }).click();
  await page.screenshot({ path: test.info().outputPath("order-dialog.png"), animations: "disabled" });
  await stageOrder();
  expect(await orderNames()).toEqual(["块体", "圆孔", "倒角"]);
  expect((await read()).current_version).toBe(3);
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  expect(await orderNames()).toEqual(["块体", "倒角", "圆孔"]);
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click();
  await page.reload();
  await expect.poll(orderNames).toEqual(["块体", "圆孔", "倒角"]);
  await openOrder();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "特征顺序", exact: true })).toBeFocused();
  await save(4);
  const reordered = await read();
  expect(reordered.features.map((feature) => feature.feature_id)).toEqual(["block", "hole", chamfer.feature_id]);
  expect(reordered.instances).toEqual(inserted.instances);
  expect(reordered.features.map(({ feature_id, created_at, parameters }) => ({ feature_id, created_at, parameters }))
    .sort((a, b) => a.feature_id.localeCompare(b.feature_id)))
    .toEqual(inserted.features.map(({ feature_id, created_at, parameters }) => ({ feature_id, created_at, parameters }))
      .sort((a, b) => a.feature_id.localeCompare(b.feature_id)));
  const holeFirst = await downloadAndCheck("reordered-hole-first", true);
  expect(chamferFirst.volume_mm3 - holeFirst.volume_mm3).toBeCloseTo(3.403392041458, 7);

  await openOrder();
  await page.getByRole("button", { name: "上移 圆孔", exact: true }).click();
  await stageOrder();
  await save(4, 422);
  expect(await read()).toEqual(reordered);
  await expect(page.locator(".error-banner")).toContainText("几何来源必须位于消费特征之前");
  await expect(page.locator(".error-banner")).toContainText("feature:hole -> feature:block");
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toBeEnabled();
  await page.screenshot({ path: test.info().outputPath("invalid-order-kept.png"), animations: "disabled" });
  await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  await downloadAndCheck("failed-kept-hole-first", true);
  writeFileSync(test.info().outputPath("versions.json"), JSON.stringify({ initial, inserted, reordered }, null, 2));
});
