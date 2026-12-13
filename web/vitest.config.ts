import { defineConfig } from "vitest/config";

// Unit tests for logic in .ts files next to the code (web/src/**/*.test.ts). No DOM: keep UI logic
// in plain .ts modules (reducers, formatters, clients) and test those.
export default defineConfig({
  test: { include: ["src/**/*.test.ts"], environment: "node" },
});
