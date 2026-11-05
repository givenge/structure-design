import { beforeEach, describe, expect, it, vi } from "vitest";
vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  request: vi.fn(),
  download: vi.fn(),
  importJson: vi.fn(),
}));
import { request, importJson, VersionConflictError } from "./api";
import { useDesign } from "./store";
import { projectFixture } from "./schema.fixture";
import type { Project } from "./schema";
const mockedRequest = vi.mocked(request);
const mockedImportJson = vi.mocked(importJson);
function version(version: number, wall: number): Project {
  const p = projectFixture();
  p.current_version = version;
  p.geometry!.design_version = version;
  p.checks = p.checks.map((c) => ({ ...c, design_version: version }));
  p.features[0].parameters.wall_thickness = wall;
  return p;
}
function blankProject(): Project {
  const p = projectFixture();
  p.template_id = "blank";
  p.design_brief = { request_text: "固定传感器", extracted_requirements: [], clarification_questions: ["材料是什么？"], assumptions: [] };
  p.features = [];
  p.geometry = null;
  p.checks = [];
  p.spec.product_category = "mechanical_assembly";
  p.spec.process = "unspecified";
  p.spec.material = { name: "待确认", density_g_cm3: null, price_per_kg: null };
  return p;
}
function agentTask(project: Project, status: string, stage: string, result: unknown = null, pause = false, cancel = false) {
  return {
    id: "task-1", project_id: project.id, user_id: "user-1", kind: "agent", status, stage,
    source_version: project.current_version, payload: { message: "继续设计", attempt: 0 }, conversation: {}, result, error: null,
    cancel_requested: cancel, pause_requested: pause,
    created_at: "2026-10-20T00:00:00Z", updated_at: "2026-10-20T00:00:01Z",
  };
}
beforeEach(() => {
  vi.clearAllMocks();
  useDesign.setState({
    project: projectFixture(),
    projects: [],
    versions: [],
    operations: [],
    selected: "shell",
    hidden: [],
    busy: null,
    error: null,
    connected: true,
    user: null,
    authReady: false,
    logs: [],
    chat: [],
    optimization: null,
    undoStack: [],
    redoStack: [],
    pendingChanges: [],
    pendingProjectId: null,
    pendingBaseVersion: null,
    pendingIdempotencyKey: null,
    draftUserId: null,
    draftStorageRevision: null,
    draftUndoStack: [],
    draftRedoStack: [],
    draftNotice: null,
    draftPersistenceError: null,
  });
});
describe("transactional editor state", () => {
  it("opens a newly imported JSON project and refreshes its current revision", async () => {
    const imported = projectFixture();
    imported.id = "imported-project";
    imported.name = "导入项目";
    const file = new Blob(["{}"]);
    mockedImportJson.mockResolvedValue(imported);
    const summary = { id: imported.id, name: imported.name, current_version: 1, role: "owner" };
    mockedRequest.mockImplementation(async (path) => {
      if (path === "/projects") return [summary];
      if (path.endsWith("/versions")) return [{ version: 1, created_at: imported.created_at, message: "JSON 导入" }];
      if (path.endsWith("/operations") || path.endsWith("/tasks")
        || path.endsWith("/analyses/dynamics") || path.endsWith("/analyses/static")) return [];
      throw new Error(`Unexpected ${path}`);
    });
    useDesign.setState({ hidden: ["shell"], undoStack: [1], redoStack: [2], chat: [{ role: "user", text: "旧项目" }],
      activeTaskId: "old-task", activeTaskProjectId: "project-test", taskStatus: "paused", taskStage: "paused", taskPauseRequested: true });
    await useDesign.getState().importJson(file);
    expect(mockedImportJson).toHaveBeenCalledWith(file);
    expect(useDesign.getState().project).toEqual(imported);
    expect(useDesign.getState().projects).toEqual([summary]);
    expect(useDesign.getState().versions[0].version).toBe(1);
    expect(useDesign.getState()).toMatchObject({ busy: null, error: null, hidden: [], undoStack: [], redoStack: [], chat: [],
      activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null, taskPauseRequested: false });
  });
  it("keeps the open project when JSON import fails", async () => {
    const previous = useDesign.getState().project;
    mockedImportJson.mockRejectedValue(new Error("JSON 导入失败：无效实体"));
    await useDesign.getState().importJson(new Blob(["{}"]));
    expect(useDesign.getState().project).toBe(previous);
    expect(useDesign.getState()).toMatchObject({ busy: null, error: "JSON 导入失败：无效实体" });
    expect(mockedRequest).not.toHaveBeenCalled();
  });
  it("keeps the open project when the imported response violates the current contract", async () => {
    const previous = useDesign.getState().project;
    const invalid = version(2, 2.4);
    invalid.geometry!.design_version = 1;
    mockedImportJson.mockResolvedValue(invalid);
    await useDesign.getState().importJson(new Blob(["{}"]));
    expect(useDesign.getState().project).toBe(previous);
    expect(useDesign.getState().error).toContain("几何结果与设计版本不同");
    expect(mockedRequest).not.toHaveBeenCalled();
  });
  it("keeps the open project and editor history if refreshing an imported project fails", async () => {
    const previous = useDesign.getState().project;
    mockedImportJson.mockResolvedValue({ ...projectFixture(), id: "imported-project" });
    mockedRequest.mockRejectedValue(new Error("项目列表加载失败"));
    useDesign.setState({ undoStack: [1], hidden: ["shell"] });
    await useDesign.getState().importJson(new Blob(["{}"]));
    expect(useDesign.getState().project).toBe(previous);
    expect(useDesign.getState()).toMatchObject({ busy: null, error: "项目列表加载失败", undoStack: [1], hidden: ["shell"] });
  });
  it("records approval for the downloaded PDF content hash and selected tolerance", async () => {
    const drawingSha256 = "a".repeat(64), stepSha256 = "b".repeat(64);
    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/approval")) return {
        created_at: "2026-10-21T00:00:00Z", actor: "engineer", design_version: 1,
        scope: "design_review", drawing_sha256: drawingSha256, step_sha256: stepSha256, tolerance_mm: 0.2,
      };
      return [];
    });
    await expect(useDesign.getState().approveDrawing(drawingSha256, 0.2)).resolves.toBe(true);
    const call = mockedRequest.mock.calls.find(([path]) => path.endsWith("/approval"));
    expect(call?.[1]).toMatchObject({ method: "POST" });
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      drawing_sha256: drawingSha256, tolerance_mm: 0.2, confirmed: true,
    });
  });
  it("stages an edit without advancing the saved version and keeps it after a failed save", async () => {
    mockedRequest.mockRejectedValue(new Error("几何失败：实体无效"));
    const staged = await useDesign.getState().tool("update_feature_parameters", {
      feature_id: "shell",
      parameters: { wall_thickness: 99 },
    });
    expect(staged).toMatchObject({ pending: true, count: 1 });
    expect(mockedRequest).not.toHaveBeenCalled();
    expect(useDesign.getState().project?.current_version).toBe(1);
    expect(
      useDesign.getState().project?.features[0].parameters.wall_thickness,
    ).toBe(2);
    expect(useDesign.getState().busy).toBeNull();
    expect(useDesign.getState().undoStack).toEqual([]);
    expect(useDesign.getState().error).toBeNull();
    await useDesign.getState().savePendingChanges();
    expect(useDesign.getState().error).toContain("实体无效");
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
  });
  it("stages sketch deletion and keeps the saved sketch, geometry and retry key when validation rejects it", async () => {
    const project = projectFixture();
    project.sketches = [{ sketch_id: "profile", name: "被引用轮廓", plane: "XY", origin: [0, 0, 0],
      datum_definition_id: null, datum_id: null,
      entities: [{ entity_id: "edge", type: "line", start: [0, 0], end: [10, 0], construction: false }],
      constraints: [], created_at: project.created_at, modified_at: project.created_at }];
    useDesign.setState({ project });
    mockedRequest.mockRejectedValue(new Error("草图仍被特征引用，不能删除"));

    await expect(useDesign.getState().tool("delete_sketch", { sketch_id: "profile" }, "删除草图"))
      .resolves.toMatchObject({ pending: true, count: 1 });
    expect(mockedRequest).not.toHaveBeenCalled();
    const draft = useDesign.getState().pendingChanges, retryKey = useDesign.getState().pendingIdempotencyKey;
    expect(draft).toEqual([{ tool: "delete_sketch", arguments: { sketch_id: "profile" }, label: "删除草图" }]);

    await expect(useDesign.getState().savePendingChanges()).resolves.toBe(false);
    expect(useDesign.getState().project).toBe(project);
    expect(useDesign.getState().project?.sketches).toHaveLength(1);
    expect(useDesign.getState().project?.geometry).toBe(project.geometry);
    expect(useDesign.getState().pendingChanges).toBe(draft);
    expect(useDesign.getState().pendingIdempotencyKey).toBe(retryKey);
    expect(useDesign.getState()).toMatchObject({ pendingBaseVersion: 1, busy: null, error: "草图仍被特征引用，不能删除" });
    expect(JSON.parse(String(mockedRequest.mock.calls[0][1]?.body))).toMatchObject({
      tool: "apply_design_changes", expected_version: 1,
      arguments: { idempotency_key: retryKey, changes: [{ tool: "delete_sketch", arguments: { sketch_id: "profile" } }] },
    });
  });
  it("rejects a successful HTTP response containing an old mesh", async () => {
    const invalid = version(2, 2.4);
    invalid.geometry!.design_version = 1;
    mockedRequest.mockResolvedValue({ project: invalid, result: {} });
    await useDesign.getState().tool("update_feature_parameters", {
      feature_id: "shell",
      parameters: { wall_thickness: 2.4 },
    });
    await useDesign.getState().savePendingChanges();
    expect(useDesign.getState().project?.current_version).toBe(1);
    expect(useDesign.getState().error).toContain("几何结果与设计版本不同");
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
  });
  it("commits several staged editor changes as one version", async () => {
    const committed = version(2, 2.4);
    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/versions")) return [{ version: 2, created_at: committed.created_at, message: "手动保存" }];
      if (path.endsWith("/operations")) return [];
      if (path === "/projects") return [{ id: committed.id, name: committed.name, current_version: 2, role: "owner" }];
      if (path.endsWith("/tools")) return { project: committed, result: { version: 2, replayed: false } };
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().tool("update_feature_parameters", {
      feature_id: "shell", parameters: { wall_thickness: 2.4 },
    });
    await useDesign.getState().tool("update_design_brief", { request_text: "增加安装孔" });
    expect(useDesign.getState().project?.current_version).toBe(1);
    expect(useDesign.getState().pendingChanges).toHaveLength(2);

    await expect(useDesign.getState().savePendingChanges()).resolves.toBe(true);
    const call = mockedRequest.mock.calls.find(([path]) => path.endsWith("/tools"));
    const body = JSON.parse(String(call?.[1]?.body));
    expect(body.tool).toBe("apply_design_changes");
    expect(body.expected_version).toBe(1);
    expect(body.arguments.changes).toEqual([
      { tool: "update_feature_parameters", arguments: { feature_id: "shell", parameters: { wall_thickness: 2.4 } } },
      { tool: "update_design_brief", arguments: { request_text: "增加安装孔" } },
    ]);
    expect(useDesign.getState().project?.current_version).toBe(2);
    expect(useDesign.getState().pendingChanges).toEqual([]);
  });
  it("loads the new base version after a save conflict while keeping the draft", async () => {
    const latest = version(2, 2.1);
    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/tools")) throw new VersionConflictError("版本已在其他操作中更新");
      if (path === `/projects/${latest.id}`) return latest;
      if (path.endsWith("/versions")) return [{ version: 2, created_at: latest.created_at, message: "另一位编辑者的修改" }];
      if (path.endsWith("/operations")) return [];
      if (path === "/projects") return [{ id: latest.id, name: latest.name, current_version: 2, role: "owner" }];
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().tool("update_design_brief", { request_text: "增加安装孔" });

    await expect(useDesign.getState().savePendingChanges()).resolves.toBe(false);
    expect(useDesign.getState().project?.current_version).toBe(2);
    expect(useDesign.getState().pendingBaseVersion).toBe(1);
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    expect(useDesign.getState().error).toContain("版本已在其他操作中更新");
  });
  it("does not run saved-version checks while editor changes are pending", async () => {
    await useDesign.getState().tool("update_design_brief", { request_text: "增加安装孔" });
    await useDesign.getState().tool("run_manufacturing_checks");

    expect(mockedRequest).not.toHaveBeenCalled();
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    expect(useDesign.getState().error).toContain("运行方案搜索或检查");
  });
  it("undoes and redoes by restoring snapshots using the latest expected version", async () => {
    const writes: Record<string, unknown>[] = [];
    let current = version(1, 2);
    mockedRequest.mockImplementation(async (path, init) => {
      if (path.endsWith("/versions"))
        return [
          {
            version: current.current_version,
            created_at: "2026-10-15T00:00:00Z",
            message: "保存",
          },
        ];
      if (path.endsWith("/operations")) return [];
      if (path === "/projects") return [{ id: current.id, name: current.name, current_version: current.current_version, role: "owner" }];
      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      writes.push(body);
      if (path.endsWith("/tools")) {
        current = version(2, 2.4);
        return { project: current, result: { version: 2 } };
      }
      if (path.endsWith("/restore")) {
        current = version(
          current.current_version + 1,
          body.version === 1 ? 2 : 2.4,
        );
        return current;
      }
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().tool("update_feature_parameters", {
      feature_id: "shell",
      parameters: { wall_thickness: 2.4 },
    });
    await useDesign.getState().savePendingChanges();
    expect(useDesign.getState().undoStack).toEqual([1]);
    await useDesign.getState().undo();
    expect(
      useDesign.getState().project?.features[0].parameters.wall_thickness,
    ).toBe(2);
    expect(useDesign.getState().project?.current_version).toBe(3);
    await useDesign.getState().redo();
    expect(
      useDesign.getState().project?.features[0].parameters.wall_thickness,
    ).toBe(2.4);
    expect(useDesign.getState().project?.current_version).toBe(4);
    expect(writes.slice(1)).toEqual([
      { version: 1, expected_version: 2 },
      { version: 2, expected_version: 3 },
    ]);
    expect(useDesign.getState().redoStack).toEqual([]);
  });

  it("sends an explicit resume flag for a handover", async () => {
    const project = projectFixture();
    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/agent")) return { task_id: "task-1", status: "queued" };
      if (path.endsWith("/tasks/task-1/events?after=0")) return [];
      if (path.endsWith("/tasks/task-1")) return {
        id: "task-1", project_id: project.id, user_id: "user-1", kind: "agent",
        status: "completed", stage: "completed", source_version: 1,
        payload: { message: "继续设计", attempt: 0 }, conversation: {},
        result: { project, messages: ["已从最新版本继续"], tool_calls: [] }, error: null,
        cancel_requested: false, pause_requested: false,
        created_at: "2026-10-19T00:00:00Z", updated_at: "2026-10-19T00:00:01Z",
      };
      if (path.endsWith("/versions") || path.endsWith("/operations") || path === "/projects") return [];
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().agent("继续设计", true);
    const body = JSON.parse(String(mockedRequest.mock.calls.find(([path]) => String(path).endsWith("/agent"))?.[1]?.body));
    expect(body).toMatchObject({ expected_version: 1, message: "继续设计", resume: true });
    expect(useDesign.getState().project?.id).toBe(project.id);
    expect(useDesign.getState().chat.at(-1)?.text).toBe("已从最新版本继续");
  });

  it("sends file attachments as multipart data", async () => {
    const project = projectFixture();
    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/agent")) return { task_id: "task-1", status: "queued" };
      if (path.endsWith("/tasks/task-1/events?after=0")) return [];
      if (path.endsWith("/tasks/task-1")) return agentTask(project, "completed", "completed", {
        project, messages: ["已读取附件"], tool_calls: [],
      });
      if (path.endsWith("/versions") || path.endsWith("/operations") || path === "/projects") return [];
      throw new Error(`Unexpected ${path}`);
    });
    const file = new File(["length,20,mm"], "part.csv", { type: "text/csv" });
    expect(await useDesign.getState().agent("根据附件设计", false, [file])).toBe(true);
    const body = mockedRequest.mock.calls.find(([path]) => String(path).endsWith("/agent"))?.[1]?.body;
    expect(body).toBeInstanceOf(FormData);
    expect((body as FormData).get("message")).toBe("根据附件设计");
    expect(((body as FormData).getAll("attachments")[0] as File).name).toBe("part.csv");
  });

  it("defaults new projects to blank while preserving their request", async () => {
    const project = blankProject();
    mockedRequest.mockImplementation(async (path, init) => {
      if (path === "/projects" && init?.method === "POST") return project;
      if (path === "/projects") return [{ id: project.id, name: project.name, current_version: 1, role: "owner" }];
      if (path.endsWith("/versions") || path.endsWith("/operations") || path.endsWith("/tasks")
        || path.endsWith("/analyses/dynamics") || path.endsWith("/analyses/static")) return [];
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().newProject(project.name, undefined, project.design_brief!.request_text);
    const body = JSON.parse(String(mockedRequest.mock.calls.find(([path, init]) => path === "/projects" && init?.method === "POST")?.[1]?.body));
    expect(body).toMatchObject({ template_id: "blank", request_text: "固定传感器" });
    expect(useDesign.getState().project?.geometry).toBeNull();
  });

  it("restores visible chat while filtering system and tool messages", async () => {
    const project = projectFixture();
    const task = {
      id: "task-1", project_id: project.id, user_id: "user-1", kind: "agent",
      status: "completed", stage: "completed", source_version: 1,
      payload: { message: "本轮问题", attempt: 0 },
      conversation: { messages: [
        { role: "system", content: "private prompt" },
        { role: "user", content: "上一轮问题" },
        { role: "assistant", content: "上一轮回答" },
        { role: "user", content: "本轮问题" },
        { role: "assistant", content: "本轮回答" },
        { role: "tool", content: "{\"secret\":true}" },
      ] },
      result: { project, messages: ["本轮回答", "设计仍需工程复核"], tool_calls: [] }, error: null,
      cancel_requested: false, pause_requested: false,
      created_at: "2026-10-20T00:00:00Z", updated_at: "2026-10-20T00:00:01Z",
    };
    mockedRequest.mockImplementation(async (path) => {
      if (path === `/projects/${project.id}`) return project;
      if (path === "/projects") return [{ id: project.id, name: project.name, current_version: 1, role: "owner" }];
      if (path.endsWith("/versions") || path.endsWith("/operations")) return [];
      if (path.endsWith("/analyses/dynamics")) return [];
      if (path.endsWith("/analyses/static")) return [];
      if (path.endsWith("/tasks")) return [{ ...task, result: undefined, conversation: undefined }];
      if (path.endsWith("/tasks/task-1")) return task;
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().load(project.id);
    expect(useDesign.getState().chat.map((message) => message.text)).toEqual([
      "上一轮问题", "上一轮回答", "本轮问题", "本轮回答", "设计仍需工程复核",
    ]);
  });

  it("shows pause and cancellation states for the active task", async () => {
    const project = projectFixture();
    useDesign.setState({ activeTaskId: "task-1", activeTaskProjectId: project.id, taskStatus: "running", taskStage: "waiting_for_model" });
    mockedRequest.mockResolvedValueOnce(agentTask(project, "paused", "paused", null, true));
    await useDesign.getState().pauseAgent();
    expect(useDesign.getState()).toMatchObject({ taskStatus: "paused", taskStage: "paused", taskPauseRequested: true });

    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/cancel")) return agentTask(project, "cancelled", "cancelled", null, false, false);
      if (path.endsWith("/tasks/task-1/events?after=0")) return [];
      if (path.endsWith("/tasks/task-1")) return agentTask(project, "cancelled", "cancelled", null, false, false);
      throw new Error(`Unexpected ${path}`);
    });
    await useDesign.getState().cancelAgent();
    expect(useDesign.getState().activeTaskId).toBeNull();
    expect(useDesign.getState().chat.at(-1)?.text).toContain("任务已取消");
  });

  it("continues a paused task and displays its explanation without tool JSON", async () => {
    const project = projectFixture();
    const completed = agentTask(project, "completed", "completed", {
      project, messages: ["已完成修改并检查。"],
      tool_calls: [{ tool: "update_feature_parameters", arguments: { wall_thickness: 2.4 } }],
    });
    mockedRequest.mockImplementation(async (path) => {
      if (path.endsWith("/resume")) return agentTask(project, "queued", "queued");
      if (path.endsWith("/tasks/task-1/events?after=0")) return [];
      if (path.endsWith("/tasks/task-1")) return completed;
      if (path.endsWith("/versions") || path.endsWith("/operations") || path === "/projects") return [];
      throw new Error(`Unexpected ${path}`);
    });
    useDesign.setState({ activeTaskId: "task-1", activeTaskProjectId: project.id, taskStatus: "paused", taskStage: "paused" });
    await useDesign.getState().resumeAgent();
    expect(useDesign.getState().activeTaskId).toBeNull();
    expect(useDesign.getState().chat.at(-1)?.text).toBe("已完成修改并检查。");
    expect(useDesign.getState().chat.map((item) => item.text).join("\n")).not.toContain("arguments");
  });
});
