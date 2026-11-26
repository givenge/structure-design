import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { parseProject } from "../src/schema";

test("rollback cursor preserves authorship, drafts, insertion, STEP and failed restoration", async ({ page }) => {
  page.setDefaultTimeout(20_000);
  page.on("dialog", (dialog) => void dialog.accept());
  await page.goto("/");
  await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.6 回滚位置");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.6 回滚位置");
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
      { tool: "create_feature", arguments: { feature: { feature_id: "chamfer", name: "倒角", type: "chamfer",
        parameters: { target_feature_id: "block", size: 0.5, edge_set: "all" }, depends_on: ["block"] } } },
      { tool: "create_feature", arguments: { feature: { feature_id: "suppressed", name: "保留抑制", type: "fillet",
        parameters: { target_feature_id: "block", size: 0.1, edge_set: "all" }, depends_on: ["block"] } } },
      { tool: "set_feature_suppression", arguments: { feature_id: "suppressed", suppressed: true } },
    ];
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1,
        arguments: { idempotency_key: "rollback-browser-seed", changes } }) });
    if (!response.ok) throw new Error(await response.text());
  }, id);
  await page.reload();
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session")! } });
    if (!response.ok) throw new Error(await response.text()); return response.json();
  }, id));
  const openHistory = async () => {
    await page.getByRole("button", { name: "特征顺序", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "特征顺序", exact: true })).toBeVisible();
  };
  const stageCursor = async (anchor: string | null) => {
    await openHistory(); await page.getByRole("dialog", { name: "特征顺序", exact: true }).getByRole("combobox", { name: "回滚位置", exact: true }).selectOption(anchor ?? "");
    await expect(page.getByRole("button", { name: "下移 块体", exact: true })).toBeDisabled();
    await page.getByRole("button", { name: "暂存回滚位置", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "特征顺序", exact: true })).toHaveCount(0);
  };
  const save = async (version: number, status = 200) => {
    const pending = page.waitForResponse((response) => response.url().endsWith(`/projects/${id}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    const response = await pending; expect(response.status(), await response.text()).toBe(status);
    expect(response.request().postDataJSON().expected_version).toBe(status === 200 ? version - 1 : version);
    await expect.poll(async () => (await read()).current_version).toBe(version);
    return response.request().postDataJSON();
  };
  const checkStep = async (label: string, holes: number, chamfer: boolean) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const pending = page.waitForEvent("download"); await page.getByRole("button", { name: "STEP 精确实体", exact: true }).click();
    const path = test.info().outputPath(`${label}.step`); await (await pending).saveAs(path);
    const receipt = execFileSync(resolve("../.venv/bin/python"), ["-c", `
import sys,json
import cadquery as cq
actual=cq.importers.importStep(sys.argv[1]).val()
body=cq.Workplane('XY').newObject([cq.Solid.makeBox(20,20,20)])
holes=int(sys.argv[2])
if holes: body=body.cut(cq.Solid.makeCylinder(2,20,cq.Vector(10,10,0)))
if holes==2: body=body.cut(cq.Solid.makeCylinder(1,20,cq.Vector(5,5,0)))
if sys.argv[3]=='yes': body=body.edges().chamfer(0.5)
expected=body.val()
assert actual.isValid() and len(actual.Solids())==1
assert abs(actual.Volume()-expected.Volume())<=1e-7
material=[actual.cut(expected).Volume(),expected.cut(actual).Volume()]
assert max(material)<=1e-7,material
print(json.dumps({'volume_mm3':actual.Volume(),'bidirectional_material_mm3':material,'hole_mouth_cones':sum(f.geomType()=='CONE' for f in actual.Faces())}))
`, path, String(holes), chamfer ? "yes" : "no"], { encoding: "utf-8" });
    writeFileSync(test.info().outputPath(`${label}-material.json`), receipt); return JSON.parse(receipt);
  };
  const initial = await read(); const versions = [initial];
  await stageCursor("block");
  await expect(page.getByRole("separator", { name: "回滚位置", exact: true })).toBeVisible();
  expect((await read()).rollback_before_feature_id).toBeNull();
  await page.getByRole("button", { name: "撤销已暂存草稿", exact: true }).click();
  await expect(page.getByRole("separator", { name: "回滚位置", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "重做已暂存草稿", exact: true }).click(); await page.reload();
  await expect(page.getByRole("separator", { name: "回滚位置", exact: true })).toBeVisible();
  await openHistory(); await expect(page.getByRole("dialog", { name: "特征顺序", exact: true }).getByRole("combobox", { name: "回滚位置", exact: true })).toHaveValue("block");
  await page.keyboard.press("Escape"); await expect(page.getByRole("button", { name: "特征顺序", exact: true })).toBeFocused();
  const emptyRequest = await save(3);
  expect(emptyRequest.arguments.changes).toEqual([{ tool: "set_rollback_position", arguments: { before_feature_id: "block" } }]);
  const empty = await read(); versions.push(empty); expect(empty.geometry).toBeNull(); expect(empty.checks).toEqual([]);
  expect(empty.features.map(({ feature_id, created_at, parameters, suppressed }) => ({ feature_id, created_at, parameters, suppressed })))
    .toEqual(initial.features.map(({ feature_id, created_at, parameters, suppressed }) => ({ feature_id, created_at, parameters, suppressed })));
  await expect(page.locator(".error-banner")).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("empty-prefix.png"), animations: "disabled" });

  await stageCursor("hole"); await save(4); versions.push(await read()); await checkStep("root-prefix", 0, false);
  await stageCursor("chamfer"); await save(5); versions.push(await read()); await checkStep("hole-prefix", 1, false);
  await page.getByRole("navigation", { name: "设计工具" }).getByRole("button", { name: "添加特征", exact: true }).click();
  await expect(page.getByLabel("插入位置")).toHaveValue("chamfer");
  expect(await page.getByLabel("插入位置").locator("option").evaluateAll((options) => options.map((option) => (option as HTMLOptionElement).value)))
    .toEqual(["block", "hole", "chamfer"]);
  await page.getByLabel("特征类型").selectOption("hole"); await page.getByLabel("特征名称", { exact: true }).fill("游标前圆孔");
  await page.getByLabel("局部 X 位置").fill("5"); await page.getByLabel("局部 Y 位置").fill("5");
  await page.getByRole("dialog", { name: "添加参数化特征", exact: true }).getByRole("spinbutton", { name: "半径 mm", exact: true }).fill("1"); await page.getByLabel("拉伸/切除长度").fill("20");
  await page.screenshot({ path: test.info().outputPath("cursor-insertion.png"), animations: "disabled" });
  await page.getByRole("button", { name: "暂存特征", exact: true }).click();
  const insertion = await save(6);
  expect(insertion.arguments.changes).toContainEqual(expect.objectContaining({ tool: "create_feature",
    arguments: expect.objectContaining({ before_feature_id: "chamfer" }) }));
  const inserted = await read(); versions.push(inserted); expect(inserted.rollback_before_feature_id).toBe("chamfer");
  expect(inserted.features.map((feature) => feature.name)).toEqual(["块体", "圆孔", "游标前圆孔", "倒角", "保留抑制"]);
  expect(inserted.features.at(-1)?.suppressed).toBe(true); await checkStep("inserted-prefix", 2, false);
  await page.reload(); await expect(page.getByRole("separator", { name: "回滚位置", exact: true })).toBeVisible();
  await stageCursor(null); await save(7); const restored = await read(); versions.push(restored);
  expect(restored.features.at(-1)?.status).toBe("suppressed"); await checkStep("restored-full", 2, true);
  await page.screenshot({ path: test.info().outputPath("restored-full.png"), animations: "disabled" });

  await stageCursor("chamfer"); await save(8);
  await page.locator(".feature-tree .feature-select[aria-pressed]").filter({ hasText: "倒角" }).click();
  await expect(page.locator(".inline-status")).toContainText("未参与");
  await page.getByLabel("倒角尺寸", { exact: true }).fill("100");
  await page.getByRole("button", { name: "暂存参数修改", exact: true }).click(); await save(9);
  const invalidDormant = await read(); versions.push(invalidDormant); await stageCursor(null); await save(9, 422);
  expect(await read()).toEqual(invalidDormant); await expect(page.locator(".error-banner")).toBeVisible();
  await expect(page.getByRole("button", { name: /保存1项修改为新版本/ })).toBeEnabled();
  await page.screenshot({ path: test.info().outputPath("failed-restoration-kept.png"), animations: "disabled" });
  await page.getByRole("button", { name: "放弃未保存修改", exact: true }).click(); await checkStep("failed-kept-prefix", 2, false);
  writeFileSync(test.info().outputPath("versions.json"), JSON.stringify(versions, null, 2));

  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.6 单特征回滚"); await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.6 单特征回滚");
  const singleId = await page.getByLabel("切换项目").inputValue();
  await page.evaluate(async ({ singleId, sketch, feature }) => {
    const response = await fetch(`/api/v1/projects/${singleId}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1, arguments: { idempotency_key: "single-rollback-seed", changes: [
        { tool: "create_sketch", arguments: { sketch } }, { tool: "create_feature", arguments: { feature } },
      ] } }) });
    if (!response.ok) throw new Error(await response.text());
  }, { singleId, sketch: initial.sketches[0], feature: { feature_id: "block", name: "块体", type: "extrude",
    parameters: initial.features[0].parameters, depends_on: [] } });
  await page.reload(); await expect(page.getByRole("button", { name: "特征顺序", exact: true })).toBeEnabled();
  await openHistory();
  await page.getByRole("dialog", { name: "特征顺序", exact: true }).getByRole("combobox", { name: "回滚位置", exact: true }).selectOption("block");
  await page.getByRole("button", { name: "暂存回滚位置", exact: true }).click();
  const singleSave = page.waitForResponse((response) => response.url().endsWith(`/projects/${singleId}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存1项修改为新版本/ }).click();
  expect((await singleSave).status()).toBe(200);
  const single = parseProject(await page.evaluate(async (singleId) => {
    const response = await fetch(`/api/v1/projects/${singleId}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session")! } });
    return response.json();
  }, singleId));
  expect(single.current_version).toBe(3); expect(single.geometry).toBeNull(); expect(single.features).toHaveLength(1);
  expect(single.features[0].suppressed).toBe(false);
  await page.screenshot({ path: test.info().outputPath("single-feature-empty.png"), animations: "disabled" });
  writeFileSync(test.info().outputPath("single-feature-version.json"), JSON.stringify(single, null, 2));
});

test("empty rollback viewport shows its saved position without a project creation action", async ({ page }) => {
  page.setDefaultTimeout(20_000);
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.6 回滚空态"); await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.6 回滚空态");
  const id = await page.getByLabel("切换项目").inputValue();
  await expect(page.getByRole("button", { name: "创建结构项目", exact: true })).toBeVisible();
  await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Token": sessionStorage.getItem("structure-design-session")! },
      body: JSON.stringify({ tool: "apply_design_changes", expected_version: 1, arguments: { idempotency_key: "empty-state-seed", changes: [
        { tool: "create_sketch", arguments: { sketch: { sketch_id: "profile", name: "截面", plane: "XY",
          entities: [{ entity_id: "circle", type: "circle", center: [0, 0], radius: 2 }], constraints: [{ kind: "fixed", entity_ids: ["circle"] }] } } },
        { tool: "create_feature", arguments: { feature: { feature_id: "root", name: "根实体", type: "extrude", parameters: { sketch_id: "profile", length: 10 }, depends_on: [] } } },
      ] } }) });
    if (!response.ok) throw new Error(await response.text());
  }, id);
  await page.reload(); await expect(page.locator(".viewport-badge")).toHaveText("精确 B-rep · 内核已验证");
  await expect(page.locator(".viewport-canvas canvas")).toHaveCount(1);
  await page.getByRole("button", { name: "特征顺序", exact: true }).click();
  await page.getByRole("dialog", { name: "特征顺序", exact: true }).getByRole("combobox", { name: "回滚位置", exact: true }).selectOption("root");
  await page.screenshot({ path: test.info().outputPath("rollback-position-dialog.png"), animations: "disabled" });
  await page.getByRole("button", { name: "暂存回滚位置", exact: true }).click();
  await expect(page.locator(".viewport-badge")).toHaveText("精确 B-rep · 内核已验证");
  const pending = page.waitForResponse((response) => response.url().endsWith(`/projects/${id}/tools`)
    && response.request().postDataJSON()?.tool === "apply_design_changes");
  await page.getByRole("button", { name: /保存1项修改为新版本/ }).click(); expect((await pending).status()).toBe(200);
  await expect(page.locator(".viewport-badge")).toHaveText("此位置没有几何");
  await expect(page.getByRole("button", { name: "创建结构项目", exact: true })).toHaveCount(0);
  await expect(page.locator(".viewport-canvas canvas")).toHaveCount(0);
  await page.reload(); await expect(page.locator(".viewport-badge")).toHaveText("此位置没有几何");
  await expect(page.getByRole("button", { name: "创建结构项目", exact: true })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("rollback-empty-current.png"), animations: "disabled" });
});
