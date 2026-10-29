import { describe, expect, it } from "vitest";
import type { TopologySelection } from "./Viewport";
import { faceFrameInDefinition, quaternionForNormal, rotateVector } from "./topology";
import { projectFixture } from "./schema.fixture";

describe("revision-bound plane face datum frames", () => {
  it("converts a placed generated part face back to the definition's local frame", () => {
    const project = projectFixture();
    project.part_definitions = [{ definition_id: "body", name: "零件", kind: "manufactured",
      source_part_id: "shell", source_feature_ids: ["shell"], import_id: null, source_node_id: null,
      source_has_geometry: false, manufacturing: null, datums: [] }];
    project.instances = [{ instance_id: "part-shell", definition_id: "body", name: "零件实例",
      pose: { translation_mm: [5, 6, 7], rotation_xyzw: [0, 0, Math.SQRT1_2, Math.SQRT1_2] }, parent_instance_id: null }];
    project.geometry!.parts[0].local_bbox = { min: [10, 20, 30], max: [160, 120, 70] };
    const selection: TopologySelection = { designVersion: 1, partId: "part-shell", partName: "零件实例",
      reference: { reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64), design_version: 1,
        kind: "face", geometry_type: "PLANE", point_mm: [11, 28, 42], normal: [0, 0, 1],
        area_mm2: 100, length_mm: null, selectable: true } };
    const frame = faceFrameInDefinition(project, selection)!;
    frame.point.forEach((value, index) => expect(value).toBeCloseTo([12, 24, 35][index]));
    frame.normal.forEach((value, index) => expect(value).toBeCloseTo([0, 0, 1][index]));
  });

  it("builds a unit quaternion that aligns local Z with a selected face normal", () => {
    const quaternion = quaternionForNormal([1, 2, 3]);
    const actual = rotateVector([0, 0, 1], quaternion);
    const length = Math.hypot(1, 2, 3);
    expect(actual[0]).toBeCloseTo(1 / length);
    expect(actual[1]).toBeCloseTo(2 / length);
    expect(actual[2]).toBeCloseTo(3 / length);
    expect(Math.hypot(...quaternion)).toBeCloseTo(1);
  });

  it("rejects stale revisions, non-planar faces and ambiguous references", () => {
    const project = projectFixture();
    const selection: TopologySelection = { designVersion: 1, partId: "part-shell", partName: "下壳",
      reference: { reference_id: `brep_${"a".repeat(64)}`, fingerprint: "b".repeat(64), design_version: 1,
        kind: "face", geometry_type: "PLANE", point_mm: [0, 0, 0], normal: [0, 0, 1],
        area_mm2: 10, length_mm: null, selectable: true } };
    expect(faceFrameInDefinition(project, { ...selection, designVersion: 2 })).toBeNull();
    expect(faceFrameInDefinition(project, { ...selection, reference: { ...selection.reference, geometry_type: "CYLINDER" } })).toBeNull();
    expect(faceFrameInDefinition(project, { ...selection, reference: { ...selection.reference, selectable: false } })).toBeNull();
  });
});
