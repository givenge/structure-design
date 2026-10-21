import { describe, expect, it } from "vitest";
import { bomSchema, type Bom } from "./bom";
import { bomFixture } from "./bom.fixture";

describe("versioned BOM boundary", () => {
  it("preserves instance quantity, sourced material, mass and material cost", () => {
    const bom = bomFixture();
    const material = bom.rows[0].material!;
    material.price = { per_kg: 50, currency: "CNY", as_of: "2026-10-19", source: material.source };
    bom.rows[0].material_cost = { amount: 0.27, currency: "CNY" };
    expect(bomSchema.parse(bom)).toEqual(bom);
  });

  it("keeps a partial known mass when a purchased part has no actual mass", () => {
    const bom = bomFixture();
    bom.rows.push({
      definition_id: "screw", name: "螺钉", kind: "purchased", instance_ids: ["screw-1"], quantity: 1,
      process: null, material: null, unit_volume_mm3: null, unit_mass_g: null, total_mass_g: null,
      material_cost: null, warnings: ["采购件未提供实际质量。"],
    });
    bom.total_mass_g = null;
    bom.mass_complete = false;
    expect(bomSchema.parse(bom)).toEqual(bom);
    expect(bomSchema.safeParse({ ...bom, total_mass_g: 5.4, mass_complete: true }).success).toBe(false);
  });

  it.each(["density", "volume", "material"])("preserves missing %s without inventing a zero mass", (missing) => {
    const bom = bomFixture();
    if (missing === "density") bom.rows[0].material!.density_g_cm3 = null;
    if (missing === "volume") bom.rows[0].unit_volume_mm3 = null;
    if (missing === "material") { bom.rows[0].material = null; bom.rows[0].process = null; }
    bom.rows[0].unit_mass_g = null;
    bom.rows[0].total_mass_g = null;
    bom.rows[0].warnings = ["缺少数据"];
    bom.known_mass_g = 0;
    bom.total_mass_g = null;
    bom.mass_complete = false;
    expect(bomSchema.parse(bom)).toEqual(bom);
    bom.rows[0].unit_mass_g = 0;
    bom.rows[0].total_mass_g = 0;
    bom.total_mass_g = 0;
    bom.mass_complete = true;
    expect(bomSchema.safeParse(bom).success).toBe(false);
  });

  it("accepts an empty physical BOM with an explicit zero total", () => {
    const bom = { ...bomFixture(), rows: [], known_mass_g: 0, total_mass_g: 0 };
    expect(bomSchema.parse(bom)).toEqual(bom);
  });

  it.each<[string, (bom: Bom) => void]>([
    ["quantity mismatch", (b) => { b.rows[0].quantity = 3; }],
    ["empty instance list", (b) => { b.rows[0].instance_ids = []; }],
    ["repeated instance", (b) => { b.rows[0].instance_ids[1] = "left"; }],
    ["repeated definition", (b) => { b.rows.push({ ...b.rows[0], instance_ids: ["extra1", "extra2"] }); }],
    ["shared instance across definitions", (b) => { b.rows.push({ ...b.rows[0], definition_id: "other" }); }],
    ["wrong unit mass", (b) => { b.rows[0].unit_mass_g = 3; }],
    ["wrong total mass", (b) => { b.rows[0].total_mass_g = 6; }],
    ["wrong known mass", (b) => { b.known_mass_g = 6; }],
    ["wrong assembly mass", (b) => { b.total_mass_g = 6; }],
    ["false incompleteness", (b) => { b.mass_complete = false; }],
    ["lost known mass", (b) => { b.rows[0].total_mass_g = null; }],
    ["reference envelope", (b) => Object.assign(b.rows[0], { kind: "reference" })],
    ["purchased manufacturing", (b) => { b.rows[0].kind = "purchased"; }],
    ["different process", (b) => { b.rows[0].process = "fdm"; }],
    ["unpriced cost", (b) => { b.rows[0].material_cost = { amount: 1, currency: "CNY" }; }],
    ["nonfinite number", (b) => { b.rows[0].unit_mass_g = Infinity; }],
    ["numeric string", (b) => Object.assign(b.rows[0], { quantity: "2" })],
    ["unknown row field", (b) => Object.assign(b.rows[0], { path: "/private/data" })],
    ["invalid version", (b) => { b.design_version = 0; }],
  ])("rejects %s", (_, corrupt) => {
    const bom = bomFixture();
    corrupt(bom);
    expect(bomSchema.safeParse(bom).success).toBe(false);
  });

  it("rejects missing, miscalculated or wrong-currency cost for a priced material", () => {
    const bom = bomFixture();
    const material = bom.rows[0].material!;
    material.price = { per_kg: 50, currency: "CNY", as_of: "2026-10-19", source: material.source };
    expect(bomSchema.safeParse(bom).success).toBe(false);
    bom.rows[0].material_cost = { amount: 0.28, currency: "CNY" };
    expect(bomSchema.safeParse(bom).success).toBe(false);
    bom.rows[0].material_cost = { amount: 0.27, currency: "USD" };
    expect(bomSchema.safeParse(bom).success).toBe(false);
  });
});
