import { defineConfig } from "@playwright/test";
process.env.MTL_PWA_TEST = "1";
export default defineConfig({
  testMatch: "**/*.e2e.ts",
  webServer: { command: "pnpm exec vite preview --host 127.0.0.1", port: 4173 },
  use: { baseURL: "http://127.0.0.1:4173" },
  projects: [
    { name: "desktop" },
    { name: "mobile", use: { viewport: { width: 375, height: 800 } } },
  ],
});
