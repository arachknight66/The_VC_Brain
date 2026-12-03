#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoDir = path.resolve(frontendDir, "..");
const outputPath = path.join(frontendDir, "types", "api.generated.ts");
const check = process.argv.includes("--check");
const python = process.env.VC_BRAIN_PYTHON || "python3";
const schemaSource = "import json; from api.main import app; print(json.dumps(app.openapi(), sort_keys=True))";

const schemaResult = spawnSync(python, ["-c", schemaSource], {
  cwd: repoDir,
  encoding: "utf8",
  env: { ...process.env, PYTHONPATH: [repoDir, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter) },
});
if (schemaResult.status !== 0) {
  process.stderr.write(schemaResult.stderr || `Failed to export OpenAPI schema with ${python}.\n`);
  process.exit(schemaResult.status ?? 1);
}

const tempDir = await mkdtemp(path.join(os.tmpdir(), "vc-brain-openapi-"));
try {
  const schemaPath = path.join(tempDir, "openapi.json");
  const generatedPath = path.join(tempDir, "api.generated.ts");
  await writeFile(schemaPath, schemaResult.stdout);
  const cli = path.join(frontendDir, "node_modules", ".bin", "openapi-typescript");
  const result = spawnSync(cli, [schemaPath, "-o", generatedPath], {
    cwd: frontendDir,
    encoding: "utf8",
  });
  if (result.status !== 0) {
    process.stderr.write(result.stderr || result.stdout || "openapi-typescript failed.\n");
    process.exit(result.status ?? 1);
  }

  const generated = await readFile(generatedPath, "utf8");
  if (check) {
    let checkedIn;
    try {
      checkedIn = await readFile(outputPath, "utf8");
    } catch {
      checkedIn = "";
    }
    if (generated !== checkedIn) {
      process.stderr.write("Generated API types are out of date. Run `npm run api:types` from frontend/.\n");
      process.exitCode = 1;
    } else {
      process.stdout.write("Generated API types are up to date.\n");
    }
  } else {
    await writeFile(outputPath, generated);
    process.stdout.write(`Wrote ${path.relative(repoDir, outputPath)}\n`);
  }
} finally {
  await rm(tempDir, { recursive: true, force: true });
}
