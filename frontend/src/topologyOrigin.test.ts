import { describe, expect, it } from "vitest";
import { featureSchema, parseProject } from "./schema";
import { projectFixture } from "./schema.fixture";

function importedSelection() {
  const project = projectFixture();
  project.part_definitions = [{ definition_id: "shell", name: "下壳", kind: "manufactured",
    source_part_id: "shell", source_feature_ids: ["shell"], source_has_geometry: false,
    import_id: null, source_node_id: null, manufacturing: null, datums: [] }];
  project.instances = [{ instance_id: "part-shell", definition_id: "shell", name: "下壳",
    pose: { translation_mm: [0, 0, 0], rotation_xyzw: [0, 0, 0, 1] }, parent_instance_id: null }];
  project.features.push(featureSchema.parse({
    ...project.features[0], feature_id: "round", type: "fillet", depends_on: ["shell"],
    topology_origin: { project_id: "source-project", design_version: 8 },
    parameters: { target_feature_id: "shell", size: 1, edge_set: "selected",
      edge_reference_id: `brep_${"a".repeat(64)}`, edge_fingerprint: "b".repeat(64),
      edge_part_id: "part-shell", topology_design_version: 7, edge_source_key: `topo_${"c".repeat(64)}` },
  }));
  return project;
}

describe("imported feature topology context", () => {
  it("retains a prior imported selection without requiring its consumed edge in final geometry", () => {
    const project = importedSelection();
    expect(parseProject(project).features[1].topology_origin).toEqual({ project_id: "source-project", design_version: 8 });
    project.features[1].parameters.topology_design_version = 1;
    expect(() => parseProject(project)).not.toThrow();
  });

  it("rejects missing, same-project or too-old origin and wrong target ownership", () => {
    for (const origin of [null, { project_id: "project-test", design_version: 8 },
      { project_id: "source-project", design_version: 6 }]) {
      const project = importedSelection();
      project.features[1].topology_origin = origin;
      expect(() => parseProject(project)).toThrow("有效来源修订");
    }
    const project = importedSelection();
    project.features[1].parameters.edge_part_id = "another-part";
    expect(() => parseProject(project)).toThrow("有效来源修订");
  });

  it("rejects malformed origins or attaching import context without a selection", () => {
    const project = importedSelection();
    project.features[0].topology_origin = project.features[1].topology_origin;
    expect(() => parseProject(project)).toThrow("必须绑定选定面或边");
    for (const origin of [{ project_id: "", design_version: 1 }, { project_id: "source", design_version: 0 },
      { project_id: "source", design_version: 1, extra: true }])
      expect(featureSchema.safeParse({ ...project.features[1], topology_origin: origin }).success).toBe(false);
  });
});
