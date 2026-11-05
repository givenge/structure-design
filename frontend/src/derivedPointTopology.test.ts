import { describe, expect, it } from "vitest";
import type { TopologySelection } from "./Viewport";
import { derivedPointInDefinition } from "./topology";
import { projectFixture } from "./schema.fixture";

function setup() {
  const project = projectFixture();
  project.part_definitions = [{ definition_id: "body", name: "零件", kind: "manufactured",
    source_part_id: "shell", source_feature_ids: ["shell"], import_id: null, source_node_id: null,
    source_has_geometry: false, manufacturing: null, datums: [] }];
  project.instances = [{ instance_id: "part-shell", definition_id: "body", name: "零件实例",
    pose: { translation_mm: [5, 6, 7], rotation_xyzw: [0, 0, Math.SQRT1_2, Math.SQRT1_2] }, parent_instance_id: null }];
  project.geometry!.parts[0].local_bbox = { min: [10, 20, 30], max: [160, 120, 70] };
  const selection: TopologySelection = { designVersion: 1, partId: "part-shell", partName: "零件实例",
    reference: { reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64), design_version: 1,
      kind: "edge", geometry_type: "LINE", point_mm: [10, 20, 30], length_mm: 10, selectable: true,
      source_keys: [`topo_${"c".repeat(64)}`], source_status: "unique",
      derived_points: [{ point_role: "endpoint", point_mm: [11, 28, 42], endpoint_source_key: `topo_${"d".repeat(64)}`, source_status: "unique" }] } };
  selection.edgePoint = selection.reference.derived_points[0];
  project.geometry!.parts[0].topology_refs = [selection.reference];
  return { project, selection };
}

describe("revision-bound derived point coordinates", () => {
  it("uses the real endpoint around the native pivot and ignores forged selection coordinates", () => {
    const { project, selection } = setup();
    selection.edgePoint = { ...selection.edgePoint!, point_mm: [999, 999, 999] };
    derivedPointInDefinition(project, selection)!.forEach((value, index) => expect(value).toBeCloseTo([12, 24, 35][index]));
  });

  it("tracks endpoint identity when the edge endpoint list reverses", () => {
    const { project, selection } = setup(), endpoints = selection.reference.derived_points;
    endpoints.push({ ...endpoints[0], point_mm: [1, 2, 3], endpoint_source_key: `topo_${"e".repeat(64)}` });
    endpoints.reverse();
    derivedPointInDefinition(project, selection)!.forEach((value, index) => expect(value).toBeCloseTo([12, 24, 35][index]));
  });

  it("undoes nested STEP rotations and translations for a mathematical circle center", () => {
    const { project, selection } = setup(), definition = project.part_definitions[0], child = project.instances[0];
    definition.source_part_id = null; definition.source_feature_ids = []; definition.import_id = "step";
    definition.source_node_id = "leaf"; definition.source_has_geometry = true;
    project.part_definitions.push({ ...definition, definition_id: "parent", source_node_id: "parent", kind: "reference", source_has_geometry: false });
    child.pose = { translation_mm: [2, 3, 4], rotation_xyzw: [Math.SQRT1_2, 0, 0, Math.SQRT1_2] };
    child.parent_instance_id = "parent";
    project.instances.push({ instance_id: "parent", definition_id: "parent", name: "父装配", parent_instance_id: null,
      pose: { translation_mm: [10, 20, 30], rotation_xyzw: [0, 0, Math.SQRT1_2, Math.SQRT1_2] } });
    selection.reference.geometry_type = "CIRCLE";
    selection.edgePoint!.point_role = "center"; selection.edgePoint!.endpoint_source_key = null;
    selection.edgePoint!.point_mm = [10, 23, 36];
    derivedPointInDefinition(project, selection)!.forEach((value, index) => expect(value).toBeCloseTo([1, 2, 3][index]));
    child.parent_instance_id = "missing";
    expect(derivedPointInDefinition(project, selection)).toBeNull();
  });

  it.each(["stale", "foreign", "wrong_key", "fingerprint", "ambiguous_parent", "ambiguous_endpoint", "missing", "no_selector"])(
    "rejects a %s selection", (change) => {
      const { project, selection } = setup();
      if (change === "stale") selection.designVersion = 2;
      if (change === "foreign") selection.partId = "foreign";
      if (change === "wrong_key") selection.edgePoint = { ...selection.edgePoint!, endpoint_source_key: `topo_${"f".repeat(64)}` };
      if (change === "fingerprint") selection.reference = { ...selection.reference, fingerprint: "f".repeat(64) };
      if (change === "ambiguous_parent") selection.reference.source_status = "ambiguous";
      if (change === "ambiguous_endpoint") selection.edgePoint!.source_status = "ambiguous";
      if (change === "missing") selection.reference.derived_points = [];
      if (change === "no_selector") selection.edgePoint = undefined;
      expect(derivedPointInDefinition(project, selection)).toBeNull();
    });
});
