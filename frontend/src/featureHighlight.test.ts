import { describe, expect, it } from "vitest";
import { featureTriangleIndices, isSelectedPartInstance } from "./featureHighlight";

describe("feature highlight geometry", () => {
  it("distinguishes a root feature from an explicitly selected part instance", () => {
    expect(isSelectedPartInstance("main_tube_solid", "main_tube_solid")).toBe(false);
    expect(isSelectedPartInstance("instance:main_tube_solid", "main_tube_solid")).toBe(true);
  });

  it("keeps only final-part triangles in the selected feature bounds", () => {
    const vertices = [
      0, 0, 0, 1, 0, 0, 0, 1, 0,
      10, 0, 0, 11, 0, 0, 10, 1, 0,
    ];
    expect(featureTriangleIndices(vertices, [0, 1, 2, 3, 4, 5], {
      min: [-1, -1, -1], max: [2, 2, 1],
    })).toEqual([0, 1, 2]);
  });
});
