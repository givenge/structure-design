import { expect, test, type Page, type Locator } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";
import * as THREE from "three";
import { parseProject, sketchPreviewSchema, type BrepReference, type Project } from "../src/schema";

const GAP = 0.5e-6;

async function begin(page: Page, name: string) {
  await page.goto("/"); await expect(page.getByLabel("用户名")).toBeVisible();
  const setup = await page.getByRole("button", { name: "创建管理员并登录" }).isVisible();
  await page.getByLabel("用户名").fill(process.env.STRUCTURE_E2E_USERNAME!);
  await page.getByLabel("密码").fill(process.env.STRUCTURE_E2E_PASSWORD!);
  await page.getByRole("button", { name: setup ? "创建管理员并登录" : "登录", exact: true }).click();
  await expect(page.getByText(process.env.STRUCTURE_E2E_USERNAME!, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "新建项目", exact: true }).click();
  await page.getByLabel("项目名称").fill("P9.3 多截面焊接放样 " + name);
  await page.getByLabel("起始项目").selectOption("blank");
  await page.getByRole("button", { name: "创建空白项目", exact: true }).click();
  await expect(page.getByLabel("切换项目").locator("option:checked")).toHaveText("P9.3 多截面焊接放样 " + name);
  const projectId = await page.getByLabel("切换项目").inputValue(), projects: Project[] = [], writes: unknown[] = [];
  let activeId = projectId;
  const read = async (id = activeId) => parseProject(await page.evaluate(async (id) => {
    const response = await fetch(`/api/v1/projects/${id}`, { headers: { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" } });
    if (!response.ok) throw new Error(`Read failed ${response.status}`); return response.json();
  }, id));
  const record = async (project: Project) => {
    projects.push(project); await writeFile(test.info().outputPath("multi-weld-loft-version-chain.json"), JSON.stringify({ projects, writes }, null, 2));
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
    await writeFile(test.info().outputPath(`multi-weld-loft-preview-${reply!.version}-${preview.report.status}.json`), JSON.stringify(preview, null, 2));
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

async function pickTop(page: Page, project: Project, reference: BrepReference) {
  await click(page.getByRole("button", { name: "顶", exact: true }));
  const toggle = page.getByRole("button", { name: "切换 B-rep 面边顶点定位" });
  if (await toggle.getAttribute("aria-pressed") !== "true") await toggle.click();
  const collapse = page.getByRole("button", { name: "收起定位详情", exact: true });
  if (await collapse.isVisible()) await collapse.click();
  const canvas = page.locator(".viewport-panel canvas").first(); await expect(canvas).toBeVisible();
  await canvas.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  const rect = (await canvas.boundingBox())!, bounds = project.geometry!.bounding_box;
  const center = new THREE.Vector3(...bounds.min).add(new THREE.Vector3(...bounds.max)).multiplyScalar(.5);
  const span = Math.max(...bounds.max.map((value, axis) => value - bounds.min[axis]), 40), aspect = rect.width / rect.height;
  const camera = new THREE.OrthographicCamera(-span * .84 * aspect, span * .84 * aspect, span * .84, -span * .84, .1, 10000);
  camera.up.set(0, 0, 1); camera.position.copy(center).add(new THREE.Vector3(.001, -.001, 1).normalize().multiplyScalar(span * 2.3));
  camera.lookAt(center); camera.updateMatrixWorld();
  const point = new THREE.Vector3(...reference.point_mm).project(camera);
  const position = { x: rect.x + (point.x + 1) * rect.width / 2, y: rect.y + (1 - point.y) * rect.height / 2 };
  expect(await page.evaluate(({ x, y }) => document.elementFromPoint(x, y)?.tagName === "CANVAS", position)).toBe(true);
  await page.mouse.click(position.x, position.y);
  const expand = page.getByRole("button", { name: "展开定位详情", exact: true });
  if (await expand.isVisible()) await expand.click();
  await expect(page.locator(".topology-selection-panel")).toContainText(reference.reference_id);
  await expect(page.locator(".topology-selection-panel")).toContainText(`v${project.current_version}`);
}

type Dimensions = [number, number, number];
function dimensions(count: number, height: number, resized = false): Dimensions[] {
  const extra = resized ? 2 : 0, depth = resized ? 1 : 0;
  return [[10 + extra, 8 + depth, 0], [8 + extra, 7 + depth, height / 2],
    ...(count === 4 ? [[9 + extra, 7.5 + depth, height * .75] as Dimensions] : []), [10 + extra, 8 + depth, height]];
}

async function fillSection(dialog: Locator, [width, depth, z]: Dimensions) {
  await dialog.getByLabel("草图原点 Z", { exact: true }).fill(String(z));
  const points = [[0, 0], [width, 0], [width, depth], [0, depth]];
  for (let index = 0; index < 4; index++)
    for (const [field, values] of [["起点", points[index]], ["终点", index === 0 ? [width - GAP, 0] : points[(index + 1) % 4]]] as const)
      for (let axis = 0; axis < 2; axis++)
        await dialog.getByLabel(`直线 ${index + 1} ${field} ${["X", "Y"][axis]}`, { exact: true }).fill(String(values[axis]));
}

async function createSection(page: Page, ctx: Awaited<ReturnType<typeof begin>>, index: number, size: Dimensions) {
  await ctx.open(); const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
  await click(dialog.getByRole("button", { name: "新建草图", exact: true }));
  await dialog.getByLabel("草图名称", { exact: true }).fill("多截面四线 " + index);
  for (let line = 0; line < 4; line++) await click(dialog.getByRole("button", { name: "添加直线", exact: true }));
  await fillSection(dialog, size);
  for (let line = 1; line <= 4; line++) {
    await click(dialog.getByRole("button", { name: "直线 " + line, exact: true }));
    await dialog.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await click(dialog.getByRole("button", { name: "约束选中实体", exact: true }));
  }
  expect((await ctx.solve()).report).toMatchObject({ status: "fully_constrained", degrees_of_freedom: 0, wire_count: 1, closed_wire_count: 1 });
  await click(dialog.getByRole("button", { name: "暂存草图修改", exact: true }));
  const project = await ctx.save(index + 1, ["create_sketch"]);
  const sketch = project.sketches.find((item) => item.name === "多截面四线 " + index)!;
  expect(sketch.origin).toEqual([0, 0, size[2]]); expect(sketch.constraints).toHaveLength(4);
  expect(sketch.entities).toHaveLength(4); expect(sketch.entities[0]).toMatchObject({ type: "line", end: [size[0] - GAP, 0] });
  return sketch;
}

function sourceKey(origin: unknown[]) { return "topo_" + createHash("sha256").update(JSON.stringify(origin)).digest("hex"); }

function catalogue(project: Project, count: number, ruled: boolean) {
  expect(project.geometry).toMatchObject({ design_version: project.current_version, exact: { valid: true, solid_count: 1 } });
  const root = project.features.find((feature) => feature.type === "loft")!;
  expect(root.parameters.ruled).toBe(ruled);
  const ids = root.parameters.section_sketch_ids as string[]; expect(ids).toHaveLength(count);
  const sections = ids.map((id) => project.sketches.find((sketch) => sketch.sketch_id === id)!);
  const refs = project.geometry!.parts[0].topology_refs, caps: BrepReference[] = [], boundaries: BrepReference[] = [];
  for (const [index, section] of sections.entries()) {
    const origin = ["loft", root.feature_id, section.sketch_id, [root.created_at, section.created_at]];
    const end = index === 0 || index === count - 1;
    const roles: ["face" | "edge", unknown[]][] = [
      ...(end ? [["face", ["cap", index === 0 ? "start" : "end"]] as ["face", unknown[]]] : []),
      ...section.entities.map((entity): ["edge", unknown[]] => ["edge", ["section", section.sketch_id, "entity", entity.entity_id, "boundary"]]),
    ];
    for (const [kind, role] of roles) {
      const key = sourceKey([...origin, ...role]), found = refs.filter((ref) => ref.kind === kind && ref.source_keys?.includes(key));
      if (!end && !ruled) { expect(found).toEqual([]); continue; }
      expect(found).toHaveLength(1); expect(found[0]).toMatchObject({ source_status: "unique", selectable: true, design_version: project.current_version });
      expect(found[0].source_keys).toEqual([key]);
      if (kind === "face") caps.push(found[0]); else boundaries.push(found[0]);
    }
  }
  for (const annotation of project.drawing_annotations) {
    const found = refs.filter((ref) => ref.source_keys?.includes(annotation.brep_source_key!)); expect(found).toHaveLength(1);
    expect(annotation).toMatchObject({ brep_reference_id: found[0].reference_id, brep_design_version: project.current_version, topology_origin: null });
  }
  return { root, sections, caps, boundaries };
}

const verifyPython = String.raw`
import hashlib,importlib.util,json,os
from pathlib import Path
import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.TopTools import TopTools_ListOfShape
from app import cad,drawing,topology
from app.sketch_solver import solve_sketch

def cut(left,right):
 arguments,tools=TopTools_ListOfShape(),TopTools_ListOfShape()
 arguments.Append(left.wrapped);tools.Append(right.wrapped)
 operation=BRepAlgoAPI_Cut();operation.SetArguments(arguments);operation.SetTools(tools)
 operation.SetNonDestructive(True);operation.Build();assert operation.IsDone()
 return cq.Shape.cast(operation.Shape())

def test_downloaded_multi_loft():
 paths=json.loads(os.environ['P93_MULTI_DOWNLOAD'])
 project=json.loads(Path(paths['project']).read_text());has_hole=paths['stage']=='hole'
 step=Path(paths['step']);step_bytes=step.read_bytes()
 strict_path=os.environ.get('P93_MULTI_STRICT_HELPER')
 strict=None
 if strict_path:
  spec=importlib.util.spec_from_file_location('p93_strict_download',strict_path)
  strict=importlib.util.module_from_spec(spec);spec.loader.exec_module(strict)
 actual=strict.read_step(step) if strict else cq.importers.importStep(str(step)).val()
 actual.exportBrep(paths['saved'])
 root=next(feature for feature in project['features'] if feature['type']=='loft')
 sections=[next(sketch for sketch in project['sketches'] if sketch['sketch_id']==key) for key in root['parameters']['section_sketch_ids']]
 assert len(sections) in (3,4)
 wires=[]
 for sketch in sections:
  report,local=solve_sketch(sketch,return_wires=True)
  assert report['status']=='fully_constrained' and len(local)==1
  wires.append(local[0].copy().moved(cad._plane_for_sketch(report,sketch['origin']).location))
 native=cq.Solid.makeLoft(wires,root['parameters']['ruled'])
 native_path=Path(paths['native']);native.exportBrep(str(native_path));native_bytes=native_path.read_bytes()
 anchor=Path(paths['anchor'])
 if not has_hole: assert native_path==anchor
 initial=cq.Shape.importBrep(str(anchor))
 caps=[face for face in initial.Faces() if face.geomType()=='PLANE' and abs(face.normalAt().z-1)<=1e-9]
 assert len(caps)==1
 point=cad._topology_point(cq.Vector(topology.surface_properties(caps[0]).CentreOfMass()))
 current_caps=[face for face in native.Faces() if face.geomType()=='PLANE' and abs(face.normalAt().z-1)<=1e-9]
 assert len(current_caps)==1
 point[2]=BRepAdaptor_Surface(current_caps[0].wrapped).Plane().Location().Z()
 expected=native
 cuts=[feature for feature in project['features'] if feature['type']=='cut']
 datums=[datum for definition in project['part_definitions'] for datum in definition['datums']]
 assert len(cuts)==len(datums)==int(has_hole)
 assert len(project['features'])==1+int(has_hole) and len(project['sketches'])==len(sections)+int(has_hole)
 assert len(project['drawing_annotations'])==2*int(has_hole)
 if has_hole:
  definition=project['part_definitions'][0];datum=datums[0]
  hole=next(sketch for sketch in project['sketches'] if sketch['sketch_id']==cuts[0]['parameters']['sketch_id'])
  assert definition['source_part_id']==root['feature_id'] and hole['datum_definition_id']==definition['definition_id']
  assert hole['datum_id']==datum['datum_id'] and cuts[0]['depends_on']==[root['feature_id']]
  assert cuts[0]['parameters']['length']==.5 and cuts[0]['parameters']['reverse'] and cuts[0]['target_definition_id'] is None
  assert len(hole['entities'])==1 and all(hole['entities'][0][key]==value for key,value in {'type':'circle','center':[0,0],'radius':.3,'construction':False}.items())
  assert datum['status']=='valid' and datum['topology_source']['design_version']==project['current_version']
  assert max(abs(a-b) for a,b in zip(datum['pose']['translation_mm'],point))<=1e-9
  report=next(report for report in project['geometry']['sketch_reports'] if report['sketch_id']==hole['sketch_id'])
  assert report['status']=='fully_constrained' and max(abs(a-b) for a,b in zip(report['plane_frame']['origin_mm'],point))<=1e-9
  wire=cq.Wire.makeCircle(.3,cq.Vector(*point),cq.Vector(0,0,1))
  expected=cut(native,cq.Solid.extrudeLinear(wire,[],cq.Vector(0,0,-.5)))
  cylinders=[face for face in actual.Faces() if face.geomType()=='CYLINDER' and abs(face._geomAdaptor().Cylinder().Radius()-.3)<=1e-9]
  assert len(cylinders)==1
 expected_path=Path(paths['expected']);expected.exportBrep(str(expected_path));expected_bytes=expected_path.read_bytes()
 assert all(shape.isValid() and len(shape.Solids())==1 for shape in (native,expected,actual))
 support=strict.check_pair(expected,actual,paths['support'],required_Q_source=native if has_hole else None) if strict else None
 values=[topology.volume(actual)-topology.volume(expected),topology.volume(cut(actual,expected)),topology.volume(cut(expected,actual)),project['geometry']['exact']['volume_mm3']-topology.volume(expected)]
 assert max(map(abs,values))<=1e-8,values
 assert project['geometry']['design_version']==project['current_version']
 refs=project['geometry']['parts'][0]['topology_refs']
 edge_fingerprints={ref['fingerprint'] for ref in refs if ref['kind']=='edge'}
 restored=[]
 for index,section in enumerate(sections):
  origin=['loft',root['feature_id'],section['sketch_id'],[root['created_at'],section['created_at']]]
  end=index in (0,len(sections)-1)
  roles=([('face',['cap','start' if index==0 else 'end'])] if end else [])+[('edge',['section',section['sketch_id'],'entity',entity['entity_id'],'boundary']) for entity in section['entities']]
  for kind,role in roles:
   key=topology.source_key(*origin,*role)
   selected=[ref for ref in refs if ref['kind']==kind and key in ref['source_keys']]
   if not end and not root['parameters']['ruled']: assert selected==[];continue
   assert len(selected)==1 and selected[0]['source_status']=='unique' and selected[0]['design_version']==project['current_version']
   members=actual.Faces() if kind=='face' else actual.Edges()
   matches=sum(selected[0]['fingerprint'] in drawing._step_brep_fingerprints(member,kind,edge_fingerprints) for member in members)
   assert matches==1,(key,matches)
   restored.append(key)
 pages,statuses=drawing._step_dimension_annotations(project,actual)
 assert len(pages)==len(statuses)==len(project['drawing_annotations'])
 assert all('同版 STEP 唯一映射' in value for value in statuses.values())
 native.exportBrep(str(native_path.with_suffix('.after.brep')))
 expected.exportBrep(str(expected_path.with_suffix('.after.brep')))
 assert native_path.with_suffix('.after.brep').read_bytes()==native_bytes
 assert expected_path.with_suffix('.after.brep').read_bytes()==expected_bytes
 assert step.read_bytes()==step_bytes
 result={'project_id':project['id'],'version':project['current_version'],'stage':paths['stage'],'sections':len(sections),'ruled':root['parameters']['ruled'],'baseline_STEP_roundtrips':0,'material_differences_mm3':values,'independent_hole_origin_mm':point if has_hole else None,'model_sha256':hashlib.sha256(step_bytes).hexdigest(),'native_BRep_sha256':hashlib.sha256(native_bytes).hexdigest(),'native_bytes_preserved':True,'unique_source_keys':restored,'annotation_statuses':statuses,'strict_complete_geometry_checked':bool(support and support['accepted']),'strict_helper_sha256':hashlib.sha256(Path(strict_path).read_bytes()).hexdigest() if strict_path else None,'formal_writer_mapping':False}
 Path(paths['result']).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
`;

async function verifyDownload(ctx: Awaited<ReturnType<typeof begin>>, project: Project, name: string, stage: "original" | "hole") {
  const bytes = await ctx.step(name + ".step"), projectPath = test.info().outputPath(name + "-project.json");
  const checker = test.info().outputPath(name + "-test_download.py");
  await writeFile(projectPath, JSON.stringify(project, null, 2)); await writeFile(checker, verifyPython);
  const repository = fileURLToPath(new URL("../../", import.meta.url));
  const paths = { project: projectPath, step: test.info().outputPath(name + ".step"), stage,
    native: test.info().outputPath(name + "-native.brep"), expected: test.info().outputPath(name + "-expected.brep"),
    anchor: test.info().outputPath("original-native.brep"), result: test.info().outputPath(name + "-CAD-check.json"),
    saved: test.info().outputPath(name + "-saved.brep"), support: test.info().outputPath(name + "-support-audit.json") };
  try {
    const result = await promisify(execFile)("sh", ["scripts/test-backend.sh", checker, "-q", "--tb=short",
      "--junitxml=" + test.info().outputPath(name + "-CAD-junit.xml")], {
      cwd: repository, env: { ...process.env, P93_MULTI_DOWNLOAD: JSON.stringify(paths) }, timeout: 60_000, maxBuffer: 1_000_000,
    });
    await writeFile(test.info().outputPath(name + "-CAD-output.log"), result.stdout + result.stderr);
  } catch (error) {
    const failure = error as Error & { stdout?: string; stderr?: string };
    await writeFile(test.info().outputPath(name + "-CAD-output.log"), String(failure) + "\n" + (failure.stdout ?? "") + (failure.stderr ?? ""));
    throw error;
  }
  return bytes;
}

async function resize(page: Page, ctx: Awaited<ReturnType<typeof begin>>, before: Project, count: number, ruled: boolean, height: number) {
  const previous = catalogue(before, count, ruled), sizes = dimensions(count, height, true);
  let changed = 0;
  for (const [index, section] of previous.sections.entries()) {
    const first = section.entities[0], second = section.entities[1];
    if (section.origin[2] === sizes[index][2] && first.type === "line" && second.type === "line"
        && first.end[0] === sizes[index][0] - GAP && second.end[1] === sizes[index][1]) continue;
    await ctx.open(section.sketch_id); const dialog = page.getByRole("dialog", { name: "参数化草图", exact: true });
    await fillSection(dialog, sizes[index]);
    expect((await ctx.solve()).report.status).toBe("fully_constrained");
    await click(dialog.getByRole("button", { name: "暂存草图修改", exact: true }));
    changed++;
  }
  const after = await ctx.save(before.current_version, Array(changed).fill("update_sketch")), current = catalogue(after, count, ruled);
  for (const [index, section] of current.sections.entries()) {
    expect(section.created_at).toBe(previous.sections[index].created_at);
    expect(section.entities.map((entity) => entity.entity_id)).toEqual(previous.sections[index].entities.map((entity) => entity.entity_id));
  }
  expect(current.caps.map((ref) => ref.source_keys)).toEqual(previous.caps.map((ref) => ref.source_keys));
  const datum = after.part_definitions[0].datums[0];
  expect(datum).toMatchObject({ status: "valid", topology_source: { source_key: current.caps[1].source_keys![0], design_version: after.current_version } });
  datum.pose.translation_mm.forEach((value, axis) => expect(Math.abs(value - [5, 4, height][axis])).toBeLessThanOrEqual(1e-9));
  return after;
}

for (const count of [3, 4]) for (const ruled of [false, true]) {
  const mode = `${count}-${ruled ? "ruled" : "smooth"}`;
  test(`multi welded loft ${mode} keeps cap consumers through edits JSON and actual STEP downloads`, async ({ page }) => {
    const ctx = await begin(page, mode), sections = [];
    for (const [index, size] of dimensions(count, 8).entries()) sections.push(await createSection(page, ctx, index, size));
    await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
    const feature = page.getByRole("dialog", { name: "添加参数化特征", exact: true });
    await feature.getByLabel("特征类型").selectOption("loft");
    await feature.getByLabel("特征名称", { exact: true }).fill("多截面焊接放样 " + mode);
    await feature.getByLabel("放样截面 ID（逗号分隔）", { exact: true }).fill(sections.map((section) => section.sketch_id).join(", "));
    await feature.getByLabel("直纹", { exact: true }).selectOption(String(ruled));
    await feature.screenshot({ path: test.info().outputPath("multi-loft-entry.png") });
    await click(feature.getByRole("button", { name: "暂存特征", exact: true }));
    const original = await ctx.save(count + 1, ["create_feature"]), source = catalogue(original, count, ruled);
    const originalBytes = await verifyDownload(ctx, original, "original", "original");
    await pickTop(page, original, source.caps[1]); await ctx.open(sections[0].sketch_id);
    const sketch = page.getByRole("dialog", { name: "参数化草图", exact: true });
    await click(sketch.getByRole("button", { name: "从选中面建立基准", exact: true }));
    await click(sketch.getByLabel("关闭", { exact: true }));
    const withDatum = await ctx.save(original.current_version, ["create_datum"]);
    const definition = withDatum.part_definitions[0], datum = definition.datums[0];
    expect(datum).toMatchObject({ status: "valid", topology_source: { source_key: source.caps[1].source_keys![0], design_version: withDatum.current_version } });
    await ctx.open(); await click(sketch.getByRole("button", { name: "新建草图", exact: true }));
    await sketch.getByLabel("草图名称", { exact: true }).fill("多截面端盖盲孔轮廓");
    await sketch.getByLabel("草图局部基准面", { exact: true }).selectOption(definition.definition_id + "|" + datum.datum_id);
    await click(sketch.getByRole("button", { name: "添加圆", exact: true }));
    await sketch.getByLabel("圆 1 半径", { exact: true }).fill(".3");
    for (const axis of ["X", "Y"]) await sketch.getByLabel(`圆 1 圆心 ${axis}`, { exact: true }).fill("0");
    await click(sketch.getByRole("button", { name: "圆 1", exact: true }));
    await sketch.getByLabel("选中实体的约束", { exact: true }).selectOption("fixed");
    await click(sketch.getByRole("button", { name: "约束选中实体", exact: true }));
    const preview = await ctx.solve(); expect(preview.report.status).toBe("fully_constrained");
    preview.report.plane_frame!.origin_mm.forEach((value, axis) => expect(Math.abs(value - [5, 4, 8][axis])).toBeLessThanOrEqual(1e-9));
    await click(sketch.getByRole("button", { name: "暂存草图修改", exact: true }));
    let project = await ctx.save(withDatum.current_version, ["create_sketch"]);
    const holeSketch = project.sketches.find((item) => item.name === "多截面端盖盲孔轮廓")!;
    const rimKey = source.boundaries.find((ref) => ref.point_mm[2] === 8 && Math.abs(ref.point_mm[1]) < 1e-9)!.source_keys![0];
    for (const key of [source.caps[1].source_keys![0], rimKey]) {
      const reference = project.geometry!.parts[0].topology_refs.find((ref) => ref.source_keys?.includes(key))!;
      await pickTop(page, project, reference);
      await click(page.locator(".viewport-panel").getByRole("button", { name: "标注选中的 B-rep 面、边或顶点", exact: true }));
      const annotation = page.getByRole("dialog", { name: "图纸公差与 GD&T", exact: true });
      await annotation.getByRole("combobox", { name: "标注类型", exact: true }).selectOption("linear");
      await annotation.getByRole("textbox", { name: "来源与条款", exact: true }).fill("本场景指定端盖与边界位置公差");
      await click(annotation.getByRole("button", { name: "暂存标注", exact: true }));
      await click(annotation.locator("footer").getByRole("button", { name: "完成", exact: true }));
      project = await ctx.save(project.current_version, ["add_drawing_annotation"]);
    }
    await click(page.getByRole("button", { name: "添加特征", exact: true }).first());
    await feature.getByLabel("特征类型").selectOption("cut");
    await feature.getByLabel("特征名称", { exact: true }).fill("多截面端盖盲孔");
    await feature.locator("label").filter({ hasText: "目标零件 / 创建独立零件" }).locator("select").selectOption("body:" + source.root.feature_id);
    await feature.getByLabel("轮廓来源", { exact: true }).selectOption(holeSketch.sketch_id);
    await feature.getByRole("spinbutton", { name: "拉伸/切除长度 mm", exact: true }).fill(".5");
    await feature.getByLabel("反向", { exact: true }).check();
    await click(feature.getByRole("button", { name: "暂存特征", exact: true }));
    const withHole = await ctx.save(project.current_version, ["create_feature"]); catalogue(withHole, count, ruled);
    await verifyDownload(ctx, withHole, "hole", "hole"); await ctx.pdf("hole.pdf");
    const changed = await resize(page, ctx, withHole, count, ruled, 10);
    await verifyDownload(ctx, changed, "resized", "hole");
    await page.reload(); expect(await ctx.read()).toEqual(changed);
    await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("resized.png") });
    const imported = await ctx.importJson(await ctx.json("resized.json"), "multi-loft-restore.json");
    expect(imported.id).not.toBe(ctx.projectId); expect(imported.current_version).toBe(1); catalogue(imported, count, ruled);
    await verifyDownload(ctx, imported, "json", "hole");
    const final = await resize(page, ctx, imported, count, ruled, 12);
    await verifyDownload(ctx, final, "json-edited", "hole"); await ctx.pdf("json-edited.pdf");
    await page.reload(); expect(await ctx.read()).toEqual(final);
    await page.locator(".viewport-panel").screenshot({ path: test.info().outputPath("json-edited.png") });
    const historical = await page.evaluate(async ({ id, version }) => {
      const headers = { "X-Session-Token": sessionStorage.getItem("structure-design-session") ?? "" };
      const project = await fetch(`/api/v1/projects/${id}/versions/${version}`, { headers });
      const step = await fetch(`/api/v1/projects/${id}/export/step?version=${version}`, { headers });
      return { project: await project.json(), projectStatus: project.status, bytes: [...new Uint8Array(await step.arrayBuffer())], status: step.status };
    }, { id: ctx.projectId, version: original.current_version });
    expect(historical.projectStatus).toBe(200); expect(parseProject(historical.project)).toEqual(original); expect(historical.status).toBe(200);
    expect(Buffer.from(historical.bytes)).toEqual(originalBytes);
    await writeFile(test.info().outputPath("preserved-original.step"), Buffer.from(historical.bytes));
  });
}

