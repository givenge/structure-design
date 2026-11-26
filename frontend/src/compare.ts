import type { Project } from "./schema";
export type Difference = { path: string; before: string; after: string };
const byId = <T, K extends keyof T>(items: T[], key: K): Record<string, T> =>
  Object.fromEntries(items.map((item) => [String(item[key]), item]));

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
  walk("项目", { name: a.name, template_id: a.template_id }, { name: b.name, template_id: b.template_id });
  walk("需求说明", a.design_brief, b.design_brief);
  walk("需求", a.spec, b.spec);
  walk("制造规则", a.rule_set, b.rule_set);
  const features = (p: Project) => byId(p.features.map(({ feature_id, name, type, parameters, depends_on, suppressed }) =>
    ({ feature_id, name, type, parameters, depends_on, suppressed })), "feature_id");
  const sketches = (p: Project) => byId(p.sketches.map(({ sketch_id, name, plane, origin, datum_definition_id, datum_id, entities, constraints }) =>
    ({ sketch_id, name, plane, origin, datum_definition_id, datum_id, entities, constraints })), "sketch_id");
  walk("特征", features(a), features(b));
  walk("特征顺序", a.features.map((feature) => feature.feature_id), b.features.map((feature) => feature.feature_id));
  walk("回滚位置", a.rollback_before_feature_id, b.rollback_before_feature_id);
  walk("草图", sketches(a), sketches(b));
  walk("零件定义", byId(a.part_definitions, "definition_id"), byId(b.part_definitions, "definition_id"));
  walk("实例", byId(a.instances, "instance_id"), byId(b.instances, "instance_id"));
  walk("关节", byId(a.joints, "joint_id"), byId(b.joints, "joint_id"));
  walk("STEP来源", byId(a.step_imports, "import_id"), byId(b.step_imports, "import_id"));
  walk("图纸标注", byId(a.drawing_annotations, "annotation_id"), byId(b.drawing_annotations, "annotation_id"));
  walk("参数锁", [...a.locked_parameters].sort(), [...b.locked_parameters].sort());
  return changes;
}
