import { configDefaults, defineConfig } from "vitest/config";
import path from "path";

const sharedAliases = {
  "@": path.resolve(__dirname, "./src"),
  "@vendor": path.resolve(__dirname, "./vendor"),
};

const sharedExclude = [...configDefaults.exclude, "**/*.browser.spec.ts"];

export default defineConfig({
  test: {
    pool: "threads",
    maxWorkers: 4,
    projects: [
      {
        extends: true,
        test: {
          name: "domain",
          include: ["src/**/domain/**/*.test.ts"],
          exclude: sharedExclude,
          environment: "node",
          globals: true,
        },
      },
      {
        extends: true,
        test: {
          name: "ui",
          exclude: [...sharedExclude, "src/**/domain/**/*.test.ts"],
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
