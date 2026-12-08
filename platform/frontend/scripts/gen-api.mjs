// Regenerates src/lib/api/openapi.json (from the backend) and src/lib/api/schema.d.ts.
// Requires the backend dev environment (platform/scripts/dev-env.sh or dev-env.ps1 sourced).
// Exits non-zero on any failure.
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const spec = resolve(root, "src/lib/api/openapi.json");
const types = resolve(root, "src/lib/api/schema.d.ts");

function run(command, args) {
  const result = spawnSync(command, args, { cwd: root, stdio: "inherit" });
  if (result.error) {
    console.error(`gen:api: failed to start ${command}: ${result.error.message}`);
    process.exit(1);
  }
  if (result.status !== 0) {
    console.error(`gen:api: ${command} exited with status ${result.status}`);
    process.exit(result.status ?? 1);
  }
}

run("uv", ["run", "--directory", resolve(root, "../backend"), "aiscp", "export-openapi", "--out", spec]);

const require = createRequire(import.meta.url);
const cli = resolve(dirname(require.resolve("openapi-typescript/package.json")), "bin/cli.js");
run(process.execPath, [cli, spec, "-o", types]);
console.log("gen:api: wrote openapi.json and schema.d.ts");
