import { describe, expect, it } from "vitest";
import { brepReferenceSchema, partSchema, drawingAnnotationSchema } from "./schema";
import { projectFixture } from "./schema.fixture";

const key = `topo_${"a".repeat(64)}`;
const face = {
  reference_id: `brep_${"b".repeat(64)}`, fingerprint: "c".repeat(64), design_version: 1,
  kind: "face", geometry_type: "PLANE", point_mm: [0, 0, 10], normal: [0, 0, 1],
  area_mm2: 200, selectable: true, source_keys: [key], source_status: "unique",
};

describe("proven topology identity at the response boundary", () => {
  it("accepts tracked identity and keeps legacy references explicitly untracked", () => {
    expect(brepReferenceSchema.parse(face).source_keys).toEqual([key]);
    const { source_keys: _keys, source_status: _status, ...legacy } = face;
    expect(brepReferenceSchema.parse(legacy).source_status).toBeUndefined();
  });

  it("rejects fabricated unique, duplicate, malformed and untracked source claims", () => {
    for (const patch of [
      { source_keys: [] }, { source_keys: [key, key] }, { source_keys: ["arbitrary-face-index"] },
      { source_status: "untracked" }, { source_keys: [key, `topo_${"d".repeat(64)}`] },
    ]) expect(brepReferenceSchema.safeParse({ ...face, ...patch }).success).toBe(false);
  });

  it("rejects split targets marked unique but accepts their explicit ambiguity", () => {
    const part = projectFixture().geometry!.parts[0];
    const other = { ...face, reference_id: `brep_${"e".repeat(64)}` };
    const mesh = { vertices: [0, 0, 0, 1, 0, 0, 0, 1, 0], triangles: [0, 1, 2],
      triangle_reference_indices: [0], edge_segments: [], edge_reference_indices: [] };
    expect(partSchema.safeParse({ ...part, mesh, topology_refs: [face, other] }).success).toBe(false);
    expect(partSchema.safeParse({ ...part, mesh,
      topology_refs: [face, other].map((item) => ({ ...item, source_status: "ambiguous" })),
    }).success).toBe(true);
  });

  it("rejects source identity attached to a non-B-rep drawing target", () => {
    const annotation = { annotation_id: "dimension", feature_id: "shell", parameter: "length", kind: "linear",
      value: 0.1, symbol: null, datum_ids: [], source_kind: "user_instruction", source_reference: "drawing spec",
      brep_source_key: key };
    expect(drawingAnnotationSchema.safeParse(annotation).success).toBe(false);
  });
});
