import { fields } from "./parameters";
import type { Feature, Sketch, ParameterBinding } from "./schema";

export const namedParameterUnits = ["mm", "cm", "m", "in", "deg", "rad", "scalar"] as const;
export const reservedParameterNames = new Set<string>([...namedParameterUnits, "_unit_in",
  "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del",
  "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "is", "lambda", "nonlocal", "not",
  "or", "pass", "raise", "return", "try", "while", "with", "yield"]);
export const parameterConstraintKinds = new Set([
  "length", "distance", "horizontal_distance", "vertical_distance", "radius", "diameter",
  "angle", "orientation", "arc_angle", "offset", "fixed_point",
]);
export function parameterTargets(project: { features: Feature[]; sketches: Sketch[] }) {
  return [
    ...project.features.flatMap((feature) => (fields[feature.type] ?? [])
      .filter((field) => !field.options && !field.choices && !["text", "id-list"].includes(field.format ?? "")
        && typeof feature.parameters[field.key] === "number")
      .map((field) => ({ target: "feature" as const, target_id: feature.feature_id, field: field.key,
        label: `${feature.name} · ${field.label}`, unit: field.unit === "°" ? "deg" : field.unit === "mm" ? "mm" : "scalar" }))),
    ...project.sketches.flatMap((sketch) => sketch.constraints
      .filter((constraint) => constraint.driving && parameterConstraintKinds.has(constraint.kind) && constraint.value !== null)
      .map((constraint) => ({ target: "sketch_constraint" as const, target_id: sketch.sketch_id, field: constraint.constraint_id,
        label: `${sketch.name} · ${constraint.constraint_id}`,
        unit: ["angle", "orientation", "arc_angle"].includes(constraint.kind) ? "deg" : constraint.kind === "fixed_point" ? "scalar" : "mm" }))),
  ];
}
export function bindingKey(binding: Pick<ParameterBinding, "target" | "target_id" | "field">) {
  return JSON.stringify([binding.target, binding.target_id, binding.field]);
}
export function dimensionReference(target: Pick<ParameterBinding, "target" | "target_id" | "field">) {
  return `\${${target.target === "feature" ? "feature" : "sketch"}:${target.target_id}.${target.field}}`;
}
export function insertDimensionReference(expression: string, reference: string, start = expression.length, end = start) {
  const result = expression.slice(0, start) + reference + expression.slice(end);
  return result.length <= 512 ? result : null;
}
export function bindingTargetExists(project: { features: Feature[]; sketches: Sketch[] }, binding: ParameterBinding) {
  if (binding.target === "feature") return !["topology_design_version", "face_topology_design_version"].includes(binding.field)
    && typeof project.features.find((feature) => feature.feature_id === binding.target_id)?.parameters[binding.field] === "number";
  const constraint = project.sketches.find((sketch) => sketch.sketch_id === binding.target_id)?.constraints
    .find((constraint) => constraint.constraint_id === binding.field);
  return !!constraint?.driving && parameterConstraintKinds.has(constraint.kind) && constraint.value !== null;
}
