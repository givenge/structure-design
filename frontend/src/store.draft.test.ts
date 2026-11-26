import { authorSketchArc } from "./sketchGeometry";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  request: vi.fn(), authStatus: vi.fn(), currentUser: vi.fn(), authenticate: vi.fn(), logout: vi.fn(),
}));
import { request, authStatus, currentUser, authenticate, logout, AuthenticationError, VersionConflictError } from "./api";
import { useDesign } from "./store";
import { projectFixture, sketchReportFixture } from "./schema.fixture";
import { projectionProject, projectionSketch } from "./sketchProjection.fixture";
import { curveProjectionProject, curveProjectionSketch } from "./sketchCurveProjection.fixture";
import { currentHistorySources, readDraft, stagedFeatureOrder, stagedFeatureSuppression, stagedRollbackPosition, writeDraft } from "./draftHistory";
import { parseProject, sketchSchema, type AuthUser, type Project } from "./schema";

const user: AuthUser = { id: "author-1", username: "designer", is_admin: false, created_at: "2026-11-02T00:00:00Z" };
const mockedRequest = vi.mocked(request);
let entries: Map<string, string>;
let local: { getItem: ReturnType<typeof vi.fn>; setItem: ReturnType<typeof vi.fn>; removeItem: ReturnType<typeof vi.fn> };
function summary(project = projectFixture(), role: "owner" | "editor" | "viewer" = "owner") {
  return { id: project.id, name: project.name, current_version: project.current_version, role };
}
function resetMemory(account: AuthUser | null = user) {
  useDesign.setState({ project: projectFixture(), projects: [summary()], versions: [], operations: [],
    user: account, authReady: true, setupRequired: false, busy: null, error: null, connected: true,
    selected: "shell", hidden: [], logs: [], chat: [], optimization: null,
    analysisRun: null, staticAnalysisRun: null, staticField: null,
    pendingChanges: [], pendingProjectId: null, pendingBaseVersion: null, pendingIdempotencyKey: null,
    draftUserId: null, draftStorageRevision: null, draftUndoStack: [], draftRedoStack: [],
    draftNotice: null, draftPersistenceError: null, undoStack: [], redoStack: [],
    activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null,
    taskCancelRequested: false, taskPauseRequested: false });
}
function serve(project = projectFixture(), role: "owner" | "editor" | "viewer" = "owner") {
  mockedRequest.mockImplementation(async (path) => {
    if (path === `/projects/${project.id}`) return project;
    if (path === "/projects") return [summary(project, role)];
    if (path.endsWith("/versions")) return [{ version: project.current_version, created_at: project.created_at, message: "保存" }];
    if (path.endsWith("/operations") || path.endsWith("/tasks") || path.endsWith("/analyses/dynamics") || path.endsWith("/analyses/static")) return [];
    if (path.endsWith("/tools")) return { project, result: {} };
    throw new Error(`Unexpected ${path}`);
  });
}
function nextVersion(): Project {
  const project = projectFixture();
  project.current_version = 2;
  project.geometry!.design_version = 2;
  project.checks.forEach((check) => { check.design_version = 2; });
  return project;
}
async function stage(text = "保留安装间隙") {
  return useDesign.getState().tool("update_design_brief", { request_text: text }, "修改需求");
}

it("persists named parameter commands through draft undo redo and reload", async () => {
  const arguments_ = { parameters: [{ name: "width", expression: "100 mm", unit: "mm" }], bindings: [
    { target: "feature", target_id: "shell", field: "width", expression: "width" },
  ] };
  await useDesign.getState().tool("set_named_parameters", arguments_, "修改命名参数");
  expect(stored()?.changes[0].arguments).toEqual(arguments_);
  useDesign.getState().undoDraft();
  expect(useDesign.getState().pendingChanges).toHaveLength(0);
  useDesign.getState().redoDraft();
  expect(useDesign.getState().pendingChanges[0].arguments).toEqual(arguments_);
  resetMemory();
  await useDesign.getState().load(projectFixture().id);
  expect(useDesign.getState().pendingChanges[0].tool).toBe("set_named_parameters");
});
function stored() { return readDraft(user.id, projectFixture().id); }

beforeEach(() => {
  vi.resetAllMocks();
  entries = new Map();
  local = { getItem: vi.fn((key: string) => entries.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => { entries.set(key, value); }),
    removeItem: vi.fn((key: string) => { entries.delete(key); }) };
  vi.stubGlobal("localStorage", local);
  vi.stubGlobal("window", { confirm: vi.fn(() => true) });
  resetMemory();
  serve();
});
afterEach(() => vi.unstubAllGlobals());

describe("persistent staged command history", () => {
  it.each([null, "shell"])("persists rollback %s through undo, redo, reload and one CAS save", async (before_feature_id) => {
    const project = projectFixture(); useDesign.setState({ project }); serve(project);
    const arguments_ = { before_feature_id };
    expect(await useDesign.getState().tool("set_rollback_position", arguments_, "调整回滚位置")).toMatchObject({ pending: true });
    expect(stagedRollbackPosition(project, useDesign.getState().pendingChanges)).toBe(before_feature_id);
    expect(useDesign.getState().project?.rollback_before_feature_id).toBeNull();
    useDesign.getState().undoDraft(); expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(project.id);
    expect(stored()?.changes[0].arguments).toEqual(arguments_);
    const saved = structuredClone(project); Object.assign(saved, { current_version: 2, rollback_before_feature_id: before_feature_id, geometry: null, checks: [] });
    serve(saved); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "set_rollback_position", arguments: arguments_ }] } });
    expect(useDesign.getState().project?.rollback_before_feature_id).toBe(before_feature_id); expect(stored()).toBeNull();
  });
  it("limits new geometry sources to both saved and staged active history", () => {
    const project = projectionProject();
    project.features.push({ ...project.features[0], feature_id: "tail", depends_on: ["root"], parameters: { sketch_id: "target", length: 1 } });
    project.sketches.push(projectionSketch());
    const change = (before_feature_id: string | null) => ({ tool: "set_rollback_position", arguments: { before_feature_id }, label: "回滚" });
    const staged = currentHistorySources(project, [change("tail")]);
    expect(staged.features.map((feature) => feature.feature_id)).toEqual(["root"]);
    expect(staged.sketches.map((sketch) => sketch.sketch_id)).toEqual(["source"]);
    project.rollback_before_feature_id = "tail";
    expect(currentHistorySources(project, [change(null)]).features.map((feature) => feature.feature_id)).toEqual(["root"]);
    expect(currentHistorySources(project, [change(null)]).sketches.map((sketch) => sketch.sketch_id)).toEqual(["source"]);
    expect(currentHistorySources(project, [change("root")]).instances).toEqual([]);
    expect(stagedRollbackPosition(project, [change("root"), change(null)])).toBeNull();
  });
  it("persists feature order through undo, redo, reload and one CAS save", async () => {
    const project = projectFixture();
    project.geometry = null; project.checks = [];
    project.features.push(...["detail-a", "detail-b"].map((feature_id) => ({ ...project.features[0], feature_id,
      name: feature_id, type: "rib", parameters: { x: 1, y: 1, height: 1, thickness: 1, length: 1, direction: "x" }, depends_on: ["shell"] })));
    useDesign.setState({ project }); serve(project);
    const ids = project.features.map((feature) => feature.feature_id);
    [ids[ids.length - 2], ids[ids.length - 1]] = [ids[ids.length - 1], ids[ids.length - 2]];
    const arguments_ = { feature_ids: ids };
    await useDesign.getState().tool("set_feature_order", arguments_, "调整特征顺序");
    expect(stagedFeatureOrder(project.features, useDesign.getState().pendingChanges).map((feature) => feature.feature_id)).toEqual(ids);
    expect(useDesign.getState().project?.features).toEqual(project.features);
    useDesign.getState().undoDraft();
    expect(stagedFeatureOrder(project.features, useDesign.getState().pendingChanges)).toEqual(project.features);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(project.id);
    expect(stored()?.changes[0].arguments).toEqual(arguments_);
    const saved = structuredClone(project); saved.current_version = 2;
    saved.features = stagedFeatureOrder(saved.features, useDesign.getState().pendingChanges);
    serve(saved); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "set_feature_order", arguments: arguments_ }] } });
    expect(useDesign.getState().project?.features.map((feature) => feature.feature_id)).toEqual(ids);
    expect(stored()).toBeNull();
  });
  it("ignores invalid order drafts and uses the latest complete order", () => {
    const features = [{ feature_id: "root" }, { feature_id: "hole" }], ids = features.map((feature) => feature.feature_id);
    const change = (feature_ids: string[]) => ({ tool: "set_feature_order", arguments: { feature_ids }, label: "顺序" });
    for (const invalid of [[], [...ids, "missing"], ids.map(() => ids[0]), [...ids.slice(1), "missing"]])
      expect(stagedFeatureOrder(features, [change(invalid)])).toBe(features);
    expect(stagedFeatureOrder(features, [change([...ids].reverse()), change(ids)]).map((feature) => feature.feature_id)).toEqual(ids);
  });
  it.each([true, false])("persists feature suppression %s through undo, redo, reload and one CAS save", async (suppressed) => {
    const project = projectFixture();
    project.geometry = null; project.checks = [];
    Object.assign(project.features[0], { suppressed: !suppressed, status: !suppressed ? "suppressed" : "valid" });
    useDesign.setState({ project }); serve(project);
    const arguments_ = { feature_id: "shell", suppressed };
    expect(await useDesign.getState().tool("set_feature_suppression", arguments_, "修改抑制状态")).toMatchObject({ pending: true });
    expect(useDesign.getState().project?.features[0].suppressed).toBe(!suppressed);
    expect(stagedFeatureSuppression(project.features[0], useDesign.getState().pendingChanges)).toBe(suppressed);
    expect(stored()?.changes[0].arguments).toEqual(arguments_);
    useDesign.getState().undoDraft();
    expect(stagedFeatureSuppression(project.features[0], useDesign.getState().pendingChanges)).toBe(!suppressed);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(project.id);
    expect(stagedFeatureSuppression(project.features[0], useDesign.getState().pendingChanges)).toBe(suppressed);
    const saved = structuredClone(project); saved.current_version = 2;
    Object.assign(saved.features[0], { suppressed, status: suppressed ? "suppressed" : "valid" });
    serve(saved); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "set_feature_suppression", arguments: arguments_ }] } });
    expect(useDesign.getState().project?.features[0].suppressed).toBe(suppressed);
    expect(stored()).toBeNull();
  });
  it("uses the last suppression command for the selected feature", async () => {
    const feature = projectFixture().features[0];
    for (const [feature_id, suppressed] of [["shell", true], ["shell", false], ["other", true]] as const)
      await useDesign.getState().tool("set_feature_suppression", { feature_id, suppressed });
    expect(stagedFeatureSuppression(feature, useDesign.getState().pendingChanges)).toBe(false);
    useDesign.getState().undoDraft(); useDesign.getState().undoDraft();
    expect(stagedFeatureSuppression(feature, useDesign.getState().pendingChanges)).toBe(true);
  });
  it.each(["circle", "arc"] as const)("preserves model %s parameters and audit through staging, undo/redo, reload and CAS", async (kind) => {
    const project = curveProjectionProject(kind), sketch = curveProjectionSketch(kind), expected = structuredClone(sketch);
    useDesign.setState({ project }); serve(project);
    await useDesign.getState().tool("create_sketch", { sketch }, "曲线投影");
    sketch.constraints[0].projection_source!.design_version = 99;
    if (sketch.entities[0].type === "circle") sketch.entities[0].radius = 99;
    if (sketch.entities[0].type === "arc") sketch.entities[0].support_circle.radius_mm = 99;
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    useDesign.getState().undoDraft(); expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(project.id);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    const saved = structuredClone(project); saved.current_version = 2; saved.geometry!.design_version = 2;
    saved.geometry!.parts.forEach((part) => part.topology_refs.forEach((reference) => { reference.design_version = 2; }));
    saved.checks.forEach((check) => { check.design_version = 2; }); saved.sketches.push(expected);
    saved.geometry!.sketch_reports.push(sketchReportFixture(expected));
    serve(parseProject(saved)); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "create_sketch", arguments: { sketch: expected } }] } });
    expect(stored()).toBeNull(); resetMemory(); await useDesign.getState().load(project.id);
    expect(useDesign.getState().project?.sketches.at(-1)).toEqual(expected);
  });
  it.each(["circle", "arc"] as const)("retains complete %s model projection when CAS rejects", async (kind) => {
    const project = curveProjectionProject(kind), sketch = curveProjectionSketch(kind);
    useDesign.setState({ project }); serve(project);
    await useDesign.getState().tool("create_sketch", { sketch }, "曲线投影");
    mockedRequest.mockRejectedValueOnce(new VersionConflictError("版本已更新"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(sketch);
    expect(stored()?.changes[0].arguments.sketch).toEqual(sketch);
  });
  it("preserves model projection audit through staging, undo/redo, reload and one CAS save", async () => {
    const project = projectionProject(), sketch = projectionSketch(), expected = structuredClone(sketch);
    useDesign.setState({ project }); serve(project);
    await useDesign.getState().tool("create_sketch", { sketch }, "模型投影");
    sketch.constraints[0].projection_source!.endpoint_source_keys.reverse();
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    useDesign.getState().undoDraft(); expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(project.id);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    const saved = structuredClone(project); saved.current_version = 2; saved.geometry!.design_version = 2;
    saved.geometry!.parts.forEach((part) => part.topology_refs.forEach((reference) => { reference.design_version = 2; }));
    saved.checks.forEach((check) => { check.design_version = 2; }); saved.sketches.push(expected);
    saved.geometry!.sketch_reports.push({ sketch_id: expected.sketch_id, plane: expected.plane, origin: expected.origin, plane_frame: null,
      datum_definition_id: expected.datum_definition_id, datum_id: expected.datum_id, status: "underconstrained", degrees_of_freedom: 4,
      redundant_constraints: 0, entity_count: 2, constraint_count: 1, wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] });
    serve(parseProject(saved)); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "create_sketch", arguments: { sketch: expected } }] } });
    expect(stored()).toBeNull(); resetMemory(); await useDesign.getState().load(project.id);
    expect(useDesign.getState().project?.sketches.at(-1)?.constraints[0].projection_source).toEqual(expected.constraints[0].projection_source);
  });
  it("keeps the complete model projection draft when CAS rejects the save", async () => {
    const project = projectionProject(), sketch = projectionSketch();
    useDesign.setState({ project }); serve(project);
    await useDesign.getState().tool("create_sketch", { sketch }, "模型投影");
    mockedRequest.mockRejectedValueOnce(new VersionConflictError("其他操作已更新版本"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(sketch);
    expect(stored()?.changes[0].arguments.sketch).toEqual(sketch);
  });
  it("symmetry preserves three ordered roles and same-curve parameters through immutable draft history and one CAS save", async () => {
    const sketch = sketchSchema.parse({ sketch_id: "symmetry", name: "两锚点对称", plane: "XY", origin: [0, 0, 0],
      entities: [
        { entity_id: "center", type: "point", position: [5, 4], construction: true },
        { entity_id: "curve", type: "line", start: [1, 2], end: [9, 6], construction: true },
      ], constraints: [{ constraint_id: "sym", driving: true, kind: "symmetry", entity_ids: ["curve", "curve", "center"], value: null, positions: [0.25, 0.75] }],
      created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z" });
    const expected = structuredClone(sketch);
    await useDesign.getState().tool("create_sketch", { sketch }, "两锚点对称");
    sketch.constraints[0].positions![0] = 0.1; sketch.constraints[0].entity_ids[2] = "curve";
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    useDesign.getState().undoDraft(); expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    const saved = nextVersion(); saved.sketches = [expected];
    saved.geometry!.sketch_reports = [{ sketch_id: "symmetry", plane: "XY", origin: [0, 0, 0], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "underconstrained", degrees_of_freedom: 4,
      redundant_constraints: 0, entity_count: 2, constraint_count: 1, wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] }];
    serve(parseProject(saved)); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "create_sketch", arguments: { sketch: expected } }] } });
    expect(stored()).toBeNull(); resetMemory(); await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().project?.sketches).toEqual([expected]);
  });
  it("signed axes retain ordered anchors and zero values through draft history and one CAS save", async () => {
    const sketch = sketchSchema.parse({ sketch_id: "axis", name: "轴向距离", plane: "XY", origin: [0, 0, 0],
      entities: [
        { entity_id: "point", type: "point", position: [2, 3], construction: true },
        { entity_id: "line", type: "line", start: [0, 3], end: [8, 3], construction: true },
      ], constraints: [
        { constraint_id: "x", driving: true, kind: "horizontal_distance", entity_ids: ["line", "point"], value: -6, positions: [1, 0.4] },
        { constraint_id: "y", driving: true, kind: "vertical_distance", entity_ids: ["point", "line"], value: 0, positions: [0.6, 0] },
      ], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z" });
    const expected = structuredClone(sketch);
    await useDesign.getState().tool("create_sketch", { sketch }, "轴向距离");
    sketch.constraints[0].positions![0] = 0; sketch.constraints[1].value = 99;
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    useDesign.getState().undoDraft(); expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft(); resetMemory(); await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expected);
    const saved = nextVersion(); saved.sketches = [expected];
    saved.geometry!.sketch_reports = [{ sketch_id: "axis", plane: "XY", origin: [0, 0, 0], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "underconstrained", degrees_of_freedom: 4,
      redundant_constraints: 0, entity_count: 2, constraint_count: 2, wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] }];
    serve(parseProject(saved)); expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "create_sketch", arguments: { sketch: expected } }] } });
    expect(stored()).toBeNull(); resetMemory(); await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().project?.sketches).toEqual([expected]);
  });
  it("circular constraints survive immutable staging, undo/redo, reload and one versioned save", async () => {
    const sketch = sketchSchema.parse({ sketch_id: "circular", name: "同心和直径", plane: "XY", origin: [0, 0, 0],
      entities: [
        { entity_id: "ref", type: "circle", center: [10, 8], radius: 2, construction: true },
        { entity_id: "target", type: "circle", center: [10, 8], radius: 5, construction: true },
      ], constraints: [
        { constraint_id: "anchor", driving: true, kind: "fixed", entity_ids: ["ref"], value: null, positions: null },
        { constraint_id: "centers", driving: true, kind: "concentric", entity_ids: ["target", "ref"], value: null, positions: null },
        { constraint_id: "size", driving: true, kind: "diameter", entity_ids: ["target"], value: 10, positions: null },
      ], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z" });
    const expectedSketch = structuredClone(sketch);
    await useDesign.getState().tool("create_sketch", { sketch }, "同心和直径");
    if (sketch.entities[1].type === "circle") sketch.entities[1].radius = 99;
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expectedSketch);
    useDesign.getState().undoDraft();
    expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft();
    resetMemory(); await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expectedSketch);
    const savedProject = nextVersion(); savedProject.sketches = [expectedSketch];
    savedProject.geometry!.sketch_reports = [{ sketch_id: "circular", plane: "XY", origin: [0, 0, 0], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "fully_constrained", degrees_of_freedom: 0,
      redundant_constraints: 0, entity_count: 2, constraint_count: 3, wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] }];
    serve(parseProject(savedProject));
    expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "create_sketch", arguments: { sketch: expectedSketch } }] } });
    expect(useDesign.getState().project?.current_version).toBe(2);
    expect(stored()).toBeNull();
    resetMemory(); await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().project?.sketches).toEqual([expectedSketch]);
  });
  it("recovers point and tangent edits through undo, redo, reload and versioned save", async () => {
    const sketch = sketchSchema.parse({ sketch_id: "profile", name: "相切轮廓", plane: "XY", origin: [0, 0, 0],
      entities: [
        { entity_id: "anchor", type: "point", position: [0, 5], construction: true },
        { entity_id: "line", type: "line", start: [0, 5], end: [20, 5], construction: false },
        authorSketchArc({ entity_id: "arc", type: "arc", start: [20, 5], through: [25, 0], end: [20, -5], construction: false }),
      ], constraints: [
        { constraint_id: "anchor_fixed", driving: true, kind: "fixed", entity_ids: ["anchor"], value: null, positions: null },
        { constraint_id: "g1", driving: true, kind: "tangent", entity_ids: ["line", "arc"], value: null, positions: null },
      ], created_at: "2026-11-04T00:00:00Z", modified_at: "2026-11-04T00:00:00Z" });
    const expectedSketch = structuredClone(sketch);
    await useDesign.getState().tool("create_sketch", { sketch }, "参考点和端点相切");
    if (sketch.entities[0].type === "point") sketch.entities[0].position[0] = 99;
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expectedSketch);
    useDesign.getState().undoDraft();
    expect(useDesign.getState().pendingChanges).toEqual([]);
    useDesign.getState().redoDraft();
    resetMemory();
    await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges[0].arguments.sketch).toEqual(expectedSketch);
    const savedProject = nextVersion();
    savedProject.sketches = [expectedSketch];
    savedProject.geometry!.sketch_reports = [{ sketch_id: "profile", plane: "XY", origin: [0, 0, 0], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "underconstrained", degrees_of_freedom: 6,
      redundant_constraints: 0, entity_count: 3, constraint_count: 2, wire_count: 1, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] }];
    const saved = parseProject(savedProject);
    serve(saved);
    expect(await useDesign.getState().savePendingChanges()).toBe(true);
    const [, init] = mockedRequest.mock.calls.find(([path, init]) => path.endsWith("/tools") && init?.method === "POST")!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ tool: "apply_design_changes", expected_version: 1,
      arguments: { changes: [{ tool: "create_sketch", arguments: { sketch: expectedSketch } }] } });
    expect(useDesign.getState().project?.sketches).toEqual([expectedSketch]);
    expect(useDesign.getState().project?.current_version).toBe(2);
    expect(stored()).toBeNull();
    resetMemory();
    await useDesign.getState().load(saved.id);
    expect(useDesign.getState().project?.sketches[0]).toEqual(expectedSketch);
  });
  it("undoes a batch as one command, redoes it and drops the old redo branch", async () => {
    const originalProject = useDesign.getState().project;
    await stage();
    const firstKey = useDesign.getState().pendingIdempotencyKey;
    const args = { changes: [
      { tool: "update_feature_parameters", arguments: { feature_id: "shell", parameters: { wall_thickness: 2.4 } } },
      { tool: "delete_sketch", arguments: { sketch_id: "profile" } },
    ] };
    await useDesign.getState().tool("apply_design_changes", args, "调整结构");
    args.changes[0].arguments.parameters!.wall_thickness = 99;
    expect(useDesign.getState().pendingChanges[1].arguments.parameters).toEqual({ wall_thickness: 2.4 });
    expect(useDesign.getState().pendingIdempotencyKey).not.toBe(firstKey);
    expect(useDesign.getState().draftUndoStack).toHaveLength(2);
    useDesign.getState().undoDraft();
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    useDesign.getState().redoDraft();
    expect(useDesign.getState().pendingChanges).toHaveLength(3);
    useDesign.getState().undoDraft();
    await stage("分支修改");
    expect(useDesign.getState().draftRedoStack).toEqual([]);
    expect(useDesign.getState().project).toBe(originalProject);
    expect(useDesign.getState().undoStack).toEqual([]);
    expect(mockedRequest).not.toHaveBeenCalled();
    expect(stored()?.changes).toEqual(useDesign.getState().pendingChanges);
  });

  it.each(["load", "init", "authenticate"] as const)("recovers the draft and command history through %s after losing memory", async (entry) => {
    await stage();
    await stage("第二次修改");
    useDesign.getState().undoDraft();
    const saved = stored();
    resetMemory(entry === "load" ? user : null);
    if (entry === "load") await useDesign.getState().load(projectFixture().id);
    if (entry === "init") {
      vi.mocked(authStatus).mockResolvedValue({ setup_required: false });
      vi.mocked(currentUser).mockResolvedValue(user);
      await useDesign.getState().init();
    }
    if (entry === "authenticate") {
      vi.mocked(authenticate).mockResolvedValue(user);
      await useDesign.getState().authenticate(user.username, "test-password");
    }
    expect(useDesign.getState()).toMatchObject({ pendingChanges: saved!.changes,
      pendingBaseVersion: 1, pendingIdempotencyKey: saved!.retryKey,
      draftUndoStack: saved!.undo, draftRedoStack: saved!.redo, draftStorageRevision: saved!.revision });
    expect(useDesign.getState().draftNotice).toContain("已恢复本机草稿");
    expect(mockedRequest.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
    useDesign.getState().redoDraft();
    expect(useDesign.getState().pendingChanges).toHaveLength(2);
  });

  it("preserves a redo-only draft across reload and deletes it on explicit discard", async () => {
    await stage();
    useDesign.getState().undoDraft();
    expect(useDesign.getState().pendingChanges).toEqual([]);
    expect(useDesign.getState().unloadProject()).toBe(false);
    resetMemory();
    await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().draftRedoStack).toHaveLength(1);
    await useDesign.getState().discardPendingChanges();
    expect(stored()).toBeNull();
    expect(useDesign.getState()).toMatchObject({ pendingProjectId: null, draftUndoStack: [], draftRedoStack: [] });
    expect(useDesign.getState().unloadProject()).toBe(true);
  });

  it("recovers stale drafts without rebasing or submitting them", async () => {
    await stage();
    useDesign.getState().undoDraft();
    resetMemory();
    serve(nextVersion());
    await useDesign.getState().load(projectFixture().id);
    const saved = stored();
    useDesign.getState().redoDraft();
    await stage("错误的新版本修改");
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(useDesign.getState().pendingBaseVersion).toBe(1);
    expect(useDesign.getState().draftNotice).toContain("当前为 v2");
    expect(useDesign.getState().draftRedoStack).toHaveLength(1);
    expect(stored()).toEqual(saved);
    expect(mockedRequest.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("retains the retry key and draft on CAD failure, then clears both after a successful save", async () => {
    await stage();
    const saved = stored();
    mockedRequest.mockRejectedValue(new Error("几何失败"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    for (const [, init] of mockedRequest.mock.calls) {
      expect(JSON.parse(String(init?.body)).arguments.idempotency_key).toBe(saved!.retryKey);
    }
    expect(stored()).toEqual(saved);
    serve(nextVersion());
    expect(await useDesign.getState().savePendingChanges()).toBe(true);
    expect(useDesign.getState()).toMatchObject({ pendingChanges: [], draftUndoStack: [], draftRedoStack: [], pendingProjectId: null });
    expect(useDesign.getState().undoStack).toEqual([1]);
    expect(stored()).toBeNull();
  });

  it("keeps the original disk base on CAS conflict and blocks every subsequent draft mutation", async () => {
    await stage();
    const saved = stored();
    const latest = nextVersion();
    serve(latest);
    const read = mockedRequest.getMockImplementation()!;
    mockedRequest.mockImplementation((path, init) => path.endsWith("/tools")
      ? Promise.reject(new VersionConflictError("版本冲突")) : read(path, init));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    useDesign.getState().undoDraft();
    await stage("不能重定位");
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(stored()).toEqual(saved);
    expect(useDesign.getState().pendingBaseVersion).toBe(1);
    expect(useDesign.getState().project?.current_version).toBe(2);
    expect(mockedRequest.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
  });

  it("only recovers the authenticated account's project draft after server edit permission is known", async () => {
    await stage();
    const saved = stored();
    resetMemory({ ...user, id: "author-2" });
    await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges).toEqual([]);
    resetMemory();
    const otherProject = projectFixture();
    otherProject.id = "another-project";
    serve(otherProject);
    await useDesign.getState().load(otherProject.id);
    expect(useDesign.getState().pendingChanges).toEqual([]);
    resetMemory();
    serve(projectFixture(), "viewer");
    await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges).toEqual([]);
    await stage();
    expect(useDesign.getState().error).toContain("查看权限");
    expect(stored()).toEqual(saved);
  });

  it("preserves the memory draft when edit permission is revoked and allows editing after permission returns", async () => {
    await stage();
    const saved = stored();
    serve(projectFixture(), "viewer");
    await useDesign.getState().refreshProjects();
    expect(useDesign.getState().pendingChanges).toEqual(saved!.changes);
    useDesign.getState().undoDraft();
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(useDesign.getState().pendingChanges).toEqual(saved!.changes);
    expect(useDesign.getState().draftNotice).toContain("编辑权限已变化");
    expect(stored()).toEqual(saved);
    serve();
    await useDesign.getState().refreshProjects();
    useDesign.getState().undoDraft();
    expect(useDesign.getState().pendingChanges).toEqual([]);
  });

  it("blocks command history after account change or a running task", async () => {
    await stage();
    const saved = stored();
    useDesign.setState({ user: { ...user, id: "author-2" } });
    useDesign.getState().undoDraft();
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    useDesign.setState({ user, activeTaskId: "task-1", taskStatus: "running" });
    useDesign.getState().undoDraft();
    await stage();
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    expect(stored()).toEqual(saved);
    expect(mockedRequest).not.toHaveBeenCalled();
  });

  it("preserves recoverable disk data on session expiry and prevents unauthenticated edits", async () => {
    await stage();
    const saved = stored();
    mockedRequest.mockRejectedValue(new AuthenticationError("会话已失效"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    expect(useDesign.getState()).toMatchObject({ user: null, project: null, pendingChanges: saved!.changes });
    expect(stored()).toEqual(saved);
    useDesign.setState({ project: projectFixture() });
    await stage();
    expect(useDesign.getState().pendingChanges).toEqual(saved!.changes);
  });

  it("keeps memory-only work on session expiry and recovers it when the same account signs in", async () => {
    local.setItem.mockImplementation(() => { throw new Error("quota"); });
    await stage();
    const changes = useDesign.getState().pendingChanges;
    mockedRequest.mockRejectedValue(new AuthenticationError("会话已失效"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    serve();
    vi.mocked(authenticate).mockResolvedValue(user);
    await useDesign.getState().authenticate(user.username, "test-password");
    expect(useDesign.getState().pendingChanges).toBe(changes);
    expect(useDesign.getState().draftPersistenceError).toContain("仅保留在内存");
  });

  it("keeps the only memory draft when a different-account login is cancelled, then resumes with its owner", async () => {
    local.setItem.mockImplementation(() => { throw new Error("quota"); });
    await stage();
    const draft = useDesign.getState().pendingChanges, retryKey = useDesign.getState().pendingIdempotencyKey;
    mockedRequest.mockRejectedValue(new AuthenticationError("会话已失效"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    vi.mocked(window.confirm).mockReturnValue(false);
    vi.mocked(authenticate).mockResolvedValue({ ...user, id: "author-2", username: "another" });
    await useDesign.getState().authenticate("another", "test-password");
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("切换账户将放弃修改"));
    expect(logout).toHaveBeenCalledOnce();
    expect(useDesign.getState()).toMatchObject({ user: null, project: null,
      pendingIdempotencyKey: retryKey, draftUserId: user.id });
    expect(useDesign.getState().pendingChanges).toBe(draft);
    expect(useDesign.getState().draftPersistenceError).toContain("仅保留在内存");
    expect(useDesign.getState().error).toContain("切换账户已取消");
    serve();
    vi.mocked(authenticate).mockResolvedValue(user);
    await useDesign.getState().authenticate(user.username, "test-password");
    expect(useDesign.getState().user).toEqual(user);
    expect(useDesign.getState().pendingChanges).toBe(draft);
    expect(window.confirm).toHaveBeenCalledOnce();
  });

  it("only drops the memory draft after explicit consent to switch accounts", async () => {
    local.setItem.mockImplementation(() => { throw new Error("quota"); });
    await stage();
    mockedRequest.mockRejectedValue(new AuthenticationError("会话已失效"));
    expect(await useDesign.getState().savePendingChanges()).toBe(false);
    const other = { ...user, id: "author-2", username: "another" };
    vi.mocked(authenticate).mockResolvedValue(other);
    mockedRequest.mockResolvedValue([]);
    await useDesign.getState().authenticate("another", "test-password");
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining("切换账户将放弃修改"));
    expect(useDesign.getState()).toMatchObject({ user: other, pendingProjectId: null,
      pendingChanges: [], draftUndoStack: [], draftRedoStack: [] });
    expect(logout).not.toHaveBeenCalled();
  });

  it("also protects a memory draft when init detects a different session account", async () => {
    local.setItem.mockImplementation(() => { throw new Error("quota"); });
    await stage();
    const draft = useDesign.getState().pendingChanges;
    vi.mocked(authStatus).mockResolvedValue({ setup_required: false });
    vi.mocked(currentUser).mockResolvedValue({ ...user, id: "author-2" });
    vi.mocked(window.confirm).mockReturnValue(false);
    await useDesign.getState().init();
    expect(logout).toHaveBeenCalledOnce();
    expect(useDesign.getState()).toMatchObject({ user: null, project: null, draftUserId: user.id });
    expect(useDesign.getState().pendingChanges).toBe(draft);
    expect(useDesign.getState().error).toContain("切换账户已取消");
  });

  it("does not clear an account-bound draft while processing a late permission refresh", async () => {
    local.setItem.mockImplementation(() => { throw new Error("quota"); });
    await stage();
    const draft = useDesign.getState().pendingChanges;
    useDesign.setState({ user: null });
    await useDesign.getState().refreshProjects();
    expect(useDesign.getState().pendingChanges).toBe(draft);
    expect(useDesign.getState().draftNotice).toContain("请使用原账户重新登录");
  });

  it("requires explicit discard to log out, including after undoing every command", async () => {
    await stage();
    useDesign.getState().undoDraft();
    vi.mocked(window.confirm).mockReturnValue(false);
    await useDesign.getState().logout();
    expect(logout).not.toHaveBeenCalled();
    expect(stored()).not.toBeNull();
    vi.mocked(window.confirm).mockReturnValue(true);
    await useDesign.getState().logout();
    expect(logout).toHaveBeenCalledOnce();
    expect(stored()).toBeNull();
    expect(useDesign.getState()).toMatchObject({ user: null, pendingProjectId: null, draftUndoStack: [], draftRedoStack: [] });
  });

  it("retains in-memory commands if local storage is full and recovers persistence on the next edit", async () => {
    local.setItem.mockImplementationOnce(() => { throw new Error("quota details"); });
    await stage();
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    expect(useDesign.getState().draftPersistenceError).toContain("仅保留在内存");
    expect(useDesign.getState().draftPersistenceError).not.toContain("quota details");
    await stage("第二次修改");
    expect(stored()?.changes).toHaveLength(2);
    expect(useDesign.getState().draftPersistenceError).toBeNull();
  });

  it.each(["bad-json", "unknown-tool", "wrong-account", "oversized"])("rejects %s storage without overwriting it or losing new memory edits", async (failure) => {
    await stage();
    const key = [...entries.keys()][0];
    const record = JSON.parse(entries.get(key)!);
    let raw: string;
    if (failure === "bad-json") raw = '{"private draft fragment"';
    else if (failure === "oversized") raw = " ".repeat(2_000_001);
    else {
      if (failure === "unknown-tool") record.changes[0].tool = "run_arbitrary_code";
      else record.userId = "another-account";
      raw = JSON.stringify(record);
    }
    entries.set(key, raw);
    resetMemory();
    await useDesign.getState().load(projectFixture().id);
    expect(useDesign.getState().pendingChanges).toEqual([]);
    expect(useDesign.getState().draftPersistenceError).toBeTruthy();
    expect(useDesign.getState().draftPersistenceError).not.toContain("private draft fragment");
    await stage("新的内存草稿");
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    expect(entries.get(key)).toBe(raw);
    expect(useDesign.getState().draftPersistenceError).toBeTruthy();
  });

  it("does not overwrite or delete a later draft written by another window", async () => {
    await stage();
    const original = stored()!;
    writeDraft({ ...original, changes: [{ tool: "update_design_brief", arguments: { request_text: "另一窗口" }, label: "改需求" }] }, original.revision);
    const other = stored();
    await stage("当前窗口");
    expect(useDesign.getState().pendingChanges).toHaveLength(2);
    expect(useDesign.getState().draftPersistenceError).toContain("另一窗口");
    expect(stored()).toEqual(other);
    await useDesign.getState().discardPendingChanges();
    expect(useDesign.getState().pendingProjectId).toBeNull();
    expect(useDesign.getState().draftPersistenceError).toContain("另一窗口");
    expect(stored()).toEqual(other);
  });

  it("rejects malformed or unsupported commands before changing draft history", async () => {
    await stage();
    const saved = stored();
    for (const change of [null, { tool: "unknown", arguments: {} }, { tool: "delete_sketch", arguments: [] }]) {
      await useDesign.getState().tool("apply_design_changes", { changes: [change] });
      expect(useDesign.getState().error).toContain("格式无效");
    }
    expect(useDesign.getState().draftUndoStack).toHaveLength(1);
    expect(stored()).toEqual(saved);
  });
});
