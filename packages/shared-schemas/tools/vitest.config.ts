import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "node",
    include: ["ts-tests/**/*.test.ts"],
    maxWorkers: 1,
    fileParallelism: false,
  },
});
