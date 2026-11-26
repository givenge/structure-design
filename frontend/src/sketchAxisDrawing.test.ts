import { describe, expect, it } from "vitest";
import { manufacturingFixture } from "./materials.fixture";
import { projectFixture } from "./schema.fixture";
import { parseProject, sketchSchema } from "./schema";

const project = () => {
  const value = projectFixture(); value.geometry = null; value.checks = [];
  value.step_imports = [{ import_id: "import", original_name: "synthetic.step", sha256: "a".repeat(64), file_name: "step-import.step",
    source_version: 1, size: 1, source_units: ["MM"], assumed_unit: "MM", unit_assumed: false }];
  value.part_definitions = [{ definition_id: "cnc", name: "CNC", kind: "manufactured", source_part_id: null,
    source_feature_ids: [], import_id: "import", source_node_id: "node", source_has_geometry: true,
    manufacturing: manufacturingFixture(), datums: [] }];
  value.instances = [{ instance_id: "cnc-instance", definition_id: "cnc", name: "CNC",
    pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
  value.features.push({ feature_id: "cut", name: "切槽", type: "cut", parameters: { sketch_id: "profile", length: 4, reverse: false },
    depends_on: [], target_definition_id: "cnc", suppressed: false, status: "valid", diagnostics: [],
    created_at: value.created_at, modified_at: value.created_at });
  value.sketches = [sketchSchema.parse({ sketch_id: "profile", name: "轴向尺寸", plane: "XY", origin: [0, 0, 0],
    entities: [
      { entity_id: "bottom", type: "line", start: [0, 0], end: [20, 0], construction: false },
      { entity_id: "right", type: "line", start: [20, 0], end: [20, 10], construction: false },
      { entity_id: "top", type: "line", start: [20, 10], end: [0, 10], construction: false },
      { entity_id: "left", type: "line", start: [0, 10], end: [0, 0], construction: false },
      { entity_id: "guide", type: "point", position: [0, 0], construction: true },
    ], constraints: [
      { constraint_id: "x", kind: "horizontal_distance", entity_ids: ["right", "left"], value: -20, positions: [0.25, 0.75] },
      { constraint_id: "y", kind: "vertical_distance", entity_ids: ["top", "bottom"], value: -10, positions: [1, 0] },
      { constraint_id: "join", kind: "coincident", entity_ids: ["bottom", "right"], value: null, positions: null },
      { constraint_id: "direction", kind: "horizontal", entity_ids: ["bottom"], value: null, positions: null },
      { constraint_id: "anchor", kind: "fixed", entity_ids: ["guide"], value: null, positions: null },
    ], created_at: value.created_at, modified_at: value.created_at })];
  value.drawing_annotations = [{ annotation_id: "size", sketch_id: "profile", constraint_id: "x",
    kind: "linear", value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "用户指定 ±0.1 mm" }];
  return value;
};

describe("axis dimension manufacturing target contract", () => {
  it.each([-20, 0, 28])("keeps signed nominal %s with a positive ±mm tolerance and construction references", (nominal) => {
    const input = project(); input.sketches[0].constraints[0].value = nominal;
    const parsed = parseProject(input);
    expect(parsed.sketches[0].constraints[0]).toMatchObject({ value: nominal, entity_ids: ["right", "left"], positions: [0.25, 0.75] });
    expect(parsed.drawing_annotations[0].value).toBe(0.1);
  });
  it("supports the vertical axis target without widening old Euclidean distance", () => {
    const input = project(); input.drawing_annotations[0].constraint_id = "y";
    expect(parseProject(input).drawing_annotations[0].kind).toBe("linear");
    input.sketches[0].constraints[0].kind = "distance"; input.sketches[0].constraints[0].value = 20;
    input.drawing_annotations[0].constraint_id = "x";
    expect(() => parseProject(input)).toThrow();
  });
  it.each(["point", "construction", "XZ", "YZ", "duplicate", "hole", "angular"])("rejects unsupported axis manufacturing target %s", (mode) => {
    const input = project();
    if (mode === "point") input.sketches[0].constraints[0].entity_ids[1] = "guide";
    if (mode === "construction") input.sketches[0].entities[1].construction = true;
    if (mode === "XZ" || mode === "YZ") input.sketches[0].plane = mode;
    if (mode === "duplicate") input.features.push({ ...input.features.at(-1)!, feature_id: "other-cut" });
    if (mode === "hole") input.features.at(-1)!.type = "hole";
    if (mode === "angular") input.drawing_annotations[0].kind = "angular";
    expect(() => parseProject(input)).toThrow();
  });
});
