import * as THREE from "three";

export function pickTopologyVertex(points: THREE.Points[], meshes: THREE.Mesh[], camera: THREE.Camera,
  pointer: THREE.Vector2, width: number, height: number, clipPlane?: THREE.Plane): {
    object: THREE.Points; referenceIndex: number;
  } | null {
  camera.updateMatrixWorld();
  const raycaster = new THREE.Raycaster();
  const visibleMeshes = meshes.filter((mesh) => mesh.visible);
  visibleMeshes.forEach((mesh) => mesh.updateMatrixWorld());
  let selected: { object: THREE.Points; referenceIndex: number } | null = null;
  let nearestPixels = Infinity, nearestDepth = Infinity;
  for (const object of points) {
    if (!object.visible) continue;
    object.updateMatrixWorld();
    const positions = object.geometry.getAttribute("position");
    for (let index = 0; index < positions.count; index++) {
      const world = new THREE.Vector3().fromBufferAttribute(positions, index).applyMatrix4(object.matrixWorld);
      if (clipPlane && clipPlane.distanceToPoint(world) < 0) continue;
      const projected = world.clone().project(camera);
      if (Math.abs(projected.x) > 1 || Math.abs(projected.y) > 1 || Math.abs(projected.z) > 1) continue;
      const pixels = Math.hypot((projected.x - pointer.x) * width / 2, (projected.y - pointer.y) * height / 2);
      if (pixels > 7) continue;
      raycaster.setFromCamera(new THREE.Vector2(projected.x, projected.y), camera);
      const depth = raycaster.ray.origin.distanceTo(world);
      const front = raycaster.intersectObjects(visibleMeshes, false)
        .find((hit) => !clipPlane || clipPlane.distanceToPoint(hit.point) >= 0);
      if (front && front.distance < depth - Math.max(1e-5, depth * 1e-8)) continue;
      if (pixels > nearestPixels || pixels === nearestPixels && depth >= nearestDepth) continue;
      const referenceIndex = object.userData.referenceIndices?.[index];
      if (!Number.isInteger(referenceIndex)) continue;
      selected = { object, referenceIndex };
      nearestPixels = pixels;
      nearestDepth = depth;
    }
  }
  return selected;
}
