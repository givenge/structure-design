import type { ManufacturingSettings } from "./materials";

// Synthetic contract data only; these values do not certify a material or CAD result.
export const manufacturingFixture = (): ManufacturingSettings => ({
  process: "cnc",
  sheet_metal_bend_data: null,
  material: {
    material_id: "synthetic-metal", revision: "r1", family: "测试金属", grade: "测试牌号", condition: "测试状态",
    process: "cnc", data_scope: "bulk", density_g_cm3: 2.7, young_modulus_mpa: null, poisson_ratio: null,
    allowable_stress_mpa: null, allowable_source: null, test_conditions: "未提供", notes: [], price: null,
    source: {
      kind: "reference", title: "测试资料", publisher: "测试发布者", revision: "r1",
      retrieved_on: "2026-10-19", url: "https://example.org/material.pdf", sha256: "c".repeat(64),
    },
  },
});
