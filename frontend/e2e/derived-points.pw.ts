import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import * as THREE from "three";
import { parseProject, type BrepReference, type Project } from "../src/schema";

async function pickEdge(page: Page, project: Project, reference: BrepReference) {
  await page.getByRole("button", { name: "顶", exact: true }).click();
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first();
  await expect(canvas).toBeVisible();
  const rect = (await canvas.boundingBox())!;
  const geometry = project.geometry!, part = geometry.parts[0];
  const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
  const segment = part.mesh.edge_reference_indices.findIndex((index) => index === referenceIndex);
  expect(segment).toBeGreaterThanOrEqual(0);
  const endpoints = part.mesh.edge_segments.slice(segment * 6, segment * 6 + 6);
  const bounds = geometry.bounding_box;
  const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
  camera.up.set(0, 0, 1);
  camera.position.copy(center).add(new THREE.Vector3(0.001, -0.001, 1).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  let picked = false;
  for (const fraction of [0.5, 0.2, 0.8]) {
    const sample = endpoints.slice(0, 3).map((value, axis) => value + (endpoints[axis + 3] - value) * fraction);
    const point = new THREE.Vector3(...sample).project(camera);
    const position = { x: rect.x + (point.x + 1) * rect.width / 2, y: rect.y + (1 - point.y) * rect.height / 2 };
    const visible = await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.tagName === "CANVAS", position);
    if (!visible) continue;
    await page.mouse.click(position.x, position.y); picked = true; break;
  }
  expect(picked).toBe(true);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
  await expect(page.locator(".topology-selection-panel")).toContainText(`边 · ${reference.geometry_type}`);
}

test("derived edge endpoints and circle centers follow CAD parameters and produce position PDFs", async ({ page }) => {
  await page.goto("/");
  const setup = page.getByRole("button", { name: "创建管理员并登录" });
  await expect(page.getByLabel("用户名")).toBeVisible();
  const needsSetup = await setup.isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: needsSetup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();

  const create = async (circle: boolean) => {
    await page.getByRole("button", { name: "新建项目", exact: true }).click();
    await page.getByLabel("项目名称").fill(circle ? "P9.3 派生圆心验收" : "P9.3 派生端点验收");
    await page.getByLabel("起始项目").selectOption("blank");
    await page.getByRole("button", { name: "创建空白项目" }).click();
    await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText(circle ? "P9.3 派生圆心验收" : "P9.3 派生端点验收");
    const projectId = await page.getByLabel("切换项目").inputValue();
    const read = async () => parseProject(await page.evaluate(async (id) => {
      const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
      if (!response.ok) throw new Error(`Project read failed: ${response.status}`);
      return await response.json() as Project;
    }, projectId));
    const save = async (version: number) => {
      await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
      await expect.poll(async () => (await read()).current_version).toBe(version);
    };
    await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
    const dialog = page.getByRole("dialog", { name: "添加参数化特征" });
    await dialog.getByLabel("特征名称").fill(circle ? "圆心测试实体" : "端点测试实体");
    if (circle) await dialog.getByRole("combobox", { name: "草图轮廓", exact: true }).selectOption("circle");
    const fields = circle ? { "半径": 8, "拉伸/切除长度": 20 }
      : { "局部 X 位置": 4, "局部 Y 位置": -3, "Z 法向位置": 7, "宽度": 30, "高度": 20, "拉伸/切除长度": 20 };
    for (const [label, value] of Object.entries(fields)) await dialog.getByLabel(label).fill(String(value));
    await dialog.getByRole("button", { name: "暂存特征", exact: true }).click();
    await save(2);
    return { read, save };
  };
  const addAnnotation = async (source: string) => {
    await page.getByRole("button", { name: "标注选中的 B-rep 面、边或顶点" }).click();
    await expect(page.getByLabel("标注类型")).toBeDisabled();
    await expect(page.getByLabel("标注类型")).toHaveValue("linear");
    await page.getByLabel("来源与条款").fill(source);
    await page.getByRole("button", { name: "暂存标注", exact: true }).click();
    await page.getByRole("button", { name: "完成", exact: true }).click();
  };
  const downloadPdf = async () => {
    await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
    const downloaded = page.waitForEvent("download");
    await page.getByRole("button", { name: "工程图 PDF", exact: true }).click();
    const pdf = await downloaded;
    expect((await readFile((await pdf.path())!)).subarray(0, 5).toString()).toBe("%PDF-");
  };

  const { read, save } = await create(false);
  let project = await read();
  const edge = project.geometry!.parts[0].topology_refs.find((reference) => reference.kind === "edge" && reference.geometry_type === "LINE"
    && reference.source_status === "unique" && reference.derived_points.length === 2
    && reference.derived_points.every((point) => point.source_status === "unique" && Math.abs(point.point_mm[2] - 27) < 1e-5))!;
  expect(edge).toBeDefined();
  const parentKey = edge.source_keys![0], endpointKey = edge.derived_points[0].endpoint_source_key;
  await pickEdge(page, project, edge);
  await page.getByRole("button", { name: "派生端点 1", exact: true }).click();
  await page.getByRole("button", { name: "从选中派生点创建点基准" }).click();
  await page.getByRole("button", { name: "使用选中派生点", exact: true }).click();
  const originalPoint = edge.derived_points[0].point_mm;
  await page.getByLabel("基准名称").fill("关联端点");
  await page.getByLabel("基准位置 X", { exact: true }).fill(String(originalPoint[0] + 1));
  await page.getByLabel("基准旋转 Z", { exact: true }).fill("30");
  await page.getByRole("button", { name: "暂存基准", exact: true }).click();
  await save(3);
  await expect(page.getByRole("button", { name: "从选中顶点创建点基准" })).toBeDisabled();
  project = await read();
  expect(project.part_definitions[0].datums[0].topology_source!.endpoint_source_key).toBe(endpointKey);
  await page.getByRole("button", { name: "编辑基准 关联端点", exact: true }).click();
  await page.getByLabel("基准位置 Y", { exact: true }).fill(String(originalPoint[1] + 2));
  await page.getByRole("button", { name: "暂存基准修改", exact: true }).click();
  await save(4);
  const rotation = (await read()).part_definitions[0].datums[0].pose.rotation_xyzw;
  await page.locator(".feature-row .feature-select").filter({ hasText: "端点测试实体" }).last().click();
  await page.getByLabel("拉伸长度", { exact: true }).fill("31");
  await page.getByRole("button", { name: "暂存参数修改", exact: true }).click();
  await save(5);
  project = await read();
  const datum = project.part_definitions[0].datums[0];
  expect(datum.pose.translation_mm).toEqual([originalPoint[0] + 1, originalPoint[1] + 2, 38]);
  expect(datum.pose.rotation_xyzw).toEqual(rotation);
  expect(datum.topology_source!.point_role).toBe("endpoint");
  expect(datum.topology_source!.endpoint_source_key).toBe(endpointKey);
  for (let index = 0; index < 2; index++) {
    project = await read();
    const current = project.geometry!.parts[0].topology_refs.find((reference) => reference.kind === "edge" && reference.source_keys?.includes(parentKey))!;
    await pickEdge(page, project, current);
    await page.getByRole("button", { name: `派生端点 ${index + 1}`, exact: true }).click();
    await addAnnotation(`浏览器明确给定端点 ${index + 1} 位置公差`);
    await save(6 + index);
  }
  project = await read();
  expect(project.drawing_annotations).toHaveLength(2);
  expect(new Set(project.drawing_annotations.map((item) => item.brep_endpoint_source_key)).size).toBe(2);
  expect(project.drawing_annotations.every((item) => item.brep_point_role === "endpoint" && item.brep_source_key === parentKey)).toBe(true);
  await downloadPdf();
  await page.reload();
  expect((await read()).part_definitions[0].datums[0]).toEqual(project.part_definitions[0].datums[0]);

  const circle = await create(true);
  project = await circle.read();
  const rim = project.geometry!.parts[0].topology_refs.find((reference) => reference.kind === "edge" && reference.geometry_type === "CIRCLE"
    && reference.point_mm[2] > 19 && reference.source_status === "unique")!;
  expect(rim).toBeDefined();
  expect(rim.derived_points).toHaveLength(1);
  expect(rim.derived_points[0].point_role).toBe("center");
  expect(rim.derived_points[0].endpoint_source_key).toBeNull();
  await pickEdge(page, project, rim);
  await expect(page.getByRole("button", { name: "派生端点 1", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "派生圆心", exact: true }).click();
  await page.getByRole("button", { name: "从选中派生点创建点基准" }).click();
  await page.getByRole("button", { name: "使用选中派生点", exact: true }).click();
  await page.getByLabel("基准名称").fill("关联圆心");
  await page.getByRole("button", { name: "暂存基准", exact: true }).click();
  await circle.save(3);
  await page.locator(".feature-row .feature-select").filter({ hasText: "圆心测试实体" }).last().click();
  await page.getByLabel("拉伸长度", { exact: true }).fill("31");
  await page.getByRole("button", { name: "暂存参数修改", exact: true }).click();
  await circle.save(4);
  project = await circle.read();
  const centerDatum = project.part_definitions[0].datums[0];
  expect(centerDatum.pose.translation_mm).toEqual([0, 0, 31]);
  expect(centerDatum.topology_source!.point_role).toBe("center");
  expect(centerDatum.topology_source!.endpoint_source_key ?? null).toBeNull();
  const currentRim = project.geometry!.parts[0].topology_refs.find((reference) => reference.kind === "edge"
    && reference.source_keys?.includes(rim.source_keys![0]))!;
  await pickEdge(page, project, currentRim);
  await page.getByRole("button", { name: "派生圆心", exact: true }).click();
  await page.getByRole("button", { name: "收起定位详情", exact: true }).click();
  await expect(page.getByRole("button", { name: "展开定位详情", exact: true })).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".topology-selection-panel")).toContainText("派生圆心：0.000, 0.000, 31.000 mm");
  const canvasBox = (await page.locator(".viewport-panel canvas").first().boundingBox())!;
  const panelBox = (await page.locator(".topology-selection-panel").boundingBox())!;
  expect(panelBox.y + panelBox.height).toBeLessThan(canvasBox.y + canvasBox.height / 2 - 6);
  const centerSurface = await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.tagName,
    { x: canvasBox.x + canvasBox.width / 2, y: canvasBox.y + canvasBox.height / 2 });
  expect(centerSurface).toBe("CANVAS");
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("p9-derived-center-selection.png") });
  await page.screenshot({ path: test.info().outputPath("p9-derived-center-marker.png"),
    clip: { x: canvasBox.x + canvasBox.width / 2 - 14, y: canvasBox.y + canvasBox.height / 2 - 14, width: 28, height: 28 } });
  await page.getByRole("button", { name: "展开定位详情", exact: true }).click();
  await expect(page.getByRole("button", { name: "派生圆心", exact: true })).toHaveAttribute("aria-pressed", "true");
  await addAnnotation("浏览器明确给定派生圆心位置公差");
  await circle.save(5);
  expect((await circle.read()).drawing_annotations[0].brep_point_role).toBe("center");
  await downloadPdf();
  await page.reload();
  expect((await circle.read()).part_definitions[0].datums[0].pose.translation_mm).toEqual([0, 0, 31]);
});
