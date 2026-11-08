import { expect, test, type Page } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, sketchSchema, sketchPreviewSchema, type BrepReference, type Project, type SketchPreview } from "../src/schema";
import { topologySourceKey } from "../src/topology";

type Point = [number, number, number];
type UV = [number, number];
const authorPolygon: UV[] = [[0, 0], [20, 0], [20, 10], [0, 10]];
const datumOrigin: Point = [10, 5, 4];
const firstDegrees: Point = [8, -6, 0], changedDegrees: Point = [10, -4, 0];

// Explicit Rz*Ry*Rx reference, independent of the application's quaternion/frame helpers.
function authorSection(degrees: Point) {
  const [a, b, c] = degrees.map((value) => value * Math.PI / 180);
  const sa = Math.sin(a), ca = Math.cos(a), sb = Math.sin(b), cb = Math.cos(b), sc = Math.sin(c), cc = Math.cos(c);
  const x: Point = [cc * cb, sc * cb, -sb];
  const y: Point = [cc * sb * sa - sc * ca, sc * sb * sa + cc * ca, cb * sa];
  const normal: Point = [cc * sb * ca + sc * sa, sc * sb * ca - cc * sa, cb * ca];
  const world = authorPolygon.map(([px, py]): Point => [px, py,
    datumOrigin[2] - (normal[0] * (px - datumOrigin[0]) + normal[1] * (py - datumOrigin[1])) / normal[2]]);
  const uv = world.map((point): UV => {
    const delta = point.map((value, index) => value - datumOrigin[index]);
    return [delta.reduce((sum, value, index) => sum + value * x[index], 0), delta.reduce((sum, value, index) => sum + value * y[index], 0)];
  });
  return { origin_mm: datumOrigin, x_dir: x, normal, world, uv };
}

function expectFrame(preview: SketchPreview, reference: ReturnType<typeof authorSection>) {
  const frame = preview.report.plane_frame!;
  for (const key of ["origin_mm", "x_dir", "normal"] as const)
    frame[key].forEach((value, axis) => expect(value).toBeCloseTo(reference[key][axis], 9));
  expect(Math.abs(frame.normal[0])).toBeGreaterThan(.05);
  expect(Math.abs(frame.normal[1])).toBeGreaterThan(.05);
  expect(reference.world.every((point) => point[2] > 0 && point[2] < 8)).toBe(true);
}

async function pickAuthoredSide(page: Page, project: Project, reference: BrepReference) {
  await page.getByRole("button", { name: "前", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(), rect = (await canvas.boundingBox())!;
  const part = project.geometry!.parts.find((item) => item.topology_refs.some((ref) => ref.reference_id === reference.reference_id))!;
  const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
  // Mesh triangles position the pointer only; the click must select this exact native authored identity.
  const triangle = part.mesh.triangle_reference_indices.findIndex((index) => index === referenceIndex);
  expect(triangle).toBeGreaterThanOrEqual(0);
  const point = part.mesh.triangles.slice(triangle * 3, triangle * 3 + 3).map((vertex) => new THREE.Vector3(...part.mesh.vertices.slice(vertex * 3, vertex * 3 + 3)))
    .reduce((sum, value) => sum.add(value), new THREE.Vector3()).divideScalar(3);
  const bounds = project.geometry!.bounding_box, center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * .84 * aspect, span * .84 * aspect, span * .84, -span * .84, .1, 10000);
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(0, -1, .001).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld(); point.project(camera);
  await page.mouse.click(rect.x + (point.x + 1) * rect.width / 2, rect.y + (1 - point.y) * rect.height / 2);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
}

test("an independently tilted Datum drives four protected native Section LINEs and their ordinary STEP consumer", async ({ page }) => {
  page.setDefaultTimeout(30_000); page.on("dialog", (dialog) => dialog.accept());
  await page.route(/^https:\/\/fonts\.(?:googleapis|gstatic)\.com\//, (route) => route.abort());
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录", exact: true }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!); await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.5 四线斜切"); await page.getByLabel("起始项目").selectOption("blank");
  const createdWait = page.waitForResponse((response) => response.url().endsWith("/api/v1/projects") && response.request().method() === "POST");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  const created = await createdWait; expect(created.status(), await created.text()).toBe(200);
  const projectId = parseProject(await created.json()).id;
  const read = async () => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed: ${response.status}`); return response.json();
  }, projectId));
  const change = async (changes: unknown[], version?: number) => {
    const expected = version ?? (await read()).current_version;
    return page.evaluate(async ({ id, expected, changes }) => {
      const response = await fetch(`/api/v1/projects/${id}/tools`, { method: "POST", headers: { "Content-Type": "application/json",
        "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" }, body: JSON.stringify({ tool: "apply_design_changes",
        expected_version: expected, arguments: { idempotency_key: crypto.randomUUID(), changes } }) });
      return { status: response.status, body: await response.json() };
    }, { id: projectId, expected, changes });
  };
  const save = async () => {
    const version = (await read()).current_version;
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await read()).current_version).toBe(version + 1);
  };
  const now = new Date().toISOString();
  const source = sketchSchema.parse({ sketch_id: "oblique-source", name: "斜切根截面", plane: "XY", origin: [0, 0, 0], created_at: now, modified_at: now,
    entities: authorPolygon.map((start, index) => ({ entity_id: `side_${index}`, type: "line", start, end: authorPolygon[(index + 1) % 4], construction: false })),
    constraints: authorPolygon.map((_, index) => ({ constraint_id: `fixed_${index}`, kind: "fixed", entity_ids: [`side_${index}`], value: null, positions: null, driving: true })) });
  const seeded = await change([{ tool: "create_sketch", arguments: { sketch: source } }, { tool: "create_feature", arguments: { feature: {
    feature_id: "oblique-root", name: "斜切根体", type: "extrude", depends_on: [], parameters: { sketch_id: source.sketch_id, length: 8, reverse: false } } } }]);
  expect(seeded.status, JSON.stringify(seeded.body)).toBe(200); await page.reload();
  const seededProject = await read(), native = seededProject.part_definitions.find((item) => item.source_feature_ids.includes("oblique-root"))!;
  const instance = seededProject.instances.find((item) => item.definition_id === native.definition_id)!;
  expect(instance.pose).toEqual({ translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] });
  const selectInstance = async () => {
    await page.locator(".feature-select:not([aria-pressed])").filter({ hasText: instance.name }).first().click();
    await expect(page.getByLabel("基准名称", { exact: true })).toBeVisible();
  };
  // Create the independent tilted Datum through the existing user controls, rather than injecting a target frame.
  await selectInstance(); await page.getByLabel("基准名称", { exact: true }).fill("四线斜切平面");
  await page.getByRole("combobox", { name: "类型", exact: true }).selectOption("plane");
  for (let axis = 0; axis < 3; axis++) {
    await page.getByLabel(`基准位置 ${["X", "Y", "Z"][axis]}`, { exact: true }).fill(String(datumOrigin[axis]));
    await page.getByLabel(`基准旋转 ${["X", "Y", "Z"][axis]}`, { exact: true }).fill(String(firstDegrees[axis]));
  }
  await page.getByRole("button", { name: "暂存基准", exact: true }).click(); await save(); await page.reload();
  const initial = await read(), root = initial.features.find((item) => item.feature_id === "oblique-root")!;
  const datum = initial.part_definitions.find((item) => item.definition_id === native.definition_id)!.datums.find((item) => item.name === "四线斜切平面")!;
  expect(datum).toMatchObject({ kind: "plane", topology_source: null, status: "valid", pose: { translation_mm: datumOrigin } });
  const actualSource = initial.sketches.find((item) => item.sketch_id === source.sketch_id)!;
  const faceKeys = await Promise.all(actualSource.entities.map((entity) => topologySourceKey("prism", root.feature_id, actualSource.sketch_id,
    [root.created_at, actualSource.created_at], "entity", entity.entity_id, "side")));
  const part = initial.geometry!.parts.find((item) => item.feature_ids.includes(root.feature_id))!;
  const face = part.topology_refs.find((item) => item.kind === "face" && item.source_keys?.[0] === faceKeys[0])!;
  expect(face.source_status).toBe("unique"); await pickAuthoredSide(page, initial, face);
  const firstWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
  await page.getByRole("button", { name: /^草图/ }).click(); const first = await firstWait; expect(first.status(), await first.text()).toBe(200);
  const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  await dialog.getByRole("button", { name: "新建草图", exact: true }).click();
  await page.getByLabel("草图名称", { exact: true }).fill("斜切交线驱动轮廓");
  await page.getByLabel("草图局部基准面", { exact: true }).selectOption(`${native.definition_id}|${datum.datum_id}`);
  await expect(page.getByRole("button", { name: "模型交线", exact: true })).toBeEnabled();
  const proposalWait = page.waitForResponse((response) => response.url().endsWith(`/projects/${projectId}/tools`) && response.request().postDataJSON()?.arguments?.section);
  await page.getByRole("button", { name: "模型交线", exact: true }).click();
  const response = await proposalWait; expect(response.status(), await response.text()).toBe(200);
  const proposalInput = response.request().postDataJSON(), proposalBody = await response.json(), proposal = sketchPreviewSchema.parse(proposalBody.result);
  expect(proposalInput.arguments.sketch).toMatchObject({ datum_definition_id: native.definition_id, datum_id: datum.datum_id, origin: [0, 0, 0] });
  expect(proposalInput.arguments.section.face_references).toHaveLength(4); expect(proposalInput.arguments).not.toHaveProperty("projection");
  expect(proposal.report).toMatchObject({ entity_count: 4, constraint_count: 1, degrees_of_freedom: 0 });
  const expectedFirst = authorSection(firstDegrees); expectFrame(proposal, expectedFirst);
  const audit = structuredClone(proposal.sketch!.constraints[0].section_source!);
  if (!("components" in audit)) throw new Error("Expected four-LINE Section source");
  expect(audit.components.map((item) => item.source_face_key)).toEqual([...faceKeys].sort()); expect(audit.endpoints).toHaveLength(4);
  const assertSection = (preview: SketchPreview, reference: ReturnType<typeof authorSection>) => {
    for (let side = 0; side < 4; side++) {
      const component = audit.components.find((item) => item.source_face_key === faceKeys[side])!;
      const entity = preview.entities.find((item) => item.entity_id === component.entity_id)!;
      if (entity.type !== "line") throw new Error("Expected actual Section LINE");
      const expected = [reference.uv[side], reference.uv[(side + 1) % 4]];
      const ordered = Math.hypot(entity.start[0] - expected[0][0], entity.start[1] - expected[0][1]) < 1e-7 ? expected : [...expected].reverse();
      for (const [point, index] of [[entity.start, 0], [entity.end, 1]] as const)
        point.forEach((value, axis) => expect(value).toBeCloseTo(ordered[index][axis], 7));
    }
  };
  assertSection(proposal, expectedFirst);
  await writeFile(test.info().outputPath("oblique-first-proposal.json"), JSON.stringify({ input: proposalInput, response: proposalBody, preview: proposal }, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  const canvas = page.getByRole("application", { name: "草图画布" }), toolbar = page.getByRole("toolbar", { name: "草图绘图工具" });
  const select = async (indices: number[]) => {
    await toolbar.getByRole("button", { name: "选择 / 拖动", exact: true }).click();
    for (let index = 0; index < indices.length; index++) {
      const entity = canvas.getByRole("button", { name: `草图实体 ${indices[index]} 直线`, exact: true });
      await entity.focus(); await entity.press(index ? "Shift+Enter" : "Enter");
    }
  };
  for (let member = 1; member <= 4; member++) {
    await select([member]);
    for (const endpoint of ["起点", "终点"]) for (const axis of ["X", "Y"])
      await expect(page.getByLabel(`直线 ${member} ${endpoint} ${axis}`, { exact: true })).toBeDisabled();
    for (const name of ["修剪", "延伸", "镜像", "偏移", "倒角", "圆角", "线性阵列", "圆周阵列", "矩形阵列"])
      await expect(toolbar.getByRole("button", { name, exact: true })).toBeDisabled();
    await expect(canvas.locator(".sketch-handle")).toHaveCount(0);
  }
  await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath("oblique-section-locked.png") });
  const pointAt = async ([u, v]: UV) => {
    await canvas.scrollIntoViewIfNeeded(); const box = (await canvas.boundingBox())!;
    const scale = Number(await canvas.getAttribute("data-scale")), cx = Number(await canvas.getAttribute("data-center-x")), cy = Number(await canvas.getAttribute("data-center-y"));
    return { x: box.x + box.width / 2 + (u - cx) * scale, y: box.y + box.height / 2 - (v - cy) * scale };
  };
  // A biaxial cut is generally a parallelogram in UV, so draw its ordinary four-LINE polyline rather than a rectangle tool.
  await toolbar.getByRole("button", { name: "画折线", exact: true }).click();
  for (const uv of [...expectedFirst.uv, expectedFirst.uv[0]]) { const point = await pointAt(uv); await page.mouse.click(point.x, point.y); }
  await expect(page.locator(".sketch-entity-list .sketch-item")).toHaveCount(8);
  for (let vertex = 0; vertex < 4; vertex++) {
    const componentIndex = audit.components.findIndex((item) => item.source_face_key === faceKeys[vertex]);
    const entity = proposal.entities[componentIndex]; if (entity.type !== "line") throw new Error("Expected LINE");
    const atStart = Math.hypot(entity.start[0] - expectedFirst.uv[vertex][0], entity.start[1] - expectedFirst.uv[vertex][1]) < 1e-7;
    await select(atStart ? [5 + (vertex + 3) % 4, componentIndex + 1] : [componentIndex + 1, 5 + vertex]);
    await page.getByLabel("选中实体的约束", { exact: true }).selectOption("coincident");
    await page.getByRole("button", { name: "约束选中实体", exact: true }).click();
  }
  const solveWait = page.waitForResponse((result) => result.url().endsWith(`/projects/${projectId}/tools`) && result.request().postDataJSON()?.tool === "preview_sketch");
  await page.getByRole("button", { name: "求解草稿", exact: true }).click(); const solvedResponse = await solveWait;
  expect(solvedResponse.status(), await solvedResponse.text()).toBe(200);
  const solved = sketchPreviewSchema.parse((await solvedResponse.json()).result); expectFrame(solved, expectedFirst); assertSection(solved, expectedFirst);
  expect(solved.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1, entity_count: 8, constraint_count: 9 });
  expect(solved.sketch!.constraints[0].section_source).toEqual(audit);
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click();
  await page.getByRole("button", { name: "暂存草图修改", exact: true }).click(); await save();
  const target = (await read()).sketches.find((item) => item.name === "斜切交线驱动轮廓")!;
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  await page.getByLabel("特征类型").selectOption({ label: "拉伸凸台" });
  const featureDialog = page.getByRole("dialog", { name: "添加参数化特征", exact: true });
  await featureDialog.locator("label").filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption("body:oblique-root");
  await page.getByLabel("轮廓来源").selectOption({ label: target.name }); await page.getByLabel("特征名称").fill("斜切普通消费者");
  await page.getByLabel("拉伸/切除长度").fill("6"); await page.getByRole("button", { name: "暂存特征", exact: true }).click(); await save();
  const before = await read(); expect(before.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(before.features.find((item) => item.name === "斜切普通消费者")!.depends_on).toContain(root.feature_id);
  const exported = async (label: string, filename: string) => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const wait = page.waitForEvent("download"); await page.getByRole("button", { name: label, exact: true }).click(); const download = await wait;
    const bytes = await readFile((await download.path())!); await writeFile(test.info().outputPath(filename), bytes); return bytes;
  };
  await exported("STEP 精确实体", "oblique-before.step");
  // Change the actual Datum through its editor; keep the authored Section identities and ordinary consumer IDs.
  await selectInstance(); await page.getByRole("button", { name: "编辑基准 四线斜切平面", exact: true }).click();
  for (let axis = 0; axis < 3; axis++)
    await page.getByLabel(`基准旋转 ${["X", "Y", "Z"][axis]}`, { exact: true }).fill(String(changedDegrees[axis]));
  await page.getByRole("button", { name: "暂存基准修改", exact: true }).click(); await save(); await page.reload();
  const current = await read(); expect(current.geometry!.exact).toMatchObject({ valid: true, solid_count: 1 });
  expect(current.instances.find((item) => item.instance_id === instance.instance_id)!.pose).toEqual(instance.pose);
  const currentTarget = current.sketches.find((item) => item.sketch_id === target.sketch_id)!;
  expect(currentTarget.constraints[0].section_source).toEqual(audit);
  expect(currentTarget.entities.map((item) => item.entity_id)).toEqual(target.entities.map((item) => item.entity_id));
  expect(currentTarget.entities).not.toEqual(target.entities);
  await exported("STEP 精确实体", "oblique-after.step");
  const rootWait = page.waitForResponse((result) => result.url().endsWith(`/projects/${projectId}/tools`) && result.request().postDataJSON()?.arguments?.sketch?.sketch_id === source.sketch_id);
  await page.getByRole("button", { name: /^草图/ }).click(); const rootResponse = await rootWait; expect(rootResponse.status(), await rootResponse.text()).toBe(200);
  await expect(page.getByRole("button", { name: "求解草稿", exact: true })).toBeEnabled();
  const targetWait = page.waitForResponse((result) => result.url().endsWith(`/projects/${projectId}/tools`) && result.request().postDataJSON()?.arguments?.sketch?.sketch_id === target.sketch_id);
  await page.getByLabel("选择草图", { exact: true }).selectOption(target.sketch_id); const targetResponse = await targetWait;
  expect(targetResponse.status(), await targetResponse.text()).toBe(200);
  const rebuilt = sketchPreviewSchema.parse((await targetResponse.json()).result), expectedChanged = authorSection(changedDegrees);
  expectFrame(rebuilt, expectedChanged); assertSection(rebuilt, expectedChanged);
  expect(rebuilt.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1, entity_count: 8 });
  expect(rebuilt.sketch!.constraints[0].section_source).toEqual(audit);
  await writeFile(test.info().outputPath("oblique-rebuilt-preview.json"), JSON.stringify(rebuilt, null, 2));
  await page.getByRole("button", { name: "采用求解位置", exact: true }).click(); await select([4]);
  await dialog.getByRole("button", { name: "适合草图", exact: true }).click();
  await dialog.screenshot({ path: test.info().outputPath("oblique-section-rebuilt.png") }); await dialog.getByLabel("关闭", { exact: true }).click();
  const document = JSON.parse((await exported("完整项目 JSON", "oblique-current.json")).toString());
  expect(document.project.sketches.find((item: { sketch_id: string }) => item.sketch_id === target.sketch_id).constraints[0].section_source).toEqual(audit);
  expect(document.project.part_definitions.find((item: { definition_id: string }) => item.definition_id === native.definition_id).datums.find((item: { datum_id: string }) => item.datum_id === datum.datum_id))
    .toEqual(current.part_definitions.find((item) => item.definition_id === native.definition_id)!.datums.find((item) => item.datum_id === datum.datum_id));
  await writeFile(test.info().outputPath("oblique-projects.json"), JSON.stringify({ initial, before, current,
    independent_reference_inputs: { author_polygon_xy_mm: authorPolygon, root_direction_mm: [0, 0, 8], datum_origin_mm: datumOrigin,
      before_euler_xyz_degrees: firstDegrees, after_euler_xyz_degrees: changedDegrees, consumer_length_mm: 6, operation: "union" },
    independent_frames: { before: expectedFirst, after: expectedChanged } }, null, 2));
});
