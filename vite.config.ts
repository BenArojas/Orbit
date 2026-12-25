import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "path";

const host = process.env.TAURI_DEV_HOST;

export default defineConfig(async () => ({
  plugins: [
    react(),
    tailwindcss(),
  ],
  resolve: {
    alias: [
      {
        find: "@vendor/lightweight-charts-drawing",
        replacement: path.resolve(
          __dirname,
          "./vendor/lightweight-charts-drawing/src/index.ts",
        ),
      },
      { find: "@", replacement: path.resolve(__dirname, "./src") },
      { find: "@vendor", replacement: path.resolve(__dirname, "./vendor") },
    ],
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom/client", "react/jsx-runtime"],
          "agent-sdk": ["@ai-sdk/react"],
          "ui-primitives": ["@base-ui/react/popover", "@base-ui/react/select"],
        },
      },
    },
  },
  clearScreen: false,
  server: {
    host: host || false,
    port: 1420,
    strictPort: true,
    hmr: host ? { protocol: "ws", host, port: 1421 } : undefined,
    watch: {
      ignored: [
        "**/src-tauri/**",
        "**/backend/**",
        "**/dist-pyinstaller*/**",
        "**/build-pyinstaller*/**",
        "**/cook/**",
      ],
    },
  },
}));
