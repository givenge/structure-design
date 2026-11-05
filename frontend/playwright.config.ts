import { defineConfig } from "@playwright/test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { randomUUID } from "node:crypto";

const frontendRoot = fileURLToPath(new URL(".", import.meta.url));
const repositoryRoot = resolve(frontendRoot, "..");
const backendRoot = resolve(repositoryRoot, "backend");
const dataDir = mkdtempSync(join(tmpdir(), "structure-design-e2e-"));
process.env.STRUCTURE_E2E_USERNAME ??= `e2e${randomUUID().replaceAll("-", "").slice(0, 12)}`;
process.env.STRUCTURE_E2E_PASSWORD ??= `P9-${randomUUID()}-Aa9!`;
process.on("exit", () => rmSync(dataDir, { recursive: true, force: true }));

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.pw.ts",
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  timeout: 300_000,
  expect: { timeout: 60_000 },
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1",
      cwd: backendRoot,
      url: "http://127.0.0.1:8000/api/v1/health",
      env: { DESIGN_DATA_DIR: dataDir },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1",
      cwd: frontendRoot,
      url: "http://127.0.0.1:5173",
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
