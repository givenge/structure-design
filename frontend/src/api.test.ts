import { authorSketchArc } from "./sketchGeometry";
import { afterEach, describe, expect, it, vi } from "vitest";
import { manufacturingFixture } from "./materials.fixture";
import { bomFixture } from "./bom.fixture";
import { projectFixture } from "./schema.fixture";
import { sketchSchema, type SketchPreview } from "./schema";
afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});
describe("session and API errors", () => {
  it("uses only the token returned by an explicit login", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ ok: true })));
    vi.stubGlobal("fetch", fetcher);
    const { request, setSessionToken } = await import("./api");
    setSessionToken("test-session");
    await request("/projects", {
      method: "POST",
      body: JSON.stringify({ name: "test" }),
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/projects");
    expect(
      (fetcher.mock.calls[0][1].headers as Headers).get("X-Session-Token"),
    ).toBe("test-session");
  });
  it("uploads STEP bytes to the current project revision without JSON encoding", async () => {
    const payload = { project: { id: "p1", current_version: 4 } };
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(payload)));
    vi.stubGlobal("fetch", fetcher);
    const file = new Blob(["ISO-10303-21;"]);
    const { importStep, setSessionToken } = await import("./api");
    setSessionToken("upload-session");
    await expect(importStep("assembly model.step", file, "INCH", { id: "p/1", current_version: 3 })).resolves.toEqual(payload);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/projects/p%2F1/imports/step?expected_version=3&filename=assembly+model.step&unit=INCH");
    expect(fetcher.mock.calls[0][1].body).toBe(file);
    expect((fetcher.mock.calls[0][1].headers as Headers).get("Content-Type")).toBe("application/step");
    expect((fetcher.mock.calls[0][1].headers as Headers).get("X-Session-Token")).toBe("upload-session");
  });
  it("uploads the JSON file unchanged through the authenticated import route", async () => {
    const payload = { id: "imported-project", current_version: 1 };
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(payload)));
    vi.stubGlobal("fetch", fetcher);
    const file = new Blob(['{"schema_version":"1.0","project":{},"step_files":[]}']);
    const { importJson, setSessionToken } = await import("./api");
    setSessionToken("json-upload-session");
    await expect(importJson(file)).resolves.toEqual(payload);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/projects/imports/json");
    expect(fetcher.mock.calls[0][1].method).toBe("POST");
    expect(fetcher.mock.calls[0][1].body).toBe(file);
    expect((fetcher.mock.calls[0][1].headers as Headers).get("Content-Type")).toBe("application/json");
    expect((fetcher.mock.calls[0][1].headers as Headers).get("X-Session-Token")).toBe("json-upload-session");
  });
  it.each([[0, "不能为空"], [150 * 1024 * 1024 + 1, "不能超过 150 MiB"]])(
    "rejects invalid JSON file size %i before uploading", async (size, message) => {
      const fetcher = vi.fn();
      vi.stubGlobal("fetch", fetcher);
      const { importJson } = await import("./api");
      await expect(importJson({ size } as Blob)).rejects.toThrow(String(message));
      expect(fetcher).not.toHaveBeenCalled();
    },
  );
  it("creates a session through the explicit login endpoint and stores the returned token", async () => {
    const user = { id: "u1", username: "admin", is_admin: true, created_at: "2026-10-19T00:00:00Z" };
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ token: "signed-in", user })))
      .mockResolvedValueOnce(new Response(JSON.stringify(user)));
    vi.stubGlobal("fetch", fetcher);
    const { authenticate, currentUser } = await import("./api");
    await expect(authenticate("admin", "CorrectHorseBatteryStaple42!", false)).resolves.toEqual(user);
    await expect(currentUser()).resolves.toEqual(user);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/auth/login");
    expect((fetcher.mock.calls[1][1].headers as Headers).get("X-Session-Token")).toBe("signed-in");
  });
  it("reports a service outage instead of an empty error when proxy returns no JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(new Response("", { status: 502 })),
    );
    const { request, ServiceUnavailableError } = await import("./api");
    await expect(request("/projects")).rejects.toBeInstanceOf(
      ServiceUnavailableError,
    );
  });
  it("keeps deterministic CAD validation errors readable", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response(
            JSON.stringify({
              detail: {
                code: "geometry_failure",
                message: "壳体没有有效内腔",
                diagnostics: ["shell: STEP roundtrip bounds differ"],
              },
            }),
            { status: 422 },
          ),
        ),
    );
    const { request } = await import("./api");
    await expect(request("/projects")).rejects.toThrow(
      "壳体没有有效内腔\nshell: STEP roundtrip bounds differ",
    );
  });
  it("keeps version conflicts identifiable so staged edits can reload the current version", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(
      JSON.stringify({ detail: { code: "version_conflict", message: "版本已在其他操作中更新" } }),
      { status: 409 },
    )));
    const { request, VersionConflictError } = await import("./api");
    await expect(request("/projects/p1/tools", { method: "POST", body: "{}" }))
      .rejects.toBeInstanceOf(VersionConflictError);
  });
  it("clears an expired session and requires an explicit login", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: { message: "会话已过期" } }), { status: 401 }));
    vi.stubGlobal("fetch", fetcher);
    const { request, setSessionToken, AuthenticationError } = await import("./api");
    setSessionToken("old");
    await expect(
      request("/projects", { method: "POST", body: "{}" }),
    ).rejects.toBeInstanceOf(AuthenticationError);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect((fetcher.mock.calls[0][1].headers as Headers).get("X-Session-Token")).toBe("old");
  });
});

describe("current material and process catalogs", () => {
  it("loads material snapshots through the authenticated current route", async () => {
    const materials = [manufacturingFixture().material];
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(materials)));
    vi.stubGlobal("fetch", fetcher);
    const { loadMaterialCatalog, setSessionToken } = await import("./api");
    setSessionToken("session");
    await expect(loadMaterialCatalog()).resolves.toEqual(materials);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/catalog/materials");
    expect((fetcher.mock.calls[0][1].headers as Headers).get("X-Session-Token")).toBe("session");
  });

  it("keeps the process catalog route and preserves actual CAD capability", async () => {
    const processes = [{ process: "cnc", name: "CNC", scope: "三轴铣削/钻孔", cad_support: "cnc_3axis_milling_drilling" }];
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(processes)));
    vi.stubGlobal("fetch", fetcher);
    const { loadProcessCatalog, setSessionToken } = await import("./api");
    setSessionToken("current");
    await expect(loadProcessCatalog()).resolves.toEqual(processes);
    expect(fetcher.mock.calls.map((call) => call[0])).toEqual(["/api/v1/catalog/processes"]);
  });

  it("rejects a material response that drops provenance", async () => {
    const material = manufacturingFixture().material;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(JSON.stringify([{ ...material, source: { ...material.source, sha256: null } }]))));
    const { loadMaterialCatalog, setSessionToken } = await import("./api");
    setSessionToken("session");
    await expect(loadMaterialCatalog()).rejects.toThrow();
  });
});

describe("versioned BOM client", () => {
  it("keeps the encoded project and explicit BOM version", async () => {
    const bom = { ...bomFixture(), project_id: "project/测试" };
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(bom)));
    vi.stubGlobal("fetch", fetcher);
    const { loadBom, setSessionToken } = await import("./api");
    setSessionToken("current");
    await expect(loadBom(bom.project_id, 2)).resolves.toEqual(bom);
    const path = `/api/v1/projects/${encodeURIComponent(bom.project_id)}/bom?version=2`;
    expect(fetcher.mock.calls.map((call) => call[0])).toEqual([path]);
  });

  it.each([{ project_id: "other" }, { design_version: 3 }, { total_mass_g: 10 }, { mass_complete: false }])("rejects mismatched or inconsistent BOM responses %j", async (patch) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ ...bomFixture(), ...patch }))));
    const { loadBom, setSessionToken } = await import("./api");
    setSessionToken("session");
    await expect(loadBom("synthetic-project", 2)).rejects.toThrow();
  });

  it.each([0, -1, 1.5, Infinity, NaN])("rejects invalid version %s before any request", async (version) => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const { loadBom } = await import("./api");
    await expect(loadBom("synthetic-project", version)).rejects.toThrow("正整数");
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("version-bound sketch preview", () => {
  const sketch = sketchSchema.parse({
    sketch_id: "profile", name: "预览轮廓", plane: "XZ", origin: [1, 2, 3],
    entities: [{ entity_id: "edge", type: "line", start: [0, 0], end: [10, 1], construction: false }],
    constraints: [{ constraint_id: "horizontal", driving: true, kind: "horizontal", entity_ids: ["edge"], value: null, positions: null }],
    created_at: "2026-11-02T00:00:00Z", modified_at: "2026-11-02T00:00:00Z",
  });
  const preview = (): SketchPreview => ({
    source_version: 1,
    report: { sketch_id: "profile", plane: "XZ", origin: [1, 2, 3], plane_frame: null,
      datum_definition_id: null, datum_id: null, status: "underconstrained", degrees_of_freedom: 3,
      redundant_constraints: 0, entity_count: 1, constraint_count: 1, wire_count: 1, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] },
    entities: [{ entity_id: "edge", type: "line", start: [0, 0.5], end: [10, 0.5], construction: false }],
  });
  const respond = (result = preview()) => {
    const project = { ...projectFixture(), id: "project/1" };
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ project, result })));
    vi.stubGlobal("fetch", fetcher);
    return fetcher;
  };
  it.each([["horizontal_distance", -6], ["vertical_distance", 0]] as const)("transports signed %s and the original A/B parameter order", async (kind, value) => {
    const source = sketchSchema.parse({ ...sketch, entities: [
      { entity_id: "point", type: "point", position: [2, 3], construction: true },
      { entity_id: "line", type: "line", start: [0, 0], end: [8, 6], construction: true },
    ], constraints: [{ constraint_id: "axis", driving: true, kind, entity_ids: ["line", "point"], value, positions: [0.75, 0.25] }] });
    const original = structuredClone(source), result = preview();
    result.report.entity_count = 2; result.report.degrees_of_freedom = 5;
    result.report.wire_count = 0; result.entities = structuredClone(source.entities);
    const fetcher = respond(result);
    const { previewSketch } = await import("./api");
    await expect(previewSketch("project/1", 1, source)).resolves.toEqual(result);
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({ tool: "preview_sketch", expected_version: 1, arguments: { sketch: original } });
    expect(source).toEqual(original);
  });
  it.each(["concentric", "diameter"] as const)("circular preview transports %s and preserves solved curve identity", async (kind) => {
    const source = sketchSchema.parse({ ...sketch, entities: [
      { entity_id: "ref", type: "circle", center: [4, 5], radius: 2, construction: true },
      authorSketchArc({ entity_id: "arc", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: false }),
    ], constraints: [{ constraint_id: "relation", driving: true, kind, entity_ids: kind === "concentric" ? ["arc", "ref"] : ["arc"],
      value: kind === "diameter" ? 14 : null, positions: null }] });
    const original = structuredClone(source);
    const result = preview();
    result.report.entity_count = 2; result.report.degrees_of_freedom = kind === "concentric" ? 6 : 7;
    result.entities = [source.entities[0], authorSketchArc({ entity_id: "arc", type: "arc", start: [11, 5], through: [4, 12], end: [-3, 5], construction: false })];
    const fetcher = respond(result);
    const { previewSketch } = await import("./api");
    await expect(previewSketch("project/1", 1, source)).resolves.toEqual(result);
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({ tool: "preview_sketch", expected_version: 1, arguments: { sketch: source } });
    expect(source).toEqual(original);
  });
  it.each(["midpoint", "point_on_line"] as const)("sends null-valued %s and keeps solved point identities", async (kind) => {
    const source = sketchSchema.parse({ ...sketch, entities: [...sketch.entities,
      { entity_id: "reference", type: "point", position: [2, 3], construction: true }],
      constraints: [{ constraint_id: "relation", driving: true, kind, entity_ids: ["edge", "reference"], value: null, positions: null }] });
    const result = preview();
    result.report.entity_count = 2; result.report.degrees_of_freedom = kind === "midpoint" ? 4 : 5;
    result.entities.push({ entity_id: "reference", type: "point", position: [kind === "midpoint" ? 5 : 12, 0.5], construction: true });
    const fetcher = respond(result);
    const { previewSketch } = await import("./api");
    await expect(previewSketch("project/1", 1, source)).resolves.toEqual(result);
    expect(JSON.parse(fetcher.mock.calls[0][1].body).arguments.sketch.constraints[0]).toEqual(source.constraints[0]);
    expect(source.entities[1]).toMatchObject({ position: [2, 3] });
  });
  it("sends the immutable draft, revision, session and abort signal without changing project state", async () => {
    const fetcher = respond(), controller = new AbortController();
    const { previewSketch, setSessionToken } = await import("./api");
    setSessionToken("preview-session");
    await expect(previewSketch("project/1", 1, sketch, controller.signal)).resolves.toEqual(preview());
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/projects/project%2F1/tools");
    const init = fetcher.mock.calls[0][1];
    expect(JSON.parse(init.body)).toEqual({ tool: "preview_sketch", expected_version: 1, arguments: { sketch } });
    expect(init.signal).toBe(controller.signal);
    expect((init.headers as Headers).get("X-Session-Token")).toBe("preview-session");
    expect(sketch.entities[0]).toMatchObject({ start: [0, 0], end: [10, 1] });
  });
  it.each(["valid", "missing", "type", "construction", "duplicate"])("validates solved reference point identity: %s", async (change) => {
    const source = sketchSchema.parse({ ...sketch, entities: [...sketch.entities,
      { entity_id: "reference", type: "point", position: [2, 3], construction: true }] });
    const result = preview();
    result.report.entity_count = 2;
    result.entities.push({ entity_id: "reference", type: "point", position: [4, 5], construction: true });
    if (change === "missing") result.entities.pop();
    if (change === "type") result.entities[1] = { entity_id: "reference", type: "line", start: [4, 5], end: [6, 5], construction: true };
    if (change === "construction") Object.assign(result.entities[1], { construction: false });
    if (change === "duplicate") result.entities[0] = result.entities[1];
    const fetcher = respond(result);
    const { previewSketch } = await import("./api");
    if (change === "valid") {
      await expect(previewSketch("project/1", 1, source)).resolves.toMatchObject({ entities: [
        result.entities[0], { entity_id: "reference", type: "point", position: [4, 5], construction: true }] });
      expect(JSON.parse(fetcher.mock.calls[0][1].body).arguments.sketch.entities[1]).toEqual(source.entities[1]);
      expect(source.entities[1]).toMatchObject({ position: [2, 3] });
    } else await expect(previewSketch("project/1", 1, source)).rejects.toThrow();
  });
  it.each(["version", "sketch", "plane", "origin", "datum", "count", "entity", "construction", "duplicate", "degenerate"])(
    "rejects a mismatched or invalid %s in the solver response", async (change) => {
      const result = preview();
      if (change === "version") result.source_version = 2;
      if (change === "sketch") result.report.sketch_id = "other";
      if (change === "plane") result.report.plane = "XY";
      if (change === "origin") result.report.origin[0] = 99;
      if (change === "datum") result.report.datum_id = "other";
      if (change === "count") result.report.constraint_count = 2;
      if (change === "entity") result.entities[0].entity_id = "other";
      if (change === "construction") result.entities[0].construction = true;
      if (change === "duplicate") result.entities.push(result.entities[0]);
      if (change === "degenerate" && result.entities[0].type === "line") result.entities[0].end = result.entities[0].start;
      respond(result);
      const { previewSketch } = await import("./api");
      await expect(previewSketch("project/1", 1, sketch)).rejects.toThrow();
    },
  );
  it("returns conflict diagnostics with no solved geometry and rejects failed results that contain geometry", async () => {
    const result = preview();
    result.report.status = "contradictory";
    result.report.diagnostics = ["约束冲突"];
    result.entities = [];
    respond(result);
    const { previewSketch } = await import("./api");
    await expect(previewSketch("project/1", 1, sketch)).resolves.toMatchObject({ report: { status: "contradictory" }, entities: [] });
    respond({ ...result, entities: preview().entities });
    await expect(previewSketch("project/1", 1, sketch)).rejects.toThrow("不能包含求解实体");
  });
  it("rejects a different response project and invalid request versions", async () => {
    respond();
    const { previewSketch, VersionConflictError } = await import("./api");
    await expect(previewSketch("other-project", 1, sketch)).rejects.toBeInstanceOf(VersionConflictError);
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    await expect(previewSketch("project/1", 0, sketch)).rejects.toThrow("正整数");
    expect(fetcher).not.toHaveBeenCalled();
  });
  it("keeps a cancelled preview distinct from a service failure", async () => {
    const controller = new AbortController();
    controller.abort();
    const error = new DOMException("Cancelled", "AbortError");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValueOnce(error));
    const { previewSketch } = await import("./api");
    await expect(previewSketch("project/1", 1, sketch, controller.signal)).rejects.toBe(error);
  });
});

describe("per-part CAD export client", () => {
  it.each([["part-fdm-stl", "fdm-stl", "stl"], ["part-cnc-step", "cnc-step", "step"],
    ["part-sheet-dxf", "sheet-dxf", "dxf"]])(
    "downloads a versioned %s with the session token", async (format, route, extension) => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(new Blob(["CAD file"]), { status: 200 }));
    const anchor = { href: "", download: "", click: vi.fn() };
    const createObjectURL = vi.fn(() => "blob:part-cad");
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal("document", { createElement: vi.fn(() => anchor) });
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL: vi.fn() });
    const { download, setSessionToken } = await import("./api");
    setSessionToken("part-session");
    await download("project/1", 4, format, "instance_1");
    expect(fetcher.mock.calls[0][0]).toBe(`/api/v1/projects/project%2F1/parts/instance_1/export/${route}?version=4`);
    expect((fetcher.mock.calls[0][1].headers as Record<string, string>)["X-Session-Token"]).toBe("part-session");
    expect(anchor.download).toBe(`instance_1-v4.${extension}`);
    expect(anchor.click).toHaveBeenCalledOnce();
    expect(createObjectURL).toHaveBeenCalledOnce();
  });

  it("requires an instance ID before requesting a part export", async () => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const { download } = await import("./api");
    await expect(download("project", 1, "part-fdm-stl")).rejects.toThrow("零件实例标识");
    await expect(download("project", 1, "part-cnc-step")).rejects.toThrow("零件实例标识");
    await expect(download("project", 1, "part-sheet-dxf")).rejects.toThrow("零件实例标识");
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("engineering drawing export", () => {
  it("sends the optional general tolerance with the selected design revision", async () => {
    const drawingSha256 = "a".repeat(64);
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(new Blob(["%PDF"]), {
      status: 200, headers: { "X-Drawing-Content-SHA256": drawingSha256 },
    }));
    const anchor = { href: "", download: "", click: vi.fn() };
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal("document", { createElement: vi.fn(() => anchor) });
    vi.stubGlobal("URL", { createObjectURL: vi.fn(() => "blob:drawing"), revokeObjectURL: vi.fn() });
    const { download } = await import("./api");
    await expect(download("project/1", 4, "pdf", undefined, 0.2)).resolves.toBe(drawingSha256);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/projects/project%2F1/export/pdf?version=4&tolerance_mm=0.2");
    expect(anchor.download).toBe("design-v4.pdf");
  });
});

describe("version-bound static result field", () => {
  it("parses the authenticated CalculiX surface field and rejects invalid buffers", async () => {
    const vertexCount = 4, triangleCount = 1;
    const field = new ArrayBuffer(12 + vertexCount * 28 + triangleCount * 12);
    const view = new DataView(field);
    for (const [index, value] of [...new TextEncoder().encode("SDF1")].entries()) view.setUint8(index, value);
    view.setUint32(4, vertexCount, true); view.setUint32(8, triangleCount, true);
    let offset = 12;
    for (const value of [0, 0, 0, 0.1, 0, 0, 0, 0.1, 0, 0, 0, 0.1]) { view.setFloat32(offset, value, true); offset += 4; }
    offset += vertexCount * 12;
    for (const value of [10, 20, 30, 40]) { view.setFloat32(offset, value, true); offset += 4; }
    for (const value of [0, 1, 2]) { view.setUint32(offset, value, true); offset += 4; }
    const material = manufacturingFixture().material;
    const request = {
      expected_version: 3, instance_id: "bar",
      regions: [
        { region_id: "support", name: "fixed", origin_mm: [0, 0, 0], normal: [-1, 0, 0] },
        { region_id: "load", name: "load", origin_mm: [100, 0, 0], normal: [1, 0, 0] },
      ],
      boundaries: [
        { boundary_id: "fixed", region_id: "support", kind: "fixed", displacement_mm: null,
          pressure_pa: null, force_n: null, moment_nm: null },
        { boundary_id: "force", region_id: "load", kind: "force", displacement_mm: null,
          pressure_pa: null, force_n: [100, 0, 0], moment_nm: null },
      ],
      target_element_size_mm: 5, minimum_thickness_mm: null, thickness_axis: null,
      elements_through_thickness: 3, isotropic_assumption_confirmed: false,
    };
    const run = {
      analysis_type: "static", run_id: "run", project_id: "project/1", user_id: "user", design_version: 3,
      status: "completed", request, input_sha256: "a".repeat(64), material_revisions: { bar: "R1" },
      result: {
        protocol_version: "1", solver: "CalculiX 2.23", design_version: 3, instance_id: "bar",
        material_id: material.material_id, material_revision: material.revision, material_source: material.source,
        data_scope: "bulk", test_conditions: "test",
        mesh: { gmsh_version: "4.15.2", element_type: "C3D10", node_count: 4, element_count: 1,
          estimated_element_count: 24, minimum_scaled_jacobian: 0.5, target_element_size_m: 0.005,
          elements_through_thickness: 3, thickness_projection_span_m: null, maximum_element_projection_m: null,
          regions: { support: { surface_count: 1, area_m2: 0.001 }, load: { surface_count: 1, area_m2: 0.001 } } },
        converged: true, increments: 1, maximum_displacement_m: 0.01, maximum_von_mises_pa: 40,
        allowable_stress_pa: null, allowable_source: null, safety_factor: null,
        reactions: [{ region_id: "support", force_n: [-100, 0, 0], moment_nm: [0, 0, 0] }],
        force_balance_relative_error: 0, moment_balance_relative_error: 0,
        field_file: { file_name: "field.bin", size: field.byteLength, sha256: "b".repeat(64),
          vertex_count: 4, triangle_count: 1, minimum_von_mises_pa: 10, maximum_von_mises_pa: 40,
          maximum_displacement_m: 0.01 }, diagnostics: [],
      }, error: null, stale: false, created_at: "2026-10-20T00:00:00Z", updated_at: "2026-10-20T00:00:01Z",
    };
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(field, { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(run), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    const { loadStaticField, setSessionToken } = await import("./api");
    setSessionToken("analysis-session");
    const parsed = await loadStaticField("project/1", "run");
    expect(parsed.positions_mm.slice(0, 6)).toEqual(new Float32Array([0, 0, 0, 100, 0, 0]));
    expect(parsed.triangle_indices).toEqual(new Uint32Array([0, 1, 2]));
    expect(parsed.von_mises_pa).toEqual(new Float32Array([10, 20, 30, 40]));
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/projects/project%2F1/analyses/static/run/field");
    expect((fetcher.mock.calls[0][1].headers as Record<string, string>)["X-Session-Token"]).toBe("analysis-session");
    const bad = vi.fn().mockResolvedValueOnce(new Response(new ArrayBuffer(12), { status: 200 }));
    vi.stubGlobal("fetch", bad);
    await expect(loadStaticField("project/1", "run")).rejects.toThrow("标识无效");
  });
});
