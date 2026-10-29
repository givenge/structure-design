import { create } from "zustand";
import { z } from "zod";
import { request, download, loadStaticField as fetchStaticField, importStep as uploadStep, importJson as uploadJson, ServiceUnavailableError, AuthenticationError, VersionConflictError, authStatus, authenticate, currentUser, logout as apiLogout } from "./api";
import {
  operationSchema,
  type Operation,
  parseProject,
  summarySchema,
  versionSchema,
  toolResponseSchema,
  optimizationSchema,
  taskEventSchema,
  taskSchema,
  taskSummarySchema,
  dynamicsRunSchema,
  dynamicsRunSummarySchema,
  staticAnalysisRunSchema,
  staticAnalysisRunSummarySchema,
  type Project,
  type Version,
  type Optimization,
  type DynamicsRun,
  type StaticAnalysisRun,
  type StaticAnalysisRequest,
  type StaticField,
  type DrawingAnnotation,
  drawingApprovalSchema,
  type SpringDamper,
  authUserSchema,
  type AuthUser,
} from "./schema";
type Log = { id: number; time: string; text: string; level: "info" | "error" };
type Chat = { role: "user" | "assistant"; text: string };
type PendingChange = { tool: string; arguments: Record<string, unknown>; label: string };
const stagedTools = new Set([
  "update_design_spec", "update_design_brief", "create_sketch", "update_sketch", "create_feature",
  "update_feature_parameters", "delete_feature", "recompute_model", "create_part_instance",
  "update_part_instance_pose", "delete_part_instance", "update_part_manufacturing", "set_parameter_locks",
  "create_datum", "update_datum", "delete_datum", "create_joint", "update_joint", "delete_joint",
  "create_mate", "update_mate", "delete_mate",
  "add_drawing_annotation", "delete_drawing_annotation",
]);
type Store = {
  operations: Operation[];
  project: Project | null;
  projects: z.infer<typeof summarySchema>[];
  refreshProjects: () => Promise<void>;
  unloadProject: () => boolean;
  versions: Version[];
  selected: string | null;
  hidden: string[];
  busy: string | null;
  activeTaskId: string | null;
  activeTaskProjectId: string | null;
  taskStatus: "queued" | "running" | "paused" | "cancelled" | "completed" | "failed" | null;
  taskStage: string | null;
  taskCancelRequested: boolean;
  taskPauseRequested: boolean;
  error: string | null;
  connected: boolean;
  authReady: boolean;
  setupRequired: boolean;
  user: AuthUser | null;
  logs: Log[];
  chat: Chat[];
  optimization: Optimization | null;
  analysisRun: DynamicsRun | null;
  staticAnalysisRun: StaticAnalysisRun | null;
  staticField: StaticField | null;
  pendingChanges: PendingChange[];
  pendingProjectId: string | null;
  pendingBaseVersion: number | null;
  pendingIdempotencyKey: string | null;
  undoStack: number[];
  redoStack: number[];
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  init: () => Promise<void>;
  newProject: (name?: string, templateId?: "blank" | "enclosure", requestText?: string) => Promise<void>;
  importStep: (file: Blob, filename: string, unit: string, append: boolean) => Promise<void>;
  importJson: (file: Blob) => Promise<void>;
  load: (id: string) => Promise<void>;
  select: (id: string | null) => void;
  toggleHidden: (id: string) => void;
  dismiss: () => void;
  tool: (
    tool: string,
    args?: Record<string, unknown>,
    label?: string,
  ) => Promise<unknown>;
  savePendingChanges: () => Promise<boolean>;
  discardPendingChanges: () => Promise<void>;
  restore: (version: number) => Promise<void>;
  export: (format: string, toleranceMm?: number) => Promise<string | null>;
  addDrawingAnnotation: (annotation: DrawingAnnotation) => Promise<boolean>;
  deleteDrawingAnnotation: (annotationId: string) => Promise<void>;
  approveDrawing: (drawingSha256: string, toleranceMm?: number) => Promise<boolean>;
  exportPartFdm: (instanceId: string) => Promise<void>;
  exportPartCnc: (instanceId: string) => Promise<void>;
  exportPartSheet: (instanceId: string) => Promise<void>;
  agent: (message: string, resume?: boolean, attachments?: File[]) => Promise<boolean>;
  runDynamics: (options: { duration_s: number; time_step_s: number; ground_instance_ids: string[]; springs: SpringDamper[];
    clearance_threshold_mm: number; max_surface_motion_mm: number }) => Promise<void>;
  cancelDynamics: () => Promise<void>;
  runStaticAnalysis: (options: Omit<StaticAnalysisRequest, "expected_version">) => Promise<void>;
  cancelStaticAnalysis: () => Promise<void>;
  showStaticField: () => Promise<void>;
  clearStaticField: () => void;
  pauseAgent: () => Promise<void>;
  cancelAgent: () => Promise<void>;
  resumeAgent: () => Promise<void>;
  authenticate: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};
let logId = 0;
export const useDesign = create<Store>((set, get) => {
  let watchingTaskId: string | null = null;
  const log = (text: string, level: "info" | "error" = "info") =>
    set((s) => ({
      logs: [
        {
          id: ++logId,
          time: new Date().toLocaleTimeString("zh-CN", { hour12: false }),
          text,
          level,
        },
        ...s.logs,
      ].slice(0, 80),
    }));
  const fail = (e: unknown) => {
    const error =
      e instanceof z.ZodError
        ? `服务数据不符合当前开发契约：${e.issues[0]?.message}`
        : e instanceof Error
          ? e.message
          : "操作失败";
    set({
      error,
      ...(e instanceof AuthenticationError ? { user: null, authReady: true } : {}),
      ...(e instanceof ServiceUnavailableError ? { connected: false } : {}),
    });
    log(error, "error");
  };
  const canEdit = (projectId: string) => {
    const user = get().user;
    if (!user) return true;
    if (user.is_admin) return true;
    return ["owner", "editor"].includes(get().projects.find((item) => item.id === projectId)?.role ?? "");
  };
  const refresh = async (p: Project) => {
    const [versionData, operationData, projectData] = await Promise.all([
      request(`/projects/${p.id}/versions`),
      request(`/projects/${p.id}/operations`),
      request("/projects"),
    ]);
    const versions = z.array(versionSchema).parse(versionData),
      operations = z.array(operationSchema).parse(operationData),
      projects = z.array(summarySchema).parse(projectData);
    set({ versions, operations, projects });
  };
  const accept = (p: Project) =>
    set((s) => ({
      undoStack:
        s.project?.id === p.id &&
        s.project.current_version !== p.current_version
          ? [...s.undoStack, s.project.current_version]
          : s.undoStack,
      redoStack:
        s.project?.current_version !== p.current_version ? [] : s.redoStack,
      project: p,
      analysisRun: s.analysisRun?.project_id === p.id ? s.analysisRun : null,
      staticAnalysisRun: s.staticAnalysisRun?.project_id === p.id ? s.staticAnalysisRun : null,
      staticField: s.staticField?.instance_id && s.staticField.design_version === p.current_version ? s.staticField : null,
      connected: true,
      selected: (() => {
        const instanceId = s.selected?.startsWith("instance:") ? s.selected.slice(9) : null;
        if (instanceId && p.instances.some((instance) => instance.instance_id === instanceId)) return s.selected;
        if (p.features.some((f) => f.feature_id === s.selected)) return s.selected;
        const physical = p.instances.find((instance) => p.part_definitions.find((definition) => definition.definition_id === instance.definition_id)?.source_has_geometry);
        return physical ? `instance:${physical.instance_id}` : (p.features[0]?.feature_id ?? null);
      })(),
      hidden: s.hidden.filter((id) => p.features.some((feature) => feature.feature_id === id) || p.instances.some((instance) => instance.instance_id === id)),
    }));
  const clearPending = () => set({ pendingChanges: [], pendingProjectId: null,
    pendingBaseVersion: null, pendingIdempotencyKey: null });
  const confirmDiscardPending = () => {
    const draft = get();
    if (!draft.pendingChanges.length) return true;
    if (typeof window === "undefined" || !window.confirm("有尚未保存的设计修改。继续将放弃这些修改。是否继续？")) return false;
    clearPending();
    log("已放弃未保存的设计修改");
    return true;
  };
  const stageChanges = (project: Project, changes: PendingChange[], label: string) => {
    const current = get();
    if (current.activeTaskId && ["queued", "running"].includes(current.taskStatus ?? "")) {
      fail(new Error("设计任务运行期间不能暂存修改，请先暂停或等待任务结束"));
      return undefined;
    }
    if (!changes.length || changes.some((change) => !change.tool || !change.arguments || typeof change.arguments !== "object")) {
      fail(new Error("待保存修改格式无效"));
      return undefined;
    }
    if (current.pendingChanges.length && (current.pendingProjectId !== project.id
      || current.pendingBaseVersion !== project.current_version)) {
      fail(new Error("保存基准版本已变化；请先放弃草稿并加载最新版本"));
      return undefined;
    }
    if (current.pendingChanges.length + changes.length > 50) {
      fail(new Error("一次最多暂存50项修改；请先保存当前草稿"));
      return undefined;
    }
    const deleteKeys: Record<string, string> = {
      delete_feature: "feature_id", delete_part_instance: "instance_id", delete_datum: "datum_id",
      delete_joint: "joint_id", delete_drawing_annotation: "annotation_id",
    };
    const newChanges = changes.filter((change) => {
      const key = deleteKeys[change.tool], value = key ? change.arguments[key] : undefined;
      return value === undefined || !current.pendingChanges.some((pending) =>
        pending.tool === change.tool && pending.arguments[key!] === value);
    });
    if (!newChanges.length)
      return { pending: true, count: current.pendingChanges.length };
    set({
      pendingChanges: [...current.pendingChanges, ...newChanges],
      pendingProjectId: project.id,
      pendingBaseVersion: current.pendingBaseVersion ?? project.current_version,
      pendingIdempotencyKey: current.pendingIdempotencyKey ?? crypto.randomUUID(),
    });
    log(`已暂存${label}；保存版本后统一提交`);
    return { pending: true, count: current.pendingChanges.length + newChanges.length };
  };
  const watchTask = async (projectId: string, taskId: string) => {
    if (watchingTaskId === taskId) return;
    watchingTaskId = taskId;
    let after = 0;
    try {
      while (true) {
        const task = taskSchema.parse(await request(`/projects/${projectId}/tasks/${taskId}`));
        set({ taskStatus: task.status, taskStage: task.stage, taskCancelRequested: task.cancel_requested, taskPauseRequested: task.pause_requested });
        const events = z.array(taskEventSchema).parse(await request(`/projects/${projectId}/tasks/${taskId}/events?after=${after}`));
        if (events.length) after = events[events.length - 1].sequence;
        if (task.status === "completed") {
          if (task.result) {
            const visible = get().activeTaskId === taskId && get().project?.id === projectId;
            if (visible) {
              accept(task.result.project);
              set((s) => ({ chat: [...s.chat, ...task.result!.messages
                .filter((text) => !s.chat.some((item) => item.role === "assistant" && item.text.includes(text)))
                .map((text) => ({ role: "assistant" as const, text }))] }));
              await refresh(task.result.project);
              log(`设计任务完成 · v${task.result.project.current_version}`);
            }
          }
          if (get().activeTaskId === taskId) set({ activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null, taskCancelRequested: false, taskPauseRequested: false, busy: null });
          return;
        }
        if (task.status === "failed") {
          fail(new Error(task.error?.message ?? "设计任务失败"));
          if (get().activeTaskId === taskId) set({ activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null, taskCancelRequested: false, taskPauseRequested: false, busy: null });
          return;
        }
        if (task.status === "cancelled") {
          if (get().activeTaskId === taskId) {
            set((s) => ({ chat: [...s.chat, { role: "assistant", text: "任务已取消；此前已提交的有效步骤仍保留在版本历史中。" }] }));
            log("设计任务已取消");
          }
          if (get().activeTaskId === taskId) set({ activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null, taskCancelRequested: false, taskPauseRequested: false, busy: null });
          return;
        }
        if (task.status === "paused") {
          await new Promise((resolve) => setTimeout(resolve, 400));
          const latest = taskSchema.parse(await request(`/projects/${projectId}/tasks/${taskId}`));
          if (latest.status === "paused") {
            set({ busy: null });
            log("设计任务已暂停");
            return;
          }
          set({ taskStatus: latest.status, taskStage: latest.stage, taskCancelRequested: latest.cancel_requested, taskPauseRequested: latest.pause_requested });
          continue;
        }
        await new Promise((resolve) => setTimeout(resolve, 400));
      }
    } catch (error) {
      fail(error);
      set({ busy: null });
    } finally {
      watchingTaskId = null;
    }
  };
  const loadLatestDynamics = async (projectId: string) => {
    const summaries = dynamicsRunSummarySchema.array().parse(await request(`/projects/${projectId}/analyses/dynamics`));
    const latest = summaries[0];
    if (!latest) { set({ analysisRun: null }); return; }
    const run = dynamicsRunSchema.parse(await request(`/projects/${projectId}/analyses/dynamics/${latest.run_id}`));
    set({ analysisRun: run });
    if (run.status === "running") void watchDynamics(projectId, run.run_id);
  };
  const loadLatestStatic = async (projectId: string) => {
    const summaries = staticAnalysisRunSummarySchema.array().parse(await request(`/projects/${projectId}/analyses/static`));
    const latest = summaries[0];
    if (!latest) { set({ staticAnalysisRun: null, staticField: null }); return; }
    const run = staticAnalysisRunSchema.parse(await request(`/projects/${projectId}/analyses/static/${latest.run_id}`));
    set({ staticAnalysisRun: run, staticField: null });
    if (run.status === "running") void watchStatic(projectId, run.run_id);
  };
  const watchDynamics = async (projectId: string, runId: string) => {
    try {
      while (get().project?.id === projectId) {
        const run = dynamicsRunSchema.parse(await request(`/projects/${projectId}/analyses/dynamics/${runId}`));
        if (get().project?.id !== projectId) return;
        set({ analysisRun: run });
        if (run.status !== "running") {
          if (run.status === "completed") log(`Chrono 分析完成 · v${run.design_version} · ${run.result?.samples.length ?? 0} 个时间点`);
          else log(run.error?.message ?? "Chrono 分析未完成", "error");
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 400));
      }
    } catch (error) { fail(error); }
  };
  const watchStatic = async (projectId: string, runId: string) => {
    try {
      while (get().project?.id === projectId) {
        const run = staticAnalysisRunSchema.parse(await request(`/projects/${projectId}/analyses/static/${runId}`));
        if (get().project?.id !== projectId) return;
        set({ staticAnalysisRun: run, staticField: null });
        if (run.status !== "running") {
          if (run.status === "completed") log(`静力分析完成 · v${run.design_version} · 最大应力 ${(run.result?.maximum_von_mises_pa ?? 0).toExponential(3)} Pa`);
          else log(run.error?.message ?? "静力分析未完成", "error");
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 500));
      }
    } catch (error) { fail(error); }
  };
  const attachTask = async (projectId: string) => {
    await loadLatestDynamics(projectId);
    await loadLatestStatic(projectId);
    const tasks = taskSummarySchema.array().parse(await request(`/projects/${projectId}/tasks`));
    const task = tasks.find((item) => ["queued", "running", "paused"].includes(item.status));
    if (!task) {
      set({ activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null, taskCancelRequested: false, taskPauseRequested: false });
      const latest = tasks[0];
      if (latest && ["completed", "failed", "cancelled"].includes(latest.status)) {
        const completed = taskSchema.parse(await request(`/projects/${projectId}/tasks/${latest.id}`));
        set({ chat: taskChat(completed, completed.status === "completed") });
      }
      return;
    }
    set({ activeTaskId: task.id, activeTaskProjectId: projectId, taskStatus: task.status, taskStage: task.stage,
      taskCancelRequested: task.cancel_requested, taskPauseRequested: task.pause_requested,
      chat: taskChat(taskSchema.parse(await request(`/projects/${projectId}/tasks/${task.id}`)), false) });
    if (task.status === "queued" || task.status === "running") {
      setTimeout(() => { set({ busy: "恢复设计任务" }); void watchTask(projectId, task.id); }, 0);
    }
  };
  const taskChat = (task: z.infer<typeof taskSchema>, includeResult: boolean): Chat[] => {
    const saved = task.conversation.messages;
    const chat: Chat[] = Array.isArray(saved) ? saved.flatMap((item): Chat[] => {
      if (!item || typeof item !== "object") return [];
      const message = item as Record<string, unknown>;
      return (message.role === "user" || message.role === "assistant") && typeof message.content === "string" && message.content.trim()
        ? [{ role: message.role, text: message.content }]
        : [];
    }) : [];
    const add = (role: Chat["role"], text: string) => {
      if (text.trim() && !(role === "assistant" && chat.some((item) => item.role === role && item.text.includes(text))))
        chat.push({ role, text });
    };
    if (task.conversation.new_message_pending === true || !chat.some((item) => item.role === "user" && item.text === task.payload.message))
      add("user", task.payload.message);
    if (includeResult) task.result?.messages.forEach((text) => add("assistant", text));
    return chat;
  };
  return {
    operations: [],
    project: null,
    projects: [],
    versions: [],
    selected: null,
    hidden: [],
    busy: null,
    activeTaskId: null,
    activeTaskProjectId: null,
    taskStatus: null,
    taskStage: null,
    taskCancelRequested: false,
    taskPauseRequested: false,
    error: null,
    connected: false,
    authReady: false,
    setupRequired: false,
    user: null,
    logs: [],
    chat: [],
    optimization: null,
    analysisRun: null,
    staticAnalysisRun: null,
    staticField: null,
    pendingChanges: [],
    pendingProjectId: null,
    pendingBaseVersion: null,
    pendingIdempotencyKey: null,
    undoStack: [],
    redoStack: [],
    init: async () => {
      if (get().busy) return;
      set({ busy: "连接设计服务", error: null });
      try {
        const status = await authStatus();
        const user = await currentUser();
        set({ setupRequired: status.setup_required, authReady: true, user: user ? authUserSchema.parse(user) : null, connected: true });
        if (!user) return;
        const list = z.array(summarySchema).parse(await request("/projects"));
        set({ projects: list });
        if (list[0]) {
          const p = parseProject(await request(`/projects/${list[0].id}`));
          accept(p);
          await refresh(p);
          await attachTask(p.id);
          log(`已加载 ${p.name} · v${p.current_version}`);
        }
      } catch (e) {
        set({ connected: false, authReady: true });
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    refreshProjects: async () => {
      set({ projects: z.array(summarySchema).parse(await request("/projects")) });
    },
    unloadProject: () => {
      const current = get();
      if (current.busy || current.pendingChanges.length || ["queued", "running"].includes(current.taskStatus ?? "")) return false;
      set({ project: null, versions: [], operations: [], selected: null, hidden: [], optimization: null,
        analysisRun: null, staticAnalysisRun: null, staticField: null, chat: [], activeTaskId: null,
        activeTaskProjectId: null, taskStatus: null, taskStage: null, taskCancelRequested: false,
        taskPauseRequested: false, pendingProjectId: null, pendingBaseVersion: null, pendingIdempotencyKey: null,
        undoStack: [], redoStack: [] });
      return true;
    },
    authenticate: async (username, password) => {
      if (get().busy) return;
      set({ busy: get().setupRequired ? "创建管理员" : "登录", error: null });
      try {
        const user = authUserSchema.parse(await authenticate(username, password, get().setupRequired));
        set({ user, setupRequired: false, authReady: true, connected: true });
        const list = z.array(summarySchema).parse(await request("/projects"));
        set({ projects: list });
        if (list[0]) {
          const p = parseProject(await request(`/projects/${list[0].id}`));
          accept(p);
          await refresh(p);
          await attachTask(p.id);
          log(`已加载 ${p.name} · v${p.current_version}`);
        }
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    logout: async () => {
      if (!confirmDiscardPending()) return;
      try {
        await apiLogout();
      } catch (e) {
        fail(e);
      }
      set({ user: null, project: null, projects: [], versions: [], operations: [], selected: null, chat: [], optimization: null, analysisRun: null, staticAnalysisRun: null, staticField: null, pendingChanges: [], pendingProjectId: null, pendingBaseVersion: null, pendingIdempotencyKey: null, undoStack: [], redoStack: [], activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null, taskCancelRequested: false, taskPauseRequested: false });
    },
    newProject: async (name, templateId = "blank", requestText = "") => {
      if (get().busy || !confirmDiscardPending()) return;
      set({ busy: templateId === "blank" ? "创建空白项目" : "生成外壳精确实体", error: null });
      try {
        const p = parseProject(
          await request("/projects", {
            method: "POST",
            body: JSON.stringify({ name: name || "新结构设计", template_id: templateId, request_text: requestText }),
          }),
        );
        accept(p);
        set({
          optimization: null,
          chat: [],
          hidden: [],
          undoStack: [],
          redoStack: [],
        });
        await refresh(p);
        await attachTask(p.id);
        log(templateId === "blank" ? `创建空白项目并保存需求 · v${p.current_version}` : `创建项目并完成 CAD 计算 · v${p.current_version}`);
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    importStep: async (file, filename, unit, append) => {
      const current = get().project;
      if (get().busy || (append && !current) || !confirmDiscardPending()) return;
      if (append && current && !canEdit(current.id)) return fail(new Error("当前项目角色只有查看权限"));
      set({ busy: "导入 STEP 并重建装配", error: null });
      try {
        const response = await uploadStep(filename, file, unit, append && current ? current : undefined);
        const value = response && typeof response === "object" && "project" in response
          ? response.project
          : response;
        const project = parseProject(value);
        accept(project);
        set({ optimization: null, chat: [], hidden: [], undoStack: [], redoStack: [] });
        await refresh(project);
        await attachTask(project.id);
        log(`已导入 ${filename} 并保存装配 · v${project.current_version}`);
      } catch (error) {
        fail(error);
      } finally {
        set({ busy: null });
      }
    },
    importJson: async (file) => {
      if (get().busy || !confirmDiscardPending()) return;
      set({ busy: "导入 JSON 并重建模型", error: null });
      try {
        const project = parseProject(await uploadJson(file));
        await refresh(project);
        accept(project);
        set({ optimization: null, chat: [], hidden: [], undoStack: [], redoStack: [],
          analysisRun: null, staticAnalysisRun: null, staticField: null,
          activeTaskId: null, activeTaskProjectId: null, taskStatus: null, taskStage: null,
          taskCancelRequested: false, taskPauseRequested: false });
        log(`已从 JSON 新建 ${project.name} · v${project.current_version}`);
      } catch (error) {
        fail(error);
      } finally {
        set({ busy: null });
      }
    },
    load: async (id) => {
      if (get().busy || !confirmDiscardPending()) return;
      set({ busy: "加载设计", error: null });
      try {
        const p = parseProject(await request(`/projects/${id}`));
        accept(p);
        set({
          optimization: null,
          chat: [],
          hidden: [],
          undoStack: [],
          redoStack: [],
        });
        await refresh(p);
        await attachTask(p.id);
        log(`加载 ${p.name} · v${p.current_version}`);
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    select: (selected) => set({ selected }),
    toggleHidden: (id) =>
      set((s) => ({
        hidden: s.hidden.includes(id)
          ? s.hidden.filter((v) => v !== id)
          : [...s.hidden, id],
      })),
    dismiss: () => set({ error: null }),
    addDrawingAnnotation: async (annotation) => {
      return (await get().tool("add_drawing_annotation", { annotation }, "添加图纸标注")) !== undefined;
    },
    deleteDrawingAnnotation: async (annotationId) => {
      await get().tool("delete_drawing_annotation", { annotation_id: annotationId }, "移除图纸标注");
    },
    tool: async (tool, args = {}, label = "计算设计") => {
      const p = get().project;
      if (!p || get().busy) return;
      if (!canEdit(p.id)) return fail(new Error("当前项目角色只有查看权限"));
      if (get().pendingChanges.length && ["generate_candidate", "compare_candidates", "apply_candidate", "run_manufacturing_checks"].includes(tool))
        return fail(new Error("请先保存或放弃待保存修改，再运行方案搜索或检查"));
      if (tool === "apply_design_changes") {
        const changes = args.changes;
        if (!Array.isArray(changes)) return fail(new Error("批量修改格式无效"));
        return stageChanges(p, changes.map((change) => {
          const item = change as { tool?: unknown; arguments?: unknown };
          return { tool: String(item.tool ?? ""), arguments: item.arguments as Record<string, unknown>, label };
        }), label);
      }
      if (stagedTools.has(tool))
        return stageChanges(p, [{ tool, arguments: args, label }], label);
      set({ busy: label, error: null });
      try {
        const result = toolResponseSchema.parse(
          await request(`/projects/${p.id}/tools`, {
            method: "POST",
            body: JSON.stringify({
              tool,
              expected_version: p.current_version,
              arguments: args,
            }),
          }),
        );
        accept(result.project);
        if (tool === "generate_candidate" || tool === "compare_candidates") {
          const run = optimizationSchema.parse(result.result);
          if (run.design_version !== result.project.current_version)
            throw new Error("候选方案属于旧版本，请重新探索");
          set({ optimization: run });
        }
        await refresh(result.project);
        log(`${label}完成 · v${result.project.current_version}`);
        return result.result;
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    savePendingChanges: async () => {
      const state = get(), p = state.project;
      if (!p || !state.pendingChanges.length || get().busy) return false;
      if (!canEdit(p.id)) {
        fail(new Error("当前项目角色只有查看权限"));
        return false;
      }
      if (state.pendingProjectId !== p.id || state.pendingBaseVersion !== p.current_version) {
        fail(new Error("项目版本已变化；请放弃草稿并加载最新版本后重做修改"));
        return false;
      }
      if (get().activeTaskId && ["queued", "running"].includes(get().taskStatus ?? "")) {
        fail(new Error("设计任务运行期间不能保存草稿"));
        return false;
      }
      const count = state.pendingChanges.length;
      set({ busy: "保存设计版本", error: null });
      try {
        const result = toolResponseSchema.parse(await request(`/projects/${p.id}/tools`, {
          method: "POST",
          body: JSON.stringify({
            tool: "apply_design_changes",
            expected_version: state.pendingBaseVersion,
            arguments: {
              idempotency_key: state.pendingIdempotencyKey,
              changes: state.pendingChanges.map(({ tool, arguments: changeArguments }) => ({
                tool, arguments: changeArguments,
              })),
            },
          }),
        }));
        accept(result.project);
        clearPending();
        await refresh(result.project);
        log(`已保存 ${count} 项修改 · v${result.project.current_version}`);
        return true;
      } catch (error) {
        if (error instanceof VersionConflictError) {
          try {
            const latest = parseProject(await request(`/projects/${p.id}`));
            accept(latest);
            await refresh(latest);
          } catch (refreshError) {
            fail(refreshError);
            return false;
          }
        }
        fail(error);
        return false;
      } finally {
        set({ busy: null });
      }
    },
    discardPendingChanges: async () => {
      const { project, pendingChanges, pendingProjectId } = get();
      if (!pendingChanges.length) return;
      clearPending();
      set({ busy: "放弃未保存修改", error: null });
      if (project && project.id === pendingProjectId) {
        try {
          const saved = parseProject(await request(`/projects/${project.id}`));
          accept(saved);
          await refresh(saved);
        } catch (error) {
          fail(error);
        } finally {
          set({ busy: null });
        }
      } else {
        set({ busy: null });
      }
      log("已放弃未保存的设计修改");
    },
    restore: async (version) => {
      const p = get().project;
      if (!p || get().busy || !confirmDiscardPending()) return;
      if (!canEdit(p.id)) return fail(new Error("当前项目角色只有查看权限"));
      set({ busy: `恢复 v${version}`, error: null });
      try {
        const next = parseProject(
          await request(`/projects/${p.id}/restore`, {
            method: "POST",
            body: JSON.stringify({
              version,
              expected_version: p.current_version,
            }),
          }),
        );
        accept(next);
        await refresh(next);
        log(`从 v${version} 恢复为新版本 v${next.current_version}`);
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    undo: async () => {
      const { undoStack, redoStack, project, busy } = get();
      if (busy || !project || !undoStack.length) return;
      const target = undoStack[undoStack.length - 1];
      await get().restore(target);
      if (!get().error)
        set({
          undoStack: undoStack.slice(0, -1),
          redoStack: [...redoStack, project.current_version],
        });
    },
    redo: async () => {
      const { undoStack, redoStack, project, busy } = get();
      if (busy || !project || !redoStack.length) return;
      const target = redoStack[redoStack.length - 1];
      await get().restore(target);
      if (!get().error)
        set({
          undoStack: [...undoStack, project.current_version],
          redoStack: redoStack.slice(0, -1),
        });
    },
    export: async (format, toleranceMm) => {
      const p = get().project;
      if (!p || get().busy) return null;
      if (get().pendingChanges.length) {
        fail(new Error("请先保存或放弃待保存修改，再导出当前设计版本"));
        return null;
      }
      set({ busy: `导出 ${format.toUpperCase()}`, error: null });
      try {
        const drawingSha256 = await download(p.id, p.current_version, format, undefined, toleranceMm);
        log(`已下载 ${format.toUpperCase()} · v${p.current_version}`);
        return drawingSha256;
      } catch (e) {
        fail(e);
        return null;
      } finally {
        set({ busy: null });
      }
    },
    approveDrawing: async (drawingSha256, toleranceMm) => {
      const p = get().project;
      if (!p || get().busy) return false;
      if (get().pendingChanges.length) {
        fail(new Error("请先保存或放弃待保存修改，再批准当前版本图纸"));
        return false;
      }
      if (!canEdit(p.id)) {
        fail(new Error("当前项目角色只有查看权限"));
        return false;
      }
      set({ busy: "记录图纸评审批准", error: null });
      try {
        const approval = drawingApprovalSchema.parse(await request(
          `/projects/${p.id}/drawings/${p.current_version}/approval`,
          { method: "POST", body: JSON.stringify({ drawing_sha256: drawingSha256, tolerance_mm: toleranceMm ?? null, confirmed: true }) },
        ));
        if (approval.design_version !== p.current_version || approval.drawing_sha256 !== drawingSha256)
          throw new Error("评审批准记录与当前工程图不一致");
        await refresh(p);
        log(`已记录设计评审批准 · v${p.current_version} · ${approval.actor}`);
        return true;
      } catch (e) {
        fail(e);
        return false;
      } finally {
        set({ busy: null });
      }
    },
    exportPartFdm: async (instanceId) => {
      const p = get().project;
      if (!p || get().busy) return;
      if (get().pendingChanges.length) return fail(new Error("请先保存或放弃待保存修改，再导出当前设计版本"));
      set({ busy: "导出零件 FDM STL", error: null });
      try {
        await download(p.id, p.current_version, "part-fdm-stl", instanceId);
        log(`已下载零件 FDM STL · v${p.current_version}`);
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    exportPartCnc: async (instanceId) => {
      const p = get().project;
      if (!p || get().busy) return;
      if (get().pendingChanges.length) return fail(new Error("请先保存或放弃待保存修改，再导出当前设计版本"));
      set({ busy: "导出零件 CNC STEP", error: null });
      try {
        await download(p.id, p.current_version, "part-cnc-step", instanceId);
        log(`已下载零件 CNC STEP · v${p.current_version}`);
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    exportPartSheet: async (instanceId) => {
      const p = get().project;
      if (!p || get().busy) return;
      if (get().pendingChanges.length) return fail(new Error("请先保存或放弃待保存修改，再导出当前设计版本"));
      set({ busy: "导出钣金零件 DXF", error: null });
      try {
        await download(p.id, p.current_version, "part-sheet-dxf", instanceId);
        log(`已下载钣金零件 DXF · v${p.current_version}`);
      } catch (e) {
        fail(e);
      } finally {
        set({ busy: null });
      }
    },
    agent: async (message, resume = false, attachments = []) => {
      const p = get().project;
      if (!p || get().busy || get().activeTaskId) return false;
      if (get().pendingChanges.length) {
        fail(new Error("请先保存或放弃待保存修改，再启动 AI 设计任务"));
        return false;
      }
      if (!canEdit(p.id)) {
        fail(new Error("当前项目角色只有查看权限"));
        return false;
      }
      const displayText = attachments.length
        ? `${message}\n附件：${attachments.map((file) => file.name).join("、")}`
        : message;
      set((s) => ({
        busy: "执行设计工具",
        error: null,
        chat: [...s.chat, { role: "user", text: displayText }],
      }));
      try {
        let body: BodyInit;
        if (attachments.length) {
          const form = new FormData();
          form.set("expected_version", String(p.current_version));
          form.set("message", message);
          form.set("resume", String(resume));
          for (const file of attachments) form.append("attachments", file, file.name);
          body = form;
        } else {
          body = JSON.stringify({ expected_version: p.current_version, message, resume });
        }
        const submitted = z.object({ task_id: z.string(), status: z.literal("queued") }).parse(
          await request(`/projects/${p.id}/agent`, {
            method: "POST",
            body,
          }),
        );
        set({ activeTaskId: submitted.task_id, activeTaskProjectId: p.id, taskStatus: "queued", taskStage: "queued", taskCancelRequested: false, taskPauseRequested: false });
        await watchTask(p.id, submitted.task_id);
        return true;
      } catch (e) {
        fail(e);
        return false;
      } finally {
        if (get().taskStatus === null || get().taskStatus === "paused") set({ busy: null });
      }
    },
    runDynamics: async (options) => {
      const project = get().project;
      if (!project || get().busy || get().activeTaskId) return;
      if (get().pendingChanges.length) return fail(new Error("请先保存或放弃待保存修改，再运行分析"));
      set({ busy: "运行 Chrono 动力学分析", error: null });
      try {
        const result = dynamicsRunSchema.parse(await request(`/projects/${project.id}/analyses/dynamics`, {
          method: "POST", body: JSON.stringify({ expected_version: project.current_version, ...options }),
        }));
        set({ analysisRun: result });
        if (result.status === "running") void watchDynamics(project.id, result.run_id);
      } catch (error) { fail(error); }
      finally { set({ busy: null }); }
    },
    cancelDynamics: async () => {
      const run = get().analysisRun;
      if (!run || run.status !== "running") return;
      try {
        const cancelled = dynamicsRunSchema.parse(await request(`/projects/${run.project_id}/analyses/dynamics/${run.run_id}/cancel`, { method: "POST" }));
        set({ analysisRun: cancelled });
      } catch (error) { fail(error); }
    },
    runStaticAnalysis: async (options) => {
      const project = get().project;
      if (!project || get().busy || get().activeTaskId) return;
      if (get().pendingChanges.length) return fail(new Error("请先保存或放弃待保存修改，再运行分析"));
      set({ busy: "运行线弹性静力分析", staticField: null, error: null });
      try {
        const result = staticAnalysisRunSchema.parse(await request(`/projects/${project.id}/analyses/static`, {
          method: "POST", body: JSON.stringify({ expected_version: project.current_version, ...options }),
        }));
        set({ staticAnalysisRun: result });
        if (result.status === "running") void watchStatic(project.id, result.run_id);
      } catch (error) { fail(error); }
      finally { set({ busy: null }); }
    },
    cancelStaticAnalysis: async () => {
      const run = get().staticAnalysisRun;
      if (!run || run.status !== "running") return;
      try {
        const cancelled = staticAnalysisRunSchema.parse(await request(
          `/projects/${run.project_id}/analyses/static/${run.run_id}/cancel`, { method: "POST" }));
        set({ staticAnalysisRun: cancelled, staticField: null });
      } catch (error) { fail(error); }
    },
    showStaticField: async () => {
      const run = get().staticAnalysisRun, project = get().project;
      if (!run || !project || run.status !== "completed" || !run.result) return;
      if (run.design_version !== project.current_version || run.stale)
        return fail(new Error("静力场属于历史设计修订；加载对应设计后再叠加查看"));
      try {
        const field = await fetchStaticField(run.project_id, run.run_id);
        if (get().project?.current_version === field.design_version) set({ staticField: field });
      } catch (error) { fail(error); }
    },
    clearStaticField: () => set({ staticField: null }),
    pauseAgent: async () => {
      const { activeTaskId, activeTaskProjectId } = get();
      if (!activeTaskId || !activeTaskProjectId || get().taskStatus === "paused" || get().taskPauseRequested) return;
      try {
        const task = taskSchema.parse(await request(`/projects/${activeTaskProjectId}/tasks/${activeTaskId}/pause`, { method: "POST" }));
        set({ taskStatus: task.status, taskStage: task.stage, taskPauseRequested: task.pause_requested });
        if (task.status === "paused") { set({ busy: null }); log("设计任务已暂停"); }
        else if (watchingTaskId !== activeTaskId) { set({ busy: "暂停设计任务" }); await watchTask(activeTaskProjectId, activeTaskId); }
      } catch (error) { fail(error); }
    },
    cancelAgent: async () => {
      const { activeTaskId, activeTaskProjectId } = get();
      if (!activeTaskId || !activeTaskProjectId || get().taskCancelRequested) return;
      try {
        const task = taskSchema.parse(await request(`/projects/${activeTaskProjectId}/tasks/${activeTaskId}/cancel`, { method: "POST" }));
        set({ taskStatus: task.status, taskStage: task.stage, taskCancelRequested: task.cancel_requested });
        if (task.status === "cancelled" && watchingTaskId !== activeTaskId) await watchTask(activeTaskProjectId, activeTaskId);
        else if (watchingTaskId !== activeTaskId) { set({ busy: "取消设计任务" }); await watchTask(activeTaskProjectId, activeTaskId); }
      } catch (error) { fail(error); }
    },
    resumeAgent: async () => {
      const { activeTaskId, activeTaskProjectId } = get();
      if (!activeTaskId || !activeTaskProjectId || get().busy) return;
      if (get().pendingChanges.length) {
        fail(new Error("请先保存或放弃待保存修改，再恢复 AI 任务"));
        return;
      }
      set({ busy: "恢复设计任务" });
      try {
        const task = taskSchema.parse(await request(`/projects/${activeTaskProjectId}/tasks/${activeTaskId}/resume`, { method: "POST" }));
        set({ taskStatus: task.status, taskStage: task.stage, taskCancelRequested: false, taskPauseRequested: false });
        await watchTask(activeTaskProjectId, activeTaskId);
      } catch (error) { fail(error); set({ busy: null }); }
    },
  };
});
