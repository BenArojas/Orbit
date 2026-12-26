import { configDefaults, defineConfig } from "vitest/config";
import path from "path";

const sharedAliases = {
  "@": path.resolve(__dirname, "./src"),
  "@vendor": path.resolve(__dirname, "./vendor"),
};

const sharedExclude = [...configDefaults.exclude, "**/*.browser.spec.ts"];

const domTsTests = [
  "src/lib/network.test.ts",
  "src/lib/sidecarClient.test.ts",
  "src/lib/sidecarSession.test.ts",
  "src/orbit/foundation/agent/useAgentContext.test.ts",
];

export default defineConfig({
  test: {
    pool: "threads",
    maxWorkers: 4,
    projects: [
      {
        extends: true,
        test: {
          name: "domain",
          include: ["src/**/*.test.ts"],
          exclude: [...sharedExclude, ...domTsTests],
          environment: "node",
          globals: true,
        },
      },
      {
        extends: true,
        test: {
          name: "ui",
          include: ["src/**/*.test.tsx", ...domTsTests],
          exclude: sharedExclude,
          environment: "jsdom",
          globals: true,
          setupFiles: ["./src/test-setup.ts"],
        },
      },
    ],
    alias: sharedAliases,
  },
  resolve: {
    alias: sharedAliases,
  },
});
