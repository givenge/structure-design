import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import * as THREE from "three";
import type { BrepReference, Project } from "../src/schema";

export async function runVertexFlow(page: Page) {
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.3 关联顶点验收");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目" }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.3 关联顶点验收");
  const projectId = await page.getByLabel("切换项目").inputValue();
  const readProject = () => page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, {
      headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" },
    });
    if (!response.ok) throw new Error(`Project read failed: ${response.status}`);
    return await response.json() as Project;
  }, projectId);
  const save = async (version: number) => {
    await page.getByRole("button", { name: /保存\d+项修改为新版本/ }).click();
    await expect.poll(async () => (await readProject()).current_version).toBe(version);
  };
  await page.getByRole("button", { name: "添加特征", exact: true }).first().click();
  const featureDialog = page.getByRole("dialog", { name: "添加参数化特征" });
  await featureDialog.getByLabel("特征名称").fill("P9.3 顶点实体");
  for (const [label, value] of Object.entries({ "局部 X 位置": 4, "局部 Y 位置": -3, "Z 法向位置": 7,
    "宽度": 30, "高度": 20, "拉伸/切除长度": 20 })) await featureDialog.getByLabel(label).fill(String(value));
  await page.getByRole("button", { name: "暂存特征", exact: true }).click();
  await save(2);
  const initial = await readProject(), part = initial.geometry!.parts[0];
  const vertices = part.topology_refs.filter((reference) => reference.kind === "vertex");
  expect(vertices).toHaveLength(8);
  expect(vertices.every((reference) => reference.source_status === "unique")).toBe(true);
  const vertex = vertices.find((reference) => reference.point_mm.every((value, index) =>
    Math.abs(value - [34, 17, 27][index]) < 1e-5))!;
  expect(vertex).toBeDefined();

  const pick = async (project: Project, reference: BrepReference, offset = 0) => {
    await page.getByRole("button", { name: "顶", exact: true }).click();
    const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
    if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
    const canvas = page.locator(".viewport-panel canvas").first();
    await expect(canvas).toBeVisible();
    const rect = (await canvas.boundingBox())!;
    const bounds = project.geometry!.bounding_box;
    const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
    const span = Math.max(...bounds.max.map((value, index) => value - bounds.min[index]), 40);
    const aspect = rect.width / rect.height;
    const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
    camera.up.set(0, 0, 1);
    camera.position.copy(center).add(new THREE.Vector3(0.001, -0.001, 1).normalize().multiplyScalar(span * 2.3));
    camera.lookAt(center); camera.updateMatrixWorld();
    const point = new THREE.Vector3(...reference.point_mm).project(camera);
    await page.mouse.click(rect.x + (point.x + 1) * rect.width / 2 + offset, rect.y + (1 - point.y) * rect.height / 2);
    await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
    await expect(page.locator(".topology-selection-panel")).toContainText("顶点 · VERTEX");
  };
  await pick(initial, vertex, 6);
  await page.getByRole("button", { name: "从选中顶点创建点基准" }).click();
  await page.getByRole("button", { name: "使用选中顶点", exact: true }).click();
  await page.getByLabel("基准名称").fill("关联角点");
  await page.getByLabel("基准位置 X", { exact: true }).fill("35");
  await page.getByLabel("基准旋转 Z", { exact: true }).fill("30");
  await page.getByRole("button", { name: "暂存基准", exact: true }).click();
  await save(3);
  await expect(page.getByRole("button", { name: "从选中顶点创建点基准" })).toBeDisabled();
  let project = await readProject();
  const datum = project.part_definitions[0].datums[0], sourceKey = datum.topology_source!.source_key;
  expect(datum.kind).toBe("point"); expect(datum.topology_source!.kind).toBe("vertex");
  expect(datum.pose.translation_mm).toEqual([35, 17, 27]);
  expect(datum.topology_source!.source_point_mm).toEqual([34, 17, 27]);

  await page.getByRole("button", { name: "编辑基准 关联角点", exact: true }).click();
  await page.getByLabel("基准位置 Y", { exact: true }).fill("19");
  await page.getByRole("button", { name: "暂存基准修改", exact: true }).click();
  await save(4);
  const editedRotation = (await readProject()).part_definitions[0].datums[0].pose.rotation_xyzw;
  editedRotation.forEach((value, index) => expect(value).toBeCloseTo(datum.pose.rotation_xyzw[index], 12));
  await page.locator(".feature-row .feature-select").filter({ hasText: "P9.3 顶点实体" }).last().click();
  await page.getByLabel("拉伸长度", { exact: true }).fill("31");
  await page.getByRole("button", { name: "暂存参数修改", exact: true }).click();
  await save(5);
  project = await readProject();
  const updated = project.part_definitions[0].datums[0];
  expect(updated.pose.translation_mm).toEqual([35, 19, 38]);
  expect(updated.pose.rotation_xyzw).toEqual(editedRotation);
  expect(updated.topology_source!.source_key).toBe(sourceKey);
  const currentVertex = project.geometry!.parts[0].topology_refs.find((reference) =>
    reference.kind === "vertex" && reference.source_keys?.includes(sourceKey!))!;
  await pick(project, currentVertex);
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("p9-vertex-selection.png") });
  await page.getByRole("button", { name: "标注选中的 B-rep 面、边或顶点" }).click();
  await expect(page.getByLabel("标注类型")).toBeDisabled();
  await expect(page.getByLabel("标注类型")).toHaveValue("linear");
  await page.getByLabel("来源与条款").fill("浏览器明确给定角点位置公差");
  await page.getByRole("button", { name: "暂存标注", exact: true }).click();
  await page.getByRole("button", { name: "完成", exact: true }).click();
  await save(6);
  project = await readProject();
  expect(project.drawing_annotations[0].brep_source_key).toBe(sourceKey);
  expect(project.drawing_annotations[0].brep_design_version).toBe(6);
  await page.getByRole("button", { name: "导出设计文件", exact: true }).click();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "工程图 PDF", exact: true }).click();
  const pdf = await downloaded;
  expect((await readFile((await pdf.path())!)).subarray(0, 5).toString()).toBe("%PDF-");
  await page.reload();
  expect((await readProject()).part_definitions[0].datums[0]).toEqual(project.part_definitions[0].datums[0]);
}
