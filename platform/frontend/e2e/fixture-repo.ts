import { execFileSync } from "node:child_process";

export function requiredFixtureEnv(name: string): string {
  const value = process.env[name];
  if (!value) {
    throw new Error(`${name} must be set (run platform/scripts/e2e.sh or e2e.ps1)`);
  }
  return value;
}

export function getFixtureRepositoryId(): string {
  return requiredFixtureEnv("AISCP_E2E_REPOSITORY_ID");
}

export function advanceFixtureRepo(): { head_sha: string } {
  const rawCmd = requiredFixtureEnv("AISCP_E2E_FIXTURE_CMD");
  requiredFixtureEnv("AISCP_E2E_FIXTURE_WORK_DIR");
  const parsed = JSON.parse(rawCmd) as unknown;
  if (!Array.isArray(parsed) || parsed.length === 0 || !parsed.every((v) => typeof v === "string")) {
    throw new Error("AISCP_E2E_FIXTURE_CMD must be a non-empty JSON string array");
  }
  const [exe, ...args] = parsed;
  const stdout = execFileSync(exe, args, { encoding: "utf8" });
  return JSON.parse(stdout.trim()) as { head_sha: string };
}
