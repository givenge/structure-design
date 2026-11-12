import { expect, test, type Page, type Locator } from "@playwright/test";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";
import * as THREE from "three";
import { parseProject, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

const GAP = 0.5e-6;

async function begin(page: Page) {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.3 Circle 焊接扫掠");
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.3 Circle 焊接扫掠");
  const projectId = await page.getByLabel("切换项目").inputValue(), projects: Project[] = [], writes: unknown[] = [];
  let activeId = projectId;
  const read = async (id = activeId) => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed ${response.status}`); return response.json();
  }, id));
  const record = async (project: Project) => {
    projects.push(project); await writeFile(test.info().outputPath("circle-weld-sweep-version-chain.json"), JSON.stringify({ projects, writes }, null, 2));
  };
  const save = async (expectedVersion: number, tools: string[]) => {
    const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${activeId}/tools`)
      && response.request().postDataJSON()?.tool === "apply_design_changes");
    await click(page.getByRole("button", { name: /保存\d+项修改为新版本/ }));
    const response = await wait, input = response.request().postDataJSON(); writes.push(input);
    expect(input.expected_version).toBe(expectedVersion); expect(input.arguments.changes.map((change: { tool: string }) => change.tool)).toEqual(tools);
    expect(response.status(), await response.text()).toBe(200);
    await expect.poll(async () => (await read()).current_version).toBe(expectedVersion + 1);
    const project = await read(); await record(project); return project;
  };
  const open = async (sketchId?: string) => {
    await page.getByRole("button", { name: /^草图/ }).click();
    if (sketchId) await page.getByLabel("选择草图", { exact: true }).selectOption(sketchId);
    await expect(page.getByRole("dialog", { name: "参数化草图", exact: true })).toBeVisible();
  };
  const solve = async () => {
    let reply: { status: number; body: string; version: number } | undefined, failure: unknown;
    await expect.poll(async () => {
      try {
        const wait = page.waitForResponse((response) => response.url().endsWith(`/projects/${activeId}/tools`)
          && response.request().postDataJSON()?.tool === "preview_sketch");
        await click(page.getByRole("button", { name: "求解草稿", exact: true }));
        const response = await wait, input = response.request().postDataJSON();
        reply = { status: response.status(), body: await response.text(), version: input.expected_version };
        return reply.status !== 429 || JSON.parse(reply.body).detail?.code !== "sketch_preview_busy";
      } catch (error) { failure = error; return true; }
    }, { timeout: 20_000, intervals: [500, 1000, 2000] }).toBe(true);
    if (failure) throw failure;
    expect(reply!.status, reply!.body).toBe(200);
    const preview = sketchPreviewSchema.parse(JSON.parse(reply!.body).result); expect(preview.source_version).toBe(reply!.version);
    await writeFile(test.info().outputPath(`circle-weld-sweep-preview-${reply!.version}-${preview.report.status}.json`), JSON.stringify(preview, null, 2));
    return preview;
  };
  const step = async (name: string) => {
    await click(page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true }));
    const menu = page.locator(".export-menu"); await expect(menu).toBeVisible();
    const wait = page.waitForEvent("download"); await click(menu.getByRole("button", { name: "STEP 精确实体", exact: true }));
    const bytes = await readFile((await (await wait).path())!); expect(bytes.toString()).toContain("ISO-10303-21");
    await writeFile(test.info().outputPath(name), bytes); return bytes;
  };
  const json = async (name: string) => {
    const exportButton = page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true });
    await expect(exportButton).toBeEnabled(); await exportButton.click();
    const exportMenu = page.locator(".export-menu"); await expect(exportMenu).toBeVisible();
    const jsonButton = exportMenu.getByRole("button", { name: "完整项目 JSON", exact: true }); await expect(jsonButton).toBeEnabled();
    const wait = page.waitForEvent("download"); await jsonButton.click();
    const bytes = await readFile((await (await wait).path())!); await writeFile(test.info().outputPath(name), bytes);
    return JSON.parse(bytes.toString()) as { project: Project };
  };
  const pdf = async (name: string) => {
    const exportButton = page.locator(".app-header").getByRole("button", { name: "导出设计文件", exact: true });
    await expect(exportButton).toBeEnabled(); await exportButton.click();
    const exportMenu = page.locator(".export-menu"); await expect(exportMenu).toBeVisible();
    const pdfButton = exportMenu.getByRole("button", { name: "工程图 PDF", exact: true }); await expect(pdfButton).toBeEnabled();
    const wait = page.waitForEvent("download"); await pdfButton.click();
    const bytes = await readFile((await (await wait).path())!); expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
    await writeFile(test.info().outputPath(name), bytes);
  };
  const importJson = async (document: { project: Project }, name: string) => {
    const importButton = page.locator(".app-header").getByRole("button", { name: "导入 JSON", exact: true });
    await expect(importButton).toBeEnabled(); await importButton.click();
    const dialog = page.getByRole("dialog", { name: "导入 JSON 项目", exact: true }); await expect(dialog).toBeVisible();
    const fileInput = dialog.getByLabel("项目 JSON 文件", { exact: true }); await expect(fileInput).toBeVisible();
    await fileInput.setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(JSON.stringify(document)) });
    const createButton = dialog.getByRole("button", { name: "从 JSON 新建项目", exact: true }); await expect(createButton).toBeEnabled();
    const wait = page.waitForResponse((response) => response.url().endsWith("/projects/imports/json"));
    await createButton.click();
    const response = await wait; expect(response.status(), await response.text()).toBe(200);
    const project = parseProject(await response.json()); await expect(page.getByLabel("切换项目")).toHaveValue(project.id);
    await expect(dialog).toHaveCount(0);
    activeId = project.id; await record(project); return project;
  };
  return { projectId, currentId: () => activeId, read, record, save, open, solve, step, json, pdf, importJson };
}


async function click(control: Locator) {
  await expect(control).toBeVisible(); await expect(control).toBeEnabled(); await control.click();
}

async function pick(page: Page, project: Project, reference: BrepReference, preset: "iso" | "top" | "right") {
  await click(page.getByRole("button", { name: preset === "iso" ? "等轴" : preset === "top" ? "顶" : "右", exact: true }));
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true }); if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(); await expect(canvas).toBeVisible();
  await canvas.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  const rect = (await canvas.boundingBox())!, geometry = project.geometry!, part = geometry.parts[0], bounds = geometry.bounding_box;
  const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(0.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * 0.84 * aspect, span * 0.84 * aspect, span * 0.84, -span * 0.84, 0.1, 10000);
  const direction = preset === "iso" ? [1, -1.35, 1.1] : preset === "top" ? [0.001, -0.001, 1] : [1, 0, 0.001];
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(...direction).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  let samples: number[][] = [reference.point_mm];
  if (reference.kind === "edge") {
    const referenceIndex = part.topology_refs.findIndex((item) => item.reference_id === reference.reference_id);
    const segments = part.mesh.edge_reference_indices.flatMap((index, segment) => index === referenceIndex ? [segment] : []);
    expect(segments.length).toBeGreaterThan(0);
    samples = [0.25, 0.5, 0.75].map((fraction) => {
      const segment = segments[Math.min(Math.floor(segments.length * fraction), segments.length - 1)];
      const ends = part.mesh.edge_segments.slice(segment * 6, segment * 6 + 6);
      return ends.slice(0, 3).map((value, axis) => (value + ends[axis + 3]) / 2);
    });
  }
  let clicked = false;
  for (const sample of samples) {
    const point = new THREE.Vector3(...sample).project(camera);
    const position = { x: rect.x + (point.x + 1) * rect.width / 2, y: rect.y + (1 - point.y) * rect.height / 2 };
    if (!await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.tagName === "CANVAS", position)) continue;
    await page.mouse.click(position.x, position.y); clicked = true; break;
  }
  expect(clicked).toBe(true);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true }); if (await expand.isVisible()) await expand.click();
  const panel = page.locator(".topology-selection-panel"); await expect(panel).toContainText(reference.reference_id);
  await expect(panel).toContainText(`v${project.current_version}`); await expect(panel).not.toContainText("topo_");
}

function pathRecipe(height: number) {
  return [{ start: [0, 0], end: [0, height / 2] }, { start: [GAP, height / 2], end: [0, height] }];
}

async function fillPath(dialog: Locator, height: number) {
  for (const [index, entity] of pathRecipe(height).entries())
    for (const [field, values] of [["起点", entity.start], ["终点", entity.end]] as const)
      for (let axis = 0; axis < 2; axis++)
        await dialog.getByLabel(`直线 ${index + 1} ${field} ${["X", "Y"][axis]}`, { exact: true }).fill(String(values[axis]));
}

async function createInput(page: Page, ctx: Awaited<ReturnType<typeof begin>>, kind: "profile" | "path") {
  await ctx.open(); const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(dialog.getByRole("button", { name: "新建草图", exact: true }));
  const name = kind === "profile" ? "Circle 原截面" : "Circle 焊接路径";
  await dialog.getByLabel("草图名称", { exact: true }).fill(name);
  await dialog.getByLabel("草图平面", { exact: true }).selectOption(kind === "profile" ? "XY" : "XZ");
  if (kind === "profile") {
    await click(dialog.getByRole("button", { name: "添加圆", exact: true }));
    await dialog.getByLabel("圆 1 半径", { exact: true }).fill("4");
    for (const axis of ["X", "Y"]) await dialog.getByLabel(`圆 1 圆心 ${axis}`, { exact: true }).fill("0");
  } else {
    for (let index = 0; index < 2; index++) await click(dialog.getByRole("button", { name: "添加直线", exact: true }));
    await fillPath(dialog, 20);
  }
  for (let index = 0; index < (kind === "profile" ? 1 : 2); index++) {
    await click(dialog.getByRole("button", { name: `${kind === "profile" ? "圆" : "直线"} ${index + 1}`, exact: true }));
    await dialog.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await click(dialog.getByRole("button", { name: "约束选中实体", exact: true }));
  }
  const preview = await ctx.solve();
  expect(preview.report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0,
    wire_count: 1, closed_wire_count: kind === "profile" ? 1 : 0 });
  await click(dialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const project = await ctx.save(kind === "profile" ? 1 : 2, ["create_sketch"]);
  return project.sketches.find((sketch) => sketch.name === name)!;
}

function sourceKey(origin: unknown[]) { return "topo_" + createHash("sha256").update(JSON.stringify(origin)).digest("hex"); }

function checkSweep(project: Project, radius: number, height: number, hasHole = false) {
  expect(project.geometry).toMatchObject({ design_version: project.current_version, exact: { valid: true, solid_count: 1 } });
  const root = project.features.find((feature) => feature.type === "sweep")!;
  const profile = project.sketches.find((sketch) => sketch.sketch_id === root.parameters.profile_sketch_id)!;
  const path = project.sketches.find((sketch) => sketch.sketch_id === root.parameters.path_sketch_id)!;
  expect(profile.entities).toHaveLength(1); expect(profile.entities[0]).toMatchObject({ type: "circle", center: [0, 0], radius });
  expect(path.entities).toHaveLength(2);
  path.entities.forEach((entity, index) => expect(entity).toMatchObject({ type: "line", ...pathRecipe(height)[index] }));
  const origin = ["sweep", root.feature_id, profile.sketch_id, path.sketch_id, [root.created_at, profile.created_at, path.created_at]];
  const refs = project.geometry!.parts[0].topology_refs, circle = profile.entities[0].entity_id;
  const find = (kind: "face" | "edge", role: unknown[], status: "unique" | "ambiguous" = "unique") => {
    const key = sourceKey([...origin, ...role]), matches = refs.filter((ref) => ref.kind === kind && ref.source_keys.includes(key));
    expect(matches).toHaveLength(1); expect(matches[0]).toMatchObject({ source_status: status, design_version: project.current_version });
    return matches[0];
  };
  const caps = ["start", "end"].map((role) => find("face", ["cap", role]));
  const sides = path.entities.map((entity) => find("face", ["entity", circle, "path", entity.entity_id, "side"]));
  const boundaries = ["start", "end"].map((role) => find("edge", ["entity", circle, role]));
  const joint = find("edge", ["entity", circle, "path_vertex", path.entities.map((entity) => entity.entity_id).sort()], "ambiguous");
  expect(refs.filter((ref) => ref.kind === "vertex").every((ref) => ref.source_status === "untracked")).toBe(true);
  const datum = project.part_definitions.flatMap((definition) => definition.datums)[0];
  if (datum) {
    expect(datum).toMatchObject({ status: "valid", topology_source: { source_key: caps[1].source_keys[0], design_version: project.current_version } });
    datum.pose.translation_mm.forEach((value, axis) => expect(Math.abs(value - [0, 0, height][axis])).toBeLessThanOrEqual(1e-9));
  }
  if (project.drawing_annotations.length) expect(project.drawing_annotations[0]).toMatchObject({
    brep_source_key: caps[1].source_keys[0], brep_reference_id: caps[1].reference_id,
    brep_design_version: project.current_version, topology_origin: null });
  if (hasHole) {
    expect(project.features).toHaveLength(2); expect(project.sketches).toHaveLength(3);
    expect(project.part_definitions).toHaveLength(1); expect(project.part_definitions[0].datums).toHaveLength(1);
    expect(project.drawing_annotations).toHaveLength(1);
    const cuts = project.features.filter((feature) => feature.type === "cut"); expect(cuts).toHaveLength(1);
    const hole = project.sketches.find((sketch) => sketch.sketch_id === cuts[0].parameters.sketch_id)!;
    expect(hole).toMatchObject({ datum_definition_id: project.part_definitions[0].definition_id, datum_id: datum!.datum_id });
    expect(hole.entities).toHaveLength(1); expect(hole.entities[0]).toMatchObject({ type: "circle", center: [0, 0], radius: .5, construction: false });
    expect(project.part_definitions[0].source_part_id).toBe(root.feature_id);
    expect(cuts[0]).toMatchObject({ depends_on: [root.feature_id], target_definition_id: null, parameters: { length: 1, reverse: true } });
  }
  return { root, profile, path, caps, sides, boundaries, joint };
}

const verifyPython = String.raw`
import hashlib,json,sys
from pathlib import Path
import cadquery as cq
from app import cad,topology
from app.sketch_solver import solve_sketch
from app.drawing import _step_dimension_annotations
project=json.loads(Path(sys.argv[2]).read_text())
assert sys.argv[3] in ['original','hole']
has_hole=sys.argv[3]=='hole'
shape=cq.importers.importStep(sys.argv[1]).val()
assert shape.isValid() and len(shape.Solids())==1
root=next(feature for feature in project['features'] if feature['type']=='sweep')
profile,path=[next(sketch for sketch in project['sketches'] if sketch['sketch_id']==root['parameters'][field]) for field in ['profile_sketch_id','path_sketch_id']]
world=[]
for sketch in [profile,path]:
 report,wires=solve_sketch(sketch,return_wires=True)
 assert report['status']=='fully_constrained' and len(wires)==1
 world.append(wires[0].copy().moved(cad._plane_for_sketch(report,sketch['origin']).location))
expected=cq.Solid.sweep(world[0],[],world[1],True,False)
cuts=[feature for feature in project['features'] if feature['type']=='cut']
datums=[datum for definition in project['part_definitions'] for datum in definition['datums']]
expected_counts={'cuts':int(has_hole),'datums':int(has_hole),'annotations':int(has_hole),'sketches':2+int(has_hole),'features':1+int(has_hole)}
actual_counts={'cuts':len(cuts),'datums':len(datums),'annotations':len(project['drawing_annotations']),'sketches':len(project['sketches']),'features':len(project['features'])}
assert actual_counts==expected_counts,(actual_counts,expected_counts)
if has_hole:
 assert cuts[0]['parameters']['length']==1 and cuts[0]['parameters']['reverse']
 assert len(project['part_definitions'])==1
 definition=project['part_definitions'][0]
 hole=next(sketch for sketch in project['sketches'] if sketch['sketch_id']==cuts[0]['parameters']['sketch_id'])
 assert cuts[0]['target_definition_id'] is None and cuts[0]['depends_on']==[root['feature_id']]
 assert definition['source_part_id']==root['feature_id'] and definition['definition_id']==hole['datum_definition_id']
 assert hole['datum_id']==datums[0]['datum_id'] and len(hole['entities'])==1
 assert all(hole['entities'][0][key]==value for key,value in {'type':'circle','center':[0,0],'radius':.5,'construction':False}.items())
 height=path['entities'][1]['end'][1]
 assert datums[0]['status']=='valid' and datums[0]['kind']=='plane'
 assert max(abs(a-b) for a,b in zip(datums[0]['pose']['translation_mm'],[0,0,height]))<=1e-9
 expected=expected.cut(cq.Solid.makeCylinder(.5,1,cq.Vector(0,0,height-1)))
assert expected.isValid() and len(expected.Solids())==1
values=[abs(topology.volume(shape)-topology.volume(expected)),abs(topology.volume(shape.cut(expected))),abs(topology.volume(expected.cut(shape))),abs(project['geometry']['exact']['volume_mm3']-topology.volume(expected))]
assert max(values)<=1e-8,values
assert project['geometry']['design_version']==project['current_version']
origin=['sweep',root['feature_id'],profile['sketch_id'],path['sketch_id'],[root['created_at'],profile['created_at'],path['created_at']]]
circle=profile['entities'][0]['entity_id']
roles=[('face',['cap',role]) for role in ['start','end']]+[('face',['entity',circle,'path',entity['entity_id'],'side']) for entity in path['entities']]+[('edge',['entity',circle,role]) for role in ['start','end']]
refs=project['geometry']['parts'][0]['topology_refs']
for kind,role in roles:
 key=topology.source_key(*origin,*role)
 selected=[ref for ref in refs if ref['kind']==kind and key in ref['source_keys']]
 assert len(selected)==1 and selected[0]['source_status']=='unique'
 assert selected[0]['design_version']==project['current_version']
 if kind=='face' and role==['cap','end']: end_cap=selected[0]
 signature=cad._face_topology_signature if kind=='face' else cad._edge_topology_signature
 members=shape.Faces() if kind=='face' else shape.Edges()
 assert sum(hashlib.sha256(signature(member)[0].encode()).hexdigest()==selected[0]['fingerprint'] for member in members)==1
pages,statuses=_step_dimension_annotations(project,shape)
assert len(pages)==len(statuses)==len(project['drawing_annotations']) and all('同版 STEP 唯一映射' in value for value in statuses.values())
if has_hole:
 assert datums[0]['topology_source']['source_key']==end_cap['source_keys'][0] and datums[0]['topology_source']['design_version']==project['current_version']
 annotation=project['drawing_annotations'][0]
 assert annotation['brep_source_key']==end_cap['source_keys'][0] and annotation['brep_reference_id']==end_cap['reference_id'] and annotation['brep_design_version']==project['current_version']
print(json.dumps({'project_id':project['id'],'version':project['current_version'],'stage':sys.argv[3],'expected_consumer_counts':expected_counts,'actual_consumer_counts':actual_counts,'model_sha256':hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest(),'independent_legacy_sweep_and_hole_material_mm3':values,'same_version_unique_sources':6,'annotation_statuses':statuses},ensure_ascii=False))
`;

async function verifyDownload(ctx: Awaited<ReturnType<typeof begin>>, project: Project, basename: string, stage: "original" | "hole") {
  const bytes = await ctx.step(basename + ".step"), projectPath = test.info().outputPath(basename + "-project.json");
  await writeFile(projectPath, JSON.stringify(project, null, 2));
  const repository = fileURLToPath(new URL("../../", import.meta.url)), data = test.info().outputPath("download-validator-data");
  await mkdir(data, { recursive: true });
  const result = await promisify(execFile)(repository + ".venv/bin/python", ["-c", verifyPython, test.info().outputPath(basename + ".step"), projectPath, stage], {
    cwd: repository, env: { ...process.env, PYTHONPATH: repository + "backend", DESIGN_DATA_DIR: data }, timeout: 60_000, maxBuffer: 1_000_000,
  });
  await writeFile(test.info().outputPath(basename + "-CAD-check.json"), result.stdout);
  return bytes;
}

async function resize(page: Page, ctx: Awaited<ReturnType<typeof begin>>, before: Project, radius: number, height: number) {
  const catalogue = checkSweep(before, radius - 1, height - 10, true);
  for (const kind of ["profile", "path"] as const) {
    await ctx.open(catalogue[kind].sketch_id);
    const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
    if (kind === "profile") await dialog.getByLabel("圆 1 半径", { exact: true }).fill(String(radius));
    else await fillPath(dialog, height);
    expect((await ctx.solve()).report.status).toBe("fully_constrained");
    await click(dialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  }
  const project = await ctx.save(before.current_version, ["update_sketch", "update_sketch"]), changed = checkSweep(project, radius, height, true);
  for (const kind of ["profile", "path"] as const) {
    expect(changed[kind].created_at).toBe(catalogue[kind].created_at);
    expect(changed[kind].entities.map((entity) => entity.entity_id)).toEqual(catalogue[kind].entities.map((entity) => entity.entity_id));
  }
  expect(changed.caps[1].source_keys).toEqual(catalogue.caps[1].source_keys);
  return project;
}

test("circle welded sweep preserves the frozen radius4 UI source through edits JSON and real STEP downloads", async ({ page }) => {
  const ctx = await begin(page), profile = await createInput(page, ctx, "profile"), path = await createInput(page, ctx, "path");
  await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
  const feature = page.getByRole("dialog", { name: "添加参数化特征", exact: true });
  await feature.getByLabel("特征类型").selectOption("sweep");
  await feature.getByLabel("特征名称", { exact: true }).fill("Circle 原样焊接扫掠");
  await feature.getByLabel("扫掠截面", { exact: true }).selectOption(profile.sketch_id);
  await feature.getByLabel("扫掠路径", { exact: true }).selectOption(path.sketch_id);
  await feature.screenshot({ path: test.info().outputPath("circle-weld-entry.png") });
  await click(feature.getByRole("button", { name: "暂存特征", exact: true }));
  const original = await ctx.save(3, ["create_feature"]), catalogue = checkSweep(original, 4, 20);
  const originalBytes = await verifyDownload(ctx, original, "circle-weld-r4-h20-original", "original");
  await pick(page, original, catalogue.joint, "right");
  await expect(page.locator(".topology-selection-panel")).toContainText("来源不唯一");
  expect(catalogue.joint.derived_points).toEqual([{ point_role: "center", point_mm: [0, 0, 10], endpoint_source_key: null, source_status: "ambiguous" }]);
  await expect(page.getByRole("button", { name: "派生圆心", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: /^派生端点/ })).toHaveCount(0);
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("circle-weld-joint.png") });
  await pick(page, original, catalogue.caps[1], "top"); await ctx.open(profile.sketch_id);
  const sketch = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(sketch.getByRole("button", { name: "从选中面建立基准", exact: true }));
  await click(sketch.getByLabel("关闭", { exact: true }));
  const withDatum = await ctx.save(4, ["create_datum"]); checkSweep(withDatum, 4, 20);
  const definition = withDatum.part_definitions[0], datum = definition.datums[0];
  await ctx.open(); await click(sketch.getByRole("button", { name: "新建草图", exact: true }));
  await sketch.getByLabel("草图名称", { exact: true }).fill("Circle 端面盲孔轮廓");
  await sketch.getByLabel("草图局部基准面", { exact: true }).selectOption(definition.definition_id + "|" + datum.datum_id);
  await click(sketch.getByRole("button", { name: "添加圆", exact: true }));
  await sketch.getByLabel("圆 1 半径", { exact: true }).fill(".5");
  await click(sketch.getByRole("button", { name: "圆 1", exact: true }));
  await sketch.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
  await click(sketch.getByRole("button", { name: "约束选中实体", exact: true }));
  expect((await ctx.solve()).report.plane_frame!.origin_mm).toEqual([0, 0, 20]);
  await click(sketch.getByRole("button", { name: "暂存草图修改", exact: true }));
  const withSketch = await ctx.save(5, ["create_sketch"]), holeSketch = withSketch.sketches.find((item) => item.name === "Circle 端面盲孔轮廓")!;
  await pick(page, withSketch, checkSweep(withSketch, 4, 20).caps[1], "top");
  await click(page.locator(".viewport-panel").getByRole("button", { name: "标注选中的 B-rep 面、边或顶点", exact: true }));
  const annotation = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true });
  await annotation.getByRole("combobox", { name: "标注类型", exact: true }).selectOption("linear");
  await annotation.getByRole("textbox", { name: "来源与条款", exact: true }).fill("本场景指定端面位置公差");
  await click(annotation.getByRole("button", { name: "暂存标注", exact: true }));
  await click(annotation.locator("footer").getByRole("button", { name: "完成", exact: true }));
  const annotated = await ctx.save(6, ["add_drawing_annotation"]);
  await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
  await feature.getByLabel("特征类型").selectOption("cut");
  await feature.getByLabel("特征名称", { exact: true }).fill("Circle 端面盲孔");
  await feature.locator("label").filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption("body:" + catalogue.root.feature_id);
  await feature.getByLabel("轮廓来源", { exact: true }).selectOption(holeSketch.sketch_id);
  const length = feature.getByRole("spinbutton", { name: "拉伸/切除长度 mm", exact: true });
  await expect(length).toBeVisible({ timeout: 5_000 }); await length.fill("1", { timeout: 5_000 });
  await feature.getByLabel("反向", { exact: true }).check({ timeout: 5_000 });
  await click(feature.getByRole("button", { name: "暂存特征", exact: true }));
  const withHole = await ctx.save(annotated.current_version, ["create_feature"]); checkSweep(withHole, 4, 20, true);
  await verifyDownload(ctx, withHole, "circle-weld-r4-h20-hole", "hole");
  const changed = await resize(page, ctx, withHole, 5, 30); await verifyDownload(ctx, changed, "circle-weld-r5-h30-hole", "hole");
  await page.reload(); expect(await ctx.read()).toEqual(changed);
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("circle-weld-r5-h30.png") });
  const imported = await ctx.importJson(await ctx.json("circle-weld-r5-h30.json"), "circle-weld-restore.json");
  expect(imported.id).not.toBe(ctx.projectId); expect(imported.current_version).toBe(1); checkSweep(imported, 5, 30, true);
  await verifyDownload(ctx, imported, "circle-weld-json-r5-h30-hole", "hole");
  const final = await resize(page, ctx, imported, 6, 40); await verifyDownload(ctx, final, "circle-weld-json-r6-h40-hole", "hole");
  await page.reload(); expect(await ctx.read()).toEqual(final);
  await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("circle-weld-json-r6-h40.png") });
  const historical = await page.evaluate(async ({ id, version }) => {
    const headers = { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" };
    const project = await fetch(`/api/v1/projects/${id}/versions/${version}`, { headers });
    const step = await fetch(`/api/v1/projects/${id}/export/step?version=${version}`, { headers });
    return { project: await project.json(), bytes: [...new Uint8Array(await step.arrayBuffer())], status: step.status };
  }, { id: ctx.projectId, version: original.current_version });
  expect(parseProject(historical.project)).toEqual(original); expect(historical.status).toBe(200);
  expect(Buffer.from(historical.bytes)).toEqual(originalBytes);
});


