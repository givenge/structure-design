import { parseProject, type Project, type Sketch, type SketchSolveReport } from "./schema";
export function sketchReportFixture(sketch: Sketch): SketchSolveReport {
  return { sketch_id: sketch.sketch_id, plane: sketch.plane, origin: sketch.origin,
    datum_definition_id: sketch.datum_definition_id, datum_id: sketch.datum_id, plane_frame: null,
    status: "underconstrained", degrees_of_freedom: 4, redundant_constraints: 0,
    entity_count: sketch.entities.length, constraint_count: sketch.constraints.length,
    wire_count: 0, closed_wire_count: 0, reference_dimensions: [], diagnostics: [] };
}
export function projectFixture(): Project {
  return parseProject({
    schema_version: "1.0",
    id: "project-test",
    name: "验证项目",
    template_id: "enclosure",
    design_brief: { request_text: "", extracted_requirements: [], clarification_questions: [], assumptions: [] },
    units: "mm",
    created_at: "2026-10-15T00:00:00Z",
    current_version: 1,
    status: "needs_review",
    spec: {
      product_category: "electronic_enclosure",
      process: "injection_molding",
      material: { name: "ABS", density_g_cm3: 1.04, price_per_kg: 3.2 },
      max_dimensions: { length: 160, width: 110, height: 45 },
      wall_range: { min: 1.2, max: 3.5 },
      min_clearance: 1,
      objectives: { mass: 0.6, cost: 0.15, space: 0.15, complexity: 0.1 },
      unknowns: [],
      confirmed_assumptions: [],
    },
    rule_set: {
      rule_set_id: "test-rules", version: "1.0", source: "test fixture",
      process: "injection_molding", material: "ABS", wall_range: { min: 1.2, max: 3.5 },
    },
    features: [
      {
        feature_id: "shell",
        name: "下壳",
        type: "shell",
        parameters: {
          length: 150,
          width: 100,
          height: 40,
          wall_thickness: 2,
          floor_thickness: 2,
          corner_radius: 4,
        },
        depends_on: [],
        status: "valid",
        diagnostics: [],
        created_at: "2026-10-15T00:00:00Z",
        modified_at: "2026-10-15T00:00:00Z",
      },
    ],
    assembly: [],
    history: [],
    checks: [
      {
        rule_id: "geometry.exact_solid",
        category: "geometry",
        status: "pass",
        severity: "info",
        feature_ids: ["shell"],
        position: null,
        message: "有效实体",
        suggestion: "",
        design_version: 1,
        rule_set_id: "test-rules",
        rule_set_version: "1.0",
      },
    ],
    geometry: {
      protocol_version: "1",
      design_version: 1,
      status: "success",
      kernel: { name: "test-contract" },
      exact: { format: "B-rep", valid: true, solid_count: 1, volume_mm3: 1000 },
      parts: [
        {
          part_id: "part-shell",
          feature_ids: ["shell"],
          name: "下壳",
          kind: "manufactured",
          bbox: { min: [0, 0, 0], max: [150, 100, 40] },
          mesh: { vertices: [0, 0, 0, 1, 0, 0, 0, 1, 0], triangles: [0, 1, 2] },
        },
      ],
      bounding_box: { min: [0, 0, 0], max: [150, 100, 40] },
      diagnostics: [],
      recomputed_feature_ids: ["shell"],
    },
  });
}
