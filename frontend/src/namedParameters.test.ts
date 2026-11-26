import { describe, expect, it } from "vitest";
import { bindingKey, dimensionReference, insertDimensionReference, parameterTargets } from "./namedParameters";
import { namedParameterArgumentsSchema, namedParameterSchema, parseProject, sketchSchema } from "./schema";
import { projectFixture } from "./schema.fixture";
import { pendingChangeSchema } from "./draftHistory";

const args = { parameters: [{ name: "width", expression: "100 mm", unit: "mm" }], bindings: [
  { target: "feature", target_id: "shell", field: "width", expression: "width" },
] };

describe("named parameter contract", () => {
  it("keeps expression text and uses server values without a second evaluator", () => {
    const parameter = namedParameterSchema.parse({ ...args.parameters[0], expression: " 100 mm ", value: 100 });
    expect(parameter.expression).toBe(" 100 mm ");
    expect(parameter.value).toBe(100);
    const project = projectFixture();
    project.named_parameters = [parameter];
    project.parameter_bindings = namedParameterArgumentsSchema.parse(args).bindings;
    expect(parseProject(project).parameter_bindings).toEqual(args.bindings);
    expect(pendingChangeSchema.parse({ tool: "set_named_parameters", arguments: args, label: "修改命名参数" }).tool)
      .toBe("set_named_parameters");
  });
  it("rejects duplicate names, targets, invalid units, reserved names and nonfinite results", () => {
    expect(namedParameterArgumentsSchema.safeParse({ ...args, parameters: args.parameters.concat(args.parameters) }).success).toBe(false);
    expect(namedParameterArgumentsSchema.safeParse({ ...args, bindings: args.bindings.concat(args.bindings) }).success).toBe(false);
    for (const name of ["mm", "in", "lambda", "_unit_in", "_dimension_0", "True", "a-b", "width\n"])
      expect(namedParameterSchema.safeParse({ ...args.parameters[0], name }).success).toBe(false);
    expect(namedParameterSchema.safeParse({ ...args.parameters[0], unit: "kg" }).success).toBe(false);
    expect(namedParameterSchema.safeParse({ ...args.parameters[0], value: Infinity }).success).toBe(false);
    expect(namedParameterSchema.safeParse({ ...args.parameters[0], name: "inch" }).success).toBe(true);
  });
  it("offers numeric dimensions and driving constraints, excludes internal identity and reference dimensions", () => {
    const project = projectFixture();
    project.features[0].parameters.topology_design_version = 1;
    project.sketches = [sketchSchema.parse({ sketch_id: "profile", name: "截面", plane: "XY", origin: [0, 0, 0],
      created_at: project.created_at, modified_at: project.created_at, entities: [
      { entity_id: "rim", type: "circle", center: [0, 0], radius: 5, construction: false },
    ], constraints: [
      { constraint_id: "drive", kind: "radius", entity_ids: ["rim"], driving: true, value: 5, positions: null },
      { constraint_id: "ref", kind: "diameter", entity_ids: ["rim"], driving: false, value: null, positions: null },
    ] })];
    const targets = parameterTargets(project);
    expect(targets.some((target) => target.field === "width")).toBe(true);
    expect(targets.some((target) => target.field === "drive")).toBe(true);
    expect(targets.some((target) => ["topology_design_version", "ref"].includes(target.field))).toBe(false);
    for (const field of ["missing", "topology_design_version"])
      expect(() => parseProject({ ...project, parameter_bindings: [{ ...args.bindings[0], field }] })).toThrow();
    expect(bindingKey({ target: "feature", target_id: "a-b", field: "width" })).not.toBe(
      bindingKey({ target: "feature", target_id: "a", field: "b-width" }));
  });
  it("inserts stable dimension IDs into the selected arithmetic text without assigning values", () => {
    const feature = dimensionReference({ target: "feature", target_id: "left-root", field: "length" });
    const sketch = dimensionReference({ target: "sketch_constraint", target_id: "profile", field: "rim-radius" });
    expect(feature).toBe("${feature:left-root.length}");
    expect(sketch).toBe("${sketch:profile.rim-radius}");
    expect(insertDimensionReference("", feature)).toBe(feature);
    expect(insertDimensionReference("width / 2", sketch, 0, 5)).toBe(`${sketch} / 2`);
    expect(insertDimensionReference("width * ", feature)).toBe(`width * ${feature}`);
    expect(insertDimensionReference("x".repeat(512 - feature.length), feature)?.length).toBe(512);
    expect(insertDimensionReference("x".repeat(513 - feature.length), feature)).toBeNull();
    const parsed = namedParameterArgumentsSchema.parse({ parameters: [{ ...args.parameters[0], expression: feature }],
      bindings: [{ ...args.bindings[0], expression: `${sketch} / 2` }] });
    expect(parsed.parameters[0].expression).toBe(feature);
    expect(parsed.parameters[0].value).toBeNull();
    expect(parsed.bindings[0].expression).toBe(`${sketch} / 2`);
  });
  it("retains numeric binding targets on suppressed features", () => {
    const project = projectFixture();
    project.geometry = null; project.checks = [];
    Object.assign(project.features[0], { suppressed: true, status: "suppressed" });
    expect(parameterTargets(project).some((target) => target.target_id === "shell" && target.field === "width")).toBe(true);
    project.parameter_bindings = namedParameterArgumentsSchema.parse(args).bindings;
    expect(parseProject(project).parameter_bindings).toEqual(args.bindings);
  });
});
