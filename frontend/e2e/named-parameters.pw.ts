import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { parseProject } from "../src/schema";

test("shared named dimensions survive draft history and drive real STEP", async ({ page }) => {
  page.setDefaultTimeout(20_000);
  page.on("dialog", (dialog) => void dialog.accept());
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.6 共享命名尺寸");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.6 共享命名尺寸");
  const id = await page.getByLabel("切换项目").inputValue();
  await page.evaluate(async (id) => {
    const changes = ["left", "right"].flatMap((feature_id, index) => [
      { tool: "create_sketch", arguments: { sketch: {
        sketch_id: `${feature_id}-profile`, name: `${feature_id}截面`, plane: "XY", origin: [index * 30, 0, 0],
        entities: [
          { entity_id: "anchor", type: "circle", center: [0, 0], radius: 1, construction: true },
          { entity_id: "rim", type: "circle", center: [0, 0], radius: 5 },
        ], constraints: [
          { constraint_id: "anchor-fixed", kind: "fixed", entity_ids: ["anchor"] },
          { constraint_id: "center", kind: "concentric", entity_ids: ["anchor", "rim"] },
          { constraint_id: "size", kind: index ? "diameter" : "radius", entity_ids: ["rim"], value: index ? 10 : 5 },
        ],
      } } },
      { tool: "create_feature", arguments: { feature: { feature_id, name: `${feature_id}柱体`, type: "extrude",
        parameters: { sketch_id: `${feature_id}-profile`, length: index ? 5 : 4 }, depends_on: [] } } },
    ]);
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1,
        arguments: { idempotency_key: "named-browser-seed", changes } }),
    });
    if (!response.ok) throw new Error(await response.text());
  }, id);
  await page.reload();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
    });
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  }, id));
  const open = async () => { await page.getByRole("button", { name: "命名参数", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "命名参数", exact: true })).toBeVisible(); };
  const stage = async () => { await page.getByRole("button", { name: "暂存参数与绑定", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "命名参数", exact: true })).toHaveCount(0); };
  const save = async (version: number) => {
    const responsePromise = page.waitForResponse((response) => response.url().endsWith(`/projects/${id}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    const response = await responsePromise;
    expect(response.status(), await response.text()).toBe(200);
    await expect.poll(async () => (await read()).current_version).toBe(version);
  };
  await open();
  for (const [index, name, expression, unit] of [[1, "span", "20 mm", "mm"], [2, "half", "span / 2", "cm"]] as const) {
    await page.getByRole("button", { name: "添加参数", exact: true }).click();
    await page.getByLabel(`参数 ${index} 名称`, { exact: true }).fill(name);
    await page.getByLabel(`参数 ${index} 表达式`, { exact: true }).fill(expression);
    await page.getByLabel(`参数 ${index} 单位`, { exact: true }).selectOption(unit);
  }
  const bindings = [
    ["feature", "left", "length", "span / 5"], ["feature", "right", "length", "span / 4"],
    ["sketch_constraint", "left-profile", "size", "span / 4"], ["sketch_constraint", "right-profile", "size", "half"],
  ];
  for (const [index, [target, target_id, field, expression]] of bindings.entries()) {
    await page.getByRole("button", { name: "添加绑定", exact: true }).click();
    await page.getByLabel(`绑定 ${index + 1} 目标`, { exact: true }).selectOption(JSON.stringify([target, target_id, field]));
    await page.getByLabel(`绑定 ${index + 1} 表达式`, { exact: true }).fill(expression);
  }
  await page.screenshot({ path: test.info().outputPath("named-draft.png") });
  await stage();
  expect((await read()).current_version).toBe(2);
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await expect(page.getByRole("button", { name: /保存\d+项修改为新版本/ })).toHaveCount(0);
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click();
  await page.reload();
  await open();
  await expect(page.getByLabel("参数 1 表达式", { exact: true })).toHaveValue("20 mm");
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await save(3);
  const first = await read();
  expect(first.named_parameters.map((parameter) => parameter.value)).toEqual([20, 1]);

  const downloadAndCheck = async (span: number) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const pending = page.waitForEvent("download");
    await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const download = await pending;
    const path = test.info().outputPath(`span-${span}.step`);
    await download.saveAs(path);
    const result = execFileSync(resolve("../.venv/bin/python"), ["-c", `
import sys, json, math
import cadquery as cq
actual = cq.importers.importStep(sys.argv[1]).val()
span = float(sys.argv[2])
expected = cq.Compound.makeCompound([cq.Solid.makeCylinder(span/4, span/5), cq.Solid.makeCylinder(span/4, span/4, cq.Vector(30,0,0))])
assert actual.isValid() and len(actual.Solids()) == 2
assert abs(actual.Volume()-math.pi*(span/4)**2*(span/5+span/4)) <= 1e-7
diff = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
assert max(diff) <= 1e-7, diff
print(json.dumps({'span_mm':span,'volume_mm3':actual.Volume(),'bidirectional_material_mm3':diff}))
`, path, String(span)], { encoding: "utf-8" });
    writeFileSync(test.info().outputPath(`span-${span}-material.json`), result);
  };
  await downloadAndCheck(20);
  await page.locator(".feature-select[aria-pressed]").filter({ hasText: "left柱体" }).click();
  await expect(page.getByLabel("拉伸长度", { exact: true })).toBeDisabled();
  await open();
  await page.getByLabel("参数 1 表达式", { exact: true }).fill("24 mm");
  await expect(page.getByLabel("参数 2 结果", { exact: true })).toHaveText("—");
  await stage(); await save(4); await downloadAndCheck(24);
  await page.getByRole("button", { name: /^草图/ }).click();
  await page.getByLabel("选择草图", { exact: true }).selectOption("left-profile");
  await expect(page.getByLabel("约束 3 数值（mm）", { exact: true })).toBeDisabled();
  await page.keyboard.press("Escape");
  await open();
  await page.screenshot({ path: test.info().outputPath("named-saved.png") });
  await page.getByLabel("参数 1 表达式", { exact: true }).fill("30 mm");
  await page.keyboard.press("Escape");
  await open();
  await expect(page.getByLabel("参数 1 表达式", { exact: true })).toHaveValue("24 mm");
  await page.getByLabel("参数 1 表达式", { exact: true }).fill("missing");
  await stage();
  const failed = page.waitForResponse((response) => response.url().endsWith(`/projects/${id}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  expect((await failed).status()).toBe(422);
  expect((await read()).current_version).toBe(4);
  await expect(page.locator(".error-banner")).toContainText("unknown_parameter");
  await expect(page.getByRole("button", { name: /保存\d+项修改为新版本/ })).toBeEnabled();
  await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
  expect((await read()).named_parameters.map((parameter) => parameter.value)).toEqual([24, 1.2]);

  await open();
  await page.getByRole("button", { name: "删除参数 2", exact: true }).click();
  await page.getByRole("button", { name: "删除绑定 1", exact: true }).click();
  const spanReference = "${feature:left.length}";
  await page.getByLabel("参数 1 表达式", { exact: true }).fill("");
  await page.getByLabel("参数 1 插入尺寸引用", { exact: true }).selectOption(spanReference);
  await expect(page.getByLabel("参数 1 表达式", { exact: true })).toHaveValue(spanReference);
  await page.getByLabel("参数 1 表达式", { exact: true }).fill(`${spanReference} * 5`);
  await page.getByLabel("参数 1 单位", { exact: true }).selectOption("cm");
  const diameterReference = "${sketch:right-profile.size}";
  await page.getByLabel("绑定 1 表达式", { exact: true }).fill("");
  await page.getByLabel("绑定 1 插入尺寸引用", { exact: true }).selectOption(diameterReference);
  await expect(page.getByLabel("绑定 1 表达式", { exact: true })).toHaveValue(diameterReference);
  await page.getByLabel("绑定 1 表达式", { exact: true }).fill(`${diameterReference} / 2`);
  const radiusReference = "${sketch:left-profile.size}";
  const diameterExpression = page.getByLabel("绑定 3 表达式", { exact: true });
  await diameterExpression.fill("half * 2");
  for (let count = 0; count < "half * 2".length; count++) await diameterExpression.press("ArrowLeft");
  for (let count = 0; count < 4; count++) await diameterExpression.press("Shift+ArrowRight");
  await page.getByLabel("绑定 3 插入尺寸引用", { exact: true }).selectOption(radiusReference);
  await expect(diameterExpression).toHaveValue(`${radiusReference} * 2`);
  await expect(page.getByLabel("参数 1 结果", { exact: true })).toHaveText("—");
  await page.screenshot({ path: test.info().outputPath("cross-reference-draft.png"), animations: "disabled" });
  await stage();
  expect((await read()).current_version).toBe(4);
  await page.reload();
  await open();
  await expect(page.getByLabel("参数 1 表达式", { exact: true })).toHaveValue(`${spanReference} * 5`);
  await expect(page.getByLabel("绑定 3 表达式", { exact: true })).toHaveValue(`${radiusReference} * 2`);
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await save(5);
  expect((await read()).named_parameters.map((parameter) => parameter.value)).toEqual([2.4]);
  await page.locator(".feature-select[aria-pressed]").filter({ hasText: "left柱体" }).click();
  await expect(page.getByLabel("拉伸长度", { exact: true })).toBeEnabled();
  await page.getByLabel("拉伸长度", { exact: true }).fill("5.6");
  await page.getByRole("button", { name: "暂存参数修改", exact: true }).click();
  await save(6);
  const crossSaved = await read();
  expect(crossSaved.named_parameters.map((parameter) => parameter.value)).toEqual([2.8]);
  expect(crossSaved.features.every((feature) => !feature.depends_on.length)).toBe(true);
  await downloadAndCheck(28);
  await open();
  await page.screenshot({ path: test.info().outputPath("cross-reference-saved.png"), animations: "disabled" });
  await page.getByLabel("参数 1 表达式", { exact: true }).fill("${feature:right.length} * 4");
  await stage();
  const cyclicSave = page.waitForResponse((response) => response.url().endsWith(`/projects/${id}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
  expect((await cyclicSave).status()).toBe(422);
  const afterCycle = await read();
  expect(afterCycle.current_version).toBe(6);
  expect(afterCycle.geometry).toEqual(crossSaved.geometry);
  expect(afterCycle.named_parameters).toEqual(crossSaved.named_parameters);
  await expect(page.locator(".error-banner")).toContainText("cycle");
  await expect(page.getByRole("button", { name: /保存\d+项修改为新版本/ })).toBeEnabled();
  await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click();
});
