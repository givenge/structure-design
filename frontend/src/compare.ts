import type { Project } from "./schema";
export type Difference = { path: string; before: string; after: string };
export function compareProjects(a: Project, b: Project): Difference[] {
  const changes: Difference[] = [];
  function walk(path: string, left: unknown, right: unknown) {
    if (JSON.stringify(left) === JSON.stringify(right)) return;
    if (
      left &&
      right &&
      typeof left === "object" &&
      typeof right === "object" &&
      !Array.isArray(left) &&
      !Array.isArray(right)
    ) {
      const l = left as Record<string, unknown>,
        r = right as Record<string, unknown>;
      for (const key of new Set([...Object.keys(l), ...Object.keys(r)]))
        walk(path ? `${path}.${key}` : key, l[key], r[key]);
    } else
      changes.push({
        path,
        before:
          left === undefined
            ? "—"
            : typeof left === "string"
              ? left
              : JSON.stringify(left),
        after:
          right === undefined
            ? "—"
            : typeof right === "string"
              ? right
              : JSON.stringify(right),
      });
  }
  walk("需求", a.spec, b.spec);
  const features = (p: Project) =>
    Object.fromEntries(
      p.features.map((f) => [
        f.feature_id,
        {
          name: f.name,
          type: f.type,
          parameters: f.parameters,
          depends_on: f.depends_on,
        },
      ]),
    );
  walk("特征", features(a), features(b));
  return changes;
}
