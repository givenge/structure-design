type FeatureBounds = { min: readonly [number, number, number]; max: readonly [number, number, number] };

export function isSelectedPartInstance(selectedId: string | null, partId: string): boolean {
  return selectedId === `instance:${partId}`;
}

export function featureTriangleIndices(
  vertices: readonly number[], triangles: readonly number[], bounds: FeatureBounds,
): number[] {
  const selected: number[] = [];
  for (let i = 0; i < triangles.length; i += 3) {
    const a = triangles[i], b = triangles[i + 1], c = triangles[i + 2];
    const x = (vertices[a * 3] + vertices[b * 3] + vertices[c * 3]) / 3;
    const y = (vertices[a * 3 + 1] + vertices[b * 3 + 1] + vertices[c * 3 + 1]) / 3;
    const z = (vertices[a * 3 + 2] + vertices[b * 3 + 2] + vertices[c * 3 + 2]) / 3;
    if (x >= bounds.min[0] - 0.15 && x <= bounds.max[0] + 0.15
      && y >= bounds.min[1] - 0.15 && y <= bounds.max[1] + 0.15
      && z >= bounds.min[2] - 0.15 && z <= bounds.max[2] + 0.15)
      selected.push(a, b, c);
  }
  return selected;
}
