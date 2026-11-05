import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
vi.mock("./api", async (original) => ({ ...(await original<typeof import("./api")>()), request: vi.fn() }));
import { request } from "./api";
import { useDesign } from "./store";
import { brepReferenceSchema, drawingAnnotationSchema, parseProject, type DrawingAnnotation } from "./schema";
import { projectFixture } from "./schema.fixture";
import { DrawingAnnotationsDialog } from "./App";

const origin = { project_id: "source-project", design_version: 3 };
const brep = (version = 3, context: unknown = origin) => ({
  annotation_id: "imported-position", brep_part_id: "part-shell", brep_reference_id: `brep_${"d".repeat(64)}`,
  brep_design_version: version, brep_source_key: `topo_${"e".repeat(64)}`,
  ...(context === undefined ? {} : { topology_origin: context }),
  kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "明确位置公差",
});
const parameter = (context?: unknown) => ({
  annotation_id: "parameter-tolerance", feature_id: "shell", parameter: "height",
  ...(context === undefined ? {} : { topology_origin: context }),
  kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "用户明确要求",
});
function imported(annotation: unknown, version = 1) {
  return { ...projectFixture(), current_version: version, geometry: null, checks: [], drawing_annotations: [annotation] };
}
function current(annotation: unknown) {
  const project = projectFixture();
  project.geometry!.parts[0].topology_refs = [brepReferenceSchema.parse({
    reference_id: `brep_${"d".repeat(64)}`, fingerprint: "f".repeat(64), kind: "face", geometry_type: "PLANE",
    point_mm: [0, 0, 40], normal: [0, 0, 1], area_mm2: 15000, length_mm: null,
    design_version: 1, selectable: true, source_keys: [`topo_${"e".repeat(64)}`], source_status: "unique",
  })];
  project.geometry!.parts[0].mesh.triangle_reference_indices = [0];
  return { ...project, drawing_annotations: [annotation] };
}

beforeEach(() => {
  vi.resetAllMocks();
  const entries = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => { entries.set(key, value); }, removeItem: (key: string) => { entries.delete(key); } });
  const project = projectFixture();
  useDesign.setState({ project, projects: [{ id: project.id, name: project.name, current_version: 1, role: "owner" }],
    user: { id: "author", username: "designer", is_admin: true, created_at: project.created_at },
    busy: null, error: null, pendingChanges: [], pendingProjectId: null, pendingBaseVersion: null, pendingIdempotencyKey: null,
    draftUserId: null, draftStorageRevision: null, draftUndoStack: [], draftRedoStack: [],
    draftNotice: null, draftPersistenceError: null, undoStack: [], redoStack: [] });
});
afterEach(() => vi.unstubAllGlobals());

describe("drawing annotation topology origin", () => {
  it.each([undefined, null])("keeps ordinary parameter annotation compatibility for context=%s", (context) => {
    expect(drawingAnnotationSchema.parse(parameter(context))).toMatchObject({ feature_id: "shell", parameter: "height" });
  });
  it("retains the exact foreign project context and original B-rep target", () => {
    expect(drawingAnnotationSchema.parse(brep())).toMatchObject(brep());
  });
  it.each([{ project_id: "", design_version: 3 }, { project_id: "source", design_version: 0 },
    { project_id: "source", design_version: 3, extra: true }])("rejects malformed origin %#", (context) => {
    expect(drawingAnnotationSchema.safeParse(brep(3, context)).success).toBe(false);
  });
  it("rejects topology origin on a parameter annotation", () => {
    expect(drawingAnnotationSchema.safeParse(parameter(origin)).success).toBe(false);
  });
  it.each([[3, 1, 3], [1, 1, 3], [2, 4, 3]])("retains foreign B-rep v%s in project v%s with source v%s", (referenceVersion, currentVersion, sourceVersion) => {
    const annotation = brep(referenceVersion, { ...origin, design_version: sourceVersion });
    expect(parseProject(imported(annotation, currentVersion)).drawing_annotations[0]).toMatchObject(annotation);
  });
  it("keeps old IDs and versions when imported geometry cannot recover the source", () => {
    const parsed = parseProject(imported(brep()));
    expect(parsed.current_version).toBe(1); expect(parsed.geometry).toBeNull();
    expect(parsed.drawing_annotations[0]).toMatchObject({ topology_origin: origin,
      brep_part_id: "part-shell", brep_reference_id: brep().brep_reference_id, brep_design_version: 3, brep_source_key: brep().brep_source_key });
  });
  it("does not erase foreign context when an unrelated current reference ID happens to match", () => {
    expect(parseProject(current(brep(1))).drawing_annotations[0]).toMatchObject({ topology_origin: origin, brep_design_version: 1 });
  });
  it("requires a foreign project and a source revision at least as new as the retained target", () => {
    for (const context of [{ project_id: "project-test", design_version: 3 }, { ...origin, design_version: 2 }])
      expect(() => parseProject(imported(brep(3, context)))).toThrow();
  });
  it("does not let a missing origin make a future or missing current target valid", () => {
    for (const version of [3, 1]) {
      const { topology_origin: _origin, ...annotation } = brep(version);
      expect(() => parseProject(imported(annotation))).toThrow();
    }
  });
  it("allows the service to clear origin only with a valid current-version target", () => {
    expect(parseProject(current(brep(1, null))).drawing_annotations[0]).toMatchObject({ topology_origin: null, brep_design_version: 1 });
    expect(() => parseProject(imported(brep(1, null)))).toThrow();
  });
});

describe("new annotation input context", () => {
  it("refuses client-declared foreign context without staging or sending a request", async () => {
    expect(await useDesign.getState().addDrawingAnnotation(brep() as unknown as DrawingAnnotation)).toBe(false);
    expect(useDesign.getState().error).toContain("当前项目");
    expect(useDesign.getState().pendingChanges).toEqual([]); expect(request).not.toHaveBeenCalled();
  });
  it.each([undefined, null])("still stages an ordinary user annotation with context=%s", async (context) => {
    expect(await useDesign.getState().addDrawingAnnotation(parameter(context) as unknown as DrawingAnnotation)).toBe(true);
    expect(useDesign.getState().pendingChanges).toHaveLength(1);
    expect(useDesign.getState().pendingChanges[0]).toMatchObject({ tool: "add_drawing_annotation", arguments: { annotation: parameter(context) } });
  });
});

describe("imported annotation display", () => {
  function list(project: ReturnType<typeof parseProject>) {
    const html = renderToStaticMarkup(createElement(DrawingAnnotationsDialog, { project, topologySelection: null, onClose: () => {} }));
    return html.match(/<ul class="drawing-annotation-list">[\s\S]*?<\/ul>/)?.[0] ?? "";
  }
  it.each([[3, 1], [1, 1], [2, 4]])("shows foreign target v%s as invalid in project v%s", (referenceVersion, currentVersion) => {
    const html = list(parseProject(imported(brep(referenceVersion), currentVersion)));
    expect(html).toContain("来源项目 source-project · 源修订 v3 · 位置引用失效 · 需重新选择");
    expect(html).not.toContain("±0.1");
    expect(html).not.toContain("brep_"); expect(html).not.toContain("topo_");
    expect(html).toContain("移除");
  });
  it("shows recovered current targets as ordinary annotations", () => {
    const html = list(parseProject(current(brep(1, null))));
    expect(html).toContain("±0.1 mm");
    expect(html).not.toContain("需重新选择"); expect(html).not.toContain("来源项目");
  });
  it("keeps the existing stale local target notice", () => {
    const html = list(parseProject(imported(brep(1, null), 4)));
    expect(html).toContain("旧修订位置引用 · 需重新选择");
    expect(html).not.toContain("来源项目"); expect(html).not.toContain("±0.1");
  });
});
