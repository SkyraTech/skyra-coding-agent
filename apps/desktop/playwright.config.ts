import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  testMatch: "*.spec.ts",
  fullyParallel: true,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:1431",
    channel: "msedge",
    // Existing runner regression scenarios explicitly exercise the advanced Build path.
    storageState:{cookies:[],origins:[{origin:'http://127.0.0.1:1431',localStorage:[{name:'skyra-code.task-mode.v1',value:'build'}]}]},
    viewport: { width: 1480, height: 980 },
    trace: "retain-on-failure",
  },
  webServer: {
    command:
      "node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 1431",
    url: "http://127.0.0.1:1431",
    reuseExistingServer: false,
  },
});
