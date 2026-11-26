"""Version-bound BOM from part-level material snapshots and CAD volumes."""
import math

from .domain import Project


def build_bom(project: Project) -> dict:
    instances = {}
    instance_definitions = {}
    for instance in project.instances:
        if instance.definition_id in project.inactive_definition_ids:
            continue
        instances.setdefault(instance.definition_id, []).append(instance.instance_id)
        instance_definitions[instance.instance_id] = instance.definition_id
    volumes = {}
    geometry = project.geometry or {}
    for part in (geometry.get("parts", []) if geometry.get("design_version") == project.current_version else []):
        definition_id = instance_definitions.get(part.get("part_id"), part.get("part_id"))
        volume = part.get("volume_mm3")
        if isinstance(volume, (int, float)) and not isinstance(volume, bool) and math.isfinite(volume) and volume > 0:
            volumes.setdefault(definition_id, []).append(float(volume))

    rows = []
    for definition in project.part_definitions:
        if definition.kind == "reference" or definition.definition_id not in instances:
            continue
        ids = instances[definition.definition_id]
        manufacturing = definition.manufacturing
        material = manufacturing.material if manufacturing else None
        part_volumes = volumes.get(definition.definition_id, [])
        volume = part_volumes[0] if part_volumes else None
        if volume is not None and any(not math.isclose(value, volume, rel_tol=1e-8, abs_tol=1e-8) for value in part_volumes[1:]):
            raise ValueError("Repeated part instances have inconsistent CAD volumes")
        if definition.kind == "purchased":
            volume = None
        warnings = []
        if definition.kind == "purchased":
            warnings.append("采购件未提供实际质量。")
        else:
            if material is None:
                warnings.append("未指定零件级制造工艺和材料快照。")
            elif material.density_g_cm3 is None:
                warnings.append("缺少该零件材料密度。")
            if volume is None:
                warnings.append("缺少同版本的真实 CAD 体积。")
        mass = volume * material.density_g_cm3 / 1000 if volume is not None and material and material.density_g_cm3 is not None else None
        total = mass * len(ids) if mass is not None else None
        if total is not None and not math.isfinite(total):
            raise ValueError("Part mass exceeds the supported numerical range")
        if material and material.process == "fdm":
            warnings.append("FDM质量按完整CAD体积与资料密度估算，未扣除填充和工艺孔隙。")
        cost = None
        if material and material.price and total is not None:
            amount = total / 1000 * material.price.per_kg
            if not math.isfinite(amount):
                raise ValueError("Material cost exceeds the supported numerical range")
            cost = {"amount": amount, "currency": material.price.currency}
        rows.append({
            "definition_id": definition.definition_id, "name": definition.name, "kind": definition.kind,
            "instance_ids": ids, "quantity": len(ids),
            "process": manufacturing.process if manufacturing else None,
            "material": material.model_dump(mode="json") if material else None,
            "unit_volume_mm3": volume, "unit_mass_g": mass, "total_mass_g": total,
            "material_cost": cost, "warnings": warnings,
        })
    known_mass = sum(row["total_mass_g"] for row in rows if row["total_mass_g"] is not None)
    if not math.isfinite(known_mass):
        raise ValueError("Assembly mass exceeds the supported numerical range")
    complete = all(row["total_mass_g"] is not None for row in rows)
    return {
        "schema_version": "1.0", "project_id": project.id, "design_version": project.current_version,
        "rows": rows, "known_mass_g": known_mass,
        "total_mass_g": known_mass if complete else None, "mass_complete": complete,
        "notes": ["质量按零件级材料密度与当前修订的真实 CAD 体积估算，不替代称重。",
                  "材料价格仅在目录提供有来源的单价时计算；未计制造、模具、装配及运输成本。"],
    }
