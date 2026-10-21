import { describe, expect, it } from "vitest";
import { manufacturingFixture } from "./materials.fixture";
import { manufacturingSettingsSchema, materialCatalogSchema, materialPriceSchema, materialSnapshotSchema, materialSourceSchema } from "./materials";
import { partDefinitionSchema } from "./schema";

describe("material provenance boundary", () => {
  it("preserves a process-specific frozen snapshot and unknown physical properties", () => {
    const settings = manufacturingFixture();
    expect(manufacturingSettingsSchema.parse(settings)).toEqual(settings);
    const { density_g_cm3: _density, ...withoutDensity } = settings.material;
    expect(materialSnapshotSchema.parse(withoutDensity).density_g_cm3).toBeNull();
  });

  it("accepts user provenance without inventing a URL or retrieval date", () => {
    const source = { kind: "user", title: "用户材料", publisher: "用户", revision: "v1" };
    expect(materialSourceSchema.parse(source)).toEqual({ ...source, url: null, retrieved_on: null, sha256: null });
  });

  it.each(["manufacturer", "reference"])("requires URL, date and digest for %s data", (kind) => {
    for (const field of ["url", "retrieved_on", "sha256"] as const) {
      const source = { ...manufacturingFixture().material.source, kind, [field]: null };
      expect(materialSourceSchema.safeParse(source).success).toBe(false);
    }
  });

  it.each(["2026-02-29", "2024-02-30", "2026-04-31", "2026-00-01", "2026-13-01", "0000-01-01", "2026-1-01", "2026-10-19\n"])("rejects impossible or malformed dates: %s", (retrieved_on) => {
    expect(materialSourceSchema.safeParse({ ...manufacturingFixture().material.source, retrieved_on }).success).toBe(false);
  });

  it.each(["2024-02-29", "2000-02-29", "0001-01-01", "9999-12-31"])("accepts real ISO dates: %s", (retrieved_on) => {
    expect(materialSourceSchema.parse({ ...manufacturingFixture().material.source, retrieved_on }).retrieved_on).toBe(retrieved_on);
  });

  it.each(["file:///private/data", "https://name:password@example.org/data", "https://user@example.org/data", "https://", "relative.pdf", "https:example.org", "https:///example.org", "https://user\\@example.org/data", "https://example.org/a b", "https://example.org/\u0085", "https://example.org/\n", "https://%", "https://127.0.0.999/data", "https://example.org/\u0000"])("rejects unsafe source URL: %s", (url) => {
    expect(materialSourceSchema.safeParse({ ...manufacturingFixture().material.source, url }).success).toBe(false);
  });

  it("uses Unicode code point limits and rejects extra provenance fields", () => {
    const source = { ...manufacturingFixture().material.source, title: "🔧".repeat(300), publisher: "🔧".repeat(100), revision: "🔧".repeat(100) };
    expect(materialSourceSchema.parse(source)).toEqual(source);
    expect(materialSourceSchema.safeParse({ ...source, title: `${source.title}🔧` }).success).toBe(false);
    expect(materialSourceSchema.safeParse({ ...source, path: "/private/data" }).success).toBe(false);
    expect(materialSourceSchema.safeParse({ ...source, sha256: `${"a".repeat(63)}\n` }).success).toBe(false);
  });

  it("accepts only a dated, sourced price with a currency", () => {
    const price = { per_kg: 0, currency: "CNY", as_of: "2024-02-29", source: manufacturingFixture().material.source };
    expect(materialPriceSchema.parse(price)).toEqual(price);
    for (const patch of [{ currency: "cny" }, { currency: "CNY\n" }, { currency: undefined }, { as_of: undefined }, { source: undefined }, { per_kg: "2" }, { per_kg: Infinity }, { per_kg: -1 }, { as_of: "1900-02-29" }])
      expect(materialPriceSchema.safeParse({ ...price, ...patch }).success).toBe(false);
  });
});

describe("manufacturing data boundary", () => {
  it("freezes sheet metal bend data with the selected material snapshot", () => {
    const settings = manufacturingFixture();
    settings.process = "sheet_metal";
    settings.material.process = "sheet_metal";
    settings.material.grade = "SPCC";
    settings.sheet_metal_bend_data = {
      material_grade: "SPCC", thickness_mm: 2, inside_radius_mm: 2, k_factor: 0.33,
      source_title: "Bend table", source_revision: "R1", source_url: "https://example.invalid/bends",
      retrieved_on: "2026-10-20",
    };
    expect(manufacturingSettingsSchema.parse(settings)).toEqual(settings);
    expect(manufacturingSettingsSchema.safeParse({ ...settings, process: "cnc", material: { ...settings.material, process: "cnc" } }).success).toBe(false);
    expect(manufacturingSettingsSchema.safeParse({ ...settings, sheet_metal_bend_data: { ...settings.sheet_metal_bend_data!, material_grade: "304" } }).success).toBe(false);
  });

  it.each([
    { density_g_cm3: 0 }, { density_g_cm3: 30.1 }, { density_g_cm3: true }, { density_g_cm3: "2.7" },
    { young_modulus_mpa: Infinity }, { young_modulus_mpa: NaN }, { young_modulus_mpa: 1e6 + 1 },
    { poisson_ratio: -1 }, { poisson_ratio: 0.5 }, { allowable_stress_mpa: 100 },
    { allowable_source: manufacturingFixture().material.source }, { data_scope: "printed" },
    { notes: Array(31).fill("note") }, { material_id: "metal\n" }, { path: "/private/data" },
  ])("rejects invalid physical properties or material metadata %j", (patch) => {
    expect(materialSnapshotSchema.safeParse({ ...manufacturingFixture().material, ...patch }).success).toBe(false);
  });

  it("keeps an independently sourced allowable and allows printed data only for FDM", () => {
    const material = manufacturingFixture().material;
    material.allowable_stress_mpa = 100;
    material.allowable_source = { ...material.source, title: "独立设计允许值" };
    expect(materialSnapshotSchema.parse(material)).toEqual(material);
    material.process = "fdm";
    material.data_scope = "printed";
    expect(manufacturingSettingsSchema.parse({ process: "fdm", material }).material).toEqual(material);
    expect(manufacturingSettingsSchema.safeParse({ process: "cnc", material }).success).toBe(false);
  });

  it("binds a frozen manufacturing snapshot only to a physical manufactured part", () => {
    const settings = manufacturingFixture();
    const definition = {
      definition_id: "bracket", name: "支架", kind: "manufactured",
      source_part_id: "bracket", source_feature_ids: ["bracket"], manufacturing: settings,
    };
    expect(partDefinitionSchema.parse(definition).manufacturing).toEqual(settings);
    expect(partDefinitionSchema.safeParse({ ...definition, kind: "purchased" }).success).toBe(false);
    expect(partDefinitionSchema.parse({
      definition_id: "step-part", name: "导入制造件", kind: "manufactured",
      import_id: "import", source_node_id: "node", source_has_geometry: true, manufacturing: settings,
    }).manufacturing).toEqual(settings);
  });

  it("preserves Unicode material fields and rejects repeated catalog IDs", () => {
    const material = { ...manufacturingFixture().material, grade: "🔧".repeat(100), condition: "🔧".repeat(300), test_conditions: "🔧".repeat(2000) };
    expect(materialCatalogSchema.parse([material])).toEqual([material]);
    expect(materialCatalogSchema.safeParse([material, material]).success).toBe(false);
    expect(materialSnapshotSchema.safeParse({ ...material, grade: `${material.grade}🔧` }).success).toBe(false);
  });
});
