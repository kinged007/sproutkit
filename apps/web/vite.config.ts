import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

import { devHostsFromCorsOrigins } from "./devHosts.ts";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  // A literal, not a runtime call, so esbuild folds the dev-note branches away
  // and their text never reaches the production bundle.
  const showDevNotes = (env.VITE_ENVIRONMENT ?? mode).toLowerCase().startsWith("dev");
  // Vite reads VITE_* from process.env after this config runs, so the default
  // reaches both import.meta.env and the %VITE_APP_NAME% placeholder in index.html.
  process.env.VITE_APP_NAME = env.VITE_APP_NAME || "SproutKit";

  // `make web` does not go through scripts/dev.py, so fall back to the API's .env.
  // An exported CORS_ORIGINS takes precedence.
  const { CORS_ORIGINS } = loadEnv(mode, path.resolve(__dirname, "../api"), "CORS_ORIGINS");

  return {
    plugins: [react()],
    define: {
      __DEV_NOTES__: JSON.stringify(showDevNotes),
    },
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
      },
    },
    server: {
      host: true,
      port: Number(process.env.WEB_PORT) || 5173,
      // Dev-only. Hosts come from CORS_ORIGINS, so an origin the API accepts is
      // also served here.
      // No domain is hardcoded; loopback/IPs pass Vite's own check anyway.
      allowedHosts: devHostsFromCorsOrigins(CORS_ORIGINS),
      proxy: {
        "/api/": {
          target: `http://localhost:${process.env.API_PORT || 8000}`,
          changeOrigin: true,
          ws: true,
        },
        "/ws": {
          target: `ws://localhost:${process.env.API_PORT || 8000}`,
          ws: true,
          rewrite: (path) => path.replace(/^\/ws/, "/api/v1/ws"),
        },
      },
    },
  };
});
