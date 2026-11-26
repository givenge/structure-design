import { authorSketchArc } from "./sketchGeometry";
import { describe, expect, it } from "vitest";
import { manufacturingFixture } from "./materials.fixture";
import { projectFixture } from "./schema.fixture";
import { parseProject, sketchSchema } from "./schema";

const project = (profile: "circle" | "arc") => {
  const value = projectFixture();
  value.geometry = null; value.checks = [];
  value.step_imports = [{ import_id: "import", original_name: "synthetic.step", sha256: "a".repeat(64), file_name: "step-import.step",
    source_version: 1, size: 1, source_units: ["MM"], assumed_unit: "MM", unit_assumed: false }];
  value.part_definitions = [{ definition_id: "cnc", name: "CNC", kind: "manufactured", source_part_id: null,
    source_feature_ids: [], import_id: "import", source_node_id: "node", source_has_geometry: true,
    manufacturing: manufacturingFixture(), datums: [] }];
  value.instances = [{ instance_id: "cnc-instance", definition_id: "cnc", name: "CNC",
    pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
  value.features.push({ feature_id: "cut", name: "切孔", type: "cut", parameters: { sketch_id: "profile", length: 4, reverse: false },
    depends_on: [], target_definition_id: "cnc", suppressed: false, status: "valid", diagnostics: [],
    created_at: value.created_at, modified_at: value.created_at });
  value.sketches = [sketchSchema.parse({ sketch_id: "profile", name: "直径", plane: "XY", origin: [0, 0, 0],
    entities: profile === "circle" ? [
      { entity_id: "curve", type: "circle", center: [0, 0], radius: 5, construction: false },
    ] : [
      authorSketchArc({ entity_id: "curve", type: "arc", start: [5, 0], through: [0, 5], end: [-5, 0], construction: false }),
      { entity_id: "chord", type: "line", start: [-5, 0], end: [5, 0], construction: false },
    ], constraints: [{ constraint_id: "diameter", driving: true, kind: "diameter", entity_ids: ["curve"], value: 10, positions: null },
      ...(profile === "arc" ? [
        { constraint_id: "join-a", driving: true, kind: "coincident", entity_ids: ["curve", "chord"], value: null, positions: null },
        { constraint_id: "join-b", driving: true, kind: "coincident", entity_ids: ["chord", "curve"], value: null, positions: null },
      ] : [])], created_at: value.created_at, modified_at: value.created_at })];
  value.drawing_annotations = [{ annotation_id: "size", sketch_id: "profile", constraint_id: "diameter",
    kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "用户指定 ±0.1 mm" }];
  return value;
};

describe("circular dimension tolerance contract", () => {
  it.each(["circle", "arc"] as const)("keeps the original %s driving tolerance when a reference is added", (profile) => {
    const input = project(profile);
    input.sketches[0].constraints.push({ constraint_id: "ref", kind: "length", entity_ids: ["curve"], value: null, positions: null, driving: false });
    expect(parseProject(input).drawing_annotations[0].constraint_id).toBe("diameter");
    input.drawing_annotations[0].constraint_id = "ref";
    expect(() => parseProject(input)).toThrow();
  });
  it("rejects turning an annotated driving size into a reference", () => {
    const input = project("circle");
    input.sketches[0].constraints[0] = { ...input.sketches[0].constraints[0], driving: false, value: null };
    expect(() => parseProject(input)).toThrow();
  });
  it.each(["circle", "arc"] as const)("keeps D10 and D12 ±0.1mm on the supported XY %s target", (profile) => {
    const input = project(profile);
    for (const diameter of [10, 12]) {
      input.sketches[0].constraints[0].value = diameter;
      expect(parseProject(input).drawing_annotations[0]).toMatchObject({ constraint_id: "diameter", value: 0.1, kind: "linear" });
    }
  });
  it("compares circle radius and diameter constraints by equivalent radius without scaling tolerance amplitude", () => {
    const input = project("circle");
    input.sketches[0].constraints.push({ constraint_id: "radius", driving: true, kind: "radius", entity_ids: ["curve"], value: 5, positions: null });
    input.drawing_annotations.push({ ...input.drawing_annotations[0], annotation_id: "radius-tolerance", constraint_id: "radius" });
    expect(parseProject(input).drawing_annotations.map((item) => item.value)).toEqual([0.1, 0.1]);
    input.sketches[0].constraints[1].value = 10;
    expect(() => parseProject(input)).toThrow();
  });
  it("treats radius and diameter as the same radial class in an arc profile", () => {
    const input = project("arc");
    input.sketches[0].constraints.push({ constraint_id: "radius", driving: true, kind: "radius", entity_ids: ["curve"], value: 5, positions: null });
    expect(() => parseProject(input)).toThrow();
  });
  it.each(["fixed", "concentric", "construction"] as const)("does not open manufacturing tolerance for a %s-related circle", (mode) => {
    const input = project("circle"), sketch = input.sketches[0];
    if (mode === "fixed") sketch.constraints.push({ constraint_id: "fixed", driving: true, kind: "fixed", entity_ids: ["curve"], value: null, positions: null });
    else {
      sketch.entities.push({ entity_id: "reference", type: "circle", center: [0, 0], radius: 2, construction: true });
      sketch.constraints.push(mode === "concentric"
        ? { constraint_id: "center", driving: true, kind: "concentric", entity_ids: ["curve", "reference"], value: null, positions: null }
        : { constraint_id: "reference-radius", driving: true, kind: "radius", entity_ids: ["reference"], value: 2, positions: null });
    }
    expect(() => parseProject(input)).toThrow();
  });
  it.each(["XZ", "YZ", "multiwire"] as const)("does not expand diameter tolerance to %s", (mode) => {
    const input = project("circle");
    if (mode === "multiwire") input.sketches[0].entities.push({ entity_id: "other", type: "circle", center: [20, 0], radius: 2, construction: false });
    else input.sketches[0].plane = mode;
    expect(() => parseProject(input)).toThrow();
  });
  it("does not reinterpret diameter as angular tolerance", () => {
    const input = project("circle");
    input.drawing_annotations[0].kind = "angular";
    expect(() => parseProject(input)).toThrow();
  });
});
