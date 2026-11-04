/** Reproducible local frontend build; native packaging must never embed stale assets. */
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
const directory = path.dirname(fileURLToPath(import.meta.url));
for (const [script, args] of [
  ["node_modules/typescript/bin/tsc", ["--noEmit"]],
  ["node_modules/vite/bin/vite.js", ["build"]],
]) {
  const result = spawnSync(
    process.execPath,
    [path.join(directory, script), ...args],
    {
      cwd: directory,
      stdio: "inherit",
      windowsHide: true,
    },
  );
  if (result.error || result.status !== 0) process.exit(result.status ?? 1);
}
