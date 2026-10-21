import type { Bom } from "./bom";
import { manufacturingFixture } from "./materials.fixture";

export const bomFixture = (): Bom => ({
  schema_version: "1.0", project_id: "synthetic-project", design_version: 2,
  rows: [{
    definition_id: "bracket", name: "支架", kind: "manufactured", instance_ids: ["left", "right"], quantity: 2,
    process: "cnc", material: manufacturingFixture().material, unit_volume_mm3: 1000, unit_mass_g: 2.7,
    total_mass_g: 5.4, material_cost: null, warnings: [],
  }],
  known_mass_g: 5.4, total_mass_g: 5.4, mass_complete: true, notes: [],
});
