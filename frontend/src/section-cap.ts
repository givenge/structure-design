import * as THREE from "three";

const epsilon = 1e-6;
const keyStep = 1e-4;
const keyOf = (point: THREE.Vector3) => [point.x, point.y, point.z].map((value) => Math.round(value / keyStep)).join(":");

function signedArea(points: THREE.Vector2[]) {
  return points.reduce((area, point, index) => {
    const next = points[(index + 1) % points.length];
    return area + point.x * next.y - next.x * point.y;
  }, 0) / 2;
}

function contains(point: THREE.Vector2, polygon: THREE.Vector2[]) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const a = polygon[i], b = polygon[j];
    if ((a.y > point.y) !== (b.y > point.y)
      && point.x < ((b.x - a.x) * (point.y - a.y)) / (b.y - a.y) + a.x) inside = !inside;
  }
  return inside;
}

export function createSectionCap(source: THREE.BufferGeometry, plane: THREE.Plane): THREE.BufferGeometry | null {
  const positions = source.getAttribute("position");
  if (!positions || positions.count < 3) return null;
  const index = source.getIndex();
  const triangleCount = index ? index.count / 3 : positions.count / 3;
  const points = new Map<string, THREE.Vector3>();
  const segments: Array<[string, string]> = [];
  const seenSegments = new Set<string>();
  const vertex = (id: number) => new THREE.Vector3(positions.getX(id), positions.getY(id), positions.getZ(id));
  const addSegment = (a: THREE.Vector3, b: THREE.Vector3) => {
    const ka = keyOf(a), kb = keyOf(b);
    if (ka === kb) return;
    points.set(ka, a);
    points.set(kb, b);
    const segmentKey = ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`;
    if (seenSegments.has(segmentKey)) return;
    seenSegments.add(segmentKey);
    segments.push([ka, kb]);
  };

  for (let triangle = 0; triangle < triangleCount; triangle++) {
    const ids = [0, 1, 2].map((offset) => index ? index.getX(triangle * 3 + offset) : triangle * 3 + offset);
    const vertices = ids.map(vertex);
    const distances = vertices.map((point) => plane.distanceToPoint(point));
    if (distances.every((distance) => Math.abs(distance) <= epsilon)) continue;
    const intersections: THREE.Vector3[] = [];
    for (let edge = 0; edge < 3; edge++) {
      const next = (edge + 1) % 3;
      const a = vertices[edge], b = vertices[next], da = distances[edge], db = distances[next];
      if (Math.abs(da) <= epsilon && Math.abs(db) <= epsilon) intersections.push(a, b);
      else if (Math.abs(da) <= epsilon) intersections.push(a);
      else if (Math.abs(db) <= epsilon) intersections.push(b);
      else if ((da < 0) !== (db < 0)) intersections.push(a.clone().lerp(b, da / (da - db)));
    }
    const unique = [...new Map(intersections.map((point) => [keyOf(point), point])).values()];
    if (unique.length > 2) return null;
    if (unique.length === 2) addSegment(unique[0], unique[1]);
  }
  if (!segments.length) return null;

  const adjacent = new Map<string, number[]>();
  segments.forEach(([a, b], id) => {
    adjacent.set(a, [...(adjacent.get(a) ?? []), id]);
    adjacent.set(b, [...(adjacent.get(b) ?? []), id]);
  });
  // shortcut: open or non-manifold sections stay uncapped; upgrade only if previewing open CAD surfaces becomes a requirement.
  if ([...adjacent.values()].some((edges) => edges.length !== 2)) return null;

  const used = new Set<number>();
  const loops: string[][] = [];
  for (let first = 0; first < segments.length; first++) {
    if (used.has(first)) continue;
    const [start, next] = segments[first];
    const loop = [start];
    used.add(first);
    let previousEdge = first, current = next;
    while (current !== start) {
      loop.push(current);
      const nextEdge = adjacent.get(current)!.find((edge) => edge !== previousEdge)!;
      if (used.has(nextEdge)) return null;
      used.add(nextEdge);
      const [a, b] = segments[nextEdge];
      previousEdge = nextEdge;
      current = a === current ? b : a;
      if (loop.length > segments.length) return null;
    }
    if (loop.length < 3) return null;
    loops.push(loop);
  }

  const normalLength = plane.normal.length();
  if (!normalLength) return null;
  const normal = plane.normal.clone().normalize();
  const origin = normal.clone().multiplyScalar(-plane.constant / normalLength);
  const reference = Math.abs(normal.x) < 0.9 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0);
  const u = reference.addScaledVector(normal, -reference.dot(normal)).normalize();
  const v = normal.clone().cross(u).normalize();
  const polygons = loops.map((loop) => loop.map((key) => {
    const point = points.get(key)!.clone().sub(origin);
    return new THREE.Vector2(point.dot(u), point.dot(v));
  }));
  if (polygons.some((polygon) => Math.abs(signedArea(polygon)) <= epsilon)) return null;
  const parents = polygons.map((polygon, id) => {
    const containers = polygons.map((candidate, candidateId) => ({ candidate, candidateId }))
      .filter(({ candidate, candidateId }) => candidateId !== id && contains(polygon[0], candidate))
      .sort((a, b) => Math.abs(signedArea(a.candidate)) - Math.abs(signedArea(b.candidate)));
    return containers[0]?.candidateId ?? -1;
  });
  const depths = parents.map((parent, id) => {
    let depth = 0, current = parent;
    while (current !== -1) {
      if (current === id || depth > parents.length) return -1;
      depth++;
      current = parents[current];
    }
    return depth;
  });
  if (depths.some((depth) => depth < 0)) return null;

  const capPositions: number[] = [];
  for (let outerId = 0; outerId < polygons.length; outerId++) {
    if (depths[outerId] % 2) continue;
    const outer = polygons[outerId];
    const holeIds = parents.map((_, id) => id)
      .filter((id) => parents[id] === outerId && depths[id] === depths[outerId] + 1);
    const holes = holeIds.map((id) => polygons[id]);
    const vertices = [outer, ...holes].flat();
    for (const triangle of THREE.ShapeUtils.triangulateShape(outer, holes)) {
      for (const id of triangle) {
        const point = vertices[id];
        const world = origin.clone().addScaledVector(u, point.x).addScaledVector(v, point.y);
        capPositions.push(world.x, world.y, world.z);
      }
    }
  }
  if (!capPositions.length) return null;
  const cap = new THREE.BufferGeometry();
  cap.setAttribute("position", new THREE.Float32BufferAttribute(capPositions, 3));
  cap.computeVertexNormals();
  return cap;
}
