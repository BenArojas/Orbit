import { configDefaults, defineConfig } from "vitest/config";
import path from "path";

export default defineConfig({
  test: {
    exclude: [...configDefaults.exclude, "**/*.browser.spec.ts"],
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    alias: {
      "@": path.resolve(__dirname, "./src"),
      "@vendor": path.resolve(__dirname, "./vendor"),
    },
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
      "@vendor": path.resolve(__dirname, "./vendor"),
    },
  },
});
