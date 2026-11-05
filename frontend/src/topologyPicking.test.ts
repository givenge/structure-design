import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { pickTopologyVertex } from "./topologyPicking";

const camera = () => {
  const camera = new THREE.OrthographicCamera(-10, 10, 10, -10, 0.1, 100);
  camera.position.set(0, 0, 10); camera.lookAt(0, 0, 0);
  return camera;
};
const points = (coordinates: number[]) => {
  const geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(coordinates, 3));
  const object = new THREE.Points(geometry, new THREE.PointsMaterial());
  object.userData.referenceIndices = Array.from({ length: coordinates.length / 3 }, (_, index) => index + 4);
  return object;
};
const box = () => new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));

describe("pixel vertex selection", () => {
  it("rejects a back vertex occluded by the same or another part and selects the visible front vertex", () => {
    const solid = box(), back = points([0, 0, -1]), front = points([0, 0, 1]);
    expect(pickTopologyVertex([back], [solid], camera(), new THREE.Vector2(), 1000, 1000)).toBeNull();
    expect(pickTopologyVertex([back, front], [solid], camera(), new THREE.Vector2(), 1000, 1000))
      .toEqual({ object: front, referenceIndex: 4 });
    front.position.z = -3;
    expect(pickTopologyVertex([front], [solid], camera(), new THREE.Vector2(), 1000, 1000)).toBeNull();
    solid.visible = false;
    expect(pickTopologyVertex([back], [solid], camera(), new THREE.Vector2(), 1000, 1000))
      .toEqual({ object: back, referenceIndex: 4 });
  });

  it("keeps a seven-pixel hit radius under orthographic zoom and perspective depth", () => {
    for (const view of [camera(), new THREE.PerspectiveCamera(36, 1, 0.1, 100)]) {
      for (const zoom of [0.6, 2, 3]) for (const depth of [-5, 1, 6]) {
        const point = points([0.15, 0, depth]);
        view.position.set(0, 0, 10); view.lookAt(0, 0, 0); view.zoom = zoom;
        view.updateProjectionMatrix(); view.updateMatrixWorld();
        const projected = new THREE.Vector3(0.15, 0, depth).project(view);
        expect(pickTopologyVertex([point], [], view, new THREE.Vector2(projected.x + 12 / 800, 0), 800, 600))
          .toEqual({ object: point, referenceIndex: 4 });
        expect(pickTopologyVertex([point], [], view, new THREE.Vector2(projected.x, 12 / 600), 800, 600))
          .toEqual({ object: point, referenceIndex: 4 });
        expect(pickTopologyVertex([point], [], view, new THREE.Vector2(projected.x + 16 / 800, 0), 800, 600)).toBeNull();
      }
    }
  });

  it("ignores clipped occluders while refusing clipped and hidden vertices", () => {
    const front = points([0, 0, 1]), back = points([0, 0, -1]), solid = box();
    const clip = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);
    expect(pickTopologyVertex([front], [solid], camera(), new THREE.Vector2(), 1000, 1000, clip)).toBeNull();
    expect(pickTopologyVertex([back], [solid], camera(), new THREE.Vector2(), 1000, 1000, clip))
      .toEqual({ object: back, referenceIndex: 4 });
    back.visible = false;
    expect(pickTopologyVertex([back], [solid], camera(), new THREE.Vector2(), 1000, 1000, clip)).toBeNull();
  });

  it("uses exploded world placement and rejects vertices outside the camera", () => {
    const point = points([0, 0, 1]), solid = box();
    point.position.z = solid.position.z = 5;
    expect(pickTopologyVertex([point], [solid], camera(), new THREE.Vector2(), 1000, 1000))
      .toEqual({ object: point, referenceIndex: 4 });
    point.position.z = 20;
    expect(pickTopologyVertex([point], [], camera(), new THREE.Vector2(), 1000, 1000)).toBeNull();
  });

  it("rejects remaining vertices hidden behind the displayed section cap", () => {
    const point = points([0, 0, -1]), solid = box();
    const clip = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);
    const cap = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    expect(pickTopologyVertex([point], [solid, cap], camera(), new THREE.Vector2(), 1000, 1000, clip)).toBeNull();
    cap.visible = false;
    expect(pickTopologyVertex([point], [solid, cap], camera(), new THREE.Vector2(), 1000, 1000, clip))
      .toEqual({ object: point, referenceIndex: 4 });
  });
});
