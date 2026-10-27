import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { createSectionCap } from "./section-cap";

function area(geometry: THREE.BufferGeometry) {
  const positions = geometry.getAttribute("position");
  let result = 0;
  for (let index = 0; index < positions.count; index += 3) {
    const a = new THREE.Vector3(positions.getX(index), positions.getY(index), positions.getZ(index));
    const b = new THREE.Vector3(positions.getX(index + 1), positions.getY(index + 1), positions.getZ(index + 1));
    const c = new THREE.Vector3(positions.getX(index + 2), positions.getY(index + 2), positions.getZ(index + 2));
    result += b.sub(a).cross(c.sub(a)).length() / 2;
  }
  return result;
}

describe("viewport section caps", () => {
  it("caps a closed solid at the cut plane", () => {
    const cap = createSectionCap(new THREE.BoxGeometry(4, 4, 4), new THREE.Plane(new THREE.Vector3(0, 1, 0), 0));
    expect(cap).not.toBeNull();
    expect(area(cap!)).toBeCloseTo(16);
  });

  it("preserves a through-hole in the cap", () => {
    const shape = new THREE.Shape();
    shape.moveTo(-5, -5); shape.lineTo(5, -5); shape.lineTo(5, 5); shape.lineTo(-5, 5); shape.closePath();
    const hole = new THREE.Path();
    hole.moveTo(-2, -2); hole.lineTo(-2, 2); hole.lineTo(2, 2); hole.lineTo(2, -2); hole.closePath();
    shape.holes.push(hole);
    const solid = new THREE.ExtrudeGeometry(shape, { depth: 10, bevelEnabled: false });
    solid.rotateX(-Math.PI / 2);
    solid.translate(0, -5, 0);
    const cap = createSectionCap(solid, new THREE.Plane(new THREE.Vector3(0, -1, 0), 0));
    expect(cap).not.toBeNull();
    expect(area(cap!)).toBeCloseTo(84);
  });

  it("omits a cap when the mesh section is open", () => {
    const cap = createSectionCap(new THREE.PlaneGeometry(2, 2), new THREE.Plane(new THREE.Vector3(0, 1, 0), 0));
    expect(cap).toBeNull();
  });
});
